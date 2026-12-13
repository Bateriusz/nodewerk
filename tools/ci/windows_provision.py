"""Own the disjoint hosted Windows provisioners under one cancellation family."""
from __future__ import annotations
import argparse
import math
import os
from pathlib import Path
import sys
import time

try:
    from .runner_budget import OwnedBuilds, build_slots, child_environment, run_independent_owned
except ImportError:
    from runner_budget import OwnedBuilds, build_slots, child_environment, run_independent_owned

TOOLS = ("cmake", "ninja", "llvm", "dxc")
# Containment windows for acquisition, extraction, retries and tool checks.
# Not performance goals. The parent includes its MSVC predecessor and cleanup.
BOOTSTRAP_WORK = 480
BOOTSTRAP_CLEANUP = 30
PROVISION_WORK = 420
PROVISION_CLEANUP = 20
PARENT_MARGIN = 5


def provision_commands(commands, *, cwd, total, owner):
    def task(name, argv):
        def run(slots, family):
            return owner.call(name, family, argv, cwd=cwd,
                              env=child_environment(slots), phase="build")
        return name, "portable-provisioning", run

    return run_independent_owned([task(name, argv) for name, argv in commands],
                                 owner=owner, total=total)


def bootstrap_owner():
    owner = OwnedBuilds(BOOTSTRAP_WORK, BOOTSTRAP_WORK, BOOTSTRAP_WORK, BOOTSTRAP_CLEANUP)
    env = dict(os.environ)
    env["NW_CI_PROVISION_WORK_END"] = str(owner.work_end)
    return owner, env


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--receipt-root", required=True, type=Path)
    parser.add_argument("--repo-root", required=True, type=Path)
    parser.add_argument("--tools-root", required=True, type=Path)
    parser.add_argument("--cache-root")
    parser.add_argument("--pwsh", required=True, type=Path)
    parser.add_argument("--skip-llvm", action="store_true")
    parser.add_argument("--profile", action="store_true")
    args = parser.parse_args()
    if sys.platform != "win32" or os.environ.get("GITHUB_ACTIONS") != "true":
        raise RuntimeError("owned provisioning requires hosted Windows")
    receipt = args.receipt_root.resolve(strict=True)
    root = args.repo_root.resolve(strict=True)
    if (receipt.parent != Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
            or not receipt.name.startswith("nw01-provision-") or any(receipt.iterdir())):
        raise ValueError("invalid or occupied provisioning scratch")
    parent_end = float(os.environ["NW_CI_PROVISION_WORK_END"])
    remaining = min(PROVISION_WORK, parent_end - time.monotonic() - PROVISION_CLEANUP - PARENT_MARGIN)
    if not math.isfinite(remaining) or remaining <= 0:
        raise RuntimeError("bootstrap predecessor exhausted provisioning work allowance")
    owner = OwnedBuilds(remaining, remaining, remaining, PROVISION_CLEANUP)
    commands = []
    for name in TOOLS:
        if name == "llvm" and args.skip_llvm:
            continue
        argv = [str(args.pwsh), "-NoLogo", "-NoProfile", "-NonInteractive", "-File",
                str(root / "tools/nw01/bootstrap-windows.ps1"),
                "-RepoRoot", str(root), "-ToolsRoot", str(args.tools_root),
                "-Ci", "-ProvisionOnly", name, "-ProvisionReceipt", str(receipt / (name + ".json"))]
        if args.cache_root:
            argv += ["-DownloadCacheRoot", args.cache_root]
        if args.profile:
            argv += ["-ProfileTimings"]
        commands.append(("toolchain/" + name, argv))
    provision_commands(commands, cwd=root, total=build_slots(), owner=owner).require_success()
    if not all((receipt / (name + ".json")).is_file()
               for name in TOOLS if name != "llvm" or not args.skip_llvm):
        raise RuntimeError("incomplete provisioning receipts")


if __name__ == "__main__":
    main()
