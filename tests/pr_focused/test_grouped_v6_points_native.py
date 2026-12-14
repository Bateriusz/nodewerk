"""Explicit native qualification for the neutral grouped two-point-light pair."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools/ci/pr_focused"))

from grouped_v6_points_native import produce


def test_grouped_v6_two_points_windows(capsys):
    with capsys.disabled():
        produce()
