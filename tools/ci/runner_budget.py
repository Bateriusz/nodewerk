"""One source of runner CPU slots for hosted builds and nested workers."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import sys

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
