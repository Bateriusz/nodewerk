"""Exact-source diagnostic custody and timing readback; never integration evidence."""

import argparse
from collections import Counter, defaultdict
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import subprocess
import sys

import native_phase_progress as progress

BASE = "93b36b3e6b726152b1cb25b2f9ca9c9966b851dc"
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
                "parent_pr": 214, "base": BASE, "run_id": os.environ["GITHUB_RUN_ID"],
                "run_attempt": os.environ["GITHUB_RUN_ATTEMPT"]}
    need(os.environ["GITHUB_EVENT_NAME"] == "workflow_dispatch" and os.environ["GITHUB_REF"] == BRANCH,
         "not the scoped manual draft route")
    need(set(identity) == set(expected) | {"tree"} and all(identity[k] == v for k, v in expected.items()),
         "foreign source, PR, base or attempt")
    need(all(re.fullmatch(r"[0-9a-f]{40}", identity[k]) for k in ("source", "tree", "base")), "invalid SHA")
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
    subprocess.run(["git", "merge-base", "--is-ancestor", BASE, identity["source"]], check=True, timeout=20)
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


def trace_summary(path, role):
    need(path.stat().st_size <= (progress.MAX_RECORDS + 1) * (progress.MAX_RECORD_BYTES + 2), "oversized trace")
    lines = path.read_bytes().splitlines()
    need(1 < len(lines) <= progress.MAX_RECORDS + 1 and all(len(line) <= progress.MAX_RECORD_BYTES for line in lines),
         "empty or oversized trace records")
    rows = [json.loads(line) for line in lines]
    trailer = rows.pop()
    need(trailer == dict(schema=progress.SCHEMA, event="TRACE", status="drained", attempted_records=len(rows)),
         "missing or incomplete trace trailer")
    stack, completed, totals = [], Counter(), defaultdict(int)
    faults = []
    for seq, row in enumerate(rows, 1):
        phase, label, event = row["phase"], row["role"], row["event"]
        need(row["schema"] == progress.SCHEMA and row["seq"] == seq and phase in progress.PHASES and
             (label is None or label in progress.ROLES), "unknown or discontinuous trace record")
        parent = stack[-1]["id"] if stack else None
        if event == "START":
            need(row["id"] == seq and row["parent"] == parent, "invalid span start")
            stack.append(row)
        elif event in ("END", "FAIL"):
            if stack and row["id"] == stack[-1]["id"]:
                start = stack.pop()
                need(all(row[k] == start[k] for k in ("phase", "role", "parent", "frame", "tick", "unit")),
                     "span terminal identity differs")
                need(type(row["duration_ms"]) is int and row["duration_ms"] >= 0, "invalid duration")
                if event == "END":
                    completed[phase, label] += 1
                    totals[phase] += row["duration_ms"]
            else:
                need(event == "FAIL" and phase in ("capture-failure", "cleanup-failure") and
                     row["id"] == seq and row["parent"] == parent, "unmatched terminal record")
            if event == "FAIL":
                faults.append(dict(phase=phase, role=label, id=row["id"], first_fault=row["first_fault"]))
        else:
            raise ValueError("unexpected trace event")
    need(not stack, "unfinished spans")
    inventory = {phase: {str(label): count for (p, label), count in completed.items() if p == phase}
                 for phase in ("package-build", "package-compile", "package-verify", "capture-role")}
    complete = not faults and completed["work", None] == 1
    for phase in ("package-build", "package-compile", "package-verify"):
        # channels15's distinct level0 verification is not an ordinary package.
        expected = PACKAGE_ROLES[role] | ({"level0"} if role == "channels15" and phase == "package-verify" else set())
        complete &= inventory[phase] == dict.fromkeys(expected, 1)
    complete &= inventory["capture-role"] == dict.fromkeys(CAPTURE_ROLES[role], 1)
    for phase in ("frame-submit", "frame-ack", "frame-accept"):
        complete &= sum(n for (p, _), n in completed.items() if p == phase) == FRAMES[role]
    return dict(drained=True, complete_inventory=bool(complete), records=len(rows), faults=faults,
                completed_roles=inventory, completed_span_ms=dict(totals),
                note="Nested totals overlap; failed/censored durations excluded, not zero.")


def guard_ok(root, role, identity):
    guard = read(root / (role + "-guard.json"))
    return (guard["role"] == role and guard["status"] == "passed" and guard["primary"] is None and
            guard["cleanup_fault"] is None and guard["assigned"] is True and guard["active_after_cleanup"] == 0 and
            all(guard[k] == identity[k] for k in ("source", "run_id", "run_attempt")))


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
            result["trace"] = trace_summary(root / folder / "native-phase-progress.jsonl", role)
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
            if role == "channels15":
                need(receipt["plan_id"] == plan["id"] and receipt["toolchain_sha256"] == bunt["toolchain_sha256"],
                     "channels15 plan or toolchain differs")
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
