"""Disposable exact-source Candytron start01 focused observation."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools/ci/pr_focused"))


def test_start01_candidate_two_lights_and_linked_cues(capsys):
    import start01_native

    with capsys.disabled():
        start01_native.produce()
