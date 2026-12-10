from pathlib import Path
import shutil
import subprocess

import pytest

ROOT = Path(__file__).resolve().parents[1]


def test_whole_film_playback_transport(tmp_path):
    cxx = shutil.which("c++") or shutil.which("clang++") or shutil.which("g++")
    if cxx is None:
        pytest.skip("portable C++20 compiler unavailable")
    executable = tmp_path / "whole-playback"
    subprocess.run(
        [cxx, "-std=c++20", "-Wall", "-Wextra", "-Wshadow", "-Werror", "-pedantic",
         "-I", str(ROOT / "src"), str(ROOT / "tests" / "nw20_whole_playback.cpp"),
         "-o", str(executable)],
        check=True,
    )
    subprocess.run([str(executable)], check=True)
