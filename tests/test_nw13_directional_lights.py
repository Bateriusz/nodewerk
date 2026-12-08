"""Numerical controls for the isolated optional light component."""
import math
import struct
import sys
import unittest
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"tools"))
from film_directional_lights import TAU, regularized_half_vector


def adjacent(value,adjust):
    raw=struct.unpack("<I",struct.pack("<f",value))[0]
    return struct.unpack("<f",struct.pack("<I",raw+adjust))[0]


class HalfVectorTests(unittest.TestCase):
    def test_exact_zero_and_ftz(self):
        self.assertEqual(regularized_half_vector((0.,-0.,1.),(-0.,0.,1.)),(0.,0.,0.))
        self.assertEqual(regularized_half_vector((2.0**-130,0.,1.),(0.,0.,1.)),(0.,0.,0.))

    def test_calm_through_old_cutoff(self):
        empty=(0.,0.,1.)
        old=2.0**-20
        inputs=[adjacent(old,-1),old,adjacent(old,1)]
        values=[regularized_half_vector((x,0.,1.),empty)[0] for x in inputs]
        self.assertTrue(all(0.0009<v<0.0011 for v in values))
        self.assertLess(max(values)-min(values),1e-8)

    def test_calm_and_continuous_at_new_join(self):
        empty=(0.,0.,1.)
        values=[regularized_half_vector((v,0.,1.),empty)[0]
                for v in (adjacent(TAU,-1),TAU,adjacent(TAU,1))]
        self.assertLess(max(values)-min(values),1e-6)
        self.assertEqual(values[1:],[1.,1.])

    def test_regularizes_both_ray_operands(self):
        direction=(0.00092687138,0.00092592515,0.99999917)
        cpu=(0.0009259251528419554,0.0009259251528419554,0.9999991655349731)
        gpu_model=(0.0009259110665880144,0.0009258977952413261,0.9999991655349731)
        def spec(view):
            v=regularized_half_vector(direction,view)
            return max(0., .8*v[0]+.6*v[2])**2*.25
        self.assertLess(abs(spec(cpu)-spec(gpu_model)),5e-9)
        self.assertGreater(min(spec(cpu),spec(gpu_model)),0.)

    def test_far_half_is_unit_direction_and_bad_input_fails(self):
        h=regularized_half_vector((0.,1.,0.),(0.,0.,-1.))
        self.assertAlmostEqual(math.hypot(*h),1.,places=6)
        for t in ((math.inf,0.,1.),(math.nan,0.,1.),(3.,0.,1.),
                  (0.,1.),(False,0.,1.),(10**400,0.,1.)):
            with self.assertRaises(ValueError):
                regularized_half_vector(t,(0.,0.,1.))


# Saved point-only anchor for the R3 inside-exit discriminator. The reduced
# Common arithmetic below is a control, never a shader execution result.
CENTER = (959, 539)
FACE_NORMAL = (.8, 0., .6)
LEGACY_FLOOR = 2.0**-20


def _f32(value):
    return struct.unpack("<f", struct.pack("<f", value))[0]


def _dot(left, right):
    return sum(a * b for a, b in zip(left, right, strict=True))


def _unit(values):
    norm = math.hypot(*values)
    return tuple(value / norm for value in values)


def _observe(oracle, tick, pixel):
    from unittest.mock import patch

    renderer = oracle.renderer
    actual_shade = renderer.shade
    observed = []

    def record(hit, ray, *args, **kwargs):
        observed.append((hit, ray))
        return actual_shade(hit, ray, *args, **kwargs)

    x, y = pixel
    with patch.object(renderer, "shade", record):
        rgba, depths, _ = oracle.sample(tick, (x, y, x + 1, y + 1))
    ((hit, ray),) = observed
    return rgba, depths[0], hit, ray


def _oracle(document):
    from nw13_film import FrameOracle

    return FrameOracle(document, document.nodes["film"])


def _write_stock_graph(path):
    from nw13_film import import_graph

    # An analytic box and one point, made only as a unit-test input through
    # the standard geometry/production importer. There is no authored asset,
    # shipping manifest, point proxy, or directional variant.
    duration = 2400
    ray = _unit((1. / 1080., 1. / 1080., 1.))
    plane_exit = .8 / _dot(FACE_NORMAL, ray)
    position = [(plane_exit + 4.) * component for component in ray]
    position[0] += 4. * .99 * LEGACY_FLOOR
    scene = {
        "format": "nw13.scene", "version": 1, "tick_rate_hz": 48000, "duration_ticks": duration,
        "bounds": {"minimum": [-16] * 3, "maximum": [16] * 3},
        "materials": [{"id": "neutral", "base_color": [1.] * 4, "roughness": 1., "specular": 1.}],
        "lights": [{"id": "point", "type": "point", "position": position, "range": 16.,
                    "color": [1., .75, .5], "intensity": 16.}],
        "objects": [{"id": "receiver", "geometry": "box", "material": "neutral", "parent": None,
                     "transform": {"position": [0., 0., 0.],
                                   "rotation": [0., math.degrees(math.atan2(4., 3.)), 0.],
                                   "scale": [1.] * 3}}],
        "cameras": [{"id": "eye", "shots": [{"id": "inside", "start_tick": 0, "end_tick": duration,
                     "position": [0, 0, 0], "target": [0, 0, 1], "up": [0, 1, 0],
                     "projection": {"aspect": 16 / 9, "fov_degrees": 90., "near": .01, "far": 8.}}]}],
        "cuts": [], "cues": [{"id": "first", "tick": 0}, {"id": "second", "tick": 1800}],
    }
    geometry = {"format": "nw13.geometry", "schema_version": 1,
                "root": {"id": "box", "operator": "nw.geom.box", "version": "1.0.0",
                         "parameters": {"half_extents": [2., 2., .8]}}}
    production = {
        "rendering": {"work_profile": "production-v1", "width": 1920, "height": 1080,
                      "max_steps": 192, "max_distance": 8., "epsilon": .001,
                      "samples": 1, "shadows": False, "reflection_bounces": 0,
                      "miss_radiance": [.01] * 3},
        "effects": {"bloom": {"radius": 0, "threshold": 1., "intensity": 0.}},
        "flashes": [{"cue": name, "light": "point", "duration_ticks": length}
                    for name, length in (("first", 1200), ("second", 300))],
    }
    path.write_text(import_graph(geometry, scene, production, source_name=str(path)),
                    encoding="utf-8", newline="\n")
    return path


def _stock_document(tmp_path):
    from nw03_compiler import load_graph

    return load_graph(_write_stock_graph(tmp_path / "inside-exit.nwgraph"))


def _point_rgb(hit, ray, lights):
    # Independent positive-RGB stock point calculation on the actual
    # coverage-selected ray. Fixture material is white, roughness=specular=1.
    color = [.065] * 3
    for light in lights:
        displacement = tuple(a - b for a, b in zip(light.position, hit.position, strict=True))
        distance = math.hypot(*displacement)
        toward = _unit(displacement)
        cosine = _dot(FACE_NORMAL, toward)
        half = _unit(tuple(a - b for a, b in zip(toward, ray, strict=True)))
        specular = .25 * max(0., _dot(FACE_NORMAL, half))**2
        weight = light.intensity * (1. - distance / light.range)**2 / (1. + distance**2)
        assert .6 < cosine < .602 and 3.99 < distance < 4.01 and light.range - distance > 11.9
        for channel in range(3):
            color[channel] += weight * light.color[channel] * (cosine + specular)
    return color


def test_saved_stock_inside_exit_point_windows_and_seek(tmp_path):
    import pytest

    oracle = _oracle(_stock_document(tmp_path))
    point, = oracle.scene.lights.values()
    assert point.type == "point"
    records = {}
    for tick, enabled in ((0, True), (1199, True), (1200, False), (1799, False), (1800, True),
                          (2099, True), (2100, False), (1800, True), (0, True)):
        rgba, depth, hit, ray = _observe(oracle, tick, CENTER)
        assert hit.object_id == "receiver"
        assert hit.normal == pytest.approx(FACE_NORMAL, abs=1e-10)
        # Compare with the exact positive local-Z plane of the rotated box,
        # not a depth value regenerated by the marcher being tested.
        exit_t = .8 / _dot(FACE_NORMAL, ray)
        assert 0. < exit_t * ray[2] - depth < .002
        assert rgba[:3] == pytest.approx(_point_rgb(hit, ray, (point,) if enabled else ()), abs=1e-9)
        assert rgba[3] == 2.0  # stock CPU explicitly inert bloom; not native alpha
        observation = (rgba, depth, hit, ray)
        if tick in records:
            assert observation == records[tick]
        records[tick] = observation
    assert records[0][0][:3] == records[1800][0][:3] != records[2100][0][:3]


def _reduced_common_ray(x, y, width, height):
    # One sample with canonical eye=(0,0,0), target=+Z, up=+Y and vertical
    # FOV=90. Right is -X; this approximates the independently ordered FP32
    # shader expression and does not use a CPU ray or a CPU hit.
    h = _f32(math.tan(_f32(_f32(_f32(90.) * _f32(math.pi / 180.)) * .5)))
    qx = _f32(_f32(_f32(_f32(_f32(x + .5) / width) * 2.) - 1.) * _f32(h * _f32(width / height)))
    qy = _f32(_f32(_f32(_f32(_f32(y + .5) / height) * 2.) - 1.) * -h)
    q = (-qx, qy, 1.)
    norm2 = _f32(_f32(_f32(q[0]**2) + _f32(q[1]**2)) + 1.)
    inv = _f32(1. / _f32(math.sqrt(norm2)))
    return tuple(_f32(component * inv) for component in q)


def test_saved_stock_ray_exposes_old_hard_floor_jump(tmp_path):
    oracle = _oracle(_stock_document(tmp_path))
    _, _, hit, cpu_ray = _observe(oracle, 0, CENTER)
    point = oracle.scene.lights["point"]
    offset = tuple(a - b for a, b in zip(point.position, hit.position, strict=True))
    assert 3.99 < math.hypot(*offset) < 4.01
    toward = tuple(map(_f32, _unit(offset)))
    reduced = _reduced_common_ray(*CENTER, oracle.width, oracle.height)

    # Freeze this CPU-derived direction as a constant for both rays, rather
    # than claiming the reduced arm independently traced the point position.
    def compare(ray):
        difference = tuple(_f32(a - _f32(b)) for a, b in zip(toward, ray, strict=True))
        q = max(map(abs, difference))
        old = .25 * max(0., _dot(FACE_NORMAL, _unit(difference)))**2 if q > LEGACY_FLOOR else 0.
        new = .25 * max(0., _dot(FACE_NORMAL, regularized_half_vector(toward, ray)))**2
        return q, old, new

    actual, modeled = compare(cpu_ray), compare(reduced)
    assert actual[0] < LEGACY_FLOOR < modeled[0]
    assert actual[1] == 0. and modeled[1] - actual[1] > .15
    assert min(actual[2], modeled[2]) > 1e-7
    assert abs(actual[2] - modeled[2]) < 1e-8


def test_edit_saved_stock_effects_roundtrips_and_uses_actual_halo(tmp_path):
    import json
    import pytest
    from nw08_editor import GraphEditorSession

    source = _write_stock_graph(tmp_path / "inside-exit.nwgraph")
    editor = GraphEditorSession.open(source)
    stock_bytes = source.read_bytes()
    plain = _oracle(editor.document)
    controls = json.loads(editor.document.nodes["film"].params["production"][0])
    for radius in (0, 1):
        controls["effects"] = {
            "bloom": {"radius": radius, "threshold": .25, "intensity": .25},
            "tonemap": {"operator": "reinhard", "exposure": 1., "gamma": 2.},
        }
        edit = editor.set_parameter("film", "production", json.dumps(controls, separators=(",", ":"), sort_keys=True))
        assert edit.valid and edit.semantic_digest != edit.previous_semantic_digest
        target = tmp_path / f"radius-{radius}.nwgraph"
        editor.save(target)
        reopened = GraphEditorSession.open(target)
        assert reopened.semantic_digest == editor.semantic_digest
        after = _oracle(reopened.document)
        for x, y in (CENTER, (959, 0)):
            region = (max(0, x - radius), max(0, y - radius), x + radius + 1, y + radius + 1)
            neighbors, _, _ = plain.sample(1800, region)
            rgb, depth, _ = plain.sample(1800, (x, y, x + 1, y + 1))
            count = len(neighbors) // 4
            assert count == (1 if radius == 0 else (6 if y == 0 else 9))
            assert all(math.isfinite(v) for v in neighbors)
            accum = [0.] * 3
            for i in range(0, len(neighbors), 4):
                value = neighbors[i:i + 3]
                weight = .25 * max(0., _dot(value, (.2126, .7152, .0722)) - .25)
                for c in range(3):
                    accum[c] += value[c] * weight
            bloom = [v + a / count for v, a in zip(rgb[:3], accum, strict=True)]
            expected = [math.sqrt(v / (1. + v)) for v in bloom]
            result, actual_depth, _ = after.sample(1800, (x, y, x + 1, y + 1))
            assert result[:3] == pytest.approx(expected, abs=1e-10)
            assert result[3] == 1.0 and actual_depth == depth
            assert abs(result[0] - rgb[0]) > .05
    assert source.read_bytes() == stock_bytes
