"""Source6 independent lighting on the unchanged RDL5 motion bank."""
from copy import deepcopy
import hashlib
from itertools import product
import json
from pathlib import Path
import struct
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import nw03_compiler as compiler
import nw06_retained as retained
import nw06_retained_contract as contract
import nw06_retained_layout as abi

FIXTURES = ROOT / "fixtures/graphs/channels15"
FROZEN = {
    "neutral-two-point.nwgraph": "b00288bd45e50fea9b0a907b64370aa856572631d3eeab7732d3f1c8b6f0c0e4",
    "neutral-two-point-edited.nwgraph": "46323b8d3a1166aea7c05da5e99fc8fd3b986e3012b38b7e5f4ef6c0443f326e",
    "bwsquare-two-point-source.nwgraph": "7758b5b2d2387c8146c4cff3473fe85f6713473f16f6e43ac54222611a1f7f44",
    "two-light-spec.json": "c6795182b4c1695b8fe38a392ab995af5cb271a180b0217aa50bd6c0ce66fd6b",
}


def graph(name="neutral-two-point"):
    return compiler.load_graph(FIXTURES / (name + ".nwgraph"))


def lights(document):
    return json.loads(document.nodes["render"].params["lights"][0])


def set_lights(document, rows):
    document.nodes["render"].params["lights"] = [json.dumps(rows)]


def test_exact_r2_sources_numeric_controls_and_narrowed_native_selection():
    assert {name: hashlib.sha256((FIXTURES / name).read_bytes()).hexdigest() for name in FROZEN} == FROZEN
    spec = json.loads((FIXTURES / "two-light-spec.json").read_bytes())
    assert len(spec["pixel_controls"]) == 4 and sum(len(g["pixels"]) for g in spec["pixel_controls"]) == 48
    assert all(g["tolerance_codes"] == 2 for g in spec["pixel_controls"])
    assert (spec["native_total_frames"], spec["native_total_sessions"]) == (16, 10)
    assert [g["source"] for g in spec["native_captures"]] == [
        "neutral-two-point", "neutral-two-point-edited", "neutral-two-point-edited"]
    variants = {r["variant"] for r in spec["negative_controls"]}
    assert variants == {"omit_first", "omit_second", "force_all_shadow", "force_none_shadow",
                        "swap_shadow_flags", "first_directional", "second_directional"}
    for name in ("neutral-two-point", "neutral-two-point-edited"):
        assert all(r["max_delta"] >= 134 and r["rejects"] for r in spec["negative_controls"] if r["source"] == name)


@pytest.mark.parametrize("name,count", [("neutral-two-point", 58), ("neutral-two-point-edited", 58),
                                        ("bwsquare-two-point-source", 64)])
def test_source6_lowers_to_existing_wire5_without_more_draws_or_resources(name, count):
    document = graph(name)
    assert not compiler.validate_graph_document(document)
    assert retained.read(document).version == 5
    leaf = retained.lower_program(document)
    assert (len(leaf.resources), len(leaf.roots), len(leaf.shaders)) == (40, 10, count)
    table, = [row for row in leaf.parameters if row.type == abi.V5_TABLE_TYPE]
    assert len(table.value) == 2080 and struct.unpack_from("<3I", table.value) == (abi.V5_DRAW_MAGIC, 5, 16)
    assert sum(row.opcode == "frame.execute_indirect" for row in leaf.frame_body) == 16
    assert sum(row.generated.entry_point == "RetainedShadowVS" for row in leaf.shaders) == 12
    if name.startswith("neutral"):
        assert sum(row.opcode == "init.dispatch" for row in leaf.initialization) == 25


CASES = [(a, b, x, y) for a, b in product(("directional", "point"), repeat=2)
         for x, y in product((False, True), repeat=2)]


@pytest.mark.parametrize("first,second,shadow_a,shadow_b", CASES)
def test_both_slots_independently_choose_kind_and_shadow_without_sorting(first, second, shadow_a, shadow_b):
    document = graph(); data = lights(document)
    for row, kind, enabled in zip(data["rows"], (first, second), (shadow_a, shadow_b), strict=True):
        row.update(kind=kind, shadow=enabled)
    set_lights(document, data)
    assert not compiler.validate_graph_document(document)
    scene = retained.read(document)
    assert [(r["id"], r["kind"], r["shadow"]) for r in scene.lights["rows"]] == [
        (11, first, shadow_a), (47, second, shadow_b)]
    roles = [r for r in retained.lower_program(document).shaders if r.generated.entry_point == "RetainedLightPS"]
    assert [r.shader_id for r in roles] == [2027, 2029]
    for role, kind, enabled in zip(roles, (first, second), (shadow_a, shadow_b), strict=True):
        text = role.generated.hlsl
        assert ("ShadowLoad" in text) is enabled
        assert ("Texture2D<float> Shadow0:register(t2)" in text) is enabled
        assert ("*Visible(i.world)" in text) is enabled
        assert ("*1.0),0)" in text) is not enabled
        assert ("-i.world)" in text) is (kind == "point")
        assert "Buffer<uint> Attenuation:register(t1)" in text


def test_shadow_only_edit_changes_exact_two_pixel_roles_and_no_owned_program():
    before = retained.lower_program(graph())
    after = retained.lower_program(graph("neutral-two-point-edited"))
    for field in ("resources", "parameters", "roots", "initialization", "frame_body"):
        assert getattr(before, field) == getattr(after, field)
    changes = []
    for a, b in zip(before.shaders, after.shaders, strict=True):
        assert (a.shader_id, a.root_signature_id, a.generated.entry_point, a.generated.target, a.generated.family) == (
            b.shader_id, b.root_signature_id, b.generated.entry_point, b.generated.target, b.generated.family)
        if a.generated.hlsl != b.generated.hlsl:
            changes.append((a.shader_id, a.generated.entry_point))
    assert changes == [(2027, "RetainedLightPS"), (2029, "RetainedLightPS")]


def test_old_v5_directional_point_all_shadow_policy_remains_byte_identical():
    current = graph(); data = lights(current)
    data["rows"][0]["kind"] = "directional"
    for row in data["rows"]: row["shadow"] = True
    set_lights(current, data)
    old = deepcopy(current); old.nodes["render"].version = "5.0.0"
    for row in data["rows"]: del row["shadow"]
    set_lights(old, data)
    assert not compiler.validate_graph_document(old)
    assert retained.lower_program(current) == retained.lower_program(old)
    for row in data["rows"]: row["shadow"] = True
    set_lights(old, data)
    assert compiler.validate_graph_document(old)
    with pytest.raises(ValueError, match="raster lights: expected fields id, kind, rotation_turns, position, rgb, gain, range"):
        retained.read(old)
    for row in data["rows"]: del row["shadow"]
    data["rows"][0]["kind"] = "point"; set_lights(old, data)
    with pytest.raises(ValueError, match="directional then point"):
        retained.read(old)


@pytest.mark.parametrize("case", [
    "missing-shadow", "extra-key", "missing-key", "int-shadow", "zero-shadow", "string-shadow", "null-shadow",
    "rows-object", "rows-empty", "rows-one", "rows-three", "duplicate-id", "zero-id", "large-id", "boolean-id",
    "unknown-kind", "nan", "infinity", "overflow", "subnormal", "numeric-boolean", "position-bound", "rotation-bound",
    "rgb-bound", "gain-bound", "range-bound", "shadow-size", "shadow-near", "shadow-bias", "duplicate-json",
])
def test_new_light_policy_rejects_outside_closed_finite_domain(case):
    document = graph(); data = lights(document); first = data["rows"][0]
    if case == "missing-shadow": del first["shadow"]
    elif case == "extra-key": first["extra"] = 0
    elif case == "missing-key": del first["kind"]
    elif case.endswith("shadow"):
        first["shadow"] = {"int-shadow": 1, "zero-shadow": 0, "string-shadow": "false", "null-shadow": None}[case]
    elif case == "rows-object": data["rows"] = {}
    elif case == "rows-empty": data["rows"] = []
    elif case == "rows-one": data["rows"].pop()
    elif case == "rows-three": data["rows"].append(deepcopy(first))
    elif case == "duplicate-id": first["id"] = data["rows"][1]["id"]
    elif case.endswith("id"): first["id"] = {"zero-id": 0, "large-id": 65536, "boolean-id": True}[case]
    elif case == "unknown-kind": first["kind"] = "spot"
    elif case in ("nan", "infinity", "overflow", "subnormal", "numeric-boolean"):
        first["position"][0] = {"nan": float("nan"), "infinity": float("inf"), "overflow": 1e100,
                                "subnormal": 1e-40, "numeric-boolean": True}[case]
    elif case == "position-bound": first["position"][0] = 4097
    elif case == "rotation-bound": first["rotation_turns"][1] = 17
    elif case == "rgb-bound": first["rgb"][0] = 1.1
    elif case == "gain-bound": first["gain"] = 4.1
    elif case == "range-bound": first["range"] = .5
    elif case == "shadow-size": data["shadow_size"] = 1024
    elif case == "shadow-near": data["shadow_near"] = .6
    elif case == "shadow-bias": data["shadow_bias"] = .002
    elif case != "duplicate-json": raise AssertionError(case)
    set_lights(document, data)
    if case == "duplicate-json":
        document.nodes["render"].params["lights"][0] = document.nodes["render"].params["lights"][0].replace(
            '"shadow": true', '"shadow": true, "shadow": false', 1)
    assert compiler.validate_graph_document(document), case
    with pytest.raises((ValueError, TypeError, OverflowError)):
        retained.read(document)


def test_source_light_rows_keep_authored_order_and_independent_flags():
    rows = retained.read(graph("bwsquare-two-point-source")).lights["rows"]
    assert [(r["id"], r["kind"], r["shadow"]) for r in rows] == [(583, "point", False), (587, "point", True)]
    assert rows[0]["position"] == (4.875, -.25, -20.375) and rows[0]["range"] == 24.875
    assert rows[0]["gain"] == 0.49500003457069397
    assert rows[1]["position"] == (0., 2.375, 0.) and rows[1]["range"] == 7.25


def test_source6_catalog_retains_v5_ports_and_no_unrelated_version_admission():
    from schema_validator import validate_instance
    document = json.loads((ROOT / "schemas/nw06-operator-contracts.v1.json").read_bytes())
    validate_instance(document, json.loads((ROOT / "schemas/nw06-operator-contracts.schema.json").read_bytes()))
    rows = {(r["operator_id"], r["operator_version"]): r for r in document["operators"]}
    before = deepcopy(rows["nw.render.retained_passes", "5.0.0"])
    before["operator_version"] = "6.0.0"
    assert rows["nw.render.retained_passes", "6.0.0"] == before
    # Assembly@6 is now admitted for source16. Its schema and the original
    # renderer@6 ports remain exact; admission is not a blanket version bump.
    assert contract.V6_OPERATORS == {
        "nw.render.retained_passes": contract.V5_OPERATORS["nw.render.retained_passes"],
        "nw.mesh.assembly": contract.OPERATORS["nw.mesh.assembly"],
    }
    assembly = deepcopy(rows["nw.mesh.assembly", "5.0.0"])
    assembly["operator_version"] = "6.0.0"
    assert rows["nw.mesh.assembly", "6.0.0"] == assembly
    for operator in ("nw.mesh.fragments", "nw.texture.render_once"):
        assert (operator, "6.0.0") not in rows
