"""Actual NW-02 and ordinary Studio source admission for retained affine v2."""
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
            pytest.skip("real affine retained source tests require a C++20 compiler")
        pytest.fail("the real NW-02 affine retained source helper did not build")
    with compiler._verified_nw02_executable(executable.resolve(), executable.parent.resolve()):
        yield executable


def native(executable, command, path):
    return subprocess.run([str(executable), command, str(path)], capture_output=True,
                          text=True, check=False, timeout=30)


def motion_document(name="neutral-motion-lit"):
    return compiler.load_graph(SOURCES / (name + ".nwgraph"))


def save_source(tmp_path, document, name="source"):
    path = tmp_path / (name + ".nwgraph")
    path.write_text(compiler.emit_semantic_graph_text(document), encoding="utf-8")
    return path


@pytest.mark.parametrize("case", ["neutral-motion-lit", "bwsquare-motion-source", "model-only"])
def test_real_helper_admits_motion_sources_and_semantic_roundtrip(native_helper, tmp_path, case):
    document = motion_document(case) if case != "model-only" else motion_document()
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
    document = motion_document()
    versions = {
        "old-renderer": ("render", "3.0.0"), "unknown-renderer": ("render", "5.0.1"),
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
    "old-renderer", "unknown-renderer", "old-image", "old-assembly", "old-model", "old-common", "unknown-model",
    "missing-model", "shared-affine", "disconnected-common", "unused-image", "duplicate-present",
    "wrong-model-output", "wrong-model-type", "extra-render-port", "affine-with-input", "legacy-renderer-unused-affine",
    "renderer-frequency", "model-frequency", "common-frequency", "image-frequency", "present-frequency",
    "model-residency", "common-residency", "mesh-residency", "history", "disconnected-present",
])
def test_real_helper_rejects_motion_version_port_and_ownership_errors(native_helper, tmp_path, case):
    path = save_source(tmp_path, invalid_document(case), case)
    checked = native(native_helper, "validate", path)
    assert checked.returncode == 1, checked.stdout + checked.stderr
    assert json.loads(checked.stdout)["diagnostics"]
    identity = native(native_helper, "digest", path)
    assert identity.returncode != 0 and not identity.stdout.strip().startswith("sha256:v1:")


def test_real_studio_affine_recipe_edit_save_reopen_restores_identity(native_helper, tmp_path):
    source = SOURCES / "neutral-motion-lit.nwgraph"
    session = editor.GraphEditorSession.open(source)
    initial = native(native_helper, "digest", source)
    assert initial.returncode == 0 and session.semantic_digest_canonical
    assert session.semantic_digest == initial.stdout.strip()
    original = session.parameter("motion", "transforms")
    recipe = json.loads(original[0]); recipe["stages"][0]["translation"][0] += .125
    edited = [json.dumps(recipe, separators=(",", ":"))]
    result = session.set_parameter("motion", "transforms", edited)
    assert result.valid and session.semantic_digest_canonical
    assert session.semantic_digest != initial.stdout.strip()
    saved = session.save(tmp_path / "motion-edit.nwgraph")
    assert native(native_helper, "validate", saved).returncode == 0
    assert native(native_helper, "digest", saved).stdout.strip() == session.semantic_digest
    reopened = editor.GraphEditorSession.open(saved)
    assert reopened.semantic_digest_canonical and reopened.semantic_digest == session.semantic_digest
    assert reopened.parameter("motion", "transforms") == tuple(edited)
    assert retained.read(reopened.document) == retained.read(session.document)
    assert session.set_parameter("motion", "transforms", original).valid
    assert session.semantic_digest_canonical and session.semantic_digest == initial.stdout.strip()
