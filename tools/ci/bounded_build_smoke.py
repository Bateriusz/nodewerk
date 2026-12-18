"""Explicit NW-56 Windows containment control. No builds, workflow or activation."""
from __future__ import annotations

import argparse
from dataclasses import dataclass
import json
import os
from pathlib import Path
import platform
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import time

try:
    from . import bounded_build, runner_budget
except ImportError:
    import bounded_build
    import runner_budget


ROOT = Path(__file__).resolve().parents[2]
SHA = re.compile(r"[0-9a-f]{40}")
POSITIVE = re.compile(r"[1-9][0-9]*")
NORMAL_LINE = b"NW56_SMOKE_LIVE_NORMAL"
CONTROL_WORK = 75.0
CONTROL_CLEANUP = 10.0
CONTROL_FILES = ("tools/ci/bounded_build_smoke.py", "tools/ci/bounded_build.py", "tools/ci/runner_budget.py")

# Every child is an isolated invocation of this interpreter, not a configurable
# command, compiler, or network operation. All paths refer to fresh scratch.
_GRANDCHILD = """import pathlib, sys, time
mode, root = sys.argv[1:]
root = pathlib.Path(root)
(root / (mode + "-ready")).touch()
if mode == "normal":
    print("NW56_SMOKE_LIVE_NORMAL", flush=True)
    until = time.monotonic() + 15
    while time.monotonic() < until:
        if (root / "normal-release").is_file():
            raise SystemExit(0)
        time.sleep(.025)
    raise SystemExit(12)
time.sleep(65)
raise SystemExit(13)
"""
_SPAWN = """import subprocess, sys
grandchild, mode, root = sys.argv[1:]
code = subprocess.run([sys.executable, "-I", "-S", "-c", grandchild, mode, root],
                      stdin=subprocess.DEVNULL, timeout=72).returncode
raise SystemExit(code)
"""
_FAIL = """import pathlib, sys, time
marker = pathlib.Path(sys.argv[1])
until = time.monotonic() + 15
while time.monotonic() < until:
    if marker.is_file():
        raise SystemExit(7)
    time.sleep(.025)
raise SystemExit(12)
"""
_MARK = """import pathlib, sys
pathlib.Path(sys.argv[1]).touch()
"""


def need(condition, reason):
    if not condition:
        raise ValueError(reason)


def _git(root, *args):
    return subprocess.run(["git", *args], cwd=root, check=True, capture_output=True,
                          text=True, timeout=15).stdout.strip()


def identity(root, expected, env):
    need(SHA.fullmatch(expected) is not None, "pass the exact full source SHA")
    source = _git(root, "rev-parse", "HEAD")
    tree = _git(root, "rev-parse", "HEAD^{tree}")
    need(source == expected and SHA.fullmatch(tree) is not None and
         not _git(root, "status", "--porcelain", "--untracked-files=no"),
         "foreign or modified tracked smoke checkout")
    need(set(_git(root, "ls-files", "--error-unmatch", "--", *CONTROL_FILES).splitlines()) == set(CONTROL_FILES),
         "smoke implementation and its backend must be tracked at the expected source")
    record = {"source": source, "tree": tree, "host_scope": "local-windows-control"}
    if env.get("GITHUB_ACTIONS") == "true":
        context = json.loads(env.get("NW_CI_CONTEXT", "{}"))
        ref = env.get("GITHUB_REF", "")
        repo = env.get("GITHUB_REPOSITORY")
        run, attempt = env.get("GITHUB_RUN_ID", ""), env.get("GITHUB_RUN_ATTEMPT", "")
        pr = str(context.get("pr_number", "")) if isinstance(context, dict) else ""
        need(isinstance(context, dict) and context.get("role") == "focused-tests" and
             env.get("GITHUB_EVENT_NAME") == "workflow_dispatch" and
             env.get("GITHUB_SHA") == source == context.get("source_sha") == context.get("head_sha") and
             ref.startswith("refs/heads/") and context.get("source_ref") == ref and
             repo == "Bateriusz/nodewerk" and repo == context.get("repository") and
             POSITIVE.fullmatch(run) is not None and run == context.get("run_id") and
             POSITIVE.fullmatch(attempt) is not None and attempt == context.get("run_attempt") and
             POSITIVE.fullmatch(pr) is not None and SHA.fullmatch(str(context.get("base_sha", ""))) is not None,
             "Windows smoke requires the matching authorized PR Focused Tests attempt")
        record.update(host_scope="hosted-windows-focused-control", repository=repo,
                      pr_number=int(pr), ref=ref, run_id=run, run_attempt=attempt)
    return record


def scratch_parent(root, requested, env):
    parent = Path(requested).absolute()
    need(parent.resolve(strict=True) == parent and parent.is_dir() and
         not parent.is_relative_to(root.resolve()),
         "smoke scratch must be an ordinary temporary directory outside the checkout")
    if env.get("GITHUB_ACTIONS") == "true":
        runner_temp = env.get("RUNNER_TEMP")
        need(bool(runner_temp) and parent.is_relative_to(Path(runner_temp).resolve(strict=True)),
             "hosted smoke scratch must stay under RUNNER_TEMP")
    else:
        need(parent.is_relative_to(Path(tempfile.gettempdir()).resolve(strict=True)),
             "local smoke scratch must stay under the OS temporary directory")
    return parent


@dataclass
class Observation:
    live_count: int | None = None
    live_at: float | None = None
    active_before_terminate: int | None = None
    zero_at: float | None = None
    close_at: float | None = None
    returned_at: float | None = None
    work_end: float | None = None
    hard_end: float | None = None
    result: bounded_build.Result | None = None


class ObservedJob(bounded_build._WindowsJob):
    """Observe the actual Job APIs in the production command lifetime."""

    def __init__(self, observation):
        self.observation = observation
        super().__init__()

    def active(self):
        count = super().active()
        if count == 0 and self.observation.zero_at is None:
            self.observation.zero_at = time.monotonic()
        return count

    def terminate(self):
        try:
            self.observation.active_before_terminate = super().active()
        finally:
            # Failed telemetry must not suppress actual containment.
            super().terminate()

    def close(self):
        super().close()
        self.observation.close_at = time.monotonic()


def _argv(code, *strings):
    return [sys.executable, "-I", "-S", "-c", code, *map(os.fspath, strings)]


def _exercise(scratch):
    observed = {}
    launched = []

    def case(name, argv, owner, family, slots, *, live=False):
        launched.append(name)
        state = observed[name] = Observation()
        job = None
        pending = b""

        def create_job():
            nonlocal job
            job = ObservedJob(state)
            return job

        def emit(chunk):
            nonlocal pending
            if not live or state.live_at is not None:
                return
            pending += chunk
            need(len(pending) <= 8192, "unexpected normal-control output inventory")
            if NORMAL_LINE in pending.splitlines(keepends=False) and pending.endswith(b"\n"):
                need((scratch / "normal-ready").is_file() and
                     not (scratch / "normal-release").exists(), "unexpected normal live marker order")
                state.live_count = job.active()
                state.live_at = time.monotonic()
                need(state.live_count >= 3, "live line needs the active bootstrap, child and grandchild")
                print(NORMAL_LINE.decode("ascii"), flush=True)
                # The grandchild can exit only after its line reached this sink.
                (scratch / "normal-release").touch(exist_ok=False)

        state.work_end = min(owner.work_end, time.monotonic() + CONTROL_WORK)
        window = bounded_build.Window(state.work_end, state.work_end + CONTROL_CLEANUP,
                                      owner.hard_end, CONTROL_CLEANUP)
        state.hard_end = window.effective_hard_end
        result = bounded_build._run(name, argv, scratch, runner_budget.child_environment(slots),
                                    family, window, emit, job_factory=create_job,
                                    child_factory=bounded_build._WindowsChild)
        state.returned_at = time.monotonic()
        state.result = result
        if result.status != "succeeded" or not result.safe_to_release:
            raise runner_budget.BoundedCommandFailure(result)
        return result

    normal = runner_budget.OwnedBuilds(90, CONTROL_WORK, CONTROL_WORK, CONTROL_CLEANUP)
    case("normal", _argv(_SPAWN, _GRANDCHILD, "normal", scratch), normal, normal.family(), 1, live=True)
    sibling = runner_budget.OwnedBuilds(90, CONTROL_WORK, CONTROL_WORK, CONTROL_CLEANUP)
    tasks = (
        ("stalled", "dependent", lambda slots, family:
         case("stalled", _argv(_SPAWN, _GRANDCHILD, "stall", scratch), sibling, family, slots)),
        ("first-failure", "dependent", lambda slots, family:
         case("first-failure", _argv(_FAIL, scratch / "stall-ready"), sibling, family, slots)),
        ("queued", "dependent", lambda slots, family:
         case("queued", _argv(_MARK, scratch / "queued-ran"), sibling, family, slots)),
        ("independent", "peer", lambda slots, family:
         case("independent", _argv(_MARK, scratch / "independent-ran"), sibling, family, slots)),
    )
    report = runner_budget.run_independent_owned(tasks, owner=sibling, max_workers=2, total=2)
    return _validate(observed, report, launched, scratch)


def _validate(observed, report, launched, scratch):
    need(set(observed) == {"normal", "stalled", "first-failure", "independent"} and
         set(launched) == set(observed) and len(launched) == len(observed) and
         not (scratch / "queued-ran").exists() and (scratch / "independent-ran").is_file(),
         "an unselected, cancelled or queued target launched, or the peer did not execute")
    normal, stalled, failed, peer = (observed[key] for key in ("normal", "stalled", "first-failure", "independent"))
    arms = {arm.name: arm for arm in report.arms}
    need(len(report.arms) == len(arms) == 4 and
         {name: arm.status for name, arm in arms.items()} ==
         {"stalled": "cancelled", "first-failure": "failed", "queued": "not-started", "independent": "succeeded"},
         "owned pool did not distinguish causal failure, cancelled, queued and independent results")
    for item in (normal, stalled, failed, peer):
        need(item.result is not None and item.result.safe_to_release and item.zero_at is not None and
             item.close_at is not None and item.returned_at is not None and item.hard_end is not None and
             item.zero_at <= item.close_at <= item.returned_at <= item.hard_end,
             "no registry release without timely observed zero-tree, close and terminal return")
    first = failed.result.primary
    need(first is not None and first.command == "first-failure" and first.phase == "exit" and
         first.detail == "command exited 7" and failed.result.returncode == 7 and
         all(arms[key].fault == first for key in ("first-failure", "stalled", "queued")) and
         stalled.result.primary == first and peer.result.primary is None,
         "the first causal observation was replaced or leaked into the independent family")
    need(normal.result.status == peer.result.status == "succeeded" and
         normal.result.returncode == peer.result.returncode == 0 and
         normal.live_count is not None and normal.live_count >= 3 and
         normal.live_at is not None and normal.live_at < normal.zero_at,
         "normal nested exit or flushed progress before retirement was not observed")
    cutoff = min(stalled.hard_end, first.observed_at + CONTROL_CLEANUP)
    need(stalled.active_before_terminate is not None and stalled.active_before_terminate >= 3 and
         stalled.work_end is not None and stalled.work_end - first.observed_at >= 60 and
         first.observed_at <= stalled.zero_at <= stalled.close_at <= stalled.returned_at <= cutoff,
         "active nested cancellation, job close and terminal return exceeded the failure-relative reserve")
    return {
        "control": "nw56-windows-process-retirement-v1",
        "scope": "isolated process-tree control only; no compiler, build, integration or product deadline claim",
        "normal_live_members": normal.live_count,
        "normal_live_before_zero": True,
        "first_fault": {"arm": first.command, "phase": first.phase, "exit_code": failed.result.returncode},
        "stalled_members_before_terminate": stalled.active_before_terminate,
        "stalled_ordinary_seconds_remaining": round(stalled.work_end - first.observed_at, 3),
        "stalled_seconds_to_zero": round(stalled.zero_at - first.observed_at, 3),
        "stalled_seconds_to_close": round(stalled.close_at - first.observed_at, 3),
        "stalled_seconds_to_return": round(stalled.returned_at - first.observed_at, 3),
        "stalled_retirement_cutoff_seconds": round(cutoff - first.observed_at, 3),
        "control_cleanup_seconds": CONTROL_CLEANUP,
        "arms": {name: arm.status for name, arm in arms.items()},
        "zero_before_close": sorted(observed),
        "queued_target_launched": False,
    }


def run(expected, temporary_root, *, root=ROOT, env=None):
    """Never use POSIX substitutes for this physical host control."""
    need(sys.platform == "win32" and struct.calcsize("P") == 8 and
         platform.machine().lower() in {"amd64", "x86_64"},
         "actual x64 Windows Python required for NW-56 Job Object smoke")
    env = os.environ if env is None else env
    record = identity(root, expected, env)
    parent = scratch_parent(root, temporary_root, env)
    scratch = Path(tempfile.mkdtemp(prefix="nw56-bounded-smoke-", dir=parent))
    try:
        evidence = _exercise(scratch)
        need(identity(root, expected, env) == record, "smoke checkout or attempt changed")
        shutil.rmtree(scratch)
    except BaseException:
        print(f"NW56 smoke failed; retained scratch at {scratch}", file=sys.stderr, flush=True)
        raise
    print("NW56_SMOKE=" + json.dumps({**record, **evidence}, sort_keys=True), flush=True)
    return evidence


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--run", action="store_true", required=True, help="explicitly run the isolated Windows control")
    cli.add_argument("--source", required=True, help="full expected checked-out source SHA")
    cli.add_argument("--temp-root", default=tempfile.gettempdir())
    args = cli.parse_args(argv)
    try:
        run(args.source, args.temp_root)
    except (ValueError, KeyError, OSError, RuntimeError, subprocess.SubprocessError) as exc:
        print(f"NW56_SMOKE_FAIL={exc}", file=sys.stderr, flush=True)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
