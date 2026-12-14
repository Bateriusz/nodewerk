"""Opt-in fixed Windows proof. Ordinary portable pytest does not collect it."""
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT/'tools'),str(ROOT/'tools/ci')]


def test_fixed_retained_composition(capsys):
    from retained_composition_focused import run_focused
    with capsys.disabled():
        run_focused(ROOT/'build/pr-focused/evidence/retained-composition-r3')
