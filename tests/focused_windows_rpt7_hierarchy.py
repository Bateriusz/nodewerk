"""Explicit ordinary Studio/WARP proof; never silently skip a missing gate."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools/ci"))


def test_rpt7_hierarchy_post_reload_native(capsys):
    import rpt7_hierarchy_native

    with capsys.disabled():
        rpt7_hierarchy_native.produce()
