"""Bounded diagnostic-only start004 phase windows; no production budget policy."""

from contextlib import contextmanager
import math
import time

PHASES = ("measurement-prepare", "measurement-verify", "measurement-capture")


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
