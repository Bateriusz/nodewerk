"""The explicitly selected, authenticated Theta Counterorbit readback."""

import os
from pathlib import Path
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "tools/ci")]
import theta_counterorbit_native as witness


@pytest.mark.skipif(sys.platform != "win32" or os.environ.get("GITHUB_ACTIONS") != "true",
                    reason="requires the explicit exact-source Windows focused runner")
def test_counterorbit_motion_windows():
    witness.run((ROOT / "build/pr-focused/evidence" / witness.EVIDENCE).resolve())


@pytest.mark.skipif(sys.platform != "win32" or os.environ.get("GITHUB_ACTIONS") != "true",
                    reason="requires the explicit exact-source Windows focused runner")
def test_subtractive_fades_current_source_windows():
    import theta_subtract_native

    theta_subtract_native.produce()
