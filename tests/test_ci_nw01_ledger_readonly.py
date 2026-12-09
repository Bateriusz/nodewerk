"""Exact NW-01 read-only reporting and CLI output boundaries."""

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from size_ledger import (
    SizeLedgerError, _apply_selected_toolchain_pin,
    generate_size_comparison_report, read_only_size_comparison_report,
)


DXC_IDENTITIES = Path("tools/nw01/tool-version-identities.json")


@pytest.fixture
def repo(tmp_path):
    root = tmp_path / "repo"
    for folder in ("benchmarks", "schemas", "shaders"):
        shutil.copytree(ROOT / folder, root / folder)
    for fixture_id in ("empty_player", "clear_present", "compute_shader"):
        path = Path("fixtures") / fixture_id / "fixture.json"
        (root / path.parent).mkdir(parents=True)
        shutil.copyfile(ROOT / path, root / path)
    (root / DXC_IDENTITIES.parent).mkdir(parents=True)
    shutil.copyfile(ROOT / DXC_IDENTITIES, root / DXC_IDENTITIES)
    return root


LEDGER = Path("benchmarks/ledgers/empty-player-msvc-ltcg-release.json")
COMPUTE_LEDGER = Path("benchmarks/ledgers/compute-fixture-msvc-ltcg-release.json")
MANIFEST = Path("benchmarks/toolchain-manifest.v1.json")
SHADER_MANIFEST = Path("shaders/manifest.json")


def snapshot(repo):
    return {path.relative_to(repo): path.read_bytes()
            for folder in ("benchmarks", "schemas", "shaders", "fixtures", "tools")
            for path in (repo / folder).rglob("*") if path.is_file()}


def write(path, value):
    path.write_text(json.dumps(value), encoding="utf-8")


def cli(repo, *args):
    return subprocess.run(
        [sys.executable, "-B", str(ROOT / "tools/verify_nw01.py"),
         "--mode", "ContractsOnly", "--repo-root", str(repo), *map(str, args)],
        capture_output=True, text=True, timeout=30,
    )


def standalone_cli(repo):
    return subprocess.run(
        [sys.executable, "-B", str(ROOT / "tools/size_ledger.py"), "--repo-root", str(repo)],
        capture_output=True, text=True, timeout=30,
    )


def test_current_report_and_contracts_cli_leave_authority_unchanged(repo):
    before = snapshot(repo)
    report = read_only_size_comparison_report(repo)
    assert generate_size_comparison_report(repo) == report
    assert report["selected_toolchain"] == report["smaller_verified_toolchain"] == "msvc-ltcg"
    assert report["comparison_status"] == "verified" and report["ledgers_verified"] == 6
    assert report["selection_reconciled"] is False
    result = cli(repo)
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)["smaller_verified_toolchain"] == "msvc-ltcg"
    standalone = standalone_cli(repo)
    assert standalone.returncode == 0, standalone.stderr
    assert json.loads(standalone.stdout) == report
    assert snapshot(repo) == before


@pytest.mark.parametrize("mutation,message", [
    ("closure flag", "deployment_closure_identical"),
    ("foreign import", "dxc"),
    ("missing PE hash", "non-null size_bytes and sha256"),
    ("wrong PE name", "canonical fixture executable"),
    ("duplicate executable", "canonical fixture executable"),
])
def test_both_report_commands_reject_unqualified_fixture_evidence(repo, mutation, message):
    path = repo / LEDGER
    row = json.loads(path.read_bytes())
    component = row["distributed_components"][0]
    if mutation == "closure flag":
        manifest_path = repo / MANIFEST
        manifest = json.loads(manifest_path.read_bytes())
        next(e for e in manifest["evaluated_toolchains"]
             if e["toolchain_id"] == "msvc-ltcg")["deployment_closure_identical"] = False
        write(manifest_path, manifest)
    elif mutation == "foreign import":
        row["imports"][0]["dll_name"] = "dxcompiler.dll"
    elif mutation == "missing PE hash":
        component["sha256"] = None
    elif mutation == "wrong PE name":
        component["name"] = "nw_clear_present_fixture.exe"
    else:
        # Preserve the measured sum so only the one-executable identity gate catches it.
        component["size_bytes"] -= 1
        row["distributed_components"].append(dict(component, size_bytes=1))
    write(path, row)
    before = snapshot(repo)
    for run in (standalone_cli, cli):
        result = run(repo)
        assert result.returncode != 0 and message in result.stderr
        assert not result.stdout
        assert snapshot(repo) == before


@pytest.mark.parametrize("kind,patch,message", [
    ("ledger", {"offline_dxil_bytes": None, "embedded_in_executable_bytes": None}, "embedded DXIL bytes"),
    ("ledger", {"embedded_in_executable_bytes": 0}, "embedded DXIL bytes"),
    ("ledger", {"embedded_in_executable_bytes": 1}, "embedded DXIL bytes"),
    ("ledger", {"hlsl_source_bytes": 1}, "HLSL source size"),
    ("ledger", {"target_profile": "ps_6_0"}, "canonical offline compute shader"),
    ("manifest", {"verification_status": "unverified"}, "verified offline shader manifest"),
    ("entry", {"compiled_offline_with_dxc": False}, "canonical offline DXC shader contract"),
    ("entry", {"offline_dxil_sha256": None}, "offline DXIL bytes and digest"),
    ("entry", {"hlsl_sha256": "0" * 64}, "exact canonical HLSL source"),
    ("entry", {"runtime_compilation_used": True}, "canonical offline DXC shader contract"),
    ("entry", {"dxc_flags": []}, "canonical offline DXC shader contract"),
    ("entry", {"measured_dxc_version": "11.8.2407.7"}, "canonical offline DXC shader contract"),
    ("entry", {"measured_dxc_version": "1.8.2407.8"}, "canonical offline DXC shader contract"),
    ("entry", {"measured_dxc_version": "1.8.2407"}, "canonical offline DXC shader contract"),
    ("both", {"shader_id": "different_compute_shader"}, "canonical offline DXC shader contract"),
    ("duplicate", {}, "verified offline shader manifest"),
])
def test_both_report_commands_require_verified_compute_shader_accounting(repo, kind, patch, message):
    row_path, manifest_path = repo / COMPUTE_LEDGER, repo / SHADER_MANIFEST
    row, manifest = (json.loads(path.read_bytes()) for path in (row_path, manifest_path))
    if kind in {"ledger", "both"}:
        row["shaders"][0].update(patch)
        write(row_path, row)
    if kind in {"entry", "both"}:
        manifest["shaders"][0].update(patch)
        write(manifest_path, manifest)
    elif kind == "manifest":
        manifest.update(patch)
        write(manifest_path, manifest)
    elif kind == "duplicate":
        manifest["shaders"].append(dict(manifest["shaders"][0]))
        write(manifest_path, manifest)
    before = snapshot(repo)
    for run in (standalone_cli, cli):
        result = run(repo)
        assert result.returncode != 0 and message in result.stderr, result.stderr
        assert not result.stdout
        assert snapshot(repo) == before


@pytest.mark.parametrize("measured_version", ["1.8.2407.7", "1.8.2407.12"])
def test_both_report_commands_accept_exact_committed_dxc_identities(repo, measured_version):
    path = repo / SHADER_MANIFEST
    manifest = json.loads(path.read_bytes())
    manifest["shaders"][0]["measured_dxc_version"] = measured_version
    write(path, manifest)
    before = snapshot(repo)
    for run in (standalone_cli, cli):
        result = run(repo)
        assert result.returncode == 0, result.stderr
        report = json.loads(result.stdout)
        assert report["comparison_status"] == "verified"
        assert report["smaller_verified_toolchain"] == "msvc-ltcg"
        assert snapshot(repo) == before


@pytest.mark.parametrize("mutation,message", [
    ("missing", "tool-version-identities.json"),
    ("duplicate key", "Duplicate JSON key"),
    ("missing pin", "lacks the exact semantic pin"),
    ("duplicate identity", "ambiguous NW-01 DXC identity map"),
    ("non-list identities", "Malformed or ambiguous NW-01 DXC identity map"),
    ("foreign banner", "Contradictory reported banner"),
])
def test_both_report_commands_fail_closed_with_unresolved_dxc_identity_map(repo, mutation, message):
    path = repo / DXC_IDENTITIES
    raw = path.read_text(encoding="utf-8")
    mapping = json.loads(raw)
    artifact = mapping["dxc"]["1.8.2407"]
    if mutation == "missing":
        path.unlink()
    elif mutation == "duplicate key":
        path.write_text('{"schema_version":"1",' + raw[1:], encoding="utf-8")
    else:
        if mutation == "missing pin":
            del mapping["dxc"]["1.8.2407"]
        elif mutation == "duplicate identity":
            artifact["reported_versions"].append(artifact["reported_versions"][0])
        elif mutation == "non-list identities":
            artifact["reported_versions"] = "1.8.2407.7"
        else:
            artifact["reported_banner"] = "dxcompiler.dll: 1.8 - 1.8.2407.8"
        write(path, mapping)
    before = snapshot(repo)
    for run in (standalone_cli, cli):
        result = run(repo)
        assert result.returncode != 0 and message in result.stderr, result.stderr
        assert not result.stdout
        assert snapshot(repo) == before


@pytest.mark.parametrize("unverified", [
    ("msvc-ltcg",), ("clang-cl-lld",), ("msvc-ltcg", "clang-cl-lld"),
])
def test_both_report_commands_distinguish_eligible_selection_and_incomplete_coverage(repo, unverified):
    path = repo / MANIFEST
    manifest = json.loads(path.read_bytes())
    for entry in manifest["evaluated_toolchains"]:
        if entry["toolchain_id"] in unverified:
            entry.update(verification_status="unverified", pdb_debugging_verified=False,
                         deterministic_repro_verified=False, fixture_execution_verified=False)
    write(path, manifest)
    all_pending = len(unverified) == 2
    if all_pending:
        shader_manifest = json.loads((repo / SHADER_MANIFEST).read_bytes())
        shader_manifest["verification_status"] = "unverified"
        shader_manifest["shaders"][0].update(compiled_offline_with_dxc=False, offline_dxil_bytes=None,
                                             offline_dxil_sha256=None, measured_dxc_version=None)
        write(repo / SHADER_MANIFEST, shader_manifest)
    for ledger_path in (repo / "benchmarks" / "ledgers").glob("*.json"):
        row = json.loads(ledger_path.read_bytes())
        if row["toolchain_id"] in unverified:
            row.update(verification_status="unverified",
                       unverified_reason="Synthetic preserved measurements, not qualified.")
            if all_pending and row["fixture_id"] == "compute_shader":
                row["shaders"][0].update(offline_dxil_bytes=None, embedded_in_executable_bytes=None)
            write(ledger_path, row)
    before = snapshot(repo)
    eligible = [tid for tid in ("clang-cl-lld", "msvc-ltcg") if tid not in unverified]
    for run in (standalone_cli, cli):
        result = run(repo)
        if eligible == ["clang-cl-lld"]:
            assert result.returncode != 0 and "only eligible" in result.stderr
            assert "clang-cl-lld" in result.stderr and not result.stdout
        else:
            assert result.returncode == 0, result.stderr
            report = json.loads(result.stdout)
            assert report["comparison_status"] == "incomplete"
            assert report["smaller_verified_toolchain"] is None
            assert report["eligible_toolchains"] == eligible
            assert report["ledgers_verified"] == 3 * len(eligible)
            for pair in report.get("fixture_comparisons", []):
                assert pair["verification_status"] == "unverified"
                assert pair["smaller_toolchain"] is None
        assert snapshot(repo) == before


@pytest.mark.parametrize("field,value,message", [
    ("compiler_version", "19.44.35230", "compiler_version"),
    ("linker_version", "14.44.35230.0", "linker_version"),
    ("fixture_id", "not_a_fixture", "fixture or release profile"),
    ("build_profile", "dev", "fixture or release profile"),
    ("ledger_id", "foreign-release-v1", "fixture or release profile"),
])
def test_wrong_release_row_is_refused_without_rewrites(repo, field, value, message):
    path = repo / LEDGER
    row = json.loads(path.read_bytes())
    row[field] = value
    write(path, row)
    before = snapshot(repo)
    with pytest.raises(SizeLedgerError, match=message):
        read_only_size_comparison_report(repo)
    assert snapshot(repo) == before


@pytest.mark.parametrize("mutation,message", [
    ("duplicate row", "Duplicate release ledger identity"),
    ("missing row", "Missing declared release ledgers"),
    ("duplicate toolchain", "duplicate or unknown evaluated toolchain"),
    ("selected linker drift", "Selected/evaluated toolchain pin mismatch"),
    ("new matched pin with old ledgers", "compiler_version differs"),
    ("missing evidence", "required evidence disagree"),
])
def test_identity_and_evidence_join_refuses_without_rewrites(repo, mutation, message):
    path = repo / MANIFEST
    manifest = json.loads(path.read_bytes())
    msvc = next(row for row in manifest["evaluated_toolchains"] if row["toolchain_id"] == "msvc-ltcg")
    if mutation == "duplicate row":
        shutil.copyfile(repo / LEDGER, (repo / LEDGER).with_name("zz-duplicate.json"))
    elif mutation == "missing row":
        (repo / LEDGER).unlink()
    elif mutation == "duplicate toolchain":
        manifest["evaluated_toolchains"].append(msvc)
    elif mutation == "selected linker drift":
        manifest["selected_toolchain"]["linker_version"] = "14.44.35230.0"
    elif mutation == "new matched pin with old ledgers":
        manifest["selected_toolchain"]["compiler_version"] = msvc["compiler_version"] = "19.44.35230"
    else:
        msvc["pdb_debugging_verified"] = False
    write(path, manifest)
    before = snapshot(repo)
    with pytest.raises(SizeLedgerError, match=message):
        read_only_size_comparison_report(repo)
    assert snapshot(repo) == before


def test_duplicate_json_key_cannot_supply_release_identity(repo):
    path = repo / LEDGER
    original = path.read_text(encoding="utf-8")
    path.write_text('{"build_profile": "dev",' + original[1:], encoding="utf-8")
    before = snapshot(repo)
    with pytest.raises(SizeLedgerError, match="Duplicate JSON key"):
        read_only_size_comparison_report(repo)
    assert snapshot(repo) == before


def test_measured_clang_win_is_not_a_silent_selection_and_tie_keeps_current(repo):
    ledger_path, manifest_path = repo / LEDGER, repo / MANIFEST
    ledger, manifest = (json.loads(path.read_bytes()) for path in (ledger_path, manifest_path))
    msvc = next(row for row in manifest["evaluated_toolchains"] if row["toolchain_id"] == "msvc-ltcg")
    component = next(c for c in ledger["distributed_components"]
                     if c["counted_in_total_distributed_bytes"])

    def set_delta(delta):
        ledger["total_distributed_bytes"] += delta
        component["size_bytes"] += delta
        msvc["empty_player_bytes"] = ledger["total_distributed_bytes"]
        write(ledger_path, ledger)
        write(manifest_path, manifest)

    set_delta(65536)
    before = snapshot(repo)
    with pytest.raises(SizeLedgerError, match="clang-cl-lld.*smaller verified"):
        read_only_size_comparison_report(repo)
    assert snapshot(repo) == before
    result = cli(repo)
    assert result.returncode != 0 and "clang-cl-lld" in result.stderr
    assert snapshot(repo) == before

    _apply_selected_toolchain_pin(manifest, "clang-cl-lld")
    manifest["selected_toolchain"]["selection_rationale"] = "Authored selection for this control."
    write(manifest_path, manifest)
    before = snapshot(repo)
    report = read_only_size_comparison_report(repo)
    assert report["selected_toolchain"] == report["smaller_verified_toolchain"] == "clang-cl-lld"
    assert snapshot(repo) == before

    fields = ("empty_player_bytes", "clear_present_bytes", "compute_fixture_bytes")
    totals = [sum(row[field] for field in fields) for row in manifest["evaluated_toolchains"]]
    set_delta(min(totals) - max(totals))
    before = snapshot(repo)
    assert read_only_size_comparison_report(repo)["smaller_verified_toolchain"] == "clang-cl-lld"
    assert snapshot(repo) == before


def test_contracts_summary_fresh_paths_only_and_no_benchmark_capture(repo):
    before = snapshot(repo)
    (repo / "build").mkdir()
    for output in (repo.parent / "outside.json", repo / "build" / "summary.json"):
        result = cli(repo, "--summary-json", output)
        assert result.returncode == 0, result.stderr
        text = output.read_bytes()
        assert json.loads(text)["mode"] == "ContractsOnly"
        assert cli(repo, "--summary-json", output).returncode != 0
        assert output.read_bytes() == text

    uncreated = (repo / "schemas" / "new", repo.parent / "missing-dir")
    for output in (repo / MANIFEST, repo / "benchmarks" / "new.json", repo / "not-build.json",
                   *(parent / "nested.json" for parent in uncreated)):
        assert cli(repo, "--summary-json", output).returncode != 0
        if output != repo / MANIFEST:
            assert not output.exists()
    assert all(not parent.exists() for parent in uncreated)
    result = cli(repo, "--record-benchmark", "rtx_4060_desktop")
    assert result.returncode != 0 and "cannot be combined" in result.stderr
    assert snapshot(repo) == before


def test_contracts_summary_rejects_symlink_and_hardlink_aliases(repo):
    before = snapshot(repo)
    try:
        directory_link = repo.parent / "redirect"
        directory_link.symlink_to(repo / "benchmarks", target_is_directory=True)
        leaf_link = repo.parent / "dangling.json"
        leaf_link.symlink_to(repo / "benchmarks" / "uncreated.json")
        hardlink = repo.parent / "hardlink.json"
        os.link(repo / MANIFEST, hardlink)
    except OSError as exc:
        pytest.skip(f"host cannot create file aliases: {exc}")
    for output in (directory_link / "new.json", leaf_link, hardlink):
        assert cli(repo, "--summary-json", output).returncode != 0
    assert snapshot(repo) == before
    assert not (repo / "benchmarks" / "new.json").exists()
    assert not (repo / "benchmarks" / "uncreated.json").exists()
