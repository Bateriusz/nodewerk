"""NW-55 design spike only: no production callers or approved numeric policy.

All durations are supplied by the caller. A phase's active time is cumulative
across re-entry, so interleaved witnesses need not reorder proof operations.
The model does not terminate processes or certify Windows cleanup.
Run this file directly for deterministic model checks.
"""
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
        """Parent wins ties; a child never extends its parent."""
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
        self.cleaning = False

    def enter(self, phase):
        if self.active is not None or self.cleaning:
            raise RuntimeError("phase overlap or work after cleanup")
        now = self.clock()
        remaining = self.budgets[phase] - self.spent[phase]
        limit = (self.work if self.work.at <= now + remaining
                 else Limit(now + remaining, phase))
        if limit.at <= now:
            raise TimeoutError(limit.owner)
        self.active = (phase, now, limit)
        return limit

    def leave(self):
        """Return expiry information without masking a caller's first fault."""
        if self.active is None:
            raise RuntimeError("no active phase")
        phase, started, limit = self.active
        now = self.clock()
        self.spent[phase] += now - started
        self.active = None
        return limit.owner if now >= limit.at else None

    def begin_cleanup(self):
        if self.active is not None or self.cleaning:
            raise RuntimeError("cleanup must start once, outside work")
        self.cleaning = True
        now = self.clock()
        return self.hard.cap(now, self.reserve, "cleanup")


def self_test():
    now = [0.0]
    def clock():
        return now[0]
    def ledger():
        now[0] = 0.0
        return Ledger(watchdog=100, cleanup=10,
                      phases={"compile": 50, "verify": 30, "capture": 40}, clock=clock)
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
    try:
        l.enter("compile")
    except TimeoutError as exc:
        assert str(exc) == "compile"
    else:
        raise AssertionError("exhausted phase reset")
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
    assert l.hard.remaining(clock()) == 0
    l = ledger()
    now[0] = 20
    assert l.begin_cleanup() == Limit(30, "cleanup")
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
