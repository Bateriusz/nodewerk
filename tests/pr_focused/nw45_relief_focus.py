"""Exact-source Windows relief observation through the existing focused route."""
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[2]
sys.path[:0]=[str(ROOT/"tools"),str(ROOT/"tools/ci"),str(ROOT/"tools/ci/pr_focused")]

from nw45_relief_native import produce


def test_two_changed_neutral_programs_windows(tmp_path, capsys):
    with capsys.disabled():
        produce(tmp_path)
