"""Explicit authenticated neutral Windows proof outside portable collection."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools/ci"))


def test_subtractive_common_native_readback(capsys):
    import screen_layer_subtract_native

    with capsys.disabled():
        screen_layer_subtract_native.produce()
