"""Actual NW-02, Studio and raw-source closure for source6 with RDL5 ownership."""
from copy import deepcopy
import json
from pathlib import Path
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import nw03_compiler as compiler
import nw06_retained as retained
import nw08_editor as editor

SOURCES = ROOT / "fixtures/graphs/channels15"


@pytest.fixture(autouse=True)
def no_test_identity(monkeypatch):
    monkeypatch.delenv("NODEWERK_NW03_TEST_DIGEST", raising=False)


@pytest.fixture
def native_helper():
    executable = compiler._ensure_nw02_digest_binary()
    if executable is None:
        if compiler._nw02_digest_compiler() is None:
            pytest.skip("real two-light retained source tests require a C++20 compiler")
        pytest.fail("the real NW-02 two-light retained source helper did not build")
    with compiler._verified_nw02_executable(executable.resolve(), executable.parent.resolve()):
        yield executable


def native(executable, command, path):
    return subprocess.run([str(executable), command, str(path)], capture_output=True,
                          text=True, check=False, timeout=30)


def two_light_document(name="neutral-two-point"):
    return compiler.load_graph(SOURCES / (name + ".nwgraph"))


def save_source(tmp_path, document, name="source"):
    path = tmp_path / (name + ".nwgraph")
    path.write_text(compiler.emit_semantic_graph_text(document), encoding="utf-8")
    return path


@pytest.mark.parametrize("case", ["neutral-two-point", "neutral-two-point-edited", "bwsquare-two-point-source", "model-only"])
def test_real_helper_admits_two_light_sources_and_semantic_roundtrip(native_helper, tmp_path, case):
    document = two_light_document(case) if case != "model-only" else two_light_document()
    if case == "model-only":
        del document.nodes["render"].inputs["scene_translation"], document.nodes["common"]
    path = save_source(tmp_path, document)
    checked = native(native_helper, "validate", path)
    assert checked.returncode == 0, checked.stdout + checked.stderr
    assert not json.loads(checked.stdout)["diagnostics"]
    identity = native(native_helper, "digest", path)
    assert identity.returncode == 0, identity.stdout + identity.stderr
    assert identity.stdout.strip() == document.semantic_digest()
    reopened = compiler.load_graph(path)
    assert {name: (node.operator_key, node.frequency, node.residency, node.inputs)
            for name, node in reopened.nodes.items()} == {
        name: (node.operator_key, node.frequency, node.residency, node.inputs)
        for name, node in document.nodes.items()}
    assert retained.read(reopened) == retained.read(document)


def invalid_document(case):
    document = two_light_document()
    versions = {
        "old-renderer": ("render", "3.0.0"), "unknown-renderer": ("render", "14.0.0"),
        "unknown-renderer-minor": ("render", "6.0.1"),
        "old-image": ("pattern", "1.0.0"), "old-assembly": ("mesh", "1.0.0"),
        "old-model": ("motion", "1.0.0"), "old-common": ("common", "1.0.0"),
        "unknown-model": ("motion", "2.0.1"),
    }
    if case in versions:
        node, version = versions[case]
        document.nodes[node].version = version
    elif case == "missing-model":
        del document.nodes["render"].inputs["model_transform"], document.nodes["motion"]
    elif case == "shared-affine":
        document.nodes["render"].inputs["scene_translation"] = ("motion", "out")
        del document.nodes["common"]
    elif case == "disconnected-common":
        del document.nodes["render"].inputs["scene_translation"]
    elif case in ("unused-image", "duplicate-present"):
        node = deepcopy(document.nodes["pattern" if case == "unused-image" else "present"])
        node.node_id = "extra"
        document.nodes[node.node_id] = node
    elif case == "wrong-model-output":
        document.nodes["render"].inputs["model_transform"] = ("motion", "image")
    elif case == "wrong-model-type":
        document.nodes["render"].inputs["model_transform"] = ("pattern", "out")
    elif case == "extra-render-port":
        document.nodes["render"].inputs["texture_aux"] = ("pattern", "out")
    elif case == "affine-with-input":
        document.nodes["motion"].inputs["parent"] = ("common", "out")
    elif case == "legacy-renderer-unused-affine":
        document.nodes["render"].version = "3.0.0"
        del document.nodes["render"].inputs["model_transform"], document.nodes["render"].inputs["scene_translation"]
    elif case.endswith("-frequency"):
        node = {"renderer-frequency": "render", "model-frequency": "motion",
                "common-frequency": "common", "image-frequency": "pattern",
                "present-frequency": "present"}[case]
        document.nodes[node].frequency = "initialization" if node in ("render", "present") else "frame"
    elif case.endswith("-residency"):
        node = {"model-residency": "motion", "common-residency": "common",
                "mesh-residency": "mesh"}[case]
        document.nodes[node].residency = "gpu"
    elif case == "history":
        document.nodes["motion"].history = compiler.HistoryDeclaration("uint", "0")
    else:
        assert case == "disconnected-present"
        document.nodes["present"].inputs.clear()
    return document


@pytest.mark.parametrize("case", [
    "old-renderer", "unknown-renderer", "unknown-renderer-minor", "old-image", "old-assembly", "old-model", "old-common", "unknown-model",
    "missing-model", "shared-affine", "disconnected-common", "unused-image", "duplicate-present",
    "wrong-model-output", "wrong-model-type", "extra-render-port", "affine-with-input", "legacy-renderer-unused-affine",
    "renderer-frequency", "model-frequency", "common-frequency", "image-frequency", "present-frequency",
    "model-residency", "common-residency", "mesh-residency", "history", "disconnected-present",
])
def test_real_helper_rejects_two_light_version_port_and_ownership_errors(native_helper, tmp_path, case):
    path = save_source(tmp_path, invalid_document(case), case)
    checked = native(native_helper, "validate", path)
    assert checked.returncode == 1, checked.stdout + checked.stderr
    assert json.loads(checked.stdout)["diagnostics"]
    identity = native(native_helper, "digest", path)
    assert identity.returncode != 0 and not identity.stdout.strip().startswith("sha256:v1:")


def test_real_studio_shadow_policy_edit_save_reopen_restores_identity(native_helper, tmp_path):
    source = SOURCES / "neutral-two-point.nwgraph"
    expected = SOURCES / "neutral-two-point-edited.nwgraph"
    session = editor.GraphEditorSession.open(source)
    initial = native(native_helper, "digest", source)
    changed = native(native_helper, "digest", expected)
    assert initial.returncode == changed.returncode == 0 and session.semantic_digest_canonical
    assert session.semantic_digest == initial.stdout.strip()
    original = session.parameter("render", "lights")
    edit = two_light_document("neutral-two-point-edited").nodes["render"].params["lights"]
    before = json.loads(original[0]); after = json.loads(edit[0])
    assert [row["shadow"] for row in before["rows"]] == [True, False]
    assert [row["shadow"] for row in after["rows"]] == [False, True]
    assert [{key: value for key, value in row.items() if key != "shadow"} for row in before["rows"]] == [
        {key: value for key, value in row.items() if key != "shadow"} for row in after["rows"]]
    result = session.set_parameter("render", "lights", edit)
    assert result.valid and session.semantic_digest_canonical
    assert session.semantic_digest == changed.stdout.strip() != initial.stdout.strip()
    saved = session.save(tmp_path / "two-light-edit.nwgraph")
    assert native(native_helper, "validate", saved).returncode == 0
    assert native(native_helper, "digest", saved).stdout.strip() == session.semantic_digest
    reopened = editor.GraphEditorSession.open(saved)
    assert reopened.semantic_digest_canonical and reopened.semantic_digest == session.semantic_digest
    assert reopened.parameter("render", "lights") == tuple(edit)
    assert retained.read(reopened.document) == retained.read(two_light_document("neutral-two-point-edited"))
    assert session.set_parameter("render", "lights", original).valid
    assert session.semantic_digest_canonical and session.semantic_digest == initial.stdout.strip()


@pytest.mark.parametrize("original,replacement,valid", [
    pytest.param(r'param transforms "{\"version\":2,', r'param transforms "{\"version\":\x32,', True,
                 id="affine-hex-json"),
    pytest.param('param transforms "', 'param transforms """', True, id="affine-adjacent-empty-json"),
    pytest.param('param transforms ', 'pa"ram" transforms ', True, id="affine-adjacent-directive"),
    pytest.param('param transforms ', 'param trans"forms" ', True, id="affine-adjacent-parameter"),
    pytest.param('param transforms ', 'param\u00a0transforms ', False, id="affine-nbsp-directive"),
    pytest.param('param transforms ', 'param transforms\u00a0', False, id="affine-nbsp-json-separator"),
    pytest.param(']}]}"\nnode mesh ', ']}]}\nnode mesh ', False, id="affine-unterminated-json"),
    pytest.param(r'\"shadow\":true', r'\"shadow\":\x74rue', True,
                 id="renderer-hex-shadow-true"),
    pytest.param(r'\"shadow\":false', r'\"shadow\":\x66alse', True,
                 id="renderer-hex-shadow-false"),
    pytest.param('param lights "', 'param lights """', True,
                 id="renderer-adjacent-empty-lights"),
    pytest.param('param output_view receiver', r'param output_view "\x72eceiver"', True,
                 id="renderer-hex-enum"),
    pytest.param('param output_view receiver', 'param output_view re"ceiver"', True,
                 id="renderer-adjacent-enum"),
    pytest.param(r'\"time_scale\":1,', r'\"time_scale\":\x31,', True, id="renderer-hex-json"),
    pytest.param('param content_aspect 1 1', 'param content_aspect 1\u00a01', False,
                 id="renderer-nbsp-components"),
    pytest.param('param content_aspect 1 1', 'param content_aspect 1\u20031', False,
                 id="renderer-em-space-components"),
    pytest.param('param content_aspect 1 1', 'param content_aspect "1 1"', False,
                 id="renderer-quoted-components"),
    pytest.param('param content_aspect 1 1', 'param content_aspect "1\u00a01"', False,
                 id="renderer-quoted-nbsp-components"),
    pytest.param('param content_aspect 1 1', r'param content_aspect "\x0b1" 1', True,
                 id="renderer-quoted-leading-ascii"),
    pytest.param('param content_aspect 1 1', 'param content_aspect "1 " 1', False,
                 id="renderer-quoted-trailing-ascii"),
    pytest.param('param content_aspect 1 1', 'param content_aspect "0x1p+0,1"', True,
                 id="renderer-hex-vector"),
    pytest.param('param duration_ticks 48000', r'param duration_ticks "\x34\x38\x30\x30\x30"', True,
                 id="renderer-hex-escaped-integer"),
    pytest.param('param duration_ticks 48000', 'param duration_ticks +0048000', True,
                 id="renderer-signed-leading-zero-integer"),
    pytest.param('param duration_ticks 48000', 'param duration_ticks 48000,', False,
                 id="renderer-scalar-comma"),
    pytest.param('param duration_ticks 48000', 'param duration_ticks " 48000"', False,
                 id="renderer-quoted-integer-whitespace"),
    pytest.param('param output_view receiver', 'param output_view "receiver', False,
                 id="renderer-unterminated-enum"),
    pytest.param('  input image render.image', '  param ignored 5\n  input image render.image', False,
                 id="present-unknown-parameter"),
])
def test_raw_two_light_source_matches_native_studio_and_ordinary_export(
        native_helper, tmp_path, monkeypatch, original, replacement, valid):
    import nwp_package as wire
    import nwp_retained

    baseline = SOURCES / "neutral-two-point.nwgraph"
    raw = baseline.read_text(encoding="utf-8")
    assert original in raw
    path = tmp_path / "raw.nwgraph"
    path.write_text(raw.replace(original, replacement, 1), encoding="utf-8")
    # No writer or editor may normalize away the authored lexical failure
    # before the real native, compiler, Studio and public export boundaries.
    expected = native(native_helper, "digest", baseline)
    assert expected.returncode == 0
    for command in ("validate", "digest"):
        checked = native(native_helper, command, path)
        assert checked.returncode == (0 if valid else 1), checked.stdout + checked.stderr
        if valid and command == "digest":
            assert checked.stdout.strip() == expected.stdout.strip()
    document, diagnostics = compiler.parse_graph_text(path.read_text(encoding="utf-8"))
    assert (document is not None and not diagnostics) is valid
    output = tmp_path / "raw.nwp"
    if not valid:
        assert diagnostics
        if document is not None:
            with pytest.raises(ValueError):
                retained.read(document)
        with pytest.raises(compiler.CompilerError):
            editor.GraphEditorSession.open(path)
        monkeypatch.setattr(compiler, "resolve_dxc", lambda _: pytest.fail("invalid source reached DXC setup"))
        with pytest.raises(compiler.CompilerError) as rejected:
            compiler.compile_package(path, output, dxc_executable="unused-invalid-source")
        assert not isinstance(rejected.value, compiler.CanonicalSourceRejected)
        assert not output.exists()
        return
    assert retained.lower_program(document) == retained.lower_program(two_light_document())
    session = editor.GraphEditorSession.open(path)
    assert session.semantic_digest_canonical and session.semantic_digest == expected.stdout.strip()
    saved = session.save(tmp_path / "saved.nwgraph")
    reopened = editor.GraphEditorSession.open(saved)
    assert reopened.semantic_digest_canonical and reopened.semantic_digest == expected.stdout.strip()
    assert native(native_helper, "digest", saved).stdout.strip() == expected.stdout.strip()
    assert retained.read(reopened.document) == retained.read(document)
    # The ordinary caller resolves the real native identity from the original
    # raw file. Structural DXIL is explicitly nonrelease test payload here.
    report = compiler.compile_package(path, output, allow_test_payloads=True, allow_unpinned_dxc=True)
    assert report["source_graph"]["canonical_semantic_digest"] == expected.stdout.strip()
    assert not report["source_graph"]["semantic_digest_test_identity"]
    model = wire.decode_package(output.read_bytes(), allow_dev=True)
    assert model.flags == 0 and len(model.shaders) == 58
    assert [bank.version for bank in nwp_retained.parse_ownership(model).banks] == [5]
