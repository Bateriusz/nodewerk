"""Exact current-attempt GitHub proof and the two independently selected side ZIPs."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import time
from urllib.parse import urlparse
from urllib.request import build_opener, HTTPRedirectHandler, Request

from nw12a_archive_authority import EarlierUpload, api_zip_digest, archive_inventory, upload_zip_digest, _time
from nw12a_side_archive import _MAX_INPUT, read_members, sha
from nw12a_side_verify import PREVIEW, PRODUCER, RELEASE, canonical, typed_json, verify_cases
from wait_oracle import Api, authenticated, nw12a_terminal_receipt

_SHA = re.compile(r"[a-f0-9]{64}")
_ID = re.compile(r"[1-9][0-9]{0,15}")
REPO = "Bateriusz/nodewerk"
ROLE_NAMES = {"release": "nodewerk-nw12a-demo-windows", "preview": "nodewerk-nw12a-demo-preview"}
UPLOADS = {"runtime": "Upload exact scoped NW12A runtime proof, not either product download",
           "release": "Upload exact explicitly requested NW12A Windows runnable bundle",
           "preview": "Upload exact explicitly requested NW12A eleven-shot offline preview"}
WORKFLOW = ".github/workflows/ci.yml"


class _ArchiveRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, message, headers, url):
        dest = urlparse(url)
        host = dest.hostname or ""
        if (dest.scheme != "https" or dest.username or dest.password or dest.port not in (None, 443)
                or not host.endswith((".blob.core.windows.net", ".actions.githubusercontent.com"))):
            raise ValueError("unapproved GitHub Actions archive redirect")
        out = super().redirect_request(req, fp, code, message, headers, url)
        if out:
            out.remove_header("Authorization")
        return out


def _download(api: Api, artifact: dict, destination: Path, cap: int):
    identifier = artifact.get("id")
    digest = api_zip_digest(artifact.get("digest"))
    size = artifact.get("size_in_bytes")
    if (type(identifier) is not int or not _ID.fullmatch(str(identifier)) or type(size) is not int
            or not 1 <= size <= cap):
        raise ValueError("missing bounded GitHub immutable archive metadata")
    if destination.exists():
        raise ValueError("NW12A verifier only downloads into a fresh path")
    url = f"https://api.github.com/repos/{REPO}/actions/artifacts/{identifier}/zip"
    opener = build_opener(_ArchiveRedirect())
    req = Request(url, headers={"Authorization": f"Bearer {api.token}", "User-Agent": "nodewerk-nw12a-verdict"})
    deadline = max(0.0, api.end - time.monotonic())
    if not deadline:
        raise TimeoutError("NW12A archive deadline exhausted")
    check = hashlib.sha256()
    total = 0
    with opener.open(req, timeout=min(20, deadline)) as response, destination.open("xb") as file:
        while chunk := response.read(1024 * 1024):
            total += len(chunk)
            if total > cap or time.monotonic() > api.end:
                raise ValueError("NW12A ZIP length or time exceeded independently approved limit")
            check.update(chunk)
            file.write(chunk)
    if total != size or check.hexdigest() != digest:
        raise ValueError("downloaded NW12A ZIP differs from exact Actions metadata")
    return destination


def _role_marker(jobs: list, *, role: str, plan: str, run: int, attempt: int, required: bool):
    owners = [job for job in jobs if job.get("name", "").split(" / ")[-1] == "generated-runtime"
              and job.get("run_id") == run and job.get("run_attempt") == attempt]
    if len(owners) != 1:
        if not required and not owners:
            return None
        raise ValueError("missing or duplicate exact-attempt NW12A runtime job")
    job = owners[0]
    if required and job.get("conclusion") != "success":
        raise ValueError("required exact-attempt NW12A runtime job did not succeed")
    prefix = f"Ready nw12a-{role} {plan} "
    markers = [step for step in job.get("steps", []) if step.get("name", "").startswith(prefix)]
    uploads = [step for step in job.get("steps", []) if step.get("name") == UPLOADS[role]]
    if not markers:
        if required or any(step.get("conclusion") == "success" for step in uploads):
            raise ValueError("missing successful NW12A role marker (an upload is not a pass)")
        return None
    match = re.fullmatch(r"([1-9][0-9]{0,15}) ([a-f0-9]{64})", markers[0]["name"][len(prefix):])
    if (not match or job.get("conclusion") != "success" or len(markers) != 1
            or len(uploads) != 1 or uploads[0].get("conclusion") != "success"
            or markers[0].get("conclusion") != "success"
            or uploads[0]["number"] >= markers[0]["number"]):
        raise ValueError("wrong, duplicate or unqualified NW12A immutable role marker")
    return int(match[1]), match[2], uploads[0]["started_at"], uploads[0]["completed_at"]


def _side_publication_order(jobs, *, producer, run, attempt, runtime_marker, side):
    """Independently verify both original barriers preceded either positive upload."""
    owners = [job for job in jobs if job.get("name", "").split(" / ")[-1] == "generated-runtime"
              and job.get("run_id") == run and job.get("run_attempt") == attempt]
    if len(owners) != 1:
        raise ValueError("missing exact-attempt peer runtime owner for NW12A side delivery")
    steps = owners[0].get("steps", [])
    peers = [s for s in steps if s.get("name") == "Require actual NW-05 and NW-09 peer runtime passes for NW12A side delivery"]
    runtime = [s for s in steps if s.get("name") == "Smoke-test exact NW12A release and chapters and capture its same-package preview"]
    if (len(peers) != 1 or peers[0].get("conclusion") != "success"
            or len(runtime) != 1 or runtime[0].get("conclusion") != "success"):
        raise ValueError("incumbent NW05/NW09 real peers or NW12A runtime did not pass")
    terminal_time = _time(producer["completed_at"])
    proof_end = _time(runtime_marker[3])
    for role, marker in side.items():
        uploads = [s for s in steps if s.get("name") == UPLOADS[role]]
        if (len(uploads) != 1 or not marker
                or not peers[0]["number"] < runtime[0]["number"] < uploads[0]["number"]
                or not max(terminal_time, _time(peers[0]["completed_at"]), _time(runtime[0]["completed_at"]), proof_end)
                <= _time(marker[2])):
            raise ValueError("NW12A side upload preceded terminal producer, incumbent peers or runtime proof")


def _bind_artifact(api, *, name, marker, run, start):
    identifier, expected_digest, upload_start, upload_end = marker
    row = api.get(f"/actions/artifacts/{identifier}")
    created = _time(row["created_at"])
    if (row.get("id") != identifier or row.get("name") != name or row.get("expired") is not False
            or row.get("workflow_run", {}).get("id") != run or not _time(start) <= _time(upload_start) <= created <= _time(upload_end)
            or not re.fullmatch(r"sha256:[a-f0-9]{64}", row.get("digest", ""))):
        raise ValueError("foreign, stale or mismatched NW12A immutable archive metadata")
    return row, expected_digest


def _run_attempt(api, run, attempt, plan, context):
    row = api.get(f"/actions/runs/{run}/attempts/{attempt}")
    pr = row.get("pull_requests", [])
    if (row.get("event") != "pull_request" or row.get("id") != run or row.get("run_attempt") != attempt
            or row.get("path") != WORKFLOW or row.get("repository", {}).get("full_name") != REPO
            or row.get("head_repository", {}).get("full_name") != REPO or row.get("head_sha") != context["head"]
            or len(pr) != 1 or pr[0].get("number") != 47 or pr[0].get("head", {}).get("sha") != context["head"]
            or pr[0].get("base", {}).get("sha") != plan["base"] or pr[0].get("base", {}).get("ref") != "main"):
        raise ValueError("NW12A API workflow/attempt/source association differs from checked merge plan")
    _time(row["run_started_at"])
    return row


def verify_live(snapshot: Path, scratch: Path, env: dict) -> None:
    plan = typed_json(env["PLAN"].encode())
    scoped = plan.get("nw12a_side_proof", {})
    if (scoped.get("required") is not True or scoped.get("pr") != 47
            or scoped.get("role") != "nw12a_side_proof.v1" or scoped.get("delivery") not in {"none", "examples"}
            or env.get("GITHUB_REPOSITORY") != REPO or env.get("GITHUB_EVENT_NAME") != "pull_request"):
        raise ValueError("NW12A required exact independent verdict was not enrolled")
    if not all(_ID.fullmatch(env[key]) for key in ("GITHUB_RUN_ID", "GITHUB_RUN_ATTEMPT", "NW12A_GENERATED_ID")):
        raise ValueError("invalid GitHub immutable context in NW12A verifier")
    if not _SHA.fullmatch(env["NW12A_GENERATED_DIGEST"]):
        raise ValueError("missing exact generated-ready digest")
    run, attempt = int(env["GITHUB_RUN_ID"]), int(env["GITHUB_RUN_ATTEMPT"])
    if attempt > 20:
        raise ValueError("NW12A cannot independently reconcile more than 20 attempts")
    context = {"revision": plan["revision"], "tree": plan["tree"], "base": plan["base"], "head": scoped["head"],
               "plan": plan["id"], "run": run, "attempt": attempt, "producer": "windows-native-proofs"}
    if not env.get("GH_TOKEN"):
        raise ValueError("no scoped Actions read credential for NW12A immutable verdict")
    api = Api(REPO, env["GH_TOKEN"], time.monotonic()+360)
    current = _run_attempt(api, run, attempt, plan, context)
    jobs = api.jobs(run, attempt)
    generated_id = int(env["NW12A_GENERATED_ID"])
    generated_row = api.get(f"/actions/artifacts/{generated_id}")
    generated = authenticated("generated", jobs, [generated_row], run_id=run, attempt=attempt, plan_id=plan["id"])
    if generated is None or generated["id"] != str(generated_id) or generated["digest"] != env["NW12A_GENERATED_DIGEST"]:
        raise ValueError("wrong exact generated-ready producer ID/digest for NW12A")
    producers=[job for job in jobs if job.get("name", "").split(" / ")[-1] == "windows-native-proofs"
               and job.get("run_id") == run and job.get("run_attempt") == attempt]
    if len(producers) != 1 or producers[0].get("conclusion") != "success":
        raise ValueError("missing successful same-attempt Windows generated producer")
    producer_uploads=[step for step in producers[0].get("steps", [])
                      if step.get("name") == "Upload current-head runtime-smoke inputs"]
    if (len(producer_uploads) != 1 or producer_uploads[0].get("conclusion") != "success"
            or not _time(current["run_started_at"]) <= _time(producer_uploads[0]["started_at"])
            <= _time(generated_row["created_at"]) <= _time(producer_uploads[0]["completed_at"])):
        raise ValueError("original generated producer artifact is outside exact attempt upload step")
    runtime_marker = _role_marker(jobs, role="runtime", plan=plan["id"], run=run, attempt=attempt, required=True)
    name = f"nw12a-runtime-proof-{plan['revision']}-attempt-{attempt}"
    runtime_row, runtime_sha = _bind_artifact(api, name=name, marker=runtime_marker, run=run,
                                              start=current["run_started_at"])
    requested = scoped["delivery"] == "examples"
    side = {role: _role_marker(jobs, role=role, plan=plan["id"], run=run, attempt=attempt, required=requested)
            for role in ROLE_NAMES}
    if requested:
        if nw12a_terminal_receipt(jobs, generated, plan=plan, run_id=run, attempt=attempt) is None:
            raise ValueError("NW12A side proof producer is not terminal")
        _side_publication_order(jobs, producer=producers[0], run=run, attempt=attempt,
                                runtime_marker=runtime_marker, side=side)
    if not requested and any(marker is not None for marker in side.values()):
        raise ValueError("unrequested NW12A side delivery has successful role markers")
    older = {}
    for previous in range(1, attempt):
        prev_run = _run_attempt(api, run, previous, plan, context)
        older_jobs = api.jobs(run, previous)
        for role, base_name in ROLE_NAMES.items():
            marker = _role_marker(older_jobs, role=role, plan=plan["id"], run=run, attempt=previous, required=False)
            if marker is not None:
                identifier, _, _, end = marker
                name = f"{base_name}-{plan['revision']}-{plan['id']}-attempt-{previous}"
                if identifier in older:
                    raise ValueError("ambiguous earlier NW12A side archive ID")
                older[identifier] = EarlierUpload(previous, prev_run["run_started_at"], end, name)
    from datetime import datetime, timezone
    taken = datetime.now(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")
    expected = {role: marker[0] for role, marker in side.items() if marker is not None}
    inventory = archive_inventory(
        lambda page, per_page: api.get(f"/actions/runs/{run}/artifacts?per_page={per_page}&page={page}"),
        run=run, attempt=attempt, attempt_started=current["run_started_at"], attempt_observed=taken,
        source=plan["revision"], plan=plan["id"], delivery=scoped["delivery"],
        expected_ids=expected, older=older,
    )
    scratch.mkdir(mode=0o700)
    inputs = read_members(_download(api, generated_row, scratch / "generated.zip", _MAX_INPUT), PRODUCER,
                          exact=False, reserved_prefix="nw12a/")
    producer_seal = typed_json(inputs["ci-payload.json"])
    if (sha(canonical(producer_seal)) != generated["digest"]
            or producer_seal.get("source") != plan["revision"] or producer_seal.get("tree") != plan["tree"]
            or producer_seal.get("plan") != plan["id"] or producer_seal.get("configuration") != "generated"
            or any(producer_seal.get("files", {}).get(k) != sha(v) for k,v in inputs.items()
                   if k != "ci-payload.json")):
        raise ValueError("NW12A original generated package differs from sealed producer input")
    runtime_input = read_members(_download(api, runtime_row, scratch / "runtime.zip", 4*1024*1024),
                                 {"runtime-proof.json": 2*1024*1024}, aggregate=4*1024*1024)
    if sha(runtime_input["runtime-proof.json"]) != runtime_sha:
        raise ValueError("NW12A runtime proof does not match the exact job's successful marker")
    proof = typed_json(runtime_input["runtime-proof.json"])
    releases = previews = None
    for role, admitted in inventory.items():
        row, expected_zip = _bind_artifact(api, name=admitted.name, marker=side[role],
                                           run=run, start=current["run_started_at"])
        if api_zip_digest(row.get("digest")) != admitted.digest or upload_zip_digest(expected_zip) != admitted.digest:
            raise ValueError("NW12A upload step, immutable archive ID and service digest disagree")
        archive = _download(api, row, scratch / f"{role}.zip", _MAX_INPUT)
        if role == "release":
            releases = read_members(archive, RELEASE)
        else:
            previews = read_members(archive, PREVIEW)
    verify_cases(inputs, proof, context, {"id": generated_id, "inventory_sha256": generated["digest"]},
                 snapshot=snapshot, release_side=releases, preview_side=previews)
    if requested:
        print("NW12A verified authenticated runtime receipts and independently decoded both explicit archives; no physical execution")
    else:
        print("NW12A verified authenticated runtime and structured frame receipts; no side archive or independent pixel claim")
