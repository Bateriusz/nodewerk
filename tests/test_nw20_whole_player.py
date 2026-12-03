"""Portable native frame-plan contract. No WARP or physical GPU is claimed."""
import os
from pathlib import Path
import shutil
import subprocess

import pytest

ROOT = Path(__file__).resolve().parents[1]
SOURCES = (
    "tests/nw20_whole_player.cpp", "src/player/package_player.cpp",
    "src/player/package_loader.cpp", "src/player/diagnostics.cpp",
    "src/player/capability_requirements.cpp", "src/player/capability_check.cpp",
    "src/player/player_instrumentation.cpp", "src/player/resource_plan.cpp",
    "src/player/embedded_package.cpp", "src/platform/win32_window.cpp",
    "src/package/nwp_format.cpp",
)


def test_native_whole_film_cue_ranges(tmp_path):
    cxx = shutil.which("c++") or shutil.which("clang++")
    if os.name == "nt" or not cxx:
        pytest.skip("portable host test; the Windows delivery uses its own native target")
    binary = tmp_path / "whole-planner"
    subprocess.run([cxx, "-std=c++20", "-O1", "-DNW_PROFILE_DEV=1",
                    "-ffunction-sections", "-fdata-sections", "-Wl,--gc-sections",
                    "-I", "src", "-I", "src/player", "-I", "src/package",
                    "-I", "src/platform", *SOURCES, "-o", str(binary)], cwd=ROOT, check=True)
    subprocess.run([str(binary), "fixtures/nw04/compute_display.nwp"], cwd=ROOT, check=True)
