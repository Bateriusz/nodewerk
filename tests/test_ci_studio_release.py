"""NW-57 main delivery and publisher policy regressions.

All HTTP/service objects in these tests are synthetic. They cannot qualify
the actual GitHub protected-ref service, immutable-release setting, hosted
main producer, or physical GPU.
"""
from copy import deepcopy
import json
from pathlib import Path
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tools/ci"), str(ROOT / "tools")]
import studio_release as r
import studio_publish as p

SOURCE = "a" * 40
TREE = "b" * 40
OLD = "c" * 40
NEXT = "d" * 40
TAG_COMMIT = "e" * 40
INDEX_COMMIT = "f" * 40
ZIP = b"synthetic archive bytes for publisher policy only"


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


def assets_for(value, raw):
    files = p.payloads(value, r.canonical(value), raw)
    return {name: {"id": 100 + i, "name": name, "state": "uploaded",
                   "size": len(data), "digest": "sha256:" + r.digest(data),
                   "browser_download_url": p.expected_url(p.tag_name(value), name)}
            for i, (name, data) in enumerate(files.items())}


def index_for(value, raw, previous=None):
    return p.make_index(previous, value, r.canonical(value), TAG_COMMIT,
                        {"id": 99}, assets_for(value, raw))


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
                    "repository": {"full_name": r.SOURCE_REPO},
                    "head_repository": {"full_name": r.SOURCE_REPO}}
        self.jobs = {"total_count": 1, "jobs": [
            {"id": 1, "name": "studio-build", "conclusion": "success", "status": "completed",
             "run_id": 123, "head_sha": SOURCE, "run_attempt": 2}]}
        self.artifact = {"id": 42, "name": "studio-build-" + SOURCE + "-123-2", "expired": False,
                         "digest": "sha256:" + r.digest(self.raw), "size_in_bytes": len(self.raw),
                         "workflow_run": {"id": 123, "head_sha": SOURCE}}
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


def test_artifact_transfer_checks_actual_downloaded_bytes():
    api = TransferAPI()
    expected = r.digest(api.raw)
    assert r.run_artifact(api, identity(), 42, expected, stage="build") == api.raw
    api.raw = b"x" * len(api.raw)
    with pytest.raises(ValueError, match="byte count/digest"):
        r.run_artifact(api, identity(), 42, expected, stage="build")


def test_authority_gate_requires_complete_owner_attestation():
    facts = {name: True for name in (
        "main_protection_verified", "index_protection_verified", "environment_and_app_scopes_verified",
        "storage_immutability_verified", "redistribution_approved", "clean_host_approved",
        "local_preview_accepted", "independent_review_approved")}
    approval = {"schema": "nw57.authority-approval.v1", "source": r.SOURCE_REPO,
                "storage": r.STORAGE_REPO, "sandbox": "Bateriusz/example-nw57-sandbox",
                "probe_sha256": "4" * 64, "probe_cases": sorted(p.PROBE_CASES),
                "review_evidence": "https://github.com/" + r.SOURCE_REPO + "/issues/240", **facts}
    assert p.authority(json.dumps(approval)) == approval
    for field in facts:
        with pytest.raises(ValueError, match="authority approval"):
            p.authority(json.dumps({**approval, field: False}))
    with pytest.raises(ValueError):
        p.authority(json.dumps({**approval, "probe_cases": []}))
    with pytest.raises(ValueError):
        p.authority(None)


def test_atomic_update_has_exact_main_noop_and_index_lease():
    actual = p.atomic_input("repo-id", SOURCE, p.ZERO, INDEX_COMMIT)
    assert actual["refUpdates"] == [
        {"name": p.MAIN, "beforeOid": SOURCE, "afterOid": SOURCE, "force": False},
        {"name": p.INDEX, "beforeOid": p.ZERO, "afterOid": INDEX_COMMIT, "force": False}]
    with pytest.raises(ValueError):
        p.atomic_input("repo-id", SOURCE, OLD, p.ZERO)
    with pytest.raises(ValueError):
        p.atomic_input("repo-id", p.ZERO, OLD, INDEX_COMMIT)


def test_mutable_or_conflicting_release_never_qualifies():
    value = receipt()
    assets = assets_for(value, ZIP)
    row = {"id": 99, "tag_name": p.tag_name(value), "prerelease": False,
           "draft": False, "immutable": True, "assets": list(assets.values())}
    assert p.validate_release(row, p.tag_name(value), published=True) == assets
    with pytest.raises(ValueError, match="mutable"):
        p.validate_release({**row, "immutable": False}, p.tag_name(value), published=True)
    asset = assets[value["archive"]]
    p.validate_asset(asset, p.tag_name(value), value["archive"], len(ZIP), r.digest(ZIP))
    with pytest.raises(ValueError, match="metadata differs"):
        p.validate_asset({**asset, "digest": "sha256:" + "0" * 64}, p.tag_name(value),
                         value["archive"], len(ZIP), r.digest(ZIP))
    with pytest.raises(ValueError, match="duplicate"):
        p.validate_release({**row, "assets": [asset, asset]}, p.tag_name(value), published=True)


class CASModel:
    """Atomic API state-machine model; no claim about real GitHub semantics."""
    def __init__(self, mode):
        self.mode = mode
        self.main, self.index = SOURCE, p.ZERO
        self.records = {}
        self.cas = []
        self.created = []
        self.published = []
        self.public_checks = []
        if mode == "same-source":
            prior = receipt(raw=b"first verified build")
            self.records[OLD] = index_for(prior, b"first verified build")
            self.index = OLD
        elif mode == "diverged":
            self.records[OLD] = index_for(receipt(OLD), ZIP)
            self.index = OLD

    def json(self, path, *, method="GET", body=None, **kwargs):
        if "/compare/" in path:
            return {"status": "diverged", "merge_base_commit": {"sha": "7" * 40}}
        assert path == "/graphql" and method == "POST"
        if body["query"] == p.REF_QUERY:
            return {"data": {"repository": {"id": "repo-id", "main": {"target": {"oid": self.main}},
                    "index": None if self.index == p.ZERO else {"target": {"oid": self.index}}}}}
        assert body["query"] == p.REF_MUTATION
        transaction = body["variables"]["input"]
        self.cas.append(transaction)
        first, second = transaction["refUpdates"]
        assert first["name"] == p.MAIN and second["name"] == p.INDEX
        assert first["afterOid"] == first["beforeOid"] and not first["force"] and not second["force"]
        if self.mode == "stale-main":
            self.main = NEXT
        elif self.mode == "competing-writer":
            prior = receipt(raw=b"competing first verified")
            self.records[OLD] = index_for(prior, b"competing first verified")
            self.index = OLD
        if first["beforeOid"] != self.main or second["beforeOid"] != self.index:
            return {"errors": [{"message": "CAS rejected"}]}
        self.index = second["afterOid"]
        if self.mode == "lost-response":
            raise OSError("synthetic transport loss after successful CAS")
        return {"data": {"updateRefs": {"clientMutationId": transaction["clientMutationId"]}}}


@pytest.mark.parametrize("mode", ["first", "lost-response", "same-source", "competing-writer", "stale-main", "diverged"])
def test_publication_transaction_is_first_wins_and_never_promotes_stale_main(mode, monkeypatch):
    model = CASModel(mode)
    value = receipt()
    def fresh(api, ident):
        assert ident == identity()
        if model.main != SOURCE:
            raise ValueError("main moved")
    def create(api, repo, files, parent, message):
        assert repo == r.SOURCE_REPO and parent == model.index
        new = r.runtime.read_json(files["latest.json"])
        assert files["README.md"] == p.index_readme(new)
        model.records[INDEX_COMMIT] = new
        model.created.append(parent)
        return INDEX_COMMIT
    def read(api, oid):
        return None if oid == p.ZERO else model.records[oid]
    def public_index(api, oid):
        assert model.index == oid
        return read(api, oid)
    def publish(api, public, actual, raw, files, commit, *, fresh):
        fresh()
        assert actual == value and commit == TAG_COMMIT
        model.published.append(actual)
        return {"id": 99}, assets_for(actual, ZIP)
    def public_check(api, index):
        model.public_checks.append(index)
        return index
    monkeypatch.setattr(r, "main_fresh", fresh)
    monkeypatch.setattr(p, "create_commit", create)
    monkeypatch.setattr(p, "read_index", read)
    monkeypatch.setattr(p, "public_index", public_index)
    monkeypatch.setattr(p, "storage_commit", lambda *args: TAG_COMMIT)
    monkeypatch.setattr(p, "publish_release", publish)
    monkeypatch.setattr(p, "verify_public_index", public_check)
    if mode in {"stale-main", "diverged"}:
        with pytest.raises(ValueError):
            p.promote(model, model, model, model, value, r.canonical(value), ZIP)
        assert model.index == (OLD if mode == "diverged" else p.ZERO)
        assert not model.public_checks
        assert len(model.cas) == (0 if mode == "diverged" else 1)
    else:
        winner = p.promote(model, model, model, model, value, r.canonical(value), ZIP)
        assert winner == model.records[model.index] == model.public_checks[-1]
        if mode in {"same-source", "competing-writer"}:
            assert winner["archive_sha256"] != value["archive_sha256"]
            assert model.index == OLD
        else:
            assert winner["archive_sha256"] == value["archive_sha256"]
            assert model.index == INDEX_COMMIT
        assert len(model.cas) == (0 if mode == "same-source" else 1)
        if mode == "same-source":
            assert not model.created and not model.published


def test_publication_token_must_be_scoped_to_one_repository(monkeypatch):
    api = r.GitHub("synthetic-not-a-token")
    facts = {"total_count": 1, "repositories": [{"full_name": r.SOURCE_REPO}]}
    monkeypatch.setattr(api, "json", lambda path: facts)
    api.require_installation_scope(r.SOURCE_REPO)
    with pytest.raises(ValueError, match="scope differs"):
        api.require_installation_scope(r.STORAGE_REPO)
    facts["total_count"] = 2
    facts["repositories"].append({"full_name": r.STORAGE_REPO})
    with pytest.raises(ValueError, match="scope differs"):
        api.require_installation_scope(r.SOURCE_REPO)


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


def test_release_assets_require_actual_download_not_only_api_digest():
    value = receipt()
    files = p.payloads(value, r.canonical(value), ZIP)
    assets = assets_for(value, ZIP)
    row = {"id": 99, "tag_name": p.tag_name(value), "prerelease": False,
           "draft": False, "immutable": True, "assets": list(assets.values())}
    class Public:
        def public_bytes(self, url, size):
            name = url.rsplit("/", 1)[-1]
            return files[name]
    api = Public()
    assert p.check_release_assets(api, row, p.tag_name(value), files, published=True) == assets
    api.public_bytes = lambda url, size: b"bad"
    with pytest.raises(ValueError, match="download differs"):
        p.check_release_assets(api, row, p.tag_name(value), files, published=True)
