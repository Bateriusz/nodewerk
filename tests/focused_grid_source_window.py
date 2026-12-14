"""Exact disposable hosted Theta Stage A qualification selector."""
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT/relative) for relative in ("tools", "tools/ci", "ci/pr-focused/grid-source-window")]


def test_grid_source_window(capsys):
    import native_proof

    with capsys.disabled():
        native_proof.produce()
