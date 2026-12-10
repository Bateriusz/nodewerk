"""Materialize an exact sibling checkout for a source-sensitive CI proof."""
from pathlib import Path
import argparse
import json
import os
import re
import subprocess


OID = re.compile(r"[0-9a-f]{40}")


def git(repo: Path, *args: str) -> str:
    return subprocess.check_output(["git", "-C", str(repo), *args], text=True).strip()


def create(repo: Path, target: Path, revision: str, tree: str) -> None:
    repo, target = repo.resolve(), target.resolve()
    if not OID.fullmatch(revision) or not OID.fullmatch(tree):
        raise ValueError("an exact commit and tree ID are required")
    if git(repo, "rev-parse", "HEAD") != revision or git(repo, "rev-parse", "HEAD^{tree}") != tree:
        raise ValueError("main checkout does not match the CI plan")
    if target.exists() or target.is_relative_to(repo):
        raise ValueError("the proof requires a fresh worktree outside the shared checkout")
    # Deliberately use the planned commit, not the changed index or local files.
    # No network, new toolchain or staging of the primary workspace is involved.
    git(repo, "-c", "core.autocrlf=false", "worktree", "add", "--detach", "--", str(target), revision)
    if (git(target, "rev-parse", "HEAD") != revision or git(target, "rev-parse", "HEAD^{tree}") != tree
            or git(target, "status", "--porcelain=v1", "--untracked-files=all")):
        raise ValueError("isolated proof worktree is not pristine at the planned commit and tree")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("target", type=Path)
    args = parser.parse_args()
    plan = json.loads(os.environ["PLAN"])
    create(Path.cwd(), args.target, plan["revision"], plan["tree"])


if __name__ == "__main__":
    main()
