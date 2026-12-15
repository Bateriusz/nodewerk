"""One disposable, explicitly selected Windows preview observation."""
from pathlib import Path
import sys


def test_neutral_v12_preview(monkeypatch):
    tools = Path(__file__).resolve().parents[2] / "tools"
    monkeypatch.syspath_prepend(str(tools / "ci/pr_focused"))
    from theta_v12_native import produce
    produce()
