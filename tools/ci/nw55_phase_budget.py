"""Finite phase budgets for the NW-55 parallel candidate (limits pending adoption)."""

from contextlib import contextmanager
import math
import time

PHASES = ("measurement-prepare", "measurement-verify", "measurement-capture")
# Proposed #1495 repair: redistribute the existing 1080 s work ceiling;
# no change to the stock command cap or start004 policy.
CHANNELS15_PHASE_SECONDS = dict(zip(PHASES, (540, 180, 360)))


class PhaseBudget:
    def __init__(self, started, seconds, *, clock=time.monotonic):
        if not math.isfinite(started) or not math.isfinite(seconds) or seconds <= 0:
            raise ValueError("invalid diagnostic budget")
        self.clock = clock
        self.seconds = seconds
        self.deadline = started + len(PHASES) * seconds
        self.index = 0
        self.active = False
        self.first_fault = None

    @contextmanager
    def phase(self, name):
        if self.first_fault is not None:
            raise TimeoutError(self.first_fault)
        if self.active or self.index >= len(PHASES) or name != PHASES[self.index]:
            raise RuntimeError("invalid diagnostic phase order")
        now = self.clock()
        limit = min(self.deadline, now + self.seconds)
        if now >= limit:
            self.first_fault = name
            raise TimeoutError(name)
        self.active = True
        try:
            yield limit
            if self.clock() >= limit:
                raise TimeoutError(name)
        except BaseException:
            self.first_fault = name
            raise
        else:
            self.index += 1
        finally:
            self.active = False


class CumulativePhaseBudget:
    """Charge active phase time across re-entry; never reset an exhausted phase."""
    def __init__(self, started, seconds, *, clock=time.monotonic, allocations=None):
        if not math.isfinite(started) or not math.isfinite(seconds) or seconds <= 0:
            raise ValueError("invalid phase budget")
        if allocations is None:
            allocations = dict.fromkeys(PHASES, seconds)
        if (type(allocations) is not dict or set(allocations) != set(PHASES) or
                any(type(value) not in (int, float) or not math.isfinite(value) or value <= 0
                    for value in allocations.values()) or sum(allocations.values()) != len(PHASES) * seconds):
            raise ValueError("phase allocations must preserve the exact global ceiling")
        self.clock = clock
        self.seconds = seconds
        self.allocations = dict(allocations)
        self.deadline = started + len(PHASES) * seconds
        self.spent = dict.fromkeys(PHASES, 0.)
        self.active = None
        self.first_fault = None

    @contextmanager
    def phase(self, name):
        if self.first_fault is not None:
            raise TimeoutError(self.first_fault)
        if self.active is not None or name not in self.spent:
            raise RuntimeError("invalid phase admission")
        now = self.clock()
        limit = min(self.deadline, now + self.allocations[name] - self.spent[name])
        if now >= limit:
            self.first_fault = name
            raise TimeoutError(name)
        self.active = name
        try:
            yield limit
            if self.clock() >= limit:
                raise TimeoutError(name)
        except BaseException:
            self.first_fault = name
            raise
        finally:
            self.spent[name] += self.clock() - now
            self.active = None


@contextmanager
def window(budget, name, stock_deadline, observer, host, progress):
    if budget is None:
        yield stock_deadline
        return
    previous = host._command_deadline
    try:
        with progress.span(observer, name):
            with budget.phase(name) as deadline:
                host._command_deadline = deadline
                yield deadline
    finally:
        host._command_deadline = previous


def lane_mode(role, args):
    """Only explicit new workflow lanes use the candidate budget contract."""
    import json
    import os
    mode = os.environ.get("NW55_LANE_MODE")
    plan = json.loads(os.environ["PLAN"])
    if (mode not in ("integration", "diagnostic") or
            plan["revision"] != args.revision or
            plan["jobs"].get("windows-native-" + role) is not True or
            not os.environ.get("NW55_READER_DIGEST") or
            not args.native_phase_progress):
        raise ValueError("phase budgets require the selected parallel lane and verified reader")
    return mode
