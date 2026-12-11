"""Versioned raster lighting source controls; native pixels have their own owner."""
from copy import deepcopy
from dataclasses import replace
import hashlib
import json
import math
from pathlib import Path
import shutil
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


def test_source_room_studio_direct_linked_exports_and_existing_source_verifier(tmp_path, monkeypatch):
    import nw05_export as export
    import nw06_export as raster_export
    import nw20_composition as composition
    import nwp_package as nwp
    sys.path.insert(0, str(ROOT / "tools/ci"))
    import release_sample_delivery as delivery

    monkeypatch.delenv("NODEWERK_NW03_TEST_DIGEST", raising=False)
    digest = compiler._ensure_nw02_digest_binary()
    if digest is None:
        pytest.skip("editable linked source needs the real C++20 NW02 helper")
    source = tmp_path / "source"
    source.mkdir()
    for name in ("bunt-prefix.nwgraph", "source-room-linked.nwgraph", "source-room-film.nwgraph", "room-clock.song.json"):
        shutil.copyfile(FIXTURES / name, source / name)
    child_path, parent_path = source / "source-room-linked.nwgraph", source / "source-room-film.nwgraph"
    original_parent = parent_path.read_bytes()
    template = tmp_path / "template.exe"
    template.write_bytes(b"MZ" + bytes(256))
    # These are explicit nonrelease structural containers. Native DXIL and the
    # same-stage point donor negative are exercised by the existing Bunt owner.
    monkeypatch.setattr(compiler, "resolve_dxc", lambda _: Path(__file__))
    monkeypatch.setattr(compiler, "query_dxc_version", lambda _: "portable lighting fixture")
    monkeypatch.setattr(compiler, "compile_generated_shader", lambda shader, *args, **kwargs: {
        "blob": raster_export._test_dxil_container({"cs_6_0": 5, "vs_6_0": 1, "ps_6_0": 0}[shader.target])})
    with compiler._verified_nw02_executable(digest.resolve(), digest.parent.resolve()):
        session = editor.GraphEditorSession.open(child_path)
        original = deepcopy(session.document.nodes["directional"].params)
        reversed_direction = {**original, "direction": [str(-float(v)) for v in original["direction"]]}
        ambient = {**original, "ambient": [".25", ".25", ".25"]}
        observations = []
        for label, params in (("baseline", original), ("direction", reversed_direction),
                              ("ambient", ambient), ("restored", original)):
            for name in ("direction", "ambient"):
                assert session.set_parameter("directional", name, params[name]).valid
            session.save(child_path)
            reopened = editor.GraphEditorSession.open(child_path)
            assert reopened.semantic_digest_canonical
            direct = reopened.export(tmp_path / (label + "-direct"),
                settings=export.ExportSettings(byte_ceiling=None, player_template=str(template)),
                allow_test_payloads=True).artifacts[nwp.COMMON_PROFILE_ID]
            assert direct.package.flags == 0
            assert nwp.decode_package(direct.package_bytes, allow_dev=True) == direct.package
            parent = editor.GraphEditorSession.open(parent_path)
            film = composition.read(parent.document)
            result = parent.export(tmp_path / (label + "-linked"),
                settings=export.ExportSettings(byte_ceiling=None), allow_unpinned_dxc=True,
                cache_dir=tmp_path / (label + "-cache"))
            linked_bytes = (Path(result.output_directory) / "film.nwp").read_bytes()
            linked = nwp.decode_package(linked_bytes, allow_dev=True)
            assert linked.flags == nwp.AUDIO_EXTENSION_FLAG
            assert [(clip.start, clip.end, clip.local_start) for clip in film.clips] == [
                (0, 174542, 0), (174542, 523625, 0)]
            assert film.clips[1].graph.encode() == child_path.read_bytes()
            rows = delivery.raster_program_rows(parent.document, film, linked)
            generated = tuple(role.generated for role in raster.lower_program(reopened.document, (1920, 1080)).shaders)
            assert [row["hlsl"] for row in rows if row["entry"] == "RasterVS" and
                    any(ordinal == 1 for ordinal, _ in row["occurrences"])] == [
                shader.hlsl for shader in generated if shader.entry_point == "RasterVS"]
            assert linked.audio_song == film.score
            # The existing source verifier rejects a valid package's wrong
            # program identity before any shader replay is allowed.
            with pytest.raises(ValueError, match="selected-clock/draw schedule disagrees"):
                delivery.check_raster_program(parent.document, film, replace(linked, frame=linked.frame[1:]))
            observations.append((reopened.semantic_digest, direct.package_bytes, linked_bytes, generated))
        assert observations[0] == observations[3]
        assert all(len({row[column] for row in observations[:3]}) == 3 for column in range(3))
        for changed in observations[1:3]:
            assert {a.entry_point for a, b in zip(observations[0][3], changed[3], strict=True) if a != b} == {"RasterVS"}
    assert parent_path.read_bytes() == original_parent
