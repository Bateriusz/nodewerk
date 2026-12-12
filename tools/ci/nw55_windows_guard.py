"""Outer containment for the NW-55 diagnostic route, not a proof timeout policy."""

import argparse
import ctypes as C
import hashlib
from ctypes import wintypes as W
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

# Diagnostic start004 has three separate 360 s work windows, plus the
# existing cleanup allowance and wrapper headroom. The canonical witness
# still uses its single stock work window. channels15 uses the same three cumulative windows in the parallel lane.
CEILINGS = {"bunt": 1560, "start004": 1140, "channels15": 1140}
EVIDENCE_FOLDERS = {"bunt": "bunt-raster-native", "start004": "start004-projection-native",
                    "channels15": "channels15-native"}
RESERVE = 10
GATE = """import subprocess, sys
if sys.stdin.buffer.read(1) != b'G':
    raise SystemExit(125)
raise SystemExit(subprocess.run(sys.argv[1:], stdin=subprocess.DEVNULL).returncode)
"""


class BasicLimit(C.Structure):
    _fields_ = [("process_time", C.c_longlong), ("job_time", C.c_longlong),
                ("flags", W.DWORD), ("min_ws", C.c_size_t), ("max_ws", C.c_size_t),
                ("active_limit", W.DWORD), ("affinity", C.c_size_t),
                ("priority", W.DWORD), ("scheduling", W.DWORD)]


class ExtendedLimit(C.Structure):
    _fields_ = [("basic", BasicLimit), ("io", C.c_ulonglong * 6),
                ("process_mem", C.c_size_t), ("job_mem", C.c_size_t),
                ("peak_process_mem", C.c_size_t), ("peak_job_mem", C.c_size_t)]


class Accounting(C.Structure):
    _fields_ = [("times", C.c_longlong * 4), ("faults", W.DWORD),
                ("total", W.DWORD), ("active", W.DWORD), ("terminated", W.DWORD)]


class WindowsJob:
    """Non-inheritable Job Object; breakaway is not permitted."""

    def __init__(self):
        if sys.platform != "win32":
            raise RuntimeError("actual Windows Job Object required")
        api = C.WinDLL("kernel32", use_last_error=True)
        for name, result, args in (
                ("CreateJobObjectW", W.HANDLE, [C.c_void_p, W.LPCWSTR]),
                ("SetInformationJobObject", W.BOOL, [W.HANDLE, C.c_int, C.c_void_p, W.DWORD]),
                ("QueryInformationJobObject", W.BOOL, [W.HANDLE, C.c_int, C.c_void_p, W.DWORD, C.c_void_p]),
                ("OpenProcess", W.HANDLE, [W.DWORD, W.BOOL, W.DWORD]),
                ("AssignProcessToJobObject", W.BOOL, [W.HANDLE, W.HANDLE]),
                ("TerminateJobObject", W.BOOL, [W.HANDLE, W.UINT]),
                ("CloseHandle", W.BOOL, [W.HANDLE])):
            func = getattr(api, name)
            func.restype, func.argtypes = result, args
        self.api = api
        self.handle = self.checked(api.CreateJobObjectW(None, None))
        try:
            limit = ExtendedLimit()
            limit.basic.flags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
            self.checked(api.SetInformationJobObject(self.handle, 9, C.byref(limit), C.sizeof(limit)))
        except BaseException:
            self.close()
            raise

    @staticmethod
    def checked(value):
        if not value:
            raise C.WinError(C.get_last_error())
        return value

    def assign(self, pid):
        handle = self.checked(self.api.OpenProcess(0x101, False, pid))  # SET_QUOTA | TERMINATE
        try:
            self.checked(self.api.AssignProcessToJobObject(self.handle, handle))
        finally:
            self.checked(self.api.CloseHandle(handle))

    def active(self):
        info = Accounting()
        self.checked(self.api.QueryInformationJobObject(self.handle, 1, C.byref(info), C.sizeof(info), None))
        return info.active

    def terminate(self):
        self.checked(self.api.TerminateJobObject(self.handle, 1))

    def close(self):
        self.checked(self.api.CloseHandle(self.handle))


def wait_empty(job, deadline):
    count = job.active()
    while count and time.monotonic() < deadline:
        time.sleep(min(.05, max(0., deadline - time.monotonic())))
        count = job.active()
    return count


def guarded(command, seconds, *, reserve=RESERVE, job_factory=WindowsJob):
    """Gate the isolated bootstrap until assigned, then bound the entire tree."""
    if not 0 < reserve < seconds:
        raise ValueError("invalid guard envelope")
    started = time.monotonic()
    hard, work = started + seconds, started + seconds - reserve
    row = dict(status="stopped", primary=None, cleanup_fault=None, child_exit_code=None,
               assigned=False, active_before_termination=None, active_after_cleanup=None,
               hard_seconds=seconds, cleanup_reserve_seconds=reserve)
    job = proc = None

    def fail(reason):
        if row["primary"] is None:
            row["primary"] = reason

    def cleanup_failed(reason):
        if row["cleanup_fault"] is None:
            row["cleanup_fault"] = reason
        fail(reason)

    def left(deadline):
        return max(0., deadline - time.monotonic())

    try:
        job = job_factory()
        # -I -S prevents candidate/site startup hooks before job assignment.
        # No target command runs until the single gate byte is received.
        proc = subprocess.Popen([sys.executable, "-I", "-S", "-c", GATE, *map(str, command)],
                                stdin=subprocess.PIPE, close_fds=True)
        job.assign(proc.pid)
        row["assigned"] = True
        if not left(work):
            raise subprocess.TimeoutExpired("guard admission", seconds)
        proc.stdin.write(b"G")
        proc.stdin.close()
        row["child_exit_code"] = proc.wait(timeout=left(work))
        if row["child_exit_code"] != 0:
            fail("child-failed")
        if not left(work):
            fail("guard-work-deadline")
        active = wait_empty(job, min(work, time.monotonic() + 1))
        if not left(work):
            fail("guard-work-deadline")
        if active:
            fail("descendants-after-exit")
    except subprocess.TimeoutExpired:
        fail("guard-work-deadline")
    except Exception as exc:
        fail("guard-error")
        row["error_type"] = type(exc).__name__
        row["winerror"] = getattr(exc, "winerror", None)
    finally:
        if proc is not None:
            try:
                if not proc.stdin.closed:
                    proc.stdin.close()  # ungated bootstrap exits without launching target
                if not row["assigned"] and proc.poll() is None:
                    proc.kill()
            except Exception:
                cleanup_failed("bootstrap-stop")
        if job is not None:
            try:
                count = job.active()
                if count:
                    row["active_before_termination"] = count
                    job.terminate()
                row["active_after_cleanup"] = wait_empty(job, hard)
                if row["active_after_cleanup"]:
                    cleanup_failed("job-not-empty")
            except Exception:
                cleanup_failed("job-retirement-error")
                try:
                    job.terminate()
                except Exception:
                    pass  # closing the non-inherited handle remains the last resort
            finally:
                try:
                    job.close()
                except Exception:
                    cleanup_failed("job-close-error")
        if proc is not None:
            try:
                row["exit_after_cleanup"] = proc.wait(timeout=left(hard))
            except Exception:
                cleanup_failed("bootstrap-not-retired")
        if not left(hard):
            fail("guard-hard-deadline")
        row["elapsed_seconds"] = round(time.monotonic() - started, 6)
    if (row["primary"] is None and row["cleanup_fault"] is None and row["assigned"] and
            row["child_exit_code"] == 0 and row["active_after_cleanup"] == 0):
        row["status"] = "passed"
    return row


def self_test():
    """Real Windows smoke: prove a leaked and a timed-out descendant are retired."""
    ok = guarded([sys.executable, "-c", "pass"], 12, reserve=4)
    failed = guarded([sys.executable, "-c", "raise SystemExit(7)"], 12, reserve=4)
    with tempfile.TemporaryDirectory() as temp:
        marker = Path(temp) / "spawned"
        code = ("import pathlib,subprocess,sys,time; "
                "p=subprocess.Popen([sys.executable,'-c','import time; time.sleep(60)']); "
                "pathlib.Path(sys.argv[1]).write_text(str(p.pid)); ")
        leaked = guarded([sys.executable, "-c", code, marker], 12, reserve=4)
        leak_spawned = marker.is_file()
        marker.unlink(missing_ok=True)
        expired = guarded([sys.executable, "-c", code + "time.sleep(60)", marker], 12, reserve=4)
        timeout_spawned = marker.is_file()
    checks = (ok["status"] == "passed", failed["primary"] == "child-failed" and failed["child_exit_code"] == 7,
              leak_spawned and leaked["primary"] == "descendants-after-exit" and
              (leaked["active_before_termination"] or 0) >= 1,
              timeout_spawned and expired["primary"] == "guard-work-deadline" and
              (expired["active_before_termination"] or 0) >= 3,
              all(r["assigned"] and r["active_after_cleanup"] == 0 and r["cleanup_fault"] is None
                  for r in (ok, failed, leaked, expired)))
    return dict(status="passed" if all(checks) else "stopped", success=ok, child_failure=failed,
                leaked_descendant=leaked, timed_out_tree=expired, checks=checks)


def evidence_hashes(root, role):
    """Bind the files observed after the guarded tree retired, not caller claims."""
    folder = root / EVIDENCE_FOLDERS[role]
    names = ("receipt.json",) if role == "bunt" else ("receipt.json", "native-phase-progress.jsonl")
    result = {}
    for name in names:
        try:
            with (folder / name).open("rb") as src:
                result[name] = hashlib.file_digest(src, "sha256").hexdigest()
        except OSError:
            result[name] = None
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--role", choices=CEILINGS)
    mode.add_argument("--self-test", action="store_true")
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    if args.report.exists():
        parser.error("report must be fresh")
    if args.self_test:
        if args.command:
            parser.error("self-test accepts no command")
        row = self_test()
    else:
        if len(args.command) < 2 or args.command[0] != "--":
            parser.error("provide the stock Python witness script and args after --")
        row = guarded([sys.executable, *args.command[1:]], CEILINGS[args.role])
        row["evidence_sha256"] = evidence_hashes(args.report.parent, args.role)
    row.update(role=args.role or "guard-self-test", source=os.environ.get("GITHUB_SHA"),
               run_id=os.environ.get("GITHUB_RUN_ID"), run_attempt=os.environ.get("GITHUB_RUN_ATTEMPT"))
    with args.report.open("x", encoding="utf-8") as out:
        json.dump(row, out, indent=2, sort_keys=True)
        out.write("\n")
    print("NW55 guard:", json.dumps(row, sort_keys=True), flush=True)
    return int(row["status"] != "passed")


if __name__ == "__main__":
    raise SystemExit(main())
