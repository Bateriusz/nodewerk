"""Narrow PR #47 generated-input selection and the frozen producer contract."""
from __future__ import annotations

import json
import re
import subprocess

REPO = "Bateriusz/nodewerk"
BRANCH = "dot/NW-12A-neon-breach"
KIND = "nw12a_side_proof.v1"
_SHA = re.compile(r"[0-9a-f]{40}")
_SHA256 = re.compile(r"[0-9a-f]{64}")
ADMISSION = "ci/nw12a-hosted-admission.v1.json"
_TARGET_FILES = {
    "CMakeLists.txt", "CMakePresets.json", ".github/workflows/ci.yml",
    "ci/impact-map.v1.json", "ci/test-ownership.v1.json", "ci/required-portable-nodes.txt",
    "ci/portable-platform-skips.json", "tools/ci/product_plan.py", "tools/ci/payload.py",
    "tools/ci/wait_oracle.py", "tools/ci/nw12a_producer_plan.py",
    "tools/ci/nw12a_producer.py", "tools/ci/nw12a_runtime.py", "tools/ci/nw12a_warp_probe.cpp",
    "tools/ci/nw12a_delivery_guard.py", "tools/ci/nw12a_verdict.py", "tools/ci/nw12a_verdict_entry.py",
    "tools/ci/nw12a_verdict_bootstrap.py", "tools/ci/nw12a_side_archive.py", "tools/ci/nw12a_side_verify.py",
    "tools/ci/nw12a_archive_authority.py",
    "tools/audio_demo.py", "tools/audio_demo_capture.py", "tools/audio_song.py",
    "tools/nw03_compiler.py", "tools/nw05_export.py", "tools/nw05_optimizer.py",
    "tools/nw06_export.py", "tools/nwp_package.py", "benchmarks/toolchain-manifest.v1.json",
}
_TARGET_PREFIXES = (
    "fixtures/nw12a/", "tests/test_nw12a_", "cmake/", ".github/actions/windows-build/",
    "src/player/", "src/package/", "src/audio/", "src/graph/", "tools/nw01/",
)


def prospect(*, raw: dict, event: str, plan: dict, ordered_parents: tuple[str, ...]) -> dict | None:
    """Only any authenticated current Ready event on the specifically enrolled PR can select the role."""
    if (event != "pull_request" or not isinstance(raw, dict)
            or raw.get("repository", {}).get("full_name") != REPO or raw.get("number") != 47):
        return None
    pr = raw.get("pull_request", {})
    base, head = pr.get("base", {}), pr.get("head", {})
    if raw.get("action") != "ready_for_review":
        return None
    parents = (base.get("sha"), head.get("sha"))
    if (pr.get("number") != 47 or base.get("ref") != "main" or head.get("ref") != BRANCH
            or base.get("repo", {}).get("full_name") != REPO or head.get("repo", {}).get("full_name") != REPO
            or not all(type(sha) is str and _SHA.fullmatch(sha) for sha in parents)
            or ordered_parents != parents or plan.get("base") != parents[0]
            or plan.get("event") != event):
        raise ValueError("NW12A requires the exact same-repository two-parent Ready integration")
    paths = plan.get("paths")
    if type(paths) is not list or any(type(p) is not str for p in paths):
        raise ValueError("missing independently reconstructed NW12A touched-path set")
    # This descriptor makes required scope observable; it doesn't enable a
    # native campaign, equivalence claim, upload, or bypass a failed stock job.
    delivery = plan.get("delivery")
    if delivery not in ("none", "examples"):
        raise ValueError("NW12A only accepts the existing none or examples delivery profile")
    if not (delivery == "examples" or plan.get("routing_error") or any(
        p in _TARGET_FILES or p.startswith(_TARGET_PREFIXES) for p in paths
    )):
        return None
    return {"role": KIND, "pr": 47, "head": parents[1], "required": True, "delivery": delivery}


def exact_hosted_budget(plan: dict, phase: str) -> int:
    """A missing reviewed measured input blocks before an attempted Windows operation."""
    if phase not in {"producer", "runtime"}:
        raise ValueError("unrecognized NW12A hosted phase")
    revision = plan.get("revision")
    if type(revision) is not str or not _SHA.fullmatch(revision):
        raise ValueError("wrong NW12A calibration source")
    try:
        # Fixed path of a reviewed entry in the exact tested checkout. No
        # environment override, stale worktree file, or default seconds.
        raw = subprocess.check_output(
            ("git", "--no-replace-objects", "show", f"{revision}:{ADMISSION}"),
            stderr=subprocess.PIPE, timeout=5,
        )
    except subprocess.CalledProcessError:
        raise ValueError("NW12A_WINDOWS_CALIBRATION_PENDING: no reviewed current Windows budget") from None
    value = json.loads(raw)
    if (not isinstance(value, dict) or set(value) != {"role", "producer_seconds", "runtime_seconds", "calibration_receipt_sha256"}
            or value["role"] != KIND or any(type(value[f"{part}_seconds"]) is not int
                                             or not 1 <= value[f"{part}_seconds"] <= 900
                                             for part in ("producer", "runtime"))
            or type(value["calibration_receipt_sha256"]) is not str
            or not _SHA256.fullmatch(value["calibration_receipt_sha256"])):
        raise ValueError("invalid or unreviewed NW12A producer calibration record")
    # No approved calibration file exists; the later measured adoption must
    # validate exact recipe/inputs/time receipt and supply an independent cap.
    return value[f"{phase}_seconds"]


def exact_producer_budget(plan: dict) -> int:
    return exact_hosted_budget(plan, "producer")
