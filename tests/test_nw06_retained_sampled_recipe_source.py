"""Explicit Windows material 15704 reproduction on the authenticated focused route."""
import os
from pathlib import Path
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.skipif(sys.platform != "win32" or os.environ.get("GITHUB_ACTIONS") != "true",
                    reason="requires the explicit authenticated Windows material source witness")
def test_material_receiver_windows():
    sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "tools/ci")]
    from retained_sampling_focused import run_focused

    run_focused((ROOT / "build/pr-focused/evidence/retained-sampled-material").resolve())
