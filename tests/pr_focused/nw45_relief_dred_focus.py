"""Explicit WARP removal observation; never ordinary qualification."""
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[2]
sys.path[:0]=[str(ROOT/"tools"),str(ROOT/"tools/ci"),str(ROOT/"tools/ci/pr_focused")]

from nw45_relief_dred import produce


def test_archived_ordinary_dred_windows(tmp_path, capsys):
    with capsys.disabled():
        produce(tmp_path)
