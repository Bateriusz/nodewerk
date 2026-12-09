"""Portable real verifier tests; the Actions responses and archives are synthetic."""
from copy import deepcopy
from dataclasses import replace
from io import BytesIO
import json
from pathlib import Path
import stat
import struct
import sys
from urllib.error import HTTPError
import warnings
import zipfile

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools" / "ci"))
import nw01_build_checks_delivery as delivery  # noqa: E402


PIN = (ROOT / delivery.PIN).read_bytes()
IDENTITIES = (ROOT / delivery.IDENTITIES).read_bytes()
COLLECTION_ID, HEAD_COLLECTION_ID = 15, 16
RUN, ATTEMPT, ID = 1234, 2, 9876
SOURCE, HEAD, TREE = "1" * 40, "2" * 40, "3" * 40
REPO = "Bateriusz/nodewerk"
WORKFLOW = REPO + "/.github/workflows/ci.yml@refs/pull/169/merge"


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode()


def sha(raw):
    return delivery.digest(raw)


def zipped(items):
    raw = BytesIO()
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", UserWarning)  # intentional duplicate control
        with zipfile.ZipFile(raw, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            for name, data in items:
                archive.writestr(name, data)
    return raw.getvalue()


def seed():
    plan = {"event": "pull_request", "revision": SOURCE, "tree": TREE,
            "groups": {"core": True}, "jobs": {delivery.JOB: True}}
    plan_id = sha(canonical(plan))
    plan["id"] = plan_id
    env = {"GITHUB_ACTIONS": "true", "GITHUB_REPOSITORY": REPO, "GITHUB_WORKFLOW_REF": WORKFLOW,
           "GITHUB_REPOSITORY_ID": str(COLLECTION_ID), "GITHUB_JOB": "ci-verdict",
           "GITHUB_EVENT_NAME": "pull_request", "GITHUB_SHA": SOURCE, "CI_REVISION": SOURCE,
           "GITHUB_RUN_ID": str(RUN), "GITHUB_RUN_ATTEMPT": str(ATTEMPT),
           "NW01_PRODUCER_ATTEMPT": str(ATTEMPT), "NW01_ARTIFACT_ID": str(ID),
           "PLAN": canonical(plan).decode()}
    event = {"repository": {"id": COLLECTION_ID, "full_name": REPO},
             "pull_request": {"head": {"sha": HEAD, "repo": {"id": HEAD_COLLECTION_ID}}}}
    context = {"schema": 1, "role": "BuildChecks", "source": SOURCE, "tree": TREE, "repository": REPO,
               "workflow_ref": WORKFLOW, "job": delivery.JOB, "run": RUN, "attempt": ATTEMPT,
               "plan_id": plan_id, "pin_sha256": sha(PIN), "invocation_id": "4" * 32,
               "dxc_sha256": sha(b"pinned vendor exe synthetic identity"), "dxc_version": "1.8.2407.12"}
    context_hash = sha(b"independently frozen private expectation")
    members = {name: canonical({"portable_model": name}) for name in delivery.MEMBERS}
    members["toolchain-manifest.v1.json"] = PIN
    members["build-checks.json"] = canonical({
        "source_commit": SOURCE, "mode": "BuildChecks", "invocation_context": context,
        "expected_context_sha256": context_hash, "build_checks_passed": True,
        "full_baseline_passed": False, "physical_fixture_execution_verified": False,
    })
    receipt = {"schema": 1, "role": delivery.ROLE, "context": context,
               "expected_context_sha256": context_hash,
               "members": {name: {"size": len(data), "sha256": sha(data)} for name, data in members.items()}}
    return env, event, members, receipt


def seal(env, event, members, receipt, *, inner_items=None, outer_items=None,
         expected_receipt=None, expected_inner=None):
    receipt_data = canonical(receipt)
    inner = zipped(inner_items if inner_items is not None else
                   [*members.items(), ("receipt.json", receipt_data)])
    outer = zipped(outer_items if outer_items is not None else [(delivery.INNER, inner)])
    wanted = env | {"NW01_INNER_SHA256": expected_inner or sha(inner),
                    "NW01_OUTER_SHA256": sha(outer),
                    "NW01_RECEIPT_SHA256": expected_receipt or sha(receipt_data)}
    return delivery.expectation(wanted, event, PIN, IDENTITIES), outer


class FakeService:
    def __init__(self, want, outer):
        self.wanted, self.outer, self.calls = want, outer, []
        self.run = {"id": want.run, "run_attempt": want.attempt, "repository": {
            "id": want.repository_id, "full_name": want.repository},
            "head_repository": {"id": want.head_repository_id}, "head_sha": want.head,
            "path": want.workflow_path, "event": want.event, "status": "in_progress"}
        marker = delivery.producer_marker(want)
        # The documented job-attempt example includes run_id but not run_attempt.
        self.job = {
            "id": 55, "run_id": want.run, "head_sha": want.head,
            "name": "deliver / " + delivery.JOB, "status": "completed", "conclusion": "success",
            "steps": [{"name": name, "status": "completed", "number": number, "conclusion": "success"}
                      for number, name in ((5, delivery.UPLOAD), (6, marker))],
        }
        self.jobs = [self.job]
        self.art = {
            "id": want.artifact, "name": delivery.ARTIFACT, "expired": False,
            "size_in_bytes": len(outer), "digest": "sha256:" + want.outer, "workflow_run": {
                "id": want.run, "repository_id": want.repository_id,
                "head_repository_id": want.head_repository_id, "head_sha": want.head,
            },
        }

    def json(self, path):
        self.calls.append(path)
        prefix = f"/actions/runs/{self.wanted.run}/attempts/{self.wanted.attempt}"
        if path == prefix:
            return self.run
        if path == prefix + "/jobs?per_page=100&page=1":
            return {"jobs": self.jobs, "total_count": len(self.jobs)}
        if path == f"/actions/artifacts/{self.wanted.artifact}":
            return self.art
        pytest.fail(f"Unexpected API path: {path}")

    def archive(self, identifier):
        self.calls.append(("archive", identifier))
        assert identifier == self.wanted.artifact
        return self.outer


def test_valid_verdict_uses_current_attempt_and_exact_artifact_not_tested_merge_as_pr_head():
    want, outer = seal(*seed())
    assert (want.source, want.head, want.tree, want.head_repository_id) == (SOURCE, HEAD, TREE, HEAD_COLLECTION_ID)
    service = FakeService(want, outer)
    delivery.verify(want, service)
    prefix = f"/actions/runs/{RUN}/attempts/{ATTEMPT}"
    assert service.calls == [prefix, prefix + "/jobs?per_page=100&page=1", f"/actions/artifacts/{ID}",
                             ("archive", ID)]


@pytest.mark.parametrize("suffix", ("@refs/pull/169/merge", "@169/merge"))
def test_run_path_admits_only_expected_pull_ref_spellings(suffix):
    want, outer = seal(*seed())
    service = FakeService(want, outer)
    service.run["path"] += suffix
    service.job["run_attempt"] = ATTEMPT  # Explicit exact value is also legal.
    delivery.verify(want, service)


def test_reusable_dispatch_pins_caller_run_and_explicit_reviewed_source_separately():
    env, event, members, receipt = seed()
    caller, picked = "a" * 40, SOURCE
    ref = REPO + "/.github/workflows/artifact-delivery.yml@refs/heads/main"
    env.update(GITHUB_WORKFLOW_REF=ref, GITHUB_EVENT_NAME="workflow_dispatch", GITHUB_SHA=caller)
    event.pop("pull_request")
    event["inputs"] = {"source": picked}
    plan = json.loads(env["PLAN"])
    del plan["id"]
    plan["event"] = "workflow_dispatch"
    plan["id"] = sha(canonical(plan))
    env["PLAN"] = canonical(plan).decode()
    receipt["context"].update(workflow_ref=ref, plan_id=plan["id"])
    body = json.loads(members["build-checks.json"])
    body["invocation_context"] = receipt["context"]
    members["build-checks.json"] = canonical(body)
    receipt["members"]["build-checks.json"] = {
        "size": len(members["build-checks.json"]), "sha256": sha(members["build-checks.json"]),
    }
    want, outer = seal(env, event, members, receipt)
    assert (want.head, want.source) == (caller, picked)
    service = FakeService(want, outer)
    service.run["path"] += "@main"  # Official run-attempt example form.
    delivery.verify(want, service)


@pytest.mark.parametrize(("area", "field", "value"), (
    ("run", "run_attempt", ATTEMPT - 1), ("run", "head_sha", SOURCE),
    ("run", "event", "push"), ("run", "path", ".github/workflows/unrelated.yml"),
    ("run", "path", ".github/workflows/ci.yml@refs/pull/170/merge"),
    ("run", "path", ".github/workflows/ci.yml@170/merge"),
    ("run", "path", ".github/workflows/ci.yml@main"),
    ("run", "path", ".github/workflows/unrelated.yml@refs/pull/169/merge"),
    ("job", "run_attempt", ATTEMPT - 1), ("job", "run_attempt", None),
    ("job", "run_attempt", str(ATTEMPT)), ("job", "run_id", RUN + 1), ("job", "head_sha", SOURCE),
    ("job", "status", "in_progress"), ("job", "conclusion", "failure"),
    ("upload", "conclusion", "skipped"), ("ready", "number", 2),
    ("ready", "name", "Ready nw01-build-checks stale observation"),
    ("art", "name", "nw01-other"), ("art", "expired", True), ("art", "id", ID + 1),
    ("art", "digest", "sha256:" + "f" * 64), ("art", "size_in_bytes", delivery.MAX_OUTER + 1),
    ("art-run", "head_repository_id", COLLECTION_ID), ("art-run", "head_sha", SOURCE),
))
def test_verdict_refuses_foreign_or_failed_actions_metadata_before_archive(area, field, value):
    want, outer = seal(*seed())
    service = FakeService(want, outer)
    records = {"run": service.run, "job": service.job, "art": service.art,
               "upload": service.job["steps"][0], "ready": service.job["steps"][1],
               "art-run": service.art["workflow_run"]}
    records[area][field] = value
    with pytest.raises(delivery.Refused):
        delivery.verify(want, service)
    assert all(not isinstance(call, tuple) for call in service.calls)


def test_duplicate_job_identity_is_not_an_authoritative_producer():
    want, outer = seal(*seed())
    service = FakeService(want, outer)
    service.jobs.append(deepcopy(service.job))
    with pytest.raises(delivery.Refused, match="duplicate"):
        delivery.verify(want, service)


@pytest.mark.parametrize("defect", ("raw-outer", "inner-digest", "extra-outer", "wrong-outer-name",
                                     "duplicate-outer", "extra-inner", "missing-inner", "tampered-member",
                                     "receipt", "foreign-pin", "foreign-tree", "foreign-dxc", "full", "physical"))
def test_strict_two_archive_and_immutable_receipt_defects(defect):
    env, event, members, receipt = seed()
    kwargs = {}
    if defect == "inner-digest":
        kwargs["expected_inner"] = "a" * 64
    elif defect == "extra-outer":
        kwargs["outer_items"] = [(delivery.INNER, b"x"), ("foreign.txt", b"y")]
    elif defect == "wrong-outer-name":
        kwargs["outer_items"] = [("not-" + delivery.INNER, b"x")]
    elif defect == "duplicate-outer":
        kwargs["outer_items"] = [(delivery.INNER, b"x"), (delivery.INNER, b"y")]
    elif defect == "extra-inner":
        members["unexpected.json"] = b"{}"
    elif defect == "missing-inner":
        members.pop("measurements/failure-recovery.json")
    elif defect == "tampered-member":
        members["measurements/failure-recovery.json"] += b" "
    elif defect == "receipt":
        kwargs["expected_receipt"] = sha(b"independent original receipt")
    elif defect == "foreign-pin":
        receipt["context"]["pin_sha256"] = "f" * 64
    elif defect == "foreign-tree":
        receipt["context"]["tree"] = "f" * 40
    elif defect == "foreign-dxc":
        receipt["context"]["dxc_version"] = "1.8.2407.11"
    elif defect in ("full", "physical"):
        body = json.loads(members["build-checks.json"])
        body["full_baseline_passed" if defect == "full" else "physical_fixture_execution_verified"] = True
        summary = canonical(body)
        members["build-checks.json"] = summary
        receipt["members"]["build-checks.json"] = {"size": len(summary), "sha256": sha(summary)}
    want, outer = seal(env, event, members, receipt, **kwargs)
    service = FakeService(want, outer)
    if defect == "raw-outer":
        service.outer = bytes([outer[0] ^ 1]) + outer[1:]
    with pytest.raises(delivery.Refused):
        delivery.verify(want, service)


@pytest.mark.parametrize("kind", ("symlink", "prefix", "trailer", "size"))
def test_zip_refuses_alias_polyglot_and_expansion(kind):
    name = delivery.INNER
    if kind == "symlink":
        info = zipfile.ZipInfo(name)
        info.create_system = 3
        info.external_attr = (stat.S_IFLNK | 0o777) << 16
        outer = zipped([(info, b"elsewhere")])
    else:
        outer = zipped([(name, b"x" * 128)])
    if kind == "prefix":
        outer = b"prefixed" + outer
    if kind == "trailer":
        outer += b"trailer"
    with pytest.raises(delivery.Refused):
        delivery.archive_members(outer, {name}, 65536, 64 if kind == "size" else 1024, 1024)


def test_outer_streaming_data_descriptor_is_admitted_but_unlisted_bytes_are_not():
    class Stream(BytesIO):
        def seek(self, *args):
            raise OSError("streamed Actions archive")

    stream = Stream()
    with zipfile.ZipFile(stream, "w", compression=zipfile.ZIP_STORED) as archive:
        archive.writestr(delivery.INNER, b"the exact inner archive")
    outer = stream.getvalue()
    assert b"PK\x07\x08" in outer
    assert delivery.archive_members(outer, {delivery.INNER}, 65536, 1024, 1024) == {
        delivery.INNER: b"the exact inner archive",
    }
    central, = struct.unpack_from("<I", outer, len(outer) - 6)
    gap = b"unexpected bytes before the central directory"
    altered = bytearray(outer[:central] + gap + outer[central:])
    struct.pack_into("<I", altered, len(altered) - 6, central + len(gap))
    with pytest.raises(delivery.Refused):
        delivery.archive_members(altered, {delivery.INNER}, 65536, 1024, 1024)


@pytest.mark.parametrize("kind", ("https-storage", "foreign-host", "http", "userinfo"))
def test_no_github_authorization_is_sent_to_signed_storage(kind):
    token = "mock_credential"
    secret = "mock-signed-query"
    location = {
        "https-storage": "https://results.blob.core.windows.net/artifact?",
        "foreign-host": "https://elsewhere.invalid/artifact?",
        "http": "http://results.blob.core.windows.net/artifact?",
        "userinfo": "https://name@results.blob.core.windows.net/artifact?",
    }[kind] + "sig=" + secret
    requests = []

    class Opener:
        def open(self, request, timeout):
            requests.append(request)
            assert 0 < timeout <= 15
            if len(requests) == 1:
                assert request.full_url == delivery.API + f"/repos/{REPO}/actions/artifacts/{ID}/zip"
                assert request.get_header("Authorization") == "Bearer " + token
                raise HTTPError(request.full_url, 302, "moved", {"Location": location}, BytesIO())
            assert request.full_url == location
            assert not any(key.lower() in {"authorization", "cookie"} for key, _ in request.header_items())
            return BytesIO(b"synthetic outer bytes are not verified here")

    service = delivery.Service(REPO, token, opener=Opener())
    if kind == "https-storage":
        assert service.archive(ID).startswith(b"synthetic")
        assert len(requests) == 2
    else:
        with pytest.raises(delivery.Refused) as exc:
            service.archive(ID)
        assert token not in str(exc.value) and secret not in str(exc.value)
        assert len(requests) == 1


def test_archive_transfer_bound_applies_even_before_zip_parsing(monkeypatch):
    class Opener:
        def open(self, _request, timeout):
            return BytesIO(b"x" * 129)

    monkeypatch.setattr(delivery, "MAX_OUTER", 128)
    service = delivery.Service(REPO, "mock_credential", opener=Opener())
    with pytest.raises(delivery.Refused, match="oversized"):
        service.archive(ID)


def test_producer_output_from_previous_attempt_refused_even_if_all_digests_match():
    env, event, _, _ = seed()
    env.update(NW01_PRODUCER_ATTEMPT=str(ATTEMPT - 1), NW01_OUTER_SHA256="a" * 64,
               NW01_INNER_SHA256="b" * 64, NW01_RECEIPT_SHA256="c" * 64)
    with pytest.raises(delivery.Refused, match="earlier-attempt"):
        delivery.expectation(env, event, PIN, IDENTITIES)
