"""Disposable CPU-only focused selector."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools/ci"))


def test_linked_cpu_package(capsys):
    import linked_cpu
    with capsys.disabled():
        linked_cpu.produce()
