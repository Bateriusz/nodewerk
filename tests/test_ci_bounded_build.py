"""Portable controls for the hosted build primitive (not Windows proof)."""
from concurrent.futures import ThreadPoolExecutor
import io
import os
from pathlib import Path
import sys
from threading import Event
import time

# Also allow focused execution without pytest or the portable collector.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from ci import bounded_build as build


class Child:
    def __init__(self, *, code=None, output=None):
        self.code = code
        self.output = output if output is not None else io.BytesIO()
        self.released = Event()
        self.terminated = Event()
        self.handle_closed = False

    def release_gate(self):
        self.released.set()

    def close_gate(self):
        pass

    def poll(self):
        return self.code

    def kill(self):
        self.code = 1
        self.terminated.set()

    def close_handle(self):
        assert self.code is not None
        self.handle_closed = True


class Job:
    def __init__(self, *, leak=False, never_empty=False, on_assign=None, on_terminate=None):
        self.leak = leak
        self.never_empty = never_empty
        self.on_assign = on_assign
        self.on_terminate = on_terminate
        self.child = None

    def assign(self, child):
        self.child = child
        if self.on_assign:
            self.on_assign()

    def active(self):
        return int(self.child.code is None or self.leak or self.never_empty)

    def terminate(self):
        self.child.kill()
        self.leak = False
        if self.on_terminate:
            self.on_terminate()

    def close(self):
        pass


def window(work=8.0, reserve=0.4):
    now = time.monotonic()
    return build.Window(now + work, now + work + reserve + 0.01,
                        now + work + reserve + 0.01, reserve)


def run(name, family, child, job=None, *, limits=None, emit=lambda _: None):
    return build._run(name, ["not-a-real-command"], None, None, family, limits or window(), emit,
                      job_factory=lambda: job or Job(), child_factory=lambda *_: child)


def test_same_family_active_peer_wakes_before_origin_cleanup():
    family, independent = build.BuildFamily(), build.BuildFamily()
    stalled = Child()
    cleanup_entered, release_cleanup = Event(), Event()

    def failing_cleanup():
        cleanup_entered.set()
        assert release_cleanup.wait(2)
        raise OSError("secondary cleanup fault")

    with ThreadPoolExecutor(max_workers=2) as pool:
        sibling = pool.submit(run, "stalled", family, stalled)
        try:
            assert stalled.released.wait(1)
            failing = pool.submit(run, "first", family, Child(code=7), Job(on_terminate=failing_cleanup))
            assert cleanup_entered.wait(1)
            assert stalled.terminated.wait(1)
            retired = sibling.result(timeout=1)
            assert retired.status == "cancelled" and retired.safe_to_release
            assert family.first_fault == retired.primary
            assert retired.primary.command == "first" and retired.primary.phase == "exit"
            assert retired.primary.detail == "command exited 7"
            assert run("healthy-Msvc", independent, Child(code=0)).status == "succeeded"
            queued = Child(code=0)
            assert run("queued", family, queued).status == "not-started"
            assert not queued.released.is_set()
        finally:
            release_cleanup.set()
        bad = failing.result(timeout=1)
    assert bad.status == "failed" and bad.returncode == 7
    assert bad.primary == retired.primary
    assert bad.cleanup_faults == ("terminate owned tree: secondary cleanup fault",)
    assert not bad.safe_to_release


def test_admission_race_and_failure_as_data_do_not_release_target():
    assigned, permit = Event(), Event()
    family, child = build.BuildFamily(), Child()

    def staged_assign():
        assigned.set()
        assert permit.wait(1)

    with ThreadPoolExecutor(max_workers=1) as pool:
        started = pool.submit(run, "Clang-next", family, child, Job(on_assign=staged_assign))
        try:
            assert assigned.wait(1)
            original = family.fail("Clang-a", "configure", "error returned as data")
            family.fail("Clang-b", "secondary", "cannot replace the first cause")
            assert family.first_fault == original
        finally:
            permit.set()
        result = started.result(timeout=1)
    assert result.status == "not-started" and not child.released.is_set()
    assert child.terminated.is_set() and result.safe_to_release
    assert result.primary == original


def test_assignment_failure_kills_bootstrap_without_gate_release():
    family, child = build.BuildFamily(), Child()

    def reject_assign():
        raise OSError("could not join the job")

    result = run("arm", family, child, Job(on_assign=reject_assign))
    assert result.status == "failed" and result.primary.phase == "admission"
    assert result.safe_to_release and child.handle_closed and child.terminated.is_set()
    assert not child.released.is_set()


def test_zero_exit_with_leaked_descendant_is_not_a_pass():
    child = Child(code=0)
    result = run("arm", build.BuildFamily(), child, Job(leak=True), limits=window(0.15))
    assert result.status == "failed" and result.primary.phase == "descendants-after-exit"
    assert result.returncode == 0 and result.tree_empty and result.safe_to_release
    assert child.terminated.is_set() and child.handle_closed


def test_unconfirmed_empty_tree_quarantines_even_if_bootstrap_exits_zero():
    child = Child(code=0)
    result = run("arm", build.BuildFamily(), child,
                 Job(leak=True, never_empty=True), limits=window(0.15, 0.1))
    assert result.status == "failed" and result.returncode == 0
    assert not result.tree_empty and not result.safe_to_release
    assert "owned tree retirement not confirmed" in result.cleanup_faults


def test_live_output_while_process_is_running_and_bounded_tail():
    read_fd, write_fd = os.pipe()
    emitted = Event()
    log = bytearray()

    def emit(chunk):
        log.extend(chunk)
        emitted.set()

    child = Child(output=os.fdopen(read_fd, "rb", buffering=0))
    with ThreadPoolExecutor(max_workers=1) as pool:
        awaiting = pool.submit(run, "compile", build.BuildFamily(), child, emit=emit)
        try:
            assert child.released.wait(1)
            initial = b"compile started\n"
            os.write(write_fd, initial)
            assert emitted.wait(1) and child.code is None
            assert log == initial
            expected = b"c" * (build.TAIL_BYTES + 50)
            assert os.write(write_fd, expected) == len(expected)
        finally:
            os.close(write_fd)
            child.code = 0
        result = awaiting.result(timeout=1)
    assert result.status == "succeeded" and result.safe_to_release
    assert result.tail == expected[-build.TAIL_BYTES:]
    assert log == initial + expected


def test_retirement_cutoff_is_failure_relative_and_capped_by_owner():
    owner_window = build.Window(10.0, 20.0, 15.0, 4.0)
    assert owner_window.retirement_end(None) == 15.0
    early = build.Fault("cause", "exit", "nonzero", 2.0)
    late = build.Fault("cause", "exit", "nonzero", 13.0)
    assert owner_window.retirement_end(early) == 6.0
    assert owner_window.retirement_end(late) == 15.0


if __name__ == "__main__":
    cases = sorted((name, case) for name, case in globals().items() if name.startswith("test_"))
    for name, case in cases:
        case()
        print(f"PASS {name}")
