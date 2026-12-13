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
from time import monotonic
from urllib.request import Request, build_opener
from zipfile import ZipFile

from delivery_receipt import BASE, NoCredentialRedirect, names, time
from product_plan import ACTION_ID, FILM_LOCAL, FILM_LOCAL_CALLER

CALLERS = {
    ".github/workflows/qualification-artifacts.yml": frozenset(
        ("production", "film-small", "film-inspection", "audio", "examples")),
    FILM_LOCAL_CALLER: frozenset(("gpu", "compact", "work-graphs", "film-native", FILM_LOCAL)),
}
SHA = re.compile(r"[0-9a-f]{40}")
DIGEST = re.compile(r"sha256:[0-9a-f]{64}")
VERIFIER = "candidate / ci-verdict"
LOCAL_ARCHIVE_LIMIT = 512 * 1024**2
LOCAL_EXPANDED_LIMIT = 1024**3
LOCAL_MEMBER_LIMIT = 16384
LOCAL_RECEIPT_SECONDS = 180
LOCAL_RECEIVE_STEP = "Independently receive the exact offline local film packet"
LAUNCH_TEMPLATE = Path(__file__).resolve().parents[1] / "launch-template.ps1.in"


def _require(condition: bool, message: str):
    if not condition:
        raise ValueError(message)


def _positive(value) -> bool:
    return type(value) is int and value > 0


def _object(value) -> dict:
    return value if isinstance(value, dict) else {}


def qualify_candidate(repo, run, jobs, commit, source, profile, attempt, *, local_branch="main"):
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
    if profile == FILM_LOCAL:
        _require(run.get("head_branch") == local_branch, "film-local verifier must qualify the exact branch dispatch")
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
    if profile == FILM_LOCAL:
        observations = [step for step in steps if isinstance(step, dict) and step.get("name") == LOCAL_RECEIVE_STEP]
        _require(len(observations) == 1 and observations[0].get("status") == "completed" and
                 observations[0].get("conclusion") == "success" and steps.index(observations[0]) < steps.index(markers[0]),
                 "missing successful independent film-local receiving before the verdict")
    return {"tree": tree, "workflow_path": path, "verifier_job_id": verifier["id"],
            "verifier_job_status": verifier["status"], "verifier_job_conclusion": verifier["conclusion"],
            "verifier_step": marker}


def select_artifacts(run: dict, artifacts: list, source: str, profile: str) -> list[dict]:
    """Choose every named current-attempt output; old/expired output is no substitute."""
    _require(isinstance(artifacts, list), "missing artifact enumeration")
    started = time(run["run_started_at"])
    _require(started.tzinfo is not None, "run start lacks a time zone")
    selected = []
    outputs = [f"film-local-{source}-{run['id']}-{run['run_attempt']}"] if profile == FILM_LOCAL else names(profile, source)
    for name in outputs:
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
        if profile == FILM_LOCAL or "head_sha" in artifact_run:
            _require(artifact_run.get("head_sha") == source, "artifact belongs to a different source")
        if profile == FILM_LOCAL:
            _require(artifact_run.get("head_branch") == run.get("head_branch", "main"), "film-local artifact did not come from the selected branch")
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
    def __init__(self, repo: str, token: str, expires=None):
        self.repo = repo
        self.token = token
        self.opener = build_opener(NoCredentialRedirect)
        self.expires = expires

    def open(self, path: str):
        request = Request(BASE + "/repos/" + self.repo + path, headers={
            "Authorization": "Bearer " + self.token, "Accept": "application/vnd.github+json",
            "User-Agent": "nodewerk-candidate-artifact-receipt"})
        timeout = min(30, self.expires - monotonic()) if self.expires is not None else 30
        _require(timeout > 0, "candidate archive recheck reached the transfer deadline")
        return self.opener.open(request, timeout=timeout)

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


def local_pins(env):
    pins = {part: env.get("FILM_LOCAL_" + part.upper(), "") for part in ("id", "archive", "index", "launcher")}
    _require(ACTION_ID.fullmatch(pins["id"]) is not None and
             all(re.fullmatch(r"[0-9a-f]{64}", pins[name]) for name in ("archive", "index", "launcher")),
             "missing or malformed authenticated film-local verifier outputs")
    return pins


LOCAL_PR_ROLE = "film-local-pr-fhd.v1"


def verify_local_freshness(api, repo, source, production):
    main = api.get("/git/ref/heads/main")
    base = _object(main.get("object")).get("sha")
    if "pr" in production:
        number = production["pr"]
        ref = production["source_ref"]
        _require(type(number) is str and ACTION_ID.fullmatch(number)
                 and isinstance(ref, str) and ref.startswith("refs/heads/")
                 and ref not in ("refs/heads/", "refs/heads/main"), "invalid film-local PR identity")
        pr = api.get(f"/pulls/{number}")
        head, target = _object(pr.get("head")), _object(pr.get("base"))
        _require(pr.get("number") == int(number) and pr.get("state") == "open"
                 and _object(head.get("repo")).get("full_name") == repo
                 and _object(target.get("repo")).get("full_name") == repo
                 and head.get("sha") == source and "refs/heads/" + str(head.get("ref")) == ref
                 and target.get("ref") == "main" and isinstance(base, str) and SHA.fullmatch(base)
                 and target.get("sha") == base, "closed, stale, foreign or mismatched film-local PR")
        return {"role": LOCAL_PR_ROLE, "pr": number, "source_ref": ref, "base": base}
    _require(base == source, "current main advanced before film-local qualification")
    run = api.get(f"/actions/runs/{production['production_run']}")
    _require(type(run.get("id")) is int and run["id"] == int(production["production_run"])
             and type(run.get("run_attempt")) is int and run["run_attempt"] == int(production["production_attempt"])
             and run.get("path") == ".github/workflows/production.yml" and run.get("event") == "push"
             and run.get("head_sha") == source and run.get("head_branch") == "main"
             and _object(run.get("repository")).get("full_name") == repo
             and _object(run.get("head_repository")).get("full_name") == repo
             and run.get("status") == "completed" and run.get("conclusion") == "success",
             "film-local Production attempt is stale, foreign or unqualified")


def stream_local_member(stream, limit, expires, destination=None):
    digest, length = hashlib.sha256(), 0
    while True:
        _require(monotonic() < expires, "film-local archive recheck deadline expired")
        block = stream.read(1024 * 1024)
        _require(monotonic() < expires, "film-local archive recheck deadline expired")
        if not block:
            break
        length += len(block)
        _require(length <= limit, "film-local archive or member exceeds its bound")
        digest.update(block)
        if destination is not None:
            destination.write(block)
    _require(length > 0, "empty film-local archive or member")
    return digest.hexdigest(), length


def verify_local_archive(repo, run_id, artifact, pins, open_api, template, expires, *, candidate=None):
    _require(str(artifact["id"]) == pins["id"] and artifact["digest"] == "sha256:" + pins["archive"],
             "film-local service artifact differs from independent verifier outputs")
    size = artifact.get("size_in_bytes")
    _require(type(size) is int and 0 < size <= LOCAL_ARCHIVE_LIMIT, "film-local archive size exceeds its bound")
    with tempfile.TemporaryFile() as sealed:
        with open_api(f"/actions/artifacts/{artifact['id']}/zip") as response:
            digest, length = stream_local_member(response, size, expires, sealed)
        _require(digest == pins["archive"] and length == size,
                 "film-local ZIP bytes differ from the independently received service archive")
        sealed.seek(0)
        with ZipFile(sealed) as archive:
            members = archive.infolist()
            _require(0 < len(members) <= LOCAL_MEMBER_LIMIT and sum(row.file_size for row in members) <= LOCAL_EXPANDED_LIMIT,
                     "film-local expanded inventory exceeds its bound")
            for name, anchor in (("film-local.json", pins["index"]), ("run-local.ps1", pins["launcher"]),
                                 ("tools/launch-template.ps1.in", hashlib.sha256(template).hexdigest())):
                matched = [entry for entry in members if entry.filename.casefold() == name.casefold()]
                _require(len(matched) == 1 and matched[0].filename == name and not matched[0].is_dir(),
                         "missing unique pinned film-local archive member " + name)
                with archive.open(matched[0]) as member:
                    _require(stream_local_member(member, matched[0].file_size, expires) == (anchor, matched[0].file_size),
                             "film-local archive member differs from its anchor: " + name)
            if candidate is not None:
                _require(archive.getinfo("film-local.json").file_size <= 16 * 1024**2,
                         "oversize film-local candidate index")
                index = json.loads(archive.read("film-local.json"))
                _require(index.get("production") == candidate,
                         "film-local packet was built against a different PR/base")
    return {"name": artifact["name"], "id": artifact["id"], "sha256": digest, "archive_bytes": length,
            "index_sha256": pins["index"], "launcher_sha256": pins["launcher"],
            "url": f"https://github.com/{repo}/actions/runs/{run_id}/artifacts/{artifact['id']}"}


def local_command(template, source, run, attempt, pins):
    substitutions = {"source": source, "run": str(run), "attempt": str(attempt),
                     **{name + "_sha256": pins[name] for name in ("archive", "launcher", "index")}}
    _require(SHA.fullmatch(source) is not None and ACTION_ID.fullmatch(str(run)) is not None
             and ACTION_ID.fullmatch(str(attempt)) is not None and
             all(re.fullmatch(r"[0-9a-f]{64}", pins[name]) for name in ("archive", "index", "launcher")),
             "invalid quoting anchors for trusted launch template")
    command = template.decode("utf-8").rstrip("\r\n")
    _require(len(command.splitlines()) == 1 and command.startswith("& {"), "expected one trusted launch command")
    markers = set(re.findall(r"<([a-z0-9_]+)>", command))
    _require(markers == set(substitutions), "unexpected trusted launch template substitutions")
    return re.sub(r"<([a-z0-9_]+)>", lambda match: substitutions[match[1]], command)


LOCAL_LAUNCH_HOLD = "HOLD: original-package comparison pending"


def local_summary(path, receipt):
    artifact, = receipt["artifacts"]
    with path.open("x", encoding="utf-8") as summary:
        print("## Verified offline local film packet\n", file=summary)
        print(f"**{LOCAL_LAUNCH_HOLD}**\n", file=summary)
        print("The coordinator must independently match both original gallery packages before operator handoff.\n",
              file=summary)
        print(f"Source `{receipt['source']}`, tree `{receipt['tree']}`, run {receipt['run']}, attempt {receipt['attempt']}.\n",
              file=summary)
        print(f"Offline artifact [{artifact['name']}]({artifact['url']}) (ID {artifact['id']}).\n",
              file=summary)
        for field in ("sha256", "index_sha256", "launcher_sha256"):
            print(f"- `{field}` `{artifact[field]}`", file=summary)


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
    is_local = args.profile == FILM_LOCAL
    expires = monotonic() + LOCAL_RECEIPT_SECONDS if is_local else None
    token = os.environ.pop("GH_TOKEN") if is_local else os.environ["GH_TOKEN"]
    if is_local:
        os.environ.pop("GITHUB_TOKEN", None)
    api = GitHubAPI(repo, token, expires=expires) if is_local else GitHubAPI(repo, token)
    del token
    if is_local:
        from product_plan import check
        plan = json.loads(os.environ["PLAN"])
        check(plan)
        _require(plan["delivery"] == args.profile and plan["revision"] == args.source, "foreign film-local plan")
        production = plan["film_local"]
        pins = local_pins(os.environ)
        template = LAUNCH_TEMPLATE.read_bytes()
        candidate = verify_local_freshness(api, repo, args.source, production)
    run = api.get(f"/actions/runs/{run_id}")
    _require(run.get("id") == run_id, "API returned another run")
    jobs = api.all_items(f"/actions/runs/{run_id}/attempts/{attempt}/jobs", "jobs")
    commit = api.get("/git/commits/" + args.source)
    local_branch = production["source_ref"].removeprefix("refs/heads/") if is_local and "pr" in production else "main"
    decision = qualify_candidate(repo, run, jobs, commit, args.source, args.profile, attempt,
                                 local_branch=local_branch)
    artifacts = api.all_items(f"/actions/runs/{run_id}/artifacts", "artifacts")
    selected = select_artifacts(run, artifacts, args.source, args.profile)
    if is_local:
        _require(decision["tree"] == plan["tree"], "film-local verifier used a different checkout tree")
        records = [verify_local_archive(repo, run_id, selected[0], pins, api.open, template, expires,
                                        candidate=candidate)]
        _require(verify_local_freshness(api, repo, args.source, production) == candidate,
                 "film-local candidate changed during final receipt")
    else:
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
    if is_local:
        receipt["film_local"] = {"plan": plan["id"], **production, "operator_launch": LOCAL_LAUNCH_HOLD}
        if candidate is not None:
            receipt["film_local"]["candidate"] = candidate
        local_summary(Path("film-local-summary.md"), receipt)
    _write_receipt(args.output, receipt)
    if not is_local and os.environ.get("GITHUB_STEP_SUMMARY"):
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
