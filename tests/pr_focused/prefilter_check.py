"""Disposable selector; uses the stock exact-source focused dispatcher."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools/ci/pr_focused"))


def test_prefilter_hot_reload_native(capsys):
    import prefilter_native as proof

    with capsys.disabled():
        proof.produce()
