"""NW-57 main Actions artifact delivery and verifier regressions.

All HTTP/service objects in these tests are synthetic. They cannot qualify
the actual hosted main producer, independent Actions transfer, or physical GPU.
"""
from copy import deepcopy
import json
from pathlib import Path
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tools/ci"), str(ROOT / "tools")]
import studio_release as r

SOURCE = "a" * 40
TREE = "b" * 40
OLD = "c" * 40
ZIP = b"synthetic archive bytes for verifier policy only"


def identity(source=SOURCE):
    return {"role": "studio-main", "event": "push", "repository": r.SOURCE_REPO,
            "source_sha": source, "head_sha": source, "tree": TREE,
            "source_ref": "refs/heads/main", "pr_number": 0,
            "run_id": "123", "run_attempt": "2"}


def receipt(source=SOURCE, raw=ZIP):
    ident = identity(source)
    return {"schema": 1, "role": r.VERIFIED_ROLE, "identity": ident,
            "archive": r.asset_name(ident, r.digest(raw)), "archive_sha256": r.digest(raw),
            "archive_bytes": len(raw), "manifest_sha256": "1" * 64,
            "producer_artifact": {"id": 42, "sha256": "2" * 64, "receipt_sha256": "3" * 64},
            "verification": {"source_members": 10, "upstream_members": 20,
                             "pe_images": 3, "pe_import_edges": 4,
                             "upstream_reacquired": True, "executed_archive_code": False,
                             "physical_gpu_preview": False}}


def test_main_studio_roles_never_reinterpret_candidate():
    ident = identity()
    assert r.runtime.validate_identity(ident, r.runtime.MAIN_ROLE) == ident
    with pytest.raises(ValueError):
        r.runtime.validate_identity(ident, r.runtime.ROLE)
    candidate = {**ident, "role": "focused-tests", "event": "workflow_dispatch",
                 "pr_number": 241, "source_ref": "refs/heads/candidate"}
    assert r.runtime.validate_identity(candidate, r.runtime.ROLE) == candidate
    with pytest.raises(ValueError):
        r.runtime.validate_identity(candidate, r.runtime.MAIN_ROLE)
    with pytest.raises(ValueError):
        r.asset_name(candidate, "2" * 64)


def test_main_identity_replays_event_and_checkout(tmp_path, monkeypatch):
    event = tmp_path / "event.json"
    payload = {"after": SOURCE, "ref": "refs/heads/main", "deleted": False,
               "repository": {"full_name": r.SOURCE_REPO}}
    env = {"GITHUB_EVENT_NAME": "push", "GITHUB_REPOSITORY": r.SOURCE_REPO,
           "GITHUB_SHA": SOURCE, "GITHUB_REF": "refs/heads/main", "GITHUB_RUN_ID": "123",
           "GITHUB_RUN_ATTEMPT": "2", "GITHUB_EVENT_PATH": str(event)}
    def git(argv, **kwargs):
        if argv[-1] == "HEAD^{tree}":
            return TREE + "\n"
        if argv[-1] == "HEAD":
            return SOURCE + "\n"
        assert argv[1] == "status"
        return b""
    monkeypatch.setattr(r.delivery.subprocess, "check_output", git)
    event.write_bytes(r.canonical(payload))
    assert r.delivery.main_identity(tmp_path, env) == identity()
    for key, value in (("after", OLD), ("ref", "refs/heads/topic"), ("deleted", True)):
        event.write_bytes(r.canonical({**payload, key: value}))
        with pytest.raises(ValueError, match="event differs"):
            r.delivery.main_identity(tmp_path, env)
    event.write_bytes(r.canonical(payload))
    with pytest.raises(ValueError):
        r.delivery.main_identity(tmp_path, {**env, "GITHUB_EVENT_NAME": "workflow_dispatch"})


def test_verified_receipt_binds_archive_bytes_and_main_role(tmp_path):
    value = receipt()
    (tmp_path / value["archive"]).write_bytes(ZIP)
    (tmp_path / r.CHECKSUM).write_bytes((value["archive_sha256"] + "  " + value["archive"] + "\n").encode())
    (tmp_path / r.VERIFIED_RECEIPT).write_bytes(r.canonical(value))
    assert r.verify_receipt(value, identity(), tmp_path) == value
    for changes in ({"role": r.runtime.ROLE}, {"identity": identity(OLD)}, {"archive": "../other.zip"},
                    {"verification": {**value["verification"], "physical_gpu_preview": True}},
                    {"verification": {**value["verification"], "upstream_reacquired": False}}):
        with pytest.raises(ValueError):
            r.verify_receipt({**value, **changes}, identity(), tmp_path)
    (tmp_path / value["archive"]).write_bytes(ZIP + b"bad")
    with pytest.raises(ValueError, match="bytes differ"):
        r.verify_receipt(value, identity(), tmp_path)


class TransferAPI:
    def __init__(self):
        self.raw = b"synthetic Actions transport ZIP"
        self.run = {"id": 123, "run_attempt": 2, "head_sha": SOURCE, "head_branch": "main",
                    "event": "push", "path": ".github/workflows/production.yml",
                    "run_started_at": "2026-01-02T03:04:00Z",
                    "repository": {"full_name": r.SOURCE_REPO, "id": 993},
                    "head_repository": {"full_name": r.SOURCE_REPO, "id": 993}}
        self.jobs = {"total_count": 1, "jobs": [
            {"id": 1, "name": "studio-build", "conclusion": "success", "status": "completed",
             "run_id": 123, "head_sha": SOURCE, "run_attempt": 2,
             "started_at": "2026-01-02T03:04:10Z", "completed_at": "2026-01-02T03:05:00Z",
             "steps": [{"name": "Transfer the main Studio package for independent verification",
                        "number": 8, "status": "completed", "conclusion": "success",
                        "started_at": "2026-01-01T22:04:44.000-05:00",
                        "completed_at": "2026-01-02T03:04:48Z"}]}]}
        self.artifact = {"id": 42, "name": "studio-build-" + SOURCE + "-123-2", "expired": False,
                         "digest": "sha256:" + r.digest(self.raw), "size_in_bytes": len(self.raw),
                         "created_at": "2026-01-02T03:04:46Z",
                         "workflow_run": {"id": 123, "head_sha": SOURCE, "head_branch": "main",
                                          "repository_id": 993, "head_repository_id": 993}}
        self.downloaded = False

    def json(self, path, **kwargs):
        if path.endswith("/runs/123/attempts/2"):
            return self.run
        if "/attempts/2/jobs?" in path:
            return self.jobs
        if path.endswith("/artifacts/42"):
            return self.artifact
        raise AssertionError(path)

    def request(self, url, **kwargs):
        assert url.endswith("/artifacts/42/zip")
        assert kwargs["limit"] == self.artifact["size_in_bytes"]
        self.downloaded = True
        return self.raw


@pytest.mark.parametrize("target,key,value", [
    ("run", "run_attempt", 1), ("run", "event", "workflow_dispatch"),
    ("run", "head_sha", OLD), ("run", "head_branch", "topic"),
    ("run", "path", ".github/workflows/other.yml"),
    ("job", "conclusion", "failure"), ("job", "run_attempt", 1),
    ("artifact", "expired", True), ("artifact", "name", "candidate-pr-241"),
    ("artifact", "digest", "sha256:" + "0" * 64),
])
def test_artifact_transfer_rejects_foreign_run_attempt_role_or_digest(target, key, value):
    api = TransferAPI()
    row = api.jobs["jobs"][0] if target == "job" else getattr(api, target)
    row[key] = value
    with pytest.raises(ValueError):
        r.run_artifact(api, identity(), 42, r.digest(api.raw), stage="build")
    assert not api.downloaded


def test_artifact_transfer_requires_real_upload_and_exact_attempt_chronology():
    for mutation in ("wrong-step", "missing-step", "duplicate-step", "failed-step", "before-step",
                     "after-step", "before-attempt", "wrong-repository-id", "changed-size", "missing-job"):
        api = TransferAPI()
        job = api.jobs["jobs"][0]
        step = job["steps"][0]
        if mutation == "wrong-step":
            step["name"] = "Pretend upload"
        elif mutation == "missing-step":
            job["steps"] = []
        elif mutation == "duplicate-step":
            job["steps"].append({**step, "number": 10})
        elif mutation == "failed-step":
            step["conclusion"] = "failure"
        elif mutation == "before-step":
            api.artifact["created_at"] = "2026-01-02T03:04:43Z"
        elif mutation == "after-step":
            api.artifact["created_at"] = "2026-01-02T03:04:49Z"
        elif mutation == "before-attempt":
            api.run["run_started_at"] = "2026-01-02T03:04:20Z"
        elif mutation == "wrong-repository-id":
            api.artifact["workflow_run"]["head_repository_id"] += 1
        elif mutation == "changed-size":
            api.artifact["size_in_bytes"] = (512 << 20) + 1
        elif mutation == "missing-job":
            api.jobs["total_count"] += 1
        with pytest.raises(ValueError):
            r.run_artifact(api, identity(), 42, r.digest(api.raw), stage="build")
        assert not api.downloaded


def test_artifact_transfer_checks_actual_downloaded_bytes():
    api = TransferAPI()
    expected = r.digest(api.raw)
    assert r.run_artifact(api, identity(), 42, expected, stage="build") == api.raw
    api.raw = b"x" * len(api.raw)
    with pytest.raises(ValueError, match="byte count/digest"):
        r.run_artifact(api, identity(), 42, expected, stage="build")


def test_independent_external_verifier_rejects_resealed_upstream_or_extra_bytes(tmp_path):
    install = tmp_path / "install"
    upstream = tmp_path / "upstream"
    install.mkdir()
    upstream.mkdir()
    acquisition = {"python": {"sha256": r.runtime.PYTHON_SHA256},
                   "dxc": {"sha256": r.runtime.DXC_SHA256}}
    name = "python/python312.dll"
    raw = b"synthetic pinned upstream payload"
    (upstream / "python").mkdir()
    (upstream / name).write_bytes(raw)
    files = {name: {"size": len(raw), "sha256": r.digest(raw),
                    "origin": {"kind": "python", "asset": r.delivery.PYTHON_ASSET, "member": name}}}
    for path in (r.runtime.HELPER, r.runtime.HOST):
        files[path] = {"origin": {"kind": "native", "source": SOURCE}, "sha256": "9" * 64}
    for path, data in {"README.txt": r.delivery.readme(identity()).encode("ascii"),
                       "Launch Nodewerk Studio.cmd": r.delivery.LAUNCHER.encode("ascii")}.items():
        (install / path).write_bytes(data)
        files[path] = {"origin": {"kind": "launcher"}}
    sources = {"tools/module.py": "8" * 40}
    files["tools/module.py"] = {"origin": {"kind": "source", "blob": "8" * 40}}
    manifest = {"identity": identity(), "python": acquisition["python"], "dxc": acquisition["dxc"],
                "files": files, "build": {"app_local_redist": {}, "profile": "release",
                    "configuration": "MinSizeRel", "authoring_runtime": True, "dlss": False,
                    "helper": {"sha256": "9" * 64, "golden_vectors": True},
                    "toolchain": {"msvc": "14.44.35207", "sdk": "10.0.26100.0\\"}}}
    r.verify_external(install, manifest, sources, upstream, acquisition)
    bad = deepcopy(manifest)
    bad["files"][name]["sha256"] = r.digest(b"resealed")
    with pytest.raises(ValueError, match="upstream Studio bytes differ"):
        r.verify_external(install, bad, sources, upstream, acquisition)
    bad = deepcopy(manifest)
    bad["files"]["extra.dll"] = {"origin": {"kind": "native"}}
    with pytest.raises(ValueError, match="unclassified"):
        r.verify_external(install, bad, sources, upstream, acquisition)

def test_main_fresh_rejects_stale_tree_or_unmerged_source():
    class API:
        main = {"sha": SOURCE, "commit": {"tree": {"sha": TREE}}}
        prs = [{"merged_at": "observed", "merge_commit_sha": SOURCE,
                "base": {"ref": "main", "repo": {"full_name": r.SOURCE_REPO}}}]

        def json(self, path):
            return self.main if path.endswith("/commits/main") else self.prs

    api = API()
    r.main_fresh(api, identity())
    api.main = {**api.main, "sha": OLD}
    with pytest.raises(ValueError, match="no longer exact main"):
        r.main_fresh(api, identity())
    api.main = {"sha": SOURCE, "commit": {"tree": {"sha": TREE}}}
    api.prs = []
    with pytest.raises(ValueError, match="no associated merged PR"):
        r.main_fresh(api, identity())


def test_studio_verifier_api_has_no_mutation_or_foreign_repository_route():
    api = r.GitHub("read-only")
    with pytest.raises(ValueError, match="foreign GitHub endpoint"):
        api.request("https://uploads.github.com/repos/other/repo/releases/1/assets")
    with pytest.raises(ValueError, match="unexpected GitHub API path"):
        api.json("/repos/other/repo/actions/runs/123")
    with pytest.raises(TypeError):
        api.request("https://api.github.com/repos/" + r.SOURCE_REPO, method="POST")


def test_candidate_stream_verifies_service_sized_original_before_any_use(tmp_path):
    import io
    import time
    from production_transfer import stream_zip

    payload = b"bounded original ZIP bytes"
    checksum = r.digest(payload)
    def receive(name, data, size, wanted):
        return stream_zip(lambda path: io.BytesIO(data) if path == "/actions/artifacts/42/zip" else pytest.fail(path),
                          42, size, wanted, tmp_path / name, time.monotonic() + 10)
    receive("good.zip", payload, len(payload), checksum)
    assert (tmp_path / "good.zip").read_bytes() == payload
    for name, data, size in (("too-long.zip", payload + b"x", len(payload)),
                             ("short.zip", payload[:-1], len(payload)),
                             ("changed.zip", b"x" * len(payload), len(payload))):
        with pytest.raises(ValueError, match="ZIP"):
            receive(name, data, size, checksum)
