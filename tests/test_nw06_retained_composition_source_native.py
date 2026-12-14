"""Actual NW02 and Studio closure for the finite source12 composition."""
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
from retained_composition_cases import composition_document, program, put


@pytest.fixture
def native_helper(monkeypatch):
    monkeypatch.delenv("NODEWERK_NW03_TEST_DIGEST", raising=False)
    executable = compiler._ensure_nw02_digest_binary()
    if executable is None:
        if compiler._nw02_digest_compiler() is None:
            pytest.skip("source12 native contract requires a C++20 compiler")
        pytest.fail("source12 native graph helper did not build")
    with compiler._verified_nw02_executable(executable.resolve(), executable.parent.resolve()):
        yield executable


def native(helper, command, path):
    return subprocess.run([str(helper), command, str(path)], capture_output=True, text=True, timeout=30)


def save(tmp_path, document, name):
    path = tmp_path / (name+".nwgraph")
    path.write_text(compiler.emit_semantic_graph_text(document), encoding="utf-8")
    return path


def test_real_helper_and_studio_preserve_palette_identity_and_roundtrip(native_helper, tmp_path):
    document = composition_document()
    path = save(tmp_path, document, "composition")
    valid = native(native_helper, "validate", path)
    assert valid.returncode == 0, valid.stdout+valid.stderr
    assert not json.loads(valid.stdout)["diagnostics"]
    before = native(native_helper, "digest", path)
    assert before.returncode == 0, before.stdout+before.stderr
    session = editor.GraphEditorSession.open(path)
    assert session.semantic_digest_canonical and session.semantic_digest == before.stdout.strip()
    raw = program(document); raw["batches"][1]["models"].reverse()
    put(document.nodes["render"], "surface_program", raw)
    values = document.nodes["render"].params["surface_program"]
    result = session.set_parameter("render", "surface_program", values)
    assert result.valid and session.semantic_digest_canonical and session.semantic_digest != before.stdout.strip()
    saved = session.save(tmp_path / "edited.nwgraph")
    digest = native(native_helper, "digest", saved)
    assert digest.returncode == 0 and digest.stdout.strip() == session.semantic_digest
    reopened = editor.GraphEditorSession.open(saved)
    assert reopened.semantic_digest_canonical and reopened.semantic_digest == session.semantic_digest
    assert retained.read(reopened.document) == retained.read(document)


@pytest.mark.parametrize("case", ["gap", "shared-owner", "assembly4", "assembly6", "image3", "model3", "foreign-port",
                                  "dead", "producer-frequency", "producer-residency", "present-parameter"])
def test_native_graph_boundary_rejects_foreign_or_dead_roles(native_helper, tmp_path, case):
    document = composition_document(); render = document.nodes["render"]
    if case == "gap": render.inputs["model_7"] = render.inputs.pop("model_5")
    elif case == "shared-owner":
        render.inputs["geometry_2"] = render.inputs["geometry_1"]
        del document.nodes["geometry2"]
    elif case in ("assembly4", "assembly6", "image3", "model3"):
        name, version = {"assembly4": ("geometry0", "4.0.0"), "assembly6": ("geometry0", "6.0.0"),
                         "image3": ("image0", "3.0.0"), "model3": ("model0", "3.0.0")}[case]
        document.nodes[name].version = version
    elif case == "foreign-port": render.inputs["texture"] = render.inputs.pop("image_2")
    elif case == "dead": render.inputs.pop("image_2")
    elif case == "producer-frequency": document.nodes["model0"].frequency = "frame"
    elif case == "producer-residency": document.nodes["model0"].residency = "gpu"
    else: document.nodes["present"].params["unused"] = ["1"]
    path = save(tmp_path, document, "invalid")
    result = native(native_helper, "validate", path)
    assert result.returncode == 1, result.stdout+result.stderr
    assert compiler.validate_graph_document(document)
