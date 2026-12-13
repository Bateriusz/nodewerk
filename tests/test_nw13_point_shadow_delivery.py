"""Ordinary editor round-trip and isolated source-SDK dependency closure."""
import json
from pathlib import Path
import shutil
import subprocess
import sys

from test_nw13_point_shadow_casters import ROOT, SOURCE, compiler, film
import nw08_editor as editor


def saved_selection(path):
    shutil.copyfile(SOURCE, path)
    session = editor.GraphEditorSession.open(path)
    value = json.loads(session.node("film").params["production"][0])
    value["point_shadow_casters"] = {"version": 1, "exclude": ["excluded"]}
    session.set_parameter("film", "production", [json.dumps(value, separators=(",", ":"))])
    digest = session.semantic_digest
    session.save(path)
    assert editor.GraphEditorSession.open(path).semantic_digest == digest
    return session


def test_studio_saves_reopens_and_edits_the_same_selected_primary(tmp_path):
    path = tmp_path / "saved.nwgraph"
    session = saved_selection(path)
    def primary():
        document = compiler.load_graph(path)
        return film.emit(document, document.nodes["film"], entry_point="CSMain")
    original = primary()
    assert "objectId>=1u && objectId<=1u" in original
    value = json.loads(session.node("film").params["production"][0])
    value["point_shadow_casters"]["exclude"] = ["remaining"]
    session.set_parameter("film", "production", [json.dumps(value, separators=(",", ":"))])
    session.save(path)
    updated = primary()
    assert original != updated and "objectId>=2u && objectId<=2u" in updated
    reopened = editor.GraphEditorSession.open(path)
    assert json.loads(reopened.node("film").params["production"][0])["point_shadow_casters"] == {
        "version": 1, "exclude": ["remaining"]}


def test_isolated_source_sdk_requires_its_caster_lowering_helper(tmp_path):
    sdk = tmp_path / "sdk"
    for folder in ("tools", "schemas", "shaders"):
        shutil.copytree(ROOT / folder, sdk / folder, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    saved_selection(sdk / "saved.nwgraph")
    script = '''import pathlib, sys
root = pathlib.Path.cwd()
sys.path.insert(0, str(root / "tools"))
import nw03_compiler, nw13_film, film_point_shadow_casters
for module in (nw03_compiler, nw13_film, film_point_shadow_casters):
    assert pathlib.Path(module.__file__).resolve().is_relative_to(root)
document = nw03_compiler.load_graph(root / "saved.nwgraph")
hlsl = nw13_film.emit(document, document.nodes["film"], entry_point="CSMain")
assert film_point_shadow_casters.MARKER in hlsl
assert "pointShadowCaster(leaf)" in hlsl
(root / "primary.hlsl").write_text(hlsl)
'''
    argv = [sys.executable, "-I", "-B", "-S", "-c", script]
    positive = subprocess.run(argv, cwd=sdk, capture_output=True, text=True, timeout=30)
    assert positive.returncode == 0, positive.stdout + positive.stderr
    assert (sdk / "primary.hlsl").is_file()
    (sdk / "tools/film_point_shadow_casters.py").unlink()
    (sdk / "primary.hlsl").unlink()
    negative = subprocess.run(argv, cwd=sdk, capture_output=True, text=True, timeout=30)
    assert negative.returncode != 0 and "film_point_shadow_casters" in negative.stderr
    assert not (sdk / "primary.hlsl").exists()
