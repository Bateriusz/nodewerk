"""Disposable PR272 source14 proof; selected only by the explicit dispatcher."""
from pathlib import Path
import sys


def test_ordered_shell_native(capsys):
    root = Path(__file__).resolve().parents[2]
    sys.path.insert(0, str(root / "tools/ci/pr_focused"))
    import theta_stageb_native
    with capsys.disabled():
        theta_stageb_native.produce()
