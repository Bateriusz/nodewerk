"""Independent arithmetic and rejection checks for grouped raster values."""

from copy import deepcopy
from dataclasses import replace
from fractions import Fraction
from hashlib import sha256
from pathlib import Path
import struct
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import nw06_raster_affine as affine
import nw06_raster_noise as noise
import nw06_retained_mesh as retained_mesh
from test_nw06_raster_spatial_package import native_reader
from test_nw06_retained_wire import retained_public_reader


CUTS = ((0, 349083, 174542, 0x080000, 0x180000), (349083, 366810, 1858595, 0x553000, 0x560000),
        (366810, 379082, 1907685, 0x577000, 0x580000))


def transform():
    fields = ("local_begin", "local_end", "master_begin", "cut_begin_q16", "cut_end_q16")
    return {"version": 3, "clock": {"numerator": 147, "denominator": 160, "samples_per_beat": 20045},
            "windows": [dict(zip(fields, row, strict=True)) for row in CUTS],
            "stages": [{"scale": [1, .75, .5], "rotation_turns": [0, 0, 0],
                        "translation": [0, 22925 / 65536, 0],
                        "tracks": [{"channel": "transform.position", "start_q16": [-11008, 14080, 0],
                                    "end_q16": [5632, -18432, 0]},
                                   {"channel": "transform.rotation", "start_q16": [0, -3328, 0],
                                    "end_q16": [256, 5120, 0]}]}]}


def gradient():
    return {"version": 2, "width": 256, "height": 256,
            "base": {"type": "gradient_noise2d", "algorithm": "genthree_cubic_v1", "frequency": 2,
                     "octaves": 3, "fadeoff": .5, "seed": 0, "low_rgba8": [0, 0, 0, 255],
                     "high_rgba8": [244, 216, 179, 255]},
            "layers": [{"type": "glow_rect", "center": [-2, -2], "radius": [0, 0], "half_size": [0, 0],
                        "rgba8": [0, 0, 0, 0], "alpha": 0, "power": 0}]}


def test_affine_reconstructs_fractional_occurrences_and_resets_after_last_cut():
    source = transform()
    model = affine.read(source, 379082, "transform")
    for first, last, anchor, lo, hi in CUTS:
        for tick in (first, (first + last) // 2, last - 1):
            master = tick - first + anchor
            beat = ((master * 147 // 160) * 65536) // 20045
            expected_phase = int(Fraction((beat - lo) * 65536, hi - lo))
            assert model.phase(tick) == expected_phase
            row, = model.evaluate(tick)
            translation = source["stages"][0]["translation"]
            for i, (start, end) in enumerate(zip((-11008, 14080, 0), (5632, -18432, 0), strict=True)):
                expected = round(Fraction(start * 65536 + (end - start) * expected_phase, 65536))
                assert row["translation"][i] == translation[i] + expected / 65536
    assert model.phase(379082) is None
    assert model.evaluate(379082)[0]["translation"] == (0, 22925 / 65536, 0)
    assert tuple(affine.interpolate(a, b, 32768) for a, b in ((-2, -1), (-1, 0), (0, 1), (1, 2))) == (-2, 0, 0, 2)


@pytest.mark.parametrize("mutation,why", [
    (lambda raw: raw["windows"][1].__setitem__("master_begin", 1858596), "half-open"),
    (lambda raw: raw["windows"][1].__setitem__("local_begin", 349082), "disjoint"),
    (lambda raw: raw["stages"][0]["tracks"][1].__setitem__("channel", "transform.position"), "repeated"),
    (lambda raw: raw["stages"][0].__setitem__("translation", [64, 0, 0]), "tracked translation"),
], ids=["wrong-origin", "overlap", "duplicate-track", "outside-bound"])
def test_affine_rejects_unrepresentable_source(mutation, why):
    raw = transform()
    mutation(raw)
    with pytest.raises(ValueError, match=why):
        affine.read(raw, 379082, "transform")


def test_gradient_tables_and_truncation_discriminator():
    permutation, gradients = noise.tables()
    assert permutation == retained_mesh.permutation()
    assert sha256(bytes(permutation)).hexdigest() == \
        "c0fa33f2b4322516bd925f679358ac691b2bf9e8eb3abca911928502a9fd46e7"
    assert sha256(b"".join(struct.pack("<2f", *row) for row in gradients)).hexdigest() == \
        "a075f2c3a2c428bc4ba51c2165d616c59bae2eede13e8180834b80693171e0c5"
    expected_factor = 13966.9384765625
    valid, alternate = int(expected_factor), round(expected_factor)
    def channels(factor):
        return tuple((((code << 7) * factor) >> 16) >> 6 for code in (244, 216, 179))
    assert (valid, channels(valid), channels(alternate)) == (13966, (103, 92, 76), (104, 92, 76))
    assert noise.texture_recipe(gradient(), "image")["gradient_noise2d"]["high_rgba8"] == (244, 216, 179, 255)


def test_gradient_source_has_finite_square_period_and_flat_keeps_rectangular_axes():
    raw = gradient()
    raw["width"] = 128
    with pytest.raises(ValueError, match="equal power-of-two"):
        noise.texture_recipe(raw, "image")
    rectangular = deepcopy(raw)
    rectangular["base"] = {"type": "flat", "rgba8": [0, 0, 0, 255]}
    image = noise.texture_recipe(rectangular, "image")
    assert (image["width"], image["height"]) == (128, 256)
    raw = gradient()
    raw["base"]["frequency"] = 7
    with pytest.raises(ValueError, match="octaves"):
        noise.texture_recipe(raw, "image")


def grouped_document():
    """Editable neutral section and panel through the standard graph parser."""
    import json
    import nw03_compiler as compiler
    from test_nw06_section_surface import spindle

    base = Path(__file__).resolve().parents[1] / "fixtures/graphs/nw03_math_noise.nwgraph"
    document, diagnostics = compiler.parse_graph_text(base.read_text())
    assert not diagnostics
    document.settings.update(nw06_output_width="96", nw06_output_height="96",
                             nw06_frame_step_numerator="800", nw06_frame_step_denominator="1")
    document.nodes.clear()

    def node(name, operator, version, frequency, residency, params=None, inputs=None):
        document.nodes[name] = compiler.GraphNode(
            name, operator, f"{version}.0.0", frequency, residency,
            params or {}, {port: (source, "out") for port, source in (inputs or {}).items()})

    def json_value(value):
        return [json.dumps(value, separators=(",", ":"))]

    def numeric(*value):
        return [str(x) for x in value]

    node("section", "nw.mesh.section_surface", 1, "initialization", "logical", {"recipe": json_value(spindle())})
    node("section_gpu", "nw.residency.generate_mesh", 1, "initialization", "gpu", inputs={"mesh": "section"})
    node("panel", "nw.mesh.box", 1, "initialization", "logical", {
        "tessellation": numeric(1, 1, 1), "scale": numeric(.8, 2, .25), "translation": numeric(.25, 0, 0)})
    node("panel_subdivide", "nw.mesh.subdivide", 1, "initialization", "logical", {
        "iterations": numeric(0), "alpha": numeric(1), "normals": ["smooth_sine"]}, {"mesh": "panel"})
    node("panel_gpu", "nw.residency.generate_mesh", 1, "initialization", "gpu", inputs={"mesh": "panel_subdivide"})
    static = {"version": 1, "clock": {"numerator": 147, "denominator": 160, "samples_per_beat": 20045, "event_beats": 24},
              "stages": [{"scale": [1, 1, 1], "rotation_turns": [0, 0, 0], "translation": [0, 0, 0]}]}
    for name, recipe in (("actor", transform()), ("panel", static)):
        node(name + "_motion", "nw.scene.affine", recipe["version"], "initialization", "cpu", {"transforms": json_value(recipe)})
        node(name + "_scene", "nw.residency.generate_instances", 1, "initialization", "gpu",
             inputs={"scene": name + "_motion"})
    node("camera", "nw.camera.fixed", 1, "frame", "cpu", {
        "position": numeric(0, .5, -6), "euler_radians": numeric(0, 0, 0), "projection_scale": numeric(2.5, 2.5),
        "near": numeric(.125), "far": numeric(256)})
    node("light", "nw.light.point", 2, "frame", "cpu", {
        "position": numeric(5, 8, 12), "diffuse": numeric(1, 1, 1), "ambient": numeric(0, 0, 0),
        "range": numeric(64), "amplitude": numeric(1), "attenuation": numeric(1, 0, 0), "specular": numeric(1, .5, .25)})
    base = gradient()
    smooth = {"version": 2, "width": 2, "height": 2, "base": {"type": "flat", "rgba8": [0, 0, 192, 0]},
              "layers": [{**base["layers"][0], "center": [0, 0], "alpha": 1.5, "rgba8": [0, 0, 161, 255]}]}
    panel = {"version": 1, "width": 2, "height": 2, "base_rgba8": [192, 40, 176, 255], "layers": base["layers"]}
    for name, recipe, coordinate, blend, shift in (
            ("noise", base, "uv0", "replace", (19.5/256, .5/256, 0)),
            ("blue", smooth, "uv0", "smooth", (.25, .25, 0)),
            ("purple", panel, "camera_normal", "replace", (.25, .25, 0))):
        node(name, "nw.texture.layered", recipe["version"], "initialization", "logical", {"recipe": json_value(recipe)})
        node(name + "_gpu", "nw.residency.generate_texture", 1, "initialization", "gpu", inputs={"texture": name})
        params = {"coordinates": [coordinate], "uv_scale": numeric(0, 0, 0), "uv_rotation": numeric(0, 0, 0),
                  "uv_translation": numeric(*shift), "diffuse": numeric(0, 0, 0), "ambient": numeric(0, 0, 0),
                  "emissive": numeric(1, 1, 1), "depth": ["read_write"], "cull": ["back"], "blend": [blend]}
        if recipe["version"] == 2:
            params.update(specular=numeric(0, 0, 0), specular_power=numeric(0), specular_mode=["off"])
        inputs = {"texture": name + "_gpu"}
        if name == "blue":
            inputs["previous"] = "noise_mat"
        node(name + "_mat", "nw.material.raster_pass", recipe["version"], "frame", "cpu", params, inputs)
    node("render", "nw.render.raster_passes", 4, "frame", "gpu", {
        "duration_ticks": numeric(379082), "content_aspect": numeric(1, 1)},
        {"camera": "camera", "light": "light", "mesh": "section_gpu", "scene": "actor_scene", "material": "blue_mat",
         "mesh_aux": "panel_gpu", "scene_aux": "panel_scene", "material_aux": "purple_mat"})
    node("present", "nw.render.present", 1, "frame", "gpu")
    document.nodes["present"].inputs = {"image": ("render", "image")}
    return document


def test_grouped_lowerer_keeps_draw_order_distinct_from_shared_bank_order():
    import nw03_compiler as compiler
    import nw06_raster as raster

    document = grouped_document()
    text = compiler.emit_semantic_graph_text(document)
    saved, diagnostics = compiler.parse_graph_text(text)
    assert not diagnostics
    scene = raster.read(saved)
    leaf = raster.lower_program(saved)
    assert len(leaf.shaders) == 25
    table = leaf.parameters[-1]
    assert (table.type, table.parameter_id, table.name) == ("raster_parts_v3", 24, "nw.buffer.init.24")
    assert struct.unpack_from("<4I", table.value) == (0x33545052, 1, 3, 24)
    rows = tuple(struct.iter_unpack("<16I", table.value[16:]))
    assert [row[-1] for row in rows] == [0, 0, 1]
    assert [row[4:8] for row in rows] == [(36, scene.primary.surface.index_count, 8, scene.primary.surface.vertices)] * 2 + [(0, 36, 0, 8)]
    assert [row[1] for row in rows] == [40, 40, 41]
    assert [row[14] for row in rows] == [50, 51, 52]
    assert sum(op.opcode == "frame.set_render_targets" for op in leaf.frame_body) == 1
    assert [op.operands[0].value for op in leaf.frame_body if op.opcode == "frame.execute_indirect"] == [40, 40, 41]
    assert [role.generated.entry_point for role in leaf.shaders[:5]] == [
        "RasterSeedCS", "RasterMeshCS", "RasterInstanceCS", "RasterSectionCS", "RasterInstanceCS"]
    assert [op.operands[-1].value & 3 for op in leaf.initialization if op.opcode == "init.create_graphics_pipeline_state"] == [0, 2, 0]


@pytest.mark.parametrize("port,producer", [("scene_aux", "actor_scene"), ("mesh", "panel_gpu"), ("material_aux", "blue_mat")])
def test_grouped_source_rejects_repeated_or_swapped_producers(port, producer):
    import nw06_raster as raster

    document = grouped_document()
    document.nodes["render"].inputs[port] = producer, "out"
    with pytest.raises(ValueError, match="repeated|unexpected"):
        raster.read(document)


@pytest.mark.parametrize("alpha,word,code", [(0,24574,191), (1,20606,160), (1.5,8318,64), (2,-3970,224)])
def test_layered_v2_keeps_independent_signed_coefficients(alpha, word, code):
    import nw06_raster as raster

    def reference(previous, target, weight):
        divide = int(weight * 32768)
        a, b = max(-32768, min(32767, 32768-divide)), max(-32768, min(32767, divide))
        mixed = ((previous * a) // 65536 + (target * b) // 65536) * 2
        return struct.unpack("<h", struct.pack("<H", mixed % 65536))[0]

    raw = gradient()
    raw["layers"][0]["alpha"] = alpha
    assert noise.texture_recipe(raw, "image")["layers"][0]["alpha"] == alpha
    assert reference(192 << 7, 161 << 7, alpha) == word and ((word >> 7) & 255) == code
    signed = reference(255 << 7, 0, 1.5)
    assert signed == -16320 and reference(signed, 64 << 7, .5) == -4064
    assert reference(signed & 65535, 64 << 7, .5) == 28704
    assert reference(((signed >> 7) & 255) << 7, 64 << 7, .5) == 12288
    if alpha > 1:
        legacy = {"version": 1, "width": 256, "height": 256, "base_rgba8": [0,0,0,0], "layers": raw["layers"]}
        with pytest.raises(ValueError, match="alpha"):
            raster.texture_recipe(legacy, "image")


@pytest.mark.parametrize("alpha", [-.01, 2.01, False, float("inf")])
def test_layered_v2_rejects_bad_alpha(alpha):
    raw = gradient()
    raw["layers"][0]["alpha"] = alpha
    with pytest.raises(ValueError, match="alpha"):
        noise.texture_recipe(raw, "image")


def test_grouped_package_readers_validate_the_complete_shared_bank(request, tmp_path, monkeypatch):
    import nw06_raster as raster
    import nwp_package as wire
    from test_nw06_raster_spatial_package import STAGES, make_dxil_container, op, reject, roundtrip, with_capability

    reader = request.getfixturevalue("native_reader" if sys.platform == "win32" else "retained_public_reader")
    leaf = raster.lower_program(grouped_document())
    shaders = [wire.ShaderRecord(role.shader_id, role.generated.entry_point, role.generated.target,
        make_dxil_container(shader_type=STAGES[role.generated.target]), role.root_signature_id,
        role.generated.family, *role.generated.thread_group) for role in leaf.shaders]
    package = with_capability(wire.NwpPackage(
        capability=wire.CapabilityRecord(compiler_fingerprint="sha256:v1:" + "1" * 64),
        resources=list(leaf.resources), parameters=list(leaf.parameters),
        root_signatures=list(leaf.roots), initialization=list(leaf.initialization),
        frame=[*leaf.frame_body, op("frame.present", ("resource_ref", 2))], shaders=shaders, flags=0))
    plan = roundtrip(reader, tmp_path, package)
    assert {13,14,24,30,31,40,41,50,51,52} <= plan.keys()
    table = package.parameters[-1]
    for name, row, column, value in (("foreign-table", 0, 0, 25), ("wrong-owner", 1, 15, 1),
                                       ("overlap", 0, 6, 0), ("wrong-material", 1, 14, 50),
                                       ("stale-root", 1, 13, leaf.roots[-1].root_signature_id)):
        raw = bytearray(table.value)
        off = 12 if name == "foreign-table" else 16 + row*64 + column*4
        struct.pack_into("<I", raw, off, value)
        changed = replace(package, parameters=[*package.parameters[:-1], replace(table, value=bytes(raw))])
        reject(reader, tmp_path, changed, monkeypatch, name)
    section_shader = next(record.shader_id for record in shaders if record.entry_point == "RasterSectionCS")
    at = next(i for i, row in enumerate(package.initialization)
              if row.opcode == "init.dispatch" and row.operands[-1].value == section_shader)
    reject(reader, tmp_path, replace(package, initialization=[*package.initialization[:at-3],
           *package.initialization[at+1:]]), monkeypatch, "missing-section-writer")
