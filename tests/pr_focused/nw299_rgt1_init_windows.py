"""Explicit Focused selector only; not collected by broad/mandatory CI."""

import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools/ci/pr_focused"))
from neutral_rgt1_init_windows import run


def test_neutral_rgt1_init():
    # The stock dispatcher deliberately owns this private result root.
    output = ROOT / "build/pr-focused/evidence/neutral-rgt1-init"
    if sys.platform != "win32" or os.environ.get("GITHUB_JOB") != "focused-tests":
        raise RuntimeError("the neutral INIT probe requires its authenticated Windows selector")
    run(output)
