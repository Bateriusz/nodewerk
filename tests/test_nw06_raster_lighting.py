"""Versioned raster lighting source controls; native pixels have their own owner."""
from copy import deepcopy
import hashlib
import json
import math
from pathlib import Path
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import nw03_compiler as compiler
import nw06_raster as raster
import nw06_raster_shaders as shaders
import nw08_editor as editor

FIXTURES = ROOT / "fixtures/nw06/raster-lighting"


def load(name="neutral-mixed"):
    return compiler.load_graph(FIXTURES / (name + ".nwgraph"))


@pytest.mark.parametrize("name,point,directional", [
    ("neutral-stock-point", True, False), ("neutral-directional", False, True),
    ("neutral-mixed", True, True), ("neutral-reversed", True, True),
    ("source-room-point", True, False), ("source-room-mixed", True, True),
])
def test_real_editable_sources_select_the_declared_light_classes(name, point, directional):
    document = load(name)
    assert compiler.validate_graph_document(document) == []
    scene = raster.read(document)
    assert (scene.light is not None, scene.directional is not None) == (point, directional)
    emitted = compiler.emit_semantic_graph_text(document)
    reopened, diagnostics = compiler.parse_graph_text(emitted)
    assert not diagnostics and raster.read(reopened) == scene
    leaf = raster.lower_program(document)
    assert leaf.shaders and leaf.frame_body
    if not point:
        assert "toLight=" not in shaders.vertex(scene)
        assert "distance2=" not in shaders.vertex(scene)


def test_existing_bunt_and_start004_shader_roles_are_byte_exact():
    for path, baseline in json.loads((FIXTURES / "legacy-shaders.json").read_text()).items():
        source = ROOT / path
        assert hashlib.sha256(source.read_bytes()).hexdigest() == baseline["source_sha256"]
        actual = [{"shader_id": row.shader_id, "entry": row.generated.entry_point,
                   "family": row.generated.family, "source_sha256": row.generated.hlsl_sha256}
                  for row in raster.lower_program(compiler.load_graph(source)).shaders]
        assert actual == baseline["roles"]


def test_generic_directional_v1_keeps_its_instanced_route_and_v2_is_rejected():
    document = compiler.load_graph(ROOT / "fixtures/nw06/procedural_scene.nwgraph")
    assert compiler.validate_graph_document(document) == []
    sun = next(n for n in document.nodes.values() if n.operator_id == "nw.light.directional")
    assert sun.version == "1.0.0"
    sun.version = "2.0.0"
    sun.params.update(ambient=["0", "0", "0"], amplitude=["1"])
    assert any(d["code"] == "invalid_raster_source" for d in compiler.validate_graph_document(document))


def test_v2_point_only_and_swapped_mixed_ports_preserve_the_same_program():
    point = load("neutral-stock-point")
    before = raster.lower_program(point)
    point.nodes["render"].version = "2.0.0"
    after = raster.lower_program(point)
    assert before == after
    mixed = load()
    before = raster.lower_program(mixed)
    inputs = mixed.nodes["render"].inputs
    inputs["light"], inputs["light_aux"] = inputs["light_aux"], inputs["light"]
    assert compiler.validate_graph_document(mixed) == []
    assert raster.lower_program(mixed) == before


@pytest.mark.parametrize("direction,expected", [
    ([0, 0, 1], (0., 0., 1.)), ([0, 0, -7], (0., 0., -1.)),
    ([3, 0, 4], (.6, 0., .8)), ([3e30, 0, 4e30], (.6, 0., .8)),
    ([3e-30, 0, 4e-30], (.6, 0., .8)), ([1e-50, 0, 1], (0., 0., 1.)),
    ([1e-30, 0, 1e30], (0., 0., 1.)),
])
def test_normalization_uses_packed_input_and_finite_scaled_length(direction, expected):
    document = load()
    document.nodes["directional"].params["direction"] = list(map(str, direction))
    actual = raster.read(document).directional["direction"]
    assert actual == pytest.approx(expected, abs=1e-7)
    assert math.hypot(*actual) == pytest.approx(1., abs=1e-7)
    assert all(v == 0 or abs(v) >= 2**-126 for v in actual)
    assert all(math.copysign(1., v) == 1 for v in actual if v == 0)


@pytest.mark.parametrize("parameter,value,reason", [
    ("direction", ["0", "0", "0"], "nonzero packed"),
    ("direction", ["1e-50", "0", "0"], "nonzero packed"),
    ("direction", ["1e-45", "0", "1"], "normal binary32"),
    ("direction", ["inf", "0", "1"], "normal binary32"),
    ("direction", ["nan", "0", "1"], "normal binary32"),
    ("direction", ["1e39", "0", "1"], "outside binary32"),
    ("color", ["1.1", "0", "0"], "packed value outside"),
    ("ambient", ["-0.1", "0", "0"], "packed value outside"),
    ("amplitude", ["4.1"], "packed value outside"),
    ("direction_track", ["[]"], "expected fields"),
])
def test_bad_directional_values_fail_before_lowering(parameter, value, reason):
    document = load()
    document.nodes["directional"].params[parameter] = value
    with pytest.raises(ValueError, match=reason): raster.lower_program(document)
    assert compiler.validate_graph_document(document)


@pytest.mark.parametrize("kind", ["point", "directional"])
def test_duplicate_light_class_cannot_be_hidden_by_distinct_node_ids(kind):
    document = load()
    if kind == "point":
        document.nodes["directional"] = deepcopy(document.nodes["point"])
        document.nodes["directional"].node_id = "directional"
    else:
        document.nodes["point"] = deepcopy(document.nodes["directional"])
        document.nodes["point"].node_id = "point"
    with pytest.raises(ValueError, match="duplicate " + kind): raster.read(document)


def test_version_and_source_boundaries_are_explicit():
    document = load()
    document.nodes["render"].version = "1.0.0"
    assert any(d["code"] == "unknown_input_port" for d in compiler.validate_graph_document(document))
    with pytest.raises(ValueError, match="expected fields"): raster.read(document)
    document = load("neutral-directional")
    document.nodes["directional"].version = "1.0.0"
    document.nodes["directional"].params = {"direction": ["0", "0", "1"], "color": ["0", "0", ".5"]}
    with pytest.raises(ValueError, match="unexpected producer"): raster.read(document)
    document = load()
    del document.nodes["directional"].params["ambient"]
    with pytest.raises(ValueError, match="expected fields"): raster.read(document)
    document = load()
    del document.nodes["render"].inputs["light_aux"]
    with pytest.raises(ValueError, match="dead side producer"): raster.read(document)


def test_direction_only_does_not_inherit_the_point_distance_guard():
    directional = load("neutral-directional")
    directional.nodes["scene"].params["transforms"] = load("neutral-stock-point").nodes["scene"].params["transforms"]
    assert raster.read(directional).light is None
    point = load("neutral-stock-point")
    point.nodes["point"].params["position"] = ["0", "0", "-.5"]
    with pytest.raises(ValueError, match="continuous vertex distance"): raster.read(point)


def test_source_room_point_fix_is_explicit_and_independent_of_direction():
    a, b = raster.read(load("source-room-point")), raster.read(load("source-room-mixed"))
    assert a.light == b.light
    assert b.light["position"] == pytest.approx((3.407501220703125, 4.40447998046875, -.3730371594429016), abs=1e-8)
    assert a.stages == b.stages and a.passes == b.passes and a.layers == b.layers
    assert b.directional["direction"] == pytest.approx((-.41798311114990094, -.8343355584419623, -.359408256322512), abs=1e-7)
    assert b.directional["amplitude"] == .4403076171875


def test_native_canonical_source_preserves_v2_controls_and_editor_restore(tmp_path):
    document = load()
    identity = compiler._native_nw02_digest(document)
    if identity is None:
        pytest.skip("real NW02 C++ canonical helper is unavailable")
    assert identity.startswith("sha256:v1:")
    session = editor.GraphEditorSession(document)
    baseline = session.semantic_digest
    assert session.semantic_digest_canonical
    assert session.set_parameter("directional", "direction", ["0", "0", "-3"]).valid
    assert session.set_parameter("directional", "ambient", ["0", ".25", "0"]).valid
    saved = session.save(tmp_path / "lighting.nwgraph")
    reopened = compiler.load_graph(saved)
    assert compiler._native_nw02_digest(reopened) != baseline
    assert raster.read(reopened).directional["direction"] == (0., 0., -1.)
    assert session.set_parameter("directional", "direction", ["0", "0", "1"]).valid
    assert session.set_parameter("directional", "ambient", ["0", ".125", "0"]).valid
    assert session.semantic_digest == baseline
