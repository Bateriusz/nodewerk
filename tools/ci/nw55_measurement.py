"""Independent inventory and timing-trace checks for explicit native qualification."""

from collections import Counter, defaultdict
from contextlib import contextmanager
import json
import re

import native_phase_progress as progress
from nw55_phase_budget import CHANNELS15_PHASE_SECONDS, PHASES

PACKAGE_ROLES = {
    "start004": {"direct", "disabled", "linked", "neutral", "neutral-edited", "legacy-color",
                 "legacy-color-linked", "actual-color", "actual-color-linked"},
    "channels15": {"neutral-colors", "neutral-colors-edited", "bwsquare-producer-source",
                   "neutral-static-lit", "neutral-static-lit-edited", "bwsquare-static-source",
                   "neutral-motion-lit", "bwsquare-motion-source", "neutral-two-point", "neutral-two-point-edited"},
}
CAPTURE_ROLES = {
    "start004": PACKAGE_ROLES["start004"] - {"legacy-color", "legacy-color-linked"},
    "channels15": {"source", "cold-edit", "level0", "static-source", "static-cold-edit", "static-bwsquare",
                   "motion-neutral", "motion-source", "two-light-source", "two-light-cold-edit"},
}
FRAMES = {"start004": 23, "channels15": 16}
FOLDERS = {"start004": "start004-projection-native", "channels15": "channels15-native"}


def need(ok, message):
    if not ok:
        raise ValueError(message)


# Frozen sequence of the existing witness controls. These are diagnostic
# inventory checks, not replacements for the witness predicates.
START_PACKAGES = ("legacy-color", "direct", "disabled", "neutral", "neutral-edited",
                  "linked", "legacy-color-linked", "actual-color", "actual-color-linked")
CHANNEL_PACKAGES = (("neutral-colors", "neutral-colors-edited", "bwsquare-producer-source"),
                    ("neutral-static-lit", "neutral-static-lit-edited", "bwsquare-static-source"),
                    ("neutral-motion-lit", "bwsquare-motion-source"),
                    ("neutral-two-point", "neutral-two-point-edited"))
DIRECT = (87270, 174541, 353514, 357946, 369877, 372946)
LINKED = (261812, 349083, 1863026, 1867458, 1910752, 1913821)
SESSIONS = {
    "start004": (("direct", DIRECT), ("disabled", DIRECT), ("linked", (*LINKED, LINKED[0])),
                 ("neutral", (10000,)), ("neutral-edited", (10000,)),
                 ("actual-color", (DIRECT[0],)), ("actual-color-linked", (LINKED[0],))),
    "channels15": (("source", (0, 0)), ("cold-edit", (0,)), ("level0", (0,)),
                   ("static-source", (0, 0)), ("static-cold-edit", (0,)), ("static-bwsquare", (0,)),
                   ("motion-neutral", (6000, 21000, 6000)), ("motion-source", (85434, 114782)),
                   ("two-light-source", (6000, 6000)), ("two-light-cold-edit", (6000,))),
}
RELOADS = {"source", "static-source", "two-light-source"}
CHANNEL_SESSION_PACKAGES = ("neutral-colors", "neutral-colors-edited", "level0",
                            "neutral-static-lit", "neutral-static-lit-edited", "bwsquare-static-source",
                            "neutral-motion-lit", "bwsquare-motion-source",
                            "neutral-two-point", "neutral-two-point-edited")
MATERIAL = (("direct", 26), ("direct", 27), ("linked", 54), ("linked", 55))
SPATIAL = tuple((role, unit) for role, units in
                (("actual-color", range(28, 35)), ("actual-color-linked", range(56, 63))) for unit in units)
OUTPUT = (("legacy-color", 28), ("legacy-color-linked", 56))


def expected_events(role, *, split=False):
    """Exact ordered START/END signature, including nesting and all units."""
    events = []
    stack = []

    @contextmanager
    def span(phase, label=None, *, frame=None, tick=None, unit=None):
        ident = (phase, label, frame, tick, unit)
        events.append(("START", *ident, len(stack)))
        stack.append(ident)
        yield
        stack.pop()
        events.append(("END", *ident, len(stack)))

    def leaf(phase, label=None, **kw):
        with span(phase, label, **kw):
            pass

    def packages(labels):
        for label in labels:
            with span("package-build", label):
                leaf("package-compile", label)
                leaf("package-verify", label)

    def start_prepare():
        for phase in ("reader-eligibility", "source-authority", "source-staging"):
            leaf(phase)
        packages(START_PACKAGES)

    def start_verify():
        leaf("shader-inspection")
        leaf("shader-inspection")
        for label, unit in OUTPUT:
            with span("dxc-output-role", label, unit=unit):
                for phase in ("dxc-compact-compile", "dxc-compact-dump", "dxc-tree-compile", "dxc-tree-dump"):
                    leaf(phase, label, unit=unit)
        leaf("source-negatives")
        for label, unit in MATERIAL:
            with span("dxc-material-replay", label, unit=unit):
                leaf("dxc-material-compile", label, unit=unit)
                leaf("dxc-material-dump", label, unit=unit)
        for phase in ("dxc-negative-period-compile", "dxc-negative-clock-compile"):
            with span("dxc-negative-replay", "direct"):
                leaf(phase, "direct", unit=26)
        leaf("source-negatives", "direct")
        for label in ("actual-color", "actual-color-linked"):
            leaf("source-correspondence", label)
            for _, unit in (pair for pair in SPATIAL if pair[0] == label):
                with span("dxc-spatial-replay", label, unit=unit):
                    leaf("dxc-spatial-compile", label, unit=unit)
                    leaf("dxc-spatial-dump", label, unit=unit)
            leaf("source-negatives", label)

    global_frame = 0

    def sessions(items):
        nonlocal global_frame
        for label, ticks in items:
            with span("capture-role", label):
                leaf("reader-launch", label)
                leaf("reader-startup", label)
                for local_frame, tick in enumerate(ticks, 1):
                    global_frame += 1
                    if label in RELOADS and local_frame == 2:
                        leaf("reader-reload", label)
                    frame = local_frame if role == "start004" else global_frame
                    for phase in ("frame-submit", "frame-ack", "frame-accept"):
                        leaf(phase, label, frame=frame, tick=tick)
                leaf("reader-retire", label)
                leaf("reader-cleanup", label)

    with span("work"):
        if role == "start004":
            if split:
                with span("measurement-prepare"):
                    start_prepare()
                with span("measurement-verify"):
                    start_verify()
                with span("measurement-capture"):
                    sessions(SESSIONS[role])
            else:
                start_prepare()
                start_verify()
                sessions(SESSIONS[role])
        else:
            need(role == "channels15", "unknown measurement role")
            from contextlib import nullcontext
            def phase(name):
                return span("measurement-" + name) if split else nullcontext()
            for stage, group in enumerate(CHANNEL_PACKAGES):
                with phase("prepare"):
                    if stage:
                        leaf("source-authority", group[0])
                    else:
                        leaf("reader-eligibility")
                        leaf("source-staging")
                    packages(group)
                if stage != 2:
                    with phase("verify"):
                        if stage == 0:
                            leaf("dxc-probe-compile", "level0")
                            leaf("package-verify", "level0")
                lo, hi = ((0, 3), (3, 6), (6, 8), (8, 10))[stage]
                with phase("capture"):
                    sessions(SESSIONS[role][lo:hi])
            if split:
                with phase("verify"):
                    pass
    return events


def integer_ms(value):
    return type(value) is int and value >= 0


def trace_summary(path, role, *, split=False):
    need(path.stat().st_size <= (progress.MAX_RECORDS + 1) * (progress.MAX_RECORD_BYTES + 2), "oversized trace")
    lines = path.read_bytes().splitlines()
    need(1 < len(lines) <= progress.MAX_RECORDS + 1 and all(len(line) <= progress.MAX_RECORD_BYTES for line in lines),
         "empty or oversized trace records")
    try:
        rows = [json.loads(line) for line in lines]
    except RecursionError as error:
        raise ValueError("trace JSON nesting exceeds decoder limit") from error
    need(all(type(row) is dict for row in rows), "malformed trace record")
    trailer = rows.pop()
    need(trailer == dict(schema=progress.SCHEMA, event="TRACE", status="drained", attempted_records=len(rows)),
         "missing or incomplete trace trailer")
    stack, completed, totals = [], Counter(), defaultdict(int)
    faults, signature = [], []
    previous_elapsed, work_offset, first_fault = -1, None, None
    configured = 1080000 if split else (360000 if role == "start004" else 340000)
    fence = 5000 if role == "start004" else None
    for seq, row in enumerate(rows, 1):
        phase, label, event = row["phase"], row["role"], row["event"]
        need(row["schema"] == progress.SCHEMA and type(row["seq"]) is int and row["seq"] == seq and
             type(row["id"]) is int and row["id"] > 0 and
             (row["parent"] is None or type(row["parent"]) is int) and
             phase in progress.PHASES and (label is None or label in progress.ROLES) and
             all(row[k] is None or type(row[k]) is int for k in ("frame", "tick", "unit")),
             "unknown or discontinuous trace record")
        elapsed, work, duration = row["elapsed_ms"], row["work_elapsed_ms"], row["duration_ms"]
        need(integer_ms(elapsed) and elapsed >= previous_elapsed and integer_ms(duration), "invalid elapsed/duration")
        previous_elapsed = elapsed
        if seq == 1 and role == "start004":
            need(work is None and row["configured_work_ms"] is None and row["global_work_remaining_ms"] is None
                 and row["configured_native_fence_ms"] is None, "invalid pre-work observation")
        else:
            need(integer_ms(work) and work <= elapsed + 1 and row["configured_work_ms"] == configured and
                 row["configured_native_fence_ms"] == fence and integer_ms(row["global_work_remaining_ms"]) and
                 abs(row["global_work_remaining_ms"] - max(0, configured - work)) <= 1, "invalid work clock")
            offset = elapsed - work
            if work_offset is None:
                work_offset = offset
            need(abs(offset - work_offset) <= 1, "inconsistent work clock origin")
        parent = stack[-1]["id"] if stack else None
        ident = (phase, label, row["frame"], row["tick"], row["unit"])
        if event == "START":
            need(row["id"] == seq and row["parent"] == parent and duration == 0, "invalid span start")
            need(phase not in ("capture-failure", "cleanup-failure"), "invalid fault span")
            need(seq == 1 or stack, "multiple work roots")
            if seq == 1:
                need(ident == ("work", None, None, None, None), "invalid root")
            signature.append((event, *ident, len(stack)))
            stack.append(row)
        elif event in ("END", "FAIL"):
            if stack and row["id"] == stack[-1]["id"]:
                start = stack.pop()
                need(all(row[k] == start[k] for k in ("phase", "role", "parent", "frame", "tick", "unit")),
                     "span terminal identity differs")
                # Observer independently rounds the endpoints and duration.
                need(abs(duration - (elapsed - start["elapsed_ms"])) <= 1, "impossible span duration")
                signature.append((event, *ident, len(stack)))
                if event == "END":
                    completed[phase, label] += 1
                    totals[phase] += duration
            else:
                need(event == "FAIL" and phase in ("capture-failure", "cleanup-failure") and
                     row["id"] == seq and row["parent"] == parent and duration == 0 and stack,
                     "unmatched terminal record")
            if event == "FAIL":
                if first_fault is None:
                    first_fault = row["id"]
                need(row["first_fault"] == first_fault and type(row["secondary"]) is bool,
                     "inconsistent first fault")
                faults.append(dict(phase=phase, role=label, id=row["id"], first_fault=first_fault))
        else:
            raise ValueError("unexpected trace event")
    need(not stack, "unfinished spans")
    inventory = {phase: {str(label): count for (p, label), count in completed.items() if p == phase}
                 for phase in ("package-build", "package-compile", "package-verify", "capture-role")}
    complete = (not faults and signature == expected_events(role, split=split) and
                rows[-1]["work_elapsed_ms"] < configured)
    if split:
        caps = CHANNELS15_PHASE_SECONDS if role == "channels15" else dict.fromkeys(PHASES, 360)
        complete = complete and all(totals[name] <= cap * 1000 for name, cap in caps.items())
    return dict(drained=True, complete_inventory=bool(complete), records=len(rows), faults=faults,
                completed_roles=inventory, completed_span_ms=dict(totals),
                note="Nested totals overlap; failed/censored durations excluded, not zero.")


def receipt_inventory(receipt, role):
    """Match the trace's frozen sequence to actual stock receipt sessions."""
    if role == "start004":
        packages = receipt["package_sha256"]
        need(type(packages) is dict and set(packages) == set(START_PACKAGES), "start004 package inventory differs")
        need([(row["role"], row["shader_id"]) for row in receipt["windows_roles"]] == list(MATERIAL) and
             [(row["role"], row["shader_id"]) for row in receipt["windows_spatial_roles"]] == list(SPATIAL) and
             set(receipt["windows_output_roles"]) == {label for label, _ in OUTPUT},
             "DXC receipt inventory differs")
        names = [name for name, _ in SESSIONS[role]]
    else:
        ordinary = receipt["ordinary_sources"]
        expected_names = [name for group in CHANNEL_PACKAGES for name in group]
        need([row["source"] for row in ordinary] == [name + ".nwgraph" for name in expected_names],
             "channels15 package inventory differs")
        packages = {name: row["package_sha256"] for name, row in zip(expected_names, ordinary, strict=True)}
        packages["level0"] = receipt["diagnostic_delta"]["probe_package_sha256"]
        names = CHANNEL_SESSION_PACKAGES
    need(all(isinstance(value, str) and re.fullmatch(r"[0-9a-f]{64}", value)
             for value in packages.values()), "invalid package digest")
    for session, (label, ticks), name in zip(receipt["sessions"], SESSIONS[role], names, strict=True):
        need(session["package_sha256"] == packages[name] and
             [frame["tick"] for frame in session["captures"]] == list(ticks), "session package/tick inventory differs")
        expected_events = ["ready"]
        for i in range(len(ticks)):
            if label in RELOADS and i == 1:
                expected_events.append("reload")
            expected_events.append("rendered")
        expected_events.append("shutdown")
        need([row["event"] for row in session["events"]] == expected_events and
             [row["tick"] for row in session["events"] if row["event"] == "rendered"] == list(ticks),
             "session event/tick inventory differs")
        if role == "start004":
            need([frame["ordinal"] for frame in session["captures"]] == list(range(len(ticks))),
                 "start004 receipt frame ordinal differs")
