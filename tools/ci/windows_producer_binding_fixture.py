"""Offline NW-54 static producer-link fixture; cannot confer GitHub authority."""
from __future__ import annotations

import argparse
from io import BytesIO
import json
import os
from pathlib import Path
import stat
import sys
from zipfile import BadZipFile, ZipFile

from tools.ci import portable_partition
from tools.ci import windows_experiment as experiment
from tools.ci import windows_production_review as stock

OUTPUT = "nodewerk-windows-static-output-fixture-v1"
MANIFEST = "nodewerk-windows-producer-payload-fixture-v1"
RESULT = "nodewerk-windows-producer-binding-fixture-v1"
REPO = "Bateriusz/nodewerk"
REPO_ID = 1451966100
API = f"https://api.github.com/repos/{REPO}"
PAGE_SIZE = 2                 # Small to exercise pagination in local fixtures.
JOB_LIMIT = 96                # Closed fixture bound, not a deployment budget.
BYTE_LIMIT = 2 * 1024 * 1024   # Fixture bound, not the production artifact limit.
VARIANT = "p2-1x2"
CONFIG = [{"id": VARIANT, "kind": "production-target", "shards": 2, "outer": 1, "ninja": 2}]
SITES = {
    "template-call": ("release-template", "template", 0),
    "target-call-0": ("native-target", "target-shard", 0),
    "target-call-1": ("native-target", "target-shard", 1),
    "readback-call": ("native-readback", "readback-1440p", 0),
}
# Hypothetical reusable workflow identity only. No file at this path is
# introduced, discovered, or treated as executable authority.
INNER_PATH = ".github/workflows/nw54-production-fixture-worker.yml"
UPLOAD = "upload-sealed-role"
REPORT = "fixture-result.json"
INDEX = "manifest.json"


def require(value, problem):
    if not value:
        raise ValueError(problem)


def closed(value, keys):
    return experiment.closed(value, keys)


def same_scope(data, expected):
    return type(data) is dict and portable_partition.canonical(data) == portable_partition.canonical(expected)


def digest(raw):
    return stock.sha_bytes(raw)


def expected_sites(plan, identity, files, run):
    """Construct the fixed local fixture path from the current stock plan."""
    require(closed(run, ("run", "attempt")) and all(
        experiment.matches(experiment.NUMBER, v) for v in run.values()), "invalid observer run/attempt")
    spec = stock.production_fixture_spec(plan, identity, CONFIG, VARIANT, files)
    derived = {}
    for site, (inner, role, shard) in SITES.items():
        if role == "target-shard":
            owner = f"production-target.{shard}"
            subjects = sorted(k.removeprefix("target:") for k, leaf in spec["leaves"].items()
                              if leaf["group"] == "native-target" and leaf["owner"] == owner)
            require(bool(subjects), "target binding refers to an empty unapproved shard")
        else:
            subjects = [role]
        emitter = {"site": site, "inner_job": inner,
                   "caller": {"repo": REPO, "path": stock.WORKFLOW, "sha": identity["revision"]},
                   "reusable": {"repo": REPO, "path": INNER_PATH, "sha": identity["revision"]}}
        derived[site] = {"identity": identity, "run": run, "production_spec": spec["digest"],
                         "variant": VARIANT, "emitter": emitter, "role": role, "shard": shard,
                         "subjects": subjects}
    return derived


def dated_jobs(run, pages):
    """Validate the explicitly observed pagination chain before resolving roles."""
    require(type(pages) is list and 1 <= len(pages) <= JOB_LIMIT, "no complete job pagination")

    def path(number):
        return (f"{API}/actions/runs/{run['run']}/attempts/{run['attempt']}/jobs"
                f"?per_page={PAGE_SIZE}&page={number}")

    count = None
    joined, used_ids, seen_pages = {}, set(), set()
    for n, page in enumerate(pages, 1):
        require(closed(page, ("url", "next", "total_count", "jobs"))
                and type(page["url"]) is str and page["url"] not in seen_pages and page["url"] == path(n),
                "cyclic, foreign or out-of-order jobs page")
        seen_pages.add(page["url"])
        total = page["total_count"]
        require(type(total) is int and len(SITES) <= total <= JOB_LIMIT and (count is None or total == count)
                and type(page["jobs"]) is list and (n-1)*PAGE_SIZE < total,
                "inconsistent complete jobs count")
        count = total
        remaining = total - (n-1)*PAGE_SIZE
        require(len(page["jobs"]) == min(remaining, PAGE_SIZE)
                and page["next"] == (path(n+1) if remaining > PAGE_SIZE else None),
                "incomplete, cyclic or substituted next jobs page")
        for job in page["jobs"]:
            require(type(job) is dict and type(job.get("id")) is int and job["id"] > 0
                    and type(job.get("run_id")) is int and job["run_id"] == int(run["run"])
                    and type(job.get("run_attempt")) is int and job["run_attempt"] == int(run["attempt"])
                    and type(job.get("check_run_url")) is str and job["check_run_url"].startswith(API + "/check-runs/"),
                    "foreign Actions job/current-attempt check-run URL")
            check = job["check_run_url"].removeprefix(API + "/check-runs/")
            require(experiment.matches(experiment.NUMBER, check) and job["id"] not in used_ids
                    and check not in joined, "duplicate or invalid Actions/check-run identity")
            used_ids.add(job["id"])
            joined[check] = job
    require(count == len(joined) and pages[-1]["next"] is None, "incomplete current-attempt pagination")
    return joined


def artifact_name(scope):
    run, site = scope["run"], scope["emitter"]["site"]
    return f"nw54-fixture-{scope['variant']}-{site}-{run['run']}-{run['attempt']}"


def output_links(wanted, outputs, jobs, artifacts):
    """Join separately supplied trusted fixture outputs and API fixtures.

    Output custody is a fixture assumption. Neither these records nor GitHub
    artifact metadata can independently authenticate needs/step provenance.
    """
    require(closed(outputs, wanted) and type(artifacts) is dict, "wrong static output site inventory")
    seen_uploads, seen_checks, bindings = set(), set(), {}
    for site, scope in wanted.items():
        row = outputs[site]
        require(closed(row, ("schema", "scope", "same_job_check_run_id", "upload"))
                and row["schema"] == OUTPUT and same_scope(row["scope"], scope)
                and experiment.matches(experiment.NUMBER, row["same_job_check_run_id"]),
                "foreign, unprovisioned or swapped static emitter output")
        check_id, upload = row["same_job_check_run_id"], row["upload"]
        require(closed(upload, ("step", "emitter_check_run_id", "artifact_id", "archive_sha256", "payload_sha256"))
                and upload["step"] == UPLOAD and upload["emitter_check_run_id"] == check_id and experiment.matches(experiment.NUMBER, upload["artifact_id"])
                and all(experiment.matches(experiment.HASH, upload[k])
                        for k in ("archive_sha256", "payload_sha256")),
                "output did not select the exact immutable upload")
        aid = upload["artifact_id"]
        require(check_id not in seen_checks and aid not in seen_uploads,
                "static sites alias one check-run or immutable upload")
        seen_checks.add(check_id)
        seen_uploads.add(aid)
        job = jobs.get(check_id, {})
        require(job.get("status") == "completed" and job.get("conclusion") == "success"
                and job.get("head_sha") == scope["identity"]["head"],
                "required producer missing, stale, or failed after upload")
        item = artifacts.get(aid, {})
        provider = item.get("workflow_run") if type(item) is dict else None
        require(type(provider) is dict and type(provider.get("id")) is int
                and provider["id"] == int(scope["run"]["run"])
                and all(type(provider.get(k)) is int and provider[k] == REPO_ID
                        for k in ("repository_id", "head_repository_id"))
                and provider.get("head_sha") == scope["identity"]["head"]
                and type(item.get("id")) is int and item["id"] == int(aid)
                and item.get("name") == artifact_name(scope) and item.get("expired") is False
                and item.get("digest") == "sha256:" + upload["archive_sha256"]
                and type(item.get("size_in_bytes")) is int and 0 < item["size_in_bytes"] <= BYTE_LIMIT,
                "foreign, stale or mismatched artifact metadata")
        bindings[site] = (check_id, job["id"], upload)

    require(set(artifacts) == seen_uploads, "fixture contains unselected artifact metadata")
    return bindings


def validate_archive(scope, binding, raw):
    check_id, _, upload = binding
    require(type(raw) is bytes and 0 < len(raw) <= BYTE_LIMIT and digest(raw) == upload["archive_sha256"],
            "archive bytes do not match the immutable upload")
    try:
        with ZipFile(BytesIO(raw)) as archive:
            members = archive.infolist()
            require(len(members) == 2 and {item.filename for item in members} == {INDEX, REPORT}
                    and sum(item.file_size for item in members) <= BYTE_LIMIT and all(
                        not item.is_dir() and stat.S_IFMT(item.external_attr >> 16) in (0, stat.S_IFREG)
                        and not item.flag_bits & 1 for item in members), "unsafe or extra archive member")
            manifest_bytes, evidence_bytes = archive.read(INDEX), archive.read(REPORT)
    except (BadZipFile, NotImplementedError, RuntimeError) as error:
        raise ValueError("invalid immutable fixture ZIP") from error
    require(digest(manifest_bytes) == upload["payload_sha256"], "wrong payload manifest hash")

    def pairs(items):
        row = dict(items)
        require(len(row) == len(items), "duplicate manifest JSON field")
        return row

    manifest = json.loads(manifest_bytes, object_pairs_hook=pairs)
    require(closed(manifest, ("schema", "scope", "check_run_id", "files"))
            and manifest["schema"] == MANIFEST and same_scope(manifest["scope"], scope)
            and manifest["check_run_id"] == check_id and manifest["files"] == {REPORT: digest(evidence_bytes)},
            "foreign manifest scope, producer, or payload inventory")
    report = json.loads(evidence_bytes, object_pairs_hook=pairs)
    require(closed(report, ("role", "subjects", "scope", "conclusion", "raw_replayed"))
            and report == {"role": scope["role"], "subjects": scope["subjects"],
                           "scope": experiment.digest(scope), "conclusion": "success", "raw_replayed": False}
            and report["raw_replayed"] is False,
            "missing exact selected fixture outcome; no raw/physical claim permitted")


def verify(plan, run, outputs, pages, artifacts, archives):
    """Public exact local entry never accepts a producer spec from the caller."""
    require(os.environ.get("GITHUB_ACTIONS") != "true", "offline producer binding is not a workflow entry")
    identity = experiment.checkout_identity(plan)
    root = Path(__file__).resolve().parents[2]
    wanted = expected_sites(plan, identity, stock.expected_files(root), run)
    jobs = dated_jobs(run, pages)
    bindings = output_links(wanted, outputs, jobs, artifacts)
    require(closed(archives, artifacts), "missing or extra fixture archive")
    for site, (_, _, upload) in bindings.items():
        validate_archive(wanted[site], bindings[site], archives[upload["artifact_id"]])
    return {"schema": RESULT, "enabled": False, "sites": list(wanted),
            "actions_job_ids": {site: bound[1] for site, bound in bindings.items()},
            "claim": "offline fixture consistency only; not GitHub provenance, raw replay or qualification"}


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__)
    for key in ("run", "outputs", "pages", "artifacts", "archive-directory"):
        cli.add_argument(f"--{key}", type=Path, required=True)
    args = cli.parse_args(argv)
    require(os.environ.get("GITHUB_ACTIONS") != "true", "offline producer binding is not a workflow entry")
    raw = os.environ["PLAN"]
    require(len(raw) <= 512*1024, "oversized stock plan")

    def unique(fields):
        value = dict(fields)
        require(len(value) == len(fields), "duplicate stock plan field")
        return value

    plan = json.loads(raw, object_pairs_hook=unique)
    run, outputs, pages, artifacts = (experiment.read(getattr(args, key))
                                      for key in ("run", "outputs", "pages", "artifacts"))
    folder = args.archive_directory
    require(folder.is_absolute() and folder.resolve() == folder and folder.is_dir(),
            "archive fixtures must be a local plain directory")
    archives = {}
    for item in folder.iterdir():
        aid = item.stem
        require(item.suffix == ".zip" and experiment.matches(experiment.NUMBER, aid)
                and item.is_file() and item.resolve() == item and aid not in archives
                and len(archives) < len(SITES), "unexpected archive fixture path")
        with item.open("rb") as stream:
            archives[aid] = stream.read(BYTE_LIMIT+1)
    print(portable_partition.canonical(verify(plan, run, outputs, pages, artifacts, archives)).decode("ascii"))


if __name__ == "__main__":
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        main()
    except (ValueError, KeyError, OSError) as failure:
        raise SystemExit("NW-54 producer binding fixture refused: " + str(failure))
