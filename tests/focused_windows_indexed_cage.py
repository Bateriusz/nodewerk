"""Explicit stock Windows reader proof for the neutral indexed cage."""

from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools/ci"))


def test_indexed_cage_direct_linked_native(capsys):
    import indexed_cage_native

    with capsys.disabled():
        indexed_cage_native.produce()
