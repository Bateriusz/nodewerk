"""Disposable neutral ordered quad-fracture focused proof."""
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[2]/"tools/ci/pr_focused"))


def test_ordered_quad_fracture_neutral_native(capsys):
    import quad_fracture_native

    with capsys.disabled():
        quad_fracture_native.produce()
