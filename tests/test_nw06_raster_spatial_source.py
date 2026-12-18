"""Ordinary v3 source, Studio and real-DXC controls; no GPU-pixel claim.

Native NW02 owns raw tokens, kinds and canonical identity. The procedural
compiler owns the opaque JSON recipe. These are deliberately separate checks.
"""
from copy import deepcopy
from dataclasses import replace
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

from test_nw06_raster_lighting import native
from test_nw06_raster_spatial_package import linked_model, native_reader, reject, roundtrip

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "tools/ci")]
import nw03_compiler as compiler
import nw05_export as export
import nw05_optimizer as optimizer
import nw06_export as raster_export
import nw06_raster as raster
import nw08_editor as editor
import nw20_composition as composition
import nw20_whole_film as whole
import nwp_package as wire
import nwp_raster as ownership
import raster_shader_verify as replay
import release_sample_delivery as delivery
import bunt_raster_spatial as spatial_witness
import start004_projection_native as projection_witness
import start004_actor_native as actor_witness
import start003_actor_source as start003_source

FIXTURES = ROOT / "fixtures/nw06/raster-spatial"


def load(name="neutral-filter-a"):
    return compiler.load_graph(FIXTURES / (name + ".nwgraph"))


def authored_recipe(text):
    return "  param rgb_filter " + json.dumps(text, ensure_ascii=True)


@pytest.fixture(scope="module")
def native_helper():
    executable = compiler._ensure_nw02_digest_binary()
    if executable is None:
        if compiler._nw02_digest_compiler() is None:
            pytest.skip("raster spatial source grammar requires a C++20 compiler")
        pytest.fail("the real NW02 source helper did not build")
    return executable


@pytest.mark.parametrize("mutation,valid", [
    ("ordinary", True), ("adjacent-directive-and-key", True),
    ("hex-escaped-json", True), ("adjacent-empty-value", True),
    ("nbsp-directive", False), ("nbsp-key", False),
    ("missing-value", False), ("extra-value", False),
    ("unterminated-value", False), ("unknown-key", False),
])
def test_raw_v3_parameter_tokens_agree_in_native_python_and_studio(
        native_helper, tmp_path, monkeypatch, mutation, valid):
    monkeypatch.delenv("NODEWERK_NW03_TEST_DIGEST", raising=False)
    baseline = FIXTURES / "neutral-filter-a.nwgraph"
    raw = baseline.read_text(encoding="utf-8")
    line = next(row for row in raw.splitlines() if row.startswith("  param rgb_filter "))
    changed = {
        "ordinary": line,
        "adjacent-directive-and-key": line.replace("param rgb_filter", 'pa"ram" rgb"_filter"'),
        "hex-escaped-json": line.replace("{", r"\x7b", 1),
        "adjacent-empty-value": line + '""',
        "nbsp-directive": line.replace("param rgb_filter", "param\u00a0rgb_filter"),
        "nbsp-key": line.replace("rgb_filter ", "rgb_filter\u00a0", 1),
        "missing-value": "  param rgb_filter",
        "extra-value": line + ' "extra"',
        "unterminated-value": line[:-1],
        "unknown-key": line.replace("rgb_filter", "rgb_filter_extra", 1),
    }[mutation]
    source = tmp_path / "raw.nwgraph"
    source.write_text(raw.replace(line, changed), encoding="utf-8")
    document, diagnostics = compiler.parse_graph_text(source.read_text(encoding="utf-8"))
    assert (document is not None and not diagnostics) is valid
    expected = native(native_helper, "digest", baseline).stdout.strip()
    for command in ("validate", "digest"):
        result = native(native_helper, command, source)
        assert result.returncode == (0 if valid else 1), (mutation, result.stdout, result.stderr)
        if valid and command == "digest":
            assert result.stdout.strip() == expected
    with compiler._verified_nw02_executable(native_helper.resolve(), native_helper.parent.resolve()):
        if valid:
            session = editor.GraphEditorSession.open(source)
            assert session.semantic_digest_canonical and session.semantic_digest == expected
            saved = session.save(tmp_path / "saved.nwgraph")
            reopened = editor.GraphEditorSession.open(saved)
            assert reopened.semantic_digest == expected and reopened.semantic_digest_canonical
            assert raster.lower_program(reopened.document) == raster.lower_program(load())
        else:
            with pytest.raises(compiler.CompilerError):
                editor.GraphEditorSession.open(source)
            monkeypatch.setattr(compiler, "resolve_dxc", lambda *a: pytest.fail("invalid source reached DXC"))
            with pytest.raises(compiler.CompilerError):
                compiler.compile_package(source, tmp_path / "invalid.nwp")
            assert not (tmp_path / "invalid.nwp").exists()


@pytest.mark.parametrize("mutation", ["duplicate", "unknown", "boolean", "nonfinite", "empty", "bad-json"])
def test_native_string_identity_does_not_claim_procedural_recipe_admission(
        native_helper, tmp_path, monkeypatch, mutation):
    monkeypatch.delenv("NODEWERK_NW03_TEST_DIGEST", raising=False)
    document = load()
    recipe = document.nodes["render"].params["rgb_filter"][0]
    text = {
        "duplicate": recipe.replace('"version":1', '"version":1,"version":1'),
        "unknown": recipe[:-1] + ',"history":1}',
        "boolean": recipe.replace('"input_gain_code":256', '"input_gain_code":true'),
        "nonfinite": recipe.replace('"input_gain_code":256', '"input_gain_code":NaN'),
        "empty": "", "bad-json": "{",
    }[mutation]
    assert text != recipe
    raw = (FIXTURES / "neutral-filter-a.nwgraph").read_text(encoding="utf-8")
    line = next(row for row in raw.splitlines() if row.startswith("  param rgb_filter "))
    source = tmp_path / "opaque.nwgraph"
    source.write_text(raw.replace(line, authored_recipe(text)), encoding="utf-8")
    # Native schema admission is intentionally not a JSON semantic parser.
    assert native(native_helper, "validate", source).returncode == 0
    assert native(native_helper, "digest", source).returncode == 0
    monkeypatch.setattr(compiler, "resolve_dxc", lambda *a: pytest.fail("invalid recipe reached DXC"))
    for action in (lambda: compiler.load_graph(source), lambda: editor.GraphEditorSession.open(source),
                   lambda: compiler.compile_package(source, tmp_path / "invalid.nwp")):
        with pytest.raises(compiler.CompilerError):
            action()
    assert not (tmp_path / "invalid.nwp").exists()


@pytest.fixture(scope="module")
def real_dxc():
    dxc = compiler.resolve_dxc()
    if dxc is None or compiler._nw02_digest_compiler() is None:
        pytest.skip("real DXC and C++20 are required for spatial source export")
    assert compiler._ensure_nw02_digest_binary() is not None, "the real NW02 source helper did not build"
    return str(dxc)


def compile_source(source, output, dxc):
    report = compiler.compile_package(source, output, dxc_executable=dxc,
                                      allow_unpinned_dxc=sys.platform != "win32")
    raw = output.read_bytes()
    model = wire.decode_package(raw, allow_dev=True)
    assert report["source_graph"]["semantic_digest_test_identity"] is False
    assert report["package"]["sha256"] == sha256(raw).hexdigest()
    assert bool(model.flags & 1) is (sys.platform == "win32")
    for shader in model.shaders:
        checked = compiler.validate_dxil_container(shader.blob, allow_test_container=False,
                                                   reject_debug_reflection=True)
        assert checked["shader_model"] == shader.target and checked["feature_flags"] == 0
    return model, report


def test_real_studio_recipe_edit_reopen_compile_and_restore(real_dxc, tmp_path, monkeypatch):
    monkeypatch.delenv("NODEWERK_NW03_TEST_DIGEST", raising=False)
    native_helper = compiler._ensure_nw02_digest_binary()
    with compiler._verified_nw02_executable(native_helper.resolve(), native_helper.parent.resolve()):
        session = editor.GraphEditorSession.open(FIXTURES / "neutral-filter-a.nwgraph")
        original = session.parameter("render", "rgb_filter")
        changed = json.loads(original[0]); changed["output_gain_code"] = 128
        values = (original, [json.dumps(changed, separators=(",", ":"))], original)
        snapshots = []
        for index, value in enumerate(values):
            assert session.set_parameter("render", "rgb_filter", value).valid
            source = session.save(tmp_path / f"edit-{index}.nwgraph")
            reopened = editor.GraphEditorSession.open(source)
            assert reopened.semantic_digest_canonical
            assert reopened.semantic_digest == session.semantic_digest
            model, _ = compile_source(source, tmp_path / f"edit-{index}.nwp", real_dxc)
            snapshots.append((session.semantic_digest, wire.encode_package(model), raster.lower_program(reopened.document)))
        assert snapshots[0] == snapshots[2] and snapshots[0][:2] != snapshots[1][:2]
        assert snapshots[0][2].resources == snapshots[1][2].resources
        original_model, edited_model = [wire.decode_package(snapshot[1], allow_dev=True) for snapshot in snapshots[:2]]
        assert spatial_witness.neutral_reload_init_counts(original_model, edited_model) == (0, 8)
        changed_roles = [(left.shader_id, left.entry_point) for left, right in
                         zip(original_model.shaders, edited_model.shaders, strict=True) if left != right]
        assert changed_roles == [(13, "RasterSpatialTapCS")]
        changed_entries = {a.generated.entry_point for a, b in zip(snapshots[0][2].shaders,
                           snapshots[1][2].shaders, strict=True) if a.generated != b.generated}
        assert changed_entries == {"RasterSpatialTapCS"}
        baseline = session.semantic_digest
        assert not session.set_parameter("render", "rgb_filter", ['{"version":true}']).valid
        assert session.semantic_digest == baseline
        saved = session.save(tmp_path / "last-valid.nwgraph")
        assert editor.GraphEditorSession.open(saved).semantic_digest == baseline
        # A local Linux export must stop at its real Windows-player prerequisite;
        # compile-package above is the genuine available NWP export, not a PE.
        if sys.platform != "win32":
            with pytest.raises(editor.EditorError, match="configured Windows player template"):
                session.export(tmp_path / "pe", settings=export.ExportSettings(byte_ceiling=None),
                               dxc_executable=real_dxc, allow_unpinned_dxc=True)

        # Keep the neutral sequence above and separately exercise the current
        # editable production child at its authored FHD extent.
        current = projection_witness.historical_v3_sources(projection_witness.authenticated_sources())
        live = tmp_path / "historical-start004.nwgraph"
        live.write_bytes(current[projection_witness.STOCK])
        session = editor.GraphEditorSession.open(live)
        assert session.semantic_digest_canonical
        original_digest = session.semantic_digest
        original_document = deepcopy(session.document)
        original = session.parameter("render", "rgb_filter")
        changed = json.loads(original[0]); changed["output_gain_code"] = 128
        assert changed != json.loads(original[0])
        values = (original, [json.dumps(changed, separators=(",", ":"))], original)
        snapshots = []
        for index, value in enumerate(values):
            assert session.set_parameter("render", "rgb_filter", value).valid
            source = session.save(tmp_path / f"start004-edit-{index}.nwgraph")
            reopened = editor.GraphEditorSession.open(source)
            assert reopened.semantic_digest_canonical
            assert reopened.semantic_digest == session.semantic_digest
            unchanged = deepcopy(reopened.document)
            unchanged.nodes["render"].params["rgb_filter"] = list(original)
            for field in ("schema_version", "profile_id", "requirements_digest", "settings", "nodes", "layout"):
                assert getattr(unchanged, field) == getattr(original_document, field)
            model, report = compile_source(source, tmp_path / f"start004-edit-{index}.nwp", real_dxc)
            assert report["source_graph"]["canonical_semantic_digest"] == session.semantic_digest
            leaf = raster.lower_program(reopened.document)
            proof = ownership.parse_ownership(model)
            assert len(model.shaders) == 34 and len(proof.banks) == 1
            assert (proof.banks[0].width, proof.banks[0].height) == (1920, 1080)
            assert [(r.width, r.height) for r in model.resources if r.pass_family == ownership.SPATIAL] == [(128, 64)] * 2
            snapshots.append((source.read_bytes(), session.semantic_digest, wire.encode_package(model), leaf))
        assert snapshots[0] == snapshots[2] and snapshots[0][:3] != snapshots[1][:3]
        assert snapshots[0][1] == original_digest
        before, edited = [wire.decode_package(snapshot[2], allow_dev=True) for snapshot in snapshots[:2]]
        for field in ("resources", "parameters", "root_signatures", "initialization", "frame"):
            assert getattr(before, field) == getattr(edited, field)
        assert [(a.shader_id, a.entry_point) for a, b in zip(before.shaders, edited.shaders, strict=True)
                if a != b] == [(33, "RasterSpatialTapCS")]
        assert [(a.shader_id, a.generated.entry_point) for a, b in
                zip(snapshots[0][3].shaders, snapshots[1][3].shaders, strict=True)
                if a.generated != b.generated] == [(33, "RasterSpatialTapCS")]
        restored_text = session.source_text
        assert not session.set_parameter("render", "rgb_filter", ['{"version":true}']).valid
        assert session.semantic_digest == original_digest and session.source_text == restored_text
        saved = session.save(tmp_path / "start004-last-valid.nwgraph")
        reopened = editor.GraphEditorSession.open(saved)
        assert reopened.semantic_digest_canonical and reopened.semantic_digest == original_digest
        assert saved.read_bytes() == snapshots[0][0]


def signature(dxc, role, blob, directory, label):
    path = directory / (label + ".dxil")
    path.write_bytes(blob)
    parts, digest = replay.layout(blob, role.target)
    dumped = subprocess.run([dxc, "-dumpbin", str(path)], capture_output=True, check=True, timeout=30).stdout
    normalized = replay.program(dumped, "windows" if sys.platform == "win32" else "linux", digest,
                                entry=role.entry_point, target=role.target, group=role.thread_group, family=role.family)
    return parts, normalized


def test_real_dxc_ordinary_source_roles_reject_valid_foreign_shader_donors(real_dxc, tmp_path, monkeypatch):
    monkeypatch.delenv("NODEWERK_NW03_TEST_DIGEST", raising=False)
    document = load()
    model, _ = compile_source(FIXTURES / "neutral-filter-a.nwgraph", tmp_path / "actual.nwp", real_dxc)
    leaf = raster.lower_program(document)
    selected = [role for role in leaf.shaders if role.generated.entry_point in
                {"RasterSpatialSeedCS", "RasterSpatialTapCS", "RasterOutputCS"}]
    for role in selected:
        actual = next(shader for shader in model.shaders if shader.shader_id == role.shader_id)
        fresh = compiler.compile_generated_shader(role.generated, tmp_path / f"raster-{role.shader_id}.dxil",
                    dxc_executable=real_dxc, allow_unpinned_dxc=sys.platform != "win32")
        assert fresh["blob"] == actual.blob
        signature(real_dxc, role.generated, actual.blob, tmp_path, f"intact-{role.shader_id}")
    final = [role for role in selected if role.generated.entry_point == "RasterSpatialTapCS"][-1]
    old = final.generated
    edited = deepcopy(document)
    recipe = json.loads(edited.nodes["render"].params["rgb_filter"][0])
    recipe["output_gain_code"] = 128
    edited.nodes["render"].params["rgb_filter"] = [json.dumps(recipe)]
    donor = next(role.generated for role in raster.lower_program(edited).shaders if role.shader_id == final.shader_id)
    intact = next(shader for shader in model.shaders if shader.shader_id == final.shader_id)
    foreign = compiler.compile_generated_shader(donor, tmp_path / "grade-donor.dxil",
                    dxc_executable=real_dxc, allow_unpinned_dxc=sys.platform != "win32")["blob"]
    # Same entry, root, group, valid package checksum and closed ownership do
    # not confer authority to use a shader compiled from another recipe.
    forged = replace(model, shaders=[replace(s, blob=foreign) if s.shader_id == final.shader_id else s
                                    for s in model.shaders])
    assert wire.decode_package(wire.encode_package(forged), allow_dev=True) == forged
    assert ownership.parse_ownership(forged) == ownership.parse_ownership(model)
    assert signature(real_dxc, old, intact.blob, tmp_path, "intact") != signature(real_dxc, old, foreign, tmp_path, "foreign")
    # The ordinary export binder also refuses stale role receipts before wire
    # publication. Structural bytes here isolate that independent source gate.
    optimized = optimizer.optimize_graph(document)
    source = optimized.materialize_document(apply_accepted_fusions=False)
    rows = raster_export._compile_raster_shaders(source, (64, 48), dxc_executable=None,
        optimization="O2", allow_unpinned_dxc=False, allow_test_payloads=True, working_directory=tmp_path)
    with pytest.raises(ValueError, match="compiled role does not match the saved graph"):
        raster_export.build_package(optimized, document=edited, shader_rows=rows,
                                    width=64, height=48, allow_test_payloads=True)


def test_real_dxc_legacy_v1_v2_point_packages_keep_identical_program_bytes(real_dxc, tmp_path, monkeypatch):
    monkeypatch.delenv("NODEWERK_NW03_TEST_DIGEST", raising=False)
    baseline = compiler.load_graph(ROOT / "fixtures/nw06/raster-lighting/neutral-stock-point.nwgraph")
    observations = []
    for version in ("1.0.0", "2.0.0"):
        document = deepcopy(baseline)
        document.nodes["render"].version = version
        source = tmp_path / (version + ".nwgraph")
        source.write_text(compiler.emit_semantic_graph_text(document), encoding="utf-8")
        model, report = compile_source(source, tmp_path / (version + ".nwp"), real_dxc)
        assert not any(row.pass_family == ownership.SPATIAL for row in model.resources)
        assert not any(row.entry_point.startswith("RasterSpatial") for row in model.shaders)
        observations.append((model, report["source_graph"]["semantic_digest"], raster.lower_program(document)))
    before, after = observations
    assert before[1] != after[1]  # Authored operator version remains source identity.
    assert before[2] == after[2]
    for field in ("resources", "parameters", "root_signatures", "initialization", "frame", "shaders"):
        assert getattr(before[0], field) == getattr(after[0], field)


def _windows_neutral_spatial_studio_export(tmp_path, monkeypatch):
    """Reusable neutral graph, linked PE and native package admission."""
    from ci import release_inputs
    from native_uhd_smoke import checker_output
    import production_distribution as shipping

    monkeypatch.delenv("NODEWERK_NW03_TEST_DIGEST", raising=False)
    template = Path(os.environ["NW08A_PLAYER_TEMPLATE"]).resolve(strict=True)
    dxc = Path(os.environ["NW08A_DXC_EXE"]).resolve(strict=True)
    source = shipping.git(ROOT, "rev-parse", "HEAD").decode().strip()
    build = export._cmake_build_root_from_template(template)
    facts = release_inputs.configuration(build)
    shipping.verify_build_facts(facts, {"source": source}, ROOT, native=True)
    entries = release_inputs.cache_entries(build)
    cmake = Path(entries["CMAKE_COMMAND"][1])
    assert cmake.is_absolute() and cmake.is_file() and cmake.name.lower() == "cmake.exe"
    checker = build / "nw06_capability_check.exe"
    if os.environ.get("GITHUB_JOB") != "focused-tests":
        subprocess.run([str(cmake), "--build", str(build), "--target", "nw06_capability_check",
                        "--parallel", "2"], cwd=ROOT, check=True, timeout=300)
    assert facts == release_inputs.configuration(build)
    assert checker.is_file() and not checker.is_symlink()
    # Each ordinary PE specializes manifest-dependent compile flags. Reuse
    # one private generated-player root, preserving the authenticated generic
    # template/checker configuration and its separate audio-OFF contract.
    procedural_build = tmp_path / "shared-spatial-procedural-build"
    assert procedural_build.resolve() != build.resolve() and not procedural_build.exists()
    procedural_settings = export.ExportSettings(byte_ceiling=None, player_template=str(template),
                                                specialized_build_root=str(procedural_build))
    session = editor.GraphEditorSession.open(FIXTURES / "neutral-filter-a.nwgraph")
    recipe = json.loads(session.parameter("render", "rgb_filter")[0])
    recipe["output_gain_code"] = 128
    assert session.set_parameter("render", "rgb_filter", [json.dumps(recipe, separators=(",", ":"))]).valid
    saved = session.save(tmp_path / "saved.nwgraph")
    reopened = editor.GraphEditorSession.open(saved)
    assert reopened.semantic_digest_canonical and reopened.semantic_digest == session.semantic_digest
    result = reopened.export(tmp_path / "windows-export",
        settings=procedural_settings, dxc_executable=str(dxc))
    artifact = result.artifacts[wire.COMMON_PROFILE_ID]
    model = wire.decode_package(artifact.package_bytes, allow_dev=False)
    assert model.flags == 1 and len(ownership.parse_ownership(model).banks) == 1
    assert sum(r.pass_family == ownership.SPATIAL for r in model.resources) == 2
    assert artifact.executable_bytes is not None
    embedded, manifest = export.extract_embedded_package(artifact.executable_bytes)
    assert embedded == artifact.package_bytes and json.loads(manifest) == artifact.manifest
    output = Path(result.output_directory)
    assert (output / artifact.executable_name).read_bytes() == artifact.executable_bytes
    packages = list(output.glob("*.nwp"))
    assert len(packages) == 1 and packages[0].read_bytes() == artifact.package_bytes
    checked = subprocess.run([str(checker), str(packages[0])], cwd=ROOT, check=True,
                             capture_output=True, text=True, timeout=30)
    assert checked.stdout == checker_output(model) and not checked.stderr
    assert facts == release_inputs.configuration(build)
    procedural_facts = release_inputs.configuration(procedural_build)
    shipping.verify_build_facts(procedural_facts, {"source": source}, ROOT, native=True)
    assert procedural_facts["tools"] == facts["tools"]
    assert procedural_facts["effective"]["NW_GENERATED_PLAYER_AUDIO"] == "OFF"
    return (release_inputs, checker_output, shipping, dxc, source, build, facts,
            checker, procedural_build, procedural_settings, procedural_facts)


@pytest.mark.skipif(os.name != "nt", reason="pinned Windows spatial export and CPU-only package checker required")
def test_real_windows_neutral_spatial_studio_export_and_native_reader(tmp_path, monkeypatch):
    _windows_neutral_spatial_studio_export(tmp_path, monkeypatch)


@pytest.mark.skipif(os.name != "nt", reason="pinned Windows spatial export and CPU-only package checker required")
def test_real_windows_spatial_studio_export_and_native_reader(tmp_path, monkeypatch):
    """Explicit authored Candytron actor and spatial export qualification."""
    if os.environ.get("GITHUB_JOB") == "focused-tests":
        from start004_focused import run_studio

        run_studio()
    else:
        windows_actor_studio_export(tmp_path, monkeypatch)


def windows_actor_studio_export(tmp_path, monkeypatch, *, candidate=None):
    (release_inputs, checker_output, shipping, dxc, source, build, facts,
     checker, procedural_build, procedural_settings, procedural_facts) = _windows_neutral_spatial_studio_export(tmp_path, monkeypatch)
    tree = shipping.git(ROOT, "rev-parse", "HEAD^{tree}").decode().strip()
    target = actor_witness.current_target(source, tree)
    root = shipping.owned_scratch_root(tmp_path)
    out, work = root / "candytron-delivery", root / "candytron-work"
    out.mkdir()
    work.mkdir()
    shipping.stage_sources(ROOT, target, out)
    document, film = actor_witness.current_film(target, out)
    live = tmp_path / "current-start004.nwgraph"
    live.write_bytes((out / "source" / projection_witness.STOCK).read_bytes())
    baseline = editor.GraphEditorSession.open(live)
    original_digest = actor_witness.CURRENT_SEMANTIC_DIGEST
    assert baseline.semantic_digest_canonical and baseline.semantic_digest == original_digest
    original_cage = raster.read(baseline.document).primary.cage
    changed_actor = json.loads(baseline.parameter("actor_surface", "recipe")[0])
    changed_actor["positions"][491][0] += 1 / 4096
    assert baseline.set_parameter("actor_surface", "recipe", [json.dumps(changed_actor)]).valid
    edited_digest = baseline.semantic_digest
    assert edited_digest != original_digest
    assert not baseline.set_parameter("actor_surface", "recipe", ["{}"]).valid
    assert baseline.semantic_digest == edited_digest
    edited = editor.GraphEditorSession.open(baseline.save(tmp_path / "edited-start004.nwgraph"))
    assert edited.semantic_digest == edited_digest
    edited_cage = raster.read(edited.document).primary.cage
    assert edited_cage.index_bytes == original_cage.index_bytes and edited_cage.vertex_bytes != original_cage.vertex_bytes
    assert baseline.undo().valid and baseline.semantic_digest == original_digest
    original_document = baseline.document
    protected_paths = tuple(Path(path) for path in (procedural_settings.player_template, checker, dxc,
                                                     build/"CMakeCache.txt", procedural_build/"CMakeCache.txt"))
    protected = [sha256(path.read_bytes()).hexdigest() for path in protected_paths]

    def reopen_projection(name, extent):
        projected = deepcopy(original_document)
        projected.settings.update(nw06_output_width=str(extent[0]), nw06_output_height=str(extent[1]))
        path = tmp_path / (name + ".nwgraph")
        path.write_text(editor.emit_graph_text(projected), encoding="utf-8", newline="\n")
        session = editor.GraphEditorSession.open(path)
        reopened = editor.GraphEditorSession.open(session.save(path))
        assert reopened.semantic_digest_canonical and reopened.semantic_digest == session.semantic_digest
        assert (raster.read(reopened.document).width, raster.read(reopened.document).height) == extent
        unchanged = deepcopy(reopened.document)
        for key in ("nw06_output_width", "nw06_output_height"):
            unchanged.settings[key] = original_document.settings[key]
        for field in ("schema_version", "profile_id", "requirements_digest", "settings", "nodes", "layout"):
            assert getattr(unchanged, field) == getattr(original_document, field)
        return reopened

    # These are genuine ordinary direct PE exports. The fixed source recipe
    # stays 128x64 while only the two allowed output settings are projected.
    for label, extent in (("FHD", (1920, 1080)), ("QHD", (2560, 1440))):
        reopened = reopen_projection("start004-" + label, extent)
        private = tmp_path / ("private-actor-" + label)
        assert not private.exists()
        result = reopened.export(tmp_path / ("windows-start004-" + label),
            settings=replace(procedural_settings, specialized_build_root=str(private)), dxc_executable=str(dxc))
        artifact = result.artifacts[wire.COMMON_PROFILE_ID]
        model = wire.decode_package(artifact.package_bytes, allow_dev=False)
        projection_witness.direct_model(reopened.document, model)
        proof = ownership.parse_ownership(model)
        assert model.flags == 1 and len(proof.banks) == 1 and len(model.shaders) == actor_witness.CURRENT_DIRECT_ROLES
        assert len(proof.banks[0].parts) == 4
        assert (proof.banks[0].width, proof.banks[0].height) == extent
        assert [(r.width, r.height) for r in model.resources if r.pass_family == ownership.SPATIAL] == [(128, 64)] * 2
        assert [r.size_bytes for r in model.resources if r.name == "output"] == [16 * extent[0] * extent[1]]
        assert artifact.executable_bytes is not None
        embedded, manifest = export.extract_embedded_package(artifact.executable_bytes)
        assert embedded == artifact.package_bytes and json.loads(manifest) == artifact.manifest
        output = Path(result.output_directory)
        assert (output / artifact.executable_name).read_bytes() == artifact.executable_bytes
        packages = list(output.glob("*.nwp"))
        assert len(packages) == 1 and packages[0].read_bytes() == artifact.package_bytes
        checked = subprocess.run([str(checker), str(packages[0])], cwd=ROOT, check=True,
                                 capture_output=True, text=True, timeout=30)
        assert checked.stdout == checker_output(model) and not checked.stderr
        private_facts = release_inputs.configuration(private)
        shipping.verify_build_facts(private_facts, {"source": source}, ROOT, native=True)
        assert private_facts["tools"] == facts["tools"]
        assert [sha256(path.read_bytes()).hexdigest() for path in protected_paths] == protected
        assert facts == release_inputs.configuration(build)
        assert procedural_facts == release_inputs.configuration(procedural_build)

    # The direct UHD transaction reaches real source compilation before
    # ordinary buffer admission rejects its oversized presented resource.
    reopened = reopen_projection("start004-UHD", (3840, 2160))
    real_compile = compiler.compile_generated_shader
    compiled = []

    def observe_compile(shader, *args, **kwargs):
        assert not kwargs.get("allow_test_payloads", False) and not kwargs.get("allow_unpinned_dxc", False)
        result = real_compile(shader, *args, **kwargs)
        compiled.append((shader.hlsl_sha256, shader.entry_point, shader.target))
        return result

    failed_output = tmp_path / "windows-start004-UHD"
    rejected_build = tmp_path / "private-actor-UHD"
    assert not rejected_build.exists()
    with monkeypatch.context() as observed:
        observed.setattr(compiler, "compile_generated_shader", observe_compile)
        with pytest.raises(wire.PackageValidationError, match=r"buffer resource 'output' size 132710400 is outside 1\.\.67108864"):
            reopened.export(failed_output,
                settings=replace(procedural_settings, specialized_build_root=str(rejected_build)), dxc_executable=str(dxc))
    expected = [(role.generated.hlsl_sha256, role.generated.entry_point, role.generated.target)
                for role in raster.lower_program(reopened.document).shaders]
    assert len(expected) == actor_witness.CURRENT_DIRECT_ROLES and compiled == list(dict.fromkeys(expected))
    assert not list(failed_output.rglob("*.nwp")) and not list(failed_output.rglob("*.exe"))
    assert [sha256(path.read_bytes()).hexdigest() for path in protected_paths] == protected
    assert facts == release_inputs.configuration(build)
    assert procedural_facts == release_inputs.configuration(procedural_build)

    # The complete current master has the existing CFA1 UHD allowance. Use
    # the production catalog/source kit and the real CLI film linker, which
    # owns a separate pinned audio-ON build and actual --verify-assets run.
    from film_pe import embedded_package
    graph = shipping.film_source(target, out)
    film_build = work / "shared-film-build"
    assert film_build.resolve() != build.resolve() and not film_build.exists()
    assert film_build.resolve() != procedural_build.resolve()
    labels = ("FHD", "UHD") if candidate is not None else ("UHD",)
    for label in labels:
        profile, = [profile for profile in shipping.PROFILES if profile["name"] == label]
        player = work / label / "nodewerk-player.exe"
        player.parent.mkdir()
        subprocess.run([sys.executable, str(ROOT / "tools/nodewerkc.py"), "export", str(graph), str(player),
                        "--render-profile", profile["render_profile"], "--dxc", str(dxc), "--film-build-dir", str(film_build)],
                       cwd=ROOT, check=True)
        exported = player.with_suffix(".export")
        for produced, name in ((player, "nodewerk-player.exe"), (exported / "film.nwp", "film.nwp"),
                               (exported / "composition.json", "composition.json")):
            assert produced.is_file() and not produced.is_symlink()
            shipping.write_new(out, label + "/" + name, produced.read_bytes())
        film_facts = release_inputs.configuration(film_build)
        shipping.verify_build_facts(film_facts, {"source": source}, ROOT, native=False)
        assert film_facts["effective"]["NW_BUILD_AUDIO"] == "ON"
        assert facts["effective"]["NW_BUILD_AUDIO"] == "OFF" and facts == release_inputs.configuration(build)
        assert procedural_facts == release_inputs.configuration(procedural_build)
        report = json.loads((out / label / "composition.json").read_bytes())
        assert report["native_assets_verified"] is True
        raw = (out / label / "film.nwp").read_bytes()
        assert embedded_package(player.read_bytes()) == raw
        model = wire.decode_package(raw, allow_dev=False)
        row = {"role": shipping.FILM_ROLE, "extent": profile["extent"], "shared_build": "shared-film-build",
               "inbox_imports": shipping.pe_imports(player)}
        import nwp_raster_grouped as grouped
        if grouped.stencil_fingerprints(model.parameters,model.root_signatures,model.initialization):
            # Windows is the producer. The sealed Focused Linux receiver authenticates the
            # original archive and independently replays the actual Windows DXIL.
            shipping._reopen_film_structure(target, out, profile, row)
        else:
            shipping.verify_film(target, out, profile, row)
        current_candytron_program(document, film, model, tuple(profile["extent"]), report)
        verified = subprocess.run([str(out / label / "nodewerk-player.exe"), "--verify-assets"], cwd=work, check=True,
                                  capture_output=True, text=True, timeout=30)
        assert not verified.stderr
        assert f"NW_FILM_PACKAGE_SHA256={sha256(raw).hexdigest()} NW_FILM_SCORE_SHA256={sha256(film.score).hexdigest()}" in verified.stdout.splitlines()
        assert "NW_FILM_ASSETS=verified cues:20 titles:0 score_end:4712621 presentation_end:4712621" in verified.stdout.splitlines()
        checked = subprocess.run([str(checker), str(out / label / "film.nwp")], cwd=ROOT, check=True,
                                 capture_output=True, text=True, timeout=30)
        assert checked.stdout == checker_output(model) and not checked.stderr
        if label == "FHD":
            assert candidate is not None and not candidate.exists()
            for member in sorted((out / "source").iterdir()):
                shipping.write_new(candidate, "source/" + member.name, member.read_bytes())
            for member in ("nodewerk-player.exe", "film.nwp", "composition.json"):
                shipping.write_new(candidate, "FHD/" + member, (out / "FHD" / member).read_bytes())
            shipping.write_new(candidate, "candidate-facts.json", json.dumps(
                {"build": film_facts, "row": row}, sort_keys=True).encode())


def mixed_source(directory):
    # Reuse the existing ordinary film constructor, then replace only B's
    # saved source by old raster v2. The parent still selects A -> B -> A.
    linked_model(directory, (1920, 1080))
    child = load("neutral-off")
    child.settings.update(nw06_output_width="1920", nw06_output_height="1080")
    (directory / "b.nwgraph").write_text(compiler.emit_semantic_graph_text(child), encoding="utf-8")
    return compiler.load_graph(directory / "master.nwgraph")


def current_candytron_program(document, film, model, extent, report):
    """Check the already authenticated current film through the ordinary readers."""
    assert (film.width, film.height) == (1920, 1080)
    assert len(film.clips) == 20 and film.end == film.score_end == 4712621
    assert film.titles == () and film.credit is None
    assert sha256(film.score).hexdigest() == "63f1da31492c6f4bae415df090bfdd55fb3c0c82fc4f6eccdc3d4d1ee0c5e023"
    selected = [(i, clip) for i, clip in enumerate(film.clips) if clip.node in projection_witness.TARGETS]
    assert [i for i, _ in selected] == [1, 7, 10]
    assert [(clip.start, clip.end, clip.local_start) for _, clip in selected] == [row[:3] for row in projection_witness.CUTS]

    atlas = whole.overlay_atlas(film, extent)
    lowered = whole.lower_program(document, film, atlas, extent)
    rows = delivery.raster_program_rows(document, film, model, lowered)
    identity = document.semantic_identity()
    assert not identity.is_test
    fingerprint = dict(graph=identity.digest, dxil=model.capability.toolchain_dxc_version,
        optimization="O2", scenes=[clip.sources for clip in film.clips],
        shaders=[(role.hlsl_sha256, role.entry_point, role.target) for role in lowered[5]],
        overlay_sha256=sha256(atlas).hexdigest(), score_sha256=sha256(film.score).hexdigest())
    assert model.capability.compiler_fingerprint == "sha256:v1:" + sha256(wire.canonical_json_bytes(fingerprint)).hexdigest()
    assert (len(model.shaders), len(model.resources), len(model.root_signatures),
            len(model.initialization), len(model.frame)) == (actor_witness.CURRENT_LINKED_ROLES, 69, 42, 650, 697)
    assert model.audio_song == film.score
    assert bool(model.flags & 1) is (sys.platform == "win32")
    assert model.flags & wire.AUDIO_EXTENSION_FLAG
    assert [(r.name, r.size_bytes) for r in model.resources if r.resource_id == whole.OUTPUT] == [
        ("output", 16 * extent[0] * extent[1])]
    for shader in model.shaders:
        checked = compiler.validate_dxil_container(shader.blob, allow_test_container=False,
                                                   reject_debug_reflection=True)
        assert checked["shader_model"] == shader.target and checked["feature_flags"] == 0

    proof = ownership.parse_ownership(model)
    scratch = [r for r in model.resources if r.pass_family == ownership.SPATIAL]
    assert len(scratch) == 4 and [(r.width, r.height) for r in scratch] == [(128, 64)] * 4
    scratch_ids = {r.resource_id for r in scratch}
    assert sorted(len(bank.shaders) for bank in proof.banks) == [28, 57, 57]
    bank = actor_witness.authored_bank(proof, rows, film, (1, 7, 10), actor_witness.CURRENT_SOURCE_SHA256)
    room = actor_witness.authored_bank(proof, rows, film, start003_source.OCCURRENCES, start003_source.SOURCE_SHA256)
    actor_scratch, room_scratch = scratch_ids & bank.resources, scratch_ids & room.resources
    assert len(actor_scratch) == len(room_scratch) == 2 and actor_scratch.isdisjoint(room_scratch)
    assert all((part.width, part.height) == extent for part in proof.banks)
    assert all(left.resources.isdisjoint(right.resources) for i, left in enumerate(proof.banks)
               for right in proof.banks[i + 1:])
    selected_rows = [row for row in rows if row["slot"] in bank.shaders
                     and row["family"] in {ownership.SPATIAL, ownership.OUTPUT}]
    assert [row["slot"] for row in selected_rows] == list(range(79, 86))
    assert [row["entry"] for row in selected_rows] == ["RasterSpatialSeedCS", *(["RasterSpatialTapCS"] * 5), "RasterOutputCS"]
    occurrences = [[i, actor_witness.CURRENT_SOURCE_SHA256] for i, _ in selected]
    assert all(row["occurrences"] == occurrences for row in selected_rows)
    assert actor_witness.current_linked_roles(model, rows, film) == tuple(range(79, 86))
    cues = [(i, tuple(arg.value for arg in op.operands)) for i, op in enumerate(model.frame)
            if op.opcode == "frame.select_cue"]
    assert [values for _, values in cues] == [(clip.start, clip.end, clip.local_start) for clip in film.clips]
    for ordinal, ((start, _), end) in enumerate(zip(cues, [i for i, _ in cues[1:]] + [len(model.frame)], strict=True)):
        body = tuple(model.frame[start + 1:end - 8])
        used = {arg.value for op in body for arg in op.operands if arg.type == "resource_ref"} & scratch_ids
        if ordinal in (1, 7, 10):
            assert body == bank.body and used == actor_scratch
        elif ordinal in (2, 8):
            assert body == room.body and used == room_scratch
        else:
            assert not used
    assert sum(tuple(model.frame[begin:end]) == bank.body for begin, end in proof.body_spans) == 3
    assert sum(tuple(model.frame[begin:end]) == room.body for begin, end in proof.body_spans) == 2
    assert report["source"] == projection_witness.MASTER and report["semantic_digest"] == film.digest
    assert report["render_extent"] == list(extent) and report["render_output_bytes"] == 16 * extent[0] * extent[1]
    assert report["package_sha256"] == sha256(wire.encode_package(model)).hexdigest()
    assert report["score_sha256"] == sha256(film.score).hexdigest()
    assert report["clip_count"] == 20 and report["score_end"] == report["presentation_end"] == 4712621
    return film, lowered


def check_current_room_authority(source, target, revision, tree):
    originals = projection_witness.authenticated_sources()
    frozen = actor_witness.historical_v4_sources(originals)
    sample = source / "source"
    master = sample / projection_witness.MASTER
    room = sample / actor_witness.ROOM
    selected = b'  param production "start003.nwgraph"\n  param duration 14999\n  param local_start '
    expected = frozen[projection_witness.MASTER]
    assert expected.count(selected + b"0\n") == 1
    assert master.read_bytes() == expected.replace(selected + b"0\n", selected + b"349083\n")
    assert {name for name, old in frozen.items() if (sample / name).read_bytes() != old} == {
        projection_witness.MASTER, actor_witness.ROOM, projection_witness.STOCK}
    room_doc = start003_source.current_graph(room.read_bytes())
    rendered = raster.read(room_doc)
    track = projection_witness.descriptor(room_doc)
    assert (len(rendered.passes), len(rendered.layers), rendered.aspect) == (2, 1, (4, 3))
    assert rendered.camera["position"] == (1.15625, 1.1953125, -0.9489898681640625)
    assert rendered.light["range"] == 168.375 and rendered.directional is None
    assert (track["start_q16"], track["end_q16"]) == (32750, 165614)
    assert [tuple(w[k] for k in ("local_begin", "local_end", "master_begin")) for w in track["windows"]] == [
        (0, 349083, 523625), (349083, 364082, 1876322)]
    layer, = rendered.layers
    assert (layer.ticks[0], layer.ticks[1474], len(layer.ticks)) == (0, 349199, 2745)
    assert layer.offsets[1473] == (-65280, -65280, -65280)
    for wrong_source, wrong_tree in ((actor_witness.HISTORICAL_V4_COMMIT, tree), (revision, actor_witness.HISTORICAL_V4_TREE)):
        with pytest.raises(ValueError, match="checkout source or tree differs"):
            actor_witness.current_target(wrong_source, wrong_tree)
    for path, invalid in ((master, expected), (master, master.read_bytes().replace(selected + b"349083", selected + b"1")),
                          (room, start003_source.frozen_room()[actor_witness.ROOM]),
                          (sample / projection_witness.STOCK, frozen[projection_witness.STOCK]),
                          (sample / "start01.nwgraph", frozen["start01.nwgraph"] + b"\n")):
        original = path.read_bytes()
        try:
            path.write_bytes(invalid)
            with pytest.raises(ValueError, match="packaged source differs from planned Git blob"):
                actor_witness.current_film(target, source)
        finally:
            path.write_bytes(original)
    actor_witness.current_film(target, source)


@pytest.mark.parametrize("profile,extent", [("1080p", (1920, 1080)), ("1440p", (2560, 1440)), ("2160p", (3840, 2160))])
def test_real_dxc_mixed_v3_v2_v3_reentry_projects_and_binds_source(
        real_dxc, request, tmp_path, monkeypatch, profile, extent):
    monkeypatch.delenv("NODEWERK_NW03_TEST_DIGEST", raising=False)
    native_reader = request.getfixturevalue("native_reader")
    source_dir = tmp_path / "source"; source_dir.mkdir()
    document = mixed_source(source_dir)
    film = composition.read(document)
    result = whole.export(document, tmp_path / "export", dxc=real_dxc,
                          allow_unpinned_dxc=sys.platform != "win32", render_profile=profile)
    model = wire.decode_package((tmp_path / "export" / result["package_file"]).read_bytes(), allow_dev=True)
    proof = ownership.parse_ownership(model)
    assert len(proof.banks) == 2 and len(proof.body_spans) == 3
    first, old, again = proof.body_spans
    assert model.frame[first[0]:first[1]] == model.frame[again[0]:again[1]]
    assert model.frame[first[0]:first[1]] != model.frame[old[0]:old[1]]
    scratch = {r.resource_id for r in model.resources if r.pass_family == ownership.SPATIAL}
    assert len(scratch) == 2 and scratch <= proof.banks[0].resources
    assert scratch.isdisjoint(proof.banks[1].resources)
    assert proof.banks[0].resources.isdisjoint(proof.banks[1].resources)
    assert all((bank.width, bank.height) == extent for bank in proof.banks)
    assert model.audio_song == film.score
    lowered = whole.lower_program(document, film, whole.overlay_atlas(film, extent), extent)
    rows = delivery.raster_program_rows(document, film, model, lowered)
    spatial = [row for row in rows if row["family"] == ownership.SPATIAL]
    assert len(spatial) == 3 and all([occ[0] for occ in row["occurrences"]] == [0, 2] for row in spatial)
    assert [(r.width, r.height) for r in model.resources if r.pass_family == ownership.SPATIAL] == [(17, 13)] * 2
    roundtrip(native_reader, tmp_path, model)
    # A valid wire instruction can select another local tick. Saved source
    # reconstruction must still reject it, independently of shader bytes.
    frame = list(model.frame)
    selected = next(i for i, row in enumerate(frame) if row.opcode == "frame.select_cue")
    operands = list(frame[selected].operands)
    operands[2] = replace(operands[2], value=1)
    frame[selected] = replace(frame[selected], operands=tuple(operands))
    with pytest.raises(ValueError, match="schedule disagrees with source"):
        delivery.check_raster_program(document, film, replace(model, frame=frame), lowered)


@pytest.mark.parametrize("profile,extent", [("1080p", (1920, 1080)), ("1440p", (2560, 1440)), ("2160p", (3840, 2160))])
def test_real_dxc_current_candytron_profiles_bind_actual_source(
        real_dxc, request, tmp_path, monkeypatch, profile, extent):
    """On-demand exact authored master/peer export; independent of the neutral engine case."""
    monkeypatch.delenv("NODEWERK_NW03_TEST_DIGEST", raising=False)
    import production_distribution as shipping

    native_reader = request.getfixturevalue("native_reader")
    revision = shipping.git(ROOT, "rev-parse", "HEAD").decode().strip()
    tree = shipping.git(ROOT, "rev-parse", "HEAD^{tree}").decode().strip()
    target = actor_witness.current_target(revision, tree)
    source = tmp_path / "candytron-source"
    shipping.stage_sources(ROOT, target, source)
    document, film = actor_witness.current_film(target, source)
    if profile == "1080p":
        check_current_room_authority(source, target, revision, tree)
    output = tmp_path / "candytron-export"
    result = whole.export(document, output, dxc=real_dxc,
                          allow_unpinned_dxc=sys.platform != "win32", render_profile=profile)
    raw = (output / result["package_file"]).read_bytes()
    model = wire.decode_package(raw, allow_dev=sys.platform != "win32")
    assert result["render_profile"] == profile
    film, lowered = current_candytron_program(document, film, model, extent, result)
    native_directory = tmp_path / "candytron-native"
    native_directory.mkdir()
    roundtrip(native_reader, native_directory, model)
    if profile == "1080p":
        rows = delivery.raster_program_rows(document, film, model, lowered)
        spatial = actor_witness.current_linked_roles(model, rows, film)
        assert spatial == tuple(range(79, 86))
        first_slot, second_slot = spatial[1:3]
        room_vs = next(row["slot"] for row in rows if row["entry"] == "RasterVS"
                       and [occ[0] for occ in row["occurrences"]] == [2, 8])
        bunt_vs = next(row["slot"] for row in rows if row["entry"] == "RasterVS"
                       and [occ[0] for occ in row["occurrences"]] == [0])
        for target, donor in ((first_slot, second_slot), (77, 75), (room_vs, bunt_vs)):
            expected_blob = model.shaders[target - 1].blob
            projection_witness.require_role_bytes(expected_blob, model.shaders[target - 1].blob)
            rejected = projection_witness.reject_compiled_donor(model, target, donor,
                lambda changed, target=target, expected=expected_blob:
                    projection_witness.require_role_bytes(expected, changed.shaders[target - 1].blob),
                allow_dev=sys.platform != "win32")
            assert rejected["structural_admission"] and rejected["source_replay_rejected"]
        for mutation in ("wrong-occurrence", "foreign-child", "omitted-occurrence", "wrong-source-ordinal"):
            changed_rows = deepcopy(rows)
            target = changed_rows[first_slot-1]
            if mutation == "wrong-occurrence":
                target["occurrences"][0][0] = 0
            elif mutation == "foreign-child":
                target["occurrences"][0][1] = "0" * 64
            elif mutation == "omitted-occurrence":
                target["occurrences"].pop()
            else:
                target["ordinal"] += 1
            with pytest.raises(ValueError, match="current actor (bank is not restricted|spatial source ordinals differ)"):
                actor_witness.current_linked_roles(model, changed_rows, film)

        # Retain actual compiled shader bytes while independently exercising
        # both ordinary package readers on wrong roots and missing/reordered
        # first-occurrence filter stages. No test DXIL or extra export is used.
        first_tap = next(i for i, row in enumerate(model.frame)
                         if row.opcode == "frame.dispatch" and row.operands[-1].value == first_slot)
        second_tap = next(i for i, row in enumerate(model.frame)
                          if row.opcode == "frame.dispatch" and row.operands[-1].value == second_slot)
        begin, middle, end = first_tap - 4, second_tap - 4, second_tap + 1
        assert middle - begin == end - middle == 5
        frame = list(model.frame)
        records = list(model.shaders)
        records[first_slot-1] = replace(records[first_slot-1], root_signature_id=records[spatial[-1]-1].root_signature_id)
        mutations = (
            ("wrong-filter-root", replace(model, shaders=records)),
            ("omitted-filter-stage", replace(model, frame=frame[:begin] + frame[middle:])),
            ("reordered-filter-stages", replace(model,
                frame=frame[:begin] + frame[middle:end] + frame[begin:middle] + frame[end:])),
        )
        for name, changed in mutations:
            with pytest.raises(ValueError, match="(schedule disagrees with source|wrong order, entry, stage, family, group or root)"):
                delivery.raster_program_rows(document, film, changed, lowered)
            reject(native_reader, native_directory, changed, monkeypatch, name,
                   codes=("package_raster_schedule", "package_shader_root_signature"))
    frame = list(model.frame)
    selected = [i for i, row in enumerate(frame) if row.opcode == "frame.select_cue"][1]
    operands = list(frame[selected].operands)
    operands[2] = replace(operands[2], value=1)
    frame[selected] = replace(frame[selected], operands=tuple(operands))
    changed = wire.decode_package(wire.encode_package(replace(model, frame=frame)), allow_dev=sys.platform != "win32")
    with pytest.raises(ValueError, match="schedule disagrees with source"):
        delivery.check_raster_program(document, film, changed, lowered)
