"""Bounded custody of observed Studio waits; collector expiry is not a GPU result."""
from __future__ import annotations

from pathlib import Path
import re

MAX_LINE = 1024
BEGIN = "NW_NATIVE_FENCE_BEGIN="
RETURN = "NW_NATIVE_FENCE="
STAGES = frozenset(("frame_wait", "shutdown_wait", "release_platform_wait"))
SCOPES = frozenset(("small_native_phase", "fhd_session"))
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


def valid_active_render(render):
    return (type(render) is dict and set(render) == {"tick", "stderr_start"} and
            all(type(render[key]) is int and 0 <= render[key] <= 2**64 - 1
                for key in ("tick", "stderr_start")))


def outer_expiry_record(path, scope, *, active_render=None):
    """Read only the unacknowledged render's bytes, including bounded cleanup."""
    if scope not in SCOPES:
        raise ValueError("unknown offline deadline scope")
    if active_render is not None and not valid_active_render(active_render):
        raise ValueError("invalid active render cursor")
    first = returned = None
    incomplete = False
    try:
        path = Path(path)
        if active_render is None:
            pass  # Launch, acknowledged capture and shutdown have no pending frame wait.
        elif path.is_symlink():
            raise OSError("nonordinary diagnostic file")
        else:
            with path.open("rb") as stream:
                end = stream.seek(0, 2)
                if active_render["stderr_start"] > end:
                    raise OSError("diagnostic file shrank after render submission")
                stream.seek(active_render["stderr_start"])
                first, returned, incomplete = _render_wait_records(stream)
    except OSError:
        incomplete = True
    result = "observed" if returned is not None else "unavailable"
    return {"status": "outer_deadline_expired", "scope": scope, "wait_result": result,
            "message": "outer deadline expired; wait " + ("return observed" if returned else "result unavailable"),
            "active_render": None if active_render is None else dict(active_render),
            "begin": first, "returned": returned, "diagnostics_incomplete": incomplete}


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


def valid_outer_expiry(record, stderr=None):
    fields = {"status", "scope", "wait_result", "message", "active_render", "begin", "returned", "diagnostics_incomplete"}
    if (type(record) is not dict or set(record) != fields or record["status"] != "outer_deadline_expired" or
            type(record["scope"]) is not str or record["scope"] not in SCOPES or
            type(record["diagnostics_incomplete"]) is not bool):
        return False
    active = record["active_render"]
    if (active is not None and not valid_active_render(active)) or (active is None and
            (record["begin"] is not None or record["returned"] is not None)):
        return False
    begin = parse_record(record["begin"], begin=True) if record["begin"] is not None else None
    returned = parse_record(record["returned"], begin=False) if record["returned"] is not None else None
    if record["begin"] is not None and (begin is None or begin["stage"] != "frame_wait"):
        return False
    if record["returned"] is not None and (returned is None or begin is None or
            returned["stage"] != "frame_wait" or (returned["target"], returned["timeout_ms"]) !=
            (begin["target"], begin["timeout_ms"])):
        return False
    expected = "observed" if returned is not None else "unavailable"
    message = "outer deadline expired; wait " + ("return observed" if returned else "result unavailable")
    if record["wait_result"] != expected or record["message"] != message:
        return False
    if stderr is not None:
        lines = stderr.splitlines()
        if any(line is not None and line.encode("ascii") not in lines for line in (record["begin"], record["returned"])):
            return False
    return True


def bounded_stderr(path, limit, observation=None):
    """Keep exact begin/return lines plus head/tail inside the original byte cap."""
    path = Path(path)
    if path.is_symlink():
        raise OSError("nonordinary diagnostic file")
    observed = path.stat().st_size
    with path.open("rb") as stream:
        if observed <= limit:
            return stream.read(limit), observed
        kept = [] if observation is None else [observation[key] for key in ("begin", "returned")
                                               if observation[key] is not None]
        middle = b"\nNW_NATIVE_DIAGNOSTICS_TRUNCATED=1\n" + b"".join(line.encode("ascii") + b"\n" for line in kept)
        if len(middle) >= limit:
            raise ValueError("offline observation exceeds diagnostic cap")
        head = (limit - len(middle)) // 2
        tail = limit - len(middle) - head
        first = stream.read(head)
        stream.seek(-tail, 2)
        return first + middle + stream.read(tail), observed
