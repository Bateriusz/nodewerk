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


def test_private_focused_worker_scratch(tmp_path):
    """Independent CPU-only companion; no toolchain or shared mutable output."""
    import tempfile
    worker = os.environ.get("PYTEST_XDIST_WORKER")
    if worker:
        assert Path(tempfile.gettempdir()).resolve().is_relative_to(Path(os.environ["RUNNER_TEMP"]).resolve())
        assert Path(tempfile.gettempdir()).name.startswith("popen-") or worker in str(Path(tempfile.gettempdir()))
        assert os.environ["NW_CI_CPU_SLOTS"] == "1"
    marker = tmp_path / "private.txt"
    marker.write_text("focused-private", encoding="utf-8")
    assert marker.read_text(encoding="utf-8") == "focused-private"
