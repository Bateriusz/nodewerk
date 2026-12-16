"""Versioned raster lighting source controls; native pixels have their own owner."""
from copy import deepcopy
from dataclasses import replace
import hashlib
import json
import math
from pathlib import Path
import re
import shutil
import struct
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import nw03_compiler as compiler
import nw06_raster as raster
import nw06_raster_shaders as shaders
import nw08_editor as editor

FIXTURES = ROOT / "fixtures/nw06/raster-lighting"
# Manifest keys retain their original source identity after production promotion.
# The old point-only source and its expected digests are never resealed to v2.
LEGACY_SOURCES = {"samples/candytron/start004.nwgraph":
                  ROOT / "fixtures/whole_film/candytron-start004-raster/start004-projection.nwgraph"}


def load(name="neutral-mixed"):
    return compiler.load_graph(FIXTURES / (name + ".nwgraph"))


@pytest.fixture(scope="module")
def native_helper():
    executable = compiler._ensure_nw02_digest_binary()
    if executable is None:
        if compiler._nw02_digest_compiler() is None:
            pytest.skip("real canonical lighting tests require a C++20 compiler")
        pytest.fail("the real NW02 helper did not build")
    return executable


def native(executable, command, path):
    return subprocess.run([str(executable), command, str(path)], capture_output=True,
                          text=True, timeout=30, check=False)


@pytest.mark.parametrize("name", [
    "neutral-stock-point", "neutral-directional", "neutral-mixed", "neutral-reversed",
    "source-room-point", "source-room-mixed", "v2-point-only", "swapped-mixed",
])
def test_real_native_and_python_accept_the_same_light_bindings(native_helper, tmp_path, name):
    document = load("neutral-stock-point" if name == "v2-point-only" else
                    "neutral-mixed" if name == "swapped-mixed" else name)
    if name == "v2-point-only":
        document.nodes["render"].version = "2.0.0"
    if name == "swapped-mixed":
        inputs = document.nodes["render"].inputs
        inputs["light"], inputs["light_aux"] = inputs["light_aux"], inputs["light"]
    assert compiler.validate_graph_document(document) == []
    path = tmp_path / (name + ".nwgraph")
    path.write_text(compiler.emit_semantic_graph_text(document))
    assert native(native_helper, "validate", path).returncode == 0
    result = native(native_helper, "digest", path)
    assert result.returncode == 0 and result.stdout.startswith("sha256:v1:")


def spatial_document(name="neutral-mixed"):
    document = load(name)
    document.nodes["render"].version = "3.0.0"
    document.nodes["render"].params["rgb_filter"] = [json.dumps({
        "version": 1, "pool_extent": [1, 1], "input_gain_code": 255,
        "passes": [{"offsets_q2": [[0, 0]] * 4, "weight_code": 0}],
        "subtract_rgb8": [0, 0, 0], "output_gain_code": 255,
    }, separators=(",", ":"))]
    return document


@pytest.mark.parametrize("name", ["neutral-stock-point", "neutral-directional", "neutral-mixed", "neutral-reversed"])
def test_real_native_spatial_schema_keeps_complementary_light_bindings(native_helper, tmp_path, name):
    document = spatial_document(name)
    path = tmp_path / "spatial.nwgraph"
    path.write_text(compiler.emit_semantic_graph_text(document))
    result = native(native_helper, "validate", path)
    assert result.returncode == 0, result.stdout + result.stderr
    original = native(native_helper, "digest", path)
    assert original.returncode == 0 and original.stdout.startswith("sha256:v1:")
    recipe = json.loads(document.nodes["render"].params["rgb_filter"][0])
    recipe["output_gain_code"] = 128
    document.nodes["render"].params["rgb_filter"] = [json.dumps(recipe, separators=(",", ":"))]
    path.write_text(compiler.emit_semantic_graph_text(document))
    changed = native(native_helper, "digest", path)
    assert changed.returncode == 0 and changed.stdout != original.stdout


@pytest.mark.parametrize("mutation", [
    "missing-recipe", "unknown-parameter", "legacy-v1", "legacy-v2",
    "future-minor", "future-patch", "future-major", "duplicate-point", "duplicate-directional",
    "generic-directional",
])
def test_real_native_spatial_schema_rejects_unowned_recipe_and_light_contracts(native_helper, tmp_path, mutation):
    document = spatial_document()
    render = document.nodes["render"]
    if mutation == "missing-recipe":
        del render.params["rgb_filter"]
    elif mutation == "unknown-parameter":
        render.params["rgb_filter_extra"] = ["{}"]
    elif mutation in {"legacy-v1", "legacy-v2", "future-minor", "future-patch", "future-major"}:
        render.version = {"legacy-v1": "1.0.0", "legacy-v2": "2.0.0", "future-minor": "3.1.0",
                          "future-patch": "3.0.1", "future-major": "4.0.0"}[mutation]
        if mutation == "legacy-v1":
            document = spatial_document("neutral-stock-point")
            document.nodes["render"].version = "1.0.0"
    elif mutation.startswith("duplicate-"):
        target, source = ("directional", "point") if mutation == "duplicate-point" else ("point", "directional")
        document.nodes[target] = deepcopy(document.nodes[source])
        document.nodes[target].node_id = target
    else:
        light = document.nodes["directional"]
        light.version = "1.0.0"
        light.params = {key: light.params[key] for key in ("direction", "color")}
    path = tmp_path / "spatial-invalid.nwgraph"
    path.write_text(compiler.emit_semantic_graph_text(document))
    for command in ("validate", "digest"):
        result = native(native_helper, command, path)
        assert result.returncode == 1, (mutation, command, result.stdout, result.stderr)
        if mutation.startswith("duplicate-"):
            assert "raster v3 light ports require complementary point and directional classes" in result.stdout + result.stderr
        if mutation == "generic-directional":
            assert "raster v3 light ports require point@1.0.0 or directional@2.0.0" in result.stdout + result.stderr


@pytest.mark.parametrize("mutation,reason", [
    ("generic-v1-to-v2", "raster v2 light ports require"),
    ("generic-v1-to-v1", "raster v1 light port requires"),
    ("raster-v2-to-v1", "raster v1 light port requires"),
    ("raster-v2-to-instanced", "requires a raster_passes@2.0.0 light port"),
    ("duplicate-point", "complementary point and directional classes"),
    ("duplicate-directional", "complementary point and directional classes"),
])
def test_real_native_and_python_reject_wrong_light_versions_and_classes(native_helper, tmp_path, mutation, reason):
    if mutation.startswith("duplicate-"):
        document = load()
        target, source = ("directional", "point") if mutation == "duplicate-point" else ("point", "directional")
        document.nodes[target] = deepcopy(document.nodes[source])
        document.nodes[target].node_id = target
    elif mutation == "raster-v2-to-instanced":
        document = compiler.load_graph(ROOT / "fixtures/nw06/procedural_scene.nwgraph")
        light = next(node for node in document.nodes.values() if node.operator_id == "nw.light.directional")
        light.version = "2.0.0"
        light.params.update(ambient=["0", "0", "0"], amplitude=["1"])
    else:
        document = load("neutral-directional")
        if mutation.startswith("generic-"):
            light = document.nodes["directional"]
            light.version = "1.0.0"
            light.params = {key: light.params[key] for key in ("direction", "color")}
        if mutation.endswith("-v1"):
            document.nodes["render"].version = "1.0.0"
    assert compiler.validate_graph_document(document)
    path = tmp_path / (mutation + ".nwgraph")
    path.write_text(compiler.emit_semantic_graph_text(document))
    for command in ("validate", "digest"):
        result = native(native_helper, command, path)
        assert result.returncode == 1, (command, result.stdout, result.stderr)
        assert reason in result.stdout + result.stderr


@pytest.mark.parametrize("path,expected", [
    ("fixtures/nw06/procedural_scene.nwgraph", "7411106ebc55d2519d67ebb84dc3a9e74316a3e6166f5e8662b9d7c268434e4b"),
    ("samples/candytron-opening/bunt.nwgraph", "7277003fe7d16384644ac964ee58d3d2320d85c445b050b2eab2b8350e5f7be9"),
    ("samples/candytron/start004.nwgraph", "de198a6bc1a716c42278d5d7c71a8400b97c9cc540a05f225c632b0e05f86dfb"),
])
def test_native_legacy_point_and_instanced_directional_digests_are_unchanged(native_helper, path, expected):
    # Measured at the preceding published head 9909e1a, before tightening only
    # invalid light edges. Valid v1 contracts and canonical bytes stay intact.
    result = native(native_helper, "digest", LEGACY_SOURCES.get(path, ROOT / path))
    assert result.returncode == 0 and result.stdout.strip() == "sha256:v1:" + expected


@pytest.mark.parametrize("parameter,value,valid", [
    ("direction", ["0", "0", "1"], True),
    ("direction", ["1e-50", "0", "1"], True),
    ("direction", ["3e30", "0", "4e30"], True),
    ("direction", ["3e-30", "0", "4e-30"], True),
    ("direction", ["3.4028235e38", "0", "0"], True),
    ("direction", ["1e-30", "0", "1e30"], True),
    ("color", ["1.00000001", "-1e-50", "0"], True),
    ("ambient", ["0", "1", "1e-50"], True),
    ("amplitude", ["4.00000001"], True),
    ("amplitude", ["-1e-50"], True),
    ("direction", ["0", "0", "0"], False),
    ("direction", ["1e-50", "0", "0"], False),
    ("direction", ["1e-45", "0", "1"], False),
    ("direction", ["3.4028236e38", "0", "0"], False),
    ("direction", ["inf", "0", "1"], False),
    ("direction", ["nan", "0", "1"], False),
    ("color", ["1.1", "0", "0"], False),
    ("ambient", ["-.1", "0", "0"], False),
    ("amplitude", ["4.1"], False),
])
def test_real_native_directional_numeric_admission_matches_packed_source(native_helper, tmp_path, parameter, value, valid):
    document = load("neutral-directional")
    document.nodes["directional"].params[parameter] = value
    assert (compiler.validate_graph_document(document) == []) is valid
    path = tmp_path / "numeric.nwgraph"
    path.write_text(compiler.emit_semantic_graph_text(document))
    result = native(native_helper, "validate", path)
    assert result.returncode == (0 if valid else 1), result.stdout + result.stderr
    if valid:
        canonical = native(native_helper, "canonical", path)
        assert canonical.returncode == 0, canonical.stdout
        # Admission uses packed values, but identity/editing keep the original
        # authored values. Normalization happens once in the raster compiler.
        # Native canonical numbers are exact hexadecimal binary64, and node
        # names are content hashes rather than the editable source IDs.
        light, = [block for block in canonical.stdout.split("\nnode ")[1:]
                  if " nw.light.directional@2.0.0 " in block.splitlines()[0]]
        serialized, = [line.split()[2:] for line in light.splitlines()
                       if line.startswith("  param " + parameter + " ")]
        assert list(map(float.fromhex, serialized)) == list(map(float, value))


@pytest.mark.parametrize("parameter,value,valid", [
    pytest.param("direction", ["0", "0", "1e+1"], True, id="decimal-exponent"),
    pytest.param("direction", ["0,0,0x1p0"], True, id="hex-vector-commas"),
    pytest.param("direction", [".0", "+0.", "6."], True, id="signed-decimal"),
    pytest.param("direction", ["0", "0", " 0x1p0"], True, id="native-leading-space"),
    pytest.param("amplitude", ["0x1p+2"], True, id="hex-scalar"),
    pytest.param("amplitude", ["+4.00000001"], True, id="rounded-scalar-bound"),
    pytest.param("color", ["0x1p-1", "1.00000001", "-1e-50"], True, id="packed-color-bounds"),
    pytest.param("direction", ["0", "0", "1_0"], False, id="underscore-vector"),
    pytest.param("direction", ["0", "0", "１"], False, id="unicode-vector"),
    pytest.param("direction", ["0 0 1"], False, id="quoted-vector-whitespace"),
    pytest.param("direction", ["0", "0", "\u00a01"], False, id="unicode-whitespace"),
    pytest.param("direction", ["0", "0", "0x1p"], False, id="incomplete-hex-exponent"),
    pytest.param("amplitude", ["1,"], False, id="scalar-comma"),
    pytest.param("amplitude", ["1_0"], False, id="underscore-scalar"),
    pytest.param("amplitude", ["1 "], False, id="scalar-trailing-space"),
    pytest.param("ambient", ["0", "0", "０"], False, id="unicode-ambient"),
])
def test_v2_numeric_tokens_agree_in_native_python_and_studio(native_helper, tmp_path, monkeypatch,
                                                           parameter, value, valid):
    monkeypatch.delenv("NODEWERK_NW03_TEST_DIGEST", raising=False)
    document = load("neutral-directional")
    document.nodes["directional"].params[parameter] = value
    assert (compiler.validate_graph_document(document) == []) is valid
    path = tmp_path / "tokens.nwgraph"
    path.write_text(compiler.emit_semantic_graph_text(document), encoding="utf-8")
    for command in ("validate", "digest"):
        checked = native(native_helper, command, path)
        assert checked.returncode == (0 if valid else 1), checked.stdout + checked.stderr
    with compiler._verified_nw02_executable(native_helper.resolve(), native_helper.parent.resolve()):
        session = editor.GraphEditorSession(load("neutral-directional"))
        baseline = session.semantic_digest
        original = deepcopy(session.document.nodes["directional"].params)
        result = session.set_parameter("directional", parameter, value)
        assert result.valid is valid
        assert session.semantic_digest_canonical
        saved = tmp_path / "studio.nwgraph"
        if valid:
            reopened = editor.GraphEditorSession.open(session.save(saved))
            assert reopened.semantic_digest_canonical
            assert native(native_helper, "validate", saved).returncode == 0
            assert raster.lower_program(reopened.document).shaders
        else:
            assert session.semantic_digest == baseline
            assert session.document.nodes["directional"].params == original
            # A rejected parameter edit leaves the last valid snapshot as
            # the editor's saveable document; malformed text must not leak.
            reopened = editor.GraphEditorSession.open(session.save(saved))
            assert reopened.semantic_digest == baseline and reopened.semantic_digest_canonical
            assert reopened.document.nodes["directional"].params == original
            assert native(native_helper, "validate", saved).returncode == 0
            output = tmp_path / "rejected.nwp"
            # The real public caller must reject source before DXC setup or
            # any package publication, rather than fail only at export time.
            with pytest.raises(compiler.CompilerError):
                compiler.compile_package(path, output, dxc_executable="unused-invalid-source")
            assert not output.exists()


@pytest.mark.parametrize("original,replacement,valid", [
    pytest.param("param direction 0 0 1", "param direction 0 0\u00a01", False, id="nbsp-components"),
    pytest.param("param direction 0 0 1", "param direction 0 0\u20031", False, id="em-space-components"),
    pytest.param("param direction 0 0 1", "param\u00a0direction 0 0 1", False, id="nbsp-directive"),
    pytest.param("param direction 0 0 1", 'param direction 0 0 "1', False, id="unterminated-quote"),
    pytest.param("param direction 0 0 1", r'param direction 0 0 "\x31"', True, id="hex-escape-vector"),
    pytest.param("param amplitude 1", r'param amplitude "\x31"', True, id="hex-escape-scalar"),
    pytest.param("param direction 0 0 1", 'param direction 0 0 1""', True, id="adjacent-empty-vector"),
    pytest.param("param amplitude 1", 'param amplitude 1""', True, id="adjacent-empty-scalar"),
    pytest.param("param amplitude 1", 'param amplitude "0x1"p+0', True, id="adjacent-hex-scalar"),
    pytest.param("param direction 0 0 1", 'pa"ram" direction 0 0 1', True, id="adjacent-directive"),
    pytest.param("param direction 0 0 1", 'param di"rection" 0 0 1', True, id="adjacent-parameter"),
    pytest.param("param direction 0 0 1", 'param direction 0,0,0x1p0', True, id="raw-hex-vector-commas"),
    pytest.param("param direction 0 0 1", 'param direction 0 0 "\v1"', True, id="literal-vertical-tab"),
    pytest.param("param direction 0 0 1", 'param direction 0 0 "\f1"', True, id="literal-form-feed"),
    pytest.param("param direction 0 0 1", r'param direction 0 0 "\x0b1"', True, id="escaped-vertical-tab"),
    pytest.param("param direction 0 0 1", r'param direction 0 0 "\x0c1"', True, id="escaped-form-feed"),
])
def test_raw_directional_params_match_native_studio_and_ordinary_export(
        native_helper, tmp_path, monkeypatch, original, replacement, valid):
    import nw06_export as raster_export
    import nwp_package as nwp

    monkeypatch.delenv("NODEWERK_NW03_TEST_DIGEST", raising=False)
    baseline = FIXTURES / "neutral-directional.nwgraph"
    raw = baseline.read_text(encoding="utf-8")
    assert raw.count(original) == 1
    path = tmp_path / "raw.nwgraph"
    path.write_text(raw.replace(original, replacement), encoding="utf-8")
    # Keep the authored lexical bytes: emit_semantic_graph_text would hide
    # Unicode separators and adjacent quoted fragments before native parsing.
    document, diagnostics = compiler.parse_graph_text(path.read_text(encoding="utf-8"))
    assert (document is not None and not diagnostics) is valid
    for command in ("validate", "digest"):
        checked = native(native_helper, command, path)
        assert checked.returncode == (0 if valid else 1), checked.stdout + checked.stderr
        if valid and command == "digest":
            expected_digest = native(native_helper, "digest", baseline).stdout.strip()
            assert checked.stdout.strip() == expected_digest
    output = tmp_path / "raw.nwp"
    with compiler._verified_nw02_executable(native_helper.resolve(), native_helper.parent.resolve()):
        if not valid:
            assert diagnostics
            with pytest.raises(compiler.CompilerError):
                editor.GraphEditorSession.open(path)
            monkeypatch.setattr(compiler, "resolve_dxc", lambda _: pytest.fail("invalid source reached DXC setup"))
            with pytest.raises(compiler.CompilerError) as rejected:
                compiler.compile_package(path, output, dxc_executable="unused-invalid-source")
            assert not isinstance(rejected.value, compiler.CanonicalSourceRejected)
            assert not output.exists()
            return
        session = editor.GraphEditorSession.open(path)
        assert session.semantic_digest_canonical and session.semantic_digest == expected_digest
        saved = session.save(tmp_path / "saved.nwgraph")
        reopened = editor.GraphEditorSession.open(saved)
        assert reopened.semantic_digest_canonical and reopened.semantic_digest == expected_digest
        assert native(native_helper, "digest", saved).stdout.strip() == expected_digest
        assert raster.lower_program(reopened.document) == raster.lower_program(load("neutral-directional"))
        # Exercise the ordinary caller and its real native raw-source identity;
        # only DXIL bytes are explicit nonrelease structural test containers.
        monkeypatch.setattr(compiler, "resolve_dxc", lambda _: Path(__file__))
        monkeypatch.setattr(compiler, "query_dxc_version", lambda _: "portable raw lighting fixture")
        monkeypatch.setattr(compiler, "compile_generated_shader", lambda shader, *args, **kwargs: {
            "blob": raster_export._test_dxil_container({"cs_6_0": 5, "vs_6_0": 1, "ps_6_0": 0}[shader.target])})
        compiler.compile_package(path, output, allow_unpinned_dxc=True, allow_test_payloads=True)
        model = nwp.decode_package(output.read_bytes(), allow_dev=True)
        assert model.flags == 0 and len(model.shaders) == 11


def test_directional_empty_inputs_reject_raw_source_and_programmatic_lowering(native_helper, tmp_path, monkeypatch):
    monkeypatch.delenv("NODEWERK_NW03_TEST_DIGEST", raising=False)
    raw = (FIXTURES / "neutral-directional.nwgraph").read_text(encoding="utf-8")
    path = tmp_path / "foreign-input.nwgraph"
    path.write_text(raw.replace("param direction 0 0 1", "param direction 0 0 1\n  input foreign camera.out"),
                    encoding="utf-8")
    parsed, diagnostics = compiler.parse_graph_text(path.read_text(encoding="utf-8"))
    assert parsed is not None and any(row["code"] == "unknown_input_port" for row in diagnostics)
    for command in ("validate", "digest"):
        checked = native(native_helper, command, path)
        assert checked.returncode == 1 and "unknown_input_port" in checked.stdout
    with pytest.raises(compiler.CompilerError):
        editor.GraphEditorSession.open(path)
    monkeypatch.setattr(compiler, "resolve_dxc", lambda _: pytest.fail("foreign input reached DXC setup"))
    output = tmp_path / "foreign-input.nwp"
    with pytest.raises(compiler.CompilerError) as rejected:
        compiler.compile_package(path, output, dxc_executable="unused-invalid-source")
    assert not isinstance(rejected.value, compiler.CanonicalSourceRejected)
    assert not output.exists()
    document = load("neutral-directional")
    document.nodes["directional"].inputs["foreign"] = ("camera", "out")
    assert any(row["code"] == "unknown_input_port" for row in compiler.validate_graph_document(document))
    with pytest.raises(ValueError, match="directional v2 does not accept input ports"):
        raster.lower_program(document)


@pytest.mark.parametrize("direction,expected_bits", [
    ((1, 1, 6), (0x3e261d5f, 0x3e261d5f, 0x3f792c0f)),
    ((-1, 1, 6), (0xbe261d5f, 0x3e261d5f, 0x3f792c0f)),
    ((3, 3, 18), (0x3e261d5f, 0x3e261d5f, 0x3f792c0f)),
    ((1e-30, 0, 1e30), (0, 0, 0x3f800000)),
])
def test_direction_normalization_rounds_only_after_binary64_scaled_length(direction, expected_bits):
    document = load("neutral-directional")
    document.nodes["directional"].params["direction"] = list(map(str, direction))
    actual = raster.read(document).directional["direction"]
    assert tuple(struct.unpack("<I", struct.pack("<f", component))[0] for component in actual) == expected_bits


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
        source = LEGACY_SOURCES.get(path, ROOT / path)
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


def two_point_document():
    return compiler.load_graph(ROOT / "fixtures/nw06/indexed-cage/two-points.nwgraph")


def two_directional_document():
    document = two_point_document()
    document.nodes["render"].version = "8.0.0"
    for node_id, direction in (("light", ["0", "0", "1"]), ("light_b", ["3", "0", "4"])):
        point = document.nodes[node_id]
        document.nodes[node_id] = replace(
            point, operator_id="nw.light.directional", version="3.0.0",
            params={"direction": direction, "color": point.params["diffuse"],
                    **{name: point.params[name] for name in ("ambient", "specular", "amplitude")}},
        )
    return document


def ordered_light_document():
    document = two_directional_document()
    points = two_point_document().nodes
    document.nodes["light_b"] = points["light_b"]
    document.nodes["light_c"] = replace(points["light"], node_id="light_c")
    render = document.nodes["render"]
    render.version = "9.0.0"
    render.inputs["light_extra"] = ("light_c", "out")
    render.params["rgb_filter"] = [json.dumps({
        "version": 2, "pool_extent": [32, 32], "input_gain_code": 256,
        "input_add_rgb8": [11, 0, 0],
        "passes": [{"offsets_q2": [[0, 0]] * 4, "weight_code": 64}],
        "subtract_rgb8": [0, 0, 0], "output_gain_code": 256,
    })]
    return document


def test_grouped_v9_orders_mixed_lights_and_prefilters_both_groups(native_helper, tmp_path):
    document = ordered_light_document()
    path = tmp_path / "ordered-lights.nwgraph"
    path.write_text(compiler.emit_semantic_graph_text(document))
    result = native(native_helper, "validate", path)
    assert result.returncode == 0, result.stdout + result.stderr
    assert compiler.validate_graph_document(document) == []
    scene = raster.read(document)
    assert [kind for kind, _ in scene.ordered_lights] == ["directional", "point", "point"]
    assert scene.rgb_filter.input_add_rgb8 == (11, 0, 0)
    lowered = raster.lower_program(document)
    vertex_shaders = [row.generated.hlsl for row in lowered.shaders if row.generated.entry_point == "RasterVS"]
    direction = scene.ordered_lights[0][1]["direction"]
    tokens = [shaders.v(tuple(-value for value in direction)),
              *(shaders.v(row["position"]) for _, row in scene.ordered_lights[1:])]
    assert len(vertex_shaders) == 2
    for source in vertex_shaders:
        offsets = [source.index("toward=" + token) for token in tokens]
        assert offsets == sorted(offsets)
    seed, = [row.generated.hlsl for row in lowered.shaders if row.generated.entry_point == "RasterSpatialSeedCS"]
    assert "SpatialPreAdd" in seed and "uint3(11u,0u,0u)" in seed

    editor_session = editor.GraphEditorSession.open(path)
    old_digest = editor_session.semantic_digest
    assert editor_session.set_parameter("light_c", "amplitude", ["0"]).valid
    reopened = editor.GraphEditorSession.open(editor_session.save(tmp_path / "disabled-point.nwgraph"))
    assert reopened.semantic_digest != old_digest
    assert raster.read(reopened.document).ordered_lights[2][1]["amplitude"] == 0


def test_grouped_v9_rejects_gapped_duplicate_and_unowned_lights(native_helper, tmp_path):
    path = tmp_path / "invalid-v9.nwgraph"
    for case, reason in (
        ("gap", "contiguous inputs"), ("shared", "distinct light producers"),
        ("unowned", "unowned"), ("wrong-version", "requires point@2.0.0 or directional@3.0.0"),
    ):
        document = ordered_light_document()
        render = document.nodes["render"]
        if case == "gap":
            del render.inputs["light_aux"]
            del document.nodes["light_b"]
        elif case == "shared":
            render.inputs["light_extra"] = render.inputs["light_aux"]
            del document.nodes["light_c"]
        elif case == "unowned":
            del render.inputs["light_extra"]
        else:
            document.nodes["light_c"].version = "1.0.0"
            del document.nodes["light_c"].params["specular"]
        with pytest.raises(ValueError, match=reason):
            raster.read(document)
        path.write_text(compiler.emit_semantic_graph_text(document))
        result = native(native_helper, "validate", path)
        assert result.returncode == 1 and reason in result.stdout + result.stderr


def test_grouped_v9_tracks_look_at_with_source_clock_and_rejects_world_up(native_helper, tmp_path):
    document = ordered_light_document()
    recipe = {
        "clock": {"numerator": 1, "denominator": 1, "samples_per_beat": 4800},
        "windows": [{"local_begin": 0, "local_end": 4800, "master_begin": 0,
                     "cut_begin_q16": 0, "cut_end_q16": 65536}],
        "position": [[0, [0, 0, -6]], [32768, [1, .25, -5]], [65536, [2, .5, -4]]],
        "target": [0, 0, 0], "projection_scale": [1.5, 2], "near": .03125, "far": 64,
    }
    node = document.nodes["camera"]
    document.nodes["camera"] = replace(node, operator_id="nw.camera.tracked", version="2.0.0",
                                       params={"recipe": [json.dumps(recipe)]})
    path = tmp_path / "look-at.nwgraph"
    path.write_text(compiler.emit_semantic_graph_text(document))
    result = native(native_helper, "validate", path)
    assert result.returncode == 0, result.stdout + result.stderr
    assert compiler.validate_graph_document(document) == []
    scene = raster.read(document)
    assert (scene.camera["near"], scene.camera["far"]) == (.03125, 64)
    lowered = raster.lower_program(document)
    assert lowered.projection_windows == scene.camera["look_at"].windows
    vertices = [row.generated.hlsl for row in lowered.shaders if row.generated.entry_point == "RasterVS"]
    assert len(vertices) == 2 and all("ViewPhaseQ16(min(Tick,4799u))" in source and
                                      "cross(float3(0,1,0),forward)" in source
                                      for source in vertices)
    recipe["position"] = [[0, [0, -3, 0]], [65536, [0, -2, 0]]]
    document.nodes["camera"].params["recipe"] = [json.dumps(recipe)]
    with pytest.raises(ValueError, match="world-up axis or the target"):
        raster.read(document)


def test_grouped_v8_two_directionals_keep_existing_program_shape(native_helper, tmp_path):
    document = two_directional_document()
    path = tmp_path / "directionals.nwgraph"
    path.write_text(compiler.emit_semantic_graph_text(document))
    result = native(native_helper, "validate", path)
    assert result.returncode == 0, result.stdout + result.stderr
    assert compiler.validate_graph_document(document) == []
    scene = raster.read(document)
    first, second = scene.directional_pair
    assert scene.light is scene.light_aux is scene.directional is None
    assert first["direction"] == (0, 0, 1)
    assert second["direction"] == pytest.approx((.6, 0, .8))
    current = raster.lower_program(document)
    legacy = raster.lower_program(two_point_document())
    for field in ("resources", "parameters", "roots", "initialization", "frame_body"):
        assert getattr(current, field) == getattr(legacy, field)
    changed = [a.generated for a, b in zip(current.shaders, legacy.shaders, strict=True)
               if a.generated.hlsl != b.generated.hlsl]
    primary, room = (source.hlsl for source in changed if source.entry_point == "RasterVS")
    assert len(changed) == 2
    for hlsl in (primary, room):
        assert hlsl.index(shaders.v(tuple(-v for v in first["direction"]))) < hlsl.index(
            shaders.v(tuple(-v for v in second["direction"])))
        assert "inRange" not in hlsl
    assert primary.count("highlights+=") == 2 and primary.count("saturate(highlights)") == 1
    assert room.count("outv.color0=saturate(") == 1
    assert "directionalLambert0" in room and "directionalLambert1" in room

    swapped = deepcopy(document)
    ports = swapped.nodes["render"].inputs
    ports["light"], ports["light_aux"] = ports["light_aux"], ports["light"]
    assert raster.read(swapped).directional_pair == (second, first)

    session = editor.GraphEditorSession.open(path)
    original = session.semantic_digest
    assert session.set_parameter("light_b", "amplitude", ["0"]).valid
    reopened = editor.GraphEditorSession.open(session.save(tmp_path / "zero-b.nwgraph"))
    assert reopened.semantic_digest != original
    assert raster.read(reopened.document).directional_pair[1]["amplitude"] == 0
    assert reopened.set_parameter("light_b", "amplitude", [".5"]).valid
    assert reopened.semantic_digest == original


def test_grouped_v8_rejects_misbound_lights_in_native_and_python(native_helper, tmp_path):
    path = tmp_path / "invalid.nwgraph"
    for mutation, reason in (
        ("missing", "missing a connection"),
        ("shared", "distinct directional producers"),
        ("point", "requires a directional@3.0.0 producer"),
        ("old-directional", "requires a directional@3.0.0 producer"),
        ("third", "unowned light producer"),
        ("old-renderer", "complementary point and directional classes"),
    ):
        document = two_directional_document()
        render = document.nodes["render"]
        if mutation == "missing":
            del render.inputs["light_aux"]
        elif mutation == "shared":
            render.inputs["light_aux"] = render.inputs["light"]
            del document.nodes["light_b"]
        elif mutation == "point":
            document.nodes["light_b"] = two_point_document().nodes["light_b"]
        elif mutation == "old-directional":
            document.nodes["light_b"].version = "2.0.0"
            del document.nodes["light_b"].params["specular"]
        elif mutation == "third":
            document.nodes["light_c"] = replace(document.nodes["light_b"], node_id="light_c")
        else:
            render.version = "5.0.0"
        with pytest.raises(ValueError):
            raster.read(document)
        path.write_text(compiler.emit_semantic_graph_text(document))
        result = native(native_helper, "validate", path)
        assert result.returncode == 1 and reason in result.stdout + result.stderr, (
            mutation, result.stdout, result.stderr)


def test_grouped_v6_binds_two_points_in_both_vertex_paths(native_helper, tmp_path):
    document = two_point_document()
    assert compiler.validate_graph_document(document) == []
    path = tmp_path / "two-points.nwgraph"
    path.write_text(compiler.emit_semantic_graph_text(document))
    result = native(native_helper, "validate", path)
    assert result.returncode == 0, result.stdout + result.stderr
    scene = raster.read(document)
    assert scene.directional is None
    assert (scene.light["position"], scene.light_aux["position"]) == ((-1, .5, -2.5), (1, -.5, -2.5))
    current = raster.lower_program(document)

    legacy = deepcopy(document)
    legacy.nodes["render"].version = "5.0.0"
    del legacy.nodes["render"].inputs["light_aux"]
    del legacy.nodes["light_b"]
    one_point = raster.lower_program(legacy)
    for section in ("resources", "parameters", "roots", "initialization", "frame_body", "projection_windows"):
        assert getattr(current, section) == getattr(one_point, section)
    differences = [(a.generated, b.generated) for a, b in zip(current.shaders, one_point.shaders, strict=True)
                   if a.generated.hlsl != b.generated.hlsl]
    assert [a.target for a, _ in differences] == ["vs_6_0", "vs_6_0"]
    primary, room = (a.hlsl for a, _ in differences)
    for hlsl in (primary, room):
        assert hlsl.index(shaders.v(scene.light["position"])) < hlsl.index(shaders.v(scene.light_aux["position"]))
    assert primary.count("precise float3 toward=") == 2
    assert primary.count("highlights+=") == 2 and primary.count("saturate(highlights)") == 1
    assert primary.count("precise float3 color=") == 1 and primary.count("saturate(color)") == 1
    assert "inRangeAux" in room and "lambertAux" in room and room.count("outv.color0=saturate(") == 1

    session = editor.GraphEditorSession.open(path)
    original = session.semantic_digest
    assert session.set_parameter("light_b", "amplitude", ["0"]).valid
    reopened = editor.GraphEditorSession.open(session.save(tmp_path / "zero-b.nwgraph"))
    assert reopened.semantic_digest != original
    assert raster.read(reopened.document).light_aux["amplitude"] == 0
    assert reopened.set_parameter("light_b", "amplitude", [".5"]).valid
    assert reopened.semantic_digest == original


def test_grouped_v6_source_rejects_missing_shared_wrong_and_unowned_points(native_helper, tmp_path):
    path = tmp_path / "invalid.nwgraph"
    for mutation, reason in (
        ("light", "missing a connection"),
        ("light_aux", "missing a connection"),
        ("shared", "distinct point producers"),
        ("point-v1", "requires a point@2.0.0 producer"),
        ("directional", "requires a point@2.0.0 producer"),
        ("third", "unowned light producer"),
        ("legacy", "complementary point and directional classes"),
    ):
        document = two_point_document()
        render = document.nodes["render"]
        if mutation in ("light", "light_aux"):
            del render.inputs[mutation]
        elif mutation == "shared":
            render.inputs["light_aux"] = render.inputs["light"]
            del document.nodes["light_b"]
        elif mutation == "point-v1":
            document.nodes["light_b"].version = "1.0.0"
            del document.nodes["light_b"].params["specular"]
        elif mutation == "directional":
            document.nodes["light_b"] = replace(load().nodes["directional"], node_id="light_b")
        elif mutation == "third":
            document.nodes["light_c"] = replace(document.nodes["light_b"], node_id="light_c")
        else:
            render.version = "5.0.0"
        with pytest.raises(ValueError):
            raster.read(document)
        path.write_text(compiler.emit_semantic_graph_text(document))
        result = native(native_helper, "validate", path)
        assert result.returncode == 1, (mutation, result.stdout, result.stderr)
        assert reason in result.stdout + result.stderr


def test_grouped_v6_certifies_continuous_room_distance_for_each_point():
    for port, light in (("light", "light"), ("light_aux", "light_b")):
        for units in (127, 128, 129):
            document = two_point_document()
            document.nodes[light].params["position"] = ["2", ".5", str(-.5 - units / 1024)]
            if units < 128:
                with pytest.raises(ValueError, match=rf"{port}: continuous vertex distance below 1/8"):
                    raster.read(document)
            else:
                raster.read(document)
        track = {"start_q16": 0, "end_q16": 65536, "offset_start": 0, "offset_end": 1}
        motion = document.nodes["panel_motion"]
        recipe = json.loads(motion.params["transforms"][0])
        recipe["stages"][0]["x_scale_track"] = track
        motion.params["transforms"] = [json.dumps(recipe)]
        document.nodes[light].params["position"] = ["2.25", ".5", "-.5"]
        with pytest.raises(ValueError, match=rf"{port}: continuous vertex distance below 1/8"):
            raster.read(document)


def test_grouped_v6_emits_independent_inclusive_point_distance_gates():
    few = (15, 16, 17, 511, 512, 513)
    squared = tuple((numerator / 256) ** 2 for numerator in few)
    expected = ((False, True, True, True, True, False),
                (False, True, True, True, True, True))
    packed_float = r"asfloat\(0x([0-9a-f]{8})u\)"

    def check_gates(gates, selected):
        assert len(gates) == 2
        for slot, (lower, upper) in enumerate(gates):
            lo, hi = (struct.unpack("<f", struct.pack("<I", int(word, 16)))[0] for word in (lower, upper))
            assert (lo, hi) == (2**-8, 4 if slot == selected else 64)
            assert tuple(lo <= value <= hi for value in squared) == expected[slot != selected]

    for selected, name in enumerate(("light", "light_b")):
        document = two_point_document()
        document.nodes[name].params["range"] = ["2"]
        scene = raster.read(document)
        leaf = raster.lower_program(document)
        primary, room = (row.generated.hlsl for row in leaf.shaders if row.generated.target == "vs_6_0")
        for hlsl in (primary, room):
            assert hlsl.index(shaders.v(scene.light["position"])) < hlsl.index(shaders.v(scene.light_aux["position"]))
        check_gates(re.findall(rf"if\(distance2>={packed_float}&&distance2<={packed_float}\)", primary), selected)
        room_gates = []
        for suffix in ("", "Aux"):
            lower = re.search(rf"bool validLight{suffix}=.*&&distance2{suffix}>={packed_float};", room)
            upper = re.search(rf"float inRange{suffix}=validLight{suffix}&&distance2{suffix}<={packed_float}\?", room)
            assert lower and upper
            room_gates.append((lower[1], upper[1]))
        check_gates(room_gates, selected)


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
