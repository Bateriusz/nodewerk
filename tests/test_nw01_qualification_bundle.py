"""Portable witnesses for NW-51 handoff identity and resumable admission.

These are deliberately private synthetic records, not hardware evidence.
"""
import json
from pathlib import Path
import subprocess
import sys
import uuid

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "tools/nw01"))

import nw51_bundle as bundle
import nw51_collect as collect
from evidence_checks import (
    assert_repro_binding, measured_release_components, release_identity,
    source_llvm_member_hashes, source_manifest,
)


def private_git(path):
    path.mkdir()
    subprocess.run(["git", "init", "-q", str(path)], check=True)
    subprocess.run(["git", "-C", str(path), "config", "user.name", "NW51 fixture"], check=True)
    subprocess.run(["git", "-C", str(path), "config", "user.email", "fixture@example.invalid"], check=True)


def commit(path):
    subprocess.run(["git", "-C", str(path), "add", "--all"], check=True)
    subprocess.run(["git", "-C", str(path), "commit", "-qm", "private synthetic inputs"], check=True)
    return bundle.git_text(path, "rev-parse", "HEAD")


def put(path, data=b"private fixture"):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def identity(source="a" * 40, tree="b" * 40):
    return {"format": "nw51-qualification-v1", "repository": "Bateriusz/nodewerk",
            "pr": 169, "source": source, "tree": tree, "base": "c" * 40,
            "head": "d" * 40, "run": 1, "attempt": 1}


def test_nw51_closed_bundle_and_external_receipt(tmp_path):
    root = tmp_path / "bundle"
    for rel in bundle.FILES:
        put(root / rel, rel.encode())
    ident = identity()
    manifest = {"identity": ident, "files": {rel: bundle.file_id(root / rel) for rel in bundle.FILES}}
    bundle.write(root / "bundle-manifest.json", manifest)
    receipt = {"identity": ident, "sha256": "e" * 64, "artifact_id": 42,
               "artifact_name": "nw51-qualification-" + ident["source"]}
    assert bundle.verify_bundle(root, receipt) == ident
    with pytest.raises(ValueError, match="External receipt"):
        bundle.verify_bundle(root, {**receipt, "identity": {**ident, "attempt": 2}})
    extra = root / "extra.dll"
    put(extra)
    with pytest.raises(ValueError, match="Missing or unexpected"):
        bundle.verify_bundle(root, receipt)
    extra.unlink()
    arm = root / "arms/msvc-ltcg/b/nw_empty_player.exe"
    arm.write_bytes(b"swapped arm bytes")
    with pytest.raises(ValueError, match="member identity mismatch"):
        bundle.verify_bundle(root, receipt)
    arm.unlink()
    with pytest.raises(ValueError, match="Missing or unexpected"):
        bundle.verify_bundle(root, receipt)


def test_nw51_real_git_snapshot_and_foreign_tree_rejection(tmp_path, monkeypatch):
    src = tmp_path / "original"
    private_git(src)
    put(src / "original.txt", b"parent\n")
    parent = commit(src)
    put(src / "original.txt", b"current\n")
    for rel in bundle.MEASUREMENTS:
        put(src / rel, rel.encode())
    for name in ("run-nw51.ps1", "nw51_bundle.py"):
        put(src / "tools/nw01" / name, name.encode())
    # Real external Git link: retain tree identity but do not transfer the
    # submodule's history, credentials or execute its contents.
    subprocess.run(["git", "-C", str(src), "add", "--all"], check=True)
    subprocess.run(["git", "-C", str(src), "update-index", "--add", "--cacheinfo",
                    "160000," + "f" * 40 + ",references/external"], check=True)
    subprocess.run(["git", "-C", str(src), "commit", "-qm", "private tree with external gitlink"], check=True)
    head = bundle.git_text(src, "rev-parse", "HEAD")
    tree = bundle.git_text(src, "rev-parse", "HEAD^{tree}")
    revision = bundle.git_text(src, "commit-tree", tree, "-p", parent, "-p", head, "-m", "private merge")
    bundle.git(src, "checkout", "--detach", revision)
    candidate = {**identity(revision, tree), "base": parent, "head": head}
    assert "160000 commit " in bundle.git_text(src, "ls-tree", "-r", revision)
    event_path = tmp_path / "event.json"
    pr = {"number": 169, "head": {"repo": {"full_name": "Bateriusz/nodewerk"},
          "ref": "dot/nw166-unified-toolchain", "sha": head}, "base": {"ref": "main", "sha": parent}}
    bundle.write(event_path, {"pull_request": pr})
    for key, value in {"PLAN": json.dumps({"revision": revision, "tree": tree, "groups": {"core": True}}),
                       "GITHUB_EVENT_PATH": str(event_path), "GITHUB_REPOSITORY": "Bateriusz/nodewerk",
                       "GITHUB_EVENT_NAME": "pull_request", "GITHUB_REF": "refs/pull/169/merge",
                       "GITHUB_RUN_ID": "1", "GITHUB_RUN_ATTEMPT": "1"}.items():
        monkeypatch.setenv(key, value)
    assert bundle.identity_from_ci(src) == candidate
    pr["head"]["repo"]["full_name"] = "foreign/nodewerk"
    bundle.write(event_path, {"pull_request": pr})
    with pytest.raises(ValueError, match="scoped to the owner PR"):
        bundle.identity_from_ci(src)
    staged = tmp_path / "stage"
    staged.mkdir()
    for rel in bundle.MEASUREMENTS:
        put(staged / "measurements" / rel, (src / rel).read_bytes())
    for name in ("run-nw51.ps1", "nw51_bundle.py"):
        put(staged / name, bundle.git(src, "show", revision + ":tools/nw01/" + name))
    bundle.pack_source(src, revision, staged / "source.pack")
    restored = tmp_path / "restored"
    bundle.restore_source(staged, restored, candidate)
    assert bundle.git_text(restored, "rev-parse", "HEAD") == revision
    assert bundle.git_text(restored, "rev-parse", "HEAD^{tree}") == tree
    assert (restored / "original.txt").read_bytes() == b"current\n"
    assert bundle.git_text(restored, "remote") == ""
    assert bundle.git_text(restored, "rev-parse", "--is-shallow-repository") == "true"
    assert bundle.git_text(restored, "rev-list", "HEAD") == revision
    assert parent != revision
    with pytest.raises(ValueError, match="does not match staged tree"):
        bundle.restore_source(staged, tmp_path / "foreign-tree", {**candidate, "tree": "0" * 40})
    with pytest.raises(ValueError, match="merge parents"):
        bundle.restore_source(staged, tmp_path / "foreign-parents", {**candidate, "head": "0" * 40})
    put(staged / "run-nw51.ps1", b"foreign script")
    with pytest.raises(ValueError, match="differ from Git source"):
        bundle.restore_source(staged, tmp_path / "foreign-script", candidate)


def test_nw51_measured_admission_does_not_certify_ledgers(tmp_path):
    src = tmp_path / "source"
    private_git(src)
    for rel in ("benchmarks/toolchain-manifest.v1.json", "tools/nw01/toolchain-sources.json"):
        put(src / rel, (ROOT / rel).read_bytes())
    revision = commit(src)
    source = source_manifest(src, revision)
    for toolchain in bundle.BUILDS:
        pin = release_identity(source, toolchain)
        tool_identity = {**pin, "compiler_sha256": "1" * 64, "linker_sha256": "2" * 64}
        if toolchain == "clang-cl-lld":
            tool_identity.update(source_llvm_member_hashes(src, revision))
        ledgers, artifacts = [], []
        for fixture, name in bundle.FIXTURES.items():
            digest = bundle.hashlib.sha256(name.encode()).hexdigest()
            ledgers.append({"fixture_id": fixture, "toolchain_id": toolchain, "build_profile": "release",
                            "compiler_version": pin["compiler_version"], "linker_version": pin["linker_version"],
                            "verification_status": "unverified",
                            "distributed_components": [{"category": "executable", "name": name,
                                                        "sha256": digest, "size_bytes": 123}]})
            artifacts.append({"fixture_id": fixture, "artifact_name": name, "hash_match": True,
                              "sha256_a": digest, "sha256_b": digest, "size_bytes_a": 123, "size_bytes_b": 123})
        report = {"verification_status": "verified", "all_artifacts_match": True,
                  "build_profile": "release", "missing_files": [], "source_commit": revision,
                  "build_identity_a": tool_identity, "build_identity_b": tool_identity, "artifacts": artifacts}
        before = json.dumps(ledgers)
        assert set(measured_release_components(src, report, ledgers, source, toolchain, revision)) == set(bundle.FIXTURES)
        assert json.dumps(ledgers) == before
        with pytest.raises(ValueError, match="complete verified release ledgers"):
            assert_repro_binding(src, report, ledgers, source, toolchain, revision)
        with pytest.raises(ValueError, match="exact-source"):
            measured_release_components(src, {**report, "source_commit": "0" * 40}, ledgers, source, toolchain, revision)
        with pytest.raises(ValueError, match="Duplicate"):
            measured_release_components(src, report, ledgers + [ledgers[0]], source, toolchain, revision)
        broken = [{**artifacts[0], "size_bytes_b": 124}, *artifacts[1:]]
        with pytest.raises(ValueError, match="Stale reproducibility A/B bytes"):
            measured_release_components(src, {**report, "artifacts": broken}, ledgers, source, toolchain, revision)
        if toolchain == "clang-cl-lld":
            wrong = {**tool_identity, "compiler_sha256": "0" * 64}
            with pytest.raises(ValueError, match="LLVM member digest"):
                measured_release_components(src, {**report, "build_identity_a": wrong,
                                                    "build_identity_b": wrong}, ledgers, source, toolchain, revision)


def test_nw51_stage_state_rejects_foreign_tampered_failed_attempt(tmp_path):
    work = tmp_path / "work"
    attempt = work / "attempts" / str(uuid.uuid4())
    attempt.mkdir(parents=True)
    campaign = {"campaign_id": str(uuid.uuid4()), "host_identity": {"driver": "test"},
                "receipt": {"identity": identity()}}
    bundle.write(attempt / "host.json", {"identity": campaign["host_identity"]})
    put(attempt / "validation.json")
    collect.seal_stage(work, "stage1", campaign, attempt)
    assert collect.load_stage(work, "stage1", campaign) == attempt
    with pytest.raises(ValueError, match="Foreign or failed"):
        collect.load_stage(work, "stage1", {**campaign, "host_identity": {"driver": "different"}})
    put(attempt / "validation.json", b"changed")
    with pytest.raises(ValueError, match="hash/size"):
        collect.load_stage(work, "stage1", campaign)
    put(attempt / "validation.json")
    put(attempt / "failure.json")
    with pytest.raises(ValueError, match="inventory"):
        collect.load_stage(work, "stage1", campaign)


def test_nw51_missing_debug_layer_must_be_actual_typed_negative():
    runs = [
        {"fixture_id": "empty_player", "exit_code": 0, "stdout": "", "stderr": ""},
        *({"fixture_id": fixture, "exit_code": 26, "stdout": "",
           "stderr": "DebugLayerUnavailable: Graphics Tools required"}
          for fixture in ("clear_present", "compute_shader"))
    ]
    collect.validate_debug_absent({"passed": False, "fixture_runs": runs})
    for code in (0, 1, None):
        invalid = [runs[0], {**runs[1], "exit_code": code}, runs[2]]
        with pytest.raises(ValueError, match="DebugLayerUnavailable"):
            collect.validate_debug_absent({"passed": False, "fixture_runs": invalid})
    with pytest.raises(ValueError, match="Missing-layer negative"):
        collect.validate_debug_absent({"passed": True, "fixture_runs": runs})
