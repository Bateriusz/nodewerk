"""Bound trusted Linux verifier commands and retire their private process groups.

No shell or thread pool. Verifier tools must inherit the worker group; this
is a process lifetime boundary, not a sandbox for hostile executables.
"""
from __future__ import annotations

from collections import deque
from contextlib import contextmanager
import ctypes
from dataclasses import dataclass
import math
import os
from pathlib import Path
import signal
import subprocess
import sys
import time


@dataclass(frozen=True)
class Command:
    name: str
    argv: list
    cwd: Path
    env: dict
    work: float
    finish: object = None
    deadline: float | None = None


@contextmanager
def _subreaper():
    # Reap orphaned descendants in our groups even if the runner's init
    # does not reap promptly. Called by the single-threaded controller.
    if sys.platform != "linux":
        raise RuntimeError("Linux process ownership requires Linux")
    libc = ctypes.CDLL(None, use_errno=True)
    old = ctypes.c_int()
    if libc.prctl(37, ctypes.byref(old), 0, 0, 0) != 0:
        raise OSError(ctypes.get_errno(), "PR_GET_CHILD_SUBREAPER")
    if libc.prctl(36, 1, 0, 0, 0) != 0:
        raise OSError(ctypes.get_errno(), "PR_SET_CHILD_SUBREAPER")
    try:
        yield
    finally:
        if libc.prctl(36, old.value, 0, 0, 0) != 0:
            raise OSError(ctypes.get_errno(), "restore child subreaper")


def _empty(process):
    if process.poll() is None:
        return False
    # poll() has reaped the leader. Any remaining children in this group
    # are adopted descendants, never another profile's leader.
    while True:
        try:
            pid, _ = os.waitpid(-process.pid, os.WNOHANG)
            if pid == 0:
                break
        except ChildProcessError:
            break
    try:
        os.killpg(process.pid, 0)
    except ProcessLookupError:
        return True
    return False


class LinuxOwner:
    """One absolute phase deadline, per-command caps and fault-relative cleanup."""
    def __init__(self, work, cleanup, *, hard_end=None):
        if not all(math.isfinite(x) and x > 0 for x in (work, cleanup)):
            raise ValueError("invalid Linux verification containment window")
        start = time.monotonic()
        self.work_end = start + work
        self.cleanup = cleanup
        self.hard_end = self.work_end + cleanup
        if hard_end is not None:
            if not math.isfinite(hard_end) or hard_end - cleanup <= start:
                raise ValueError("expired or invalid absolute Linux verification cutoff")
            self.work_end = min(self.work_end, hard_end - cleanup)
            self.hard_end = min(self.hard_end, hard_end)

    def run(self, commands, *, workers, check=None):
        commands = tuple(commands)
        if (not commands or type(workers) is not int or workers < 1
                or len({c.name for c in commands}) != len(commands)
                or any(not math.isfinite(c.work) or c.work <= 0
                       or (c.deadline is not None and not math.isfinite(c.deadline)) for c in commands)):
            raise ValueError("invalid owned Linux command batch")
        pending = deque(enumerate(commands))
        active = {}
        values = [None] * len(commands)
        with _subreaper():
            try:
                while pending or active:
                    # Observe all active results before releasing a queued arm.
                    for index, (cmd, process, cutoff, began) in list(active.items()):
                        code = process.poll()
                        if code is not None and code != 0:
                            raise RuntimeError(f"{cmd.name}: command exited {code}")
                        if time.monotonic() >= cutoff:
                            raise RuntimeError(f"{cmd.name}: work deadline exceeded")
                        if code == 0:
                            if not _empty(process):
                                raise RuntimeError(f"{cmd.name}: descendants remain after exit")
                            del active[index]
                            value = cmd.finish() if cmd.finish else None
                            if time.monotonic() >= cutoff:
                                raise RuntimeError(f"{cmd.name}: work deadline exceeded during result verification")
                            values[index] = value
                            print(f"RETIRED CI {cmd.name} exit=0 elapsed={time.monotonic()-began:.3f}s", flush=True)
                    if check is not None:
                        check()
                    if time.monotonic() >= self.work_end:
                        raise RuntimeError("Linux verification phase deadline exceeded")
                    while pending and len(active) < workers:
                        if time.monotonic() >= self.work_end:
                            raise RuntimeError("Linux verification deadline before admission")
                        if check is not None:
                            check()
                        index, cmd = pending.popleft()
                        began = time.monotonic()
                        cutoff = min(self.work_end, began + cmd.work)
                        if cmd.deadline is not None:
                            cutoff = min(cutoff, cmd.deadline)
                        if began >= cutoff:
                            raise RuntimeError(f"{cmd.name}: work deadline before admission")
                        print(f"START CI {cmd.name} work={cutoff-began:.3f}s", flush=True)
                        process = subprocess.Popen(cmd.argv, cwd=cmd.cwd, env=cmd.env,
                                                   stdin=subprocess.DEVNULL, start_new_session=True)
                        active[index] = (cmd, process, cutoff, began)
                    if active:
                        time.sleep(min(0.025, max(0, self.work_end-time.monotonic())))
            except BaseException as first:
                # The first causal exception is retained even if retirement
                # encounters secondary failures. Do not start pending work.
                deadline = min(self.hard_end, time.monotonic() + self.cleanup)
                print(f"FAIL CI Linux owner: {first}", flush=True)
                faults = []
                for cmd, process, _, _ in active.values():
                    try:
                        os.killpg(process.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                    except OSError as exc:
                        faults.append(f"{cmd.name}: {exc}")
                while active:
                    for index, (cmd, process, _, _) in list(active.items()):
                        try:
                            if _empty(process):
                                del active[index]
                                print(f"RETIRED CI {cmd.name} after fault", flush=True)
                        except OSError as exc:
                            faults.append(f"{cmd.name}: {exc}")
                    if not active or time.monotonic() >= deadline:
                        break
                    time.sleep(min(0.025, max(0, deadline-time.monotonic())))
                if active:
                    faults.append("unconfirmed retirement: " + ", ".join(
                        cmd.name for cmd, *_ in active.values()))
                if faults:
                    first.add_note("Linux retirement faults: " + "; ".join(dict.fromkeys(faults)))
                raise
        return values
