#!/usr/bin/env python3
"""NW-51 exact-source physical handoff. No compilation or qualification at staging."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import tempfile

FIXTURES = {
    "empty_player": "nw_empty_player.exe",
    "clear_present": "nw_clear_present_fixture.exe",
    "compute_shader": "nw_compute_shader_fixture.exe",
}
BUILDS = {"clang-cl-lld": "repro-clean", "msvc-ltcg": "msvc-release-ltcg-clean"}
REPRO = {
    "clang-cl-lld": "release-build-reproducibility.json",
    "msvc-ltcg": "msvc-ltcg-release-reproducibility.json",
}
LEDGERS = tuple(
    "benchmarks/ledgers/" + fixture + "-" + suffix + "-release.json"
    for fixture in ("empty-player", "clear-present", "compute-fixture")
    for suffix in ("clang-cl", "msvc-ltcg")
)
COMPUTE_EXPECTATION = "fixtures/compute_shader/expected_output.json"
MEASUREMENTS = (
    "benchmarks/toolchain-manifest.v1.json",
    *LEDGERS,
    *("benchmarks/reproducibility/" + name for name in REPRO.values()),
    "shaders/manifest.json",
    COMPUTE_EXPECTATION,
)
HOSTED = ("nw01-build-checks.json", "nw01-bootstrap-provenance.json",
          "nw01-bootstrap-idempotence.json")
FILES = {
    "source.pack", "python-runtime.zip", "run-nw51.ps1", "nw51_bundle.py",
    "offline/compute_fixture.dxil",
    *("hosted/" + name for name in HOSTED),
    *("measurements/" + path for path in MEASUREMENTS),
    *(f"arms/{toolchain}/{arm}/{name}" for toolchain in BUILDS
      for arm in ("a", "b") for name in FIXTURES.values()),
}
REQUIRED_CHECKS = (
    "schemas", "dependency_closures", "offline_shader", "reproducibility_build",
    "msvc_ltcg_build", "clang_debug_symbols", "msvc_debug_symbols", "failure_recovery",
)


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def file_id(path):
    return {"bytes": path.stat().st_size, "sha256": digest(path)}


def sha(value, length=40):
    return isinstance(value, str) and re.fullmatch("[0-9a-f]{" + str(length) + "}", value) is not None


def git(root, *args, input=None, stdout=subprocess.PIPE):
    # Do not import user Git templates, filters, hooks or environment overrides.
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("GIT_")}
    env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull,
               GIT_TERMINAL_PROMPT="0", GIT_OPTIONAL_LOCKS="0")
    result = subprocess.run(
        ["git", "-C", str(root), "-c", "core.autocrlf=false",
         "-c", "core.longpaths=true", "-c", "core.hooksPath=" + os.devnull, *args],
        input=input, stdout=stdout, stderr=subprocess.PIPE, env=env, timeout=180, check=False,
    )
    require(result.returncode == 0, "Git " + args[0] + ": " + result.stderr.decode("utf-8", "replace"))
    return result.stdout


def git_text(root, *args):
    return git(root, *args).decode("utf-8").strip()


def pack_source(root, revision, target):
    """Pack only the actual commit and its trees/blobs, not history or credentials."""
    require(git_text(root, "rev-parse", "HEAD") == revision, "Source revision changed")
    tree = git_text(root, "rev-parse", revision + "^{tree}")
    objects = {revision, tree}
    for entry in git(root, "ls-tree", "-r", "-t", "-z", revision).split(b"\0"):
        if not entry:
            continue
        meta, _ = entry.split(b"\t", 1)
        mode, kind, object_id = meta.decode("ascii").split()
        # A Git link is part of the authenticated tree but its external repo is
        # not used by NW-01. Never initialize/download submodules.
        if mode == "160000":
            require(kind == "commit", "Invalid Git link")
            continue
        require(mode in ("100644", "100755", "040000") and kind in ("tree", "blob"),
                "Unexpected source member mode: " + mode)
        objects.add(object_id)
    with target.open("wb") as stream:
        git(root, "pack-objects", "--stdout", input=("\n".join(sorted(objects)) + "\n").encode(), stdout=stream)


def restore_source(bundle, root, identity):
    require(not root.exists(), "Verifier checkout must be fresh")
    root.mkdir(parents=True)
    git(root, "init", "--quiet", "--template=")
    git(root, "config", "core.autocrlf", "false")
    git(root, "config", "core.longpaths", "true")
    revision = identity["source"]
    (root / ".git/shallow").write_text(revision + "\n", encoding="ascii")
    git(root, "index-pack", "--stdin", input=(bundle / "source.pack").read_bytes())
    git(root, "checkout", "--detach", "--quiet", revision)
    git(root, "fsck", "--full", "--no-reflogs")
    require(git_text(root, "rev-parse", "HEAD") == revision
            and git_text(root, "rev-parse", "HEAD^{tree}") == identity["tree"],
            "Restored Git source does not match staged tree")
    # A shallow traversal suppresses parents; inspect the actual commit
    # object's header instead of trusting a supplied merge-parent label.
    commit_header = git(root, "cat-file", "-p", revision).split(b"\n\n", 1)[0].splitlines()
    parents = [line[7:].decode("ascii") for line in commit_header if line.startswith(b"parent ")]
    require(parents == [identity["base"], identity["head"]], "Restored Git merge parents differ from receipt")
    require(not git_text(root, "status", "--porcelain", "--untracked-files=all"),
            "Restored source checkout is not clean")
    for name in ("run-nw51.ps1", "nw51_bundle.py"):
        require((bundle / name).read_bytes() == git(root, "show", revision + ":tools/nw01/" + name),
                "Launcher/verifier bytes differ from Git source: " + name)
    # Keep the committed comparator authoritative; the generated copy is
    # retained only as a checked measurement, never installed over source.
    assert_compute_expectation(root, bundle, revision)
    for rel in MEASUREMENTS:
        if rel != COMPUTE_EXPECTATION:
            shutil.copyfile(bundle / "measurements" / rel, root / rel)


def assert_compute_expectation(root, bundle, revision):
    committed = json.loads(git(root, "show", revision + ":" + COMPUTE_EXPECTATION))
    measured = read(bundle / "measurements" / COMPUTE_EXPECTATION)
    require(measured == committed and read(root / COMPUTE_EXPECTATION) == committed,
            "Compute comparator differs from the committed deterministic reference")


def identity_from_ci(root):
    plan = json.loads(os.environ["PLAN"])
    event = read(Path(os.environ["GITHUB_EVENT_PATH"]))
    pr = event["pull_request"]
    repo = os.environ["GITHUB_REPOSITORY"]
    require(repo == "Bateriusz/nodewerk" and os.environ["GITHUB_EVENT_NAME"] == "pull_request"
            and pr["number"] == 169 and pr["head"]["repo"]["full_name"] == repo
            and pr["head"]["ref"] == "dot/nw166-unified-toolchain"
            and pr["base"]["ref"] == "main" and os.environ["GITHUB_REF"] == "refs/pull/169/merge"
            and plan["groups"]["core"] is True, "NW-51 handoff is scoped to the owner PR")
    identity = {
        "format": "nw51-qualification-v1", "repository": repo, "pr": 169,
        "source": plan["revision"], "tree": plan["tree"],
        "head": pr["head"]["sha"], "base": pr["base"]["sha"],
        "run": int(os.environ["GITHUB_RUN_ID"]), "attempt": int(os.environ["GITHUB_RUN_ATTEMPT"]),
    }
    check_identity(identity)
    require(git_text(root, "rev-parse", "HEAD") == identity["source"]
            and git_text(root, "rev-parse", "HEAD^{tree}") == identity["tree"]
            and git_text(root, "show", "-s", "--format=%P", "HEAD").split()
            == [identity["base"], identity["head"]], "CI plan/actual merge identity mismatch")
    return identity


def check_identity(identity):
    require(identity.get("format") == "nw51-qualification-v1"
            and identity.get("repository") == "Bateriusz/nodewerk" and identity.get("pr") == 169,
            "Unexpected bundle purpose")
    for key in ("source", "tree", "head", "base"):
        require(sha(identity.get(key)), "Missing Git identity: " + key)
    for key in ("run", "attempt"):
        require(type(identity.get(key)) is int and identity[key] > 0, "Invalid run identity: " + key)


def inventory(root):
    names = set()
    for path in root.rglob("*"):
        st = path.lstat()
        require(not path.is_symlink() and not (getattr(st, "st_file_attributes", 0) & 0x400),
                "Link/reparse point in bundle: " + str(path))
        if path.is_dir():
            continue
        require(stat.S_ISREG(st.st_mode), "Unexpected non-file bundle member")
        name = path.relative_to(root).as_posix()
        require(name.casefold() not in {n.casefold() for n in names}, "Duplicate bundle member")
        names.add(name)
    return names


def verify_bundle(bundle, receipt=None):
    require(inventory(bundle) == FILES | {"bundle-manifest.json"}, "Missing or unexpected bundle members")
    manifest = read(bundle / "bundle-manifest.json")
    identity = manifest["identity"]
    check_identity(identity)
    require(set(manifest["files"]) == FILES, "Manifest member inventory differs")
    for rel in FILES:
        require(file_id(bundle / rel) == manifest["files"][rel], "Bundle member identity mismatch: " + rel)
    if receipt is not None:
        # Receipt is supplied OUTSIDE the authenticated archive; its digest
        # is checked by the PS5.1 entry before any contained code is executed.
        require(receipt.get("identity") == identity and sha(receipt.get("sha256"), 64)
                and type(receipt.get("artifact_id")) is int and receipt["artifact_id"] > 0
                and receipt.get("artifact_name") == "nw51-qualification-" + identity["source"],
                "External receipt differs from the sealed candidate")
    return identity


def source_imports(root):
    # The stage path uses the CI checkout; the target uses the reconstructed
    # Git source. Never load a user-site module or a result-directory module.
    sys.path.insert(0, str(root / "tools"))
    sys.path.insert(0, str(root / "tools/nw01"))


def verify_measurements(root, bundle, identity):
    assert_compute_expectation(root, bundle, identity["source"])
    source_imports(root)
    from evidence_checks import assert_source_pins, measured_release_components, read_ledgers
    from dependency_check import parse_pe64_sections_and_imports, verify_closure
    from schema_validator import validate_file_against_schema
    from size_ledger import generate_size_comparison_report
    from verify_nw01 import check_shader_manifest_evidence, find_embedded_dxil_container
    from offline_shader_pack import validate_dxil_container

    summary = read(bundle / "hosted/nw01-build-checks.json")
    checks = summary["checks"]
    require(summary.get("source_commit") == identity["source"] and summary.get("mode") == "BuildChecks"
            and summary.get("build_checks_passed") is True and summary.get("full_baseline_passed") is False
            and summary.get("concrete_failures") == [] and summary.get("missing_required_checks") == []
            and summary.get("missing_build_coverage") == []
            and all(checks.get(name, {}).get("passed") is True for name in REQUIRED_CHECKS)
            and checks["size_ledgers"]["contracts_valid"] is True
            and checks["fixture_validation"].get("skipped") is True
            and checks["msvc_fixture_validation"].get("skipped") is True,
            "Missing concrete hosted BuildChecks or false physical claim")
    for name in ("reproducibility_build", "msvc_ltcg_build"):
        require(checks[name].get("all_artifacts_match") is True, "Hosted A/B mismatch")
    for name in ("clang_debug_symbols", "msvc_debug_symbols"):
        require(checks[name].get("built") is True and checks[name].get("missing_or_invalid") == []
                and checks[name].get("missing_toolchain_tools") == [], "Incomplete hosted PDB proof")
    candidate = read(root / "benchmarks/toolchain-manifest.v1.json")
    source = assert_source_pins(root, candidate, identity["source"])
    selected = source["selected_toolchain"]["toolchain_id"]
    ledgers = read_ledgers(root / "benchmarks/ledgers")
    require(len(ledgers) == 6 and {p.name for p in (root / "benchmarks/ledgers").glob("*.json")}
            == {Path(rel).name for rel in LEDGERS}, "Expected exactly six release ledgers")
    generate_size_comparison_report(root)
    shader = check_shader_manifest_evidence(root)
    dxil = (bundle / "offline/compute_fixture.dxil").read_bytes()
    info = validate_dxil_container(dxil, allow_test_container=False)
    host_shader = checks["offline_shader"]
    require(shader["verified"] and info["valid"] and not info["is_test_container"]
            and shader["offline_dxil_sha256"] == info["sha256"]
            and shader["offline_dxil_bytes"] == info["size_bytes"]
            and host_shader.get("dxil_validated") is True and host_shader.get("dxc_version_matches_pin") is True
            and host_shader["dxil"]["sha256"] == info["sha256"]
            and host_shader["dxil"]["size_bytes"] == info["size_bytes"]
            and shader["measured_dxc_version"] == host_shader["measured_dxc_version"],
            "Offline shader evidence mismatch")
    inventory_doc = read(root / "benchmarks/dependency-inventory.v1.json")
    for toolchain, repro_name in REPRO.items():
        entry = next(row for row in candidate["evaluated_toolchains"] if row["toolchain_id"] == toolchain)
        require(entry.get("verification_status") == "unverified"
                and entry.get("fixture_execution_verified") is False, "Hosted ledger already claims physical execution")
        report_path = root / "benchmarks/reproducibility" / repro_name
        validate_file_against_schema(report_path, root / "schemas/reproducibility-report.schema.json")
        components = measured_release_components(root, read(report_path), ledgers, source, toolchain, identity["source"])
        recorded = checks["size_ledgers"]["recorded"][toolchain]
        require(recorded["toolchain_id"] == toolchain and recorded["selected_toolchain"] == selected
                and recorded["verification_status"] == "unverified"
                and set(recorded["recorded_fixtures"]) == set(FIXTURES), "Hosted ledger recording mismatch")
        for fixture, exe in FIXTURES.items():
            c = components[fixture]
            row = recorded["recorded_fixtures"][fixture]
            require(row["verification_status"] == "unverified" and row["sha256"] == c["sha256"]
                    and row["total_distributed_bytes"] == c["size_bytes"], "Hosted recorded fixture mismatch")
            fixture_spec = read(root / "fixtures" / fixture / "fixture.json")
            for arm in ("a", "b"):
                path = bundle / "arms" / toolchain / arm / exe
                require(file_id(path) == {"bytes": c["size_bytes"], "sha256": c["sha256"]},
                        f"{toolchain}/{arm}/{fixture}: actual bytes differ from A/B ledger")
                raw = path.read_bytes()
                pe = parse_pe64_sections_and_imports(raw)
                verify_closure(profile="release", fixture_id=fixture, imported_dlls=pe["imports"],
                               delay_imported_dlls=pe.get("delay_imports", []), sidecar_files=[],
                               inventory=inventory_doc, expected_fixture_release_imports=fixture_spec["expected_release_imports"])
                if fixture == "compute_shader":
                    require(find_embedded_dxil_container(raw) == dxil, "Embedded DXIL differs from measured bytes")
    return selected


def copy(source, dest):
    require(source.is_file() and not source.is_symlink(), "Missing or linked stage input: " + str(source))
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, dest)


def stage(root, output, hosted):
    source_imports(root)
    from evidence_checks import assert_checkout_inputs
    from size_ledger import resolve_fixture_executable
    from verify_nw01 import find_embedded_dxil_container
    from nw11_pack_python_runtime import pack
    identity = identity_from_ci(root)
    assert_checkout_inputs(root, identity["source"])
    require(not output.exists(), "Staging directory already exists")
    output.mkdir(parents=True)
    for rel in MEASUREMENTS:
        copy(root / rel, output / "measurements" / rel)
    for name in HOSTED:
        copy(hosted / name, output / "hosted" / name)
    for toolchain, prefix in BUILDS.items():
        for arm in ("a", "b"):
            build = root / "build" / (prefix + "-" + arm)
            for fixture, exe in FIXTURES.items():
                source = resolve_fixture_executable(build, fixture, exe)
                require(source is not None, f"Missing measured binary: {toolchain}/{arm}/{fixture}")
                copy(source, output / "arms" / toolchain / arm / exe)
    # Retain exact offline bytes from a real measured compute executable;
    # all four compute binaries and the original shader report must agree.
    dxil = find_embedded_dxil_container((output / "arms/clang-cl-lld/a/nw_compute_shader_fixture.exe").read_bytes())
    require(dxil is not None, "Measured compute executable has no validated DXIL")
    (output / "offline").mkdir()
    (output / "offline/compute_fixture.dxil").write_bytes(dxil)
    verify_measurements(root, output, identity)
    pack_source(root, identity["source"], output / "source.pack")
    for name in ("run-nw51.ps1", "nw51_bundle.py"):
        (output / name).write_bytes(git(root, "show", identity["source"] + ":tools/nw01/" + name))
    pack(Path(sys.base_prefix), output / "python-runtime.zip")
    require(inventory(output) == FILES, "Unexpected staged contents")
    write(output / "bundle-manifest.json",
          {"identity": identity, "files": {name: file_id(output / name) for name in sorted(FILES)}})
    verify_bundle(output)
    print("NW51 staged", identity["source"], "12 measured release EXEs; physical acceptance pending")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("stage", "verify", "status", "physical", "clean"))
    parser.add_argument("--root", type=Path)
    parser.add_argument("--bundle", type=Path, required=True)
    parser.add_argument("--hosted", type=Path)
    parser.add_argument("--receipt", type=Path)
    parser.add_argument("--work", type=Path)
    args = parser.parse_args()
    bundle = args.bundle.resolve()
    try:
        if args.command == "stage":
            stage(args.root.resolve(), bundle, args.hosted.resolve())
            return 0
        # All existing source-owned verifiers also invoke Git directly;
        # remove ambient repository/config overrides in the target process.
        for key in list(os.environ):
            if key.upper().startswith("GIT_"):
                del os.environ[key]
        os.environ.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, GIT_TERMINAL_PROMPT="0")
        receipt = read(args.receipt) if args.receipt else None
        identity = verify_bundle(bundle, receipt)
        if args.command != "verify":
            require(receipt is not None and args.work is not None, "Physical campaign requires external receipt and result directory")
        with tempfile.TemporaryDirectory(prefix="nw51-source-") as tmp:
            root = Path(tmp) / "src"
            restore_source(bundle, root, identity)
            selected = verify_measurements(root, bundle, identity)
            # Exercise the actual collector import closure with the packaged
            # interpreter even when no physical host is available.
            source_imports(root)
            from nw51_collect import execute
            if args.command == "verify":
                print("NW51 VERIFIED BUNDLE (not physical qualification)")
                return 0
            return execute(args.command, root, bundle, receipt, args.work.resolve(), selected)
    except Exception as exc:
        # Keep a nonzero child result for every concrete failure. Never emit a
        # success flag from a missing report or unhandled exception.
        print("NW51 ERROR: " + str(exc), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
