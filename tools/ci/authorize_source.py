"""Run in the trusted control checkout, before loading anything from a delivery revision."""
import json
from pathlib import Path
import re
import subprocess
import sys

MARKER = "ci/product-ci-contract.v1.json"
REQUIRED = (MARKER, "tools/ci/product_plan.py", "tools/ci/payload.py", ".github/actions/windows-build/action.yml",
            "ci/production-targets.v1.json", "tools/ci/production_targets.py", "tools/ci/wait_oracle.py",
            "tools/ci/cpu_reference.py", "tools/ci/native_production.py", "tools/ci/portable_tests.py",
            "tools/ci/release_inputs.py",
            "ci/native-harness-nodes.txt", "ci/required-portable-nodes.txt")
PROFILE_FILES = {"work-graphs": ("tools/ci/checked_worktree.py",)}

def authorize(source, *, profile=None, run=subprocess.run):
    if not re.fullmatch("[0-9a-f]{40}",source): raise ValueError("delivery requires a full lowercase commit SHA")
    def git(*args):
        return run(["git",*args],capture_output=True,text=True)
    resolved=git("rev-parse","--verify",source+"^{commit}")
    if resolved.returncode or resolved.stdout.strip()!=source or git("merge-base","--is-ancestor",source,"refs/remotes/origin/main").returncode:
        raise ValueError("delivery source must be an exact commit reachable from trusted main")
    required = (*REQUIRED, *PROFILE_FILES.get(profile, ()))
    listing=git("ls-tree","-r",source,"--",*required)
    paths={line.split("\t",1)[1] for line in listing.stdout.splitlines() if line.startswith("100644 blob ") and "\t" in line}
    if listing.returncode or paths!=set(required):
        raise ValueError("revision predates the supported product-CI delivery contract; use the retained immutable artifact from that historical run or select a migrated main revision")
    marker=git("show",source+":"+MARKER)
    if marker.returncode or json.loads(marker.stdout)!={"format":"nodewerk-product-ci","version":1,"control":"source-bound-parallel-production-v1"}:
        raise ValueError("incompatible delivery contract; use a supported main revision")
    if profile == "production":
        native = git("show",source+":tools/ci/native_production.py")
        if native.returncode or '"--build-only"' not in native.stdout:
            raise ValueError("revision predates build-only production delivery; use its retained immutable artifact")
if __name__=="__main__":authorize(sys.argv[1], profile=sys.argv[2])
