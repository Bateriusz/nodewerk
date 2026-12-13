"""Explicit NW-57 candidate delivery test, not part of routine CI.

Run through PR Focused Tests on Windows; the existing evidence collector
retains a complete candidate ZIP only after the actual packaged runtime
passes the smoke. No GPU or WARP execution.
"""
from pathlib import Path
import os
import sys
import tempfile

import pytest

NW_CI_REQUIRED_RUNNER = "windows"

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from ci import studio_distribution as delivery


def test_portable_studio_candidate_archive():
    if os.name != "nt":
        pytest.skip("actual pinned Windows toolchain required")
    assert os.environ.get("GITHUB_ACTIONS") == "true"
    runner_temp = Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
    evidence = ROOT / "build/pr-focused/evidence"
    # Short Windows native build paths; install/readback deliberately use
    # a directory containing spaces. No developer tree in the retained ZIP.
    with tempfile.TemporaryDirectory(prefix="nw57-", dir=runner_temp) as directory:
        candidate = delivery.build_candidate(Path(directory) / "build", evidence)
    receipt = delivery.runtime.read_json((candidate / "studio-candidate-receipt.json").read_bytes())
    archive = candidate / receipt["archive"]
    assert delivery.sha(archive) == receipt["archive_sha256"]
    assert receipt["smoke"]["actual_tk_window"] is True
    assert receipt["smoke"]["native_host_started"] is True
    assert receipt["smoke"]["actual_gpu_preview"] is False
    assert receipt["publication_readiness"] is False
