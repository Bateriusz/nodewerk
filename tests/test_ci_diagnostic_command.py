"""The diagnostic wrapper retains small failure evidence without altering gates."""
import io
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools" / "ci"))
import diagnostic_command as diagnostic


def invoke(tmp_path, code, *, stage="pe-ledger", extra=(), env=None):
    return subprocess.run([
        sys.executable, str(ROOT / "tools/ci/diagnostic_command.py"),
        "--stage", stage, "--out", str(tmp_path / "diagnostics"), "--",
        sys.executable, "-u", "-c", code, *extra,
    ], capture_output=True, env=env)


def load(tmp_path, stage="pe-ledger"):
    directory = tmp_path / "diagnostics" / stage
    return json.loads((directory / "diagnostic.json").read_text()), (directory / "combined-tail.log").read_bytes()


@pytest.mark.parametrize("code", [0, 1, 17])
def test_real_child_exit_and_combined_stream_are_preserved(tmp_path, code):
    result = invoke(tmp_path, f"import sys; sys.stdout.buffer.write(b'stdout evidence\\n'); sys.stderr.buffer.write(b'stderr evidence\\n'); sys.exit({code})")
    record, tail = load(tmp_path)
    assert result.returncode == code
    assert result.stdout == tail == b"stdout evidence\nstderr evidence\n"
    assert record["child_exit_code"] == record["wrapper_exit_code"] == code
    assert record["phase"] == "completed" and record["diagnostic_status"] == "complete"
    assert record["role"] == "troubleshooting-only" and record["qualifying_evidence"] is False


def test_large_output_streams_live_but_retained_tail_is_bounded(tmp_path):
    count = 3 * diagnostic.TAIL_BYTES
    result = invoke(tmp_path, f"import sys; sys.stdout.buffer.write(b'x' * {count}); sys.stdout.flush(); sys.stderr.buffer.write(b'final error\\n'); sys.exit(9)")
    record, tail = load(tmp_path)
    assert result.returncode == 9
    assert result.stdout == b"x" * count + b"final error\n"
    assert len(tail) == diagnostic.TAIL_BYTES and tail.endswith(b"final error\n")
    assert record["truncated"] is True
    assert record["combined_bytes"] == len(result.stdout)
    assert record["retained_bytes"] == diagnostic.TAIL_BYTES


@pytest.mark.parametrize("stage", ["../escape", "nested/stage", "nested\\stage", ".", "..", "has space", "line\nbreak", "", "x" * 65])
def test_unsafe_stage_never_starts_command_or_creates_output(tmp_path, stage):
    result = invoke(tmp_path, "print('must not execute')", stage=stage)
    assert result.returncode == 2
    assert not result.stdout
    assert not (tmp_path / "diagnostics").exists()


def test_existing_stage_is_not_reused_or_overwritten(tmp_path):
    assert invoke(tmp_path, "print('original evidence')").returncode == 0
    original = load(tmp_path)
    result = invoke(tmp_path, "print('must not execute')")
    assert result.returncode == diagnostic.CAPTURE_ERROR and not result.stdout
    assert load(tmp_path) == original


def test_identity_is_allowlisted_without_secret_environment_or_command_args(tmp_path):
    identity = {"GITHUB_SHA": "a" * 40, "GITHUB_REPOSITORY": "Bateriusz/nodewerk",
                "GITHUB_RUN_ID": "48554576284", "GITHUB_RUN_ATTEMPT": "1", "GITHUB_JOB": "windows-authoring"}
    env = {**os.environ, **identity, "DIAGNOSTIC_TEST_SECRET": "unprinted-private-environment"}
    env.pop("CI_REVISION", None)
    result = invoke(tmp_path, "print('ordinary output')", extra=("unprinted-private-argument",), env=env)
    record, tail = load(tmp_path)
    assert result.returncode == 0
    assert record["identity"] == {**{key: identity[value] for key, value in diagnostic.IDENTITY.items()},
                                  "source_sha": identity["GITHUB_SHA"]}
    encoded = json.dumps(record).encode() + tail
    assert b"unprinted-private" not in encoded and b"DIAGNOSTIC_TEST_SECRET" not in encoded
    assert "argv" not in record and "command" not in record


@pytest.mark.parametrize("revision", [None, "", "b" * 40])
def test_source_identity_prefers_checked_out_revision_and_keeps_caller_separate(tmp_path, revision):
    env = {**os.environ, "GITHUB_SHA": "a" * 40}
    if revision is None:
        env.pop("CI_REVISION", None)
    else:
        env["CI_REVISION"] = revision
    result = invoke(tmp_path, "pass", env=env)
    record, _ = load(tmp_path)
    assert result.returncode == 0
    assert record["identity"]["source_sha"] == (revision or "a" * 40)
    assert record["identity"]["control_sha"] == "a" * 40
    assert record["identity_source"] == "reported-workflow-environment"
    assert record["qualifying_evidence"] is False


def test_shell_metacharacters_remain_literal_child_arguments(tmp_path):
    argument = "; echo not-a-shell $(echo still-data)"
    result = invoke(tmp_path, "import sys; sys.stdout.buffer.write(sys.argv[1].encode())", extra=(argument,))
    assert result.returncode == 0 and result.stdout == argument.encode()


@pytest.mark.parametrize("child_code", [0, 31])
def test_forwarding_failure_is_reported_without_hiding_child_result(tmp_path, child_code):
    class BrokenOutput:
        def write(self, block):
            raise BrokenPipeError("private exception content must not be copied")

    result = diagnostic.run("capture", tmp_path, [sys.executable, "-u", "-c",
        f"import sys; sys.stdout.buffer.write(b'captured\\n'); sys.exit({child_code})"], BrokenOutput())
    record = json.loads((tmp_path / "capture/diagnostic.json").read_text())
    assert result == (child_code or diagnostic.CAPTURE_ERROR)
    assert record["child_exit_code"] == child_code and record["diagnostic_status"] == "failed"
    assert record["diagnostic_errors"] == ["forward:BrokenPipeError"]
    assert (tmp_path / "capture/combined-tail.log").read_bytes() == b"captured\n"
    assert "private exception" not in json.dumps(record)


@pytest.mark.parametrize("child_code", [0, 23])
def test_final_record_failure_cannot_turn_green_and_preserves_child_failure(tmp_path, monkeypatch, child_code):
    write = diagnostic._write_record
    calls = []

    def fail_final(path, record):
        calls.append(record["phase"])
        if len(calls) == 2:
            raise PermissionError("do not print potentially private path")
        write(path, record)

    monkeypatch.setattr(diagnostic, "_write_record", fail_final)
    result = diagnostic.run("retention", tmp_path, [sys.executable, "-c", f"raise SystemExit({child_code})"], io.BytesIO())
    assert result == (child_code or diagnostic.CAPTURE_ERROR)
    record = json.loads((tmp_path / "retention/diagnostic.json").read_text())
    assert record["phase"] == "starting" and record["diagnostic_status"] == "incomplete"
    assert record["child_exit_code"] is None


def test_launch_failure_keeps_diagnostic_without_recording_argv(tmp_path):
    result = diagnostic.run("launch", tmp_path, [str(tmp_path / "missing-executable"), "private-argument"], io.BytesIO())
    record = json.loads((tmp_path / "launch/diagnostic.json").read_text())
    assert result == diagnostic.CAPTURE_ERROR
    assert record["phase"] == "launch-failed" and record["child_exit_code"] is None
    assert record["diagnostic_status"] == "failed"
    assert "private-argument" not in json.dumps(record)


@pytest.mark.parametrize("code,windows_code", [
    (0, 0), (17, 17), (125, 125), (0x7FFFFFFF, 0x7FFFFFFF),
    (0x80000000, -0x80000000), (0xC0000005, -1073741819),
    (0xFFFFFFFF, -1), (-1073741819, -1073741819),
])
def test_cli_conversion_preserves_windows_dword_bits_and_leaves_other_platforms_alone(code, windows_code):
    assert diagnostic.cli_exit_code(code, "win32") == windows_code
    assert diagnostic.cli_exit_code(code, "linux") == code


@pytest.mark.skipif(sys.platform != "win32", reason="requires real Windows DWORD process exit status")
@pytest.mark.parametrize("code", [0x80000000, 0xC0000005, 0xFFFFFFFF])
def test_real_windows_high_bit_exit_preserves_status_and_unsigned_record(tmp_path, code):
    result = invoke(tmp_path,
        "import ctypes, sys; sys.stdout.buffer.write(b'before ExitProcess\\n'); sys.stdout.flush(); "
        "exit_process = ctypes.WinDLL('kernel32').ExitProcess; "
        "exit_process.argtypes = [ctypes.c_uint32]; exit_process.restype = None; "
        f"exit_process({code})")
    record, tail = load(tmp_path)
    assert result.returncode == code
    assert record["child_exit_code"] == record["wrapper_exit_code"] == code
    assert record["phase"] == "completed" and record["diagnostic_status"] == "complete"
    assert result.stdout == tail == b"before ExitProcess\n"
    assert not result.stderr
