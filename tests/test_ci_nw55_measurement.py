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
    from nw55_phase_budget import check_completed_timing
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


@pytest.mark.parametrize("defect", [None, "package", "tick", "event", "shader", "ordinal"])
def test_full_qualification_receipt_inventory(defect):
    packages = {name: "a" * 64 for name in measurement.START_PACKAGES}
    receipt = dict(package_sha256=packages,
                   windows_roles=[dict(role=r, shader_id=i) for r, i in measurement.MATERIAL],
                   windows_spatial_roles=[dict(role=r, shader_id=i) for r, i in measurement.SPATIAL],
                   windows_output_roles={label: {} for label, _ in measurement.OUTPUT},
                   sessions=stock_sessions("start004", packages))
    if defect == "package":
        packages.pop(next(iter(packages)))
    elif defect == "tick":
        receipt["sessions"][0]["captures"][0]["tick"] += 1
    elif defect == "event":
        receipt["sessions"][0]["events"][0]["event"] = "shutdown"
    elif defect == "shader":
        receipt["windows_roles"][0]["shader_id"] += 1
    elif defect == "ordinal":
        receipt["sessions"][0]["captures"][0]["ordinal"] += 1
    if defect is None:
        measurement.receipt_inventory(receipt, "start004")
    else:
        with pytest.raises(ValueError):
            measurement.receipt_inventory(receipt, "start004")
