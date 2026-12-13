"""Only the explicit authenticated PR Focused Tests selector runs this control.

The file is intentionally not named test_*.py: ordinary portable and Windows
collection does not activate this opt-in real Windows process smoke.
"""
import os
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from ci import bounded_build_smoke


def test_explicit_nw56_windows_process_control(capsys):
    if os.environ.get("GITHUB_ACTIONS") != "true":
        raise ValueError("select this node in Windows PR Focused Tests")
    with capsys.disabled():
        bounded_build_smoke.run(os.environ["GITHUB_SHA"], os.environ["RUNNER_TEMP"])
