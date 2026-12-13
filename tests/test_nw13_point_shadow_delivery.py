"""Ordinary editor round-trip and isolated source-SDK dependency closure."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import pytest

from test_nw13_point_shadow_casters import ROOT, SOURCE, compiler, film
import nw08_editor as editor


@pytest.mark.parametrize("members", [
    '"version":0,"version":1,"exclude":["excluded"]',
    '"version":1,"exclude":["bogus"],"exclude":["excluded"]',
])
def test_original_duplicate_policy_is_rejected_before_production_import(tmp_path, members):
    import nw13_production
    doc = compiler.load_graph(SOURCE)
    spec = json.loads(doc.nodes["film"].params["production"][0])
    spec.update(format="nw13.production", version=1, id="recipe.neutral", graph="neutral.nwgraph",
                geometry="neutral.geometry.json", scene="neutral.scene.json", song="neutral.song.json")
    original = json.dumps(spec)[:-1] + ',"point_shadow_casters":{' + members + '}}'
    manifest = tmp_path / "neutral.production.json"
    manifest.write_text(original)
    output = tmp_path / "neutral.nwgraph"
    with pytest.raises(nw13_production.ProductionError, match="duplicate"):
        selected = nw13_production.load_production(tmp_path, manifest)
        nw13_production.import_graph(tmp_path, selected, output)
    assert not output.exists() and manifest.read_text() == original


@pytest.mark.parametrize("members", [
    '"version":0,"version":1,"exclude":["excluded"]',
    '"version":1,"exclude":["bogus"],"exclude":["excluded"]',
])
def test_studio_budget_edit_cannot_normalize_invalid_original_policy(members):
    import nw08_studio
    session = editor.GraphEditorSession.open(SOURCE)
    root = session.document.nodes["film"]
    original = root.params["production"][0][:-1] + ',"point_shadow_casters":{' + members + '}}'
    root.params["production"] = [original]
    app = nw08_studio.StudioApplication(session=session, pipeline=None)
    with pytest.raises(editor.EditorError, match="duplicate"):
        app.set_film_budgets("film", {}, {})
    assert root.params["production"] == [original]


@pytest.mark.parametrize("options", [
    {"target_profile": "nw.optional.d3d12.wave_ops.v1"},
    {"optional_profiles": ("nw.optional.d3d12.wave_ops.v1",)},
    {"allow_optional_profiles": True},
    {"reconstruction_mode": "dlaa"},
])
def test_optional_exports_reject_before_staging_or_compilation(tmp_path, options):
    import nw05_export
    path = tmp_path / "saved.nwgraph"
    saved_selection(path)
    out = tmp_path / "export"
    with pytest.raises(nw05_export.ExportError, match="point_shadow_casters"):
        nw05_export.export_graph(path, out, settings=nw05_export.ExportSettings(**options),
                                dxc_executable="must-not-be-invoked")
    assert not out.exists()


def test_inline_ray_payload_and_provenance_reject_before_staging(tmp_path):
    import nw05_export
    path = tmp_path / "saved.nwgraph"
    saved_selection(path)
    out = tmp_path / "export"
    settings = nw05_export.ExportSettings(player_template="must-not-be-opened.exe",
                                          film_inline_ray_payload_dir="must-not-be-opened")
    with pytest.raises(nw05_export.ExportError, match="point_shadow_casters"):
        nw05_export.export_graph(path, out, settings=settings, film_optional_provenance={"provided": True},
                                dxc_executable="must-not-be-invoked")
    assert not out.exists()


def test_direct_profile_assembler_cannot_relabel_the_common_caster_package(tmp_path):
    import nw05_export
    import nwp_package
    path = tmp_path / "saved.nwgraph"
    saved_selection(path)
    optimized = nw05_export.optimizer.optimize_graph(compiler.load_graph(path))
    out = tmp_path / "optional.nwp"
    with pytest.raises(nw05_export.ExportError, match="point_shadow_casters"):
        nw05_export._compile_profile_package(optimized, out,
            profile_id=nwp_package.OPTIONAL_PROFILE_WAVE_OPS,
            requirements_digest=nwp_package.OPTIONAL_PROFILE_WAVE_OPS_DIGEST,
            generation_modes={}, dxc_executable="must-not-be-invoked", optimization="O2", cache_dir=None,
            allow_unpinned_dxc=False, allow_test_payloads=False)
    assert not out.exists()


def test_direct_reconstruction_preparation_rejects_before_editing_the_source():
    import nw17_reconstruction
    from test_nw13_point_shadow_casters import document, production
    doc = document()
    doc.settings.update(nw05_output_width="1920", nw05_output_height="1080")
    production(doc, lambda p: p["rendering"].update(width=1920, height=1080))
    original = compiler.emit_semantic_graph_text(doc)
    with pytest.raises(ValueError, match="point_shadow_casters"):
        nw17_reconstruction.prepare(doc, "dlaa")
    assert compiler.emit_semantic_graph_text(doc) == original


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
