#!/usr/bin/env python3
"""Shared hardware-evidence checks used by schema validation and verification tooling."""

from __future__ import annotations

def desktop_cpu_model_matches(cpu_model: str | None) -> bool:
    """Return True when a non-generic CPU model string is recorded.

    NW-01 requires recorded CPU metadata, not CPU-family or desktop/mobile classification.
    GPU tier eligibility is determined from the observed GPU, not from the CPU. This check
    rejects only missing and generic host strings that do not identify a CPU model.
    """
    if not cpu_model:
        return False
    lower = cpu_model.strip().lower()
    if not lower:
        return False
    generic = {
        "amd64",
        "x86_64",
        "x64",
        "arm64",
        "intel64",
        "unknown",
        "unverified",
        "none",
    }
    if lower in generic:
        return False
    if lower.startswith(("intel64 family", "amd64 family")):
        return False
    return True



# Source authority is the committed manifest, never the candidate evidence.
# Only measurement fields may change in an evidence-only update.
import argparse
import hashlib
import json
import re
import subprocess
from pathlib import Path
import zipfile

MANIFEST = "benchmarks/toolchain-manifest.v1.json"
REPRO_FILES = {
    "clang-cl-lld": "release-build-reproducibility.json",
    "msvc-ltcg": "msvc-ltcg-release-reproducibility.json",
}
FIXTURE_EXES = {
    "empty_player": "nw_empty_player.exe",
    "clear_present": "nw_clear_present_fixture.exe",
    "compute_shader": "nw_compute_shader_fixture.exe",
}
MEASURED_PATH = re.compile(
    r"^(?:benchmarks/(?:toolchain-manifest\.v1\.json|evidence-status\.json|"
    r"ledgers/(?:empty-player|clear-present|compute-fixture)-(?:msvc-ltcg|clang-cl)-release\.json|"
    r"reproducibility/(?:release-build|msvc-ltcg-release)-reproducibility\.json|"
    r"hardware/(?:rtx-4060|rtx-50-series)-baseline\.json|clean-system/clean-system-validation\.json)|"
    r"shaders/(?:manifest\.json|compute_fixture\.dxil|generated/compute_fixture_dxil\.h)|"
    r"fixtures/compute_shader/expected_output\.json)$"
)


def _git(root, *args):
    return subprocess.check_output(["git", "-C", str(root), *args], text=True, encoding="utf-8", stderr=subprocess.PIPE).strip()


def source_head(root):
    revision = _git(root, "rev-parse", "HEAD")
    if not re.fullmatch(r"[0-9a-f]{40}", revision):
        raise ValueError("Missing full source revision")
    return revision


def source_manifest(root, revision):
    if not re.fullmatch(r"[0-9a-f]{40}", revision):
        raise ValueError("Missing full source revision")
    return json.loads(_git(root, "show", revision + ":" + MANIFEST))


def immutable_pins(manifest):
    selected = manifest["selected_toolchain"]
    selected_fields = ("toolchain_id", "compiler_name", "compiler_executable",
                       "compiler_version", "linker_name", "linker_executable",
                       "linker_version", "target_triple")
    rows = manifest["evaluated_toolchains"]
    identities = {
        row["toolchain_id"]: {k: row[k] for k in ("compiler_version", "linker_version", "status")}
        for row in rows
    }
    if len(identities) != len(rows) or set(identities) != set(REPRO_FILES):
        raise ValueError("Duplicate or missing toolchain identity")
    return {
        "selected": {k: selected[k] for k in selected_fields},
        "evaluated": identities,
        **{k: manifest.get(k) for k in (
            "schema_version", "manifest_version", "pinned_dependencies", "build_profiles",
            "reproducibility_policy", "required_feature_manifest_ref", "intended_minimum_windows_build")},
    }


def assert_source_pins(root, candidate, revision=None):
    source = source_manifest(root, revision or source_head(root))
    if immutable_pins(candidate) != immutable_pins(source):
        raise ValueError("Candidate manifest does not match committed source-owned toolchain pins")
    return source


def assert_measured_source(root, measured, target):
    """Allow only evidence-only descendants, not changed source/build inputs."""
    if not isinstance(measured, str) or not re.fullmatch(r"[0-9a-f]{40}", measured):
        raise ValueError("Reproducibility report lacks measured source_commit")
    _git(root, "merge-base", "--is-ancestor", measured, target)
    changed = _git(root, "diff", "--name-only", measured, target).splitlines()
    if any(not MEASURED_PATH.fullmatch(path) for path in changed):
        raise ValueError("Reproducibility source has changed build inputs")
    if immutable_pins(source_manifest(root, measured)) != immutable_pins(source_manifest(root, target)):
        raise ValueError("Measured source pins differ from target source pins")


def assert_checkout_inputs(root, revision, *, git=None):
    if git is None:
        head = source_head(root)
        def git(*args):
            return _git(root, *args)
    else:
        head = git("rev-parse", "HEAD")
        if not re.fullmatch(r"[0-9a-f]{40}", head):
            raise ValueError("Missing full source revision")
    if head != revision:
        raise ValueError("Checked-out source revision changed")
    changed = git("diff", "--name-only", revision).splitlines()
    untracked = git("ls-files", "--others", "--exclude-standard").splitlines()
    if any(not MEASURED_PATH.fullmatch(path) for path in changed + untracked):
        raise ValueError("Uncommitted authored build inputs cannot establish reproducibility")


def release_identity(manifest, toolchain):
    row = next(row for row in manifest["evaluated_toolchains"] if row["toolchain_id"] == toolchain)
    return {
        "toolchain_id": toolchain,
        "compiler_version": row["compiler_version"],
        "linker_version": row["linker_version"],
        "windows_sdk_version": manifest["pinned_dependencies"]["windows_sdk_version"],
        "build_profile": "release",
    }


def _release_components(ledgers, source, toolchain, status):
    """Select rows with precisely the requested evidence state; never promote them."""
    pin = release_identity(source, toolchain)
    found = {}
    seen = set()
    for ledger in ledgers:
        if ledger.get("toolchain_id") != toolchain or ledger.get("build_profile") != "release":
            continue
        fixture = ledger.get("fixture_id")
        if fixture not in FIXTURE_EXES or fixture in seen:
            raise ValueError("Duplicate or unknown release ledger fixture")
        seen.add(fixture)
        if ledger.get("verification_status") != status:
            continue
        if any(ledger.get(k) != pin[k] for k in ("compiler_version", "linker_version")):
            raise ValueError("Release ledger does not match source-owned compiler/linker pins")
        executables = [c for c in ledger.get("distributed_components", []) if c.get("category") == "executable"]
        if len(executables) != 1:
            raise ValueError("Release ledger must identify exactly one executable")
        c = executables[0]
        if (c.get("name") != FIXTURE_EXES[fixture] or
            not re.fullmatch(r"[0-9a-f]{64}", str(c.get("sha256"))) or
            type(c.get("size_bytes")) is not int or c["size_bytes"] <= 0):
            raise ValueError("Release ledger has invalid executable identity")
        found[fixture] = c
    return found


def verified_release_components(ledgers, source, toolchain):
    return _release_components(ledgers, source, toolchain, "verified")


def source_llvm_member_hashes(root, revision):
    """Read the LLVM publisher member hashes from the measured Git source."""
    if not isinstance(revision, str) or not re.fullmatch(r"[0-9a-f]{40}", revision):
        raise ValueError("Missing full LLVM source revision")
    sources = json.loads(_git(root, "show", revision + ":tools/nw01/toolchain-sources.json"))
    llvm = sources["llvm"]
    hashes = {
        "compiler_sha256": llvm["clang_cl_sha256"],
        "linker_sha256": llvm["lld_link_sha256"],
    }
    if any(not isinstance(value, str) or not re.fullmatch(r"[0-9a-f]{64}", value)
           for value in hashes.values()):
        raise ValueError("Invalid source-owned LLVM publisher member hashes")
    return hashes


def assert_llvm_member_hashes(root, revision, identity):
    if any(identity.get(key) != value
           for key, value in source_llvm_member_hashes(root, revision).items()):
        raise ValueError("LLVM member digest differs from source-owned publisher pins")


def _assert_repro_identity(root, report, source, toolchain, revision):
    if report.get("verification_status") != "verified" or report.get("all_artifacts_match") is not True:
        raise ValueError("Reproducibility report is not verified")
    if report.get("build_profile") != "release" or report.get("missing_files"):
        raise ValueError("Reproducibility report does not cover complete release builds")
    # Legacy evidence remains readable against its own historical source only.
    if source.get("manifest_version") != "1.0.0":
        assert_measured_source(root, report.get("source_commit"), revision)
        pin = release_identity(source, toolchain)
        a, b = report.get("build_identity_a"), report.get("build_identity_b")
        if not isinstance(a, dict) or a != b or any(a.get(k) != v for k, v in pin.items()):
            raise ValueError("Reproducibility A/B toolchain identity differs from source pins")
        for key in ("compiler_sha256", "linker_sha256"):
            if not re.fullmatch(r"[0-9a-f]{64}", str(a.get(key))):
                raise ValueError("Reproducibility A/B tool binary hash missing")
        if toolchain == "clang-cl-lld":
            assert_llvm_member_hashes(root, report["source_commit"], a)


def _assert_repro_artifacts(report, components, *, measured=False):
    rows = report.get("artifacts", [])
    if set(components) != set(FIXTURE_EXES) or len(rows) != len(FIXTURE_EXES):
        raise ValueError("Reproducibility lacks complete " + ("measured" if measured else "verified") + " release ledgers")
    seen = set()
    for row in rows:
        fixture = row.get("fixture_id")
        if fixture in seen or fixture not in components:
            raise ValueError("Duplicate or unknown reproducibility fixture")
        seen.add(fixture)
        c = components[fixture]
        if (row.get("artifact_name") != FIXTURE_EXES[fixture] or row.get("hash_match") is not True or
            any(row.get("sha256_" + side) != c["sha256"] or row.get("size_bytes_" + side) != c["size_bytes"]
                for side in ("a", "b"))):
            raise ValueError("Stale reproducibility A/B bytes do not match " + ("measured" if measured else "verified") + " release ledger")


def assert_repro_binding(root, report, ledgers, source, toolchain, revision):
    _assert_repro_identity(root, report, source, toolchain, revision)
    _assert_repro_artifacts(report, verified_release_components(ledgers, source, toolchain))


def measured_release_components(root, report, ledgers, source, toolchain, revision):
    """Admit hosted *measurements* for physical handoff, never certified ledgers.

    The exact current source and both real build identities are mandatory.
    The returned components are only byte identities, not evidence of execution.
    Existing verified admission and Full/legacy delivery remain unchanged.
    """
    if source.get("manifest_version") == "1.0.0" or report.get("source_commit") != revision:
        raise ValueError("Physical handoff requires current exact-source A/B measurements")
    _assert_repro_identity(root, report, source, toolchain, revision)
    components = _release_components(ledgers, source, toolchain, "unverified")
    _assert_repro_artifacts(report, components, measured=True)
    return components


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def read_ledgers(root):
    return [read_json(p) for p in sorted(root.glob("*.json"))]


def assert_evidence_tree(root, evidence, *, revision=None, require_repro=False):
    revision = revision or source_head(root)
    source = assert_source_pins(root, read_json(evidence / "toolchain-manifest.v1.json"), revision)
    ledgers = read_ledgers(evidence / "ledgers")
    for toolchain, filename in REPRO_FILES.items():
        components = verified_release_components(ledgers, source, toolchain)
        report_path = evidence / "reproducibility" / filename
        if require_repro or components or (report_path.is_file() and read_json(report_path).get("verification_status") == "verified"):
            assert_repro_binding(root, read_json(report_path), ledgers, source, toolchain, revision)
    return source


def assert_summary_binding(summary, source, ledgers, revision):
    if summary.get("source_commit") != revision or summary.get("full_baseline_passed") is not True:
        raise ValueError("Full summary does not certify the source revision")
    toolchain = source["selected_toolchain"]["toolchain_id"]
    components = verified_release_components(ledgers, source, toolchain)
    recorded = summary.get("checks", {}).get("size_ledgers", {}).get("recorded", {}).get(toolchain, {})
    if recorded.get("toolchain_id") != toolchain or recorded.get("verification_status") != "verified":
        raise ValueError("Full summary lacks verified selected release ledger binding")
    fixtures = recorded.get("recorded_fixtures", {})
    if set(fixtures) != set(FIXTURE_EXES) or set(components) != set(FIXTURE_EXES):
        raise ValueError("Full summary lacks complete selected release fixture binding")
    for fixture, c in components.items():
        row = fixtures[fixture]
        if row.get("verification_status") != "verified" or row.get("sha256") != c["sha256"]:
            raise ValueError("Full summary has stale selected release ledger hashes")


def assert_package_evidence(root, package=None, archive=None):
    if archive:
        with zipfile.ZipFile(archive) as z:
            names = z.namelist()
            if len(names) != len(set(names)):
                raise ValueError("Duplicate ZIP entries")
            def read(name):
                return json.loads(z.read("evidence/" + name).decode("utf-8-sig"))
            ledgers = [read(n[len("evidence/"):]) for n in names
                       if re.fullmatch(r"evidence/ledgers/[^/]+\.json", n)]
            _assert_package_records(root, read, ledgers)
    else:
        evidence = package / "evidence"
        _assert_package_records(root, lambda n: read_json(evidence / n), read_ledgers(evidence / "ledgers"))


def _assert_package_records(root, read, ledgers):
    package = read("artifact-manifest.json")
    revision = package["source_commit"]
    source = assert_source_pins(root, read("toolchain-manifest.v1.json"), revision)
    if package.get("toolchain") != source["selected_toolchain"]["toolchain_id"]:
        raise ValueError("Package toolchain differs from source selection")
    checks = read("build-checks.json")
    if checks.get("source_commit") != revision:
        raise ValueError("Package build checks source_commit mismatch")
    assert_summary_binding(checks, source, ledgers, revision)
    for toolchain, filename in REPRO_FILES.items():
        report = read("reproducibility/" + filename)
        assert_repro_binding(root, report, ledgers, source, toolchain, revision)
    selected = verified_release_components(ledgers, source, package["toolchain"])
    files = package.get("files", [])
    by_name = {item["name"]: item for item in files}
    if len(files) != len(FIXTURE_EXES) or set(by_name) != set(FIXTURE_EXES.values()):
        raise ValueError("Package fixture list is incomplete or duplicated")
    for fixture, name in FIXTURE_EXES.items():
        c = selected[fixture]
        if by_name[name].get("sha256") != c["sha256"] or by_name[name].get("bytes") != c["size_bytes"]:
            raise ValueError("Package executable does not match verified A/B ledger")


def main():
    parser = argparse.ArgumentParser(description="Validate NW-01 source-owned evidence admission")
    parser.add_argument("--repo-root", type=Path, required=True)
    parser.add_argument("--evidence", type=Path)
    parser.add_argument("--package", type=Path)
    parser.add_argument("--zip", type=Path)
    parser.add_argument("--require-repro", action="store_true")
    parser.add_argument("--summary", type=Path)
    args = parser.parse_args()
    try:
        if args.package or args.zip:
            assert_package_evidence(args.repo_root, args.package, args.zip)
        else:
            evidence = args.evidence or args.repo_root / "benchmarks"
            revision = source_head(args.repo_root)
            source = assert_evidence_tree(args.repo_root, evidence, revision=revision,
                                          require_repro=args.require_repro or bool(args.summary))
            if args.summary:
                assert_summary_binding(read_json(args.summary), source, read_ledgers(evidence / "ledgers"), revision)
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as exc:
        parser.exit(1, f"Source evidence binding: {exc}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
