"""One source of runner CPU slots for hosted builds and nested workers."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import sys
import time
from concurrent.futures import FIRST_EXCEPTION, ThreadPoolExecutor, wait
from queue import Queue
from threading import Event

try:
    from . import portable_cpu
except ImportError:
    import portable_cpu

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


def run_independent(tasks, *, max_workers=None, total=None):
    """Schedule disjoint build owners with positive, non-overlapping CPU budgets.

    Each (label, callable) receives its child slot count. The callable must
    use private mutable state and pass child_environment(slots) to subprocesses
    (or an equivalent scoped explicit budget). No global environment changes.
    Drain active work before releasing directories, including on failure.
    """
    tasks = tuple(tasks)
    if not tasks:
        raise ValueError("independent build batch is empty")
    if len({name for name, _ in tasks}) != len(tasks):
        raise ValueError("duplicate independent build owner")
    limit = len(tasks) if max_workers is None else max_workers
    if type(limit) is not int or limit < 1:
        raise ValueError("invalid independent build worker limit")
    total = hosted_build_slots() if total is None else total
    budgets = partition_slots(total, min(limit, len(tasks)))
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
