"""Explicit disposable selector for the ordinary Theta Grid FHD comparison."""
import os
from pathlib import Path
import runpy
import sys

import pytest


@pytest.mark.skipif(sys.platform != "win32" or not os.environ.get("NW_CI_CONTEXT"),
                    reason="explicit authenticated Windows focused selector only")
def test_theta_stagec_ordinary_grid():
    root = Path(__file__).resolve().parents[2]
    proof = root / "tools/ci/pr_focused/theta_stagec/producer.py"
    runpy.run_path(str(proof))["produce"]()
