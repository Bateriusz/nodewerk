"""Stage A native event readback. The parent must independently pin captured bytes."""
from dataclasses import dataclass
import hashlib
import json
import re

from candytron_stage_a import CASE_MS, CASES, CLEANUP_MS, SESSION_MS, Observation, Session, classify
from candytron_stage_a_originals import unique_object

MAX_STREAM = 512 * 1024
MAX_LINE = 4096
EVENTS = ("root_begin", "root_end", "pso_begin", "pso_end", "health")
COMMON = frozenset({"event", "ms", "process", "session", "token"})
FIELDS = {
    "root_begin": {"id", "bytes", "sha256", "node"},
    "root_end": {"hr", "object"},
    "pso_begin": {"id", "root", "bytes", "sha256", "node", "flags", "cached"},
    "pso_end": {"hr", "object"},
    "health": {"removed", "identity_sha256", "local_usage", "local_budget",
               "nonlocal_usage", "nonlocal_budget", "host_commit", "host_limit"},
}


@dataclass(frozen=True)
class Capture:
    """Externally verified parent's launch and captured-stream facts."""
    process: str
    stream_size: int
    stream_sha256: str
    started_ms: int
    stopped_ms: int
    retired: bool
    timeout: bool
    exit_code: int | None


def need(ok, what):
    if not ok:
        raise ValueError(what)


def integer(value, maximum):
    return type(value) is int and 0 <= value <= maximum


def exact(value, expect):
    return type(value) is type(expect) and value == expect


def read_case(session, index, capture, data):
    need(type(index) is int and 0 <= index < len(CASES), "invalid case index")
    need(type(session) is Session and type(capture) is Capture, "invalid parent evidence")
    need(type(capture.process) is str and re.fullmatch(r"[a-f0-9]{32}", capture.process)
         and integer(capture.stream_size, MAX_STREAM)
         and type(data) is bytes and len(data) == capture.stream_size
         and hashlib.sha256(data).hexdigest() == capture.stream_sha256,
         "captured stream identity")
    need(type(capture.retired) is bool and type(capture.timeout) is bool
         and integer(capture.started_ms, SESSION_MS) and integer(capture.stopped_ms, SESSION_MS)
         and capture.started_ms <= capture.stopped_ms <= capture.started_ms + CASE_MS,
         "invalid case capture interval")
    need(not data or data.endswith(b"\n"), "truncated case stream")
    lines = data.split(b"\n")[:-1]
    need(len(lines) <= len(EVENTS), "too many case events")
    case = CASES[index]
    accepted = {}
    previous = capture.started_ms
    first_fault = None
    work_end = min(capture.stopped_ms, capture.started_ms + CASE_MS - CLEANUP_MS)
    for position, line in enumerate(lines):
        need(0 < len(line) <= MAX_LINE, "invalid case event size")
        row = json.loads(line.decode("utf-8"), object_pairs_hook=unique_object)
        need(type(row) is dict, "invalid case event object")
        tag = EVENTS[position]
        if position == 2 and row.get("event") == "health":
            need(first_fault == "root_end" and position == len(lines) - 1,
                 "unexpected early health event")
            tag = "health"
        need(type(row) is dict and row.keys() == COMMON | FIELDS[tag] and row["event"] == tag,
             "invalid case event sequence")
        need((row["process"], row["session"], row["token"]) ==
             (capture.process, session.session_id, session.tokens[index]), "foreign case event")
        need(integer(row["ms"], work_end) and previous <= row["ms"], "out-of-window case event")
        previous = row["ms"]
        if tag in ("root_begin", "pso_begin"):
            is_root = tag == "root_begin"
            need(first_fault is None, "command after first fault")
            expected = ({"id": case.root, "bytes": 148, "sha256": case.root_sha256, "node": 0}
                        if is_root else
                        {"id": case.shader, "root": case.root, "bytes": case.shader_bytes,
                         "sha256": case.shader_sha256, "node": 0, "flags": 0, "cached": False})
            need(all(exact(row[k], v) for k, v in expected.items()), "wrong loaded pair or call parameters")
        elif tag in ("root_end", "pso_end"):
            need(integer(row["hr"], 0xFFFFFFFF) and type(row["object"]) is bool, "invalid API return")
            if row["hr"] != 0 or not row["object"]:
                first_fault = tag
        else:
            need(row["identity_sha256"] == session.identity_sha256
                 and integer(row["removed"], 0xFFFFFFFF), "foreign or invalid device health")
            need(all(integer(row[k], (1 << 64) - 1)
                     for k in FIELDS["health"] - {"removed", "identity_sha256"}),
                 "incomplete device telemetry")
            if row["removed"] and first_fault is None:
                first_fault = tag
        accepted[tag] = row
    root = accepted.get("root_end", {})
    pso = accepted.get("pso_end", {})
    health = accepted.get("health", {})
    if capture.retired and not capture.timeout and health:
        expected_exit = {"root_end": 41, "pso_end": 42}.get(first_fault, 0)
        need(exact(capture.exit_code, expected_exit), "native terminal exit mismatch")
    if first_fault is None:
        if capture.timeout:
            first_fault = "timeout"
        elif not capture.retired:
            first_fault = "not_retired"
        elif not health:
            first_fault = "incomplete_trace"
    row = Observation(case.role, session.tokens[index], session.launch_sha256,
                      session.probe_sha256, session.identity_sha256, session.session_id,
                      case.shader_sha256, case.root_sha256, capture.started_ms, capture.stopped_ms,
                      capture.retired, capture.timeout, bool(health), root.get("hr"),
                      root.get("object", False), pso.get("hr"), pso.get("object", False),
                      health.get("removed"))
    return row, first_fault


def receive(session, captures):
    """Return classification and causal event separately; never return local IDs."""
    need(type(captures) is tuple and len(captures) <= len(CASES), "invalid capture inventory")
    classify(session, ())
    rows, faults, process_ids = [], [], set()
    for i, (capture, data) in enumerate(captures):
        row, fault = read_case(session, i, capture, data)
        need(capture.process not in process_ids, "reused worker process pin")
        process_ids.add(capture.process)
        rows.append(row)
        faults.append(fault)
        classify(session, tuple(rows))
    return dict(outcomes=classify(session, tuple(rows)), first_faults=tuple(faults))
