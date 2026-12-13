"""One source of runner CPU slots for hosted builds and nested workers."""
from __future__ import annotations

import argparse
import json
import math
import os
from pathlib import Path
import re
import sys
import time
from concurrent.futures import FIRST_EXCEPTION, ThreadPoolExecutor, wait
from dataclasses import dataclass
from queue import Queue
from threading import Event

# CI entrypoints also run as direct scripts (tools/ci/foo.py). Ensure their
# lazy package imports resolve in a fresh interpreter, without PYTHONPATH
# inherited from pytest or an unrelated working-directory setup.
if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from ci import bounded_build, portable_cpu

ENV = "NW_CI_CPU_SLOTS"


def build_slots(*, local_default=2):
    """Use the declared child/runner budget, otherwise detect on hosted CI.

    Local helpers retain their prior default. The hosted environment is
    established by the runner itself, and each xdist worker replaces it
    with its own single slot before any subprocess is launched.
    """
    raw = os.environ.get(ENV)
    if raw is not None:
        if not re.fullmatch(r"[1-9][0-9]*", raw):
            raise ValueError("invalid runner build CPU budget")
        return int(raw)
    if os.environ.get("GITHUB_ACTIONS") == "true":
        return allocation()["workers"]
    return local_default


def partition_slots(total, tasks):
    """Balanced positive per-child allocations; never exceed the parent."""
    if type(total) is not int or total < 1 or type(tasks) is not int or tasks < 1:
        raise ValueError("invalid CPU partition")
    count = min(total, tasks)
    each, remainder = divmod(total, count)
    return tuple(each + (i < remainder) for i in range(count))


def memory_limited_slots(cpu_slots, total_bytes, available_bytes):
    """Same conservative memory envelope as ordinary native export workers."""
    if type(cpu_slots) is not int or cpu_slots < 1:
        raise ValueError("invalid CPU budget")
    gib = 1024**3
    return max(1,min(cpu_slots,2*(total_bytes or 0)//(7*gib),(available_bytes or 0)//(2*gib)))


def hosted_build_slots():
    """Limit new concurrent Windows compile pools to measured available RAM."""
    slots=build_slots()
    if sys.platform!="win32":
        return slots
    from ci.native_budget import host_sample
    host=host_sample()
    effective=memory_limited_slots(slots,host.ram_total_bytes,host.ram_available_bytes)
    print(f"CI concurrent build allocation: CPU={slots} slots={effective} "
          f"RAM_total={host.ram_total_bytes} RAM_available={host.ram_available_bytes}",flush=True)
    return effective


def linux_available_memory(*, read=lambda path: Path(path).read_text(encoding="utf-8")):
    """Conservative available RAM on Linux, including visible v2 ancestor caps.

    An unobservable hierarchy does not authorize multiple heavy verifier
    workers. CPU-only workloads use the separate portable CPU allocator.
    """
    try:
        info = read("/proc/meminfo")
        match = re.search(r"(?m)^MemAvailable:\s*([0-9]+)\s+kB$", info)
        if not match:
            return 0
        available = int(match[1]) * 1024
        membership = read("/proc/self/cgroup")
        if any("memory" in line.split(":", 2)[1].split(",")
               for line in membership.splitlines()):
            return 0  # v1 memory hierarchy not measured by this v2 policy
        current = portable_cpu._memberships(membership).get("v2")
        if current is None:
            return 0
        mounts = {prefix for mode, base, prefix in portable_cpu._mounts(read("/proc/self/mountinfo"))
                  if mode == "v2" and str(base) == "/"}
        if len(mounts) != 1:
            return 0
        mount, = mounts
        for rel in (current, *current.parents):
            path = Path(str(mount / rel.relative_to("/")))
            try:
                maximum = read(path / "memory.max").strip()
            except FileNotFoundError:
                if str(rel) == "/":
                    continue  # root has no memory.max limit
                if ("memory" not in read(path / "cgroup.controllers").split()
                        and "memory" not in read(path.parent / "cgroup.subtree_control").split()):
                    continue
                return 0
            if maximum != "max":
                limit = int(maximum)
                used = int(read(path / "memory.current").strip())
                if limit < 0 or used < 0:
                    return 0
                available = min(available, max(0, limit - used))
        return available
    except (OSError, ValueError, IndexError):
        return 0


def production_verifier_workers(cpu_slots, available_bytes, profiles):
    """One private Python verifier + at most one 4-GiB replay tool per worker."""
    if type(cpu_slots) is not int or cpu_slots < 1 or type(profiles) is not int or profiles < 1:
        raise ValueError("invalid production verifier allocation")
    gib = 1024**3
    return max(1, min(cpu_slots, profiles, (max(0, available_bytes) - 2*gib) // (5*gib)))


def _pool_budget(tasks, max_workers, total):
    if not tasks:
        raise ValueError("independent build batch is empty")
    if len({task[0] for task in tasks}) != len(tasks):
        raise ValueError("duplicate independent build owner")
    limit = len(tasks) if max_workers is None else max_workers
    if type(limit) is not int or limit < 1:
        raise ValueError("invalid independent build worker limit")
    total = hosted_build_slots() if total is None else total
    return total, partition_slots(total, min(limit, len(tasks)))


def run_independent(tasks, *, max_workers=None, total=None):
    """Schedule disjoint build owners with positive, non-overlapping CPU budgets.

    Each (label, callable) receives its child slot count. The callable must
    use private mutable state and pass child_environment(slots) to subprocesses
    (or an equivalent scoped explicit budget). No global environment changes.
    Drain active work before releasing directories, including on failure.
    """
    tasks = tuple(tasks)
    total, budgets = _pool_budget(tasks, max_workers, total)
    available = Queue()
    for slots in budgets:
        available.put(slots)
    stop = Event()

    def invoke(task):
        name, action = task
        if stop.is_set():
            return None
        slots = available.get()
        began = time.monotonic()
        print(f"START CI build {name} slots={slots}", flush=True)
        try:
            result = action(slots)
        except BaseException:
            stop.set()
            print(f"FAIL CI build {name} elapsed={time.monotonic()-began:.3f}s", flush=True)
            raise
        else:
            print(f"END CI build {name} elapsed={time.monotonic()-began:.3f}s", flush=True)
            return result
        finally:
            available.put(slots)

    print(f"CI independent build allocation: total={total} workers={len(budgets)} budgets={budgets}", flush=True)
    with ThreadPoolExecutor(max_workers=len(budgets), thread_name_prefix="ci-build") as pool:
        futures = [pool.submit(invoke, task) for task in tasks]
        try:
            done, _ = wait(futures, return_when=FIRST_EXCEPTION)
            for future in futures:
                if future in done:
                    future.result()
            return [future.result() for future in futures]
        finally:
            stop.set()
            for future in futures:
                future.cancel()


class BoundedCommandFailure(RuntimeError):
    def __init__(self, result):
        self.result = result
        cause = result.primary.detail if result.primary is not None else result.status
        secondary = "; ".join(result.cleanup_faults)
        super().__init__(cause + (f"; secondary cleanup: {secondary}" if secondary else ""))


class OwnedBuilds:
    """Explicit absolute owner envelope and per-phase cutoffs; no defaults."""

    def __init__(self, owner_work, configure_work, build_work, cleanup, *, clock=time.monotonic,
                 hard_end=None):
        values = (owner_work, configure_work, build_work, cleanup)
        if not all(math.isfinite(seconds) and seconds > 0 for seconds in values):
            raise ValueError("invalid explicit owned build bounds")
        self.clock = clock
        start = clock()
        self.work_end = start + owner_work
        self.hard_end = self.work_end + cleanup
        if hard_end is not None:
            if not math.isfinite(hard_end) or hard_end - cleanup <= start:
                raise ValueError("expired or invalid absolute owned build cutoff")
            self.work_end = min(self.work_end, hard_end - cleanup)
            self.hard_end = min(self.hard_end, hard_end)
        self.configure_work, self.build_work, self.cleanup = configure_work, build_work, cleanup
        if not math.isfinite(self.hard_end) or self.hard_end <= self.work_end:
            raise ValueError("unrepresentable absolute owned build bounds")

    def family(self):
        return bounded_build.BuildFamily(clock=self.clock)

    def call(self, name, family, args, *, cwd, env, phase, emit=None, emit_stderr=None, timeout=None):
        if phase not in {"source", "configure", "build"}:
            raise ValueError("unknown owned build phase")
        cap = min(self.configure_work, 30) if phase == "source" else (
            self.configure_work if phase == "configure" else self.build_work)
        if timeout is not None:
            if not math.isfinite(timeout) or timeout <= 0:
                raise ValueError("invalid owned command timeout")
            cap = min(cap, timeout)
        start = self.clock()
        end = min(start + cap, self.work_end)
        window = bounded_build.Window(end, end + self.cleanup, self.hard_end, self.cleanup)
        options = {} if emit is None else {"emit": emit}
        if emit_stderr is not None:
            options["emit_stderr"] = emit_stderr
        print(f"START CI {name} work={max(0.0, end - start):.3f}s cleanup={self.cleanup:.3f}s", flush=True)
        try:
            result = bounded_build.run_command(name, args, cwd=cwd, env=env, family=family,
                                               window=window, **options)
            if result.status != "succeeded" or not result.safe_to_release:
                raise BoundedCommandFailure(result)
        except Exception as exc:
            family.fail(name, "owner-command", str(exc))
            print(f"FAIL CI {name} elapsed={self.clock() - start:.3f}s", flush=True)
            raise
        print(f"RETIRED CI {name} exit={result.returncode} elapsed={self.clock() - start:.3f}s", flush=True)
        return result


@dataclass(frozen=True)
class Arm:
    name: str
    family: str
    status: str
    value: object = None
    fault: bounded_build.Fault | None = None
    error: Exception | None = None


@dataclass(frozen=True)
class OwnedReport:
    arms: tuple[Arm, ...]

    def require_success(self):
        failed = [arm for arm in self.arms if arm.status != "succeeded"]
        if failed:
            causal = min((arm.fault for arm in failed if arm.fault is not None),
                         key=lambda item: item.observed_at, default=None)
            target = next((arm for arm in failed if arm.fault is causal and arm.status == "failed"),
                          failed[0])
            detail = target.error or (causal.detail if causal is not None else target.status)
            raise RuntimeError(f"owned build batch failed: {detail}") from target.error
        return [arm.value for arm in self.arms]


def run_independent_owned(tasks, *, owner, max_workers=None, total=None):
    """Use the ordinary slot allocator; separately latch each named family.

    Entries are (unique arm name, family name, action(slots, cancel_domain)).
    The action performs only bounded commands and short local bookkeeping;
    it raises on failed/unconfirmed work. No success is inferred from a
    cancelled peer. Healthy independent family results remain inspectable.
    """
    tasks = tuple(tasks)
    total, budgets = _pool_budget(tasks, max_workers, total)
    available = Queue()
    for slots in budgets:
        available.put(slots)
    families = {label: owner.family() for label in dict.fromkeys(task[1] for task in tasks)}

    def invoke(task):
        name, label, action = task
        family = families[label]
        cause = family.first_fault
        if cause is not None:
            return Arm(name, label, "not-started", fault=cause)
        if owner.clock() >= owner.work_end:
            family.fail(name, "batch-deadline", "owner work deadline before arm admission")
            return Arm(name, label, "not-started", fault=family.first_fault)
        slots = available.get()
        began = owner.clock()
        print(f"START CI build {name} slots={slots}", flush=True)
        try:
            value = action(slots, family)
            cause = family.first_fault
            if cause is None and owner.clock() >= owner.work_end:
                family.fail(name, "batch-deadline", "owner work deadline before arm completion")
                cause = family.first_fault
            if cause is not None:
                own = cause.command == name or cause.command.startswith(name + "/")
                print(f"{'FAIL' if own else 'CANCEL'} CI build {name} elapsed={owner.clock() - began:.3f}s", flush=True)
                return Arm(name, label, "failed" if own else "cancelled", value=value, fault=cause)
            print(f"END CI build {name} elapsed={owner.clock() - began:.3f}s", flush=True)
            return Arm(name, label, "succeeded", value=value)
        except BaseException as exc:
            family.fail(name, "arm", str(exc))
            cause = family.first_fault
            own = cause.command == name or cause.command.startswith(name + "/")
            outcome = "failed" if own else "cancelled"
            print(f"{'FAIL' if own else 'CANCEL'} CI build {name} elapsed={owner.clock() - began:.3f}s", flush=True)
            if not isinstance(exc, Exception):
                raise
            return Arm(name, label, outcome, fault=cause, error=exc)
        finally:
            available.put(slots)

    print(f"CI owned build allocation: total={total} workers={len(budgets)} budgets={budgets}", flush=True)
    with ThreadPoolExecutor(max_workers=len(budgets), thread_name_prefix="ci-owned-build") as pool:
        return OwnedReport(tuple(pool.map(invoke, tasks)))


def child_environment(slots):
    if type(slots) is not int or slots < 1:
        raise ValueError("invalid child CPU budget")
    env = os.environ.copy()
    for name in (ENV, "CMAKE_BUILD_PARALLEL_LEVEL", "CTEST_PARALLEL_LEVEL"):
        env[name] = str(slots)
    return env


def allocation():
    record = portable_cpu.capacity()
    portable_cpu.validate_record(record, platform="windows" if sys.platform == "win32" else "linux")
    return record


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--github-env", action="store_true")
    args = parser.parse_args()
    record = allocation()
    slots = record["workers"]
    print("CI allocated CPUs: " + json.dumps(record, sort_keys=True), flush=True)
    print(f"CI build budget: CMake/Ninja={slots}; nested pytest child=1", flush=True)
    if args.github_env:
        with Path(os.environ["GITHUB_ENV"]).open("a", encoding="utf-8") as stream:
            for name in (ENV, "CMAKE_BUILD_PARALLEL_LEVEL", "CTEST_PARALLEL_LEVEL"):
                stream.write(f"{name}={slots}\n")


if __name__ == "__main__":
    main()
