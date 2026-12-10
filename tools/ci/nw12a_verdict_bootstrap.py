#!/usr/bin/env python3
"""Run only independently reviewed tested-tree verifier modules after snapshot recheck."""
from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

# Snapshot bootstrap itself and authority bytes are authenticated by the
# inline trusted workflow launcher before this script gets control.
ROOT_PATHS = (
    "ci/nw12a-hosted-admission.v1.json", "tools/ci/nw12a_archive_authority.py",
    "tools/ci/nw12a_verdict_bootstrap.py",
    "tools/ci/nw12a_verdict_entry.py", "tools/ci/nw12a_verdict.py",
    "tools/ci/nw12a_side_archive.py", "tools/ci/nw12a_side_verify.py", "tools/ci/wait_oracle.py",
    "tools/nwp_package.py", "tools/nwp_raster.py", "tools/nwp_raster_multipart.py", "tools/nwp_retained.py",
    "tools/nw06_multipart_layout.py", "tools/nw06_retained_layout.py", "tools/film_scene_table.py", "tools/film_surface_screen.py",
    "tools/offline_shader_pack.py", "tools/audio_song.py", "tools/dependency_check.py",
    "tools/audio_demo.py", "tools/audio_demo_capture.py", "tools/ci/nw12a_warp_probe.cpp",
    "fixtures/nw12a/PLAY-NEON-BREACH.cmd", "fixtures/nw12a/README.txt",
    "fixtures/nw12a/story.json", "fixtures/nw12a/development-score.json", "fixtures/nw12a/finale.txt", "fixtures/nw12a/glyphs.txt",
    "fixtures/nw12a/hotel_echo.nwgraph", "fixtures/nw12a/neon_breach.nwgraph",
    "fixtures/nw12a/orbit_atlas.nwgraph", "fixtures/nw12a/portal_particles.nwgraph",
    "fixtures/nw12a/neon_breach_instances.hlsl", "fixtures/nw12a/neon_breach_scene.hlsli",
    "fixtures/nw12a/neon_breach_scene_vs.hlsl", "fixtures/nw12a/neon_breach_scene_ps.hlsl",
    "fixtures/nw12a/neon_breach_tonemap.hlsl",
)


def launch(*, snapshot_tree, recheck_snapshot, token: str, plan: dict, git_exe: Path) -> None:
    source_checkout = Path(os.environ["GITHUB_WORKSPACE"]).resolve(strict=True)
    runner_temp = Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
    if runner_temp.is_relative_to(source_checkout) or source_checkout.is_relative_to(runner_temp):
        raise ValueError("NW12A snapshot must stay outside the mutable checkout")
    with tempfile.TemporaryDirectory(prefix="nw12a-linux-verdict-", dir=runner_temp) as owned:
        root = Path(owned)
        snapshot, evidence = root / "reviewed-tree", root / "downloaded-evidence"
        receipt = snapshot_tree(git_executable=git_exe, object_directory=source_checkout / ".git/objects",
                                revision=plan["revision"], tree=plan["tree"], enrolled_paths=ROOT_PATHS,
                                destination=snapshot, checkout_root=source_checkout, evidence_root=evidence)
        try:
            recheck_snapshot(snapshot, receipt, revision=plan["revision"], tree=plan["tree"],
                             enrolled_paths=ROOT_PATHS)
            env = {name: os.environ[name] for name in (
                "PLAN", "GITHUB_REPOSITORY", "GITHUB_EVENT_NAME", "GITHUB_RUN_ID", "GITHUB_RUN_ATTEMPT",
                "NW12A_GENERATED_ID", "NW12A_GENERATED_DIGEST",
            )}
            # The only recipient of the scoped API credential is the isolated,
            # rechecked entry point. Checkout/artifact paths are never import paths.
            subprocess.run([sys.executable, "-I", "-B", "-S", str(snapshot / "tools/ci/nw12a_verdict_entry.py"),
                            str(snapshot), str(evidence)], cwd=root, env={**env, "GH_TOKEN": token},
                           check=True, timeout=420)
        finally:
            # Authoritative files are non-writable during execution; return
            # ownership only for cleanup after the isolated verifier exits.
            for parent, _, names in os.walk(snapshot):
                folder = Path(parent)
                folder.chmod(0o700)
                for name in names:
                    path = folder / name
                    if not path.is_symlink():
                        path.chmod(0o600)
