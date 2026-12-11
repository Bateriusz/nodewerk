"""Independent static output, provider response and archive fixtures for NW-54."""
from copy import deepcopy
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

import pytest

from tools.ci import portable_partition
from tools.ci import windows_producer_binding_fixture as binding
from tools.ci import windows_production_review as stock


ROOT = Path(__file__).resolve().parents[1]
RUN = {"run": "1234", "attempt": "2"}


def zip_fixture(scope, check, *, bad_report=None, bad_manifest=None, extra=None):
    report = {"role": scope["role"], "subjects": scope["subjects"],
              "scope": binding.experiment.digest(scope), "conclusion": "success", "raw_replayed": False}
    if bad_report:
        bad_report(report)
    evidence = portable_partition.canonical(report)
    manifest = {"schema": binding.MANIFEST, "scope": deepcopy(scope), "check_run_id": check,
                "files": {binding.REPORT: binding.digest(evidence)}}
    if bad_manifest:
        bad_manifest(manifest)
    raw_manifest = portable_partition.canonical(manifest)
    archive = BytesIO()
    with ZipFile(archive, "w") as zipfile:
        zipfile.writestr(binding.INDEX, raw_manifest)
        zipfile.writestr(binding.REPORT, evidence)
        if extra:
            zipfile.writestr(extra, b"outside")
    return archive.getvalue(), binding.digest(raw_manifest)


def fixture(plan, identity):
    expected = binding.expected_sites(plan, identity, stock.expected_files(ROOT), RUN)
    outputs, artifacts, archives, jobs = {}, {}, {}, []
    for i, (site, scope) in enumerate(expected.items()):
        check, aid = str(700+i), str(800+i)
        archive, manifest = zip_fixture(scope, check)
        upload = {"step": binding.UPLOAD, "emitter_check_run_id": check, "artifact_id": aid,
                  "archive_sha256": binding.digest(archive), "payload_sha256": manifest}
        outputs[site] = {"schema": binding.OUTPUT, "scope": deepcopy(scope),
                         "same_job_check_run_id": check, "upload": upload}
        artifacts[aid] = {"id": int(aid), "name": binding.artifact_name(scope),
                          "expired": False, "size_in_bytes": len(archive),
                          "digest": "sha256:" + upload["archive_sha256"],
                          "workflow_run": {"id": int(RUN["run"]), "repository_id": binding.REPO_ID,
                                           "head_repository_id": binding.REPO_ID, "head_sha": identity["head"]}}
        # By design the check-run IDs and Actions job IDs are different.
        # All display labels are identical and not consumed.
        jobs.append({"id": 900+i, "run_id": int(RUN["run"]), "run_attempt": int(RUN["attempt"]),
                     "check_run_url": f"{binding.API}/check-runs/{check}", "head_sha": identity["head"],
                     "status": "completed", "conclusion": "success", "name": "Same display name"})
        archives[aid] = archive
    return expected, outputs, paginate(jobs), artifacts, archives


def paginate(jobs):
    def url(n):
        return (f"{binding.API}/actions/runs/{RUN['run']}/attempts/{RUN['attempt']}/jobs"
                f"?per_page={binding.PAGE_SIZE}&page={n}")
    stride = binding.PAGE_SIZE
    return [{"url": url(i//stride+1), "next": url(i//stride+2) if i+stride < len(jobs) else None,
             "total_count": len(jobs), "jobs": jobs[i:i+stride]} for i in range(0, len(jobs), stride)]


@pytest.fixture
def planned(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "tools/ci"))
    import product_plan

    plan = product_plan.make("pull_request", ["tools/ci/product_plan.py"], "a"*40, "b"*40, "c"*40)
    identity = {"repository": binding.REPO, "workflow": stock.WORKFLOW,
                "head": "d"*40, "base": plan["base"], "revision": plan["revision"],
                "tree": plan["tree"], "plan": plan["id"], "stock_yaml": stock.STOCK_YAML_BLOB}
    calls = []
    def checkout(value):
        assert value == plan
        calls.append(value)
        return identity
    monkeypatch.setattr(binding.experiment, "checkout_identity", checkout)
    return plan, identity, calls


def test_exact_site_reads_separate_check_run_url_current_attempt_and_closed_archives(planned):
    plan, identity, called = planned
    expected, outputs, pages, artifacts, archives = fixture(plan, identity)
    assert {v for site in ("target-call-0", "target-call-1") for v in expected[site]["subjects"]} == {
        row["id"] for row in plan["targets"]}
    obs = binding.verify(plan, RUN, outputs, pages, artifacts, archives)
    assert called == [plan]
    assert obs["actions_job_ids"] == {site: 900+i for i, site in enumerate(binding.SITES)}
    assert obs["enabled"] is False and "not GitHub provenance" in obs["claim"]


def test_optional_unrelated_jobs_in_later_pages_do_not_replace_bound_sites(planned):
    plan, identity, _ = planned
    _, outputs, pages, artifacts, archives = fixture(plan, identity)
    extra = pages[0]["jobs"][0] | {"id": 999, "check_run_url": binding.API + "/check-runs/9999",
                                  "conclusion": "skipped"}
    pages = paginate([j for p in pages for j in p["jobs"]] + [extra])
    assert binding.verify(plan, RUN, outputs, pages, artifacts, archives)["enabled"] is False


@pytest.mark.parametrize("wrong", [
    "alias-actions-id", "unknown-check-url", "previous-attempt", "late-failure", "unfinished",
    "duplicate-job-later", "duplicate-check-later", "overflow", "missing-page", "empty-page",
    "foreign-page", "incomplete-total", "changed-total", "page-cycle", "missing-pages",
])
def test_authoritative_current_attempt_pagination_and_jobs_are_required(planned, wrong):
    plan, identity, _ = planned
    _, outputs, pages, artifacts, archives = fixture(plan, identity)
    first = pages[0]["jobs"][0]
    if wrong == "alias-actions-id":
        outputs["template-call"]["same_job_check_run_id"] = str(first["id"])
    elif wrong == "unknown-check-url":
        first["check_run_url"] = first["check_run_url"].replace(binding.REPO, "foreign/example")
    elif wrong == "previous-attempt":
        first["run_attempt"] = 1
    elif wrong == "late-failure":
        first["conclusion"] = "failure"
    elif wrong == "unfinished":
        first["status"] = "in_progress"
    elif wrong == "duplicate-job-later":
        pages[-1]["jobs"][0]["id"] = first["id"]
    elif wrong == "duplicate-check-later":
        pages[-1]["jobs"][0]["check_run_url"] = first["check_run_url"]
    elif wrong == "overflow":
        pages += deepcopy(pages)
    elif wrong == "missing-page":
        pages.pop()
    elif wrong == "empty-page":
        pages[-1]["jobs"].clear()
    elif wrong == "foreign-page":
        pages[-1]["url"] = pages[-1]["url"].replace("/attempts/2/", "/attempts/1/")
    elif wrong == "incomplete-total":
        pages[-1]["jobs"].pop()
    elif wrong == "changed-total":
        pages[-1]["total_count"] += 1
    elif wrong == "page-cycle":
        pages[-1]["next"] = pages[0]["url"]
    else:
        pages = []
    with pytest.raises(ValueError):
        binding.verify(plan, RUN, outputs, pages, artifacts, archives)


@pytest.mark.parametrize("wrong", [
    "swapped-whole-sites", "swapped-check-artifact", "swapped-and-relabeled-metadata", "same-run-custody-alias",
    "foreign-inner", "foreign-path", "foreign-sha", "foreign-source", "foreign-attempt",
    "wrong-upload-step", "wrong-upload-emitter", "artifact-expired", "foreign-artifact-run", "extra-artifact",
    "wrong-artifact-digest", "mutated-archive", "missing-archive", "bool-shard",
])
def test_static_output_and_independent_artifact_custody_reject_complete_tuple_swaps(planned, wrong):
    plan, identity, _ = planned
    _, outputs, pages, artifacts, archives = fixture(plan, identity)
    site, peer = "target-call-0", "target-call-1"
    own, other = outputs[site], outputs[peer]
    aid = own["upload"]["artifact_id"]
    if wrong == "swapped-whole-sites":
        outputs[site], outputs[peer] = other, own
    elif wrong in ("swapped-check-artifact", "swapped-and-relabeled-metadata"):
        # Both tuples are otherwise valid, current same-run successful jobs
        # with matching immutable upload metadata and matching bytes.
        for field in ("same_job_check_run_id", "upload"):
            own[field], other[field] = other[field], own[field]
        if wrong == "swapped-and-relabeled-metadata":
            # Even if the API metadata fixture is falsely renamed to the
            # intended scope, the immutable embedded manifest cannot move.
            first, second = own["upload"]["artifact_id"], other["upload"]["artifact_id"]
            artifacts[first]["name"], artifacts[second]["name"] = artifacts[second]["name"], artifacts[first]["name"]
    elif wrong == "same-run-custody-alias":
        own["same_job_check_run_id"] = other["same_job_check_run_id"]
    elif wrong == "foreign-inner":
        own["scope"]["emitter"]["inner_job"] = "other"
    elif wrong == "foreign-path":
        own["scope"]["emitter"]["reusable"]["path"] = ".github/workflows/ci.yml"
    elif wrong == "foreign-sha":
        own["scope"]["emitter"]["reusable"]["sha"] = "1"*40
    elif wrong == "foreign-source":
        own["scope"]["identity"]["tree"] = "1"*40
    elif wrong == "foreign-attempt":
        own["scope"]["run"]["attempt"] = "1"
    elif wrong == "wrong-upload-step":
        own["upload"]["step"] = "upload-diagnostics"
    elif wrong == "wrong-upload-emitter":
        own["upload"]["emitter_check_run_id"] = other["same_job_check_run_id"]
    elif wrong == "artifact-expired":
        artifacts[aid]["expired"] = True
    elif wrong == "foreign-artifact-run":
        artifacts[aid]["workflow_run"]["head_repository_id"] = 99
    elif wrong == "extra-artifact":
        artifacts["888888"] = deepcopy(artifacts[aid])
    elif wrong == "wrong-artifact-digest":
        artifacts[aid]["digest"] = "sha256:" + "1"*64
    elif wrong == "mutated-archive":
        archives[aid] += b"extra after uploaded"
    elif wrong == "bool-shard":
        # Ordinary Python equality would consider False and 0 identical.
        own["scope"]["shard"] = False
    else:
        archives.pop(aid)
    with pytest.raises(ValueError):
        binding.verify(plan, RUN, outputs, pages, artifacts, archives)


@pytest.mark.parametrize("wrong", ["role", "scope", "source", "subjects", "fixture-only-claim", "zip-traversal",
                                  "manifest-producer"])
def test_valid_resealed_bytes_do_not_grant_a_foreign_manifest_or_raw_claim(planned, wrong):
    plan, identity, _ = planned
    expected, outputs, pages, artifacts, archives = fixture(plan, identity)
    site = "readback-call"
    row = outputs[site]
    aid = row["upload"]["artifact_id"]
    def manifest(obj):
        if wrong == "scope":
            obj["scope"]["variant"] = "p3-2x2"
        elif wrong == "source":
            obj["scope"]["identity"]["tree"] = "1"*40
        elif wrong == "manifest-producer":
            obj["check_run_id"] = "700"
    def report(obj):
        if wrong == "role":
            obj["role"] = "template"
        elif wrong == "subjects":
            obj["subjects"] = ["foreign-target"]
        elif wrong == "fixture-only-claim":
            obj["raw_replayed"] = True
    raw, pm = zip_fixture(expected[site], row["same_job_check_run_id"], bad_report=report,
                          bad_manifest=manifest, extra="../unselected" if wrong == "zip-traversal" else None)
    archives[aid] = raw
    row["upload"].update(archive_sha256=binding.digest(raw), payload_sha256=pm)
    artifacts[aid]["digest"] = "sha256:" + binding.digest(raw)
    with pytest.raises(ValueError):
        binding.verify(plan, RUN, outputs, pages, artifacts, archives)


def test_workflow_attempt_is_refused_before_authentication(planned, monkeypatch):
    plan, identity, called = planned
    _, outputs, pages, artifacts, archives = fixture(plan, identity)
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    with pytest.raises(ValueError, match="not a workflow entry"):
        binding.verify(plan, RUN, outputs, pages, artifacts, archives)
    assert not called
