"""Portable controls for the scoped NW-55 diagnostic route, not Windows evidence."""

import json
from pathlib import Path
import subprocess
import sys
import threading
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools/ci"))
import native_phase_progress as progress
import nw55_measurement as measurement
import nw55_windows_guard as guard
from nw55_phase_budget import PhaseBudget, PHASES


@pytest.mark.parametrize("mode,primary", [("ok", None), ("failure", "child-failed"),
    ("leak", "descendants-after-exit"), ("timeout", "guard-work-deadline"), ("assign", "guard-error"),
    ("early-wait", None), ("tie-wait", "guard-work-deadline"), ("late-wait", "guard-work-deadline"),
    ("tie-empty", "guard-work-deadline"), ("late-empty", "guard-work-deadline"),
    ("late-failure", "child-failed"), ("retained-handle", None),
    ("close-failed", "bootstrap-handle-close")])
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
            if mode in ("tie-empty", "late-empty") and self.count == 0:
                now[0] = 8. if mode == "tie-empty" else 8.5
            return self.count
        def member_ids(self):
            return (456,) if self.count else ()
        def member_observation(self, pid, deadline):
            assert pid == 456 and now[0] < deadline
            return dict(pid=pid, wait="non-signaled", image="python.exe")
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
        class Handle:
            def Close(self):
                actions.append("close-bootstrap-handle")
                if mode == "close-failed":
                    raise OSError("close failed")
                if mode == "retained-handle":
                    job.count = 0
        _handle = Handle()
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
            if mode in ("early-wait", "tie-wait", "late-wait", "late-failure"):
                now[0] = {"early-wait": 7.999, "tie-wait": 8., "late-wait": 8.5, "late-failure": 8.5}[mode]
            self.returncode = 7 if mode in ("failure", "late-failure") else 0
            job.count = 1 if mode in ("leak", "retained-handle") and "terminate" not in actions else 0
            return self.returncode

    def launch(argv, **kwargs):
        assert argv[1:4] == ["-I", "-S", "-c"] and argv[4] == guard.GATE
        assert kwargs["stdin"] == subprocess.PIPE and kwargs["close_fds"] is True
        actions.append("launch")
        return Process()

    monkeypatch.setattr(guard.subprocess, "Popen", launch)
    row = guard.guarded(["fixture"], 10, reserve=2, job_factory=lambda: job)
    assert row["primary"] == primary
    assert row["cleanup_fault"] == ("bootstrap-handle-close" if mode == "close-failed" else None)
    assert row["bootstrap_handle_closed"] is (mode != "close-failed")
    assert actions.count("close-bootstrap-handle") == 1
    assert row["active_after_cleanup"] == 0
    assert row["status"] == ("passed" if primary is None else "stopped")
    assert actions[:2] == ["launch", "assign"] and "close-job" in actions
    if mode == "assign":
        assert "release" not in actions and "kill-bootstrap" in actions
    else:
        assert "release" in actions
    assert ("terminate" in actions) == (mode in ("leak", "timeout"))
    if mode == "leak":
        assert row["post_exit_snapshot"] == dict(bootstrap_pid=123, accounting_active=1,
            status="observed", members=[dict(pid=456, wait="non-signaled", image="python.exe")])
        # Failure/truncation, inconsistent counts and unknown handle status are not evidence of empty.
        for ids in (None, (), (456, 789)):
            incomplete = SimpleNamespace(member_ids=lambda: ids)
            assert guard.snapshot_after_exit(incomplete, 123, 1, now[0]+1)["status"] == "unknown"
        unknown = SimpleNamespace(member_ids=lambda: (456,), member_observation=lambda *_:
                                  dict(pid=456, wait="unknown", image=None))
        assert guard.snapshot_after_exit(unknown, 123, 1, now[0]+1)["status"] == "unknown"
        assert guard.snapshot_after_exit(job, 123, 1, now[0])["status"] == "unknown"
        # Racy list after opening the member handle is not complete.
        snapshots = iter(((456,), ()))
        racy = SimpleNamespace(member_ids=lambda: next(snapshots), member_observation=lambda *_:
                               dict(pid=456, wait="signaled", image="python.exe"))
        assert guard.snapshot_after_exit(racy, 123, 1, now[0]+1)["status"] == "unknown"
    else:
        assert "post_exit_snapshot" not in row


def identity_and_plan(monkeypatch):
    env = dict(GITHUB_REPOSITORY="Bateriusz/nodewerk", GITHUB_SHA="a" * 40,
               GITHUB_REF=measurement.BRANCH, GITHUB_EVENT_NAME="workflow_dispatch",
               GITHUB_RUN_ID="123", GITHUB_RUN_ATTEMPT="2")
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    identity = dict(role="nw55-diagnostic-measurement", repository=env["GITHUB_REPOSITORY"],
                    source=env["GITHUB_SHA"], ref=measurement.BRANCH, pr=221, parent_pr=214,
                    base="c" * 40, parent_merge="d" * 40, run_id="123", run_attempt="2", tree="b" * 40)
    plan = dict(revision=identity["source"], tree=identity["tree"], event="workflow_dispatch",
                delivery="none", jobs={"windows-native-proofs": True}, groups={"core": True},
                release_samples={"candytron": {}, "theta": {}}, id="fixture")
    monkeypatch.setenv("NW55_IDENTITY", json.dumps(identity))
    monkeypatch.setenv("PLAN", json.dumps(plan))
    return identity, plan


@pytest.mark.parametrize("field,value", [("source", "c" * 40), ("base", "e" * 40),
    ("parent_merge", "e" * 40), ("run_attempt", "1"), ("pr", 222), ("ref", "refs/heads/main")])
def test_identity_rejects_stale_and_foreign(monkeypatch, field, value):
    identity, plan = identity_and_plan(monkeypatch)
    measurement.check_identity(identity, plan)
    identity[field] = value
    with pytest.raises(ValueError):
        measurement.check_identity(identity, plan)


def test_plan_rejects_missing_witness(monkeypatch):
    identity, plan = identity_and_plan(monkeypatch)
    plan["release_samples"].pop("theta")
    monkeypatch.setenv("PLAN", json.dumps(plan))
    with pytest.raises(ValueError, match="both witnesses"):
        measurement.check_identity(identity, plan)



def trace_fixture(role, *, split=False):
    """Emit real Observer records with an ordered fake-clock workload."""
    now = [0.]
    rows = []
    written = threading.Event()

    def sink(wire):
        rows.append(json.loads(wire))
        written.set()

    observer = progress.Observer(sink, clock=lambda: now[0], utc_clock=lambda: 0.)
    configured = 1080 if split else (360 if role == "start004" else 340)
    if role == "channels15":
        observer.begin_work(0., configured)
    stack = []
    for event, phase, label, frame, tick, unit, depth in measurement.expected_events(role, split=split):
        written.clear()
        if event == "START":
            assert depth == len(stack)
            current = observer.span(phase, role=label, frame=frame, tick=tick, unit=unit)
            current.__enter__()
            stack.append(current)
            if role == "start004" and phase == "work":
                observer.begin_work(now[0], now[0] + configured, native_fence_ms=5000)
        else:
            assert depth == len(stack) - 1
            stack.pop().__exit__(None, None, None)
        assert written.wait(1), "Observer sink did not drain"
        now[0] += .010
    assert not stack and observer.finish()
    return rows


def save_trace(path, rows):
    path.write_text("\n".join(json.dumps(row, separators=(",", ":")) for row in rows) + "\n")


def remove_leaf(rows, phase):
    index = next(i for i, row in enumerate(rows) if row.get("phase") == phase and row["event"] == "START")
    assert rows[index + 1]["event"] == "END" and rows[index + 1]["id"] == rows[index]["id"]
    del rows[index:index + 2]
    remap = {row["id"]: i for i, row in enumerate(rows[:-1], 1) if row["event"] == "START"}
    for i, row in enumerate(rows[:-1], 1):
        row["seq"] = i
        row["id"] = remap[row["id"]]
        if row["parent"] is not None:
            row["parent"] = remap[row["parent"]]
    rows[-1]["attempted_records"] = len(rows) - 1


@pytest.mark.parametrize("role,split", [("start004", False), ("start004", True), ("channels15", False), ("channels15", True)])
def test_complete_actual_observer_trace(tmp_path, role, split):
    path = tmp_path / "trace.jsonl"
    rows = trace_fixture(role, split=split)
    save_trace(path, rows)
    result = measurement.trace_summary(path, role, split=split)
    assert result["complete_inventory"]
    assert sum(result["completed_roles"]["capture-role"].values()) == (7 if role == "start004" else 10)
    submits = [r for r in rows if r.get("phase") == "frame-submit" and r["event"] == "START"]
    assert len(submits) == (23 if role == "start004" else 16)
    if role == "start004":
        assert submits[:6][-1]["tick"] == 372946 and submits[6]["frame"] == 1
        assert submits[18]["tick"] == 261812
    else:
        assert [r["frame"] for r in submits] == list(range(1, 17))
        assert [r["tick"] for r in submits[8:13]] == [6000, 21000, 6000, 85434, 114782]


@pytest.mark.parametrize("role,split", [("start004", True), ("channels15", False), ("channels15", True)])
@pytest.mark.parametrize("defect", ["missing-lifecycle", "missing-command", "missing-package",
                                   "wrong-tick", "wrong-ordinal", "reordered-frame", "displaced-frame"])
def test_well_formed_but_wrong_inventory(tmp_path, role, split, defect):
    rows = trace_fixture(role, split=split)
    if defect == "missing-lifecycle":
        remove_leaf(rows, "reader-retire")
    elif defect == "missing-command":
        remove_leaf(rows, "dxc-tree-dump" if role == "start004" else "dxc-probe-compile")
    elif defect == "missing-package":
        remove_leaf(rows, "package-compile")
    else:
        i = next(i for i, r in enumerate(rows) if r.get("phase") == "frame-submit" and r["event"] == "START")
        if defect == "reordered-frame":
            for row in rows[i:i + 2]:
                row["phase"] = "frame-ack"
            for row in rows[i + 2:i + 4]:
                row["phase"] = "frame-submit"
        else:
            key, value = {"wrong-tick": ("tick", 999), "wrong-ordinal": ("frame", 23),
                          "displaced-frame": ("role", "actual-color" if role == "start004" else "cold-edit")}[defect]
            for row in rows[i:i + 2]:
                row[key] = value
    path = tmp_path / "trace.jsonl"
    save_trace(path, rows)
    assert not measurement.trace_summary(path, role, split=split)["complete_inventory"]


@pytest.mark.parametrize("role,split", [("start004", True), ("channels15", False), ("channels15", True)])
@pytest.mark.parametrize("defect", ["trailer", "sequence", "parent", "unfinished", "missing-elapsed",
                                   "reverse-elapsed", "duration", "work-origin", "work-remaining"])
def test_trace_rejects_impossible_timing(tmp_path, role, split, defect):
    rows = trace_fixture(role, split=split)
    if defect == "trailer":
        rows[-1]["status"] = "incomplete"
    elif defect == "sequence":
        rows[1]["seq"] += 1
    elif defect == "parent":
        rows[1]["parent"] = None
    elif defect == "unfinished":
        del rows[-2]
        rows[-1]["attempted_records"] -= 1
    elif defect == "missing-elapsed":
        rows[2]["elapsed_ms"] = None
    elif defect == "reverse-elapsed":
        rows[2]["elapsed_ms"] = 0
    elif defect == "duration":
        rows[-2]["duration_ms"] = 10
    elif defect == "work-origin":
        rows[3]["work_elapsed_ms"] += 10
    else:
        rows[3]["global_work_remaining_ms"] = 0
    path = tmp_path / "trace.jsonl"
    save_trace(path, rows)
    with pytest.raises(ValueError):
        measurement.trace_summary(path, role, split=split)


def test_separate_diagnostic_budget_never_resets_or_extends_global():
    now = [0.]
    budget = PhaseBudget(0., 360, clock=lambda: now[0])
    with budget.phase(PHASES[0]) as limit:
        assert limit == 360
        now[0] = 310
    with budget.phase(PHASES[1]) as limit:
        assert limit == 670
        now[0] = 360
    with budget.phase(PHASES[2]) as limit:
        assert limit == 720
        now[0] = 410
    with pytest.raises(RuntimeError):
        with budget.phase(PHASES[2]):
            pass


@pytest.mark.parametrize("late", [360., 360.001])
def test_phase_expiry_blocks_all_later_work(late):
    now = [0.]
    budget = PhaseBudget(0., 360, clock=lambda: now[0])
    with pytest.raises(TimeoutError, match=PHASES[0]):
        with budget.phase(PHASES[0]):
            now[0] = late
    with pytest.raises(TimeoutError, match=PHASES[0]):
        with budget.phase(PHASES[1]):
            pass


def test_phase_budget_caps_at_global_bound():
    now = [0.]
    budget = PhaseBudget(0., 360, clock=lambda: now[0])
    with budget.phase(PHASES[0]):
        now[0] = 350
    with budget.phase(PHASES[1]):
        now[0] = 700
    now[0] = 900
    with pytest.raises(TimeoutError):
        with budget.phase(PHASES[2]) as limit:
            assert limit == 1080
            now[0] = 1080


def stock_sessions(role, packages):
    names = ([name for name, _ in measurement.SESSIONS[role]] if role == "start004"
             else measurement.CHANNEL_SESSION_PACKAGES)
    result = []
    for (label, ticks), name in zip(measurement.SESSIONS[role], names, strict=True):
        events = [{"event": "ready"}]
        for i, tick in enumerate(ticks):
            if label in measurement.RELOADS and i == 1:
                events.append({"event": "reload"})
            events.append({"event": "rendered", "tick": tick})
        events.append({"event": "shutdown"})
        result.append(dict(package_sha256=packages[name], events=events,
                           captures=[{"tick": tick, "ordinal": i} for i, tick in enumerate(ticks)]))
    return result


def complete_summary_fixture(root, monkeypatch):
    identity, plan = identity_and_plan(monkeypatch)
    measurement.write(root / "identity.json", identity)
    measurement.write(root / "plan.json", plan)
    reader = root / "bunt-raster-native-reader-build" / "nodewerk-studio-preview.exe"
    reader.parent.mkdir()
    reader.write_bytes(b"fixture reader")
    bunt_dir = root / "bunt-raster-native"
    bunt_dir.mkdir()
    (bunt_dir / "bootstrap-provenance.json").write_bytes(b"fixture bootstrap")
    dxc = "f" * 64
    tooling = {"bootstrap_sha256": measurement.sha(bunt_dir / "bootstrap-provenance.json"),
               "files": {"dxc.exe": {"sha256": dxc}}}
    measurement.write(bunt_dir / "toolchain.json", tooling)
    shared = dict(status="passed", phase="complete", revision=identity["source"], tree=identity["tree"],
                  adapter={"software": True}, toolchain_sha256=measurement.sha(bunt_dir / "toolchain.json"))
    bunt = dict(shared, frames_submitted=30, frames_captured=30,
                reader={"path": str(reader), "sha256": measurement.sha(reader)})
    measurement.write(bunt_dir / "receipt.json", bunt)
    measurement.write(root / "guard-selftest.json", dict(status="passed", role="guard-self-test",
                      **{k: identity[k] for k in ("source", "run_id", "run_attempt")}))

    def guard_receipt(role):
        measurement.write(root / (role + "-guard.json"), dict(role=role, status="passed",
                          primary=None, cleanup_fault=None, assigned=True, active_after_cleanup=0,
                          evidence_sha256=guard.evidence_hashes(root, role),
                          **{k: identity[k] for k in ("source", "run_id", "run_attempt")}))

    guard_receipt("bunt")
    for role, folder in measurement.FOLDERS.items():
        target = root / folder
        target.mkdir()
        packages = {name: format(i + 1, "064x") for i, name in enumerate(
                    sorted(measurement.PACKAGE_ROLES[role] | ({"level0"} if role == "channels15" else set())))}
        receipt = dict(shared, reader_sha256=bunt["reader"]["sha256"], dxc_sha256=dxc,
                       run_id=identity["run_id"], run_attempt=identity["run_attempt"],
                       frames_submitted=measurement.FRAMES[role], frames_captured=measurement.FRAMES[role],
                       sessions=stock_sessions(role, packages))
        if role == "start004":
            receipt.update(format="nodewerk.start004-projection-native.measurement.v1",
                           integration_qualification=False, work_seconds=1080, measurement_phase_seconds=360,
                           offline_frame_wait_ms=5000, shared_reader_receipt_sha256=measurement.sha(bunt_dir / "receipt.json"),
                           package_sha256=packages, windows_roles=[dict(role=r, shader_id=u) for r,u in measurement.MATERIAL],
                           windows_spatial_roles=[dict(role=r, shader_id=u) for r,u in measurement.SPATIAL],
                           windows_output_roles={r: {} for r,_ in measurement.OUTPUT})
        else:
            receipt.update(format="nodewerk.multipart-raster-witness.v1",
                           reader_receipt_sha256=measurement.sha(bunt_dir / "receipt.json"), plan_id=plan["id"],
                           ordinary_sources=[dict(source=name + ".nwgraph", package_sha256=packages[name])
                                             for group in measurement.CHANNEL_PACKAGES for name in group],
                           diagnostic_delta={"probe_package_sha256": packages["level0"]})
        measurement.write(target / "receipt.json", receipt)
        save_trace(target / "native-phase-progress.jsonl", trace_fixture(role, split=role == "start004"))
        guard_receipt(role)
    return identity, plan


@pytest.mark.parametrize("defect", [None, "foreign-run", "stale-attempt", "missing-run", "missing-attempt",
                                   "wrong-frame", "wrong-package", "changed-trace"])
def test_summary_authenticates_actual_attempt_and_receipt_inventory(tmp_path, monkeypatch, defect):
    complete_summary_fixture(tmp_path, monkeypatch)
    target = tmp_path / measurement.FOLDERS["channels15"]
    receipt_path = target / "receipt.json"
    if defect == "changed-trace":
        trace = target / "native-phase-progress.jsonl"
        # Preserve a valid trace while changing its bytes after guard custody.
        trace.write_bytes(trace.read_bytes().replace(b"\n", b"\r\n"))
    elif defect is not None:
        receipt = measurement.read(receipt_path)
        if defect == "foreign-run":
            receipt["run_id"] = "999"
        elif defect == "stale-attempt":
            receipt["run_attempt"] = "1"
        elif defect == "missing-run":
            del receipt["run_id"]
        elif defect == "missing-attempt":
            del receipt["run_attempt"]
        elif defect == "wrong-frame":
            receipt["sessions"][0]["captures"][0]["tick"] = 99
        else:
            receipt["sessions"][0]["package_sha256"] = "0" * 64
        receipt_path.unlink()
        measurement.write(receipt_path, receipt)
        # Rebind bytes to exercise receipt checks rather than just hash rejection.
        guard_path = tmp_path / "channels15-guard.json"
        record = measurement.read(guard_path)
        record["evidence_sha256"] = guard.evidence_hashes(tmp_path, "channels15")
        guard_path.unlink()
        measurement.write(guard_path, record)
    assert measurement.summarize(tmp_path) is (defect is None)
    summary = measurement.read(tmp_path / "summary.json")
    assert summary["witnesses"]["start004"]["complete"]
    assert summary["witnesses"]["channels15"]["complete"] is (defect is None)
    assert summary["integration_qualification"] is False and summary["production_budget_policy"] is False


def test_missing_receipts_cannot_pass(tmp_path, monkeypatch):
    identity, plan = identity_and_plan(monkeypatch)
    measurement.write(tmp_path / "identity.json", identity)
    measurement.write(tmp_path / "plan.json", plan)
    assert not measurement.summarize(tmp_path)
    summary = measurement.read(tmp_path / "summary.json")
    assert summary["bunt"] == "missing-or-invalid" and not summary["complete_witness_traces"]
    assert summary["integration_qualification"] is False and summary["production_budget_policy"] is False


def test_cumulative_phase_budget_does_not_reset_and_preserves_first_fault():
    from nw55_phase_budget import CumulativePhaseBudget, PHASES
    now = [0.]
    budget = CumulativePhaseBudget(0., 360., clock=lambda: now[0])
    with budget.phase(PHASES[0]) as cutoff:
        assert cutoff == 360.
        now[0] = 330.
    with budget.phase(PHASES[1]) as cutoff:
        assert cutoff == 690.
        now[0] = 350.
    with budget.phase(PHASES[0]) as cutoff:
        assert cutoff == 380.
        now[0] = 379.
    with pytest.raises(TimeoutError):
        with budget.phase(PHASES[0]) as cutoff:
            assert cutoff == 380.
            now[0] = 380.
    assert budget.first_fault == PHASES[0]
    with pytest.raises(TimeoutError, match=PHASES[0]):
        with budget.phase(PHASES[2]):
            pytest.fail("fault allowed another phase")

def test_asymmetric_channels15_budget_reallocates_without_extending_global_or_resetting():
    from nw55_phase_budget import CumulativePhaseBudget, CHANNELS15_PHASE_SECONDS, PHASES
    now = [0.]
    budget = CumulativePhaseBudget(0., 360., clock=lambda: now[0],
                                   allocations=CHANNELS15_PHASE_SECONDS)
    assert budget.deadline == 1080.
    with budget.phase(PHASES[0]) as cutoff:
        assert cutoff == 540.
        now[0] = 360.
    with budget.phase(PHASES[1]) as cutoff:
        assert cutoff == 540.
        now[0] = 361.
    with budget.phase(PHASES[0]) as cutoff:
        assert cutoff == 541.
        now[0] = 401.
    assert budget.spent[PHASES[0]] == 400.
    with budget.phase(PHASES[2]) as cutoff:
        assert cutoff == 761.
        now[0] = 406.
    with pytest.raises(TimeoutError):
        with budget.phase(PHASES[0]) as cutoff:
            assert cutoff == 546.
            now[0] = 546.
    assert budget.first_fault == PHASES[0]
    with pytest.raises(TimeoutError, match=PHASES[0]):
        with budget.phase(PHASES[1]):
            pytest.fail("fault allowed another phase")
    for invalid in ({**CHANNELS15_PHASE_SECONDS, PHASES[0]: 541},
                    {PHASES[0]: 1080}, dict(zip(PHASES, (1080, 0, 0))),
                    dict(zip(PHASES, (float("nan"), 180, 360)))):
        with pytest.raises(ValueError):
            CumulativePhaseBudget(0., 360., allocations=invalid)

@pytest.mark.parametrize("kind", ["ordered", "cumulative"])
@pytest.mark.parametrize("completion,passed", [(1079.9999, True), (1080., False), (1080.1, False)])
def test_final_work_boundary_is_exclusive_and_latched(kind, completion, passed):
    from nw55_phase_budget import CumulativePhaseBudget, BudgetExpired
    now = [0.]
    cls = PhaseBudget if kind == "ordered" else CumulativePhaseBudget
    budget = cls(0., 360., clock=lambda: now[0])
    for phase in PHASES:
        with budget.phase(phase):
            now[0] += 350.
    now[0] = completion
    if passed:
        assert budget.complete() == dict(elapsed_work_seconds=completion,
                                         phase_elapsed_seconds=dict.fromkeys(PHASES, 350.))
    else:
        with pytest.raises(BudgetExpired, match="global-work"):
            budget.complete()
        assert budget.first_fault == budget.first_fault_owner == "global-work"
    with pytest.raises((TimeoutError, RuntimeError)):
        with budget.phase(PHASES[-1]):
            pytest.fail("completion allowed new work")


@pytest.mark.parametrize("kind", ["ordered", "cumulative"])
@pytest.mark.parametrize("now_at_entry,local,expected,cap", [
    (0., 10., "subprocess-local", 10.),
    (0., 360., "phase-work", 360.),
    (900., 360., "global-work", 180.),
    (720., 360., "global-work", 360.),
])
def test_phase_limit_selection_preserves_parent_ties(kind, now_at_entry, local, expected, cap):
    from nw55_phase_budget import CumulativePhaseBudget, command_limit
    now = [now_at_entry]
    cls = PhaseBudget if kind == "ordered" else CumulativePhaseBudget
    budget = cls(0., 360., clock=lambda: now[0])
    with budget.phase(PHASES[0]) as cutoff:
        selected = command_limit(local, cutoff, now[0])
        assert (selected.owner, selected.seconds, selected.phase) == (expected, cap, PHASES[0])
        assert selected.phase_remaining_seconds == 360.
        assert command_limit(local, cutoff+1, now[0]) is None
    assert command_limit(local, cutoff, now[0]) is None


@pytest.mark.parametrize("kind", ["ordered", "cumulative"])
@pytest.mark.parametrize("admitted,expiry,owner", [(0.,360.,"phase-work"), (720.,1080.,"global-work"),
                                                 (900.,1080.,"global-work")])
def test_direct_observed_expiry_records_limiting_parent(kind, admitted, expiry, owner):
    from nw55_phase_budget import CumulativePhaseBudget, BudgetExpired, command_limit, require_command_time
    now = [admitted]
    cls = PhaseBudget if kind == "ordered" else CumulativePhaseBudget
    budget = cls(0., 360., clock=lambda: now[0])
    with pytest.raises(BudgetExpired) as caught:
        with budget.phase(PHASES[0]) as cutoff:
            now[0] = expiry
            require_command_time(command_limit(360., cutoff, now[0]))
    assert caught.value.before_start and caught.value.selection.owner == owner
    assert budget.first_fault_owner == owner


@pytest.mark.parametrize("role", ["start004", "channels15"])
@pytest.mark.parametrize("defect", [None, "missing-phase", "phase-cap", "negative", "nan", "bool", "huge-int",
    "missing-work", "global-tie", "late-global", "sum", "publication-tie", "publication-before-work",
    "missing-outer", "guard-tie", "guard-before-receipt"])
def test_independent_completed_timing_rejects_contradictory_receipts(role, defect):
    from nw55_parallel import check_completed_timing
    from nw55_phase_budget import CHANNELS15_PHASE_SECONDS
    caps = dict.fromkeys(PHASES, 360) if role == "start004" else CHANNELS15_PHASE_SECONDS
    receipt = dict(phase_elapsed_seconds=dict.fromkeys(PHASES, 10.),
                   elapsed_work_seconds=31., elapsed_seconds=32.)
    guard = dict(elapsed_seconds=33.)
    if defect == "missing-phase": receipt["phase_elapsed_seconds"].pop(PHASES[0])
    if defect == "phase-cap": receipt["phase_elapsed_seconds"][PHASES[0]] = caps[PHASES[0]]
    if defect == "negative": receipt["phase_elapsed_seconds"][PHASES[0]] = -1.
    if defect == "nan": receipt["phase_elapsed_seconds"][PHASES[0]] = float("nan")
    if defect == "bool": receipt["phase_elapsed_seconds"][PHASES[0]] = True
    if defect == "huge-int": receipt["phase_elapsed_seconds"][PHASES[0]] = 10**400
    if defect == "missing-work": receipt.pop("elapsed_work_seconds")
    if defect == "global-tie": receipt["elapsed_work_seconds"] = 1080.
    if defect == "late-global": receipt["elapsed_work_seconds"] = 1080.1
    if defect == "sum": receipt["elapsed_work_seconds"] = 29.
    if defect == "publication-tie": receipt["elapsed_seconds"] = 1080 + (30 if role == "start004" else 20)
    if defect == "publication-before-work": receipt["elapsed_seconds"] = 30.
    if defect == "missing-outer": guard.pop("elapsed_seconds")
    if defect == "guard-tie": guard["elapsed_seconds"] = 1140.
    if defect == "guard-before-receipt": guard["elapsed_seconds"] = 31.
    if defect is None:
        check_completed_timing(receipt, guard, role)
    else:
        with pytest.raises(ValueError):
            check_completed_timing(receipt, guard, role)


@pytest.mark.parametrize("cleanup", [20, 30])
@pytest.mark.parametrize("late_at", ["none", "before", "after"])
def test_publication_bound_is_separate_and_retains_late_failure(cleanup, late_at):
    from nw55_phase_budget import publish_candidate_receipt
    now = [0.]
    budget = PhaseBudget(0., 360., clock=lambda: now[0])
    for phase in PHASES:
        with budget.phase(phase):
            now[0] += 350.
    receipt = dict(status="passed", **budget.complete())
    if late_at == "before":
        now[0] = budget.deadline + cleanup
    writes = []
    def write():
        writes.append(dict(receipt))
        if late_at == "after":
            now[0] = budget.deadline + cleanup
    publish_candidate_receipt(budget, receipt, cleanup, write)
    assert receipt["status"] == ("passed" if late_at == "none" else "stopped")
    assert writes[-1]["status"] == receipt["status"]
    assert len(writes) == (2 if late_at == "after" else 1)
    assert receipt["elapsed_work_seconds"] == 1050.


@pytest.mark.parametrize("peer", ["failed", "missing", "foreign", "valid"])
def test_mixed_rollup_retains_valid_peer_after_unrelated_failure(tmp_path, monkeypatch, peer):
    import nw55_parallel as parallel
    base = "windows-native-raster-base"
    roles = ("start004", "channels15")
    jobs = {base: True, "windows-authoring": True,
            **{"windows-native-" + role: True for role in roles}}
    plan = dict(revision="a"*40, tree="b"*40, id="fixture", jobs=jobs)
    needs = {base: dict(result="success", outputs={}),
             "windows-authoring": dict(result="failure"),
             "windows-native-start004": dict(result="success", outputs={})}
    if peer != "missing":
        needs["windows-native-channels15"] = dict(result="success" if peer == "valid" else "failure", outputs={})
    monkeypatch.setenv("NW55_NEEDS", json.dumps(needs))

    def fake_fetch(path, _plan, role, *_args):
        if role == "channels15" and peer in ("missing", "foreign"):
            raise ValueError("wrong attempt" if peer == "foreign" else "missing immutable producer outputs")
        path.mkdir()
        if role != "reader":
            failed = role == "channels15" and peer == "failed"
            parallel.write(path/"receipt.json", dict(status="stopped" if failed else "passed",
                                                    phase="prepare" if failed else "complete", frames_captured=13 if failed else 23))
            parallel.write(path/"guard.json", dict(status="stopped" if failed else "passed",
                                                  primary="child-failed" if failed else None))

    def fake_check(path, *_args):
        if parallel.read(path/"receipt.json")["status"] != "passed":
            raise ValueError("witness receipt does not establish exact-source complete proof")

    monkeypatch.setattr(parallel, "fetch", fake_fetch)
    monkeypatch.setattr(parallel, "check_proof", fake_check)
    monkeypatch.setattr(measurement, "trace_summary", lambda *a, **k: dict(complete_inventory=True))
    out = tmp_path/"rollup"
    if peer == "valid":
        parallel.rollup(out, plan, "integration")
    else:
        with pytest.raises(ValueError, match="missing, failed or incomplete"):
            parallel.rollup(out, plan, "integration")
    summary = parallel.read(out/"summary.json")
    assert summary["witnesses"]["start004"]["proof"] is True
    assert summary["witnesses"]["channels15"]["proof"] is (peer == "valid")
    assert summary["other_required_failures"] == {"windows-authoring": "failure"}
    assert summary["integration_qualification"] is False
    if peer == "failed":
        assert summary["witnesses"]["channels15"]["observed"]["guard_primary"] == "child-failed"
    if peer in ("missing", "foreign"):
        assert "observed" not in summary["witnesses"]["channels15"]


def test_rollup_workflow_requires_authenticated_plan_but_runs_on_prior_failure():
    text = (Path(__file__).resolve().parents[1]/".github/workflows/ci.yml").read_text(encoding="utf-8")
    verdict = text.split("\n  ci-verdict:\n", 1)[1]
    check = verdict.index("id: nw55_final_plan_check")
    reject = verdict.index("Reject failed, cancelled, missing, unexpectedly skipped or foreign results")
    rollup = verdict.index("id: nw55_final_rollup")
    assert check < reject < rollup
    condition = verdict[rollup:].splitlines()[1]
    assert "!cancelled()" in condition and "steps.nw55_final_plan_check.outcome == 'success'" in condition
    assert "success()" not in condition and "continue-on-error" not in verdict[reject:rollup]
    retain = verdict.split("    - name: Retain parallel native rollup\n", 1)[1].splitlines()[0]
    assert "!cancelled()" in retain and "steps.nw55_final_plan_check.outcome == 'success'" in retain
    assert "steps.nw55_final_rollup.outcome == 'failure'" in retain

@pytest.mark.parametrize("role", ["start004", "channels15"])
@pytest.mark.parametrize("work,passed", [(1079.9999, True), (1080., False), (1080.1, False)])
def test_check_proof_rejects_hash_bound_over_budget_receipt(tmp_path, monkeypatch, role, work, passed):
    import nw55_parallel as parallel
    from nw55_phase_budget import CHANNELS15_PHASE_SECONDS
    reader, proof = tmp_path/"reader", tmp_path/"proof"
    reader.mkdir()
    proof.mkdir()
    parallel.write(reader/"receipt.json", {"reader": "fixture"})
    for key, value in {"GITHUB_RUN_ID":"12", "GITHUB_RUN_ATTEMPT":"2", "GITHUB_REPOSITORY":"Bateriusz/nodewerk",
                       "GITHUB_WORKFLOW_REF":"fixture"}.items():
        monkeypatch.setenv(key, value)
    plan = dict(revision="a"*40, tree="b"*40, id="fixture")
    adapter = dict.fromkeys(parallel.ADAPTER, 1)
    adapter.update(adapter_is_software=True, adapter_luid_low=1, adapter_luid_high=2)
    tools = dict(files={"dxc.exe": {"sha256":"d"*64}})
    info = dict(reader={"sha256":"e"*64}, adapter=adapter, toolchain_sha256="f"*64)
    monkeypatch.setattr(parallel, "validate_reader", lambda *_: (info, tools))
    checked = []
    monkeypatch.setattr(measurement, "receipt_inventory", lambda r, k: checked.append(k))
    r = dict(format=("nodewerk.start004-projection-native.phase-budgets.v2" if role == "start004"
                     else "nodewerk.multipart-raster-witness.phase-budgets.v3"),
             lane_mode="integration", integration_qualification=False, revision=plan["revision"], tree=plan["tree"],
             plan_id=plan["id"], run_id="12", run_attempt="2", reader_bundle_sha256="c"*64,
             reader_sha256="e"*64, dxc_sha256="d"*64, producer_adapter=adapter, adapter=adapter,
             status="passed", phase="complete", frames_submitted=parallel.FRAMES[role],
             frames_captured=parallel.FRAMES[role], sessions=[{}]*parallel.SESSIONS[role],
             elapsed_work_seconds=work, elapsed_seconds=1081., phase_elapsed_seconds=dict.fromkeys(PHASES, 10.))
    if role == "start004":
        r.update(shared_reader_receipt_sha256=parallel.sha(reader/"receipt.json"), work_seconds=1080,
                 measurement_phase_seconds=360, offline_frame_wait_ms=5000, cleanup_seconds=30)
    else:
        r.update(reader_receipt_sha256=parallel.sha(reader/"receipt.json"), toolchain_sha256="f"*64,
                 budget_seconds=dict(total=1100, work=1080, phase_seconds=CHANNELS15_PHASE_SECONDS, cleanup_reserve=20))
    parallel.write(proof/"receipt.json", r)
    guard = dict(role=role, status="passed", primary=None, cleanup_fault=None, assigned=True,
                 bootstrap_handle_closed=True, child_exit_code=0, active_after_cleanup=0, source=plan["revision"],
                 run_id="12", run_attempt="2", hard_seconds=1140, cleanup_reserve_seconds=10, elapsed_seconds=1082.,
                 evidence_sha256={"receipt.json":parallel.sha(proof/"receipt.json"), "native-phase-progress.jsonl":None})
    parallel.write(proof/"guard.json", guard)
    parallel.write(proof/"consumer-toolchain.json", tools)
    parallel.write(proof/"guard-selftest.json", dict(status="passed", role="guard-self-test", source=plan["revision"],
                                                     run_id="12", run_attempt="2"))
    if passed:
        parallel.check_proof(proof, reader, plan, role, "integration", "c"*64)
        assert checked == [role]
    else:
        with pytest.raises(ValueError, match="actual work timing"):
            parallel.check_proof(proof, reader, plan, role, "integration", "c"*64)
        assert not checked

@pytest.mark.parametrize("defect", ["toolchain-list", "files-list", "file-list", "file-digest",
                                   "bad-json", "deep-json", "package-list", "bad-zip", "bad-crc",
                                   "unsupported-compression", "bad-deflate", "valid"])
def test_authenticated_malformed_first_peer_does_not_hide_second(tmp_path, monkeypatch, defect):
    """Real ZIP, manifest, reader/proof/timing predicates; mock only API/download."""
    import io
    import struct
    from zipfile import ZipFile, ZIP_STORED, ZIP_DEFLATED
    import wait_oracle
    import nw55_parallel as parallel
    from nw55_phase_budget import CHANNELS15_PHASE_SECONDS

    for key, value in {"GITHUB_RUN_ID":"12", "GITHUB_RUN_ATTEMPT":"2", "GITHUB_REPOSITORY":"Bateriusz/nodewerk",
                       "GITHUB_WORKFLOW_REF":"fixture", "GH_TOKEN":"fixture"}.items():
        monkeypatch.setenv(key, value)
    roles = ("start004", "channels15")
    base = "windows-native-raster-base"
    owners = {"reader":base, **{r:"windows-native-"+r for r in roles}}
    plan = dict(revision="a"*40, tree="b"*40, id="fixture",
                jobs={**dict.fromkeys(owners.values(), True), "windows-authoring":True})
    mode = "integration"
    adapter = dict.fromkeys(parallel.ADAPTER, 1)
    adapter.update(adapter_is_software=True, adapter_luid_low=1, adapter_luid_high=2)
    reader = tmp_path/"source-reader"
    reader.mkdir()
    for name in ("nodewerk-studio-preview.exe", "nw_graph_cli.exe", "bootstrap-provenance.json"):
        (reader/name).write_bytes(name.encode())
    tools = dict(bootstrap_sha256=parallel.sha(reader/"bootstrap-provenance.json"),
                 files={"dxc.exe":{"sha256":"d"*64}, "clang-cl.exe":{"sha256":"e"*64}})
    parallel.write(reader/"toolchain.json", tools)
    info = dict(format="nodewerk.bunt-raster-native", version=1, revision=plan["revision"], tree=plan["tree"],
                phase="complete", status="passed", frames_submitted=30, frames_captured=30, adapter=adapter,
                reader={"sha256":parallel.sha(reader/"nodewerk-studio-preview.exe"),
                        "observer":"PackagePlayer.readbackPresentedOutput"},
                toolchain_sha256=parallel.sha(reader/"toolchain.json"))
    parallel.write(reader/"receipt.json", info)
    sources = {"reader":reader}
    reader_digest = parallel.seal(reader, plan, "reader", mode)
    for role in roles:
        path = sources[role] = tmp_path/("source-"+role)
        path.mkdir()
        packages = {name: format(i+1, "064x") for i, name in enumerate(
            sorted(measurement.PACKAGE_ROLES[role] | ({"level0"} if role == "channels15" else set())))}
        receipt = dict(format=("nodewerk.start004-projection-native.phase-budgets.v2" if role == "start004"
                               else "nodewerk.multipart-raster-witness.phase-budgets.v3"),
                       lane_mode=mode, integration_qualification=False, revision=plan["revision"], tree=plan["tree"],
                       plan_id=plan["id"], run_id="12", run_attempt="2", reader_bundle_sha256=reader_digest,
                       reader_sha256=info["reader"]["sha256"], dxc_sha256="d"*64, producer_adapter=adapter,
                       adapter=adapter, status="passed", phase="complete", frames_submitted=parallel.FRAMES[role],
                       frames_captured=parallel.FRAMES[role], sessions=stock_sessions(role, packages),
                       elapsed_work_seconds=31., elapsed_seconds=32., phase_elapsed_seconds=dict.fromkeys(PHASES,10.))
        if role == "start004":
            receipt.update(shared_reader_receipt_sha256=parallel.sha(reader/"receipt.json"), work_seconds=1080,
                           measurement_phase_seconds=360, offline_frame_wait_ms=5000, cleanup_seconds=30,
                           package_sha256=packages, windows_roles=[dict(role=r,shader_id=u) for r,u in measurement.MATERIAL],
                           windows_spatial_roles=[dict(role=r,shader_id=u) for r,u in measurement.SPATIAL],
                           windows_output_roles={r:{} for r,_ in measurement.OUTPUT})
            if defect == "package-list":
                receipt["package_sha256"] = list(packages)
        else:
            receipt.update(reader_receipt_sha256=parallel.sha(reader/"receipt.json"),
                           toolchain_sha256=info["toolchain_sha256"],
                           budget_seconds=dict(total=1100,work=1080,phase_seconds=CHANNELS15_PHASE_SECONDS,cleanup_reserve=20),
                           ordinary_sources=[dict(source=name+".nwgraph",package_sha256=packages[name])
                                             for group in measurement.CHANNEL_PACKAGES for name in group],
                           diagnostic_delta={"probe_package_sha256":packages["level0"]})
        parallel.write(path/"receipt.json", receipt)
        parallel.write(path/"guard.json", dict(role=role,status="passed",primary=None,cleanup_fault=None,assigned=True,
            bootstrap_handle_closed=True,child_exit_code=0,active_after_cleanup=0,source=plan["revision"],
            run_id="12",run_attempt="2",hard_seconds=1140,cleanup_reserve_seconds=10,elapsed_seconds=33.,
            evidence_sha256={"receipt.json":parallel.sha(path/"receipt.json"),"native-phase-progress.jsonl":None}))
        consumer = tools
        if role == "start004":
            consumer = {"toolchain-list":[], "files-list":{"files":[]}, "file-list":{"files":{"dxc.exe":[]}},
                        "file-digest":{"files":{"dxc.exe":{"sha256":[]}}}}.get(defect, tools)
        if role == "start004" and defect in ("bad-json", "deep-json"):
            (path/"consumer-toolchain.json").write_text("{" if defect == "bad-json" else "["*2000+"0"+"]"*2000)
        else:
            parallel.write(path/"consumer-toolchain.json", consumer)
        parallel.write(path/"guard-selftest.json", dict(status="passed", role="guard-self-test",
                       source=plan["revision"], run_id="12", run_attempt="2"))

    archives, metadata, jobs = {}, {}, []
    needs = {"windows-authoring":dict(result="failure")}
    for idx, (role, path) in enumerate(sources.items(), 1):
        digest = reader_digest if role == "reader" else parallel.seal(path, plan, role, mode)
        buf = io.BytesIO()
        with ZipFile(buf, "w", compression=ZIP_DEFLATED if defect == "bad-deflate" else ZIP_STORED) as z:
            for file in sorted(path.iterdir()):
                z.writestr(file.name, file.read_bytes())
        raw = bytearray(buf.getvalue())
        if role == "start004":
            if defect == "bad-zip":
                raw = bytearray(b"not a zip")
            elif defect in ("bad-crc","unsupported-compression","bad-deflate"):
                with ZipFile(io.BytesIO(raw)) as z:
                    member = z.getinfo("consumer-toolchain.json")
                    offset = member.header_offset
                if defect == "unsupported-compression":
                    # Local and central headers carry the same unknown method.
                    struct.pack_into("<H",raw,offset+8,99)
                    central = raw.index(b"PK\x01\x02")
                    while raw[central:central+4] == b"PK\x01\x02":
                        size, extra, comment = struct.unpack_from("<HHH",raw,central+28)
                        if raw[central+46:central+46+size] == b"consumer-toolchain.json":
                            struct.pack_into("<H",raw,central+10,99)
                            break
                        central += 46+size+extra+comment
                    else:
                        pytest.fail("fixture central member missing")
                else:
                    name_size, extra_size = struct.unpack_from("<HH",raw,offset+26)
                    data_offset = offset+30+name_size+extra_size
                    if defect == "bad-deflate":
                        raw[data_offset] = 7  # reserved DEFLATE block type
                    else:
                        raw[data_offset] ^= 1  # valid inventory; CRC must reject
        identifier = str(idx)
        archives[identifier] = bytes(raw)
        archive = parallel.hashlib.sha256(raw).hexdigest()
        i = parallel.identity(plan,role,mode)
        metadata[identifier] = dict(id=idx,name=parallel.artifact_name(i),expired=False,digest="sha256:"+archive,
                                    workflow_run={"id":12},size_in_bytes=len(raw))
        jobs.append(dict(name=owners[role],run_id=12,run_attempt=2,status="completed",
                         steps=[dict(name="Attest NW55 "+role+" 12 2 "+identifier+" "+archive+" "+digest,
                                     conclusion="success")]))
        prefix = "reader" if role == "reader" else "proof"
        needs[owners[role]] = dict(result="success",outputs={prefix+"_id":identifier,prefix+"_archive":archive,prefix+"_sha":digest})

    monkeypatch.setattr(wait_oracle, "Api", lambda *a, **k: SimpleNamespace(jobs=lambda *_: jobs))
    monkeypatch.setattr(parallel, "api_json", lambda endpoint: metadata[endpoint.split("/")[-1]])
    def download(argv, *, stdout, check, timeout):
        stdout.write(archives[argv[-1].split("/")[-2]])
    monkeypatch.setattr(parallel.subprocess, "run", download)
    monkeypatch.setenv("NW55_NEEDS", json.dumps(needs))
    out = tmp_path/"rollup"
    if defect == "valid":
        parallel.rollup(out,plan,mode)
    else:
        with pytest.raises(ValueError,match="missing, failed or incomplete"):
            parallel.rollup(out,plan,mode)
    summary = parallel.read(out/"summary.json")
    assert summary["reader"] == "verified"
    assert summary["witnesses"]["channels15"]["proof"] is True
    assert summary["witnesses"]["start004"]["proof"] is (defect == "valid")
    assert summary["complete"] is (defect == "valid")
    assert summary["other_required_failures"] == {"windows-authoring":"failure"}
    assert summary["integration_qualification"] is False
    if defect != "valid":
        assert summary["witnesses"]["start004"]["error"]
    if defect in ("bad-zip","bad-crc","unsupported-compression","bad-deflate"):
        assert "ZIP archive" in summary["witnesses"]["start004"]["error"]
        assert not (out/"start004").exists()
        assert "observed" not in summary["witnesses"]["start004"]


@pytest.mark.parametrize("defect", ["reader-list", "reader-member", "toolchain-list", "files-list", "file-list", "file-digest", None])
def test_reader_rejects_malformed_toolchain_objects(tmp_path, defect):
    import nw55_parallel as parallel
    plan = dict(revision="a"*40,tree="b"*40)
    for name in ("nodewerk-studio-preview.exe","bootstrap-provenance.json"):
        (tmp_path/name).write_bytes(b"fixture")
    tools = dict(bootstrap_sha256=parallel.sha(tmp_path/"bootstrap-provenance.json"),
                 files={"dxc.exe":{"sha256":"d"*64}})
    malformed = {"toolchain-list":[], "files-list":{"files":[]}, "file-list":{"files":{"dxc.exe":[]}},
                 "file-digest":{"files":{"dxc.exe":{"sha256":"bad"}}}}
    parallel.write(tmp_path/"toolchain.json", malformed.get(defect,tools))
    info = dict(format="nodewerk.bunt-raster-native",version=1,revision=plan["revision"],tree=plan["tree"],
                phase="complete",status="passed",reader={"sha256":parallel.sha(tmp_path/"nodewerk-studio-preview.exe"),
                "observer":"PackagePlayer.readbackPresentedOutput"},toolchain_sha256=parallel.sha(tmp_path/"toolchain.json"))
    if defect == "reader-member":
        info["reader"] = []
    parallel.write(tmp_path/"receipt.json", [] if defect == "reader-list" else info)
    if defect is None:
        assert parallel.validate_reader(tmp_path,plan,"integration") == (info,tools)
    else:
        with pytest.raises(ValueError):
            parallel.validate_reader(tmp_path,plan,"integration")


def test_zip_normalization_does_not_swallow_unexpected_internal_failure(tmp_path, monkeypatch):
    import nw55_parallel as parallel
    def broken(*args, **kwargs):
        raise AttributeError("unexpected programmer defect")
    monkeypatch.setattr(parallel,"ZipFile",broken)
    with pytest.raises(AttributeError,match="unexpected programmer defect"):
        parallel.unpack_archive(tmp_path/"archive.zip",tmp_path/"decoded","start004")
