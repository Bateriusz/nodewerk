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


def test_explicit_owned_provisioning_failure_retires_nested_windows_children(tmp_path):
    """Real process control through the provisioning scheduler; no tool installation."""
    import time
    import pytest
    from ci import runner_budget, windows_provision
    if sys.platform != "win32" or os.environ.get("GITHUB_ACTIONS") != "true":
        raise ValueError("select this node in Windows PR Focused Tests")
    # Keep the target intentionally finite even if the owner fails.
    ready = tmp_path / "child"
    queued = tmp_path / "queued"
    stalled = ("import pathlib,subprocess,sys,time; "
               "p=subprocess.Popen([sys.executable,'-c','import time; time.sleep(60)']); "
               "pathlib.Path(sys.argv[1]).write_text(str(p.pid)); time.sleep(60)")
    failed = ("import pathlib,sys,time; p=pathlib.Path(sys.argv[1]); "
              "exec('while not p.exists():\\n time.sleep(.01)'); sys.exit(7)")
    def command(name, source, path):
        return name, [sys.executable, "-I", "-S", "-c", source, str(path)]
    owner = runner_budget.OwnedBuilds(20, 15, 15, 5)
    # This explicit negative requires two owned commands, not two pytest workers.
    report = windows_provision.provision_commands([
        command("stalled", stalled, ready), command("failed", failed, ready),
        command("queued", "import pathlib,sys; pathlib.Path(sys.argv[1]).touch()", queued)
    ], cwd=tmp_path, total=2, owner=owner)
    assert [arm.status for arm in report.arms] == ["cancelled", "failed", "not-started"]
    assert ready.exists() and not queued.exists()
    assert report.arms[0].error.result.safe_to_release
    assert report.arms[1].error.result.safe_to_release
    with pytest.raises(RuntimeError, match="command exited 7"):
        report.require_success()


def test_explicit_owned_powershell_executes_script_and_preserves_exit(tmp_path):
    """The actual Job gate must execute PowerShell, not just observe zero exit."""
    import shutil
    import pytest
    from ci import runner_budget
    if sys.platform != "win32" or os.environ.get("GITHUB_ACTIONS") != "true":
        raise ValueError("select this node in Windows PR Focused Tests")
    exe = shutil.which("pwsh")
    assert exe
    script = tmp_path / "owned script.ps1"
    script.write_text(
        "param([string]$Marker, [int]$Code)\n"
        "Set-Content -LiteralPath $Marker -Value 'script-executed'\n"
        "Write-Output 'NW56_PWSH_EXECUTED'\n"
        "exit $Code\n", encoding="utf-8")
    for code in (0, 7):
        marker = tmp_path / ("proof " + str(code) + ".txt")
        owner = runner_budget.OwnedBuilds(20, 15, 15, 5)
        argv = [exe, "-NoLogo", "-NoProfile", "-NonInteractive", "-File", str(script),
                "-Marker", str(marker), "-Code", str(code)]
        if code:
            with pytest.raises(runner_budget.BoundedCommandFailure) as error:
                owner.call("provision/pwsh", owner.family(), argv, cwd=tmp_path,
                           env=runner_budget.child_environment(1), phase="build")
            result = error.value.result
        else:
            result = owner.call("provision/pwsh", owner.family(), argv, cwd=tmp_path,
                                env=runner_budget.child_environment(1), phase="build")
        assert result.returncode == code and result.safe_to_release
        assert marker.read_text(encoding="utf-8").strip() == "script-executed"
        assert b"NW56_PWSH_EXECUTED" in result.tail
