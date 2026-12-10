"""Path-free, diagnostic-only timings for CI proofs; inactive outside the wrapper."""
from contextlib import contextmanager
from contextvars import ContextVar
import itertools
import json
import re
import sys
from threading import Lock
import time


_active = ContextVar("ci-profiler", default=None)
_parent = ContextVar("ci-profile-parent", default=None)
_name = re.compile(r"[a-z0-9][a-z0-9_.+-]{0,127}\Z")


def label(value):
    """Only bounded operation IDs, never paths, command arguments, or exception text."""
    if not isinstance(value, str) or not _name.fullmatch(value):
        raise ValueError("invalid CI profiling stage name")
    return value


class Recorder:
    def __init__(self, path):
        self.path = path
        self.origin = time.monotonic()
        self.ids = itertools.count(1)
        self.warned = False
        self.lock = Lock()

    def next_id(self):
        with self.lock:
            return next(self.ids)

    def write(self, row):
        with self.lock:
            try:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                with self.path.open("a", encoding="utf-8", newline="\n") as out:
                    out.write(json.dumps(row, separators=(",", ":")) + "\n")
            except OSError:
                # Telemetry cannot replace the original proof error/exit status.
                if not self.warned:
                    print("[CI-PROFILE] timings unavailable", file=sys.stderr)
                    self.warned = True


@contextmanager
def record_to(path):
    token = _active.set(Recorder(path))
    try:
        yield
    finally:
        _active.reset(token)


def has_recorder():
    return _active.get() is not None


@contextmanager
def stage(name, *, kind="scope"):
    recorder = _active.get()
    if recorder is None:
        yield
        return
    name = label(name)
    span_id = recorder.next_id()
    parent = _parent.get()
    token = _parent.set(span_id)
    started = time.monotonic()
    fields = {"status": "ok"}
    try:
        yield fields
    except BaseException:
        if "returncode" not in fields:
            fields["status"] = "error"
        raise
    finally:
        stopped = time.monotonic()
        _parent.reset(token)
        recorder.write({
            "version": 1, "stage": name, "kind": kind, "span": span_id, "parent": parent,
            "started_seconds": round(started - recorder.origin, 6),
            "seconds": round(stopped - started, 6),
            **fields,
        })


def call(name, fn, /, *args, **kwargs):
    """Measure a logical operation without inspecting its return value."""
    with stage(name):
        return fn(*args, **kwargs)
