#!/usr/bin/env python3
"""Build the canonical production export twice at the selected source revision.

Only actual release-grade exports are accepted. Both independent builds run in
the same clean worktree path, under the same already-pinned Windows toolchain.
No physical evidence or historical manifest is edited by this gate.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

import nw11_contract as contract
import build_attestation
import nw07_export

ROOT = Path(__file__).resolve().parents[1]
STEM = "nw_common_d3d12_fl12_0_sm6_0_v1"
FILES = (f"{STEM}.exe", f"{STEM}.nwp", f"{STEM}.manifest.json")
IDENTITY_FIELDS = ("profile_id", "requirements_digest", "artifact_key",
                   "executable_sha256", "executable_bytes", "package_sha256",
                   "package_bytes", "manifest_sha256", "manifest_bytes",
                   "dependency_closure", "capability", "init_opcodes",
                   "frame_opcodes", "link_manifest_sha256")


def run(args: list[str], cwd: Path) -> None:
    print("+", subprocess.list2cmdline(args), flush=True)
    subprocess.run(args, cwd=cwd, check=True)


def git_sha(revision: str) -> str:
    return subprocess.check_output(
        ["git", "rev-parse", "--verify", revision + "^{commit}"],
        cwd=ROOT, text=True).strip()


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def identity(report: dict, artifact: Path, *, allow_complete_distribution_over_proof_tier: bool = False) -> dict:
    if (report.get("success") is not True
            or report.get("release_grade") is not True
            or report.get("test_payload") is not False
            or not build_attestation.has_recorded_inputs(report.get("build_inputs", {}))
            or report.get("pe_dependency_closure", {}).get("matches_manifest") is not True):
        raise ValueError("not a verified release-grade NW-07 export")
    result = {key: report["artifact"][key] for key in IDENTITY_FIELDS}
    result["complete_distribution_bytes"] = nw07_export.verify_distribution_report(
        report, artifact,
        allow_complete_distribution_over_proof_tier=allow_complete_distribution_over_proof_tier,
    )
    result["within_ceiling"] = report["distribution"]["within_ceiling"]
    result["ceiling_mandatory_gate"] = report["distribution"]["ceiling_mandatory_gate"]
    result["pe_imports"] = sorted(report["pe_dependency_closure"]["imports"])
    if report["build_inputs"].get("source_inputs_recorded") is True:
        result["build_inputs_digest"] = report["build_inputs"]["digest"]
    result["files"] = {}
    for name, hash_field, size_field in zip(
        FILES,
        ("executable_sha256", "package_sha256", "manifest_sha256"),
        ("executable_bytes", "package_bytes", "manifest_bytes"),
    ):
        path = artifact / name
        digest, size = sha(path), path.stat().st_size
        if digest != result[hash_field] or size != result[size_field]:
            raise ValueError(f"export report does not bind actual bytes of {name}")
        result["files"][name] = {"sha256": digest, "bytes": size}
    return result


def differences(before: dict, after: dict) -> list[str]:
    return sorted(key for key in set(before) | set(after)
                  if before.get(key) != after.get(key))


def build_one(revision: str, worktree: Path, destination: Path, dxc: str, *,
              allow_complete_distribution_over_proof_tier: bool = False,
              hosted_jobs: int | None = None) -> dict:
    destination.mkdir(parents=True)
    run(["git", "worktree", "add", "--detach", str(worktree), revision], ROOT)
    try:
        observed = subprocess.check_output(["git", "rev-parse", "HEAD"],
                                           cwd=worktree, text=True).strip()
        if observed != revision:
            raise ValueError("worktree revision mismatch")
        jobs, link_budget = 2, []
        if hosted_jobs is not None:
            jobs = hosted_jobs
            link_budget = ["-DNW_CI_SINGLE_LINK_TARGET=nw_procedural_image_player",
                           f"-DNW_CI_SINGLE_LINK_THREADS={jobs}"]
        run(["cmake", "--preset", "nw07-release",
             "-DNW10_COMPACT_PACKAGE=OFF", "-DNW_ENFORCE_PINNED_TOOLCHAIN=ON", *link_budget], worktree)
        run(["cmake", "--build", "--preset", "nw07-release",
             "--target", "nw_procedural_image_player", "--parallel", str(jobs)], worktree)
        template = worktree / "build/nw07-release/staging/procedural_image_player/nw_procedural_image_player.exe"
        artifact = worktree / "build/nw11-common-proof/export"
        report_path = worktree / "build/nw11-common-proof/export-report.json"
        command = [sys.executable, "tools/nw07_export.py", "--output", str(artifact),
                   "--player-template", str(template), "--dxc", dxc,
                   "--report", str(report_path)]
        if allow_complete_distribution_over_proof_tier:
            command.append("--allow-over-256-kib")
        run(command, worktree)
        report = json.loads(report_path.read_text(encoding="utf-8"))
        provenance = report.get("build_inputs", {}).get("source_revision", {})
        if provenance.get("commit") != revision or provenance.get("tracked_files_clean") is not True:
            raise ValueError("canonical export is not bound to the clean selected revision")
        result = identity(report, artifact, allow_complete_distribution_over_proof_tier=allow_complete_distribution_over_proof_tier)

        shutil.copy2(report_path, destination / "export-report.json")
        for name in FILES:
            shutil.copy2(artifact / name, destination / name)
        # Compact specializes a distinct decoder-ON PE from this exact exported source.
        generated = artifact / f"{STEM}.player.cpp"
        shutil.copy2(generated, destination / generated.name)
        result["generated_cpp_sha256"] = sha(generated)
        return result
    finally:
        run(["git", "worktree", "remove", "--force", str(worktree)], ROOT)


def verified_arm(proof: Path, revision: str, *,
                 allow_complete_distribution_over_proof_tier: bool = False) -> tuple[Path, dict]:
    """Recompute both arm identities from bytes rather than trusting the producer's PASS."""
    record = json.loads((proof / "common-regression.json").read_text(encoding="utf-8"))
    if (record.get("format") != "canonical-export-reproducibility.v2" or record.get("status") != "verified"
            or record.get("differences") != [] or record.get("candidate_commit") != revision
            or record.get("base_commit") != revision):
        raise ValueError("foreign or incomplete canonical proof")
    identities = []
    for name in ("base", "candidate"):
        path = proof / name
        report = json.loads((path / "export-report.json").read_text(encoding="utf-8"))
        src = report["build_inputs"]["source_revision"]
        if src.get("commit") != revision or src.get("tracked_files_clean") is not True:
            raise ValueError("stale or dirty canonical arm")
        observed = identity(report, path, allow_complete_distribution_over_proof_tier=allow_complete_distribution_over_proof_tier)
        observed["generated_cpp_sha256"] = sha(path / f"{STEM}.player.cpp")
        if observed != record[name]:
            raise ValueError(f"{name} canonical build evidence differs from payload")
        identities.append(observed)
    if identities[0] != identities[1]:
        raise ValueError("independent canonical arms differ")
    return proof / "candidate", identities[1]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--candidate", required=True)
    parser.add_argument("--dxc", required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--allow-over-256-kib", action="store_true")
    args = parser.parse_args()
    if os.name != "nt":
        parser.error("native pinned Windows export is required")
    after = git_sha(args.candidate)
    before = after
    args.out = args.out.resolve()
    args.out.mkdir(parents=True, exist_ok=False)
    result = {"format": "canonical-export-reproducibility.v2", "base_commit": before,
              "candidate_commit": after, "status": "failed"}
    try:
        hosted_jobs = None
        if os.environ.get("GITHUB_ACTIONS") == "true" and after == git_sha("HEAD"):
            from ci.runner_budget import hosted_build_slots
            # A/B use the same measured resource policy and stable checkout path.
            hosted_jobs = hosted_build_slots()
        with tempfile.TemporaryDirectory(prefix="nw11-common-", dir=os.environ.get("RUNNER_TEMP")) as temp:
            # Re-use exactly the same checkout path, but never a build directory.
            worktree = Path(temp) / "source"
            policy = {"hosted_jobs": hosted_jobs} if hosted_jobs is not None else {}
            result["base"] = build_one(before, worktree, args.out / "base", args.dxc,
                                       allow_complete_distribution_over_proof_tier=args.allow_over_256_kib, **policy)
            result["candidate"] = build_one(after, worktree, args.out / "candidate", args.dxc,
                                            allow_complete_distribution_over_proof_tier=args.allow_over_256_kib, **policy)
        result["differences"] = differences(result["base"], result["candidate"])
        result["status"] = "verified" if not result["differences"] else "failed"
    except (OSError, subprocess.CalledProcessError, KeyError, ValueError, RuntimeError) as exc:
        result["error"] = str(exc)
    (args.out / "common-regression.json").write_text(
        json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0 if result["status"] == "verified" else 1


if __name__ == "__main__":
    raise SystemExit(main())
