"""Select the disposable start003 proof only through PR Focused Tests."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools/ci/pr_focused"))


def test_start003_actor_windows(capsys):
    from start003_actor_native import produce

    with capsys.disabled():
        produce()
