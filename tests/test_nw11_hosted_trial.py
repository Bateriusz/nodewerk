"""Portable controls for the explicitly selected PR179 observation; no native result."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tools/ci"), str(ROOT / "tools")]

import nw179_warp_trial as trial
import nw11_production_binding as binding
import nw11_warp_smoke as smoke
from product_plan import digest

MAIN, HEAD, MERGE, TREE = (letter * 40 for letter in "abcd")
PLAN_ID = "e" * 64
RUN = 913

def route():
    event = {"action": "ready_for_review", "number": 179, "repository": {"full_name": trial.REPO},
             "pull_request": {"state": "open", "number": 179,
                              "base": {"sha": MAIN, "ref": "main", "repo": {"full_name": trial.REPO}},
                              "head": {"sha": HEAD, "ref": trial.BRANCH, "repo": {"full_name": trial.REPO}}}}
    plan = {"id": PLAN_ID, "event": "pull_request", "delivery": "none", "revision": MERGE, "tree": TREE,
            "base": MAIN, "jobs": {"gpu-ready": True}}
    env = {"GITHUB_EVENT_NAME": "pull_request", "GITHUB_REPOSITORY": trial.REPO, "GITHUB_REF": trial.REF,
           "GITHUB_SHA": MERGE, "GITHUB_JOB": "gpu-runtime",
           "GITHUB_WORKFLOW_REF": f"{trial.REPO}/.github/workflows/ci.yml@{trial.REF}",
           "GITHUB_ACTIONS": "true", "GITHUB_RUN_ID": str(RUN), "GITHUB_RUN_ATTEMPT": "1",
           "TRIAL_DELIVERY": "", "TRIAL_SOURCE": ""}
    return event, plan, env


@pytest.mark.parametrize("case", ["exact", "other-pr", "foreign", "branch", "case-variant-ref", "activated-manual", "schedule",
                                   "non-ready", "closed", "base-ref", "explicit-source", "explicit-delivery",
                                   "label-delivery", "wrong-planned-event"])
def test_warp_trial_exact_route_keeps_other_routes_legacy(case):
    event, plan, env = route()
    pr = event["pull_request"]
    if case == "other-pr": event["number"] = pr["number"] = 180
    if case == "foreign": pr["head"]["repo"]["full_name"] = "Example/nodewerk"
    if case == "branch": pr["head"]["ref"] += "-copy"
    if case == "case-variant-ref": pr["head"]["ref"] = trial.BRANCH.upper()
    if case == "activated-manual": env["GITHUB_EVENT_NAME"] = "workflow_dispatch"
    if case == "schedule": env["GITHUB_EVENT_NAME"] = "schedule"
    if case == "non-ready": event["action"] = "synchronize"
    if case == "closed": pr["state"] = "closed"
    if case == "base-ref": pr["base"]["ref"] = "next"
    if case == "explicit-source": env["TRIAL_SOURCE"] = HEAD
    if case == "explicit-delivery": env["TRIAL_DELIVERY"] = "gpu"
    if case == "label-delivery":
        pr["labels"] = [{"name": "deliver:gpu"}]
        plan["delivery"] = "gpu"  # independent plan output, despite blank explicit inputs
    if case == "wrong-planned-event": plan["event"] = "schedule"
    assert trial.selected(event, plan, event_name=env["GITHUB_EVENT_NAME"],
                          repository=env["GITHUB_REPOSITORY"], delivery=env["TRIAL_DELIVERY"],
                          source=env["TRIAL_SOURCE"]) is (case == "exact")


@pytest.mark.parametrize("fault", ["exact", "ordered", "head", "tree", "planned-base", "job",
                                   "workflow", "merge-ref", "event-sha", "cached-attempt-2"])
def test_warp_trial_identity_fails_closed_before_selected_rerun_or_wrong_merge(fault):
    event, plan, env = route()
    checkout = (MERGE, TREE, (MAIN, HEAD))
    if fault == "ordered": checkout = (*checkout[:2], (HEAD, MAIN))
    if fault == "head": event["pull_request"]["head"]["sha"] = "7"*40
    if fault == "tree": checkout = (MERGE, "7"*40, checkout[2])
    if fault == "planned-base": plan["base"] = "7"*40
    if fault == "job": env["GITHUB_JOB"] = "windows-production"
    if fault == "workflow": env["GITHUB_WORKFLOW_REF"] += "-other"
    if fault == "merge-ref": env["GITHUB_REF"] = "refs/heads/main"
    if fault == "event-sha": env["GITHUB_SHA"] = HEAD
    if fault == "cached-attempt-2": env["GITHUB_RUN_ATTEMPT"] = "2"
    if fault == "exact":
        assert trial.identity(event, plan, env, checkout) == (MERGE, TREE, MAIN, HEAD)
    else:
        with pytest.raises(ValueError, match="only attempt 1" if fault == "cached-attempt-2" else "disagree"):
            trial.identity(event, plan, env, checkout)


def ready_fixture(plan):
    receipt = digest([PLAN_ID, "gpu-ready", MERGE, TREE])
    steps = [{"name": n, "conclusion": "success"} for n in
             ("Authenticate early producer uploads without provisioning Windows", "Record exact-source completion")]
    ready = {"name": "gpu-ready", "id": 9, "run_id": RUN, "run_attempt": 1,
             "conclusion": "success", "status": "completed", "steps": steps}
    jobs, artifacts, output = [ready], {}, {"receipt": receipt}
    for i, (role, producer, prefix) in enumerate((
            ("gpu", "windows-native-proofs", "nw11-executables"),
            ("canonical", "windows-production", "canonical-proof")), 11):
        identifier = str(i)
        sha = f"{i:064x}"
        jobs.append({"name": producer, "run_id": RUN, "run_attempt": 1, "conclusion": None,
                     "steps": [{"name": f"Ready {role} {plan['id']} {identifier} {sha}", "conclusion": "success"}]})
        artifacts[identifier] = {"id": i, "digest": "sha256:" + "f"*64, "expired": False,
                                 "name": f"{prefix}-1-{PLAN_ID}-{sha}", "workflow_run": {"id": RUN}}
        output.update({role + "_id": identifier, role + "_digest": sha})
    return {"gpu-ready": {"result": "success", "outputs": output}}, jobs, artifacts


@pytest.mark.parametrize("fault", ["exact", "cached-ready", "cached-producer", "failed-ready", "failed-ready-step",
                                   "wrong-receipt", "wrong-archive-id", "wrong-payload-digest", "wrong-archive-run",
                                   "wrong-archive-attempt", "missing-archive-digest", "expired"])
def test_warp_trial_authenticates_current_gpu_ready_and_immutable_inputs(fault):
    _, plan, _ = route()
    needs, jobs, artifacts = ready_fixture(plan)
    out = needs["gpu-ready"]["outputs"]
    if fault == "cached-ready": jobs[0]["run_attempt"] = 2
    if fault == "cached-producer": jobs[1]["run_attempt"] = 2
    if fault == "failed-ready": jobs[0]["conclusion"] = "failure"
    if fault == "failed-ready-step": jobs[0]["steps"][1]["conclusion"] = "failure"
    if fault == "wrong-receipt": out["receipt"] = "0"*64
    if fault == "wrong-archive-id": out["gpu_id"] = "12"
    if fault == "wrong-payload-digest": out["gpu_digest"] = "0"*64
    if fault == "wrong-archive-run": artifacts["11"]["workflow_run"]["id"] = RUN + 1
    if fault == "wrong-archive-attempt":
        artifacts["11"]["name"] = artifacts["11"]["name"].replace("executables-1-", "executables-2-")
    if fault == "missing-archive-digest": artifacts["11"]["digest"] = ""
    if fault == "expired": artifacts["11"]["expired"] = True
    if fault == "exact":
        ready, transfers = trial.producer(plan, needs, RUN, jobs, artifacts.__getitem__)
        assert ready == "9"
        assert {k: v[0] for k, v in transfers.items()} == {"gpu": "11", "canonical": "12"}
    else:
        with pytest.raises(ValueError):
            trial.producer(plan, needs, RUN, jobs, artifacts.__getitem__)


@pytest.mark.parametrize("case", ["strict", "case-variant-ref", "case-variant-rerun", "label-delivery",
                                 "wrong-runner-repo", "wrong-ordered-parents", "selected-attempt-two",
                                 "stale-selected-producer"])
def test_warp_trial_prefilter_success_distinguishes_legacy_from_rejected_selected_candidate(tmp_path, case):
    event, plan, env = route()
    needs, jobs, artifacts = ready_fixture(plan)
    recorder = tmp_path / "outputs"
    env.update(GITHUB_OUTPUT=str(recorder), GH_TOKEN="test only")
    if case.startswith("case-variant"):
        # GitHub expression comparison is case-insensitive, so the selector
        # can get here despite a branch name that is not the authorized ref.
        event["pull_request"]["head"]["ref"] = trial.BRANCH.upper()
        assert event["pull_request"]["head"]["ref"].lower() == trial.BRANCH
    if case == "label-delivery":
        event["pull_request"]["labels"] = [{"name": "deliver:gpu"}]
        plan["delivery"] = "gpu"
    if case == "wrong-runner-repo": env["GITHUB_REPOSITORY"] = trial.REPO.upper()
    if case in ("case-variant-rerun", "selected-attempt-two"): env["GITHUB_RUN_ATTEMPT"] = "2"
    if case == "stale-selected-producer": needs["gpu-ready"]["outputs"]["receipt"] = "0"*64
    env["TRIAL_READY"] = json.dumps(needs["gpu-ready"])
    stages = []

    def checkout():
        stages.append("checkout")
        parents = (HEAD, MAIN) if case == "wrong-ordered-parents" else (MAIN, HEAD)
        return MERGE, TREE, parents

    def fake_api(repo, token, deadline):
        assert (repo, token) == (trial.REPO, "test only")
        stages.append("producer")
        return SimpleNamespace(jobs=lambda run, attempt: jobs,
                               get=lambda url: artifacts[url.rsplit("/", 1)[1]])

    if case in ("case-variant-ref", "case-variant-rerun", "label-delivery"):
        trial.authorize(event, plan, env, checkout, fake_api)
        assert not stages and recorder.read_text() == "route=legacy\n"
    elif case == "strict":
        trial.authorize(event, plan, env, checkout, fake_api)
        assert stages == ["checkout", "producer"]
        assert recorder.read_text().splitlines()[:2] == ["route=strict", "ready_job=9"]
    else:
        with pytest.raises(ValueError):
            trial.authorize(event, plan, env, checkout, fake_api)
        assert not recorder.exists()  # neither renderer route has been authorized
        assert stages == (["checkout", "producer"] if case == "stale-selected-producer" else ["checkout"])


def local_executables(root, *, wrong_embedded=False):
    root.mkdir()
    rows = []
    digest_of = lambda data: hashlib.sha256(data).digest()
    for role in smoke.COMMON:
        specialization = "analytic" if role.endswith("_analytic") else "common"
        package = ("package:" + specialization).encode()
        selected_digest = digest_of(package).hex()
        overlay = json.dumps({"format": "nw11-production-specialization.v1", "tested_commit": MERGE,
                              "specialization": specialization,
                              "specialized_package_sha256": selected_digest}).encode()
        image = b"MZtrial" + package + overlay + binding.FOOTER.pack(
            binding.MAGIC, 1, len(package), len(overlay), digest_of(package), digest_of(overlay))
        executable = root / (role + ".exe")
        executable.write_bytes(image)
        rows.append(dict(file=executable.name, specialization=specialization, sha256=digest_of(image).hex(),
                         package_sha256=selected_digest if not wrong_embedded else "0"*64))
    (root / trial.BINDING).write_text(json.dumps({"commit": MERGE, "artifacts": rows}) + "\n")
    (root / "nw11_capability_probe.exe").write_bytes(b"MZprobe only controlled by test")
    return {entry["file"][:-4]: entry for entry in rows}


@pytest.mark.parametrize("fault", ["success", "query-timeout", "second-timeout", "wrong-marker",
                                   "oversize-partial", "linked-partial", "bad-embedded"])
def test_warp_trial_retains_bounded_attempt_evidence_without_masking_first_error(tmp_path, monkeypatch, fault):
    _, plan, env = route()
    needs, _, artifacts = ready_fixture(plan)
    source = (MERGE, TREE, MAIN, HEAD)
    executables, scratch, evidence = (tmp_path / name for name in ("executables", "scratch", "retained"))
    rows = local_executables(executables, wrong_embedded=fault == "bad-embedded")
    for role in trial.ROLES:
        key = role.upper()
        outputs = needs["gpu-ready"]["outputs"]
        env[f"TRIAL_{key}_ID"], env[f"TRIAL_{key}_DIGEST"] = outputs[role + "_id"], outputs[role + "_digest"]
        env[f"TRIAL_{key}_ARCHIVE_SHA"] = artifacts[outputs[role + "_id"]]["digest"]
    env.update(TRIAL_READY_JOB="9", TRIAL_ROUTE="strict")
    marker = tmp_path / "outputs"
    env["GITHUB_OUTPUT"] = str(marker)
    operations, launches = [], []
    luid = "00000001:0123ABCD"

    def invoke(cmd, **kw):
        if cmd[1:] == ["--hosted-warp-luid"]:
            operations.append("query")
            assert kw["timeout"] == 10
            if fault == "query-timeout":
                raise subprocess.TimeoutExpired(cmd, 10, stderr=b"query partial\0")
            return SimpleNamespace(stdout=(luid + "\n").encode(), stderr=b"", returncode=0)
        def option(key): return cmd[cmd.index(key) + 1]
        role, launch = option("--role"), option("--launch-id")
        assert option("--adapter-luid") == luid
        assert tuple(option(flag) for flag in ("--warmup-seconds", "--runs", "--run-seconds")) == ("0", "1", "1")
        assert role == Path(cmd[0]).stem and kw["timeout"] == 60 and launch not in launches
        launches.append(launch)
        operations.append(role)
        report = Path(option("--benchmark-json"))
        if len(launches) == 2 and fault in ("second-timeout", "oversize-partial", "linked-partial"):
            if fault == "oversize-partial":
                report.write_bytes(b"x" * ((1 << 20) + 1))
            if fault == "linked-partial":
                target = tmp_path / "must-not-retain"
                target.write_text("external")
                report.hardlink_to(target)
            raise subprocess.TimeoutExpired(cmd, 60, stderr=(b"second partial\n" + b"x"*2048 + b"\n"
                                         + f"NODEWERK_SELECTED_ADAPTER_LUID={luid}\n".encode()))
        row = rows[role]
        report.write_text(json.dumps({
            "format": "nw11-raw-run.v1", "task": "NW-11", "role": role, "status": "eligible",
            "launch_id": launch, "tested_commit": MERGE, "executable_sha256": row["sha256"],
            "package_sha256": row["package_sha256"],
            "timing": {"warmup_start_qpc_ms": 99, "measurement_start_qpc_ms": 100, "measurement_end_qpc_ms": 1200},
            "measurement": {"gpu_time_samples": [0.2], "cpu_submit_samples": [0.1]}}))
        stderr = "NODEWERK_SELECTED_ADAPTER_LUID=" + (luid if fault != "wrong-marker" else "00000000:00000000")
        return SimpleNamespace(stdout="", stderr=stderr + "\n", returncode=0)

    monkeypatch.setattr(smoke.subprocess, "run", invoke)
    if fault == "success":
        trial.exercise(executables, scratch, evidence, plan, env, source)
        assert operations == ["query", *smoke.COMMON]
        assert set(p.name for p in evidence.iterdir()) == set(trial.LIMITS)
    else:
        match = {"query-timeout": "query timed out", "wrong-marker": "wrong actual selected",
                 "bad-embedded": "wrong actual local PE"}.get(fault, "timed out after 60s")
        with pytest.raises(ValueError, match=match):
            trial.exercise(executables, scratch, evidence, plan, env, source)
        if fault == "bad-embedded":
            assert not evidence.exists() and not marker.exists() and not operations
            return
        assert operations[0] == "query"
        assert len(operations) == (1 if fault == "query-timeout" else 2 if fault == "wrong-marker" else 3)
        if fault in ("second-timeout", "oversize-partial", "linked-partial"):
            assert (evidence / f"{smoke.COMMON[0]}-warp-smoke.json").is_file()
            assert not (evidence / f"{smoke.COMMON[1]}-warp-smoke.json").exists()
            retained = (evidence / trial.LOG).read_text()
            assert f"role={smoke.COMMON[1]} launch={launches[1]} outcome=timeout" in retained
            assert 'stderr="second partial\\n' in retained and "x"*1024 not in retained
            assert f'selected_markers=["NODEWERK_SELECTED_ADAPTER_LUID={luid}"]' in retained
    assert marker.read_text().splitlines() == ["attempted=true", "retained=true"]
    assert (evidence / trial.BINDING).read_bytes() == (executables / trial.BINDING).read_bytes()
    assert f"run={RUN} attempt=1 job=gpu-runtime gpu_ready_job=9" in (evidence / trial.PROVENANCE).read_text()
    assert not list(evidence.glob("*.exe"))
    trial.preflight(evidence)


def test_warp_trial_workflow_keeps_normal_order_and_explicit_safe_upload():
    workflow = (ROOT / ".github/workflows/ci.yml").read_text()
    section = workflow.split("  gpu-runtime:", 1)[1].split("  gpu-bundles:", 1)[0]
    assert section.count("python tools/nw11_warp_smoke.py --executables build/nw11-artifacts --output build/nw11-warp") == 1
    assert "steps.nw179_authorize.outcome == 'skipped'" in section
    assert "(steps.nw179_authorize.outcome == 'success' && steps.nw179_authorize.outputs.route == 'legacy')" in section
    assert "if: steps.nw179_authorize.outcome == 'success' && steps.nw179_authorize.outputs.route == 'strict'" in section
    assert "outputs.route != 'legacy'" in section and "outputs.route != 'strict'" in section
    assert "TRIAL_ROUTE: " in section
    assert "inputs.source == '' && inputs.delivery == ''" in section
    assert "fromJSON(needs.plan.outputs.plan).delivery == 'none'" in section
    assert section.index("nw179_warp_trial.py authorize") < section.index("Download authenticated gpu")
    assert section.index("Verify canonical payload") < section.index("nw11_embed_production.py")
    assert section.index("nw11_embed_production.py") < section.index("nw179_warp_trial.py exercise")
    assert section.index("nw179_warp_trial.py exercise") < section.index('foreach ($name in @("nw11_optional_mesh", "nw11_optional_ray"))')
    assert section.index("Upload the production-package-bound executables") < section.index("Retain bounded PR179 hosted diagnostics")
    diagnostics = section.split("Retain bounded PR179 hosted diagnostics", 1)[1].split("Record exact-source completion", 1)[0]
    assert "!cancelled()" in diagnostics and "outputs.retained == 'true'" in diagnostics
    assert {line.strip().split("/", 2)[-1] for line in diagnostics.splitlines()
            if "build/nw179-trial-evidence/" in line} == trial.LIMITS.keys()
    assert "continue-on-error" not in diagnostics


def test_warp_trial_cannot_launch_when_selected_authorization_outputs_are_missing(tmp_path):
    _, plan, env = route()
    env["TRIAL_READY_JOB"] = "9"  # cached producer output is not selection authorization
    with pytest.raises(ValueError, match="missing gpu-ready authorization"):
        trial.exercise(tmp_path / "exe", tmp_path / "raw", tmp_path / "evidence", plan, env,
                       (MERGE, TREE, MAIN, HEAD))
    assert not list(tmp_path.iterdir())
