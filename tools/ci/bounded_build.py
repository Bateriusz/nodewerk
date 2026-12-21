"""Bounded command ownership for hosted Windows builds (no implicit activation).

A build owner supplies absolute, measured deadlines, and quarantines its
scratch on a result whose retirement is not confirmed. CPU/RAM allocation
stays with runner_budget. No local or historical caller selects this path
implicitly. The gate and Job Object mechanism originated in the NW-55 spike.
"""
from __future__ import annotations

import ctypes as C
from ctypes import wintypes as W
from dataclasses import dataclass
import math
import ntpath
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
import uuid
from threading import Event, Lock, Thread


POLL_INTERVAL = 0.05
TAIL_BYTES = 8192
# The bootstrap performs no target work until it belongs to its private job.
# -I -S in the invocation also excludes startup hooks from the checkout.
GATE = """import ntpath, subprocess, sys
if sys.stdin.buffer.read(1) != b'G':
    raise SystemExit(125)
# PowerShell 7 can return zero without executing a script when launched as
# DETACHED_PROCESS. Use CREATE_NO_WINDOW for that interpreter, without
# breaking away from the private Job or changing native compiler launches.
program = ntpath.basename(sys.argv[1]).casefold()
powershell = program in ('pwsh', 'pwsh.exe', 'powershell', 'powershell.exe')
flags = 0x08000000 if powershell else 0x00000008
raise SystemExit(subprocess.run(sys.argv[1:], stdin=subprocess.DEVNULL,
    stdout=sys.stdout, stderr=sys.stderr, creationflags=flags).returncode)
"""


@dataclass(frozen=True)
class Window:
    work_end: float
    hard_end: float
    owner_hard_end: float
    cleanup_reserve: float

    def __post_init__(self):
        if (not all(math.isfinite(x) for x in (self.work_end, self.hard_end,
                                              self.owner_hard_end, self.cleanup_reserve))
                or self.cleanup_reserve <= 0
                or self.work_end + self.cleanup_reserve > self.effective_hard_end):
            raise ValueError("invalid bounded build work/cleanup window")

    @property
    def effective_hard_end(self):
        return min(self.hard_end, self.owner_hard_end)

    def retirement_end(self, fault):
        """A sibling does not consume its remaining normal work allowance."""
        if fault is None:
            return self.effective_hard_end
        return min(self.effective_hard_end, fault.observed_at + self.cleanup_reserve)


@dataclass(frozen=True)
class Fault:
    command: str
    phase: str
    detail: str
    observed_at: float


@dataclass(frozen=True)
class Result:
    status: str
    returncode: int | None
    primary: Fault | None
    cleanup_faults: tuple[str, ...]
    tree_empty: bool
    output_retired: bool
    tail: bytes
    stderr_tail: bytes = b""

    @property
    def safe_to_release(self):
        return self.tree_empty and self.output_retired and not self.cleanup_faults


@dataclass
class CommandObservation:
    """Optional memory-only observations from the existing managed command."""

    detailed: bool = True
    admitted: bool = False
    created_at: float | None = None
    admitted_at: float | None = None
    exit_at: float | None = None
    exit_code: int | None = None
    before_retirement: tuple | None = None
    first_nonzero_post_exit_members: int | None = None
    known_idle_msvc_retire_requested: bool = False
    last_active: int | None = None
    bootstrap_handle_closed: bool = False
    tree_empty: bool = False
    pipes: tuple | None = None
    retired_at: float | None = None

    @staticmethod
    def timestamp(clock):
        # A diagnostic clock read is not part of the authority/deadline checks.
        try:
            return clock()
        except Exception:
            return None


class BuildFamily:
    """One wake signal and immutable causal fault for dependent commands."""

    def __init__(self, *, clock=time.monotonic):
        self.clock = clock
        self._lock = Lock()
        self._wake = Event()
        self._active = {}
        self._first_fault = None

    @property
    def first_fault(self):
        with self._lock:
            return self._first_fault

    def wait(self, seconds):
        return self._wake.wait(seconds)

    def _fail_locked(self, command, phase, detail):
        fault = Fault(command, phase, detail, self.clock())
        if self._first_fault is None:
            self._first_fault = fault
            self._wake.set()
        return fault

    def fail(self, command, phase, detail):
        """Also accepts configure errors and an owner's error-as-data result."""
        with self._lock:
            return self._fail_locked(command, phase, detail)

    def _admit(self, token, name, job, child, window):
        with self._lock:
            if self._first_fault is not None:
                return False
            if self.clock() >= window.work_end:
                self._fail_locked(name, "admission", "work deadline before gate release")
                return False
            self._active[token] = (job, self._wake)
            # The pipe is private, empty and unbuffered. Only the single gate
            # byte is written here; creation, assign, close and drain are out
            # of the lock. The gate write is ordered against first fault.
            try:
                child.release_gate()
            except Exception as exc:
                self._fail_locked(name, "admission", str(exc))
                return False
            return True

    def _complete(self, token):
        with self._lock:
            self._active.pop(token, None)
            return self._first_fault


class _BasicLimit(C.Structure):
    _fields_ = [("process_time", C.c_longlong), ("job_time", C.c_longlong),
                ("flags", W.DWORD), ("min_ws", C.c_size_t), ("max_ws", C.c_size_t),
                ("active_limit", W.DWORD), ("affinity", C.c_size_t),
                ("priority", W.DWORD), ("scheduling", W.DWORD)]


class _ExtendedLimit(C.Structure):
    _fields_ = [("basic", _BasicLimit), ("io", C.c_ulonglong * 6),
                ("process_mem", C.c_size_t), ("job_mem", C.c_size_t),
                ("peak_process_mem", C.c_size_t), ("peak_job_mem", C.c_size_t)]


class _Accounting(C.Structure):
    _fields_ = [("times", C.c_longlong * 4), ("faults", W.DWORD),
                ("total", W.DWORD), ("active", W.DWORD), ("terminated", W.DWORD)]


def _hosted_msvc_helpers(env):
    """Only the activated x64 MSVC installation may own persistent helpers.

    Do not identify helpers by executable basename alone. The verified build
    environment selects the actual compiler/linker from this directory.
    """
    # os.environ is case-insensitive on Windows, but child_environment()
    # returns a plain dict whose keys are conventionally uppercased.
    windows_env = {key.upper(): value for key, value in (env or {}).items()}
    if windows_env.get("GITHUB_ACTIONS") != "true" or not windows_env.get("VCTOOLSINSTALLDIR"):
        return frozenset()
    try:
        root = (Path(windows_env["VCTOOLSINSTALLDIR"]) / "bin" / "Hostx64" / "x64").resolve(strict=True)
        for name in ("cl.exe", "link.exe"):
            command = shutil.which(name, path=windows_env.get("PATH", ""))
            if command is None or Path(command).resolve(strict=True) != (root / name).resolve(strict=True):
                return frozenset()
        return frozenset(os.path.normcase(str((root / name).resolve(strict=True)))
                         for name in ("mspdbsrv.exe", "vctip.exe")
                         if (root / name).is_file() and (root / name).resolve().parent == root)
    except OSError:
        return frozenset()


class _WindowsJob:
    """Non-inheritable kill-on-close job. No breakaway or silent breakaway."""

    def __init__(self, msvc_helpers=()):
        if sys.platform != "win32":
            raise RuntimeError("actual Windows Job Object required")
        self.msvc_helpers = frozenset(msvc_helpers)
        self.api = C.WinDLL("kernel32", use_last_error=True)
        for name, result, args in (
                ("CreateJobObjectW", W.HANDLE, [C.c_void_p, W.LPCWSTR]),
                ("SetInformationJobObject", W.BOOL, [W.HANDLE, C.c_int, C.c_void_p, W.DWORD]),
                ("QueryInformationJobObject", W.BOOL, [W.HANDLE, C.c_int, C.c_void_p,
                                                       W.DWORD, C.c_void_p]),
                ("AssignProcessToJobObject", W.BOOL, [W.HANDLE, W.HANDLE]),
                ("TerminateJobObject", W.BOOL, [W.HANDLE, W.UINT]),
                ("OpenProcess", W.HANDLE, [W.DWORD, W.BOOL, W.DWORD]),
                ("IsProcessInJob", W.BOOL, [W.HANDLE, W.HANDLE, C.POINTER(W.BOOL)]),
                ("QueryFullProcessImageNameW", W.BOOL, [W.HANDLE, W.DWORD, W.LPWSTR, C.POINTER(W.DWORD)]),
                ("WaitForSingleObject", W.DWORD, [W.HANDLE, W.DWORD]),
                ("CloseHandle", W.BOOL, [W.HANDLE])):
            function = getattr(self.api, name)
            function.restype, function.argtypes = result, args
        self.handle = self._checked(self.api.CreateJobObjectW(None, None))
        try:
            limits = _ExtendedLimit()
            limits.basic.flags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
            self._checked(self.api.SetInformationJobObject(self.handle, 9, C.byref(limits),
                                                          C.sizeof(limits)))
        except BaseException:
            self.close()
            raise

    @staticmethod
    def _checked(result):
        if not result:
            raise C.WinError(C.get_last_error())
        return result

    def assign(self, child):
        self._checked(self.api.AssignProcessToJobObject(self.handle, child.handle))

    def active(self):
        info = _Accounting()
        self._checked(self.api.QueryInformationJobObject(self.handle, 1, C.byref(info),
                                                        C.sizeof(info), None))
        return info.active

    def member_snapshot(self):
        """Record all owned members, including exited-but-referenced processes."""
        class ProcessIds(C.Structure):
            _fields_ = [("assigned", W.DWORD), ("listed", W.DWORD),
                        ("pids", C.c_size_t * 4096)]

        ids = ProcessIds()
        self._checked(self.api.QueryInformationJobObject(self.handle, 3, C.byref(ids),
                                                        C.sizeof(ids), None))
        if not ids.listed == ids.assigned <= len(ids.pids):
            raise RuntimeError("incomplete Windows Job member list")
        rows = []
        for pid in ids.pids[:ids.listed]:
            handle = self.api.OpenProcess(0x1000 | 0x00100000, False, pid)
            if not handle:
                rows.append((pid, "unavailable", str(C.get_last_error())))
                continue
            try:
                member = W.BOOL()
                self._checked(self.api.IsProcessInJob(handle, self.handle, C.byref(member)))
                if not member.value:
                    rows.append((pid, "membership-changed", ""))
                    continue
                status = self.api.WaitForSingleObject(handle, 0)
                buffer = C.create_unicode_buffer(32768)
                size = W.DWORD(len(buffer))
                image = (os.path.normcase(os.path.realpath(buffer.value))
                         if self.api.QueryFullProcessImageNameW(handle, 0, buffer, C.byref(size))
                         else "")
                rows.append((pid, "exited" if status == 0 else
                             "running" if status == 258 else "unknown", image))
            finally:
                self._checked(self.api.CloseHandle(handle))
        return rows

    def retire_idle_msvc(self):
        """Only after successful bootstrap exit; retain strict empty Job/EOF."""
        rows = self.member_snapshot()
        print(f"CI owned job post-exit members: {rows!r}; "
              f"pinned MSVC support paths: {sorted(self.msvc_helpers)!r}", flush=True)
        if any(state not in ("running", "exited") for _, state, _ in rows):
            return False
        images = [image for _, state, image in rows if state == "running"]
        if not images or not all(image in self.msvc_helpers for image in images):
            return False
        print("CI retiring isolated MSVC helper job members: " + repr(images), flush=True)
        # The bootstrap already exited zero. No breakaway and no process
        # outside this private job is affected; never terminate by name.
        self.terminate()
        return True

    def terminate(self):
        self._checked(self.api.TerminateJobObject(self.handle, 1))

    def close(self):
        self._checked(self.api.CloseHandle(self.handle))


class _WindowsChild:
    def __init__(self, argv, cwd, env, *, separate_stderr=False):
        self.process = subprocess.Popen(
            [sys.executable, "-I", "-S", "-c", GATE, *map(os.fspath, argv)],
            cwd=cwd, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE if separate_stderr else subprocess.STDOUT,
            close_fds=True, bufsize=0, creationflags=0x00000008)  # DETACHED_PROCESS

    @property
    def handle(self):
        return int(self.process._handle)  # CPython Windows Popen handle

    @property
    def output(self):
        return self.process.stdout

    @property
    def error_output(self):
        return self.process.stderr

    def release_gate(self):
        if self.process.stdin.write(b"G") != 1:
            raise OSError("bootstrap gate byte not delivered")

    def close_gate(self):
        self.process.stdin.close()

    def poll(self):
        return self.process.poll()

    def kill(self):
        self.process.kill()

    def close_handle(self):
        # Account only after release of the proven exited bootstrap handle.
        # Windows job accounting may retain exited processes with open handles.
        self.process._handle.Close()


class _Output:
    """One bounded-tail reader. A slow sink is never on the command wait path."""

    def __init__(self, stream, emit, clock, on_error):
        self.stream, self.emit, self.clock, self.on_error = stream, emit, clock, on_error
        self._lock = Lock()
        self._tail = b""
        self.error = None
        self.finished_at = None
        self.eof = False
        self.done = Event()
        self.worker = Thread(target=self._pump, name="ci-build-output", daemon=True)
        self.worker.start()

    @property
    def tail(self):
        with self._lock:
            return self._tail

    def _pump(self):
        try:
            with self.stream:
                while chunk := self.stream.read(4096):
                    with self._lock:
                        self._tail = (self._tail + chunk)[-TAIL_BYTES:]
                    self.emit(chunk)
                self.eof = True
        except Exception as exc:
            self.error = str(exc)
            # Do not wait for the owner to reach this pump in drain order.
            # A blocked peer pipe cannot delay the observed failure latch.
            self.on_error(self.error)
        finally:
            self.finished_at = self.clock()
            self.done.set()


def _console(raw):
    sys.stdout.buffer.write(raw)
    sys.stdout.buffer.flush()


def run_command(name, argv, *, cwd, env, family, window, emit=_console, emit_stderr=None, observation=None):
    """Run one hosted Windows command. Never fall back to an unowned child.

    Structured stdout can request a separate bounded stderr pump. Both pipes
    must retire in the same envelope; a sink cannot hold up the exit observer.
    """
    if sys.platform != "win32":
        raise RuntimeError("bounded hosted build command must run on Windows")
    helpers = _hosted_msvc_helpers(env)
    if helpers:
        # MSVC must not share a PDB server between independently owned arms.
        env = dict(env)
        env["_MSPDBSRV_ENDPOINT_"] = "nwci-" + uuid.uuid4().hex
    return _run(name, argv, cwd, env, family, window, emit, emit_stderr=emit_stderr, observation=observation,
                job_factory=lambda: _WindowsJob(helpers),
                child_factory=lambda *args: _WindowsChild(*args, separate_stderr=emit_stderr is not None))


def _expected_exit(name, argv, code):
    # MSVC LINK /? can print its version and return LNK1100. Admit only
    # this read-only predecessor probe; the caller checks the pinned banner.
    # Actual compile/link commands retain the zero-exit requirement.
    return code == 0 or (
        code == 1100 and name == "nw02-predecessor/link-banner"
        and len(argv) == 2 and ntpath.isabs(str(argv[0]))
        and ntpath.basename(str(argv[0])).casefold() == "link.exe"
        and argv[1] == "/?"
    )


def _run(name, argv, cwd, env, family, window, emit, *,
         job_factory, child_factory, emit_stderr=None, observation=None):
    trace = observation if observation is not None and observation.detailed else None
    token = object()
    cause = family.first_fault
    if cause is not None:
        return Result("not-started", None, cause, (), True, True, b"")
    if family.clock() >= window.work_end:
        family.fail(name, "admission", "work deadline before bootstrap creation")
        return Result("failed", None, family.first_fault, (), True, True, b"")

    job = child = None
    outputs = {}
    assigned = admitted = closed_handle = close_attempted = False
    tree_empty = True
    code = None
    declined = False
    cleanup = []
    polled = False
    members = None

    def observe_exit(when):
        if trace is not None and code is not None and trace.exit_code is None:
            trace.exit_code = code
            trace.exit_at = when

    def pipe_state():
        # EOF can precede reader closure; done can also mean a pump failed.
        return tuple((out.eof, out.done.is_set(), out.finished_at) if
                     (out := outputs.get(stream)) is not None else (None, None, None)
                     for stream in ("stdout", "stderr"))

    def fail(phase, detail):
        family.fail(name, phase, detail)

    def close_exited_handle():
        nonlocal closed_handle, close_attempted
        close_attempted = True
        child.close_handle()
        closed_handle = True

    def cleanup_fault(detail):
        # Commit before the next cleanup call or wait. Peers must start
        # retirement on the first observation, not after output drainage.
        fail("retirement", detail)
        cleanup.append(detail)

    def clean(operation, action):
        try:
            return action()
        except Exception as exc:
            cleanup_fault(f"{operation}: {exc}")
            return None

    try:
        job = job_factory()
        child = child_factory(argv, cwd, env)
        if trace is not None:
            trace.created_at = trace.timestamp(family.clock)
        tree_empty = False
        job.assign(child)
        assigned = True
        outputs["stdout"] = _Output(child.output, emit, family.clock,
                                    lambda detail: fail("live-output", f"stdout: {detail}"))
        if emit_stderr is not None:
            outputs["stderr"] = _Output(child.error_output, emit_stderr, family.clock,
                                        lambda detail: fail("live-output", f"stderr: {detail}"))
        admitted = family._admit(token, name, job, child, window)
        if observation is not None:
            observation.admitted = admitted
        if trace is not None and admitted:
            trace.admitted_at = trace.timestamp(family.clock)
        child.close_gate()
        if not admitted:
            declined = True
        else:
            while family.first_fault is None:
                # Check process state independently of the output pump.
                code = child.poll()
                if trace is not None:
                    polled = True
                if code is not None and not _expected_exit(name, argv, code):
                    fail("exit", f"command exited {code}")
                    if trace is not None:
                        observe_exit(trace.timestamp(family.clock))
                    break
                checked_at = family.clock()
                if checked_at >= window.work_end:
                    fail("work-deadline", "command exceeded work deadline")
                    observe_exit(checked_at)
                    break
                if code is not None:
                    observe_exit(checked_at)
                    clean("close retired bootstrap handle", close_exited_handle)
                    if not closed_handle:
                        break
                    # An admitted exit is not zero tree. Permit short job-accounting
                    # convergence within the original work budget.
                    observe_end = min(window.work_end, family.clock() + 1.0)
                    helpers_retired = False
                    while family.first_fault is None:
                        if (members := job.active()) == 0 and family.clock() < window.work_end:
                            tree_empty = True
                            break
                        if trace is not None and members and trace.first_nonzero_post_exit_members is None:
                            trace.first_nonzero_post_exit_members = members
                        remaining = observe_end - family.clock()
                        if remaining <= 0:
                            retire = getattr(job, "retire_idle_msvc", None)
                            if (not helpers_retired and retire is not None and
                                    family.clock() < window.work_end and retire()):
                                helpers_retired = True
                                if trace is not None:
                                    trace.known_idle_msvc_retire_requested = True
                                observe_end = min(window.work_end, family.clock() + 5.0)
                                continue
                            # It may have drained while inspecting the process list.
                            if (members := job.active()) == 0 and family.clock() < window.work_end:
                                tree_empty = True
                                break
                            fail("descendants-after-exit", "job still has active members after command exit")
                            break
                        family.wait(min(POLL_INTERVAL, remaining))
                    break
                family.wait(min(POLL_INTERVAL, max(0.0, window.work_end - family.clock())))
    except BaseException as exc:
        fail("command" if admitted else "admission", str(exc))
        if not isinstance(exc, Exception):
            raise
    finally:
        if trace is not None:
            status = "unknown" if not polled else "running" if code is None else "exited"
            trace.before_retirement = (status, members, pipe_state())
        if child is not None:
            clean("close bootstrap gate", child.close_gate)
            if not tree_empty:
                if assigned:
                    clean("terminate owned tree", job.terminate)
                elif code is None:
                    # An unassigned bootstrap has never received a gate byte.
                    clean("stop ungated bootstrap", child.kill)
            while not closed_handle and not close_attempted:
                if code is None:
                    code = clean("query bootstrap retirement", child.poll)
                    if trace is not None and code is not None:
                        observe_exit(trace.timestamp(family.clock))
                if code is not None:
                    clean("close retired bootstrap handle", close_exited_handle)
                    break
                remaining = window.retirement_end(family.first_fault) - family.clock()
                if remaining <= 0:
                    break
                time.sleep(min(POLL_INTERVAL, remaining))
            if not closed_handle:
                cleanup_fault("bootstrap retirement not confirmed")
            if assigned and not tree_empty:
                while True:
                    count = clean("query owned tree retirement", job.active)
                    members = count
                    if (count == 0 and closed_handle and
                            family.clock() <= window.retirement_end(family.first_fault)):
                        tree_empty = True
                        break
                    remaining = window.retirement_end(family.first_fault) - family.clock()
                    if count is None or remaining <= 0:
                        break
                    time.sleep(min(POLL_INTERVAL, remaining))
            elif not assigned:
                tree_empty = closed_handle
            if not tree_empty:
                cleanup_fault("owned tree retirement not confirmed")
            # Assignment may fail before either pump starts.
            if "stdout" not in outputs:
                clean("close unread bootstrap stdout", child.output.close)
            if emit_stderr is not None and "stderr" not in outputs:
                clean("close unread bootstrap stderr", child.error_output.close)
        if job is not None:
            clean("close job", job.close)
        for stream, out in outputs.items():
            while not out.done.is_set():
                remaining = window.retirement_end(family.first_fault) - family.clock()
                if remaining <= 0:
                    break
                out.done.wait(min(POLL_INTERVAL, remaining))
            if (not out.done.is_set() or
                    out.finished_at > window.retirement_end(family.first_fault)):
                cleanup_fault(f"{stream} retirement not confirmed within cutoff")
            elif out.error is not None:
                cleanup.append(f"{stream} pump: {out.error}")
        # A synchronous kernel close can return successfully after the bound.
        # Earlier zero accounting and EOF do not make that retirement timely.
        if family.clock() > window.retirement_end(family.first_fault):
            cleanup_fault("command retirement completed after cutoff")
        cause = family._complete(token)
        if trace is not None:
            trace.last_active = members
            trace.bootstrap_handle_closed = closed_handle
            trace.tree_empty = tree_empty
            trace.pipes = pipe_state()
            trace.retired_at = trace.timestamp(family.clock)

    status = ("succeeded" if cause is None else "failed" if cause.command == name
              else "not-started" if declined and not cleanup else "cancelled")
    return Result(status, code, cause, tuple(cleanup), tree_empty,
                  all(out.done.is_set() for out in outputs.values()),
                  outputs["stdout"].tail if "stdout" in outputs else b"",
                  outputs["stderr"].tail if "stderr" in outputs else b"")
