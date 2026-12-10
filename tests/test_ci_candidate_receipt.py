"""Candidate delivery authenticates API evidence, never archive-owned status."""
from __future__ import annotations

from copy import deepcopy
import hashlib
import io
import json
from pathlib import Path
import sys
from urllib.request import Request

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools" / "ci"))
import candidate_receipt as receipt

REPO = "Bateriusz/nodewerk"
SOURCE = "a" * 40
TREE = "b" * 40
RUN = 24680
ATTEMPT = 2
PAYLOAD = b"An opaque archive: its members are neither trusted nor extracted."


@pytest.fixture
def evidence():
    run = {"id": RUN, "path": ".github/workflows/rtx-artifacts.yml",
           "event": "workflow_dispatch", "head_sha": SOURCE, "head_branch": "candidate-work",
           "repository": {"full_name": REPO}, "head_repository": {"full_name": REPO},
           "run_attempt": ATTEMPT, "run_started_at": "2026-12-10T12:00:00Z",
           "status": "in_progress", "conclusion": None}
    jobs = [{"id": 1234, "run_id": RUN, "run_attempt": ATTEMPT,
             "name": "candidate / ci-verdict", "status": "completed", "conclusion": "success",
             "steps": [{"name": f"Qualified {SOURCE} tree {TREE}",
                        "status": "completed", "conclusion": "success"}]},
            {"id": 1235, "run_id": RUN, "run_attempt": ATTEMPT,
             "name": "candidate-receipt", "status": "in_progress", "conclusion": None}]
    commit = {"sha": SOURCE, "tree": {"sha": TREE}}
    return run, jobs, commit


def qualify(evidence, profile="gpu", source=SOURCE, attempt=ATTEMPT):
    run, jobs, commit = evidence
    return receipt.qualify_candidate(REPO, run, jobs, commit, source, profile, attempt)


def artifacts(profile="gpu"):
    return [{"id": 800 + index, "name": name, "expired": False,
             "created_at": "2026-12-10T12:01:00Z",
             "workflow_run": {"id": RUN, "head_sha": SOURCE},
             "digest": "sha256:" + hashlib.sha256(PAYLOAD).hexdigest()}
            for index, name in enumerate(receipt.names(profile, SOURCE))]


def test_current_verifier_qualifies_while_final_receipt_run_is_in_progress(evidence):
    decision = qualify(evidence)
    assert decision == {
        "tree": TREE, "workflow_path": ".github/workflows/rtx-artifacts.yml",
        "verifier_job_id": 1234, "verifier_job_status": "completed",
        "verifier_job_conclusion": "success", "verifier_step": f"Qualified {SOURCE} tree {TREE}"}


@pytest.mark.parametrize("caller,profile", [
    ("qualification-artifacts.yml", "production"),
    ("qualification-artifacts.yml", "film-small"),
    ("qualification-artifacts.yml", "film-inspection"),
    ("qualification-artifacts.yml", "audio"),
    ("qualification-artifacts.yml", "examples"),
    ("rtx-artifacts.yml", "gpu"),
    ("rtx-artifacts.yml", "compact"),
    ("rtx-artifacts.yml", "work-graphs"),
    ("rtx-artifacts.yml", "film-native"),
])
def test_profile_is_owned_by_its_explicit_wrapper(evidence, caller, profile):
    evidence[0]["path"] = ".github/workflows/" + caller
    assert qualify(evidence, profile)["tree"] == TREE


@pytest.mark.parametrize("caller,profile", [
    ("ci.yml", "gpu"), ("artifact-delivery.yml", "gpu"),
    ("pr-build.yml", "production"), ("qualification-artifacts.yml", "gpu"),
    ("rtx-artifacts.yml", "production"), ("qualification-artifacts.yml", "clean-system"),
])
def test_other_workflow_or_profile_cannot_issue_candidate_receipt(evidence, caller, profile):
    evidence[0]["path"] = ".github/workflows/" + caller
    with pytest.raises(ValueError, match="caller workflow"):
        qualify(evidence, profile)


@pytest.mark.parametrize("field,value", [
    ("event", "pull_request"), ("head_sha", "c" * 40),
    ("repository", {"full_name": "other/nodewerk"}),
    ("head_repository", {"full_name": "fork/nodewerk"}),
    ("head_repository", None), ("run_attempt", 1), ("run_attempt", "2"),
])
def test_foreign_or_stale_run_cannot_qualify(evidence, field, value):
    evidence[0][field] = value
    with pytest.raises(ValueError):
        qualify(evidence)


@pytest.mark.parametrize("commit", [
    {"sha": "c" * 40, "tree": {"sha": TREE}},
    {"sha": SOURCE, "tree": {"sha": "invalid"}}, {"sha": SOURCE, "tree": None},
])
def test_commit_object_must_authenticate_source_and_tree(evidence, commit):
    with pytest.raises(ValueError, match="commit or tree"):
        qualify((evidence[0], evidence[1], commit))


@pytest.mark.parametrize("source,attempt", [("main", ATTEMPT), ("a" * 39, ATTEMPT),
                                           (SOURCE, 1), (SOURCE, True), (SOURCE, 0)])
def test_exact_source_and_current_numeric_attempt_required(evidence, source, attempt):
    with pytest.raises(ValueError):
        qualify(evidence, source=source, attempt=attempt)


@pytest.mark.parametrize("field,value", [("run_id", RUN + 1), ("run_attempt", 1), ("run_attempt", "2")])
def test_even_nonverifier_job_must_belong_to_current_attempt(evidence, field, value):
    evidence[1][1][field] = value
    with pytest.raises(ValueError, match="foreign or stale job attempt"):
        qualify(evidence)


@pytest.mark.parametrize("alteration", ["missing", "duplicate", "wrong_prefix", "unprefixed"])
def test_exactly_one_candidate_verifier_required(evidence, alteration):
    jobs = evidence[1]
    if alteration == "missing":
        jobs.pop(0)
    elif alteration == "duplicate":
        jobs.append(deepcopy(jobs[0]))
    elif alteration == "wrong_prefix":
        jobs[0]["name"] = "other / ci-verdict"
    else:
        jobs[0]["name"] = "ci-verdict"
    with pytest.raises(ValueError, match="verifier"):
        qualify(evidence)


@pytest.mark.parametrize("status,conclusion", [
    ("completed", "failure"), ("completed", "cancelled"), ("completed", "skipped"),
    ("in_progress", None), ("queued", "success"),
])
def test_actual_verifier_success_is_required(evidence, status, conclusion):
    evidence[1][0].update(status=status, conclusion=conclusion)
    with pytest.raises(ValueError, match="did not complete successfully"):
        qualify(evidence)


@pytest.mark.parametrize("alteration", ["missing", "duplicate", "other_tree", "other_source", "failed", "skipped"])
def test_successful_marker_binds_both_source_and_tree(evidence, alteration):
    steps = evidence[1][0]["steps"]
    if alteration == "missing":
        steps.clear()
    elif alteration == "duplicate":
        steps.append(deepcopy(steps[0]))
    elif alteration == "other_tree":
        steps[0]["name"] = f"Qualified {SOURCE} tree {'c' * 40}"
    elif alteration == "other_source":
        steps[0]["name"] = f"Qualified {'c' * 40} tree {TREE}"
    else:
        steps[0]["conclusion"] = alteration
    with pytest.raises(ValueError, match="qualification marker"):
        qualify(evidence)


@pytest.mark.parametrize("profile", ["gpu", "compact", "work-graphs", "film-native", "production",
                                     "film-small", "film-inspection", "audio", "examples"])
def test_artifact_closure_reuses_existing_names(evidence, profile):
    selected = receipt.select_artifacts(evidence[0], artifacts(profile), SOURCE, profile)
    assert [item["name"] for item in selected] == receipt.names(profile, SOURCE)


@pytest.mark.parametrize("alteration", ["missing", "duplicate", "expired", "old_attempt", "foreign_run",
                                        "foreign_source", "no_digest", "bad_digest", "duplicate_id"])
def test_missing_or_unproven_profile_member_rejects_complete_receipt(evidence, alteration):
    items = artifacts()
    if alteration == "missing":
        items.pop()
    elif alteration == "duplicate":
        duplicate = deepcopy(items[0])
        duplicate["id"] = 999
        items.append(duplicate)
    elif alteration == "expired":
        items[0]["expired"] = True
    elif alteration == "old_attempt":
        items[0]["created_at"] = "2026-12-10T11:59:59Z"
    elif alteration == "foreign_run":
        items[0]["workflow_run"]["id"] = RUN + 1
    elif alteration == "foreign_source":
        items[0]["workflow_run"]["head_sha"] = "c" * 40
    elif alteration == "no_digest":
        del items[0]["digest"]
    elif alteration == "bad_digest":
        items[0]["digest"] = "sha256:incorrect"
    else:
        items[1]["id"] = items[0]["id"]
    with pytest.raises(ValueError):
        receipt.select_artifacts(evidence[0], items, SOURCE, "gpu")


def test_old_attempt_and_unrelated_outputs_are_not_current_duplicates(evidence):
    items = artifacts()
    old = deepcopy(items[0])
    old.update(id=7, created_at="2026-12-10T11:59:59Z", expired=True)
    selected = receipt.select_artifacts(evidence[0], [old, {"name": "unrelated"}, *items], SOURCE, "gpu")
    assert [item["id"] for item in selected] == [item["id"] for item in items]


def test_current_artifact_timestamps_require_timezone(evidence):
    items = artifacts()
    items[0]["created_at"] = "2026-12-10T12:01:00"
    with pytest.raises(ValueError, match="time zone"):
        receipt.select_artifacts(evidence[0], items, SOURCE, "gpu")


def test_archives_are_streamed_and_receipt_contains_immutable_ids_and_hashes():
    payload = b"x" * (2 * 1024 * 1024 + 19)
    items = artifacts("audio")
    items[0]["digest"] = "sha256:" + hashlib.sha256(payload).hexdigest()
    requests, chunks = [], []

    class BoundedStream(io.BytesIO):
        def read(self, size=-1):
            chunks.append(size)
            assert size == 1024 * 1024
            return super().read(size)

    def open_api(path):
        requests.append(path)
        return BoundedStream(payload)

    result = receipt.verify_archives(REPO, RUN, items, open_api)
    assert requests == ["/actions/artifacts/800/zip"]
    assert len(chunks) == 4
    assert result == [{"name": items[0]["name"], "id": 800,
                       "sha256": hashlib.sha256(payload).hexdigest(), "archive_bytes": len(payload),
                       "url": f"https://github.com/{REPO}/actions/runs/{RUN}/artifacts/800"}]


@pytest.mark.parametrize("payload", [b"tampered archive", b""])
def test_api_digest_must_match_streamed_archive(payload):
    with pytest.raises(ValueError, match="differs from the GitHub digest"):
        receipt.verify_archives(REPO, RUN, artifacts("audio"), lambda path: io.BytesIO(payload))


def install_fake_api(monkeypatch, evidence, items, payload=PAYLOAD):
    calls = []

    class FakeAPI:
        def __init__(self, repo, token):
            assert (repo, token) == (REPO, "read-only-test-token")

        def get(self, path):
            calls.append(path)
            if path == f"/actions/runs/{RUN}":
                return evidence[0]
            assert path == f"/git/commits/{SOURCE}"
            return evidence[2]

        def all_items(self, path, key):
            calls.append(path)
            if key == "jobs":
                assert path == f"/actions/runs/{RUN}/attempts/{ATTEMPT}/jobs"
                return evidence[1]
            assert (path, key) == (f"/actions/runs/{RUN}/artifacts", "artifacts")
            return items

        def open(self, path):
            calls.append(path)
            assert path in {f"/actions/artifacts/{item['id']}/zip" for item in items}
            return io.BytesIO(payload)

    for key, value in {"GITHUB_REPOSITORY": REPO, "GITHUB_RUN_ID": str(RUN),
                       "GITHUB_RUN_ATTEMPT": str(ATTEMPT), "GITHUB_SHA": SOURCE,
                       "GH_TOKEN": "read-only-test-token"}.items():
        monkeypatch.setenv(key, value)
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    monkeypatch.setattr(receipt, "GitHubAPI", FakeAPI)
    return calls


def test_cli_writes_complete_offline_receipt_after_all_archives_verify(monkeypatch, tmp_path, evidence):
    items = artifacts()
    calls = install_fake_api(monkeypatch, evidence, items)
    output = tmp_path / "out" / "candidate-receipt.json"
    summary = tmp_path / "summary.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    assert receipt.main(["--source", SOURCE, "--profile", "gpu", "--output", str(output)]) == 0
    result = json.loads(output.read_text())
    assert result["schema"] == result["role"] == "candidate-artifacts-verified.v1"
    assert (result["source"], result["tree"], result["run"], result["attempt"]) == (SOURCE, TREE, RUN, ATTEMPT)
    assert result["profile"] == "gpu" and result["repository"] == REPO
    assert result["offline_only"] is True and result["integration_approval"] is False
    assert result["physical_execution"] == "not_triggered"
    assert result["verifier"] == {
        "job_id": 1234, "name": "candidate / ci-verdict", "status": "completed",
        "conclusion": "success", "step": f"Qualified {SOURCE} tree {TREE}"}
    assert [item["id"] for item in result["artifacts"]] == [item["id"] for item in items]
    assert len([path for path in calls if path.endswith("/zip")]) == len(items)
    assert "no PR integration approval" in summary.read_text()
    assert not list(output.parent.glob(".candidate-receipt-*"))


@pytest.mark.parametrize("fault", ["failed_verifier", "missing_artifact", "digest_mismatch", "wrong_workflow_sha"])
def test_failure_never_writes_partial_receipt(monkeypatch, tmp_path, evidence, fault):
    items, payload = artifacts(), PAYLOAD
    if fault == "failed_verifier":
        evidence[1][0]["conclusion"] = "failure"
    elif fault == "missing_artifact":
        items.pop()
    elif fault == "digest_mismatch":
        payload = b"tampered archive"
    calls = install_fake_api(monkeypatch, evidence, items, payload)
    if fault == "wrong_workflow_sha":
        monkeypatch.setenv("GITHUB_SHA", "c" * 40)
    output = tmp_path / "candidate-receipt.json"
    with pytest.raises(ValueError):
        receipt.main(["--source", SOURCE, "--profile", "gpu", "--output", str(output)])
    assert not output.exists()
    if fault in ("failed_verifier", "missing_artifact", "wrong_workflow_sha"):
        assert not any(path.endswith("/zip") for path in calls)


def test_existing_receipt_cannot_be_overwritten(tmp_path):
    output = tmp_path / "candidate-receipt.json"
    output.write_text("existing proof")
    with pytest.raises(ValueError, match="already exists"):
        receipt._write_receipt(output, {"replacement": True})
    assert output.read_text() == "existing proof"


def test_all_items_follows_every_page(monkeypatch):
    api = receipt.GitHubAPI(REPO, "token")
    rows = list(range(103))
    requested = []

    def get(path):
        requested.append(path)
        page = int(path.rsplit("=", 1)[1])
        return {"total_count": len(rows), "jobs": rows[(page - 1) * 100:page * 100]}

    monkeypatch.setattr(api, "get", get)
    assert api.all_items("/jobs", "jobs") == rows
    assert requested == ["/jobs?per_page=100&page=1", "/jobs?per_page=100&page=2"]


@pytest.mark.parametrize("pages", [
    [{"total_count": 1, "jobs": []}],
    [{"total_count": 0, "jobs": [1]}],
    [{"total_count": "1", "jobs": [1]}],
    [{"total_count": 3, "jobs": [1]}, {"total_count": 2, "jobs": [2]}],
])
def test_enumeration_is_complete_and_consistent(monkeypatch, pages):
    api = receipt.GitHubAPI(REPO, "token")
    responses = iter(pages)
    monkeypatch.setattr(api, "get", lambda path: next(responses))
    with pytest.raises(ValueError):
        api.all_items("/jobs", "jobs")


def test_archive_redirect_strips_api_credentials_and_rejects_plain_http():
    redirect = receipt.NoCredentialRedirect()
    request = Request("https://api.github.com/repos/Bateriusz/nodewerk/actions/artifacts/800/zip",
                      headers={"Authorization": "Bearer confidential"})
    redirected = redirect.redirect_request(request, None, 302, "Found", {}, "https://storage.example/file.zip")
    assert redirected.get_header("Authorization") is None
    with pytest.raises(ValueError, match="insecure redirect"):
        redirect.redirect_request(request, None, 302, "Found", {}, "http://storage.example/file.zip")
