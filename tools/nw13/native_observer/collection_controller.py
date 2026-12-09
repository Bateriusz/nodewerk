"""N2-C1: portable, controlled-peer collection fixture; never native evidence.

The caller owns the test peer and independently seeded copy observations.
There is deliberately no player launcher, Windows custody attestation, native
receipt producer, parity result, or GPU lifetime/retirement authority here.
"""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import queue
import stat
import subprocess
import tempfile
import threading
import time

TICKS = (400, 1999, 2000)
WIDTH, HEIGHT = 1920, 1080
FRAME_BYTES = WIDTH * HEIGHT * 16
MAX_EVENT = 8192
MAX_STATS = 65536
MAX_U64 = (1 << 64) - 1
ADAPTER_FIELDS = (
    "adapter_vendor_id", "adapter_device_id", "adapter_subsystem_id",
    "adapter_luid_low", "adapter_luid_high", "adapter_is_software",
    "adapter_identity_queried", "driver_version", "windows_build_number",
)


class Refused(ValueError):
    """The complete fixture arm is invalid, regardless of later success."""


def require(condition, reason):
    if not condition:
        raise Refused(reason)


def remaining(deadline):
    seconds = deadline - time.monotonic()
    require(seconds > 0, "deadline")
    return seconds


def exact(actual, expected):
    return type(actual) is type(expected) and actual == expected


def matches(actual, expected, *, closed=True):
    require(type(actual) is dict, "object required")
    require(not closed or actual.keys() == expected.keys(), "record fields")
    require(all(k in actual and exact(actual[k], v) for k, v in expected.items()),
            "record identity or type")


def unique_pairs(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result, "duplicate JSON key")
        result[key] = value
    return result


def invalid_constant(_):
    raise Refused("nonfinite JSON")


def decode(raw, limit):
    require(0 < len(raw) <= limit, "record length")
    try:
        data = json.loads(raw.decode("utf-8"), object_pairs_hook=unique_pairs,
                          parse_constant=invalid_constant)
    except (UnicodeError, ValueError, RecursionError) as exc:
        raise Refused("invalid JSON") from exc
    require(type(data) is dict, "JSON object required")
    return data


def digest_text(value):
    return (type(value) is str and len(value) == 64
            and all(c in "0123456789abcdef" for c in value))


def identity(st):
    require(st.st_ino != 0, "missing file identity")
    return st.st_dev, st.st_ino


def plain(st, mode):
    reparse = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
    return mode(st.st_mode) and not (getattr(st, "st_file_attributes", 0) & reparse)


def dir_chain(path):
    paths = (*reversed(path.parents), path)
    result = []
    for item in paths:
        st = item.lstat()
        require(plain(st, stat.S_ISDIR), "nonordinary directory")
        result.append((item, identity(st)))
    return tuple(result)


@dataclass(frozen=True, init=False)
class FixtureWorkspace:
    root: Path
    capture: Path
    stats: Path
    chain: tuple
    _claimed: bool

    @classmethod
    def create(cls, trusted_parent):
        parent = Path(os.path.abspath(trusted_parent))
        dir_chain(parent)
        root = Path(tempfile.mkdtemp(prefix="n2c1-fixture-", dir=parent))
        capture = root / "captures"
        capture.mkdir(mode=0o700)
        result = object.__new__(cls)
        for name, value in (("root", root), ("capture", capture),
                            ("stats", root / "stats.json"), ("chain", dir_chain(capture)),
                            ("_claimed", False)):
            object.__setattr__(result, name, value)
        return result

    def claim(self):
        require(self._claimed is False, "fixture workspace reused")
        object.__setattr__(self, "_claimed", True)
        self.check()
        require({p.name for p in self.root.iterdir()} == {"captures"}
                and not tuple(self.capture.iterdir()), "nonempty fixture workspace")

    def check(self):
        require(dir_chain(self.capture) == self.chain, "directory identity changed")
        require(self.capture.parent == self.root and self.stats == self.root / "stats.json",
                "fixture layout")

    def inventory(self, names):
        self.check()
        require({p.name for p in self.capture.iterdir()} == set(names), "capture inventory")
        require({p.name for p in self.root.iterdir()} == {"captures", "stats.json"},
                "session inventory")


def fingerprint(st):
    require(plain(st, stat.S_ISREG) and st.st_nlink == 1, "not an ordinary single-link file")
    return identity(st), st.st_size, st.st_mtime_ns, st.st_ctime_ns


def open_bound(path):
    before = fingerprint(path.lstat())
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(path, flags)
    try:
        require(fingerprint(os.fstat(fd)) == before == fingerprint(path.lstat()),
                "file changed at open")
        return fd, before
    except BaseException:
        os.close(fd)
        raise


def stable(path, fd, stamp):
    require(fingerprint(os.fstat(fd)) == stamp == fingerprint(path.lstat()),
            "file identity or contents changed")


def read_stats(workspace, expected, ordinal, deadline):
    remaining(deadline)
    workspace.check()
    fd, stamp = open_bound(workspace.stats)
    try:
        require(stamp[1] <= MAX_STATS, "stats too large")
        with os.fdopen(os.dup(fd), "rb") as stream:
            raw = stream.read(MAX_STATS + 1)
        stable(workspace.stats, fd, stamp)
        require(len(raw) == stamp[1], "short stats")
        data = decode(raw, MAX_STATS)
        matches(data, {**expected, "width": WIDTH, "height": HEIGHT,
                       "session_renders": ordinal, "fence_retired": True}, closed=False)
        remaining(deadline)
        return ordinal  # no raw stats or adapter identifiers in result
    finally:
        os.close(fd)


def hash_frame(path, fd, stamp, deadline):
    require(stamp[1] == FRAME_BYTES, "wrong frame length")
    stable(path, fd, stamp)
    os.lseek(fd, 0, os.SEEK_SET)
    h = hashlib.sha256()
    left = FRAME_BYTES
    while left:
        remaining(deadline)
        chunk = os.read(fd, min(left, 1 << 20))
        require(bool(chunk), "short frame")
        h.update(chunk)
        left -= len(chunk)
    require(not os.read(fd, 1), "extra frame bytes")
    stable(path, fd, stamp)
    remaining(deadline)
    return h.hexdigest()


@dataclass(frozen=True)
class FixtureRetirement:
    timeline: str
    queue: str
    fence: str
    generation: int
    submission: int
    target: int
    completed: int
    on_time: bool

    def valid(self, timeline, queue, fence):
        values = (self.generation, self.submission, self.target, self.completed)
        return (exact(self.timeline, timeline) and exact(self.queue, queue)
                and exact(self.fence, fence)
                and all(type(v) is int and 0 < v < MAX_U64 for v in values)
                and self.completed >= self.target and self.on_time is True)


@dataclass(frozen=True)
class FixtureCopyBytes:
    session: str
    tick: int
    list_generation: int
    submission: int
    copy_generation: int
    byte_count: int
    sha256: str


@dataclass(frozen=True)
class FixtureCopy:
    session: str
    tick: int
    ordinal: int
    package_sha256: str
    adapter: tuple
    render: FixtureRetirement
    copy: FixtureRetirement
    copy_generation: int
    readback: FixtureCopyBytes


@dataclass(frozen=True)
class FixtureResult:
    # The only positive output type. It cannot be an authenticated native receipt.
    frame_sha256: tuple[str, ...]
    kind: str = "synthetic-controlled-peer-only"


class BoundedLines:
    """Read a controlled fixture pipe, not an arbitrary native process."""

    def __init__(self, stream, max_lines):
        self.stream = stream
        self.events = queue.Queue(maxsize=max_lines + 1)
        self.thread = threading.Thread(target=self._pump, args=(max_lines,), daemon=True)
        self.thread.start()

    def _pump(self, max_lines):
        try:
            for _ in range(max_lines):
                raw = self.stream.readline(MAX_EVENT + 1)
                if not raw:
                    self.events.put(None)
                    return
                if len(raw) > MAX_EVENT or not raw.endswith(b"\n"):
                    self.events.put(Refused("unterminated or oversized pipe record"))
                    return
                self.events.put(raw)
            raw = self.stream.readline(MAX_EVENT + 1)
            self.events.put(None if not raw else Refused("extra pipe output"))
        except (OSError, ValueError):
            self.events.put(Refused("pipe read failure"))

    def next(self, deadline):
        try:
            item = self.events.get(timeout=remaining(deadline))
        except queue.Empty as exc:
            raise Refused("pipe timeout") from exc
        if isinstance(item, Refused):
            raise item
        remaining(deadline)
        return item

    def no_buffered(self):
        require(self.events.empty(), "unsolicited pipe output")


def collect_fixture(peer, workspace, *, session, package_sha256, adapter,
                    observations, timeline, queue_identity, fence_identity, deadline):
    """Consume only a caller-owned controlled peer. On failure never send later ticks.

    Portable identity/retirement facts are a fixture, not Windows locking, process
    attestation or GPU observations. The caller contains its test peer on refusal.
    No result or cleanup here can imply safe retirement of submitted GPU work.
    """
    held = []
    try:
        remaining(deadline)
        require(all(type(v) is str and bool(v) for v in
                    (session, timeline, queue_identity, fence_identity)), "session/timeline identity")
        require(digest_text(package_sha256), "package identity")
        require(type(adapter) is dict and set(adapter) == set(ADAPTER_FIELDS), "adapter fields")
        require(adapter["adapter_identity_queried"] is True, "adapter unavailable")
        require(all(type(adapter[k]) is int for k in ADAPTER_FIELDS
                    if k not in ("adapter_is_software", "adapter_identity_queried", "driver_version")),
                "adapter integer fields")
        require(type(adapter["adapter_is_software"]) is bool
                and type(adapter["driver_version"]) is str, "adapter types")
        require(type(observations) is tuple and len(observations) == len(TICKS), "copy observations")
        require(type(workspace) is FixtureWorkspace, "fixture workspace required")
        workspace.claim()
        expected = {**adapter, "package_sha256": package_sha256}
        stdout = BoundedLines(peer.stdout, 5)
        stderr = BoundedLines(peer.stderr, 0)
        matches(decode(stdout.next(deadline) or b"", MAX_EVENT), {"event": "ready", **expected})
        generations, copies, file_ids, previous_submission = set(), set(), set(), 0
        previous_target = 0
        for ordinal, (tick, obs) in enumerate(zip(TICKS, observations), 1):
            remaining(deadline)
            workspace.check()
            path = workspace.capture / f"tick_{tick}.rgba32f"
            require(not os.path.lexists(path), "preexisting capture")
            stdout.no_buffered()
            peer.stdin.write(f"render {tick}\n".encode("ascii"))
            peer.stdin.flush()
            matches(decode(stdout.next(deadline) or b"", MAX_EVENT),
                    {"event": "rendered", "ok": True, "tick": tick,
                     "capture": True, "stats": True, "exit_code": 0})
            read_stats(workspace, expected, ordinal, deadline)
            require(type(obs) is FixtureCopy and exact(obs.session, session)
                    and exact(obs.tick, tick) and exact(obs.ordinal, ordinal)
                    and exact(obs.package_sha256, package_sha256)
                    and type(obs.adapter) is tuple
                    and len(obs.adapter) == len(ADAPTER_FIELDS)
                    and all(exact(v, adapter[k]) for k, v in zip(ADAPTER_FIELDS, obs.adapter)),
                    "foreign copy observation")
            require(type(obs.render) is FixtureRetirement and type(obs.copy) is FixtureRetirement
                    and obs.render.valid(timeline, queue_identity, fence_identity)
                    and obs.copy.valid(timeline, queue_identity, fence_identity), "retirement missing or late")
            require(previous_submission < obs.render.submission < obs.copy.submission
                    and previous_target < obs.render.target < obs.copy.target
                    and obs.render.generation != obs.copy.generation
                    and not {obs.render.generation, obs.copy.generation} & generations,
                    "submission/list generation reused or unordered")
            require(type(obs.copy_generation) is int and 0 < obs.copy_generation < MAX_U64
                    and obs.copy_generation not in copies, "copy generation reused")
            readback = obs.readback
            require(type(readback) is FixtureCopyBytes
                    and exact(readback.session, session) and exact(readback.tick, tick)
                    and exact(readback.list_generation, obs.copy.generation)
                    and exact(readback.submission, obs.copy.submission)
                    and exact(readback.copy_generation, obs.copy_generation)
                    and exact(readback.byte_count, FRAME_BYTES)
                    and digest_text(readback.sha256), "foreign copy byte observation")
            workspace.check()
            fd, stamp = open_bound(path)
            held.append((path, fd, stamp, readback.sha256))
            require(stamp[0] not in file_ids, "duplicate capture file identity")
            require(hash_frame(path, fd, stamp, deadline) == readback.sha256, "copy digest mismatch")
            generations.update((obs.render.generation, obs.copy.generation))
            copies.add(obs.copy_generation)
            file_ids.add(stamp[0])
            previous_submission = obs.copy.submission
            previous_target = obs.copy.target
            workspace.inventory(p.name for p, *_ in held)
        stdout.no_buffered()
        remaining(deadline)
        peer.stdin.write(b"quit\n")
        peer.stdin.flush()
        matches(decode(stdout.next(deadline) or b"", MAX_EVENT),
                {"event": "shutdown", "ok": True, "fence_retired": True, "session_renders": 3})
        peer.stdin.close()
        require(peer.wait(timeout=remaining(deadline)) == 0, "peer exit")
        require(stdout.next(deadline) is None and stderr.next(deadline) is None, "extra output")
        workspace.inventory(p.name for p, *_ in held)
        for path, fd, stamp, digest in held:
            require(hash_frame(path, fd, stamp, deadline) == digest, "capture changed")
        read_stats(workspace, expected, 3, deadline)
        remaining(deadline)
        result = FixtureResult(tuple(digest for _, _, _, digest in held))
    except (OSError, TimeoutError, subprocess.TimeoutExpired) as exc:
        raise Refused("fixture I/O or timeout") from exc
    finally:
        for _, fd, _, _ in held:
            os.close(fd)
    remaining(deadline)
    return result
