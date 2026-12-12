"""NW-55 design spike only: no production callers or approved numeric policy.

All durations are supplied by the caller. A phase's active time is cumulative
across re-entry, so interleaved witnesses need not reorder proof operations.
The ledger owns terminal fault admission. Child operations must use child()
and report external faults before leaving their phase; callers must check
require_success() before publishing any success. This is a timing/state
model, not a process terminator or Windows cleanup certification.
"""
from contextlib import contextmanager
from dataclasses import dataclass
import math
import time


def positive(value):
    if not math.isfinite(value) or value <= 0:
        raise ValueError("duration must be finite and positive")
    return value


@dataclass(frozen=True)
class Limit:
    at: float
    owner: str

    def cap(self, now, seconds, owner):
        """Pure arithmetic; parent wins ties. Not a work admission API."""
        child = Limit(now + positive(seconds), owner)
        return self if self.at <= child.at else child

    def remaining(self, now):
        return max(0.0, self.at - now)


class Ledger:
    def __init__(self, *, watchdog, cleanup, phases, clock=time.monotonic):
        watchdog, cleanup = positive(watchdog), positive(cleanup)
        if cleanup >= watchdog or not phases:
            raise ValueError("need positive work window and phase budgets")
        self.clock = clock
        self.budgets = {name: positive(value) for name, value in phases.items()}
        self.spent = dict.fromkeys(phases, 0.0)
        started = clock()
        self.hard = Limit(started + watchdog, "global-watchdog")
        self.work = Limit(self.hard.at - cleanup, "global-work")
        self.reserve = cleanup
        self.active = None
        self._children = []
        self._first_fault = None
        self._cleanup_fault = None
        self._cleanup_limit = None
        self._cleanup_finished = False

    @property
    def first_fault(self):
        return self._first_fault

    @property
    def cleanup_fault(self):
        return self._cleanup_fault

    def record_failure(self, owner):
        """Latch an observed invocation fault; never replace the first one."""
        if self._first_fault is None:
            self._first_fault = owner
        return self._first_fault

    def _require_work(self):
        if self._first_fault is not None:
            raise TimeoutError(self._first_fault)
        if self._cleanup_limit is not None:
            raise RuntimeError("work after cleanup")

    def _check(self, limit, now):
        if now >= limit.at:
            raise TimeoutError(self.record_failure(limit.owner))

    def enter(self, phase):
        self._require_work()
        if self.active is not None:
            raise RuntimeError("phase overlap")
        now = self.clock()
        remaining = self.budgets[phase] - self.spent[phase]
        limit = (self.work if self.work.at <= now + remaining
                 else Limit(now + remaining, phase))
        self._check(limit, now)
        self.active = (phase, now, limit)
        return limit

    @contextmanager
    def child(self, seconds, owner):
        """Latch nested failure on exit; preserve the original exception."""
        self._require_work()
        if self.active is None:
            raise RuntimeError("child outside active phase")
        parent = self._children[-1] if self._children else self.active[2]
        now = self.clock()
        self._check(parent, now)
        limit = parent.cap(now, seconds, owner)
        self._children.append(limit)
        try:
            yield limit
        except BaseException:
            # The operation failed; do not infer a process timeout's cause
            # from wall time. A previously observed expiry takes precedence.
            self.record_failure(owner)
            raise
        else:
            self._require_work()
            self._check(limit, self.clock())
        finally:
            self._children.pop()

    def leave(self):
        """Observe expiry without masking a caller's first fault."""
        if self.active is None or self._children:
            raise RuntimeError("no active phase or child still active")
        phase, started, limit = self.active
        now = self.clock()
        self.spent[phase] += now - started
        self.active = None
        if now >= limit.at:
            self.record_failure(limit.owner)
        return self._first_fault

    def _record_cleanup_failure(self, owner):
        if self._cleanup_fault is None:
            self._cleanup_fault = owner
        self.record_failure(owner)

    def begin_cleanup(self):
        if self.active is not None or self._cleanup_limit is not None:
            raise RuntimeError("cleanup must start once, outside work")
        now = self.clock()
        if now >= self.work.at:
            self.record_failure(self.work.owner)
        self._cleanup_limit = self.hard.cap(now, self.reserve, "cleanup")
        if now >= self._cleanup_limit.at:
            self._record_cleanup_failure(self._cleanup_limit.owner)
            self._cleanup_finished = True
            raise TimeoutError(self._cleanup_limit.owner)
        return self._cleanup_limit

    def finish_cleanup(self, failure=None):
        """Return primary fault; retain cleanup failure independently."""
        if self._cleanup_limit is None or self._cleanup_finished:
            raise RuntimeError("cleanup is not active")
        if failure is not None:
            self._record_cleanup_failure(failure)
        if self.clock() >= self._cleanup_limit.at:
            self._record_cleanup_failure(self._cleanup_limit.owner)
        self._cleanup_finished = True
        return self._first_fault

    def require_success(self):
        """Timing/fault gate only; not a substitute for proof predicates."""
        if not self._cleanup_finished:
            raise RuntimeError("cleanup not finished")
        if self.clock() >= self.hard.at:
            # Publication is outside the completed cleanup interval. Do not
            # retroactively change its recorded outcome.
            self.record_failure(self.hard.owner)
        if self._first_fault is not None:
            raise TimeoutError(self._first_fault)


def self_test():
    now = [0.0]
    def clock():
        return now[0]
    def ledger(compile=50):
        now[0] = 0.0
        return Ledger(watchdog=100, cleanup=10,
                      phases={"compile": compile, "verify": 30, "capture": 40}, clock=clock)
    def rejects(call, owner):
        try:
            call()
        except TimeoutError as exc:
            assert str(exc) == owner
        else:
            raise AssertionError("terminal fault was not enforced")

    l = ledger()
    assert l.enter("compile") == Limit(50, "compile")
    now[0] = 30
    assert l.leave() is None
    assert l.enter("capture") == Limit(70, "capture")
    now[0] = 45
    assert l.leave() is None
    assert l.enter("compile") == Limit(65, "compile")
    now[0] = 65
    assert l.leave() == "compile"
    rejects(lambda: l.enter("compile"), "compile")
    rejects(lambda: l.enter("capture"), "compile")

    l = ledger(compile=5)
    l.enter("compile")
    now[0] = 5
    assert l.leave() == "compile"
    rejects(lambda: l.enter("capture"), "compile")
    assert l.begin_cleanup() == Limit(15, "cleanup")
    assert l.finish_cleanup("cleanup-error") == "compile"
    assert l.first_fault == "compile" and l.cleanup_fault == "cleanup-error"
    rejects(l.require_success, "compile")

    l = ledger()
    l.enter("compile")
    def child_expiry():
        with l.child(20, "session"):
            with l.child(5, "frame"):
                now[0] = 5
    rejects(child_expiry, "frame")
    rejects(lambda: l.child(2, "another").__enter__(), "frame")
    assert l.leave() == "frame"
    rejects(lambda: l.enter("capture"), "frame")
    l.begin_cleanup()
    assert l.finish_cleanup() == "frame"
    rejects(l.require_success, "frame")

    l = ledger()
    l.enter("compile")
    original = OSError("child process failed")
    try:
        with l.child(5, "child-command"):
            raise original
    except OSError as exc:
        assert exc is original
    assert l.leave() == "child-command"
    rejects(lambda: l.enter("capture"), "child-command")

    l = ledger()
    l.enter("compile")
    now[0] = 49
    l.leave()
    l.enter("verify")
    now[0] = 78
    l.leave()
    bound = l.enter("capture")
    assert bound == Limit(90, "global-work")
    assert bound.cap(78, 12, "frame") == bound
    assert bound.cap(78, 5, "frame") == Limit(83, "frame")
    now[0] = 90
    assert l.leave() == "global-work"
    assert l.begin_cleanup() == Limit(100, "global-watchdog")
    now[0] = 101
    assert l.finish_cleanup() == "global-work"
    assert l.cleanup_fault == "global-watchdog"
    rejects(l.require_success, "global-work")

    l = ledger()
    now[0] = 101
    rejects(l.begin_cleanup, "global-watchdog")
    assert l.first_fault == "global-work" and l.cleanup_fault == "global-watchdog"
    rejects(l.require_success, "global-work")
    # Publication-time expiry must not manufacture a retirement failure.
    l = ledger()
    l.enter("compile")
    now[0] = 10
    assert l.leave() is None
    assert l.begin_cleanup() == Limit(20, "cleanup")
    now[0] = 11
    assert l.finish_cleanup() is None
    now[0] = 99.999
    l.require_success()
    for instant in (100, 101):
        now[0] = instant
        rejects(l.require_success, "global-watchdog")
        assert l.first_fault == "global-watchdog" and l.cleanup_fault is None

    # Neither a prior primary failure nor genuine cleanup evidence may be
    # overwritten by subsequent publication-time expiry.
    for primary, cleanup_error in (("compile", None),
                                   ("compile", "cleanup-error"),
                                   (None, "cleanup-error")):
        l = ledger(compile=5 if primary else 50)
        l.enter("compile")
        now[0] = 5
        assert l.leave() == primary
        l.begin_cleanup()
        now[0] = 6
        expected = primary or cleanup_error
        assert l.finish_cleanup(cleanup_error) == expected
        for instant in (6, 100, 101):
            now[0] = instant
            rejects(l.require_success, expected)
            assert l.first_fault == expected and l.cleanup_fault == cleanup_error
    for invalid in (0, -1, float("nan"), float("inf")):
        try:
            Ledger(watchdog=100, cleanup=invalid, phases={"compile": 5}, clock=clock)
        except ValueError:
            pass
        else:
            raise AssertionError("invalid duration accepted")


if __name__ == "__main__":
    self_test()
    print("NW-55 deadline model checks passed (offline design spike)")
