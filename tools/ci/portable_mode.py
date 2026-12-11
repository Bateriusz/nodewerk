"""Select the portable protocol from the authenticated source, never fallback on a defect."""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import subprocess

from authorize_source import authorize

MARKER = "ci/portable-execution.v2.json"
V2 = {"schema": "nodewerk-portable-execution", "version": 2,
      "control": "fixed-three-shards-attempt-bound-v2"}
LAST_LEGACY = "a875904884f52fc455e301bd6efb0287c161e6c7"


def git(*args):
    return subprocess.run(["git", *args], check=False, text=True, capture_output=True)


def closed_marker(raw):
    def unique(pairs):
        values = {}
        for key, value in pairs:
            if key in values:
                raise ValueError(f"duplicate portable protocol key: {key}")
            values[key] = value
        return values

    candidate = json.loads(raw, object_pairs_hook=unique)
    return (isinstance(candidate, dict) and candidate == V2
            and all(type(candidate[key]) is type(value) for key, value in V2.items()))



def decide(source, *, trusted_historical, profile, run=git, source_authorize=authorize):
    if not re.fullmatch(r"[0-9a-f]{40}", source):
        raise ValueError("portable mode requires an exact full SHA")
    if trusted_historical:
        source_authorize(source, profile=profile)
    tree = run("ls-tree", source, "--", MARKER)
    if tree.returncode:
        raise ValueError("portable protocol marker source is unavailable")
    if tree.stdout:
        m = re.fullmatch(r"100644 blob [0-9a-f]{40}\t" + re.escape(MARKER) + r"\n?", tree.stdout)
        marker = run("show", source + ":" + MARKER) if m else None
        if marker is None or marker.returncode or not closed_marker(marker.stdout):
            raise ValueError("malformed or unsupported portable protocol marker")
        return "v2"
    if (trusted_historical and run("merge-base", "--is-ancestor", LAST_LEGACY,
                                   "refs/remotes/origin/main").returncode == 0
            and run("merge-base", "--is-ancestor", source, LAST_LEGACY).returncode == 0):
        return "v1"
    raise ValueError("current portable source lacks its exact v2 protocol marker")


def main():
    env = os.environ
    requested = env.get("NW_PORTABLE_SOURCE")
    is_legacy_route = (bool(requested) and env["GITHUB_REF"] == "refs/heads/main"
                       and env["GITHUB_EVENT_NAME"] == "workflow_dispatch"
                       and env.get("NW_PORTABLE_CANDIDATE") != "true"
                       and env.get("NW_PORTABLE_NATIVE_REFERENCE") != "true"
                       and env.get("NW_PORTABLE_PROFILE") not in {"", "clean-system", "film-native"}
                       and "/.github/workflows/artifact-delivery.yml@" in env["GITHUB_WORKFLOW_REF"])
    mode = decide(requested or env["GITHUB_SHA"], trusted_historical=is_legacy_route,
                  profile=env.get("NW_PORTABLE_PROFILE"))
    with Path(env["GITHUB_OUTPUT"]).open("a", encoding="utf-8") as stream:
        print(f"mode={mode}", file=stream)


if __name__ == "__main__":
    main()
