"""Opt-in parent-side NW-55 observations, not deadlines or proof receipts."""

from contextlib import contextmanager, nullcontext
from dataclasses import dataclass
from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
import queue
import subprocess
import threading
import time

from nw55_phase_budget import BudgetExpired


SCHEMA = "nodewerk.native-phase-progress.v1"
ROLES = frozenset({
    "direct", "disabled", "linked", "neutral", "neutral-edited",
    "legacy-color", "legacy-color-linked", "actual-color", "actual-color-linked",
    "neutral-colors", "neutral-colors-edited", "bwsquare-producer-source",
    "neutral-static-lit", "neutral-static-lit-edited", "bwsquare-static-source",
    "neutral-motion-lit", "bwsquare-motion-source", "neutral-two-point", "neutral-two-point-edited",
    "source", "cold-edit", "level0", "static-source", "static-cold-edit", "static-bwsquare",
    "motion-neutral", "motion-source", "two-light-source", "two-light-cold-edit",
})
PHASES = frozenset({
    "work", "reader-eligibility", "source-authority", "source-staging",
    "package-compile", "shader-inspection", "dxc-output-role",
    "dxc-material-replay", "source-negatives", "dxc-negative-replay",
    "source-correspondence", "dxc-spatial-replay", "capture-role",
    "dxc-compact-compile", "dxc-compact-dump", "dxc-tree-compile", "dxc-tree-dump",
    "dxc-material-compile", "dxc-material-dump", "dxc-spatial-compile", "dxc-spatial-dump",
    "dxc-negative-period-compile", "dxc-negative-clock-compile", "dxc-negative-compile",
    "reader-launch", "reader-startup", "frame-submit", "frame-ack", "frame-accept",
    "reader-retire", "reader-cleanup", "capture-failure", "cleanup-failure",
    "reader-reload", "package-build", "package-verify", "dxc-probe-compile",
    "measurement-prepare", "measurement-verify", "measurement-capture",
})
MAX_RECORDS = 768
MAX_RECORD_BYTES = 960
MAX_BUFFER = 128
NO_PROGRESS = nullcontext()


def category(error):
    """Observe known exception classes without rendering tool messages."""
    if type(error) is subprocess.TimeoutExpired:
        return "subprocess-timeout"
    if type(error) is subprocess.CalledProcessError:
        return "subprocess-error"
    if type(error) is TimeoutError:
        return "timeout"
    if (type(error).__module__, type(error).__name__) == ("native_wait_observation", "OuterDeadlineExpired"):
        return "legacy-outer-expiry"
    if type(error) in (KeyboardInterrupt, SystemExit):
        return "interrupted"
    if isinstance(error, OSError):
        return "io-error"
    return "verification-error"


@dataclass(frozen=True)
class Event:
    seq: int
    phase: str
    role: str | None
    ordinal: int | None
    tick: int | None
    unit: int | None
    started: float
    parent: int | None


class Observer:
    """The diagnostic sink runs on a daemon; it never owns proof execution.

    Thread setup and note calls only enqueue fixed-size strings on the parent.
    The terminal trace record is written by the sink only after a complete
    drain. A blocked sink, hard cancellation or missing trailer leaves an
    incomplete trace, never a successful measurement.
    """

    def __init__(self, sink, *, clock=time.monotonic, utc_clock=time.time,
                 buffer=MAX_BUFFER, record_limit=MAX_RECORDS):
        self._clock = clock
        self._clock_zero = clock()
        self._utc_zero = utc_clock()
        self._sink = sink
        self._queue = queue.Queue(maxsize=min(MAX_BUFFER, max(1, buffer)))
        self._record_limit = min(MAX_RECORDS, max(1, record_limit))
        self._closed = threading.Event()
        self._invalid = threading.Event()
        self._sequence = 0
        self._stack = []
        self._first_fault = None
        self._work_started = None
        self._work_deadline = None
        self._native_fence_ms = None
        self._command_limit = None
        self._selected_limits = {}
        self._worker = threading.Thread(target=self._drain, daemon=True)
        self._worker.start()

    @property
    def work_deadline(self):
        return self._work_deadline

    def begin_work(self, started, deadline, *, native_fence_ms=None):
        self._work_started = started
        self._work_deadline = deadline
        self._native_fence_ms = native_fence_ms

    def note_selected_limit(self, selection):
        """Attach measured command admission to the current span, not its parent."""
        if self._stack:
            self._selected_limits[self._stack[-1].seq] = selection

    def note_command_limit(self, error, failure, *, cap_owner, selection=None):
        """Keep typed provenance for this exact exception, without rendering it."""
        if failure not in ("global-work-exhausted-before-start", "subprocess-timeout") or cap_owner not in (
                "global-work", "phase-work", "subprocess-local", "unknown"):
            self._invalid.set()
            return
        self._command_limit = error, failure, cap_owner, selection

    def _limit_fields(self, selection):
        if selection is None:
            return {}
        return dict(selected_timeout_cap_owner=selection.owner,
                    selected_timeout_ms=self._number(selection.seconds),
                    selected_phase=selection.phase,
                    phase_remaining_at_selection_ms=(None if selection.phase_remaining_seconds is None else
                                                     self._number(selection.phase_remaining_seconds)))

    def _emit(self, row):
        if self._closed.is_set():
            return
        if self._sequence >= self._record_limit:
            self._invalid.set()
            return
        self._sequence += 1
        row.update(schema=SCHEMA, seq=self._sequence)
        try:
            wire = json.dumps(row, separators=(",", ":"), allow_nan=False)
            if len(wire) > MAX_RECORD_BYTES:
                self._invalid.set()
            else:
                self._queue.put_nowait(wire)
        except (queue.Full, ValueError, TypeError):
            self._invalid.set()

    def _number(self, seconds):
        return max(0, round(seconds * 1000))

    def _log(self, kind, event, now, *, error=None, secondary=False):
        relative = now - self._clock_zero
        row = dict(event=kind, id=event.seq, parent=event.parent, phase=event.phase,
                   role=event.role, frame=event.ordinal, tick=event.tick, unit=event.unit,
                   utc=datetime.fromtimestamp(self._utc_zero + relative, timezone.utc).isoformat(
                       timespec="milliseconds"),
                   elapsed_ms=self._number(relative),
                   work_elapsed_ms=(None if self._work_started is None else
                                    self._number(now - self._work_started)),
                   duration_ms=self._number(now - event.started),
                   # A caller's phase spans mixed proof operations. A passed
                   # work deadline or effective hint does not independently
                   # establish a cap governing the whole observed phase.
                   deadline_owner="unknown",
                   configured_native_fence_ms=self._native_fence_ms,
                   configured_work_ms=(None if self._work_deadline is None else
                                       self._number(self._work_deadline - self._work_started)),
                   global_work_remaining_ms=(None if self._work_deadline is None else
                                             self._number(self._work_deadline - now)),
                   effective_remaining_ms=None)
        selection = self._selected_limits.pop(event.seq, None) if kind != "START" else None
        if error is not None:
            failure, cap_owner, expiry = category(error), "unknown", "unknown"
            if isinstance(error, BudgetExpired):
                selection = error.selection
                cap_owner = expiry = selection.owner
                failure = cap_owner + ("-exhausted-before-start" if error.before_start else "-exhausted")
            elif self._command_limit is not None and error is self._command_limit[0]:
                _, failure, cap_owner, typed = self._command_limit
                if typed is not None:
                    selection = typed
                if failure == "global-work-exhausted-before-start":
                    expiry = "global-work"
            row.update(failure=failure, first_fault=self._first_fault, secondary=secondary,
                       selected_timeout_cap_owner=cap_owner, timeout_owner=expiry)
        if selection is not None:
            row.update(self._limit_fields(selection))
        self._emit(row)

    def _make(self, phase, role, frame, tick, unit, deadline, effective):
        if (phase not in PHASES or (role is not None and role not in ROLES) or
                (frame is not None and (type(frame) is not int or not 1 <= frame <= 23)) or
                (tick is not None and (type(tick) is not int or not 0 <= tick < 2**32)) or
                (unit is not None and (type(unit) is not int or not 1 <= unit <= 4096)) or
                (deadline is not None and not math.isfinite(deadline)) or type(effective) is not bool):
            self._invalid.set()
            return None
        return Event(self._sequence + 1, phase, role, frame, tick, unit, self._clock(),
                     self._stack[-1].seq if self._stack else None)

    def fault(self, phase, error, *, role=None, deadline=None, effective=False, secondary=False):
        """Supplemental observation before cleanup can mask the stock error."""
        if self._invalid.is_set():
            return
        try:
            current = self._make(phase, role, None, None, None, deadline, effective)
            if current is None:
                return
            secondary = secondary and self._first_fault is not None
            if self._first_fault is None:
                self._first_fault = current.seq
            self._log("FAIL", current, current.started, error=error, secondary=secondary)
        except Exception:
            self._invalid.set()

    @contextmanager
    def span(self, phase, *, role=None, frame=None, tick=None, unit=None, deadline=None, effective=False):
        current = None
        if not self._invalid.is_set():
            try:
                current = self._make(phase, role, frame, tick, unit, deadline, effective)
                if current is not None:
                    self._stack.append(current)
                    self._log("START", current, current.started)
            except Exception:
                self._invalid.set()
        try:
            yield
        except BaseException as error:
            if current is not None and not self._invalid.is_set():
                try:
                    secondary = (phase in ("reader-cleanup", "cleanup-failure")
                                 and self._first_fault is not None)
                    if self._first_fault is None:
                        self._first_fault = current.seq
                    self._log("FAIL", current, self._clock(), error=error, secondary=secondary)
                except Exception:
                    self._invalid.set()
            raise
        else:
            if current is not None and not self._invalid.is_set():
                try:
                    self._log("END", current, self._clock())
                except Exception:
                    self._invalid.set()
        finally:
            if current is not None and self._stack and self._stack[-1] is current:
                self._stack.pop()

    def _drain(self):
        try:
            while True:
                try:
                    wire = self._queue.get(timeout=0.01)
                except queue.Empty:
                    if not self._closed.is_set():
                        continue
                    break
                self._sink(wire)
            self._sink(json.dumps(dict(schema=SCHEMA, event="TRACE",
                                       status="incomplete" if self._invalid.is_set() else "drained",
                                       attempted_records=self._sequence), separators=(",", ":")))
        except Exception:
            # There is no trustworthy trace trailer if the sink itself fails.
            self._invalid.set()
        finally:
            if isinstance(self._sink, ConsoleSidecar):
                try:
                    self._sink.close()
                except OSError:
                    self._invalid.set()

    def finish(self, timeout=0.1):
        """Call only after completing the original proof and its stock receipt."""
        self._closed.set()
        self._worker.join(timeout=min(max(0., timeout), 0.1))
        if self._worker.is_alive():
            self._invalid.set()
        return not self._invalid.is_set()


class ConsoleSidecar:
    """Flush parent-owned lines and keep a separate fixed-path sidecar."""

    def __init__(self, stream, path):
        # A daemon blocked in the process's Python BufferedWriter lock can
        # crash interpreter shutdown. Own a duplicated raw descriptor instead.
        self._console = os.dup(stream.fileno())
        self._path = Path(path)
        self._output = None

    @staticmethod
    def _write(fd, raw):
        pending = memoryview(raw)
        while pending:
            count = os.write(fd, pending)
            if count <= 0:
                raise BrokenPipeError()
            pending = pending[count:]

    def __call__(self, wire):
        raw = (wire + "\n").encode("ascii")
        if self._output is None:
            self._output = self._path.open("xb", buffering=0)
        # Raw descriptor writes have no Python buffering. Do not retain a
        # terminal marker in the sidecar until it reached the console sink.
        self._write(self._console, b"NW55 " + raw)
        self._write(self._output.fileno(), raw)

    def close(self):
        try:
            if self._output is not None:
                self._output.close()
        finally:
            os.close(self._console)


def span(observer, phase, **fields):
    return NO_PROGRESS if observer is None else observer.span(phase, **fields)
