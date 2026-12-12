"""Exact-source diagnostic custody and timing readback; never integration evidence."""

import argparse
from collections import Counter, defaultdict
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import subprocess
import sys

import native_phase_progress as progress
from nw55_phase_budget import CHANNELS15_PHASE_SECONDS, PHASES

BRANCH = "refs/heads/nw-55/native-deadline-progress"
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


def git(*args):
    return subprocess.check_output(["git", *args], text=True, timeout=20).strip()


def read(path):
    return json.loads(path.read_bytes())


def write(path, value):
    with path.open("x", encoding="utf-8") as out:
        json.dump(value, out, sort_keys=True, indent=2)
        out.write("\n")


def sha(path):
    with path.open("rb") as src:
        return hashlib.file_digest(src, "sha256").hexdigest()


def check_identity(identity, plan):
    expected = {"role": "nw55-diagnostic-measurement", "repository": os.environ["GITHUB_REPOSITORY"],
                "source": os.environ["GITHUB_SHA"], "ref": BRANCH, "pr": 221,
                "parent_pr": 214, "run_id": os.environ["GITHUB_RUN_ID"],
                "run_attempt": os.environ["GITHUB_RUN_ATTEMPT"]}
    need(os.environ["GITHUB_EVENT_NAME"] == "workflow_dispatch" and os.environ["GITHUB_REF"] == BRANCH,
         "not the scoped manual draft route")
    need(set(identity) == set(expected) | {"tree", "base", "parent_merge"} and
         all(identity[k] == v for k, v in expected.items()), "foreign source, PR or attempt")
    need(all(isinstance(identity[k], str) and re.fullmatch(r"[0-9a-f]{40}", identity[k])
             for k in ("source", "tree", "base", "parent_merge")), "invalid SHA")
    need(identity == json.loads(os.environ["NW55_IDENTITY"]) and
         plan == json.loads(os.environ["PLAN"]), "stored identity or plan differs from authorized job inputs")
    need(plan["revision"] == identity["source"] and plan["tree"] == identity["tree"] and
         plan["event"] == "workflow_dispatch" and plan["delivery"] == "none" and
         plan["jobs"]["windows-native-proofs"] is True and plan["groups"]["core"] is True and
         {"candytron", "theta"} <= set(plan["release_samples"]), "plan does not select both witnesses")


def prepare(root):
    identity = json.loads(os.environ["NW55_IDENTITY"])
    plan = json.loads(os.environ["PLAN"])
    check_identity(identity, plan)
    need(git("rev-parse", "HEAD") == identity["source"] and git("rev-parse", "HEAD^{tree}") == identity["tree"] and
         not git("diff", "--name-only", "HEAD"), "checkout differs from authenticated tree")
    for ancestor, descendant in (("parent_merge", "base"), ("base", "source")):
        subprocess.run(["git", "merge-base", "--is-ancestor", identity[ancestor], identity[descendant]],
                       check=True, timeout=20)
    root.mkdir(parents=True, exist_ok=False)
    write(root / "identity.json", identity)
    write(root / "plan.json", plan)
    write(root / "machine.json", dict(python=sys.version.split()[0], system=platform.system(),
          version=platform.version(), logical_cpu_python=os.cpu_count(), image_os=os.environ.get("ImageOS"),
          image_version=os.environ.get("ImageVersion"), runner_arch=os.environ.get("RUNNER_ARCH"),
          package_outer_width=1, linked_shader_inner_width=2,
          start004_cache="fresh witness-local DXIL directory; shared across package invocations",
          channels15_cache="no explicit DXIL cache directory", os_cache_state="unknown",
          shader_cache_hit_miss_counts="unknown unless independently retained"))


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


def guard_ok(root, role, identity):
    guard = read(root / (role + "-guard.json"))
    folder = root / ("bunt-raster-native" if role == "bunt" else FOLDERS[role])
    names = ("receipt.json",) if role == "bunt" else ("receipt.json", "native-phase-progress.jsonl")
    return (guard["role"] == role and guard["status"] == "passed" and guard["primary"] is None and
            guard["cleanup_fault"] is None and guard["assigned"] is True and
            type(guard["active_after_cleanup"]) is int and guard["active_after_cleanup"] == 0 and
            all(guard[k] == identity[k] for k in ("source", "run_id", "run_attempt")) and
            guard["evidence_sha256"] == {name: sha(folder / name) for name in names})


def summarize(root):
    identity, plan = read(root / "identity.json"), read(root / "plan.json")
    check_identity(identity, plan)
    report = dict(role="nw55-diagnostic-measurement", identity=identity, plan_id=plan["id"],
                  integration_qualification=False, production_budget_policy=False, witnesses={})
    bunt_dir = root / "bunt-raster-native"
    try:
        bunt = read(bunt_dir / "receipt.json")
        tooling = read(bunt_dir / "toolchain.json")
        reader = root / "bunt-raster-native-reader-build" / "nodewerk-studio-preview.exe"
        selftest = read(root / "guard-selftest.json")
        need(selftest["status"] == "passed" and selftest["role"] == "guard-self-test" and
             all(selftest[k] == identity[k] for k in ("source", "run_id", "run_attempt")), "guard control not passed")
        need(guard_ok(root, "bunt", identity) and bunt["status"] == "passed" and bunt["phase"] == "complete" and
             bunt["revision"] == identity["source"] and bunt["tree"] == identity["tree"] and
             bunt["frames_submitted"] == bunt["frames_captured"] == 30 and
             sha(bunt_dir / "toolchain.json") == bunt["toolchain_sha256"] and
             sha(bunt_dir / "bootstrap-provenance.json") == tooling["bootstrap_sha256"] and
             Path(bunt["reader"]["path"]).resolve() == reader.resolve() and sha(reader) == bunt["reader"]["sha256"],
             "Bunt reader or prerequisite proof not qualified")
        report["bunt"] = "passed"
    except (OSError, KeyError, TypeError, ValueError):
        report["bunt"] = "missing-or-invalid"
        bunt = tooling = None
    for role, folder in FOLDERS.items():
        result = report["witnesses"][role] = dict(complete=False)
        try:
            result["trace"] = trace_summary(root / folder / "native-phase-progress.jsonl", role,
                                            split=role == "start004")
        except (OSError, KeyError, TypeError, ValueError):
            result["trace"] = {"drained": False, "reason": "missing-or-invalid"}
        try:
            receipt = read(root / folder / "receipt.json")
            result.update(status=receipt["status"], phase=receipt["phase"], frames=receipt["frames_captured"])
            receipt_key = "shared_reader_receipt_sha256" if role == "start004" else "reader_receipt_sha256"
            need(bunt is not None and guard_ok(root, role, identity) and receipt["status"] == "passed" and
                 receipt["phase"] == "complete" and receipt["revision"] == identity["source"] and
                 receipt["tree"] == identity["tree"] and receipt[receipt_key] == sha(bunt_dir / "receipt.json") and
                 receipt["reader_sha256"] == bunt["reader"]["sha256"] and receipt["adapter"] == bunt["adapter"] and
                 receipt["dxc_sha256"] == tooling["files"]["dxc.exe"]["sha256"] and
                 receipt["frames_submitted"] == receipt["frames_captured"] == FRAMES[role] and
                 len(receipt["sessions"]) == len(CAPTURE_ROLES[role]), "witness receipt or guard differs")
            need(receipt["run_id"] == identity["run_id"] and receipt["run_attempt"] == identity["run_attempt"],
                 "witness run/attempt differs")
            if role == "channels15":
                need(receipt["format"] == "nodewerk.multipart-raster-witness.v1" and
                     receipt["plan_id"] == plan["id"] and receipt["toolchain_sha256"] == bunt["toolchain_sha256"],
                     "channels15 plan or toolchain differs")
            else:
                need(receipt["format"] == "nodewerk.start004-projection-native.measurement.v1" and
                     receipt["integration_qualification"] is False and receipt["work_seconds"] == 1080 and
                     receipt["measurement_phase_seconds"] == 360 and receipt["offline_frame_wait_ms"] == 5000,
                     "start004 diagnostic budget identity differs")
            receipt_inventory(receipt, role)
            result["complete"] = result["trace"].get("complete_inventory") is True
        except (OSError, KeyError, TypeError, ValueError):
            result["receipt_or_guard"] = "missing-stopped-or-invalid"
    report["complete_witness_traces"] = all(r["complete"] for r in report["witnesses"].values())
    write(root / "summary.json", report)
    print("NW55 diagnostic summary:", json.dumps(report, sort_keys=True), flush=True)
    return report["complete_witness_traces"]


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("command", choices=("prepare", "summarize"))
    p.add_argument("--root", type=Path, required=True)
    args = p.parse_args()
    if args.command == "prepare":
        prepare(args.root)
        return 0
    return int(not summarize(args.root))


if __name__ == "__main__":
    raise SystemExit(main())
