"""Run one existing command and retain a bounded, nonqualifying diagnostic tail.

Only the selected command's combined output and an allowlist of workflow identity
are retained. Command arguments and the process environment are never recorded.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time

TAIL_BYTES = 64 * 1024
CAPTURE_ERROR = 125
STAGE = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}")
IDENTITY = {
    "control_sha": "GITHUB_SHA", "repository": "GITHUB_REPOSITORY",
    "run_id": "GITHUB_RUN_ID", "run_attempt": "GITHUB_RUN_ATTEMPT", "job": "GITHUB_JOB",
}


def reported_identity() -> dict:
    identity = {key: os.environ.get(env) for key, env in IDENTITY.items()}
    # Reused integration may check out a historical source while GITHUB_SHA
    # remains the caller workflow revision. Neither value is an authenticated
    # qualification receipt; these are explicitly reported diagnostic context.
    identity["source_sha"] = os.environ.get("CI_REVISION") or identity["control_sha"]
    return identity


def stage_name(value: str) -> str:
    if not STAGE.fullmatch(value):
        raise ValueError("stage must be a simple 1-64 character name")
    return value


def _notice(message: str):
    try:
        print("diagnostic_command: " + message, file=sys.stderr, flush=True)
    except OSError:
        pass


def _write_record(path: Path, record: dict):
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(record, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    temporary.replace(path)


def _exit_code(child_code: int | None, errors: list[str]) -> int:
    if child_code:
        # Popen reports POSIX signals negatively; expose the conventional shell
        # status while retaining the exact child returncode in the JSON record.
        return child_code if child_code > 0 else 128 - child_code
    return CAPTURE_ERROR if errors or child_code is None else 0


def cli_exit_code(code: int, platform: str | None = None) -> int:
    # Windows subprocess reports unsigned DWORD status. CPython 3.12's
    # SystemExit conversion needs a signed C long (python/cpython#125842).
    # Convert only at the CLI boundary; the JSON retains the original DWORD.
    if (sys.platform if platform is None else platform) == "win32" and 0x80000000 <= code <= 0xFFFFFFFF:
        return code - 0x100000000
    return code


def run(stage: str, output: Path, argv: list[str], stream=None) -> int:
    stage_name(stage)
    if not argv or any(not isinstance(arg, str) or "\0" in arg for arg in argv):
        raise ValueError("a command argv is required")
    if stream is None:
        stream = sys.stdout.buffer
    directory = output / stage
    record_path = directory / "diagnostic.json"
    record = {
        "schema": "ci-command-diagnostic.v1", "role": "troubleshooting-only",
        "stage": stage, "phase": "starting", "qualifying_evidence": False,
        "identity": reported_identity(),
        "identity_source": "reported-workflow-environment",
        "child_exit_code": None, "wrapper_exit_code": None,
        "diagnostic_status": "incomplete", "tail_limit_bytes": TAIL_BYTES,
    }
    try:
        directory.mkdir(parents=True, exist_ok=False)
        _write_record(record_path, record)
    except OSError as error:
        _notice(f"cannot prepare fresh diagnostic stage ({type(error).__name__}); command not started")
        return CAPTURE_ERROR

    errors: list[str] = []
    tail = bytearray()
    total = 0
    child_code = None
    start = time.monotonic()
    phase = "launch-failed"
    try:
        child = subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                 shell=False, bufsize=0)
    except (OSError, ValueError) as error:
        errors.append("launch:" + type(error).__name__)
        _notice(f"child launch failed ({type(error).__name__})")
    else:
        phase = "completed"
        try:
            with child.stdout:
                while True:
                    block = child.stdout.read(8192)
                    if not block:
                        break
                    total += len(block)
                    tail.extend(block)
                    if len(tail) > TAIL_BYTES:
                        del tail[:-TAIL_BYTES]
                    if stream is not None:
                        try:
                            stream.write(block)
                            stream.flush()
                        except (OSError, ValueError) as error:
                            errors.append("forward:" + type(error).__name__)
                            _notice(f"CI output forwarding failed ({type(error).__name__})")
                            stream = None
        except (OSError, ValueError) as error:
            errors.append("capture:" + type(error).__name__)
            phase = "capture-failed"
            _notice(f"child output capture failed ({type(error).__name__})")
            if child.poll() is None:
                child.terminate()
                try:
                    child.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    child.kill()
        child_code = child.wait()

    record.update(phase=phase, child_exit_code=child_code,
                  elapsed_seconds=round(time.monotonic() - start, 3),
                  combined_bytes=total, retained_bytes=len(tail), truncated=total > len(tail))
    try:
        (directory / "combined-tail.log").write_bytes(tail)
    except OSError as error:
        errors.append("tail-record:" + type(error).__name__)
        _notice(f"tail recording failed ({type(error).__name__})")
    result = _exit_code(child_code, errors)
    record.update(wrapper_exit_code=result, diagnostic_status="failed" if errors else "complete",
                  diagnostic_errors=errors)
    try:
        _write_record(record_path, record)
    except OSError as error:
        _notice(f"final diagnostic recording failed ({type(error).__name__}); retained record is incomplete")
        result = _exit_code(child_code, [*errors, "record-failed"])
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stage", required=True)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args(argv)
    try:
        stage_name(args.stage)
    except ValueError as error:
        parser.error(str(error))
    if not args.command or args.command[0] != "--" or len(args.command) < 2:
        parser.error("supply -- followed by a command and its arguments")
    return run(args.stage, args.out, args.command[1:])


if __name__ == "__main__":
    raise SystemExit(cli_exit_code(main()))
