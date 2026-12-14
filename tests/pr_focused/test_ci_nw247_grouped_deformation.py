"""Temporary exact NW-247 native WARP singleton."""
from pathlib import Path
import sys

import pytest


@pytest.mark.skipif(sys.platform != "win32", reason="Windows hosted WARP qualification")
def test_nw247_grouped_deformation_windows():
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools/ci/pr_focused"))
    try:
        import nw247_grouped_native
        nw247_grouped_native.produce()
    finally:
        sys.path.pop(0)
