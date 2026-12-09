"""Portable real CMake/Ninja checks of the hosted pre-project configure boundary."""

import hashlib
from pathlib import Path
import shutil
import subprocess

import pytest


ROOT = Path(__file__).resolve().parents[1]
PIN = Path("benchmarks/toolchain-manifest.v1.json")
AUTHORITY = "NW_HOSTED_CONFIGURE_AUTHORITY"
PIN_SHA = "NW_HOSTED_CONFIGURE_PIN_SHA256"
MARKER = "current-source-v1"
SIDECAR = ".nw-hosted-configure-v1"
EXPECTED_PROJECT = "project(nodewerk VERSION 0.1.0 LANGUAGES CXX)"


def _fixture(tmp_path, role="clang-a"):
    source, binary = tmp_path / "source", tmp_path / role
    binary.mkdir()
    (source / "cmake/toolchains").mkdir(parents=True)
    # Inert stand-ins at the exact source-owned paths; no compiler is invoked.
    for name in ("clang-cl-x64.cmake", "msvc-x64.cmake"):
        (source / "cmake/toolchains" / name).write_bytes(b"# No-language fixture.\n")
    (source / PIN.parent).mkdir()
    tracked = (ROOT / PIN).read_bytes()
    (source / PIN).write_bytes(tracked)
    module = (ROOT / "cmake/ToolchainManifest.cmake").read_text(encoding="utf-8")
    parser, live_tool_checks, _ = module.partition("function(nw_report_toolchain_drift drift_msg)")
    assert live_tool_checks
    # Keep the actual manifest-to-cache parser, but never perform its live-tool
    # checks in this intentionally no-language portable CMake fixture.
    (source / "cmake/ToolchainManifest.cmake").write_text(parser, encoding="utf-8")
    prelude, project, _ = (ROOT / "CMakeLists.txt").read_text(encoding="utf-8").partition(EXPECTED_PROJECT)
    assert project == EXPECTED_PROJECT
    # Keep the actual top-level pre-project checks and manifest include. The fixture
    # stops short of launching any compiler or doing production tool checks.
    (source / "CMakeLists.txt").write_text(prelude + '''
project(nodewerk_hosted_fixture LANGUAGES NONE)
file(WRITE "${CMAKE_BINARY_DIR}/project-reached" "project reached\n")
if(NW_TEST_REPLACE_AFTER_PROJECT)
    file(WRITE "${CMAKE_CURRENT_SOURCE_DIR}/benchmarks/toolchain-manifest.v1.json" "not JSON\n")
endif()
if(NW_TEST_LOSE_SNAPSHOT_AFTER_PROJECT)
    unset(_nw_hosted_configure_manifest_json)
endif()
include("${CMAKE_CURRENT_SOURCE_DIR}/cmake/ToolchainManifest.cmake")
file(WRITE "${CMAKE_BINARY_DIR}/parsed-pin" "${NW_PINNED_CMAKE_VERSION}\n")
add_custom_target(proof COMMAND "${CMAKE_COMMAND}" -E touch "${CMAKE_BINARY_DIR}/built")
''', encoding="utf-8")
    cmake, ninja = shutil.which("cmake"), shutil.which("ninja")
    assert cmake and ninja, "hosted configure bridge portable tests require CMake and Ninja"
    return source, binary, tracked, cmake, ninja


def _tag(binary, raw, *, role=None):
    role = role or binary.name
    digest = hashlib.sha256(raw).hexdigest()
    (binary / SIDECAR).write_bytes(f"{MARKER}\n{role}\n{digest}\n".encode("ascii"))
    return [f"-D{AUTHORITY}:STRING={MARKER}", f"-D{PIN_SHA}:STRING={digest}"]


def _run(*args):
    return subprocess.run(args, text=True, capture_output=True, timeout=40, check=False)


def _configure(source, binary, cmake, ninja, *options):
    toolchain = "clang-cl-x64.cmake" if binary.name.startswith("clang-") else "msvc-x64.cmake"
    dev = binary.name.endswith("-dev")
    return _run(cmake, "-S", str(source), "-B", str(binary), "-G", "Ninja",
                f"-DCMAKE_MAKE_PROGRAM:FILEPATH={ninja}",
                f"-DCMAKE_TOOLCHAIN_FILE:FILEPATH={(source / 'cmake/toolchains' / toolchain).as_posix()}",
                f"-DNW_BUILD_PROFILE={'dev' if dev else 'release'}",
                f"-DCMAKE_BUILD_TYPE={'Debug' if dev else 'MinSizeRel'}", *options)


@pytest.mark.parametrize("kind", ["crlf", "nul", "too-long", "missing-lf", "wrong-sha",
                                 "equal-byte-clone", "no-cmake-enforcement", "partial-pair",
                                 "wrong-label", "missing-latch", "wrong-role"])
def test_tagged_invalid_input_never_reaches_project(tmp_path, kind):
    source, binary, tracked, cmake, ninja = _fixture(tmp_path)
    payload = tracked
    opts = ["-DNW_ENFORCE_PINNED_TOOLCHAIN:BOOL=ON"]
    raw_edits = {"crlf": tracked.replace(b"\n", b"\r\n"),
                 "nul": tracked + b"\x00\n",
                 "too-long": tracked + b" " * 65537 + b"\n",
                 "missing-lf": tracked.removesuffix(b"\n")}
    if kind in raw_edits:
        # Even a latch that names these exact edited bytes may not admit data
        # outside the signed-off ASCII/LF input envelope.
        payload = raw_edits[kind]
        (source / PIN).write_bytes(payload)
    tags = _tag(binary, payload, role="msvc-a" if kind == "wrong-role" else "clang-a")
    if kind == "wrong-sha":
        (source / PIN).write_bytes(tracked.replace(b"3.30.2", b"3.30.3"))
    if kind == "equal-byte-clone":
        clone = source / "clone.txt"
        clone.write_bytes(tracked)
        opts.append(f"-DNW_TOOLCHAIN_MANIFEST_JSON:FILEPATH={clone.as_posix()}")
    if kind == "no-cmake-enforcement":
        opts[0] = "-DNW_ENFORCE_PINNED_TOOLCHAIN:BOOL=OFF"
    if kind == "partial-pair":
        tags.pop()
    elif kind == "wrong-label":
        tags[0] = f"-D{AUTHORITY}:STRING=alternate"
    elif kind == "missing-latch":
        (binary / SIDECAR).unlink()
    result = _configure(source, binary, cmake, ninja, *opts, *tags)
    assert result.returncode, result.stdout
    assert "[NW-TOOLCHAIN-ERR] Hosted configure:" in result.stderr, result.stderr
    assert not (binary / "project-reached").exists(), result.stderr


def test_tagged_manifest_parse_consumes_exact_preproject_snapshot(tmp_path):
    source, binary, tracked, cmake, ninja = _fixture(tmp_path)
    result = _configure(source, binary, cmake, ninja, "-DNW_ENFORCE_PINNED_TOOLCHAIN:BOOL=ON",
                        "-DNW_TEST_REPLACE_AFTER_PROJECT=ON", *_tag(binary, tracked))
    assert result.returncode == 0, result.stderr
    assert (source / PIN).read_bytes() == b"not JSON\n"
    assert (binary / "parsed-pin").read_bytes() == b"3.30.2\n"


def test_tagged_parser_refuses_lost_snapshot_instead_of_reopening_path(tmp_path):
    source, binary, tracked, cmake, ninja = _fixture(tmp_path)
    result = _configure(source, binary, cmake, ninja, "-DNW_ENFORCE_PINNED_TOOLCHAIN:BOOL=ON",
                        "-DNW_TEST_LOSE_SNAPSHOT_AFTER_PROJECT=ON", *_tag(binary, tracked))
    assert result.returncode
    assert "verified manifest snapshot was lost or changed" in " ".join(result.stderr.split())
    assert not (binary / "parsed-pin").exists()


@pytest.mark.parametrize("role", ["clang-a", "clang-b", "msvc-a", "msvc-b", "clang-dev", "msvc-dev"])
def test_all_hosted_build_roles_configure_and_regenerate(tmp_path, role):
    source, binary, tracked, cmake, ninja = _fixture(tmp_path, role)
    configured = _configure(source, binary, cmake, ninja, "-DNW_ENFORCE_PINNED_TOOLCHAIN:BOOL=ON",
                            *_tag(binary, tracked))
    assert configured.returncode == 0, configured.stderr
    (binary / "project-reached").unlink()
    result = _regenerate(source, binary, cmake)
    assert result.returncode == 0, result.stderr
    assert (binary / "project-reached").is_file()
    assert (binary / "built").is_file()


def _regenerate(source, binary, cmake):
    with (source / "CMakeLists.txt").open("a", encoding="utf-8") as file:
        file.write("\n# Force Ninja regeneration.\n")
    return _run(cmake, "--build", str(binary), "--target", "proof")


@pytest.mark.parametrize("mutation,error", [
    ("both-cache-keys", "invalid authority, pin, or enforcement"),
    ("partial-pair", "invalid authority, pin, or enforcement"),
    ("same-shape-substitution", "latch does not match authority, role, and pin"),
    ("wrong-role-latch", "latch does not match authority, role, and pin"),
    ("missing-latch", "invalid role or missing ordinary latch"),
    ("changed-profile", "profile, configuration, or toolchain differs from role"),
    ("changed-config", "profile, configuration, or toolchain differs from role"),
    ("changed-toolchain", "profile, configuration, or toolchain differs from role"),
])
def test_ninja_regeneration_rejects_stale_or_changed_hosted_role_before_project(tmp_path, mutation, error):
    source, binary, tracked, cmake, ninja = _fixture(tmp_path)
    configured = _configure(source, binary, cmake, ninja, "-DNW_ENFORCE_PINNED_TOOLCHAIN:BOOL=ON",
                            *_tag(binary, tracked))
    assert configured.returncode == 0, configured.stderr
    (binary / "project-reached").unlink()
    cache = binary / "CMakeCache.txt"
    rows = cache.read_text(encoding="utf-8").splitlines()
    latch = binary / SIDECAR
    original_latch = latch.read_bytes()
    if mutation in ("both-cache-keys", "partial-pair"):
        prefixes = (f"{AUTHORITY}:", f"{PIN_SHA}:") if mutation == "both-cache-keys" else (f"{PIN_SHA}:",)
        filtered = [s for s in rows if not s.startswith(prefixes)]
        assert len(rows) - len(filtered) == len(prefixes)
        rows = filtered
    elif mutation == "wrong-role-latch":
        _tag(binary, tracked, role="clang-b")
    elif mutation == "missing-latch":
        latch.unlink()
    else:
        if mutation == "same-shape-substitution":
            changed = tracked.replace(b"3.30.2", b"3.30.3")
            assert changed != tracked and len(changed) == len(tracked)
            (source / PIN).write_bytes(changed)
            key, value = PIN_SHA, hashlib.sha256(changed).hexdigest()
            assert latch.read_bytes() == original_latch
        elif mutation == "changed-profile":
            key, value = "NW_BUILD_PROFILE", "dev"
        elif mutation == "changed-config":
            key, value = "CMAKE_BUILD_TYPE", "Debug"
        else:
            key, value = "CMAKE_TOOLCHAIN_FILE", (source / "cmake/toolchains/msvc-x64.cmake").as_posix()
        match = [i for i, row in enumerate(rows) if row.startswith(f"{key}:")]
        assert len(match) == 1
        i = match[0]
        entry, old_value = rows[i].split("=", 1)
        assert old_value != value
        rows[i] = f"{entry}={value}"
    cache.write_bytes(("\n".join(rows) + "\n").encode())
    result = _regenerate(source, binary, cmake)
    assert result.returncode
    assert error in " ".join((result.stdout + result.stderr).split()), result
    assert not (binary / "project-reached").exists()
    assert not (binary / "built").exists()


def test_genuinely_untagged_fixture_keeps_existing_manifest_route(tmp_path):
    source, binary, _, cmake, ninja = _fixture(tmp_path)
    result = _configure(source, binary, cmake, ninja)
    assert result.returncode == 0, result.stderr
    assert (binary / "parsed-pin").read_bytes() == b"3.30.2\n"
    assert not (binary / SIDECAR).exists()
