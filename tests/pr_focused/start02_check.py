"""Disposable exact-source Candytron start02 focused observation."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools/ci/pr_focused"))


def test_start02_candidate_actor_and_linked_cues(capsys):
    import start02_native

    with capsys.disabled():
        start02_native.produce()
