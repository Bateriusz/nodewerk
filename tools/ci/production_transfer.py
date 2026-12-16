"""Authenticate original Actions producer transfers before replay, never publish."""
from __future__ import annotations

import argparse
from datetime import datetime
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import sys
import tempfile
import time

REPOSITORY = "Bateriusz/nodewerk"
WORKFLOW = ".github/workflows/production.yml"
TOOLS = Path(__file__).resolve().parents[1]
MAX_ARCHIVE = 512 << 20
META_LIMIT = 8 << 20
TRANSFER_SECONDS = 90
_SHA40 = re.compile(r"[0-9a-f]{40}")
_SHA64 = re.compile(r"[0-9a-f]{64}")
_NUMBER = re.compile(r"[1-9][0-9]{0,19}")
_TIME = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|[+-]\d{2}:\d{2})")


def require(ok, text):
    if not ok:
        raise ValueError(text)


def numeric(value):
    return type(value) is int and value > 0


def stamp(value):
    require(isinstance(value, str) and _TIME.fullmatch(value), "missing or invalid Actions service timestamp")
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def authenticate(get, *, run_id, attempt, source, branch, event, job_name, upload_name, artifact_id, name, sha256):
    """Use a repository-scoped read-only REST client and immutable upload outputs."""
    require(all(numeric(value) for value in (run_id, attempt, artifact_id))
            and _SHA40.fullmatch(source) and _SHA64.fullmatch(sha256), "invalid producer identity")
    attempt_path = f"/actions/runs/{run_id}/attempts/{attempt}"
    run = get(attempt_path)
    repository, head_repository = run["repository"], run["head_repository"]
    require(type(run["id"]) is int and run["id"] == run_id
            and type(run["run_attempt"]) is int and run["run_attempt"] == attempt
            and run["head_sha"] == source and run["head_branch"] == branch
            and run["event"] == event and run["path"] == WORKFLOW
            and repository["full_name"] == head_repository["full_name"] == REPOSITORY
            and numeric(repository["id"]) and repository["id"] == head_repository["id"]
            and numeric(head_repository["id"]), "foreign producer run or attempt")
    jobs = []
    total = None
    for page in range(1, 21):
        data = get(f"{attempt_path}/jobs?per_page=100&page={page}")
        count, batch = data["total_count"], data["jobs"]
        require(type(count) is int and 0 < count <= 2000 and (total is None or total == count)
                and isinstance(batch, list) and 0 < len(batch) <= 100, "invalid exact attempt jobs")
        total = count
        jobs.extend(batch)
        if len(jobs) >= total or len(batch) < 100:
            break
    require(len(jobs) == total and all(numeric(row["id"]) for row in jobs)
            and len({row["id"] for row in jobs}) == total, "incomplete or aliased exact attempt jobs")
    producers = [job for job in jobs if job["name"] == job_name]
    require(len(producers) == 1, "wrong or duplicate producing job")
    job = producers[0]
    require(type(job["run_id"]) is int and job["run_id"] == run_id
            and type(job["run_attempt"]) is int and job["run_attempt"] == attempt
            and job["head_sha"] == source and job["status"] == "completed" and job["conclusion"] == "success",
            "producing job did not succeed in this exact attempt")
    require(isinstance(job.get("steps"), list), "missing producer step inventory")
    uploads = [step for step in job["steps"] if step.get("name") == upload_name]
    require(len(uploads) == 1 and numeric(uploads[0]["number"])
            and uploads[0]["status"] == "completed" and uploads[0]["conclusion"] == "success",
            "missing, ambiguous or unsuccessful upload step")
    step = uploads[0]
    artifact = get(f"/actions/artifacts/{artifact_id}")
    owner = artifact["workflow_run"]
    require(type(artifact["id"]) is int and artifact["id"] == artifact_id
            and artifact["name"] == name and artifact["expired"] is False
            and artifact["digest"] == "sha256:" + sha256
            and type(owner["id"]) is int and owner["id"] == run_id
            and type(owner["repository_id"]) is int and owner["repository_id"] == repository["id"]
            and type(owner["head_repository_id"]) is int and owner["head_repository_id"] == head_repository["id"]
            and owner["head_sha"] == source and owner["head_branch"] == branch
            and numeric(artifact["size_in_bytes"]) and artifact["size_in_bytes"] <= MAX_ARCHIVE,
            "foreign, expired or changed producer ZIP metadata")
    timeline = tuple(stamp(value) for value in (run.get("run_started_at"), job.get("started_at"), step.get("started_at"),
                     artifact.get("created_at"), step.get("completed_at"), job.get("completed_at")))
    require(timeline == tuple(sorted(timeline)), "producer artifact creation is outside the actual upload step")
    return artifact["size_in_bytes"]


def stream_zip(open_api, artifact_id, expected_bytes, sha256, filename, deadline):
    actual = hashlib.sha256()
    count = 0
    with open_api(f"/actions/artifacts/{artifact_id}/zip") as response, filename.open("xb") as output:
        while True:
            require(time.monotonic() < deadline, "producer transfer deadline expired")
            block = response.read(min(1 << 20, expected_bytes - count + 1))
            require(time.monotonic() < deadline, "producer transfer deadline expired")
            if not block:
                break
            count += len(block)
            require(count <= expected_bytes, "oversize service producer ZIP")
            actual.update(block)
            output.write(block)
    require(count == expected_bytes and actual.hexdigest() == sha256, "producer ZIP size or digest differs")


def receive_candidate(api, env, root, scratch, deadline):
    def get(path):
        require(time.monotonic() < deadline, "producer metadata deadline expired")
        with api.open(path) as response:
            raw = response.read(META_LIMIT + 1)
        require(time.monotonic() < deadline and 0 < len(raw) <= META_LIMIT, "producer metadata limit")
        return json.loads(raw)

    source, ref = env["GITHUB_SHA"], env["GITHUB_REF"]
    pr, key, target = env["PRODUCTION_PR"], env["PRODUCTION_ARTIFACT_KEY"], env["PRODUCTION_TARGET"]
    artifact, sha256 = env["PRODUCTION_INPUT_ARTIFACT_ID"], env["PRODUCTION_INPUT_ARCHIVE_SHA256"]
    run, attempt = env["GITHUB_RUN_ID"], env["GITHUB_RUN_ATTEMPT"]
    require(env["GITHUB_REPOSITORY"] == REPOSITORY and env["GITHUB_EVENT_NAME"] == "workflow_dispatch"
            and ref.startswith("refs/heads/") and ref != "refs/heads/main" and _SHA40.fullmatch(source)
            and all(_NUMBER.fullmatch(value) for value in (pr, artifact, run, attempt))
            and _SHA64.fullmatch(sha256) and re.fullmatch(r"[a-z0-9-]{1,63}", key)
            and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", target), "invalid producer dispatch binding")
    pull = get("/pulls/" + pr)
    head, base = pull["head"], pull["base"]
    require(str(pull["number"]) == pr and pull["state"] == "open" and head["repo"]["full_name"] == REPOSITORY
            and base["repo"]["full_name"] == REPOSITORY and base["ref"] == "main"
            and head["sha"] == source and "refs/heads/" + head["ref"] == ref,
            "stale or foreign candidate producer")
    main = get("/commits/main")["sha"]
    require(_SHA40.fullmatch(main), "invalid current main SHA")
    comparison = get(f"/compare/{main}...{source}")
    require(comparison["merge_base_commit"]["sha"] == main
            and comparison["status"] in ("ahead", "identical"), "candidate no longer includes current main")
    size = authenticate(get, run_id=int(run), attempt=int(attempt), source=source,
                        branch=ref.removeprefix("refs/heads/"), event="workflow_dispatch",
                        job_name=f"candidate-demo-{target} / build",
                        upload_name="Upload unqualified inputs for the independent verifier",
                        artifact_id=int(artifact), name=f"production-input-{key}-{run}-{attempt}", sha256=sha256)
    require(not root.exists() and not root.is_symlink() and root.parent.resolve() == root.parent
            and scratch.is_dir() and scratch.resolve() == scratch, "candidate transfer requires private fresh storage")
    raw = scratch / "original.zip"
    stream_zip(api.open, int(artifact), size, sha256, raw, deadline)

    # Reuse the stock read-only ZIP/member containment checks after the original bytes authenticate.
    from film_local import extract
    extract(raw, root, deadline)


def own_transfer(name, argv, cwd, token_env, token, *, hard_end, cleanup=5.0):
    """External absolute bound around all blocking network and extraction calls."""
    sys.path.insert(0, str(TOOLS))
    from ci.linux_owned import Command, LinuxOwner

    start = time.monotonic()
    work = hard_end - start - cleanup
    require(math.isfinite(work) and work > 0, "expired owned transfer phase")
    owner = LinuxOwner(work, cleanup, hard_end=hard_end)
    env = os.environ.copy()
    # Do not persist tokens or pass them in argv. Only the single admitted
    # network worker receives the exact read-only credential.
    for field in ("PRODUCTION_TRANSFER_TOKEN", "GITHUB_TOKEN"):
        env.pop(field, None)
    if token_env:
        require(token_env in ("PRODUCTION_TRANSFER_TOKEN", "GITHUB_TOKEN") and bool(token),
                "missing scoped transfer credential")
        env[token_env] = token
    command = Command(name, [*argv, "--owned-cutoff", repr(owner.work_end)],
                      cwd, env, work, deadline=owner.work_end)
    owner.run([command], workers=1)
    # No finish callback can block the watchdog. A successful return proves
    # that the worker exited cleanly and its owned process group is empty.


def require_owned_cutoff(cutoff):
    require(sys.platform == "linux" and os.getpid() == os.getpgrp()
            and type(cutoff) is float and math.isfinite(cutoff) and cutoff > time.monotonic(),
            "transfer must run within its admitted Linux ownership window")


def main():
    cutoff = time.monotonic() + TRANSFER_SECONDS
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", required=True, type=Path)
    parser.add_argument("--owned-scratch", type=Path, help=argparse.SUPPRESS)
    parser.add_argument("--owned-cutoff", type=float, help=argparse.SUPPRESS)
    args = parser.parse_args()
    token = os.environ.pop("PRODUCTION_TRANSFER_TOKEN", "")
    require(bool(token), "missing scoped producer transfer credential")
    root = args.root.absolute()
    if args.owned_scratch is not None:
        require_owned_cutoff(args.owned_cutoff)
        from candidate_receipt import GitHubAPI
        sys.path.insert(0, str(TOOLS))
        receive_candidate(GitHubAPI(REPOSITORY, token, expires=args.owned_cutoff), os.environ,
                          root, args.owned_scratch, args.owned_cutoff)
        return
    require(args.owned_cutoff is None and not root.exists() and not root.is_symlink()
            and root.parent.is_dir() and root.parent.resolve() == root.parent,
            "candidate transfer requires private fresh storage")
    scratch = Path(tempfile.mkdtemp(prefix=".production-original-", dir=root.parent)).resolve()
    staged = scratch / "verified-input"
    # On a fault, leave the private directory quarantined; there is no
    # successful promotion, and no removal racing an unconfirmed retirement.
    own_transfer("candidate/original-upload", [sys.executable, "-u", str(Path(__file__).resolve()),
                 "--root", str(staged), "--owned-scratch", str(scratch)], Path.cwd(),
                 "PRODUCTION_TRANSFER_TOKEN", token, hard_end=cutoff)
    require(not root.exists() and not root.is_symlink() and staged.is_dir()
            and staged.resolve() == staged, "candidate transfer output changed before promotion")
    staged.rename(root)
    shutil.rmtree(scratch)


if __name__ == "__main__":
    main()
