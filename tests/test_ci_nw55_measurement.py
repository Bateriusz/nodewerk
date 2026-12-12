"""Portable controls for the scoped NW-55 diagnostic route, not Windows evidence."""

import json
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools/ci"))
import native_phase_progress as progress
import nw55_measurement as measurement
import nw55_windows_guard as guard


@pytest.mark.parametrize("mode,primary", [("ok", None), ("failure", "child-failed"),
    ("leak", "descendants-after-exit"), ("timeout", "guard-work-deadline"), ("assign", "guard-error")])
def test_guard_admission_and_retirement(monkeypatch, mode, primary):
    now = [0.]
    actions = []
    monkeypatch.setattr(guard, "time", SimpleNamespace(monotonic=lambda: now[0],
                        sleep=lambda duration: now.__setitem__(0, now[0] + duration)))

    class Job:
        count = 0
        def assign(self, pid):
            actions.append("assign")
            if mode == "assign":
                raise OSError("assignment rejected")
            self.count = 1
        def active(self):
            return self.count
        def terminate(self):
            actions.append("terminate")
            self.count = 0
        def close(self):
            actions.append("close-job")

    job = Job()

    class Gate:
        closed = False
        def write(self, data):
            assert actions[-1] == "assign" and data == b"G"
            actions.append("release")
        def close(self):
            self.closed = True

    class Process:
        pid = 123
        stdin = Gate()
        returncode = None
        def poll(self):
            return self.returncode
        def kill(self):
            actions.append("kill-bootstrap")
            self.returncode = 1
        def wait(self, timeout):
            if self.returncode is not None:
                return self.returncode
            if mode == "timeout" and job.count:
                now[0] += timeout
                job.count = 3
                raise subprocess.TimeoutExpired("fixture", timeout)
            self.returncode = 7 if mode == "failure" else 0
            job.count = 1 if mode == "leak" and "terminate" not in actions else 0
            return self.returncode

    def launch(argv, **kwargs):
        assert argv[1:4] == ["-I", "-S", "-c"] and argv[4] == guard.GATE
        assert kwargs["stdin"] == subprocess.PIPE and kwargs["close_fds"] is True
        actions.append("launch")
        return Process()

    monkeypatch.setattr(guard.subprocess, "Popen", launch)
    row = guard.guarded(["fixture"], 10, reserve=2, job_factory=lambda: job)
    assert row["primary"] == primary and row["cleanup_fault"] is None
    assert row["active_after_cleanup"] == 0
    assert row["status"] == ("passed" if mode == "ok" else "stopped")
    assert actions[:2] == ["launch", "assign"] and "close-job" in actions
    if mode == "assign":
        assert "release" not in actions and "kill-bootstrap" in actions
    else:
        assert "release" in actions
    assert ("terminate" in actions) == (mode in ("leak", "timeout"))


def identity_and_plan(monkeypatch):
    env = dict(GITHUB_REPOSITORY="Bateriusz/nodewerk", GITHUB_SHA="a" * 40,
               GITHUB_REF=measurement.BRANCH, GITHUB_EVENT_NAME="workflow_dispatch",
               GITHUB_RUN_ID="123", GITHUB_RUN_ATTEMPT="2")
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    identity = dict(role="nw55-diagnostic-measurement", repository=env["GITHUB_REPOSITORY"],
                    source=env["GITHUB_SHA"], ref=measurement.BRANCH, pr=221, parent_pr=214,
                    base=measurement.BASE, run_id="123", run_attempt="2", tree="b" * 40)
    plan = dict(revision=identity["source"], tree=identity["tree"], event="workflow_dispatch",
                delivery="none", jobs={"windows-native-proofs": True}, groups={"core": True},
                release_samples={"candytron": {}, "theta": {}}, id="fixture")
    return identity, plan


@pytest.mark.parametrize("field,value", [("source", "c" * 40), ("base", "c" * 40),
    ("run_attempt", "1"), ("pr", 222), ("ref", "refs/heads/main")])
def test_identity_rejects_stale_and_foreign(monkeypatch, field, value):
    identity, plan = identity_and_plan(monkeypatch)
    measurement.check_identity(identity, plan)
    identity[field] = value
    with pytest.raises(ValueError):
        measurement.check_identity(identity, plan)


def test_plan_rejects_missing_witness(monkeypatch):
    identity, plan = identity_and_plan(monkeypatch)
    plan["release_samples"].pop("theta")
    with pytest.raises(ValueError, match="both witnesses"):
        measurement.check_identity(identity, plan)


def trace_fixture(role, *, omit=None):
    rows = []
    stack = []
    def start(phase, label=None):
        row = dict(schema=progress.SCHEMA, event="START", seq=len(rows)+1, id=len(rows)+1,
                   parent=stack[-1]["id"] if stack else None, phase=phase, role=label,
                   frame=None, tick=None, unit=None, duration_ms=0)
        rows.append(row)
        stack.append(row)
    def end():
        rows.append(dict(stack.pop(), event="END", seq=len(rows)+1, duration_ms=10))
    def span(phase, label):
        if (phase, label) != omit:
            start(phase, label)
            end()
    start("work")
    for label in sorted(measurement.PACKAGE_ROLES[role]):
        start("package-build", label)
        span("package-compile", label)
        span("package-verify", label)
        end()
    if role == "channels15":
        span("package-verify", "level0")
    captures = sorted(measurement.CAPTURE_ROLES[role])
    for i, label in enumerate(captures):
        start("capture-role", label)
        count = measurement.FRAMES[role] - len(captures) + 1 if i == 0 else 1
        for _ in range(count):
            for phase in ("frame-submit", "frame-ack", "frame-accept"):
                span(phase, label)
        end()
    end()
    rows.append(dict(schema=progress.SCHEMA, event="TRACE", status="drained", attempted_records=len(rows)))
    return rows


def save_trace(path, rows):
    path.write_text("\n".join(json.dumps(row) for row in rows) + "\n")


@pytest.mark.parametrize("role", measurement.FRAMES)
def test_trace_complete_and_missing_package(tmp_path, role):
    path = tmp_path / "trace.jsonl"
    save_trace(path, trace_fixture(role))
    result = measurement.trace_summary(path, role)
    assert result["complete_inventory"] and result["completed_span_ms"]["package-compile"] == 10 * len(measurement.PACKAGE_ROLES[role])
    label = sorted(measurement.PACKAGE_ROLES[role])[0]
    save_trace(path, trace_fixture(role, omit=("package-compile", label)))
    assert not measurement.trace_summary(path, role)["complete_inventory"]


@pytest.mark.parametrize("defect", ["trailer", "sequence", "parent", "unfinished"])
def test_trace_rejects_incomplete_or_discontinuous(tmp_path, defect):
    rows = trace_fixture("start004")
    if defect == "trailer":
        rows[-1]["status"] = "incomplete"
    elif defect == "sequence":
        rows[1]["seq"] += 1
    elif defect == "parent":
        rows[1]["parent"] = None
    else:
        del rows[-2]
        rows[-1]["attempted_records"] -= 1
    path = tmp_path / "trace.jsonl"
    save_trace(path, rows)
    with pytest.raises(ValueError):
        measurement.trace_summary(path, "start004")


def test_missing_receipts_cannot_pass(tmp_path, monkeypatch):
    identity, plan = identity_and_plan(monkeypatch)
    measurement.write(tmp_path / "identity.json", identity)
    measurement.write(tmp_path / "plan.json", plan)
    assert not measurement.summarize(tmp_path)
    summary = measurement.read(tmp_path / "summary.json")
    assert summary["bunt"] == "missing-or-invalid" and not summary["complete_witness_traces"]
    assert summary["integration_qualification"] is False and summary["production_budget_policy"] is False
