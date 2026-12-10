"""Bounded custody of observed Studio waits; collector expiry is not a GPU result."""
from __future__ import annotations

from pathlib import Path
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
