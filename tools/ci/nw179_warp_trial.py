"""One exact PR #179 hosted observation; never a hardware or adoption receipt."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import nw11_warp_smoke as smoke
from nw11_production_binding import embedded_payloads
from product_plan import check, require_job
from wait_oracle import Api, authenticated

REPO = "Bateriusz/nodewerk"
BRANCH = "dot/nw52-stock-warp-observation"
REF = "refs/pull/179/merge"
BINDING = "nw11-production-binding.json"
PROVENANCE, LOG = "provenance.txt", "observation.log"
ROLES = ("gpu", "canonical")
REPORTS = {f"{role}-warp-smoke.json" for role in smoke.COMMON}
LIMITS = {BINDING: 1 << 20, PROVENANCE: 8192, LOG: 32768,
          **{name: 1 << 20 for name in REPORTS}}


def need(condition, reason):
    if not condition:
        raise ValueError(f"PR179 hosted trial: {reason}")


def is_hash(value, width):
    return isinstance(value, str) and re.fullmatch(rf"[0-9a-f]{{{width}}}", value) is not None


def number(value):
    return isinstance(value, str) and re.fullmatch(r"[1-9][0-9]{0,19}", value) is not None


def selected(event, plan, *, event_name, repository, delivery, source):
    """Classify only the exact routed case; do not broaden historical delivery."""
    pr = event.get("pull_request") or {}
    base, head = pr.get("base") or {}, pr.get("head") or {}
    return (event_name == plan.get("event") == "pull_request"
            and repository == (event.get("repository") or {}).get("full_name") == REPO
            and event.get("action") == "ready_for_review"
            and type(event.get("number")) is int and event["number"] == 179
            and type(pr.get("number")) is int and pr["number"] == 179 and pr.get("state") == "open"
            and base.get("ref") == "main" and head.get("ref") == BRANCH
            and (base.get("repo") or {}).get("full_name") == (head.get("repo") or {}).get("full_name") == REPO
            and not source and not delivery and plan.get("delivery") == "none")


def identity(event, plan, env, checkout):
    need(selected(event, plan, event_name=env.get("GITHUB_EVENT_NAME"), repository=env.get("GITHUB_REPOSITORY"),
                  delivery=env.get("TRIAL_DELIVERY"), source=env.get("TRIAL_SOURCE")), "unexpected selected route")
    pr = event["pull_request"]
    revision, tree, parents = checkout
    base, head = pr["base"].get("sha"), pr["head"].get("sha")
    values = (base, head, revision, tree)
    need(all(is_hash(value, 40) for value in values) and base != head
         and (revision, tree, base) == (plan.get("revision"), plan.get("tree"), plan.get("base"))
         and parents == (base, head) and env.get("GITHUB_ACTIONS") == "true" and env.get("GITHUB_SHA") == revision
         and env.get("GITHUB_REF") == REF and env.get("GITHUB_JOB") == "gpu-runtime"
         and env.get("GITHUB_WORKFLOW_REF") == f"{REPO}/.github/workflows/ci.yml@{REF}"
         and is_hash(plan.get("id"), 64) and number(env.get("GITHUB_RUN_ID")),
         "selected event, planned revision/tree, job or ordered parents disagree")
    need(env.get("GITHUB_RUN_ATTEMPT") == "1", "selected trial permits only attempt 1; never launch a rerun")
    return revision, tree, base, head


def checkout_identity():
    def git(*args):
        return subprocess.check_output(["git", *args], text=True, timeout=10).strip()
    revision = git("rev-parse", "HEAD")
    return revision, git("rev-parse", "HEAD^{tree}"), tuple(git("show", "-s", "--format=%P", revision).split())


def producer(plan, needs, run, jobs, fetch):
    """Bind the existing successful gpu-ready consumer and both early handoffs."""
    require_job(plan, needs, "gpu-ready")
    outputs = needs["gpu-ready"]["outputs"]
    owners = [j for j in jobs if j.get("name", "").split(" / ")[-1] == "gpu-ready"]
    need(len(owners) == 1, "wrong current gpu-ready job inventory")
    owner, = owners
    need(owner.get("run_id") == run and type(owner.get("run_attempt")) is int and owner["run_attempt"] == 1
         and type(owner.get("id")) is int and owner["id"] > 0
         and owner.get("status") == "completed" and owner.get("conclusion") == "success",
         "gpu-ready is not a successful same-attempt job")
    for step in ("Authenticate early producer uploads without provisioning Windows", "Record exact-source completion"):
        matches = [s for s in owner.get("steps", []) if s.get("name") == step]
        need(len(matches) == 1 and matches[0].get("conclusion") == "success",
             "gpu-ready handoff or completion step did not succeed")
    transfer = {}
    for role in ROLES:
        identifier, digest_value = outputs.get(role + "_id"), outputs.get(role + "_digest")
        need(number(identifier) and is_hash(digest_value, 64), f"missing immutable {role} output")
        archive = fetch(identifier)
        accepted = authenticated(role, jobs, [archive], run_id=run, attempt=1, plan_id=plan["id"])
        need(accepted is not None and (accepted["id"], accepted["digest"]) == (identifier, digest_value),
             f"stale producer ID or digest for {role}")
        transfer[role] = (identifier, digest_value, archive["digest"])
    need(transfer["gpu"][0] != transfer["canonical"][0], "payload IDs must not alias")
    return str(owner["id"]), transfer


def ordinary(path, *, directory=False):
    data = path.lstat()
    mode = stat.S_ISDIR(data.st_mode) if directory else stat.S_ISREG(data.st_mode)
    need(mode and not (getattr(data, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0))
         and (directory or data.st_nlink == 1), f"linked or nonordinary {path.name}")
    return data


def bounded(path, limit):
    info = ordinary(path)
    need(0 < info.st_size <= limit, f"invalid evidence size for {path.name}")
    with path.open("rb") as stream:
        raw = stream.read(limit + 1)
    need(len(raw) == info.st_size, f"changed evidence size for {path.name}")
    return raw


def local_binding(executables, revision):
    ordinary(executables, directory=True)
    raw = bounded(executables / BINDING, LIMITS[BINDING])
    for role in smoke.COMMON:
        exe = executables / (role + ".exe")
        need(0 < ordinary(exe).st_size <= 8 << 20, f"invalid local PE size for {role}")
    rows = smoke._bindings(executables, revision)
    for role, row in rows.items():
        path = executables / (role + ".exe")
        blob = bounded(path, 8 << 20)
        _, package, manifest = embedded_payloads(blob)
        overlay = json.loads(manifest, object_pairs_hook=smoke._unique_object)
        need(hashlib.sha256(blob).hexdigest() == row["sha256"]
             and hashlib.sha256(package).hexdigest() == row["package_sha256"]
             and isinstance(overlay, dict) and overlay.get("format") == "nw11-production-specialization.v1"
             and overlay.get("tested_commit") == revision
             and overlay.get("specialization") == row["specialization"]
             and overlay.get("specialized_package_sha256") == row["package_sha256"],
             f"wrong actual local PE/package identity for {role}")
    ordinary(executables / "nw11_capability_probe.exe")
    need(raw == bounded(executables / BINDING, LIMITS[BINDING]), "changed post-embed binding")
    return raw, rows


def preflight(directory):
    ordinary(directory, directory=True)
    names = {p.name for p in directory.iterdir()}
    need({BINDING, PROVENANCE, LOG} <= names <= LIMITS.keys(), "unexpected diagnostic directory inventory")
    for name in names:
        bounded(directory / name, LIMITS[name])


def write_output(env, **rows):
    with Path(env["GITHUB_OUTPUT"]).open("a", encoding="utf-8") as file:
        for key, value in rows.items():
            print(f"{key}={value}", file=file)


def authorize(event, plan, env, checkout, api_factory):
    # The YAML expression checks are case-insensitive. Classify the exact
    # already-verified GitHub event and plan before trusting execution-plane
    # variables. If they select the strict route, a bad runner identity,
    # ordered checkout, attempt or producer is a failure, never a fallback.
    if not selected(event, plan, event_name=plan.get("event"),
                    repository=(event.get("repository") or {}).get("full_name"),
                    delivery=env.get("TRIAL_DELIVERY"), source=env.get("TRIAL_SOURCE")):
        write_output(env, route="legacy")
        return
    identity(event, plan, env, checkout())
    api = api_factory(REPO, env["GH_TOKEN"], time.monotonic() + 60)
    run = int(env["GITHUB_RUN_ID"])
    needs = {"gpu-ready": json.loads(env["TRIAL_READY"], object_pairs_hook=smoke._unique_object)}
    ready, transfers = producer(plan, needs, run, api.jobs(run, 1),
                                lambda identifier: api.get("/actions/artifacts/" + identifier))
    write_output(env, route="strict", ready_job=ready,
                 **{role + "_archive_sha": parts[2] for role, parts in transfers.items()})


def exercise(executables, scratch, diagnostic, plan, env, source):
    run, ready = env["GITHUB_RUN_ID"], env.get("TRIAL_READY_JOB")
    need(env.get("TRIAL_ROUTE") == "strict" and number(ready), "missing gpu-ready authorization")
    inputs = []
    for role in ROLES:
        identifier, digest_value, archive = (env.get("TRIAL_" + role.upper() + suffix)
                                             for suffix in ("_ID", "_DIGEST", "_ARCHIVE_SHA"))
        need(number(identifier) and is_hash(digest_value, 64) and isinstance(archive, str)
             and re.fullmatch(r"sha256:[0-9a-f]{64}", archive) is not None,
             f"missing authenticated launch inputs for {role}")
        inputs.append(f"{role} artifact={identifier} payload_sha256={digest_value} archive_digest={archive}")
    raw, rows = local_binding(executables, source[0])
    ordinary(diagnostic.parent, directory=True)
    ordinary(scratch.parent, directory=True)
    diagnostic.mkdir()
    scratch.mkdir()
    (diagnostic / BINDING).write_bytes(raw)
    (diagnostic / PROVENANCE).write_text(
        f"event=pull_request action=ready_for_review pr=179 plan={plan['id']} "
        f"revision={source[0]} tree={source[1]} base={source[2]} head={source[3]} "
        f"run={run} attempt=1 job=gpu-runtime gpu_ready_job={ready}\n"
        + "\n".join(inputs) + "\n"
        + "".join(f"{role} pe_sha256={row['sha256']} specialized_nwp_sha256={row['package_sha256']}\n"
                  for role, row in rows.items()), encoding="ascii")
    log = diagnostic / LOG
    log.write_text("Hosted PR179 diagnostic only; not qualification without the same-attempt PE archive and verdict.\n",
                   encoding="ascii")

    def trace(message):
        body = message.encode("ascii", errors="backslashreplace")
        need(log.stat().st_size + len(body) + 1 <= LIMITS[LOG], "observation log limit exceeded")
        with log.open("ab") as file:
            file.write(body + b"\n")
        print(message, flush=True)

    def retain(report):
        need(report.parent == scratch and report.name in REPORTS, "unexpected raw report path")
        raw_report = bounded(report, LIMITS[report.name])
        with (diagnostic / report.name).open("xb") as file:
            file.write(raw_report)
        return raw_report.decode("utf-8")

    preflight(diagnostic)
    write_output(env, attempted="true")
    try:
        smoke.run(executables, scratch, observe_commit=source[0], trace=trace, retain=retain)
    except (OSError, ValueError):
        smoke._failure_trace(trace, "operation=hosted-trial outcome=failed")
        # Even if the failed child emitted a partial report, keep only ordinary,
        # bounded files. Never overwrite copied bytes or hide the first error.
        for name in sorted(REPORTS):
            if (scratch / name).exists() and not (diagnostic / name).exists():
                try:
                    retain(scratch / name)
                except (OSError, ValueError):
                    print(f"{name}: partial report excluded from diagnostic upload", file=sys.stderr)
        try:
            preflight(diagnostic)
            write_output(env, retained="true")
        except (OSError, ValueError) as exc:
            print(f"Diagnostic retention preflight after primary failure: {exc}", file=sys.stderr)
        raise
    need(REPORTS <= {p.name for p in diagnostic.iterdir()}, "incomplete successful diagnostic report inventory")
    preflight(diagnostic)
    write_output(env, retained="true")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("authorize", "exercise"))
    parser.add_argument("--executables", type=Path, default=Path("build/nw11-artifacts"))
    parser.add_argument("--scratch", type=Path, default=Path("build/nw179-trial-raw"))
    parser.add_argument("--diagnostic", type=Path, default=Path("build/nw179-trial-evidence"))
    args = parser.parse_args()
    env = os.environ
    event = json.loads(Path(env["GITHUB_EVENT_PATH"]).read_bytes(), object_pairs_hook=smoke._unique_object)
    plan = json.loads(env["PLAN"], object_pairs_hook=smoke._unique_object)
    check(plan)
    if args.command == "authorize":
        authorize(event, plan, env, checkout_identity, Api)
    else:
        source = identity(event, plan, env, checkout_identity())
        exercise(args.executables, args.scratch, args.diagnostic, plan, env, source)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError) as exc:
        print(f"NW179 hosted WARP trial: {exc}", file=sys.stderr)
        raise SystemExit(1) from exc
