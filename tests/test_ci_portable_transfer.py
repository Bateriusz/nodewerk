import json
import re
from pathlib import Path
import subprocess
import sys
from zipfile import ZipFile

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools" / "ci"))

from tools.ci import portable_lane as lane
from tools.ci import portable_transfer as transfer
import portable_mode


IDENTITY = {"repository": "Bateriusz/nodewerk", "workflow": "Bateriusz/nodewerk/.github/workflows/ci.yml@refs/pull/42/merge",
            "run": "12", "attempt": "2", "revision": "b" * 40, "tree": "c" * 40,
            "base": "a" * 40, "plan": "d" * 64}
BIND = {"upload_id": "91", "archive_sha": "e" * 64, "payload_sha": "f" * 64}


def role_job(role, bindings=BIND, *, attempt=2):
    marker = f"Attest portable upload {role} 12 {attempt} " + " ".join(bindings.values())
    return {"name": transfer.job_name(role, ""), "run_id": 12, "run_attempt": attempt, "status": "completed",
            "conclusion": "success", "steps": [
                {"name": "Upload immutable portable " + role, "number": 4,
                 "status": "completed", "conclusion": "success"},
                {"name": marker, "number": 5, "status": "completed", "conclusion": "success"}]}


def test_real_role_attestation_rejects_prior_attempt_and_id_alias():
    role = lane.PREP
    job = role_job(role)
    assert transfer.attestation(role, BIND, IDENTITY, [job], "") == BIND
    with pytest.raises(ValueError, match="successful producer"):
        transfer.attestation(role, BIND, IDENTITY, [role_job(role, attempt=1)], "")
    with pytest.raises(ValueError, match="successful producer"):
        transfer.attestation(role, BIND, IDENTITY, [job, job], "")
    with pytest.raises(ValueError, match="named upload"):
        transfer.attestation(role, {**BIND, "upload_id": "92"}, IDENTITY, [job], "")
    job["steps"][0]["conclusion"] = "failure"
    with pytest.raises(ValueError, match="named upload"):
        transfer.attestation(role, BIND, IDENTITY, [job], "")


def test_selective_failure_precedes_evidence(monkeypatch):
    operations = []
    monkeypatch.setattr(lane.product_plan, "report_failed_operations", operations.append)
    needs = {"plan": {"result": "success"}, "portable-theta": {"result": "failure"},
             "portable-stairwell": {"result": "success", "outputs": BIND}}
    with pytest.raises(ValueError, match="portable-theta: required=True, actual=failure"):
        transfer.assert_state(needs, ("plan", "portable-theta", "portable-stairwell"))
    assert operations == [needs]


def test_archive_digest_and_exact_members_are_required(tmp_path):
    archive = tmp_path / "source.zip"
    with ZipFile(archive, "w") as record:
        record.writestr("payload.json", "{}")
    dst = tmp_path / "exact"
    transfer.unpack(archive, dst, {"payload.json"}, lane.sha(archive))
    assert (dst / "payload.json").read_text() == "{}"
    with pytest.raises(ValueError, match="archive digest"):
        transfer.unpack(archive, tmp_path / "unverified", {"payload.json"}, "0" * 64)
    with ZipFile(archive, "w") as record:
        record.writestr("../payload.json", "{}")
    with pytest.raises(ValueError, match="foreign members"):
        transfer.unpack(archive, tmp_path / "foreign", {"payload.json"}, lane.sha(archive))
    assert not (tmp_path / "payload.json").exists()


def test_scope_role_and_attempt_revalidated_at_final_boundary(tmp_path):
    stage = tmp_path / "aggregate"
    stage.mkdir()
    (stage / "junit.xml").write_text("<testsuites/>", encoding="utf-8")
    result = {"schema": lane.FORMAT, "identity": IDENTITY, "partition": "a" * 64,
              "producers": {lane.PREP: BIND}, "nodes": 42, "junit_sha256": lane.sha(stage / "junit.xml")}
    lane.write(stage / "receipt.json", result)
    info = {**BIND, "payload_sha": lane.sha(stage / "receipt.json")}
    transfer.verify_aggregate(stage, info, IDENTITY, {lane.PREP: BIND})
    with pytest.raises(ValueError, match="stale"):
        transfer.verify_aggregate(stage, info, {**IDENTITY, "attempt": "3"}, {lane.PREP: BIND})
    with pytest.raises(ValueError, match="foreign"):
        transfer.verify_aggregate(stage, info, IDENTITY, {"portable-theta": BIND})


def test_additive_capability_marker_and_exact_legacy_ancestry(monkeypatch):
    old = "a" * 40
    new = "b" * 40
    bad = "c" * 40
    ancestry = set()
    authorized = []

    def git(*args):
        if args[0] == "ls-tree":
            text = "" if args[1] == old else f"100644 blob {'d' * 40}\t{portable_mode.MARKER}\n"
        elif args[0] == "show":
            text = json.dumps(portable_mode.V2 if args[1].startswith(new) else {"version": 99})
        else:
            ancestry.add(args[2:])
            return subprocess.CompletedProcess([], 0 if args[2:] in {
                (portable_mode.LAST_LEGACY, "refs/remotes/origin/main"), (old, portable_mode.LAST_LEGACY)
            } else 1, "", "")
        return subprocess.CompletedProcess([], 0, text, "")

    def authorize(source, *, profile):
        authorized.append((source, profile))

    options = {"profile": "production", "run": git, "source_authorize": authorize}
    assert portable_mode.decide(old, trusted_historical=True, **options) == "v1"
    assert ancestry == {(portable_mode.LAST_LEGACY, "refs/remotes/origin/main"),
                        (old, portable_mode.LAST_LEGACY)}
    assert authorized == [(old, "production")]
    with pytest.raises(ValueError, match="lacks its exact"):
        portable_mode.decide(old, trusted_historical=False, **options)
    assert portable_mode.decide(new, trusted_historical=False, **options) == "v2"
    with pytest.raises(ValueError, match="malformed or unsupported"):
        portable_mode.decide(bad, trusted_historical=True, **options)


def test_qualified_checker_requires_same_job_exact_path_and_bytes(tmp_path, monkeypatch):
    import test_nw06_export as example
    monkeypatch.setattr(example, "REPO_ROOT", tmp_path)
    monkeypatch.setenv("NODEWERK_NW53_CHECKER_REQUIRED", "1")
    expected = tmp_path / "build/nw53-host-checker/nw06_capability_check"
    elsewhere = tmp_path / "build/looks-like/nw06_capability_check"
    elsewhere.parent.mkdir(parents=True)
    elsewhere.write_bytes(b"foreign")
    elsewhere.chmod(0o755)
    monkeypatch.setenv("NODEWERK_NW53_CHECKER_PATH", str(elsewhere))
    with pytest.raises(AssertionError, match="wrong NW-06 checker path"):
        example._portable_capability_checker()
    monkeypatch.setenv("NODEWERK_NW53_CHECKER_PATH", str(expected))
    with pytest.raises(AssertionError, match="missing or stale"):
        example._portable_capability_checker()
    expected.parent.mkdir()
    expected.write_bytes(b"only path control; no native claim")
    expected.chmod(0o755)
    monkeypatch.setenv("NODEWERK_NW53_CHECKER_SHA256", "0" * 64)
    with pytest.raises(AssertionError, match="wrong NW-06 checker digest"):
        example._portable_capability_checker()
    monkeypatch.setenv("NODEWERK_NW53_CHECKER_SHA256", lane.sha(expected))
    assert example._portable_capability_checker() == expected


def test_timing_report_distinguishes_runner_consumption_from_wall():
    inputs = {
        "plan": (0, 1), transfer.ANCILLARY: (1, 6), lane.PREP: (2, 3),
        **dict(zip(lane.partition.ROLES, [(4, 9), (4, 10), (5, 8)])),
        transfer.AGGREGATE: (11, 13),
    }
    jobs = []
    for role, (start, end) in inputs.items():
        jobs.append({**role_job(role), "started_at": f"2026-12-11T12:00:{start:02}Z",
                     "completed_at": f"2026-12-11T12:00:{end:02}Z"})
    measured = transfer.timing_report(jobs, IDENTITY, "")
    assert measured["runner_seconds"] == 22
    assert measured["planner_to_portable_aggregate_seconds"] == 13
    assert measured["lanes"][transfer.AGGREGATE]["wait_after_dependencies_seconds"] == 1


def test_exact_portable_protocol_marker_rejects_duplicates_and_type_aliases():
    template = json.dumps(portable_mode.V2)
    assert portable_mode.closed_marker(template)
    with pytest.raises(ValueError, match="duplicate portable protocol key"):
        portable_mode.closed_marker(template.replace('"version": 2', '"version": 99, "version": 2'))
    assert not portable_mode.closed_marker(template.replace('"version": 2', '"version": 2.0'))
    assert not portable_mode.closed_marker(template.replace('"version": 2', '"version": true'))
    assert not portable_mode.closed_marker(template[:-1] + ', "unknown": 1}')


def test_windows_authoring_restores_stock_diagnostic_and_native_commands():
    ci = (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
    assert "portable_lane controls --role docs-plan" in ci
    windows = ci.split("\n  windows-authoring:\n", 1)[1].split("\n  windows-release-samples:\n", 1)[0]
    assert "runs-on: windows-2025" in windows
    stock = ("    - name: Install test runner\n"
             "      run: python -m pip install pytest\n"
             "    - name: Check real Windows diagnostic and historical command behavior\n"
             "      if: ${{ !fromJSON(needs.plan.outputs.plan).jobs['windows-authoring-compact'] && (inputs.delivery == '' && fromJSON(needs.plan.outputs.plan).groups.compact) }}\n"
             "      run: python -m pytest -q tests/test_ci_diagnostic_command.py "
             "tests/test_ci_workflow_separation.py::test_historical_diagnostic_prefix_runs_the_original_command\n")
    assert stock in windows
    assert windows.index(stock) < windows.index("uses: ./.github/actions/windows-build")
    assert "portable-mode" not in windows and "portable_lane" not in windows
    assert "python -m pytest -q tests/test_ci_production_distribution.py::test_real_windows_bunt" in windows


def test_linux_controls_only_and_historical_source_remains_serial():
    assert list(lane.CONTROLS) == ["docs-plan"]
    with pytest.raises(ValueError, match="docs-only"):
        lane.controls("docs-plan", None, {"docs_only": False})
    with pytest.raises(ValueError, match="docs-only"):
        lane.controls("windows-diagnostic", None, {"docs_only": True})
    ci = (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
    portable = ci.split("\n  portable-contracts:\n", 1)[1].split("\n  cpu-reference:\n", 1)[0]
    assert ("name: Run full portable collection exactly once\n"
            "      if: needs.plan.outputs.portable-mode == 'v1'\n"
            "      run: python tools/ci/portable_tests.py") in portable
    assert "receipt --job portable-contracts" in portable


def test_reusable_shard_identity_remains_exact_and_rejects_foreign_caller():
    for role in transfer.partition.ROLES:
        job = role_job(role)
        assert transfer.attestation(role, BIND, IDENTITY, [job], "") == BIND
        nested = {**job, "name": "candidate / " + job["name"]}
        assert transfer.attestation(role, BIND, IDENTITY, [nested], "candidate / ") == BIND
        for wrong in (role, "foreign / " + role, role + " / foreign"):
            with pytest.raises(ValueError, match="successful producer"):
                transfer.attestation(role, BIND, IDENTITY, [{**job, "name": wrong}], "")


def test_portable_and_harness_callers_share_closed_workflows():
    ci = (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
    portable = (ROOT / ".github/workflows/ci-portable-shard.yml").read_text(encoding="utf-8")
    harness = (ROOT / ".github/workflows/ci-windows-harness.yml").read_text(encoding="utf-8")
    for role in transfer.partition.ROLES:
        caller = re.split(r"(?m)^  [a-z][a-z0-9-]+:\s*$", ci.split("\n  " + role + ":\n", 1)[1], maxsplit=1)[0]
        assert "uses: ./.github/workflows/ci-portable-shard.yml" in caller
        assert "role: " + role in caller and "needs: [plan, portable-prep]" in caller
        assert "producers: ${{ toJSON(needs) }}" in caller
        assert "runs-on:" not in caller
    assert "name: ${{ inputs.role }}" in portable
    assert "Attest portable upload ${{ inputs.role }}" in portable
    assert "if: inputs.role == 'portable-debris'" in portable
    assert 'portable_lane shard --role "$SHARD_ROLE"' in portable
    for role in ("windows-python-harness-a", "windows-python-harness-b"):
        caller = re.split(r"(?m)^  [a-z][a-z0-9-]+:\s*$", ci.split("\n  " + role + ":\n", 1)[1], maxsplit=1)[0]
        assert "uses: ./.github/workflows/ci-windows-harness.yml" in caller
        assert "role: " + role in caller and "needs: [plan]" in caller
    assert "receipt --job $env:HARNESS_ROLE" in harness
    assert "name: ${{ inputs.role }}" in harness
