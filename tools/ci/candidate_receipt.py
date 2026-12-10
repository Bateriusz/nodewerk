"""Authenticate offline candidate delivery without executing its archives.

This receipt belongs only to the explicit qualification/RTX wrapper dispatch.
It is not the historical PR integration receipt and never authorizes hardware.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile
from urllib.request import Request, build_opener

from delivery_receipt import BASE, NoCredentialRedirect, names, time

CALLERS = {
    ".github/workflows/qualification-artifacts.yml": frozenset(
        ("production", "film-small", "film-inspection", "audio", "examples")),
    ".github/workflows/rtx-artifacts.yml": frozenset(
        ("gpu", "compact", "work-graphs", "film-native")),
}
SHA = re.compile(r"[0-9a-f]{40}")
DIGEST = re.compile(r"sha256:[0-9a-f]{64}")
VERIFIER = "candidate / ci-verdict"


def _require(condition: bool, message: str):
    if not condition:
        raise ValueError(message)


def _positive(value) -> bool:
    return type(value) is int and value > 0


def _object(value) -> dict:
    return value if isinstance(value, dict) else {}


def qualify_candidate(repo, run, jobs, commit, source, profile, attempt):
    """Check GitHub's exact dispatch, source, attempt and successful verifier.

    The wrapper run normally remains in progress while this final job executes.
    The completed candidate verifier, not the wrapper's eventual conclusion,
    supplies the offline qualification decision.
    """
    _require(isinstance(repo, str) and
             re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repo) is not None,
             "invalid repository identity")
    _require(isinstance(source, str) and SHA.fullmatch(source) is not None,
             "full source SHA required")
    _require(isinstance(run, dict) and isinstance(commit, dict), "missing run or commit")
    tree = _object(commit.get("tree")).get("sha")
    _require(commit.get("sha") == source and isinstance(tree, str) and SHA.fullmatch(tree) is not None,
             "commit or tree does not match the selected source")
    path = run.get("path")
    _require(isinstance(path, str) and path in CALLERS and isinstance(profile, str) and
             profile in CALLERS[path], "wrong caller workflow or candidate profile")
    _require(run.get("event") == "workflow_dispatch" and run.get("head_sha") == source and
             _object(run.get("repository")).get("full_name") == repo and
             _object(run.get("head_repository")).get("full_name") == repo,
             "foreign repository, event or stale candidate source")
    _require(_positive(run.get("id")) and _positive(attempt) and
             type(run.get("run_attempt")) is int and run["run_attempt"] == attempt,
             "wrong candidate run attempt")
    _require(isinstance(jobs, list) and bool(jobs), "missing current-attempt jobs")
    _require(all(isinstance(job, dict) and job.get("run_id") == run["id"] and
                 type(job.get("run_attempt")) is int and job["run_attempt"] == attempt for job in jobs),
             "foreign or stale job attempt")
    matches = [job for job in jobs if isinstance(job.get("name"), str) and
               (job["name"] == "ci-verdict" or job["name"].endswith(" / ci-verdict"))]
    _require(len(matches) == 1, "missing or duplicate candidate verifier")
    verifier = matches[0]
    _require(verifier["name"] == VERIFIER and _positive(verifier.get("id")) and
             verifier.get("status") == "completed" and verifier.get("conclusion") == "success",
             "candidate verifier did not complete successfully")
    marker = f"Qualified {source} tree {tree}"
    steps = verifier.get("steps")
    _require(isinstance(steps, list), "missing candidate verifier steps")
    markers = [step for step in steps if isinstance(step, dict) and
               isinstance(step.get("name"), str) and step["name"].startswith("Qualified ")]
    _require(len(markers) == 1 and markers[0].get("name") == marker and
             markers[0].get("status") == "completed" and markers[0].get("conclusion") == "success",
             "missing successful exact-source/tree qualification marker")
    return {"tree": tree, "workflow_path": path, "verifier_job_id": verifier["id"],
            "verifier_job_status": verifier["status"], "verifier_job_conclusion": verifier["conclusion"],
            "verifier_step": marker}


def select_artifacts(run: dict, artifacts: list, source: str, profile: str) -> list[dict]:
    """Choose every named current-attempt output; old/expired output is no substitute."""
    _require(isinstance(artifacts, list), "missing artifact enumeration")
    started = time(run["run_started_at"])
    _require(started.tzinfo is not None, "run start lacks a time zone")
    selected = []
    for name in names(profile, source):
        matching = []
        for item in artifacts:
            if not isinstance(item, dict) or item.get("name") != name:
                continue
            created = time(item.get("created_at", ""))
            _require(created.tzinfo is not None, "artifact creation lacks a time zone")
            if created >= started:
                matching.append(item)
        _require(len(matching) == 1, f"missing unique current-attempt artifact {name}")
        artifact = matching[0]
        artifact_run = _object(artifact.get("workflow_run"))
        _require(artifact.get("expired") is False and _positive(artifact.get("id")) and
                 artifact_run.get("id") == run["id"] and
                 isinstance(artifact.get("digest"), str) and DIGEST.fullmatch(artifact["digest"]) is not None,
                 f"expired or unauthenticated candidate artifact {name}")
        if "head_sha" in artifact_run:
            _require(artifact_run["head_sha"] == source, "artifact belongs to a different source")
        selected.append(artifact)
    _require(len({item["id"] for item in selected}) == len(selected), "duplicate artifact identity")
    return selected


def verify_archives(repo: str, run_id: int, artifacts: list[dict], open_api) -> list[dict]:
    """Hash downloaded bytes as a bounded-memory stream; never extract or run them."""
    records = []
    for artifact in artifacts:
        digest = hashlib.sha256()
        length = 0
        with open_api(f"/actions/artifacts/{artifact['id']}/zip") as response:
            for block in iter(lambda: response.read(1024 * 1024), b""):
                digest.update(block)
                length += len(block)
        _require(length > 0 and "sha256:" + digest.hexdigest() == artifact["digest"],
                 f"downloaded archive differs from the GitHub digest: {artifact['name']}")
        records.append({"name": artifact["name"], "id": artifact["id"],
                        "sha256": digest.hexdigest(), "archive_bytes": length,
                        "url": f"https://github.com/{repo}/actions/runs/{run_id}/artifacts/{artifact['id']}"})
    return records


class GitHubAPI:
    def __init__(self, repo: str, token: str):
        self.repo = repo
        self.token = token
        self.opener = build_opener(NoCredentialRedirect)

    def open(self, path: str):
        request = Request(BASE + "/repos/" + self.repo + path, headers={
            "Authorization": "Bearer " + self.token, "Accept": "application/vnd.github+json",
            "User-Agent": "nodewerk-candidate-artifact-receipt"})
        return self.opener.open(request, timeout=30)

    def get(self, path: str):
        with self.open(path) as response:
            return json.load(response)

    def all_items(self, path: str, key: str) -> list:
        result = []
        page = 1
        total = None
        while True:
            response = self.get(path + f"?per_page=100&page={page}")
            _require(isinstance(response, dict), "malformed GitHub enumeration")
            rows, count = response.get(key), response.get("total_count")
            _require(isinstance(rows, list) and type(count) is int and count >= 0,
                     "malformed GitHub enumeration")
            _require(total is None or total == count, "changing GitHub enumeration")
            total = count
            result.extend(rows)
            if len(result) >= count:
                _require(len(result) == count, "inconsistent GitHub enumeration")
                return result
            _require(bool(rows), "truncated GitHub enumeration")
            page += 1


def _write_receipt(output: Path, receipt: dict):
    _require(not output.exists(), "receipt output already exists")
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=output.parent,
                                         prefix=".candidate-receipt-", delete=False) as handle:
            temporary = Path(handle.name)
            json.dump(receipt, handle, indent=2, sort_keys=True)
            handle.write("\n")
        os.replace(temporary, output)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def main(argv: list[str] | None = None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", required=True)
    parser.add_argument("--profile", required=True)
    parser.add_argument("--output", type=Path, default=Path("candidate-receipt.json"))
    args = parser.parse_args(argv)
    repo = os.environ["GITHUB_REPOSITORY"]
    run_id = int(os.environ["GITHUB_RUN_ID"])
    attempt = int(os.environ["GITHUB_RUN_ATTEMPT"])
    _require(SHA.fullmatch(args.source) is not None and args.source == os.environ["GITHUB_SHA"],
             "selected source is not the wrapper workflow SHA")
    _require(re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repo) is not None and
             run_id > 0 and attempt > 0, "invalid workflow repository or run identity")
    api = GitHubAPI(repo, os.environ["GH_TOKEN"])
    run = api.get(f"/actions/runs/{run_id}")
    _require(run.get("id") == run_id, "API returned another run")
    jobs = api.all_items(f"/actions/runs/{run_id}/attempts/{attempt}/jobs", "jobs")
    commit = api.get("/git/commits/" + args.source)
    decision = qualify_candidate(repo, run, jobs, commit, args.source, args.profile, attempt)
    artifacts = api.all_items(f"/actions/runs/{run_id}/artifacts", "artifacts")
    selected = select_artifacts(run, artifacts, args.source, args.profile)
    records = verify_archives(repo, run_id, selected, api.open)
    receipt = {"schema": "candidate-artifacts-verified.v1", "role": "candidate-artifacts-verified.v1",
               "repository": repo, "source": args.source, "tree": decision["tree"],
               "run": run_id, "attempt": attempt, "profile": args.profile,
               "workflow_path": decision["workflow_path"], "offline_only": True,
               "integration_approval": False, "physical_execution": "not_triggered",
               "verifier": {"job_id": decision["verifier_job_id"], "name": VERIFIER,
                            "status": decision["verifier_job_status"],
                            "conclusion": decision["verifier_job_conclusion"], "step": decision["verifier_step"]},
               "artifacts": records}
    _write_receipt(args.output, receipt)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as summary:
            print("## Verified offline candidate artifacts\n", file=summary)
            print(f"Source `{args.source}`, tree `{decision['tree']}`, run {run_id}, attempt {attempt}.\n",
                  file=summary)
            print("This verifies the recorded offline delivery. It supplies no PR integration approval "
                  "and triggers no physical validation.\n", file=summary)
            for item in records:
                print(f"- [{item['name']}]({item['url']}): `{item['sha256']}`", file=summary)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
