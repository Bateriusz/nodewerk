"""Bounded custody of observed Studio waits; collector expiry is not a GPU result."""
from __future__ import annotations

from pathlib import Path
import hashlib
import io
import json
import re

MAX_LINE = 1024
BEGIN = "NW_NATIVE_FENCE_BEGIN="
RETURN = "NW_NATIVE_FENCE="
STAGES = frozenset(("frame_wait", "shutdown_wait", "release_platform_wait"))
SCOPES = frozenset(("small_native_phase", "fhd_session"))
COMMAND_BYTES = 4096
COMMAND_LINE = 256
EVENT_BYTES = 16 * 1024
STDERR_BYTES = 16 * 1024
TRUNCATED = b"NW_NATIVE_DIAGNOSTICS_TRUNCATED=1"
BEGIN_FIELDS = frozenset(("stage", "target", "timeout_ms", "qpc", "qpc_known",
                          "qpc_frequency", "frequency_known"))
RETURN_FIELDS = frozenset(("stage", "target", "exit", "timeout_ms", "pre", "pre_known",
                           "post", "post_known", "event_called", "event_hr", "wait_called",
                           "wait", "wait_error", "qpc_before", "qpc_after", "qpc_frequency", "reason"))


class OuterDeadlineExpired(ValueError):
    def __init__(self):
        super().__init__("outer capture deadline expired")


def parse_record(line, *, begin):
    """Admit only the actual fixed numeric trace, never diagnostic prose."""
    prefix, fields = (BEGIN, BEGIN_FIELDS) if begin else (RETURN, RETURN_FIELDS)
    if type(line) is not str or len(line) > MAX_LINE or not line.isascii() or not line.startswith(prefix):
        return None
    result = {}
    for token in line[len(prefix):].split(" "):
        pair = token.split(":")
        if len(pair) != 2 or pair[0] in result:
            return None
        key, value = pair
        if key == "stage":
            if value not in STAGES:
                return None
            result[key] = value
        else:
            if not re.fullmatch(r"(?:0x[0-9A-Fa-f]{8}|[0-9]{1,20})", value):
                return None
            number = int(value, 16 if value.startswith("0x") else 10)
            if number > 2**64 - 1:
                return None
            result[key] = number
    if set(result) != fields or not 1 <= result["timeout_ms"] <= 360000:
        return None
    flags = ("qpc_known", "frequency_known") if begin else ("pre_known", "post_known", "event_called", "wait_called")
    if any(result[key] not in (0, 1) for key in flags):
        return None
    if begin and ((result["qpc_known"] == 0 and result["qpc"] != 0) or
                  (result["frequency_known"] == 0 and result["qpc_frequency"] != 0) or
                  (result["frequency_known"] == 1 and result["qpc_frequency"] == 0)):
        return None
    return result


def _need(condition, reason):
    if not condition:
        raise ValueError("native wait custody: " + reason)


def _uint(value):
    return type(value) is int and 0 <= value <= 2**64 - 1


def _json(raw):
    def unique(pairs):
        result = {}
        for key, value in pairs:
            _need(key not in result, "duplicate JSON key")
            result[key] = value
        return result
    return json.loads(raw, object_pairs_hook=unique,
                      parse_constant=lambda value: (_ for _ in ()).throw(ValueError("nonfinite JSON")))


def event_bytes(events):
    return (json.dumps(events, sort_keys=True, allow_nan=False) + "\n").encode("utf-8")


class CommandJournal:
    """Capture-time collector intent/ack custody, not a native wait observation."""
    def __init__(self, path, role, package_sha256, roles):
        _need(role in roles, "unknown capture role")
        self.path, self.ticks = Path(path), tuple(roles[role])
        self.rows, self.size, self.ordinal = 0, 0, 0
        self.pending, self.last_offset, self.quits = None, 0, []
        self.path.open("xb").close()
        self._write({"event": "launch", "version": 1, "role": role, "package_sha256": package_sha256})

    def _write(self, row):
        raw = (json.dumps(row, sort_keys=True, separators=(",", ":"), allow_nan=False) + "\n").encode("ascii")
        _need(len(raw) <= COMMAND_LINE and self.size + len(raw) <= COMMAND_BYTES and
              self.rows < 2 * len(self.ticks) + 3, "command journal bound exceeded")
        with self.path.open("ab") as stream:
            stream.write(raw)
            stream.flush()
        self.rows += 1
        self.size += len(raw)

    def submit(self, tick, stderr_start):
        _need(self.pending is None and not self.quits and self.ordinal < len(self.ticks) and
              type(tick) is int and tick == self.ticks[self.ordinal] and
              _uint(stderr_start) and stderr_start >= self.last_offset, "invalid render submission")
        self.ordinal += 1
        self.pending = {"ordinal": self.ordinal, "tick": tick, "stderr_start": stderr_start}
        self._write({"event": "submit", **self.pending})
        self.last_offset = stderr_start

    def acknowledge(self, tick):
        _need(self.pending is not None and not self.quits and tick == self.pending["tick"], "invalid render acknowledgement")
        self._write({"event": "ack", "ordinal": self.ordinal, "tick": tick})
        self.pending = None

    def quit(self, kind):
        _need(kind in ("normal", "cleanup") and kind not in self.quits and
              (kind == "cleanup" or (not self.quits and self.pending is None)), "invalid quit ordering")
        self._write({"event": "quit", "kind": kind})
        self.quits.append(kind)


def _command_state(raw, roles, package_sha256, stderr_size):
    _need(type(raw) is bytes and 0 < len(raw) <= COMMAND_BYTES and raw.endswith(b"\n") and
          raw.isascii() and b"\r" not in raw,
          "incomplete command journal")
    lines = raw.splitlines(keepends=True)
    _need(all(len(line) <= COMMAND_LINE for line in lines), "oversized command record")
    rows = [_json(line) for line in lines]
    first = rows[0]
    _need(type(first) is dict and set(first) == {"event", "version", "role", "package_sha256"} and
          first["event"] == "launch" and type(first["version"]) is int and first["version"] == 1 and
          type(first["role"]) is str and first["role"] in roles and
          first["package_sha256"] == package_sha256, "invalid launch identity")
    ticks = tuple(roles[first["role"]])
    _need(len(rows) <= 2 * len(ticks) + 3, "too many command records")
    pending, ordinal, offset, acks, quits = None, 0, 0, [], []
    for row in rows[1:]:
        _need(type(row) is dict, "nonobject command record")
        if row.get("event") == "submit":
            _need(set(row) == {"event", "ordinal", "tick", "stderr_start"} and
                  pending is None and not quits and ordinal < len(ticks) and
                  type(row["ordinal"]) is int and row["ordinal"] == ordinal + 1 and
                  type(row["tick"]) is int and row["tick"] == ticks[ordinal] and
                  _uint(row["stderr_start"]) and offset <= row["stderr_start"] <= stderr_size,
                  "invalid journal submission")
            ordinal += 1
            offset = row["stderr_start"]
            pending = {key: row[key] for key in ("ordinal", "tick", "stderr_start")}
        elif row.get("event") == "ack":
            _need(set(row) == {"event", "ordinal", "tick"} and pending is not None and not quits and
                  type(row["ordinal"]) is int and row["ordinal"] == pending["ordinal"] and
                  type(row["tick"]) is int and row["tick"] == pending["tick"], "invalid journal acknowledgement")
            acks.append(row["tick"])
            pending = None
        elif row.get("event") == "quit":
            _need(set(row) == {"event", "kind"} and row["kind"] in ("normal", "cleanup") and
                  row["kind"] not in quits and (row["kind"] == "cleanup" or
                  (not quits and pending is None)), "invalid journal quit")
            quits.append(row["kind"])
        else:
            raise ValueError("native wait custody: unknown command record")
    return pending, acks, ordinal


def _check_stdout(raw, package_sha256, acks, submitted):
    events = _json(raw)
    _need(type(events) is list, "invalid stdout event collection")
    if not events and submitted == 0:
        return
    _need(bool(events) and type(events[0]) is dict and events[0].get("event") == "ready" and
          events[0].get("package_sha256") == package_sha256 and
          events[0].get("adapter_identity_queried") is True, "missing matching native ready event")
    rendered = events[1:]
    if rendered and rendered[-1].get("event") == "shutdown":
        _need(rendered[-1] == {"event": "shutdown", "ok": True, "fence_retired": True,
                              "session_renders": len(acks)}, "invalid native shutdown event")
        rendered = rendered[:-1]
    expected = [{"event": "rendered", "ok": True, "tick": tick, "capture": True, "stats": True,
                 "exit_code": 0} for tick in acks]
    _need(event_bytes(rendered) == event_bytes(expected), "journal acknowledgements differ from native stdout")


def _observation(scope, active=None, first=None, returned=None, incomplete=False):
    _need(scope in SCOPES, "unknown deadline scope")
    return {"status": "outer_deadline_expired", "scope": scope,
            "wait_result": "observed" if returned is not None else "unavailable",
            "message": "outer deadline expired; wait " + ("return observed" if returned else "result unavailable"),
            "active_render": active, "begin": first, "returned": returned, "diagnostics_incomplete": incomplete}


def replay_outer_expiry(scope, stderr, *, commands, events, roles, package_sha256,
                        stderr_size=None, commands_size=None, events_size=None):
    """Reconstruct claims from archived bytes; receipt fields supply no authority."""
    stderr_size = len(stderr) if stderr_size is None else stderr_size
    commands_size = len(commands) if commands_size is None else commands_size
    events_size = len(events) if events_size is None else events_size
    _need(all(type(raw) is bytes for raw in (stderr, commands, events)) and
          all(_uint(size) for size in (stderr_size, commands_size, events_size)) and
          all(size >= len(raw) for size, raw in ((stderr_size, stderr), (commands_size, commands), (events_size, events))),
          "invalid diagnostic lengths")
    if (not commands or len(commands) != commands_size or len(commands) > COMMAND_BYTES or
            not commands.endswith(b"\n") or not events or len(events) != events_size or len(events) > EVENT_BYTES):
        return _observation(scope, incomplete=True)
    active, acks, submitted = _command_state(commands, roles, package_sha256, stderr_size)
    _check_stdout(events, package_sha256, acks, submitted)
    reconstructed = b"NW_NATIVE_DIAGNOSTICS_TRUNCATED=" in stderr
    _need(not reconstructed or (TRUNCATED in stderr.splitlines() and stderr_size > len(stderr)),
          "contradictory reconstructed stderr length or marker")
    incomplete = len(stderr) != stderr_size or len(stderr) > STDERR_BYTES or reconstructed
    if active is None or incomplete:
        return _observation(scope, active=active, incomplete=incomplete)
    stream = io.BytesIO(stderr)
    stream.seek(active["stderr_start"])
    first, returned, incomplete = _render_wait_records(stream)
    if incomplete:
        return _observation(scope, active=active, incomplete=True)
    return _observation(scope, active, first, returned, incomplete)


def _read_bounded(path, limit):
    path = Path(path)
    _need(not path.is_symlink(), "linked diagnostic file")
    size = path.stat().st_size
    with path.open("rb") as stream:
        return stream.read(limit), size


def outer_expiry_record(path, scope, *, commands=None, events=(), roles=None, package_sha256="", active_render=None):
    """Record current raw custody after bounded cleanup; never infer a native return."""
    # A legacy receipt cursor is not evidence. Callers without the journal
    # receive an explicitly unavailable result, never a scan authorized by it.
    if commands is None or roles is None:
        return _observation(scope, incomplete=True)
    try:
        stderr, stderr_size = _read_bounded(path, STDERR_BYTES)
        journal, journal_size = _read_bounded(commands, COMMAND_BYTES)
        return replay_outer_expiry(scope, stderr, commands=journal, events=event_bytes(events),
                                   roles=roles, package_sha256=package_sha256,
                                   stderr_size=stderr_size, commands_size=journal_size)
    except (OSError, ValueError):
        return _observation(scope, incomplete=True)


def _render_wait_records(stream):
    first = returned = parsed_first = None
    incomplete = False
    while raw := stream.readline(MAX_LINE + 1):
        if len(raw) > MAX_LINE or not raw.endswith(b"\n"):
            incomplete = True
            if raw.startswith(BEGIN.encode("ascii")):
                first = parsed_first = returned = None
            while raw and not raw.endswith(b"\n"):
                raw = stream.readline(MAX_LINE + 1)
            continue
        line = raw.rstrip(b"\r\n").decode("ascii", errors="replace")
        if line.startswith(BEGIN):
            parsed = parse_record(line, begin=True)
            if parsed is None:
                incomplete = True
                first = parsed_first = returned = None
            elif parsed["stage"] == "frame_wait":
                first, parsed_first, returned = line, parsed, None
        elif line.startswith(RETURN):
            parsed = parse_record(line, begin=False)
            if parsed is None:
                incomplete = True
            elif (parsed_first is not None and parsed["stage"] == "frame_wait" and
                  (parsed["target"], parsed["timeout_ms"]) ==
                  (parsed_first["target"], parsed_first["timeout_ms"])):
                returned = line
    return first, returned, incomplete


def valid_outer_expiry(record, stderr, **custody):
    try:
        expected = replay_outer_expiry(record["scope"], stderr, **custody)
        return event_bytes(record) == event_bytes(expected)
    except (KeyError, TypeError, ValueError, AttributeError):
        return False


def bounded_stderr(path, limit, observation=None):
    """Keep exact begin/return lines plus head/tail inside the original byte cap."""
    path = Path(path)
    if path.is_symlink():
        raise OSError("nonordinary diagnostic file")
    observed = path.stat().st_size
    with path.open("rb") as stream:
        if observed <= limit:
            return stream.read(limit), observed
        # Reinjected lines preserve useful context, never a verifiable original
        # byte range. replay_outer_expiry rejects associations from this marker.
        first, returned, _ = _render_wait_records(stream)
        kept = [line for line in (first, returned) if line is not None]
        middle = b"\n" + TRUNCATED + b"\n" + b"".join(line.encode("ascii") + b"\n" for line in kept)
        if len(middle) >= limit:
            raise ValueError("offline observation exceeds diagnostic cap")
        head = (limit - len(middle)) // 2
        tail = limit - len(middle) - head
        stream.seek(0)
        first = stream.read(head)
        stream.seek(-tail, 2)
        return first + middle + stream.read(tail), observed


TWO_LOAD_ROLE = "actor_neutral_reload"
TWO_LOAD_TICKS = (174541,) * 3
_TWO_LOAD_TICK = TWO_LOAD_TICKS[0]
_TWO_LOAD_SEQUENCE = (("render", 1, "a", {"tick": _TWO_LOAD_TICK}),
                      ("load", 1, "a", {"target": "c"}),
                      ("render", 2, "c", {"tick": _TWO_LOAD_TICK}),
                      ("load", 2, "c", {"target": "a"}),
                      ("render", 3, "a", {"tick": _TWO_LOAD_TICK}))
_TWO_LOAD_ROWS = 17
_TWO_LOAD_CLEANUP_NS = 30_000_000_000
_TWO_LOAD_WAIT_MS = 5000
_TWO_LOAD_EXTENT = (96, 96)
_TWO_LOAD_FRAME_BYTES = 96 * 96 * 16
_TWO_LOAD_STATS_BYTES = 64 * 1024
_TWO_LOAD_RENDERED = {"event": "rendered", "ok": True, "tick": _TWO_LOAD_TICK,
                      "capture": True, "stats": True, "exit_code": 0}
_TWO_LOAD_SHUTDOWN = {"event": "shutdown", "ok": True, "fence_retired": True, "session_renders": 3}
_TWO_LOAD_RELOAD = {"event": "reload", "ok": True, "requires_device_recreation": False, "exit_code": 0,
                    "reused_resources": 14, "recreated_resources": 1,
                    "reused_root_signatures": 12, "recreated_root_signatures": 0,
                    "reused_pipelines": 18, "recreated_pipelines": 4,
                    "executed_init_dispatches": 18, "skipped_init_dispatches": 0}


def _sha256(raw):
    return hashlib.sha256(raw).hexdigest()


def _digest(value):
    return type(value) is str and re.fullmatch(r"[a-f0-9]{64}", value) is not None


def _native_event(raw):
    _need(type(raw) is bytes and 0 < len(raw) <= MAX_LINE and raw.isascii() and raw.endswith(b"\n")
          and b"\n" not in raw[:-1] and b"\r" not in raw.removesuffix(b"\r\n"),
          "invalid native stdout line")
    event = _json(raw)
    _need(type(event) is dict, "nonobject native stdout event")
    return event


def two_load_ready(raw_line, a_sha256):
    """Check a complete original LF/CRLF host line and return the observed adapter."""
    from bunt_film_native import adapter_identity

    return adapter_identity(_native_event(raw_line), a_sha256)


def two_load_shutdown(raw_line):
    event = _native_event(raw_line)
    _need(event_bytes(event) == event_bytes(_TWO_LOAD_SHUTDOWN), "invalid two-load retirement")
    return event


def _snapshot_bytes(path, limit):
    path = Path(path)
    _need(not path.is_symlink() and path.is_file(), "missing or nonordinary frame snapshot")
    with path.open("rb") as stream:
        return stream.read(limit + 1)


class _TwoLoadState:
    """The closed v2 command sequence shared by writing and offline replay."""

    def __init__(self, a_sha256, c_sha256, end_ns):
        _need(_digest(a_sha256) and _digest(c_sha256) and a_sha256 != c_sha256 and
              _uint(end_ns) and end_ns > _TWO_LOAD_CLEANUP_NS, "invalid two-load launch authority")
        self.packages = {"a": a_sha256, "c": c_sha256}
        self.launch = {"event": "launch", "version": 2, "role": TWO_LOAD_ROLE, **self.packages, "end_ns": end_ns}
        self.end_ns = end_ns
        self.work_ns = end_ns - _TWO_LOAD_CLEANUP_NS
        self.position = self.offset = 0
        self.acknowledged = False
        self.pending = self.expiry = self.adapter = None
        self.current = "a"
        self.acks, self.frames, self.quits = [], [], []

    def submission(self):
        _need(self.expiry is None and not self.quits and self.pending is None and
              self.position < len(_TWO_LOAD_SEQUENCE), "invalid two-load submission order")
        op, ordinal, current, extra = _TWO_LOAD_SEQUENCE[self.position]
        return {"event": "submit", "op": op, "ordinal": ordinal, "current": current, **extra}

    def submit(self, row, stderr_size):
        expected = self.submission()
        _need(set(row) == {*expected, "stderr_start", "deadline_ns"} and
              event_bytes({key: row[key] for key in expected}) == event_bytes(expected),
              "invalid two-load submission identity")
        _need(_uint(row["stderr_start"]) and self.offset <= row["stderr_start"] <= stderr_size,
              "invalid two-load stderr offset")
        _need(_uint(row["deadline_ns"]) and 0 < row["deadline_ns"] <= self.work_ns,
              "invalid two-load operation deadline")
        self.offset = row["stderr_start"]
        self.pending = row

    def acknowledgement(self):
        _need(self.expiry is None and not self.quits and self.pending is not None and not self.acknowledged,
              "invalid two-load acknowledgement order")
        pending = self.pending
        owner = pending.get("target", pending["current"])
        return {"event": "ack", "op": pending["op"], "ordinal": pending["ordinal"], "current": owner,
                "stdout_index": len(self.acks) + 1}

    def expect_ack(self, row):
        if row["op"] == "render":
            return _TWO_LOAD_RENDERED
        return {**_TWO_LOAD_RELOAD, "package_sha256": self.packages[row["current"]]}

    def acknowledge(self, row):
        expected = self.acknowledgement()
        _need(set(row) == {*expected, "event_sha256"} and _digest(row["event_sha256"]) and
              event_bytes({key: row[key] for key in expected}) == event_bytes(expected),
              "invalid two-load acknowledgement identity")
        self.acks.append(row)
        if row["op"] == "load":
            self.current = row["current"]
            self.position += 1
            self.pending = None
        else:
            self.acknowledged = True

    def snapshot(self, stats_path, capture_path):
        from bunt_film_native import adapter_identity, readback_stats_bytes, reader_contract

        _need(self.expiry is None and not self.quits and self.pending is not None and self.acknowledged,
              "frame snapshot without render acknowledgement")
        ordinal = self.pending["ordinal"]
        package = self.packages[self.current]
        stats = _snapshot_bytes(stats_path, _TWO_LOAD_STATS_BYTES)
        capture = _snapshot_bytes(capture_path, _TWO_LOAD_FRAME_BYTES)
        _need(0 < len(stats) <= _TWO_LOAD_STATS_BYTES and len(capture) == _TWO_LOAD_FRAME_BYTES,
              "wrong frame snapshot extent")
        document = _json(stats)
        _need(type(document) is dict and set(reader_contract.ADAPTER) <= set(document),
              "missing frame snapshot adapter")
        adapter = self.adapter
        if adapter is None:
            adapter = adapter_identity({"event": "ready", "package_sha256": package,
                                        "adapter_identity_queried": document.get("adapter_identity_queried"),
                                        **{key: document[key] for key in reader_contract.ADAPTER}}, package)
        readback_stats_bytes(stats, adapter, package, ordinal, offline_frame_wait_ms=_TWO_LOAD_WAIT_MS,
                             extent=_TWO_LOAD_EXTENT)
        return {"event": "frame", "ordinal": ordinal, "current": self.current, "tick": _TWO_LOAD_TICK,
                "stats_sha256": _sha256(stats), "capture_sha256": _sha256(capture)}, adapter

    def frame(self, row, adapter):
        self.frames.append({key: value for key, value in row.items() if key != "event"} |
                           {"package_sha256": self.packages[self.current]})
        self.adapter = adapter
        self.position += 1
        self.acknowledged = False
        self.pending = None

    def deadline(self, row, stdout_size, stderr_size):
        deadline = self.work_ns if self.pending is None else self.pending["deadline_ns"]
        _need(self.expiry is None and "cleanup" not in self.quits and
              set(row) == {"event", "at_ns", "stderr_stop", "stdout_stop"}, "invalid first two-load expiry")
        _need(_uint(row["at_ns"]) and deadline <= row["at_ns"] <= self.end_ns,
              "first two-load expiry is outside its deadline")
        _need(_uint(row["stderr_stop"]) and self.offset <= row["stderr_stop"] <= stderr_size and
              _uint(row["stdout_stop"]) and row["stdout_stop"] <= stdout_size and
              (row["stdout_stop"] > 0 or (self.pending is None and self.position == 0)),
              "invalid first two-load stream boundary")
        self.expiry = row

    def quit(self, row):
        _need(set(row) == {"event", "kind"} and row["kind"] in ("normal", "cleanup") and
              row["kind"] not in self.quits and "cleanup" not in self.quits, "invalid two-load quit")
        if row["kind"] == "normal":
            _need(self.expiry is None and self.pending is None and self.position == len(_TWO_LOAD_SEQUENCE),
                  "premature normal quit")
        self.quits.append(row["kind"])

    def active_operation(self):
        if self.pending is not None:
            active = {key: value for key, value in self.pending.items() if key != "event"}
            active["acknowledged"] = self.acknowledged
            if active["op"] == "load":
                active["target_package_sha256"] = self.packages[active["target"]]
        elif "normal" in self.quits:
            active = {"op": "shutdown"}
        elif self.expiry["stdout_stop"] == 0:
            active = {"op": "startup"}
        else:
            active = {"op": "between_commands"}
        return {**active, "current_package_sha256": self.packages[self.current]}


class TwoLoadJournal:
    """Opt-in A→C→A actor capture custody, with original native line hashes."""

    def __init__(self, path, a_sha256, c_sha256, end_ns):
        self.path = Path(path)
        self._state = _TwoLoadState(a_sha256, c_sha256, end_ns)
        self.rows = self.size = 0
        self.path.open("xb").close()
        self._write(self._state.launch)

    def _write(self, row):
        raw = (json.dumps(row, sort_keys=True, separators=(",", ":"), allow_nan=False) + "\n").encode("ascii")
        _need(len(raw) <= COMMAND_LINE and self.size + len(raw) <= COMMAND_BYTES and
              self.rows < _TWO_LOAD_ROWS, "two-load command journal bound exceeded")
        with self.path.open("ab") as stream:
            stream.write(raw)
        self.rows += 1
        self.size += len(raw)

    def _submit(self, op, extra, stderr_start, deadline_ns):
        row = {**self._state.submission(), "op": op, **extra,
               "stderr_start": stderr_start, "deadline_ns": deadline_ns}
        self._state.submit(row, 2**64 - 1)
        self._write(row)

    def submit_render(self, tick, stderr_start, deadline_ns):
        self._submit("render", {"tick": tick}, stderr_start, deadline_ns)

    def submit_load(self, target, stderr_start, deadline_ns):
        self._submit("load", {"target": target}, stderr_start, deadline_ns)

    def acknowledge(self, raw_line):
        event = _native_event(raw_line)
        row = self._state.acknowledgement()
        _need(event_bytes(event) == event_bytes(self._state.expect_ack(row)), "wrong native two-load acknowledgement")
        row["event_sha256"] = _sha256(raw_line)
        self._state.acknowledge(row)
        self._write(row)
        return event

    def frame(self, stats_path, capture_path):
        row, adapter = self._state.snapshot(stats_path, capture_path)
        self._state.frame(row, adapter)
        self._write(row)
        return row

    def deadline(self, at_ns, stderr_stop, stdout_stop):
        row = {"event": "deadline", "at_ns": at_ns, "stderr_stop": stderr_stop, "stdout_stop": stdout_stop}
        self._state.deadline(row, 2**64 - 1, 2**64 - 1)
        self._write(row)

    def quit(self, kind):
        row = {"event": "quit", "kind": kind}
        self._state.quit(row)
        self._write(row)


def _two_load_authority(commands, snapshots, *, a_sha256, c_sha256, end_ns, stdout_size, stderr_size):
    """Authenticate the entire closed journal and snapshots before decoding stdout."""
    _need(type(commands) is bytes and 0 < len(commands) <= COMMAND_BYTES and commands.endswith(b"\n") and
          commands.isascii() and b"\r" not in commands, "incomplete two-load journal")
    lines = commands[:-1].split(b"\n")
    _need(len(lines) <= _TWO_LOAD_ROWS and all(len(line) < COMMAND_LINE for line in lines),
          "two-load command journal bound exceeded")
    state = _TwoLoadState(a_sha256, c_sha256, end_ns)
    _need(event_bytes(_json(lines[0])) == event_bytes(state.launch), "wrong two-load launch identity")
    for line in lines[1:]:
        row = _json(line)
        _need(type(row) is dict, "nonobject two-load command record")
        match row.get("event"):
            case "submit":
                state.submit(row, stderr_size)
            case "ack":
                state.acknowledge(row)
            case "frame":
                ordinal = row.get("ordinal")
                _need(type(ordinal) is int and ordinal in snapshots, "missing sealed frame snapshot")
                expected, adapter = state.snapshot(*snapshots[ordinal])
                _need(event_bytes(row) == event_bytes(expected), "wrong sealed frame identity or hashes")
                state.frame(row, adapter)
            case "deadline":
                state.deadline(row, stdout_size, stderr_size)
            case "quit":
                _need(row.get("kind") != "cleanup" or state.expiry is not None, "cleanup without first two-load expiry")
                state.quit(row)
            case _:
                raise ValueError("native wait custody: unknown two-load command record")
    if state.expiry is None:
        _need(state.quits == ["normal"], "incomplete two-load success")
    else:
        _need(state.quits in (["cleanup"], ["normal", "cleanup"]), "missing bounded two-load cleanup intent")
    return state


def _two_load_events(prefix, state):
    if not prefix:
        _need(state.expiry is not None and not state.acks, "missing two-load native startup")
        return []
    _need(prefix.endswith(b"\n"), "incomplete consumed native stdout line")
    lines = [line + b"\n" for line in prefix[:-1].split(b"\n")]
    # Ready, each command acknowledgement, and possibly a prior normal shutdown.
    expected_count = 1 + len(state.acks)
    counts = [expected_count]
    if "normal" in state.quits:
        counts.append(expected_count + 1)
    _need(len(lines) in counts, "wrong consumed native event count")
    adapter = two_load_ready(lines[0], state.packages["a"])
    _need(state.adapter is None or event_bytes(state.adapter) == event_bytes(adapter), "frame snapshot adapter changed")
    events = [_native_event(line) for line in lines]
    for row in state.acks:
        index = row["stdout_index"]
        _need(row["event_sha256"] == _sha256(lines[index]) and
              event_bytes(events[index]) == event_bytes(state.expect_ack(row)),
              "native two-load acknowledgement differs from journal")
    if len(events) > expected_count:
        two_load_shutdown(lines[-1])
    return events


def validate_two_load_success(commands, stdout, snapshots, *, a_sha256, c_sha256, end_ns, stderr_size):
    """Validate complete seven-event success through reopened ordinal snapshots."""
    _need(type(stdout) is bytes and _uint(stderr_size), "invalid two-load diagnostic lengths")
    state = _two_load_authority(commands, snapshots, a_sha256=a_sha256, c_sha256=c_sha256, end_ns=end_ns,
                                stdout_size=len(stdout), stderr_size=stderr_size)
    _need(state.expiry is None and 0 < len(stdout) <= EVENT_BYTES and stderr_size <= STDERR_BYTES,
          "invalid two-load success extent or disposition")
    events = _two_load_events(stdout, state)
    _need(len(events) == 7, "missing exact seven-event two-load success")
    return {"outcome": "success", "events": events, "frames": state.frames, "reloads": 2,
            "current_package_sha256": a_sha256}


def replay_two_load_outer_expiry(commands, stdout, stderr, snapshots, *, a_sha256, c_sha256, end_ns,
                                 stdout_size=None, stderr_size=None):
    """Reconstruct first expiry from raw prefixes and the entire closed v2 journal."""
    _need(type(stdout) is bytes and type(stderr) is bytes, "invalid two-load diagnostic streams")
    stdout_size = len(stdout) if stdout_size is None else stdout_size
    stderr_size = len(stderr) if stderr_size is None else stderr_size
    _need(_uint(stdout_size) and _uint(stderr_size) and stdout_size >= len(stdout) and stderr_size >= len(stderr),
          "contradictory two-load observed stream lengths")
    state = _two_load_authority(commands, snapshots, a_sha256=a_sha256, c_sha256=c_sha256, end_ns=end_ns,
                                stdout_size=stdout_size, stderr_size=stderr_size)
    _need(state.expiry is not None, "missing first two-load expiry")
    stdout_stop, stderr_stop = state.expiry["stdout_stop"], state.expiry["stderr_stop"]
    stdout_available = stdout_stop <= min(len(stdout), EVENT_BYTES)
    if stdout_available:
        _two_load_events(stdout[:stdout_stop], state)
    active = state.active_operation()
    incomplete = (not stdout_available or stderr_stop > min(len(stderr), STDERR_BYTES) or
                  len(stdout) != stdout_size or len(stderr) != stderr_size or
                  stdout_size > EVENT_BYTES or stderr_size > STDERR_BYTES)
    begin = returned = None
    if not incomplete:
        prefix = stderr[:stderr_stop]
        incomplete = (bool(prefix) and not prefix.endswith(b"\n")) or TRUNCATED in prefix
        if not incomplete and active["op"] == "render" and not active["acknowledged"]:
            offset = active["stderr_start"]
            if offset and prefix[offset - 1:offset] != b"\n":
                incomplete = True
            else:
                begin, returned, incomplete = _render_wait_records(io.BytesIO(prefix[offset:]))
                if begin is not None and parse_record(begin, begin=True)["timeout_ms"] != _TWO_LOAD_WAIT_MS:
                    begin = returned = None
    if incomplete:
        begin = returned = None
    return {"outcome": "failed", "first_failure": "outer_deadline_expired", "active_operation": active,
            "frames": state.frames, "reloads": sum(row["op"] == "load" for row in state.acks),
            "wait_result": "observed" if returned is not None else "unavailable", "begin": begin, "returned": returned,
            "diagnostics_incomplete": incomplete, "stdout_prefix_authenticated": stdout_available,
            "stderr_prefix_bytes": stderr_stop, "stdout_consumed_bytes": stdout_stop,
            "cleanup_cannot_change_first_failure": True}
