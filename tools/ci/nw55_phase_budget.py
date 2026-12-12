"""Finite phase budgets for the NW-55 parallel candidate (limits pending adoption)."""

from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
import math
import time

PHASES = ("measurement-prepare", "measurement-verify", "measurement-capture")
CHANNELS15_PHASE_SECONDS = dict(zip(PHASES, (540, 180, 360)))
_ACTIVE_LIMIT = ContextVar("nw55_active_limit", default=None)


@dataclass(frozen=True)
class SelectedLimit:
    owner: str
    seconds: float
    phase: str | None
    phase_remaining_seconds: float | None


@dataclass(frozen=True)
class PhaseLimit:
    phase: str
    phase_cutoff: float
    global_cutoff: float

    @property
    def deadline(self):
        return min(self.phase_cutoff, self.global_cutoff)

    @property
    def owner(self):
        # The parent wins an exact tie, including ties with a local command cap.
        return "global-work" if self.global_cutoff <= self.phase_cutoff else "phase-work"

    def select(self, local, now):
        left = self.deadline - now
        return SelectedLimit(self.owner if left <= local else "subprocess-local",
                             max(0., min(local, left)), self.phase,
                             max(0., self.phase_cutoff - now))


class BudgetExpired(TimeoutError):
    """A directly observed monotonic cutoff, not inferred subprocess causality."""

    def __init__(self, selection, *, before_start=False):
        self.selection = selection
        self.before_start = before_start
        super().__init__(selection.phase if selection.owner == "phase-work" else selection.owner)


def command_limit(local, deadline, now):
    """Observe the actual selection made under the currently admitted phase.

    The legacy caller's numeric limit is unchanged. An unrelated deadline
    must never be attributed to this phase just because a phase is active.
    """
    active = _ACTIVE_LIMIT.get()
    if active is None or active.deadline != deadline:
        return None
    return active.select(local, now)


def require_command_time(selection):
    if selection.seconds <= 0 and selection.owner in ("phase-work", "global-work"):
        raise BudgetExpired(selection, before_start=True)


class _Budget:
    def __init__(self, started, seconds, *, clock, allocations):
        if not math.isfinite(started) or not math.isfinite(seconds) or seconds <= 0:
            raise ValueError("invalid phase budget")
        if (type(allocations) is not dict or set(allocations) != set(PHASES) or
                any(type(value) not in (int, float) or not math.isfinite(value) or value <= 0
                    for value in allocations.values()) or sum(allocations.values()) != len(PHASES) * seconds):
            raise ValueError("phase allocations must preserve the exact global ceiling")
        self.clock = clock
        self.started = started
        self.seconds = seconds
        self.allocations = dict(allocations)
        self.deadline = started + len(PHASES) * seconds
        self.spent = dict.fromkeys(PHASES, 0.)
        self.active = None
        self.first_fault = None
        self.first_fault_owner = None
        self.finished = set()
        self.completed = False

    def _latch(self, error, phase):
        if self.first_fault is None:
            self.first_fault = str(error) if isinstance(error, BudgetExpired) else phase
            self.first_fault_owner = error.selection.owner if isinstance(error, BudgetExpired) else "unknown"

    def _ready(self):
        if self.first_fault is not None:
            raise TimeoutError(self.first_fault)
        if self.active is not None or self.completed:
            raise RuntimeError("invalid phase admission")

    @contextmanager
    def _phase(self, name):
        self._ready()
        now = self.clock()
        limit = PhaseLimit(name, now + self.allocations[name] - self.spent[name], self.deadline)
        selection = limit.select(math.inf, now)
        if now >= limit.deadline:
            error = BudgetExpired(selection, before_start=True)
            self._latch(error, name)
            raise error
        self.active = name
        token = _ACTIVE_LIMIT.set(limit)
        ended = None
        try:
            yield limit.deadline
            ended = self.clock()
            if ended >= limit.deadline:
                raise BudgetExpired(limit.select(math.inf, ended))
        except BaseException as error:
            self._latch(error, name)
            raise
        else:
            self.finished.add(name)
        finally:
            _ACTIVE_LIMIT.reset(token)
            self.spent[name] += (self.clock() if ended is None else ended) - now
            self.active = None

    def complete(self):
        """Exclusive final work boundary; receipt uses this same clock sample."""
        self._ready()
        if self.finished != set(PHASES):
            error = RuntimeError("incomplete phase inventory")
            self._latch(error, "final work completion")
            raise error
        now = self.clock()
        if now >= self.deadline:
            error = BudgetExpired(SelectedLimit("global-work", 0., None, None))
            self._latch(error, "final work completion")
            raise error
        elapsed = now - self.started
        if not (math.isfinite(elapsed) and elapsed >= 0 and
                all(math.isfinite(self.spent[k]) and 0 <= self.spent[k] < cap
                    for k, cap in self.allocations.items()) and math.fsum(self.spent.values()) <= elapsed + 1e-6):
            error = ValueError("inconsistent completed phase timing")
            self._latch(error, "final work completion")
            raise error
        self.completed = True
        return dict(elapsed_work_seconds=elapsed, phase_elapsed_seconds=dict(self.spent))


class PhaseBudget(_Budget):
    """Ordered one-shot phases."""

    def __init__(self, started, seconds, *, clock=time.monotonic):
        super().__init__(started, seconds, clock=clock, allocations=dict.fromkeys(PHASES, seconds))
        self.index = 0

    @contextmanager
    def phase(self, name):
        self._ready()
        if self.index >= len(PHASES) or name != PHASES[self.index]:
            raise RuntimeError("invalid diagnostic phase order")
        with self._phase(name) as deadline:
            yield deadline
        self.index += 1


class CumulativePhaseBudget(_Budget):
    """Charge active phase time across re-entry; never reset an exhausted phase."""

    def __init__(self, started, seconds, *, clock=time.monotonic, allocations=None):
        super().__init__(started, seconds, clock=clock,
                         allocations=dict.fromkeys(PHASES, seconds) if allocations is None else allocations)

    @contextmanager
    def phase(self, name):
        self._ready()
        if name not in self.allocations:
            raise RuntimeError("invalid phase admission")
        with self._phase(name) as deadline:
            yield deadline


def publish_candidate_receipt(budget, receipt, cleanup_seconds, writer):
    """Publication is outside work, but cannot spend beyond its own envelope.

    A late return from the write must not produce exit 0. A blocked write
    remains subject to outer process containment. Preserve a prior failure.
    """
    cutoff = budget.deadline + cleanup_seconds

    def reject_late():
        receipt.update(status="stopped", phase="receipt publication",
                       reason="witness publication envelope exhausted", failure_type="TimeoutError")

    now = budget.clock()
    receipt["elapsed_seconds"] = now - budget.started
    if receipt["status"] == "passed" and (not budget.completed or not math.isfinite(now) or
            not budget.started + receipt["elapsed_work_seconds"] <= now < cutoff):
        reject_late()
    writer()
    after = budget.clock()
    if receipt["status"] == "passed" and (not math.isfinite(after) or not now <= after < cutoff):
        receipt["elapsed_seconds"] = after - budget.started
        reject_late()
        writer()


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
