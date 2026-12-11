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
from test_nw06_raster_spatial_package import linked_model, native_reader, roundtrip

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


@pytest.mark.skipif(os.name != "nt", reason="pinned Windows spatial export and CPU-only package checker required")
def test_real_windows_spatial_studio_export_and_native_reader(tmp_path, monkeypatch):
    """Ordinary linked PE and native package admission; no graphics execution."""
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
    subprocess.run([str(cmake), "--build", str(build), "--target", "nw06_capability_check",
                    "--parallel", "2"], cwd=ROOT, check=True, timeout=300)
    assert facts == release_inputs.configuration(build)
    checker = build / "nw06_capability_check.exe"
    assert checker.is_file() and not checker.is_symlink()
    session = editor.GraphEditorSession.open(FIXTURES / "neutral-filter-a.nwgraph")
    recipe = json.loads(session.parameter("render", "rgb_filter")[0])
    recipe["output_gain_code"] = 128
    assert session.set_parameter("render", "rgb_filter", [json.dumps(recipe, separators=(",", ":"))]).valid
    saved = session.save(tmp_path / "saved.nwgraph")
    reopened = editor.GraphEditorSession.open(saved)
    assert reopened.semantic_digest_canonical and reopened.semantic_digest == session.semantic_digest
    result = reopened.export(tmp_path / "windows-export",
        settings=export.ExportSettings(byte_ceiling=None, player_template=str(template)), dxc_executable=str(dxc))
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


def mixed_source(directory):
    # Reuse the existing ordinary film constructor, then replace only B's
    # saved source by old raster v2. The parent still selects A -> B -> A.
    linked_model(directory, (1920, 1080))
    child = load("neutral-off")
    child.settings.update(nw06_output_width="1920", nw06_output_height="1080")
    (directory / "b.nwgraph").write_text(compiler.emit_semantic_graph_text(child), encoding="utf-8")
    return compiler.load_graph(directory / "master.nwgraph")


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
