"""Temporary reviewed PR275 selector for one exact focused Windows run."""
from pathlib import Path
import sys


def test_rotate_josie_fhd(capsys):
    root = Path(__file__).resolve().parents[2]
    sys.path.insert(0,str(root/'tools/ci/pr_focused'))
    import candy_rotate_native
    with capsys.disabled():
        candy_rotate_native.produce()
