"""Portable structure/CLI contract. This is not a GPU execution fixture."""
from pathlib import Path
import shutil
import subprocess

ROOT = Path(__file__).resolve().parents[1]


def test_sidecar_and_comparison_contract(tmp_path):
    cxx = shutil.which("c++") or shutil.which("clang++") or shutil.which("cl")
    assert cxx, "NW-23 portable parser requires a C++20 host compiler"
    exe = tmp_path / "cube-contract.exe"
    src = ROOT / "tests/nw23_cube_cli.cpp"
    if Path(cxx).stem.lower() == "cl":
        flags = ["/nologo", "/std:c++20", "/EHsc", f"/I{ROOT / 'src'}", str(src), f"/Fe:{exe}"]
    else:
        flags = ["-std=c++20", "-Wall", "-Wextra", "-Wshadow", "-Werror", "-pedantic",
                 "-I", str(ROOT / "src"), str(src), "-o", str(exe)]
    subprocess.run([cxx, *flags], cwd=tmp_path, check=True)
    subprocess.run([str(exe)], check=True)
