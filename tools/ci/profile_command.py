"""Profile an existing Python CLI or external command without changing its flags."""
import os
from pathlib import Path, PureWindowsPath
import re
import runpy
import subprocess
import sys
from unittest.mock import patch

# Import the same recorder as the tools executing inside run_path.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ci.profiling import has_recorder, label, record_to, stage


def subprocess_stage(command):
    if not isinstance(command, (list, tuple)) or not command:
        return "external"
    name = PureWindowsPath(str(command[0])).stem.lower()
    if name == "cmake":
        return "cmake-build-link" if "--build" in command else "cmake-configure"
    if "--film-capture" in command:
        return "warp-readback"
    return name if re.fullmatch(r"[a-z0-9][a-z0-9_.+-]{0,127}", name) else "external"


def main(args):
    out = Path(os.environ["RUNNER_TEMP"]) / "ci-profile"
    if args and args[0] in ("--exec", "--owned-bootstrap"):
        if len(args) < 3:
            raise ValueError("missing stage or external command to profile")
        target = label(args[1])
        with record_to(out / f"{target}-{os.getpid()}.jsonl"), stage(target, kind="command") as row:
            if args[0] == "--owned-bootstrap":
                if target != "toolchain.bootstrap" or sys.platform != "win32" or os.environ.get("GITHUB_ACTIONS") != "true":
                    raise ValueError("owned bootstrap requires the hosted Windows provisioning route")
                from ci.windows_provision import bootstrap_owner
                from ci.runner_budget import BoundedCommandFailure
                owner, env = bootstrap_owner()
                try:
                    result = owner.call(target, owner.family(), args[2:], cwd=Path.cwd(), env=env, phase="build")
                    code = result.returncode
                except BoundedCommandFailure as exc:
                    row["returncode"] = exc.result.returncode
                    row["status"] = "nonzero"
                    raise
            else:
                code = subprocess.run(args[2:], check=False).returncode
            row["returncode"] = code
            if code:
                row["status"] = "nonzero"
            return code

    script = Path(args[0]).resolve()
    target = label(script.stem)
    sys.argv = [str(script), *args[1:]]
    sys.path.insert(0, str(script.parent))
    original = subprocess.run

    def traced(*argv, **kwargs):
        # Ordinary worker threads have no recorder context. The enclosing
        # logical proof measures their time without changing child results.
        if not has_recorder():
            return original(*argv, **kwargs)
        command = kwargs.get("args", argv[0] if argv else ())
        with stage(subprocess_stage(command), kind="subprocess") as row:
            result = original(*argv, **kwargs)
            row["returncode"] = result.returncode
            if result.returncode:
                row["status"] = "nonzero"
            return result

    with record_to(out / f"{target}-{os.getpid()}.jsonl"), stage(target, kind="command") as row:
        with patch.object(subprocess, "run", traced):
            try:
                runpy.run_path(str(script), run_name="__main__")
            except SystemExit as exc:
                # A proof may deliberately produce a qualified report with exit 2.
                # Preserve the caller's existing policy; the profiler is not a gate.
                row["returncode"] = 0 if exc.code is None else exc.code if isinstance(exc.code, int) else 1
                if row["returncode"]:
                    row["status"] = "nonzero"
                raise
            row["returncode"] = 0
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
