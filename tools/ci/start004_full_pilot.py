"""Non-activating #219 full Windows producer and independent receiving entry point.

Only a private, unregistered workflow fixture is supplied. No integration gate
or registration may consume this module's results in this change.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time
from zipfile import BadZipFile

from tools.ci import start004_full_archive as ar
from tools.ci import start004_small_contract as small

ROOT, STOCK = small.ROOT, small.stock
REPO, REPO_ID = "Bateriusz/nodewerk", 1451966100
REF = "refs/heads/nw-44/start004-small-witness"
PROFILE = "start004-full-pilot"
PR = 219
WORKFLOW = ".github/workflows/qualification-artifacts.yml"
WORKER = ".github/workflows/start004-full-pilot.yml"  # not registered; fixture only
SCOPE_FIELDS = ("repository", "repository_id", "ref", "head", "base", "merge", "tree",
                "pr", "run", "attempt", "actor", "caller_blob", "worker_blob")
HEX40 = re.compile(r"[0-9a-f]{40}")
ID = re.compile(r"[1-9][0-9]{0,19}")
STAGES = ("setup", "bunt", "start004", "seal")
CAP = {"setup": 900, "bunt": 1500, "start004": 390, "seal": 450}
VERIFY_CAP = 420
PRODUCER_JOB = "start004-full-pilot / Produce stock Windows full evidence"
RECEIVER_JOB = "start004-full-pilot / Independently receive full evidence"
STORAGE_FREE = 8 * 1024 * ar.MIB
WORKER_HEADROOM = 6 * 1024 * ar.MIB
RECEIVER_FREE = 2 * 1024 * ar.MIB
FAILURE = frozenset({"resource-exhausted", "deadline", "stock-nonzero", "previous-stage-missing",
                    "incomplete-stage", "invalid-evidence", "unavailable-prerequisite"})
check = ar.check


def parse_scope(raw):
    check(len(raw) <= 4096, "scope extent")
    scope = ar.strict_json(raw)
    check(ar.closed(scope, SCOPE_FIELDS) and scope["repository"] == REPO and scope["repository_id"] == REPO_ID and
          type(scope["repository_id"]) is int and scope["ref"] == REF and
          type(scope["pr"]) is int and scope["pr"] == PR and
          scope["actor"] == "Bateriusz" and
          all(ar.match(HEX40, scope[k]) for k in ("head", "base", "merge", "tree", "caller_blob", "worker_blob")) and
          len({scope[k] for k in ("head", "base", "merge")}) == 3 and ar.match(ID, scope["run"]) and
          scope["attempt"] == "1", "invalid closed first-attempt same-repository Draft pilot scope")
    return scope


def scope_from_environment():
    scope = parse_scope(os.environ["NW_START004_FULL_SCOPE"])
    required = {"GITHUB_ACTIONS": "true", "GITHUB_EVENT_NAME": "workflow_dispatch", "GITHUB_REPOSITORY": REPO,
                "GITHUB_REPOSITORY_ID": str(REPO_ID), "GITHUB_REF": REF, "GITHUB_SHA": scope["head"],
                "GITHUB_ACTOR": scope["actor"], "GITHUB_TRIGGERING_ACTOR": scope["actor"],
                "GITHUB_RUN_ID": scope["run"], "GITHUB_RUN_ATTEMPT": scope["attempt"],
                "GITHUB_WORKFLOW_REF": f"{REPO}/{WORKFLOW}@{REF}", "GITHUB_WORKFLOW_SHA": scope["head"]}
    check(all(os.environ.get(k) == v for k, v in required.items()), "pilot scope disagrees with workflow environment")
    return scope


def git(*args):
    return subprocess.check_output(["git", "--no-replace-objects", "-C", str(ROOT), *args], timeout=20).decode().strip()


def preflight(scope):
    check(git("rev-parse", "HEAD") == scope["merge"] and git("rev-parse", "HEAD^{tree}") == scope["tree"] and
          git("show", "-s", "--format=%P", "HEAD").split() == [scope["base"], scope["head"]] and
          git("rev-parse", scope["head"] + "^{tree}") == scope["tree"] and
          git("rev-parse", "--is-shallow-repository") == "false" and not git("status", "--porcelain", "--untracked-files=no"),
          "tested merge, parent order, exact candidate tree, or full history differs")
    for path, key in ((WORKFLOW, "caller_blob"), (WORKER, "worker_blob")):
        check(git("rev-parse", scope["head"] + ":" + path) == scope[key] and
              git("rev-parse", scope["merge"] + ":" + path) == scope[key],
              "authorized caller/worker Git blob differs")
    STOCK.authenticated_sources()  # commits, trees, historical blobs and reviewed current peers
    STOCK.legacy_source()


def scratch():
    path = Path(os.environ["RUNNER_TEMP"])
    check(path.is_absolute() and path.resolve() == path and path.is_dir() and not path.is_relative_to(ROOT),
          "runner scratch is not isolated")
    return path / "start004-full-pilot"


def enough(area, reserve):
    check(shutil.disk_usage(area).free >= reserve, "scratch/headroom not available")


def state_path(area):
    return area / "state.json"


def observed_elapsed(key, cap):
    timestamp = os.environ.get(key)
    check(type(timestamp) is str and re.fullmatch(r"[0-9]{13}", timestamp), "missing stage owner time")
    elapsed = time.time() - int(timestamp) / 1000
    check(0 <= elapsed <= cap, "stage including checkout already exceeded its bound")
    return elapsed


def init_state(scope, area):
    check(sys.platform == "win32", "actual Windows is required for the stock commands")
    enough(area.parent, STORAGE_FREE)
    area.mkdir(exist_ok=False)
    state = {"scope": scope, "stages": {}, "first_failure": None}
    begin(state, area, "setup")
    state["stages"]["setup"]["start"] -= observed_elapsed("FULL_SETUP_STARTED", CAP["setup"])
    ar.write_json(state_path(area), state)
    preflight(scope)
    return state


def state_for(scope, area):
    state = ar.read_json(state_path(area))
    check(ar.closed(state, ("scope", "stages", "first_failure")) and state["scope"] == scope,
          "local worker state scope changed")
    return state


def begin(state, area, stage):
    check(stage not in state["stages"] and state["first_failure"] is None, "producer attempt cannot be resumed")
    if stage != "setup":
        previous = STAGES[STAGES.index(stage) - 1]
        check(state["stages"].get(previous, {}).get("state") == "completed", "prior stage is incomplete")
    state["stages"][stage] = {"start": time.monotonic(), "state": "running"}
    ar.write_json(state_path(area), state)


def finish(state, area, stage):
    current = state["stages"][stage]
    duration = time.monotonic() - current["start"]
    check(0 <= duration <= CAP[stage], "stage deadline exceeded")
    current.update(state="completed", duration_ms=int(duration * 1000))
    ar.write_json(state_path(area), state)


def note_failure(state, area, stage, kind):
    check(kind in FAILURE, "unknown failure class")
    if state["first_failure"] is None:
        state["first_failure"] = {"stage": stage, "kind": kind}
        if stage in state["stages"]:
            state["stages"][stage]["state"] = "stopped"
    ar.write_json(state_path(area), state)


class Stop(ValueError):
    def __init__(self, kind):
        super().__init__(kind)
        self.kind = kind


def stop_process(proc):
    if sys.platform == "win32":
        try:
            subprocess.run(["taskkill.exe", "/PID", str(proc.pid), "/T", "/F"], stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, check=False, timeout=5)
        except subprocess.SubprocessError:
            pass
    if proc.poll() is None:
        proc.kill()


def stock_process(args, area, stage, state):
    remain = state["stages"][stage]["start"] + CAP[stage] - time.monotonic()
    if remain <= 0:
        raise Stop("deadline")
    with (area / (stage + ".log")).open("ab") as log:
        proc = subprocess.Popen([str(x) for x in args], cwd=ROOT, stdin=subprocess.DEVNULL,
                                stdout=log, stderr=subprocess.STDOUT)
        limit = time.monotonic() + remain
        try:
            while proc.poll() is None:
                kind = ("deadline" if time.monotonic() >= limit else
                        "resource-exhausted" if shutil.disk_usage(area).free < WORKER_HEADROOM else None)
                if kind:
                    raise Stop(kind)
                try:
                    proc.wait(timeout=min(0.5, max(0.001, limit - time.monotonic())))
                except subprocess.TimeoutExpired:
                    continue
            if proc.returncode != 0:
                raise Stop("stock-nonzero")
        finally:
            if proc.poll() is None:
                stop_process(proc)
    if time.monotonic() > limit:
        raise Stop("deadline")


def fixture(root):
    return root / "staging/package_player/nw_package_player_fixture.exe"


def stage_setup(scope, area, state, dxc):
    check(dxc.is_absolute() and dxc.resolve() == dxc and dxc.is_file(), "DXC must be an ordinary exact tool")
    runtime = area / "clang-cl-dev"
    bootstrap = area.parent / "nw01-bootstrap-provenance.json"
    STOCK.host.toolchain(ROOT, bootstrap, dxc, scope["merge"])
    stock_process(["cmake", "--preset", "clang-cl-dev", "-B", runtime], area, "setup", state)
    stock_process(["cmake", "--build", runtime, "--target", "nw_package_player_fixture",
                   "nodewerkc", "nw_graph_cli", "--parallel", "2"], area, "setup", state)
    check(fixture(runtime).is_file(), "stock Windows NW-04 fixture absent")
    graph_candidates = list(runtime.rglob("nw_graph_cli.exe"))
    check(len(graph_candidates) == 1, "stock canonical digest helper absent or ambiguous")
    h = hashlib.sha256()
    for source in ("src/graph/nw_graph.cpp", "src/graph/nw_graph_cli.cpp"):
        h.update((ROOT / source).read_bytes())
    # Match the exact cache path the unchanged stock compiler expects.
    target = Path(tempfile.gettempdir()) / ("nw03-nw02-digest-" + h.hexdigest()[:16]) / "nw_graph_cli.exe"
    target.parent.mkdir(exist_ok=True)
    check(not target.exists(), "stale graph CLI cache")
    shutil.copyfile(graph_candidates[0], target)


def complete_receipt(path, scope, format_name):
    receipt = ar.read_json(path)
    check(receipt.get("format") == format_name and receipt.get("revision") == scope["merge"] and
          receipt.get("tree") == scope["tree"] and receipt.get("status") == "passed" and
          receipt.get("phase") == "complete", "stock receipt is incomplete, stopped, or foreign")
    return receipt


def custody(scope, area, dxc):
    """Hash live Windows executables on both sides of start004, not at the receiver."""
    path = area/"bunt/receipt.json"
    r = complete_receipt(path, scope, "nodewerk.bunt-raster-native")
    bootstrap = area.parent / "nw01-bootstrap-provenance.json"
    reader = area / "bunt-reader-build/nodewerk-studio-preview.exe"
    r_reader = Path(r["reader"]["path"])
    r_fixture = Path(r["fixture"]["path"])
    toolchain = ar.read_json(area / "bunt/toolchain.json")
    check(r_reader.resolve() == reader.resolve() and r_fixture.resolve() == fixture(area/"clang-cl-dev").resolve(),
          "stock Bunt reader or fixture escaped this job's scratch")
    hashes = {"bootstrap": STOCK.host.digest(bootstrap), "bunt_receipt": STOCK.host.digest(path),
              "toolchain": STOCK.host.digest(area/"bunt/toolchain.json"),
              "reader": STOCK.host.digest(reader), "fixture": STOCK.host.digest(r_fixture),
              "dxc": STOCK.host.digest(dxc)}
    check(hashes["bunt_receipt"] and hashes["toolchain"] == r["toolchain_sha256"] and
          hashes["bootstrap"] == toolchain["bootstrap_sha256"] and hashes["reader"] == r["reader"]["sha256"] and
          hashes["fixture"] == r["fixture"]["sha256"] and hashes["dxc"] == toolchain["files"]["dxc.exe"]["sha256"],
          "producer same-host executable custody differs from stock receipts")
    return hashes


def record(scope, area, state, stage, dxc):
    enough(area, WORKER_HEADROOM)
    runtime = area / "clang-cl-dev"
    if stage == "bunt":
        stock_process([sys.executable, ROOT/"tools/ci/bunt_raster_native.py", "--repo", ROOT,
                       "--runtime-build", runtime, "--fixture", fixture(runtime), "--dxc", dxc,
                       "--bootstrap-provenance", area.parent/"nw01-bootstrap-provenance.json",
                       "--expected-revision", scope["merge"], "--output", area/"bunt"], area, stage, state)
        receipt = complete_receipt(area/"bunt/receipt.json", scope, "nodewerk.bunt-raster-native")
        check(receipt.get("frames_submitted") == receipt.get("frames_captured") == 30 and
              len(receipt.get("sessions", [])) == 19, "full Bunt prerequisite incomplete")
        ar.write_json(area/"bunt/pilot-custody.json", custody(scope, area, dxc))
    else:
        stored = ar.read_json(area/"bunt/pilot-custody.json")
        check(custody(scope, area, dxc) == stored, "Bunt evidence changed before start004")
        stock_process([sys.executable, ROOT/"tools/ci/start004_projection_native.py", "--reader-receipt",
                       area/"bunt/receipt.json", "--revision", scope["merge"], "--dxc", dxc, "--out",
                       area/"start004"], area, stage, state)
        receipt = complete_receipt(area/"start004/receipt.json", scope, "nodewerk.start004-projection-native.v1")
        check(custody(scope, area, dxc) == stored and receipt.get("shared_reader_receipt_sha256") == stored["bunt_receipt"]
              and receipt.get("reader_sha256") == stored["reader"] and receipt.get("dxc_sha256") == stored["dxc"],
              "start004 did not use this stock Bunt reader/DXC in the same Windows job")
        ar.write_json(area/"start004/pilot-custody.json", stored)


def public_stages(state):
    return {name: {"state": item["state"], "duration_ms": item.get("duration_ms")}
            for name, item in state["stages"].items() if name != "seal"}


def priority_failure(directory):
    if directory.name == "bunt":
        from tools.ci import start004_full_bunt as bunt

        # A Bunt failure after native capture (e.g. independent-witness) may
        # have no pending operand pointer. Keep every available stock raw,
        # inside the role whitelist and Bunt's original archive limits.
        return tuple(sorted(bunt.raw_inventory()))
    receipt = directory / "receipt.json"
    if not receipt.exists():
        return ()
    r = ar.read_json(receipt)
    chosen = []
    items = r.get("first_pending", [])
    if type(items) is list:
        for value in items[:2]:
            if type(value) is str:
                p = Path(value)
                if p.is_absolute() and p.is_relative_to(directory):
                    name = p.relative_to(directory).as_posix()
                    if ar.safe_name(name) and name.endswith(ar.RAW_SUFFIX):
                        chosen.append(name)
    return tuple(chosen)


def start_publication(state, area, started):
    check("seal" not in state["stages"], "a publication attempt cannot resume")
    state["stages"]["seal"] = {"start": started, "state": "running"}
    ar.write_json(state_path(area), state)


def collect_failure(state, area):
    for stage in STAGES[:3]:
        if state["stages"].get(stage, {}).get("state") != "completed":
            note_failure(state, area, stage,
                         "incomplete-stage" if stage in state["stages"] else "previous-stage-missing")
            break


def publication_elapsed(state, *, clock=time.monotonic):
    started = state["stages"]["seal"]["start"]
    elapsed = clock() - started
    check(0 <= elapsed <= CAP["seal"], "shared seal/upload deadline exceeded")
    return elapsed


def admit_upload(state, area, owner, *, clock=time.monotonic):
    check(owner in ar.ENVELOPES and (area/"sealed"/(owner+".zip")).is_file(),
          "cannot upload missing pilot evidence")
    remain = CAP["seal"] - publication_elapsed(state, clock=clock)
    # Actions accepts whole minutes. Round down, leave five seconds for
    # crossing the step boundary, and never raise the original per-upload cap.
    minutes = min(2, int((remain - 5) // 60))
    check(minutes >= 1, "too little of the shared seal/upload budget remains")
    return minutes


def finish_upload(state, results, *, clock=time.monotonic):
    # This span starts before collecting any stop-data and includes guards,
    # both actions, GitHub handoff overhead and the check itself.
    elapsed = publication_elapsed(state, clock=clock)
    check(tuple(results) == ("success", "success"), "both immutable upload actions did not succeed")
    return int(elapsed * 1000)


def emit_output(name, value):
    with Path(os.environ["GITHUB_OUTPUT"]).open("a", encoding="utf-8") as stream:
        stream.write(f"{name}={value}\n")


def upload_attestation(raw):
    check(type(raw) is str and re.fullmatch(r"(?:0|[1-9][0-9]{0,5})", raw) and
          int(raw) <= CAP["seal"] * 1000, "missing or late shared seal/upload attestation")
    return int(raw)


def seal(scope, area, state, *, started=None):
    if started is None:
        started = time.monotonic()
    start_publication(state, area, started)
    collect_failure(state, area)
    output = area/"sealed"
    output.mkdir(exist_ok=False)
    for role in ar.ENVELOPES:
        folder = area/role
        folder.mkdir(exist_ok=True)
        for stage in STAGES[:3]:
            log = area/(stage+".log")
            if role in (stage, "bunt") and log.is_file():
                dest = folder/("pilot-" + stage + ".log")
                # Keep the first evidence; don't spread private environment dumps.
                with log.open("rb") as source, dest.open("xb") as target:
                    target.write(source.read(32768))
        try:
            ar.seal(folder, output/(role+".zip"), role, scope=scope, stages=public_stages(state),
                    first_failure=state["first_failure"], priority=priority_failure(folder))
        except (ValueError, OSError):
            if state["first_failure"] is not None:
                raise
            note_failure(state, area, "seal", "invalid-evidence")
            # No complete archive is admissible once either peer's seal fails.
            for stale in output.iterdir():
                stale.unlink()
            return seal_stopped(scope, area, state, output)
    try:
        finish(state, area, "seal")
    except ValueError:
        note_failure(state, area, "seal", "deadline")
        for stale in output.iterdir():
            stale.unlink()
        return seal_stopped(scope, area, state, output)
    return state["first_failure"] is None


def seal_stopped(scope, area, state, output):
    for role in ar.ENVELOPES:
        ar.seal(area/role, output/(role+".zip"), role, scope=scope, stages=public_stages(state),
                first_failure=state["first_failure"], priority=priority_failure(area/role))
    return False


def glyph(name, value):
    check(type(value) is str and ar.match(ID, value), "invalid " + name)
    return int(value)


def at_utc(value):
    check(type(value) is str and re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z", value),
          "malformed provider UTC")
    return datetime.fromisoformat(value).timestamp()


def api_stream(endpoint, destination, cap, deadline):
    """Bound bytes as they leave gh; no unbounded subprocess stdout or temp file."""
    import threading

    timeout = min(45, deadline - time.monotonic())
    check(timeout > 0, "provider transfer deadline")
    command = ["gh", "api", "--method", "GET", endpoint]
    with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                          stdin=subprocess.DEVNULL) as proc:
        watchdog = threading.Timer(timeout, proc.kill)
        watchdog.daemon = True
        watchdog.start()
        try:
            actual = ar.copy_stream(proc.stdout, destination, cap)
            remaining = deadline - time.monotonic()
            check(remaining > 0 and proc.wait(timeout=remaining) == 0, "bounded provider request failed")
            return actual
        finally:
            watchdog.cancel()
            if proc.poll() is None:
                proc.kill()


def json_api(endpoint, deadline):
    from io import BytesIO

    data = BytesIO()
    api_stream(endpoint, data, ar.METADATA, deadline)
    return ar.strict_json(data.getvalue())


def expected_run_name(scope):
    return "start004-full-pilot:" + ":".join(str(scope[k]) for k in ("pr", "base", "head", "merge", "tree"))


def verified_workflow_refs(scope, attempt):
    # Provider records are authoritative. The Git object checked during
    # preflight binds that exact recorded commit to the caller/worker blobs.
    links = attempt.get("referenced_workflows")
    check(type(links) is list and 0 < len(links) <= 5, "attempt lacks reusable-workflow provenance")
    expected = f"{REPO}/{WORKER}@{scope['head']}"
    found = [row for row in links if row.get("path") == expected]
    check(len(found) == 1 and found[0].get("sha") == scope["head"] and found[0].get("ref") == REF,
          "provider did not bind the intended reusable worker at exact source")


def admitted_attempt(scope, templates, outcome):
    attempt, jobs, pr, main = templates
    check(attempt["id"] == int(scope["run"]) and attempt["run_attempt"] == int(scope["attempt"])
          and attempt["event"] == "workflow_dispatch" and attempt["head_sha"] == scope["head"]
          and attempt["head_branch"] == scope["ref"].removeprefix("refs/heads/")
          and attempt["path"] == WORKFLOW and attempt["display_title"] == expected_run_name(scope)
          and all(attempt[k]["login"] == scope["actor"] for k in ("actor", "triggering_actor"))
          and all(attempt[k]["id"] == REPO_ID for k in ("repository", "head_repository"))
          and attempt["status"] == "in_progress" and attempt["conclusion"] is None,
          "foreign provider attempt, scope, actor or route")
    verified_workflow_refs(scope, attempt)
    wrappers = jobs.get("jobs")
    check(type(wrappers) is list and type(jobs.get("total_count")) is int and
          jobs["total_count"] == len(wrappers) <= 16 and len({j["name"] for j in wrappers}) == len(wrappers),
          "provider job inventory missing or ambiguous")
    selected = {j["name"]: j for j in wrappers}
    check(PRODUCER_JOB in selected and RECEIVER_JOB in selected, "provider producer or receiver not unique")
    producer, receiver = selected[PRODUCER_JOB], selected[RECEIVER_JOB]
    for j in (producer, receiver):
        check(type(j["id"]) is int and j["id"] > 0 and type(j["run_id"]) is int and
              j["run_id"] == int(scope["run"]) and j["run_attempt"] == int(scope["attempt"]) and
              j["head_sha"] == scope["head"], "job not attempt-owned")
    check(producer["status"] == "completed" and producer["conclusion"] == outcome and
          receiver["status"] == "in_progress" and receiver["conclusion"] is None and
          producer["id"] != receiver["id"], "producer/receiver conclusion drift")
    check(pr["number"] == PR and pr["state"] == "open" and pr["draft"] is True and pr["mergeable"] is True
          and pr["merge_commit_sha"] == scope["merge"] and pr["head"]["repo"]["id"] == REPO_ID
          and pr["head"]["sha"] == scope["head"] and pr["head"]["ref"] == scope["ref"].removeprefix("refs/heads/")
          and pr["base"]["repo"]["id"] == REPO_ID and pr["base"]["ref"] == "main" and
          pr["base"]["sha"] == scope["base"] and main["object"]["sha"] == scope["base"],
          "source moved during receiving handoff")
    return producer["id"], receiver["id"]


def artifact_authority(scope, role, metadata, artifact, digest, *, now):
    run = metadata.get("workflow_run") or {}
    check(type(metadata.get("id")) is int and metadata["id"] == artifact and
          metadata.get("name") == f"{role}-start004-full-pilot-{scope['run']}-{scope['attempt']}" and
          metadata.get("expired") is False and metadata.get("digest") == "sha256:" + digest and
          type(metadata.get("size_in_bytes")) is int and 0 < metadata["size_in_bytes"] <= ar.ENVELOPES[role].wire and
          type(run.get("id")) is int and run["id"] == int(scope["run"]) and run["head_sha"] == scope["head"] and
          all(type(run.get(k)) is int and run[k] == REPO_ID for k in ("repository_id", "head_repository_id")) and
          now + 3600 <= at_utc(metadata["expires_at"]) <= at_utc(metadata["created_at"]) + 7 * 86400,
          "wrong, expired, oversize or unverifiable immutable artifact")


def provider_context(scope, outcome, deadline):
    base = f"repos/{REPO}"
    run = f"{base}/actions/runs/{scope['run']}/attempts/{scope['attempt']}"
    pr_ep, base_ep = f"{base}/pulls/{PR}", f"{base}/git/ref/heads/main"
    urls = (run, run + "/jobs?per_page=17", pr_ep, base_ep)
    return admitted_attempt(scope, [json_api(url, deadline) for url in urls], outcome)


def provider_download(scope, root, outcome, deadline):
    base = f"repos/{REPO}"
    jobs = provider_context(scope, outcome, deadline)
    result = {}
    seen = set()
    for role, cap in ar.ENVELOPES.items():
        artifact = glyph("artifact ID", os.environ[role.upper()+"_FULL_ID"])
        digest = os.environ[role.upper()+"_FULL_SHA"].removeprefix("sha256:")
        check(ar.match(ar.HEX, digest) and artifact not in seen, "artifact ID collision or digest")
        seen.add(artifact)
        url = f"{base}/actions/artifacts/{artifact}"
        metadata = json_api(url, deadline)
        artifact_authority(scope, role, metadata, artifact, digest, now=time.time())
        path = root/(role + ".outer.zip")
        with path.open("xb") as target:
            found = api_stream(url+"/zip", target, cap.wire, deadline)
        check(found == {"size": metadata["size_in_bytes"], "sha256": digest}, "wrong immutable provider download")
        inner = root/(role+".zip")
        ar.unzip_outer(path, inner, role)
        check(time.time() + 3600 <= at_utc(metadata["expires_at"]), "artifact freshness window closed")
        result[role] = {"id": artifact, "digest": digest, "expires_at": metadata["expires_at"]}
        path.unlink()
    return jobs, result


def checked_stages(first, stages):
    check(type(stages) is dict and list(sorted(stages)) in
          ([], ["setup"], ["bunt", "setup"], ["bunt", "setup", "start004"]), "invalid stage inventory")
    for stage, item in stages.items():
        check(ar.closed(item, ("state", "duration_ms")) and item["state"] in ("running", "stopped", "completed"),
              "unknown recorded stage")
        duration = item["duration_ms"]
        if item["state"] == "completed":
            check(type(duration) is int and 0 <= duration <= CAP[stage] * 1000, "wrong completed duration")
        else:
            check(duration is None, "unfinished stage supplied an invented duration")
    if first is None:
        check(set(stages) == set(STAGES[:3]) and all(x["state"] == "completed" for x in stages.values()),
              "success-shaped stopped stages")
    else:
        check(ar.closed(first, ("stage", "kind")) and first["stage"] in STAGES and first["kind"] in FAILURE and
              all(stages.get(s, {}).get("state") == "completed" for s in STAGES[:STAGES.index(first["stage"])])
              and not any(stages.get(s, {}).get("state") == "completed" for s in STAGES[STAGES.index(first["stage"]):]),
              "first failure not consistent with stage sequence")


def receive(scope, root, result):
    from tools.ci import start004_full_bunt as bunt
    from tools.ci import start004_full_replay as start004

    envelopes, directories = {}, {}
    raw_names = {"bunt": set(bunt.raw_inventory()),
                 "start004": {item[0] for item in start004.raw_extents().values()}}
    for role in ar.ENVELOPES:
        folder = root/(role+"-decoded")
        directories[role] = folder
        envelopes[role] = ar.unpack(root/(role+".zip"), folder, role, scope, raw_names=raw_names[role])
    header = envelopes["bunt"]
    disposition = header["disposition"]
    check(all(header[k] == envelopes["start004"][k] for k in ("stages", "first_failure", "disposition")),
          "split producer outcomes")
    checked_stages(header["first_failure"], header["stages"])
    if result == "failure":
        check(disposition == "stopped" and header["first_failure"] is not None, "green archive on failed producer")
        return {"outcome": "stopped", "first_failure": header["first_failure"]}
    check(result == "success" and disposition == "producer-complete" and header["first_failure"] is None,
          "stopped or non-provider producer cannot qualify")
    b, s = directories["bunt"], directories["start004"]
    rb = complete_receipt(b/"receipt.json", scope, "nodewerk.bunt-raster-native")
    rs = complete_receipt(s/"receipt.json", scope, "nodewerk.start004-projection-native.v1")
    expected = ar.read_json(b/"pilot-custody.json")
    dxc_entry = ar.read_json(b/"toolchain.json")["files"]["dxc.exe"]
    check(ar.closed(expected, ("bootstrap", "bunt_receipt", "toolchain", "reader", "fixture", "dxc")) and
          all(ar.match(ar.HEX, v) for v in expected.values()) and expected == ar.read_json(s/"pilot-custody.json") and
          expected["bunt_receipt"] == rs["shared_reader_receipt_sha256"] ==
          ar.file_digest(b/"receipt.json", ar.METADATA)["sha256"] and
          expected["bootstrap"] == ar.file_digest(b/"bootstrap-provenance.json", ar.METADATA)["sha256"] and
          expected["toolchain"] == rb["toolchain_sha256"] == ar.file_digest(b/"toolchain.json", ar.METADATA)["sha256"] and
          expected["dxc"] == rs["dxc_sha256"] == dxc_entry["sha256"] and
          expected["reader"] == rs["reader_sha256"] == rb["reader"]["sha256"] and
          expected["fixture"] == rb["fixture"]["sha256"] and rs["shared_raster_status"] == "passed" and
          rb["adapter"] == rs["adapter"], "Bunt and start004 exact Windows custody split")
    middle = bunt.verify(b, rb)  # independently verifies pinned toolchain and exact safe Windows executable.
    pilot_root = bunt.anchored(rb["reader"]["path"], "bunt-reader-build/nodewerk-studio-preview.exe")
    nw04_root = bunt.anchored(rb["fixture"]["path"],
                            "clang-cl-dev/staging/package_player/nw_package_player_fixture.exe")
    check(pilot_root.name == "start004-full-pilot" and nw04_root == pilot_root,
          "Bunt reader and fixture paths do not bind the same Windows pilot root")
    final = start004.verify(s, rs, dxc_executable=dxc_entry["path"],
                            windows_output=str(pilot_root/"start004"))
    return {"outcome": "verified-provider-content-only", "bunt": middle, "start004": final, "custody": expected}


def verify(scope, area):
    check(sys.platform.startswith("linux") and area.parent.is_dir(), "independent Linux receiver required")
    enough(area.parent, RECEIVER_FREE)
    area.mkdir(exist_ok=False)
    preflight(scope)
    result = os.environ["FULL_PRODUCER_RESULT"]
    check(result in ("success", "failure"), "failed/cancelled producer without verifiable archives")
    publication_ms = upload_attestation(os.environ.get("FULL_PUBLICATION_MS"))
    transfer_left = 300 - observed_elapsed("FULL_RECEIVE_STARTED", 300)
    jobs, artifacts = provider_download(scope, area, result, time.monotonic() + transfer_left)
    began = time.monotonic()
    value = receive(scope, area, result)
    check(time.monotonic() - began <= VERIFY_CAP, "independent replay deadline exceeded")
    # Revalidate provider identity, attempts and source after replay, not just
    # before the potentially long transfer. Do not start a new proof on drift.
    deadline = time.monotonic() + 45
    check(provider_context(scope, result, deadline) == jobs and
          all(time.time()+3600 <= at_utc(data["expires_at"]) for data in artifacts.values()),
          "source/job identity or artifact freshness moved during verification")
    ar.write_json(area/"verifier.json", {"format": "nodewerk.start004-full-pilot-receiver.v1",
                   "scope": scope, "producer_job": jobs[0], "receiver_job": jobs[1],
                   "source_artifacts": artifacts, "publication_ms": publication_ms, **value})
    check((area/"verifier.json").stat().st_size <= ar.MIB, "verifier receipt exceeds bound")
    return value["outcome"] == "verified-provider-content-only"


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__)
    commands = cli.add_subparsers(dest="command", required=True)
    for name in ("prepare", "setup", "bunt", "start004", "seal", "admit-upload", "finish-upload", "verify"):
        command = commands.add_parser(name)
        if name in ("setup", "bunt", "start004"):
            command.add_argument("--dxc", required=True, type=Path)
        elif name == "admit-upload":
            command.add_argument("--owner", choices=tuple(ar.ENVELOPES), required=True)
    args = cli.parse_args(argv)
    entered = time.monotonic()
    scope, area = scope_from_environment(), scratch()
    if args.command == "verify":
        return 0 if verify(scope, area) else 1
    if args.command == "prepare":
        init_state(scope, area)
        return 0
    check(sys.platform == "win32", "actual Windows producer required")
    state = state_for(scope, area)
    if args.command == "seal":
        return 0 if seal(scope, area, state, started=entered) else 1
    if args.command == "admit-upload":
        emit_output("minutes", admit_upload(state, area, args.owner))
        return 0
    if args.command == "finish-upload":
        elapsed = finish_upload(state, (os.environ["BUNT_UPLOAD_RESULT"], os.environ["START004_UPLOAD_RESULT"]))
        emit_output("elapsed_ms", elapsed)
        return 0
    stage = args.command
    if stage != "setup":
        begin(state, area, stage)
    try:
        if stage == "setup":
            stage_setup(scope, area, state, args.dxc)
        else:
            record(scope, area, state, stage, args.dxc)
        finish(state, area, stage)
    except Stop as stop:
        note_failure(state, area, stage, stop.kind)
        raise
    except (ValueError, KeyError, OSError, subprocess.SubprocessError):
        note_failure(state, area, stage, "invalid-evidence")
        raise
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (ValueError, KeyError, TypeError, AttributeError, OSError, BadZipFile, subprocess.SubprocessError) as error:
        print("start004 full pilot refused: " + type(error).__name__, file=sys.stderr)
        raise SystemExit(1)
