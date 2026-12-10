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

# R3: two finite stock emitters, not a directional light. The frozen authored
# positions are from the neutral inside-exit control, not the Candytron scene.
_R3_DIRECTION = (.0009268713765777647, .0009259251528419554, .9999991655349731)


def _saved_r3_control(tmp_path, mode):
    import hashlib
    from nw08_editor import GraphEditorSession
    from nw13_film import import_graph

    geometry = {"format": "nw13.geometry", "schema_version": 1,
                "root": {"id": "receiver", "operator": "nw.geom.box", "version": "1.0.0",
                         "parameters": {"half_extents": [2, 2, .8]}},
                "budget": {"max_depth": 8, "max_evaluation_steps": 65536,
                           "max_generated_primitives": 16, "max_memory_bytes": 1048576,
                           "max_nodes": 32, "max_repetition_instances": 16}}
    scene = {
        "format": "nw13.scene", "version": 1, "tick_rate_hz": 48000, "duration_ticks": 4800,
        "bounds": {"minimum": [-30] * 3, "maximum": [30] * 3},
        "materials": [{"id": "sample", "base_color": [1] * 4, "emission": [0] * 3,
                       "metallic": 0, "roughness": 1, "specular": 1}],
        "lights": [
            {"id": "witness_point", "type": "point", "range": 16., "intensity": 12.,
             "color": [1., .75, .5], "position": [.004939119350046969, .004935334455103748, 5.330161213374751]},
            {"id": "role_proxy", "type": "point", "range": 32., "intensity": 400.,
             "color": [.5, .75, 1.], "position": [.019769061375291205, .019750136900575036, 21.33014786193432]}],
        "objects": [{"id": "receiver", "geometry": "receiver", "material": "sample", "parent": None,
                     "transform": {"position": [0] * 3, "rotation": [0, 53.13010235415598, 0],
                                   "scale": [1] * 3}}],
        "cameras": [{"id": "main", "shots": [{"id": "inside", "start_tick": 0, "end_tick": 4800,
                     "position": [0, 0, 0], "target": [0, 0, 1], "up": [0, 1, 0],
                     "projection": {"aspect": 16 / 9, "fov_degrees": 90, "near": .01, "far": 8}}]}],
        "cuts": [], "cues": [{"id": name, "tick": tick}
                             for name, tick in (("point_only", 0), ("role_only", 1200), ("mixed", 2400))],
    }
    effects = {"bloom": {"radius": 0, "threshold": 1., "intensity": 0.}} if mode == "raw" else {
        "bloom": {"radius": {"r0": 0, "r1": 1}[mode], "threshold": .25, "intensity": .25},
        "tonemap": {"operator": "reinhard", "exposure": 1., "gamma": 2.}}
    production = {
        "rendering": {"work_profile": "production-v1", "width": 1920, "height": 1080,
                      "max_steps": 192, "max_distance": 8., "epsilon": .001, "samples": 1,
                      "shadows": False, "reflection_bounces": 0, "miss_radiance": [.01] * 3},
        "effects": effects, "flashes": [
            {"cue": cue, "light": light, "duration_ticks": 1200}
            for cue, light in (("point_only", "witness_point"), ("role_only", "role_proxy"),
                               ("mixed", "witness_point"), ("mixed", "role_proxy"))],
    }
    source = tmp_path / f"{mode}.nwgraph"
    source.write_text(import_graph(geometry, scene, production, source_name=str(source)),
                      encoding="utf-8", newline="\n")
    saved = tmp_path / f"saved-{mode}.nwgraph"
    GraphEditorSession.open(source).save(saved)
    # Bind the actual R3 inputs, including the separately clipped bloom graph;
    # rendering a hand-written approximation that merely looks similar is not sufficient.
    digest = {"raw": "e2ff76f91a320d878b8364d9b34978070879bf9097bc45d05bac5b575833cad2",
              "r0": "b2d4d689abd7240702dd42dc1e4ae92db3b9e42d3ca3cd6a43c0b729079b6dd6",
              "r1": "272093cb66227080f9473895ced3ea850272ed01ae233404262af1303b243dd3"}
    roundtrip = tmp_path / f"reopened-{mode}.nwgraph"
    GraphEditorSession.open(saved).save(roundtrip)
    assert saved.read_bytes() == roundtrip.read_bytes()
    assert hashlib.sha256(saved.read_bytes()).hexdigest() == digest[mode]
    return saved


def test_reopened_r3_stock_points_windows_effects_and_reentry(tmp_path):
    import pytest
    from nw08_editor import GraphEditorSession

    # Center red under two active lights and the independently clipped top-edge pixel.
    for mode, mixed_red, edge_red in (("raw", .42031120, .30747874), ("r0", .55004665, .48645329),
                                      ("r1", .54762432, .48645606)):
        saved = _saved_r3_control(tmp_path, mode)
        player = _oracle(GraphEditorSession.open(saved).document)
        assert [light.type for light in player.scene.lights.values()] == ["point", "point"]
        expected = {}
        for tick in (0, 1199, 1200, 2399, 2400, 3599, 3600, 4799, 2400, 0):
            rgb, depth, _ = player.sample(tick, (959, 539, 960, 540))
            assert rgb[3] == (2. if mode == "raw" else 1.)
            assert depth == pytest.approx([1.33016455], abs=2e-8, rel=0.)
            key = tick // 1200
            if key in expected:
                assert (tuple(rgb), tuple(depth)) == expected[key]
            else:
                expected[key] = (tuple(rgb), tuple(depth))
        assert len({record[0][:3] for record in expected.values()}) == 4
        if mode == "raw":
            # Make the role labels observable (distinct spectra and attenuation),
            # not just four unequal values that could have their labels swapped.
            for window, red in enumerate((.36697060, .11834060, .42031120, .065)):
                assert expected[window][0][0] == pytest.approx(red, abs=1e-8, rel=0.)
        assert expected[2][0][0] == pytest.approx(mixed_red, abs=1e-8, rel=0.)
        edge, _, _ = player.sample(2400, (960, 0, 961, 1))
        assert edge[0] == pytest.approx(edge_red, abs=1e-8, rel=0.)
        for tick in (2400, 0):
            fresh = _oracle(GraphEditorSession.open(saved).document)
            rgb, depth, _ = fresh.sample(tick, (959, 539, 960, 540))
            assert (tuple(rgb), tuple(depth)) == expected[tick // 1200]


def _reduced_r3_exit():
    # One interior ray, unit-scale rigid Y rotation. The local +Z plane is
    # the nearest box face throughout this march. This reduced scalar control
    # is not an invocation of the compiled Common shader.
    f = _f32
    ray = _reduced_common_ray(*CENTER, 1920, 1080)
    local_dir = (f(f(f(.6) * ray[0]) - f(f(.8) * ray[2])), ray[1],
                 f(f(f(.8) * ray[0]) + f(f(.6) * ray[2])))
    t = f(.01)  # near plane; bounds contain the eye
    for _ in range(192):
        local = tuple(f(d * t) for d in local_dir)
        margins = tuple(f(f(extent) - abs(x)) for x, extent in zip(local, (2., 2., .8), strict=True))
        assert 0. <= margins[2] == min(margins)
        if margins[2] <= f(.001):
            return ray, tuple(f(d * t) for d in ray)
        t = f(t + f(f(.95) * margins[2]))
    raise AssertionError("independent inside-exit box march did not converge")


def test_r3_independent_point_and_direction_straddle_old_cutoff(tmp_path):
    import pytest
    from nw08_editor import GraphEditorSession

    player = _oracle(GraphEditorSession.open(_saved_r3_control(tmp_path, "raw")).document)
    _, _, hit, cpu_ray = _observe(player, 2400, CENTER)
    reduced_ray, reduced_hit = _reduced_r3_exit()
    assert hit.object_id == "receiver" and hit.normal == pytest.approx(FACE_NORMAL, abs=1e-10)
    assert reduced_hit == pytest.approx((.001231615082, .001231597387, 1.330164551735), rel=0., abs=5e-11)
    assert reduced_hit != hit.position
    point = player.scene.lights["witness_point"]

    def terms(toward, ray):
        to, view = tuple(map(_f32, toward)), tuple(map(_f32, ray))
        diff = tuple(_f32(a - b) for a, b in zip(to, view, strict=True))
        q = max(map(abs, diff))
        assert _dot(FACE_NORMAL, to) > .6007
        old = .25 * max(0., _dot(FACE_NORMAL, _unit(diff)))**2 if q > LEGACY_FLOOR else 0.
        smooth = .25 * max(0., _dot(FACE_NORMAL, regularized_half_vector(to, view)))**2
        return q, old, smooth

    records = []
    for ray, position in ((cpu_ray, hit.position), (reduced_ray, reduced_hit)):
        # Only the authored light position is shared. Reconstruct the displacement,
        # valid point range and normalized point direction from this arm's own hit.
        delta = tuple(a - b for a, b in zip(point.position, position, strict=True))
        distance = math.hypot(*delta)
        assert .001 < distance < point.range and abs(distance - 4.000000095) < 2e-9
        records.append((terms(_unit(delta), ray), terms(_R3_DIRECTION, ray)))
    for (cpu, reduced), target in zip(zip(*records, strict=True),
                                      (1.56223e-7, 1.54719e-7), strict=True):
        assert cpu[0] < LEGACY_FLOOR < reduced[0]
        assert cpu[1] == 0. and reduced[1] > .15
        assert cpu[2] == pytest.approx(1.50213e-7, rel=3e-5, abs=0.)
        assert reduced[2] == pytest.approx(target, rel=3e-5, abs=0.)


def _modeled_common_grayscale_window(image, x, y, radius, threshold, gain):
    """3x3 grayscale test model of film.hlsl's bloom loop; not executed DXIL."""
    def rounded(value):
        try:
            return _f32(value)
        except OverflowError:
            return math.copysign(math.inf, value)

    # Model one explicit binary32 dot schedule. This is not a claim about
    # compiler contraction, physical arithmetic or the admission of a graph.
    prefixes = []
    terms = []
    total = 0.
    for ny in range(max(0, y - radius), min(3, y + radius + 1)):
        for nx in range(max(0, x - radius), min(3, x + radius + 1)):
            rgb = image[(ny * 3 + nx) * 4: (ny * 3 + nx) * 4 + 3]
            assert rgb[0] == rgb[1] == rgb[2]
            products = [rounded(rounded(c) * v) for c, v in zip((.2126, .7152, .0722), rgb)]
            luminance = rounded(rounded(products[0] + products[1]) + products[2])
            term = rounded(rgb[0] * max(rounded(luminance - threshold), 0.))
            terms.append(term)
            total = rounded(total + term)
            prefixes.append(total)
    color = image[(y * 3 + x) * 4]
    return terms, prefixes, rounded(color + rounded(total * rounded(gain / len(prefixes))))


def test_radius_one_bloom_eighth_prefix_is_first_nonfinite_only_in_full_window():
    from nw13_production import _tone_image

    p = float(3 * 2**61)
    frame = [p, p, p, 1.] * 9
    word = lambda value: struct.unpack("<I", struct.pack("<f", value))[0]
    assert word(p) == 0x5ec00000
    for gain, cpu_word in ((2.**-64, 0x5f040000), (0., 0x5ec00000)):
        def stock(radius, threshold):
            return _tone_image({"effects": {"bloom": {"radius": radius, "threshold": threshold,
                                                      "intensity": gain}}}, frame, 3, 3)

        cpu = stock(1, 0.)
        for x, y, taps in ((0, 0, 4), (1, 0, 6), (1, 1, 9)):
            offset = 4 * (3 * y + x)
            assert all(word(c) == cpu_word for c in cpu[offset:offset + 3])
            terms, prefixes, modeled = _modeled_common_grayscale_window(frame, x, y, 1, 0., gain)
            assert len(prefixes) == taps
            assert all(word(term) == 0x7e100000 for term in terms)
            assert word(prefixes[3]) == 0x7f100000
            if taps >= 6:
                assert word(prefixes[5]) == 0x7f580000
            if taps < 9:
                assert all(math.isfinite(v) for v in prefixes)
                assert word(modeled) == cpu_word
            else:
                assert all(math.isfinite(v) for v in prefixes[:7])
                assert word(prefixes[6]) == 0x7f7c0000
                assert prefixes[7:] == [math.inf, math.inf]
                # The rejection belongs to the prefix, before gain and output.
                if gain:
                    assert modeled == math.inf
                else:
                    assert math.isnan(modeled)  # Do not constrain the NaN bits.

        for radius, threshold, expected in ((0, 0., cpu_word), (1, p, word(p))):
            control = stock(radius, threshold)
            terms, prefixes, modeled = _modeled_common_grayscale_window(frame, 1, 1, radius, threshold, gain)
            assert len(prefixes) == (1 if radius == 0 else 9)
            assert all(math.isfinite(v) for v in prefixes)
            assert all(word(v) == expected for v in (*control[16:19], modeled))
            if threshold == p:
                assert all(term == 0. for term in terms)


def test_stock_clipped_divisors_and_legacy_bloom_defaults():
    from nw13_production import _tone_image

    # Uniform input cannot by itself expose padding or an incorrect divisor.
    frame = [0., 0., 0., 1.] * 9
    frame[16:19] = [2.] * 3
    assert _tone_image({}, frame, 3, 3) == frame
    effect = {"radius": 1, "threshold": 1., "intensity": .5}
    output = _tone_image({"effects": {"bloom": effect}}, frame, 3, 3)
    for x, y, divisor in ((0, 0, 4), (1, 0, 6), (1, 1, 9)):
        i = 4 * (y * 3 + x)
        # One nonzero lobe: 2 * (.5 * (2 - 1)) == 1.
        assert output[i:i + 3] == [frame[i] + 1. / divisor] * 3
        terms, _, modeled = _modeled_common_grayscale_window(frame, x, y, 1, 1., .5)
        # Common accumulates the unscaled 2; only the final multiplier carries .5.
        assert len(terms) == divisor and terms.count(2.) == 1
        assert modeled == _f32(frame[i] + _f32(1. / divisor))

    # A radius-2 corner reaches the center of this 5x5 image at 9 taps:
    # radius 1 misses it, and radius >=3 dilutes it across a larger window.
    explicit = {"radius": 2, "threshold": .7, "intensity": .3}
    for value in (1., 2.):
        impulse = [0., 0., 0., 1.] * 25
        impulse[48:51] = [value] * 3
        defaulted = _tone_image({"effects": {"bloom": {}}}, impulse, 5, 5)
        assert defaulted == _tone_image({"effects": {"bloom": explicit}}, impulse, 5, 5)
        assert defaulted[:3] == [value * ((value - .7) * .3) / 9] * 3
