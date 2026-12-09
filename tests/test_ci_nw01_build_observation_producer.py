"""Portable tests of private BuildChecks producer boundaries; no native tools run."""

import hashlib
import json
from pathlib import Path
import subprocess
import sys

import pytest


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import verify_nw01 as verifier  # noqa: E402


def dxc_enrollment(tmp_path):
    dxc = tmp_path / "dxc.exe"
    dxc.write_bytes(b"fixture bytes; never launched")
    return dxc, {
        "dxc_path": str(dxc), "dxc_sha256": hashlib.sha256(dxc.read_bytes()).hexdigest(),
        "dxc_version": "1.8.2407.12",
    }


def test_six_private_configures_use_enrolled_file_and_strip_parent_environment(tmp_path, monkeypatch):
    dxc, context = dxc_enrollment(tmp_path)
    work = tmp_path / "work"
    work.mkdir()
    for key in ("GH_TOKEN", "GITHUB_OUTPUT", "ACTIONS_RUNTIME_TOKEN"):
        monkeypatch.setenv(key, "parent-only")
    env = verifier._private_build_environment(work)
    env.update({verifier._DXC_PATH_ENV: str(dxc), verifier._DXC_HASH_ENV: context["dxc_sha256"]})
    monkeypatch.setattr(verifier, "find_dxc_executable", lambda: str(dxc))
    assert verifier._verify_enrolled_dxc(ROOT, context, check_selection=True) == dxc
    monkeypatch.setattr(verifier.shutil, "which", lambda name: name)
    configs = []
    pin_sha256 = hashlib.sha256((ROOT / "benchmarks/toolchain-manifest.v1.json").read_bytes()).hexdigest()

    def fake_run(command, **kwargs):
        assert not {verifier._DXC_PATH_ENV, verifier._DXC_HASH_ENV,
                    "GH_TOKEN", "GITHUB_OUTPUT", "ACTIONS_RUNTIME_TOKEN"} & kwargs["env"].keys()
        if "-S" in command:
            assert f"-DNW_DXC_EXECUTABLE:FILEPATH={dxc}" in command
            build = Path(command[command.index("-B") + 1])
            assert command.count("-DNW_HOSTED_CONFIGURE_AUTHORITY:STRING=current-source-v1") == 1
            assert command.count(f"-DNW_HOSTED_CONFIGURE_PIN_SHA256:STRING={pin_sha256}") == 1
            assert (build / ".nw-hosted-configure-v1").read_bytes() == (
                f"current-source-v1\n{build.name}\n{pin_sha256}\n".encode("ascii")
            )
            configs.append(build.name)

    monkeypatch.setattr(verifier.subprocess, "run", fake_run)
    monkeypatch.setattr(verifier, "compare_two_build_directories", lambda *a, **k: {"all_artifacts_match": True})
    monkeypatch.setattr(verifier, "verify_debug_symbol_evidence", lambda *a, **k: {"verified": True})
    verifier.build_and_compare_two_clean_directories(tmp_path, work / "clang-a", work / "clang-b",
                                                    private_env=env, hosted_pin_sha256=pin_sha256)
    verifier.build_and_compare_two_msvc_clean_directories(tmp_path, work / "msvc-a", work / "msvc-b",
                                                         private_env=env, hosted_pin_sha256=pin_sha256)
    verifier.build_and_verify_debug_symbols(tmp_path, "clang-cl-lld", work / "clang-dev", private_env=env, hosted_pin_sha256=pin_sha256)
    verifier.build_and_verify_debug_symbols(tmp_path, "msvc-ltcg", work / "msvc-dev", private_env=env, hosted_pin_sha256=pin_sha256)
    assert configs == ["clang-a", "clang-b", "msvc-a", "msvc-b", "clang-dev", "msvc-dev"]
    dxc.write_bytes(b"changed")
    fresh = tmp_path / "fresh"
    with pytest.raises(ValueError, match="bytes changed"):
        verifier.build_and_compare_two_clean_directories(tmp_path, fresh / "clang-a", fresh / "clang-b",
                                                        private_env=env, hosted_pin_sha256=pin_sha256)
    assert len(configs) == 6


@pytest.mark.parametrize("switch", ["selected-path", "reported-version"])
def test_preconfigure_rejects_foreign_path_or_unapproved_version(tmp_path, monkeypatch, switch):
    dxc, context = dxc_enrollment(tmp_path)
    other = tmp_path / "other" / "dxc.exe"
    other.parent.mkdir()
    other.write_bytes(dxc.read_bytes())
    if switch == "reported-version":
        context["dxc_version"] = "1.8.2407.8"
    monkeypatch.setattr(verifier, "find_dxc_executable",
                        lambda: str(other if switch == "selected-path" else dxc))
    with pytest.raises(ValueError):
        verifier._verify_enrolled_dxc(ROOT, context, check_selection=True)

    monkeypatch.setattr(verifier.platform, "system", lambda: "Windows")
    monkeypatch.setattr(verifier.platform, "machine", lambda: "AMD64")
    work = tmp_path / "work"
    work.mkdir()

    def forbid(*args, **kwargs):
        pytest.fail("unapproved enrollment reached native configure")

    monkeypatch.setattr(verifier, "build_and_compare_two_clean_directories", forbid)
    rejected = verifier._run_private_build_checks(ROOT, work, tmp_path / "unused", context)
    assert rejected["concrete_failures"] == ["dxc_enrollment"]
    assert str(dxc) not in json.dumps(rejected)


@pytest.mark.parametrize("foreign", [False, True])
def test_private_pdb_member_is_bound_to_exact_development_role(tmp_path, monkeypatch, foreign):
    build = tmp_path / "clang-dev"
    guid = "1" * 32
    filenames = verifier.DEBUG_FIXTURE_EXECUTABLES
    names = {path.encode(): path for path in filenames}
    for executable in filenames:
        fixture = verifier.DEBUG_FIXTURE_IDS[executable]
        stage = build / "staging" / fixture
        stage.mkdir(parents=True)
        (stage / executable).write_bytes(executable.encode())
        pdb = (build / "other" if foreign else stage) / Path(executable).with_suffix(".pdb").name
        pdb.parent.mkdir(parents=True, exist_ok=True)
        pdb.write_bytes(verifier.PDB_MSF_SIGNATURE + executable.encode())

    def fake_pe(raw):
        basename = Path(names[raw]).with_suffix(".pdb").name
        pdb = (build / "other" if foreign else build) / basename
        return {"machine": 0x8664, "codeview_entries": [
            {"signature": "RSDS", "guid": guid, "age": 1, "pdb_path": str(pdb)}
        ]}

    monkeypatch.setattr(verifier, "parse_pe64_sections_and_imports", fake_pe)
    monkeypatch.setattr(verifier, "parse_pdb_guid_and_age", lambda raw: {"guid": guid, "age": 1})
    result = verifier.verify_debug_symbol_evidence(build, private_build=True)
    assert result["verified"] is not foreign
    for row in result["artifacts"]:
        if foreign:
            assert "pdb_member" not in row
        else:
            member = Path(row["pdb_member"])
            assert member.parts == ("staging", verifier.DEBUG_FIXTURE_IDS[row["executable"]], row["pdb_file"])
            assert row["pdb_sha256"] == hashlib.sha256((build / member).read_bytes()).hexdigest()


def recovery_line(name, category, code):
    tail = 'detail="simulated" recovery="resume safely"'
    if name == "InboxRuntimeBlocker":
        tail = (
            "INBOX_RUNTIME_BLOCKER win_build=22631 d3d12_dll=10.0.22631.4317 "
            'feature=D3D12CreateDevice / SM_6_0 summary="baseline unavailable" recovery="resume safely"'
        )
    return (f"[NW-DIAG][exit_code={code}][name={name}][category={category}]"
            f"[stage=simulated_failure_injection][hr=0x80004005] {tail}\n")


@pytest.mark.parametrize("mutation", ["none", "wrong-exit", "wrong-stage", "wrong-hr", "duplicate",
                                    "overlong", "missing-blocker-field"])
def test_private_recovery_records_exact_once_executed_original_case_observations(tmp_path, monkeypatch, mutation):
    work = tmp_path / "work"
    work.mkdir()
    scratch = tmp_path / "parent-recovery"
    (scratch / "failure-recovery").mkdir(parents=True)
    env = {"TMPDIR": str(scratch)}
    arm = work / "clang-a"
    executable = arm / "staging" / "empty_player" / "nw_empty_player.exe"
    executable.parent.mkdir(parents=True)
    executable.write_bytes(b"not an executable")
    specs = {name: (category, code) for name, category, code in verifier.FAILURE_RECOVERY_CASES}
    called = []

    def fake_run(command, **kwargs):
        name = command[2]
        assert command == [str(executable), "--simulate-failure", name, "--diagnostics"]
        called.append(name)
        category, exit_code = specs[name]
        stderr = recovery_line(name, category, exit_code)
        if name == "InboxRuntimeBlocker":
            if mutation == "wrong-exit":
                exit_code = 11
            elif mutation == "wrong-stage":
                stderr = stderr.replace("simulated_failure_injection", "different_stage")
            elif mutation == "wrong-hr":
                stderr = stderr.replace("80004005", "80004004")
            elif mutation == "duplicate":
                stderr += stderr
            elif mutation == "overlong":
                stderr += "x" * 4097
            elif mutation == "missing-blocker-field":
                stderr = stderr.replace(" win_build=22631", "")
        return subprocess.CompletedProcess(command, exit_code, str(tmp_path), stderr)

    monkeypatch.setattr(verifier.subprocess, "run", fake_run)
    result = verifier.run_failure_recovery_checks(arm, private_env=env)
    assert called == list(specs)
    assert result["passed"] is (mutation == "none")
    assert result["distinct_exit_codes"] is (mutation != "wrong-exit")
    assert result["pe_sha256"] == hashlib.sha256(executable.read_bytes()).hexdigest()
    assert str(tmp_path) not in json.dumps(result) and "baseline unavailable" not in json.dumps(result)
    if mutation == "none":
        assert result["observed_exit_codes"] == [11, 25, 36, 60, 61]
        assert result["cases"][1]["diagnostic"] == {
            "exit_code": 25, "name": "InboxRuntimeBlocker", "category": "device_and_capability",
            "stage": "simulated_failure_injection", "hr": "80004005",
            "blocker_fields": ["win_build", "d3d12_dll", "feature", "summary", "recovery"],
        }


@pytest.mark.parametrize("changed", [False, True])
def test_private_context_report_drops_path_and_rechecks_parent_bytes(tmp_path, monkeypatch, changed):
    dxc, enrolled = dxc_enrollment(tmp_path)
    root = tmp_path / "private"
    root.mkdir()
    context = {
        "schema": 1, "role": "BuildChecks", "source": "a" * 40, "tree": "b" * 40,
        "pin_sha256": "c" * 64, "repository": "Bateriusz/nodewerk",
        "workflow_ref": "Bateriusz/nodewerk/.github/workflows/ci.yml@refs/heads/main",
        "job": "windows-native-proofs", "run": 1, "attempt": 1, "plan_id": "d" * 64,
        "invocation_id": "e" * 32, **enrolled,
    }
    expected, summary = tmp_path / "expected.json", root / "build-checks.json"
    expected.write_text(json.dumps(context), encoding="utf-8")
    monkeypatch.setattr(verifier, "_verify_build_context", lambda *args: None)

    def fake_build(repo, work, measurements, private):
        assert private == context
        if changed:
            dxc.write_bytes(b"changed after admission")
        return {"checks": {}, "concrete_failures": []}

    monkeypatch.setattr(verifier, "_run_private_build_checks", fake_build)
    if changed:
        with pytest.raises(ValueError, match="bytes changed"):
            verifier.run_build_checks_invocation(ROOT, root, expected, summary, authority="current-source-v1")
        assert not summary.exists()
    else:
        code, report = verifier.run_build_checks_invocation(ROOT, root, expected, summary, authority="current-source-v1")
        raw = summary.read_bytes()
        assert code == 1 and str(dxc).encode() not in raw
        assert report["expected_context_sha256"] == hashlib.sha256(expected.read_bytes()).hexdigest()
        assert report["invocation_context"] == {key: value for key, value in context.items() if key != "dxc_path"}
