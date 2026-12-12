"""Current-source CI recipes for independent Windows build owners.

No arbitrary command or workflow input is accepted. All mutable build roots
are disjoint; runtime execution and receipt verification remain with the
existing workflow owners.
"""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET

from runner_budget import child_environment, run_independent

ROOT = Path(__file__).resolve().parents[2]
NW11_TARGETS = (
    "nw11_capability_probe", "nw11_common_baseline", "nw11_common_analytic",
    "nw11_fallback_common", "nw11_fallback_analytic", "nw11_optional_mesh", "nw11_optional_ray",
)
RUNTIME_NODES = (
    "tests/test_nw05_real_export.py::test_real_pe_export_is_byte_identical_in_clean_directories",
    "tests/test_nw05_real_export.py::test_unused_nw06_runtime_is_absent_from_legacy_real_pe",
    "tests/test_nw05_real_export.py::test_nw12_real_audio_and_silent_export_closure",
    "tests/test_nw09_review_fixes.py::test_real_generated_stateful_player_launches_with_link_metadata",
)


def tool(name):
    result = shutil.which(name)
    if not result:
        raise ValueError(f"missing pinned tool: {name}")
    return result


def command(args, slots):
    print("CI child command: " + subprocess.list2cmdline(args), flush=True)
    subprocess.run(args, cwd=ROOT, env=child_environment(slots), check=True)


def nw11():
    cl, dxc, ninja = (tool(name) for name in ("cl.exe", "dxc.exe", "ninja.exe"))

    def arm(name, slots):
        directory = ROOT / "build" / name
        if directory.exists():
            raise ValueError(f"expected a fresh NW-11 build root: {directory}")
        command(["cmake", "-S", "src/nw11", "-B", str(directory), "-G", "Ninja",
                 "-DCMAKE_BUILD_TYPE=Release", f"-DCMAKE_CXX_COMPILER={cl}",
                 f"-DCMAKE_MAKE_PROGRAM={ninja}", f"-DNW11_DXC_EXECUTABLE={dxc}",
                 "-DNW_CI_NW11_BOUNDED_LINKS=ON"], slots)
        command(["cmake", "--build", str(directory), "--target", *NW11_TARGETS,
                 "--parallel", str(slots)], slots)

    run_independent([(name, lambda slots, name=name: arm(name, slots))
                     for name in ("nw11-experiments", "nw11-rebuild")], max_workers=2)


def package_fixtures():
    target = "nw_package_player_fixture"
    toolchain = ROOT / "cmake/toolchains/msvc-x64.cmake"

    def arm(mode, slots):
        directory = ROOT / "build" / f"nw08a-{mode}"
        if directory.exists():
            raise ValueError(f"expected a fresh package fixture build: {directory}")
        frozen = "ON" if mode == "frozen" else "OFF"
        command(["cmake", "-S", ".", "-B", str(directory), "-G", "Ninja",
                 f"-DCMAKE_TOOLCHAIN_FILE={toolchain}", "-DCMAKE_BUILD_TYPE=MinSizeRel",
                 "-DNW_BUILD_PROFILE=release", "-DNW_ENFORCE_PINNED_TOOLCHAIN=ON",
                 "-DNW_ENABLE_CRT_ELIMINATION_EXPERIMENT=OFF", "-DNW_USE_INBOX_UCRT=ON",
                 "-DNW07_CAPTURE_CONTROLS=OFF", f"-DNW05_FROZEN_EMBEDDED_SPECIALIZATION={frozen}",
                 f"-DNW_CI_SINGLE_LINK_TARGET={target}", f"-DNW_CI_SINGLE_LINK_THREADS={slots}"], slots)
        command(["cmake", "--build", str(directory), "--target", target,
                 "--parallel", str(slots)], slots)
        if not (directory / "staging/package_player/nw_package_player_fixture.exe").is_file():
            raise ValueError(f"missing package fixture: {mode}")

    run_independent([(mode, lambda slots, mode=mode: arm(mode, slots))
                     for mode in ("generic", "frozen")], max_workers=2)


def runtime_smoke(examples, dxc):
    # All four pytest nodes run build-only with private scratch/build state.
    # Their named artifact destinations are distinct; the existing manifest,
    # payload seal and runtime consumer still check the complete bundle.
    for name in ("NW05_REAL_PLAYER_TEMPLATE", "NW05_RUNTIME_BUNDLE_OUTPUT",
                 "NW09_REAL_PLAYER_BUILD_OUTPUT", "NW09_REQUIRE_REAL_PLAYER"):
        if not os.environ.get(name):
            raise ValueError(f"missing runtime-smoke build environment: {name}")
    if os.environ.get("NW05_RUNTIME_BUNDLE_INPUT") or os.environ.get("NW09_REAL_PLAYER_RUNTIME_INPUT"):
        raise ValueError("runtime execution is not eligible for the build-only pool")
    scratch = Path(os.environ["RUNNER_TEMP"]) / "runtime-smoke-parallel"
    scratch.mkdir(exist_ok=False)

    def test(node, index, slots):
        xml = scratch / f"result-{index}.xml"
        command([sys.executable, "-m", "pytest", "-v", node,
                 "--basetemp", str(scratch / f"test-{index}"), "--junitxml", str(xml)], slots)
        cases = ET.parse(xml).getroot().findall(".//testcase")
        if (len(cases) != 1 or any(cases[0].find(tag) is not None
                                    for tag in ("failure", "error", "skipped"))):
            raise ValueError(f"required runtime build test did not pass exactly once: {node}")

    tasks = [(node.split("::")[-1], lambda slots, node=node, index=index: test(node, index, slots))
             for index, node in enumerate(RUNTIME_NODES)]
    tasks.append(("nw09-engine-examples", lambda slots: command(
        [sys.executable, "tools/nw09_ci_examples.py",
         "--player-template", os.environ["NW05_REAL_PLAYER_TEMPLATE"],
         "--output-dir", str(examples), "--dxc", dxc, "--skip-smoke-launch", "--engine-only"], slots)))
    # Start the expensive audio and export-reproducibility checks together.
    tasks = [tasks[2], tasks[0], tasks[1], tasks[3], tasks[4]]
    run_independent(tasks, max_workers=2)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("recipe", choices=("nw11", "package-fixtures", "runtime-smoke"))
    parser.add_argument("--examples", type=Path)
    parser.add_argument("--dxc")
    args = parser.parse_args()
    if os.name != "nt" or os.environ.get("GITHUB_ACTIONS") != "true":
        parser.error("independent build recipes require hosted Windows")
    if args.recipe == "nw11":
        nw11()
    elif args.recipe == "package-fixtures":
        package_fixtures()
    else:
        if args.examples is None or not args.dxc:
            parser.error("runtime-smoke requires --examples and --dxc")
        runtime_smoke(args.examples, args.dxc)


if __name__ == "__main__":
    main()
