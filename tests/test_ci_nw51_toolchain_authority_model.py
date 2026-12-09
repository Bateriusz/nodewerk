"""Portable checks of the inactive API using invented paths and digests only."""
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools" / "ci"))
import nw51_toolchain_authority_model as model  # noqa: E402


VS = r"C:\Program Files\Microsoft Visual Studio\2026\Enterprise"
LLVM = r"C:\Program Files\LLVM"
SDK = r"C:\Program Files (x86)\Windows Kits\10"
DXC = r"D:\Tools\dxc-1.8.2407"
CMAKE = r"D:\Tools\CMake-3.30.2\cmake-3.30.2-windows-x86_64"
NINJA = r"D:\Tools\Ninja-1.12.1"
VC = VS + r"\VC\Tools\MSVC\14.44.35207"


def expected_fixture():
    settings = {
        "schema": 1, "kind": "expected", "scope": "nw51-u9a-inactive-stock",
        "runner": "windows-2025", "host_arch": "x64", "target_arch": "x64",
    }
    settings["owners"] = {
        "vs": {"id": "vs-instance-a", "root": VS, "provider": "registered-vs-instance",
               "product": "VS2026", "major": 18, "toolset": "v143",
               "component": "Microsoft.VisualStudio.Component.VC.14.44.17.14.x86.x64",
               "package_directory": "14.44.35207"},
        "llvm": {"id": "llvm-image-a", "root": LLVM, "provider": "stock-llvm", "version": "20.1.8"},
        "sdk": {"id": "kits-instance-a", "root": SDK, "provider": "registered-windows-kit",
                "registration": "KitsRoot10", "version": "10.0.26100.0"},
        "dxc": {"id": "dxc-portable-a", "root": DXC, "provider": "pinned-portable-distribution",
                "version": "1.8.2407",
                "archive_sha256": "e2627f004f0f9424d8c71ea1314d04f38c5a5096884ae9217f1f18bd320267b5"},
        "cmake": {"id": "cmake-portable-a", "root": CMAKE, "provider": "pinned-portable-distribution",
                  "version": "3.30.2",
                  "archive_sha256": "48bf4b3dc2d668c578e0884cac7878e146b036ca6b5ce4f8b5572f861b004c25"},
        "ninja": {"id": "ninja-portable-a", "root": NINJA, "provider": "pinned-portable-distribution",
                  "version": "1.12.1",
                  "archive_sha256": "f550fec705b6d6ff58f2db3c374c2277a37691678d6aba463adcbb129108467a"},
    }
    rows = (
        ("cl", "vs", VC + r"\bin\Hostx64\x64\cl.exe", "x64", "19.44.35230"),
        ("link", "vs", VC + r"\bin\Hostx64\x64\link.exe", "x64", "14.44.35230.0"),
        ("clang-cl", "llvm", LLVM + r"\bin\clang-cl.exe", "x64", "20.1.8"),
        ("lld-link", "llvm", LLVM + r"\bin\lld-link.exe", "x64", "20.1.8"),
        ("rc", "sdk", SDK + r"\bin\10.0.26100.0\x64\rc.exe", "x64", None),
        ("mt", "sdk", SDK + r"\bin\10.0.26100.0\x64\mt.exe", "x64", None),
        ("sdk-um-header", "sdk", SDK + r"\Include\10.0.26100.0\um\Windows.h", None, None),
        ("sdk-shared-header", "sdk", SDK + r"\Include\10.0.26100.0\shared\sdkddkver.h", None, None),
        ("sdk-ucrt-header", "sdk", SDK + r"\Include\10.0.26100.0\ucrt\corecrt.h", None, None),
        ("sdk-um-library", "sdk", SDK + r"\Lib\10.0.26100.0\um\x64\kernel32.lib", "x64", None),
        ("sdk-ucrt-release-library", "sdk", SDK + r"\Lib\10.0.26100.0\ucrt\x64\libucrt.lib", "x64", None),
        ("sdk-ucrt-dev-library", "sdk", SDK + r"\Lib\10.0.26100.0\ucrt\x64\ucrtd.lib", "x64", None),
        ("vc-stl-header", "vs", VC + r"\include\yvals_core.h", None, None),
        ("vc-stl-release-library", "vs", VC + r"\lib\x64\libcpmt.lib", "x64", None),
        ("vc-crt-release-library", "vs", VC + r"\lib\x64\libcmt.lib", "x64", None),
        ("vc-crt-dev-library", "vs", VC + r"\lib\x64\msvcrtd.lib", "x64", None),
        ("dxc", "dxc", DXC + r"\bin\x64\dxc.exe", "x64", "1.8.2407.12"),
        ("dxcompiler", "dxc", DXC + r"\bin\x64\dxcompiler.dll", "x64", None),
        ("cmake", "cmake", CMAKE + r"\bin\cmake.exe", "x64", "3.30.2"),
        ("ninja", "ninja", NINJA + r"\ninja.exe", "x64", "1.12.1"),
    )
    settings["members"] = {}
    for role, owner, path, machine, version in rows:
        identity = {"owner_id": settings["owners"][owner]["id"], "path": path,
                    "sha256": sha256(f"synthetic {role} contents".encode()).hexdigest()}
        if machine is not None:
            identity["machine"] = machine
        if version is not None:
            identity["version"] = version
        settings["members"][role] = identity
    return settings


def observation_fixture():
    result = expected_fixture()
    result["kind"] = "observed"
    for section, name in (("owners", "root"), ("members", "path")):
        result[section] = {
            role: [identity | {"resolved_path": identity[name], "unaliased": True}]
            for role, identity in result[section].items()
        }
    return result


def encode(value):
    return json.dumps(value, separators=(",", ":")).encode()


def check(expected=None, observed=None):
    model.check(encode(expected_fixture() if expected is None else expected),
                encode(observation_fixture() if observed is None else observed))


def test_one_exact_candidate_admits_both_compiler_pairs_and_unchanged_dependencies():
    check()


def test_existing_exact_alternate_dxc_identity_still_needs_its_own_expected_token():
    want, seen = expected_fixture(), observation_fixture()
    want["members"]["dxc"]["version"] = "1.8.2407.7"
    with pytest.raises(model.Refused, match="dxc member"):
        check(want, seen)
    seen["members"]["dxc"][0]["version"] = "1.8.2407.7"
    check(want, seen)


@pytest.mark.parametrize(("section", "role", "field", "value"), (
    ("owners", "vs", "id", "unregistered-foreign-instance"),
    ("owners", "sdk", "root", r"F:\Kits\10"),
    ("members", "lld-link", "path", r"D:\LLVM-20.1.8\bin\lld-link.exe"),
    ("members", "lld-link", "resolved_path", r"D:\LLVM-20.1.8\bin\lld-link.exe"),
    ("members", "clang-cl", "sha256", "0" * 64),  # correct 20.1.8 token, wrong bytes
    ("members", "cl", "sha256", "f" * 64),  # correct MSVC token, wrong bytes
    ("members", "link", "machine", "x86"),
    ("members", "clang-cl", "machine", "ARM64"),
    ("members", "rc", "path", SDK + r"\bin\10.0.26100.0\x86\rc.exe"),
    ("members", "mt", "owner_id", "vs-instance-a"),
    ("members", "sdk-um-header", "path", r"D:\Kits\10\Include\10.0.26100.0\um\Windows.h"),
    ("members", "sdk-ucrt-release-library", "path", r"D:\Kits\10\Lib\10.0.26100.0\ucrt\x64\libucrt.lib"),
    ("members", "sdk-um-library", "owner_id", "vs-instance-a"),
    ("members", "vc-stl-header", "path", SDK + r"\include\yvals_core.h"),
    ("members", "vc-crt-release-library", "owner_id", "kits-instance-a"),
    ("members", "vc-crt-dev-library", "sha256", "0" * 64),
    ("members", "dxcompiler", "sha256", "f" * 64),
))
def test_rejects_foreign_observations_without_trusting_numeric_tokens(section, role, field, value):
    observed = observation_fixture()
    observed[section][role][0][field] = value
    with pytest.raises(model.Refused, match=rf"{role} (?:owner|member)"):
        check(observed=observed)


@pytest.mark.parametrize(("section", "role", "field", "value"), (
    ("owners", "vs", "product", "VS2022"),
    ("owners", "vs", "major", 17),
    ("owners", "vs", "major", True),
    ("owners", "vs", "component", "Microsoft.VisualStudio.Component.VC.Tools.x86.x64"),
    ("owners", "vs", "package_directory", "14.44.35230"),
    ("owners", "llvm", "provider", "fallback"),
    ("owners", "sdk", "version", "10.0.26100"),
    ("owners", "sdk", "registration", "arbitrary-root"),
    ("owners", "dxc", "archive_sha256", "f" * 64),
    ("members", "cl", "version", "19.44.35230.0"),
    ("members", "link", "version", "14.44.35230"),
    ("members", "clang-cl", "version", "vendor version 20.1.8"),
    ("members", "lld-link", "version", "20.1.80"),
    ("members", "dxc", "version", "1.8.2407"),
    ("members", "dxc", "version", "1.8.2407.11"),
    ("members", "cmake", "version", "3.30.20"),
    ("members", "ninja", "version", "1.12.1.git"),
))
def test_matching_records_cannot_override_hard_contract(section, role, field, value):
    expected, observed = expected_fixture(), observation_fixture()
    expected[section][role][field] = value
    observed[section][role][0][field] = value
    with pytest.raises(model.Refused, match=rf"{role} (?:owner|member)"):
        check(expected, observed)


def test_clang_and_lld_paths_must_not_be_swapped_even_if_both_records_agree():
    want, seen = expected_fixture(), observation_fixture()
    a = want["members"]["clang-cl"]["path"]
    b = want["members"]["lld-link"]["path"]
    for role, path in (("clang-cl", b), ("lld-link", a)):
        want["members"][role]["path"] = path
        seen["members"][role][0].update(path=path, resolved_path=path)
    with pytest.raises(model.Refused, match="clang-cl member: wrong owning path"):
        check(want, seen)


@pytest.mark.parametrize(("role", "path", "owner"), (
    ("lld-link", r"D:\Stock LLVM\bin\lld-link.exe", "llvm-image-a"),
    ("sdk-shared-header", r"D:\Kits\10\Include\10.0.26100.0\shared\sdkddkver.h", "kits-instance-a"),
    ("sdk-um-library", r"D:\Kits\10\Lib\10.0.26100.0\um\x64\kernel32.lib", "kits-instance-a"),
    ("sdk-ucrt-release-library", SDK + r"\Lib\10.0.26100.0\um\x64\libucrt.lib", "kits-instance-a"),
    ("vc-stl-header", SDK + r"\include\yvals_core.h", "kits-instance-a"),
    ("vc-crt-dev-library", SDK + r"\Lib\10.0.26100.0\ucrt\x64\msvcrtd.lib", "kits-instance-a"),
    ("cl", VS + r"\VC\Tools\MSVC\14.44.35230\bin\Hostx64\x64\cl.exe", "vs-instance-a"),
))
def test_matching_records_cannot_create_mixed_layout(role, path, owner):
    want, seen = expected_fixture(), observation_fixture()
    want["members"][role].update(path=path, owner_id=owner)
    seen["members"][role][0].update(path=path, owner_id=owner, resolved_path=path)
    with pytest.raises(model.Refused, match=rf"{role} member: wrong owning path"):
        check(want, seen)


@pytest.mark.parametrize(("role", "path"), (
    ("vc-crt-release-library", VC + r"\lib\x64\msvcrt.lib"),
    ("vc-stl-release-library", VC + r"\lib\x64\msvcprt.lib"),
    ("sdk-ucrt-release-library", SDK + r"\Lib\10.0.26100.0\ucrt\x64\ucrt.lib"),
    ("vc-crt-release-library", VC + r"\lib\x64\msvcrtd.lib"),
    ("sdk-ucrt-release-library", SDK + r"\Lib\10.0.26100.0\ucrt\x64\ucrtd.lib"),
    ("vc-crt-dev-library", VC + r"\lib\x64\msvcrt.lib"),
    ("vc-crt-dev-library", VC + r"\lib\x64\libcmt.lib"),
    ("sdk-ucrt-dev-library", SDK + r"\Lib\10.0.26100.0\ucrt\x64\libucrt.lib"),
    ("sdk-ucrt-dev-library", SDK + r"\Lib\10.0.26100.0\ucrt\x64\ucrt.lib"),
))
def test_agreeing_records_cannot_substitute_wrong_crt_or_stl_profile_anchor(role, path):
    want, seen = expected_fixture(), observation_fixture()
    digest = sha256(f"synthetic agreed substitute: {path}".encode()).hexdigest()
    want["members"][role].update(path=path, sha256=digest)
    seen["members"][role][0].update(path=path, resolved_path=path, sha256=digest)
    with pytest.raises(model.Refused, match=rf"{role} member: wrong owning path"):
        check(want, seen)


@pytest.mark.parametrize("root", (
    r"\\?\C:\LLVM", r"\\server\share\LLVM", r"\\.\C:\LLVM", r"C:LLVM", r"c:\LLVM",
    r"C:/LLVM", r"C:\PROGRA~1\LLVM", r"C:\some\..\LLVM", r"C:\some\.\LLVM",
    r"C:\folder\\LLVM", r"C:\LLVM\ ", r"C:\LLVM.", r"C:\LLVM ", r"C:\LLVM:stream",
    r"C:\NUL\LLVM", r"C:\COM1 .txt\LLVM", "C:\\S\u202aDK", r"C:\ ",
))
def test_windows_aliases_refused_even_when_observation_matches_the_claim(root):
    want, seen = expected_fixture(), observation_fixture()
    want["owners"]["llvm"]["root"] = root
    seen["owners"]["llvm"][0].update(root=root, resolved_path=root)
    with pytest.raises(model.Refused, match="llvm owner: noncanonical Windows path"):
        check(want, seen)


@pytest.mark.parametrize("root", (VS, VS.upper(), VS + r"\Common7\LLVM"))
def test_casefold_equal_or_nested_roots_cannot_be_distinct_owners(root):
    want = expected_fixture()
    want["owners"]["llvm"]["root"] = root
    with pytest.raises(model.Refused, match="overlapping owner roots"):
        check(want)


@pytest.mark.parametrize(("section", "role"), (("owners", "llvm"), ("members", "rc")))
def test_no_alias_without_explicit_independent_observation(section, role):
    seen = observation_fixture()
    seen[section][role][0]["unaliased"] = 1  # truthy is not proof
    with pytest.raises(model.Refused, match="aliased or unproven path"):
        check(observed=seen)


@pytest.mark.parametrize(("mutation", "diagnostic"), (
    ("absent", "missing llvm"), ("empty", "llvm owner: missing"), ("duplicate", "llvm owner: ambiguous"),
    ("unknown", "unexpected fields"),
))
def test_missing_or_ambiguous_owner_does_not_find_a_fallback(mutation, diagnostic):
    seen = observation_fixture()
    if mutation == "absent":
        del seen["owners"]["llvm"]
    elif mutation == "empty":
        seen["owners"]["llvm"] = []
    elif mutation == "duplicate":
        seen["owners"]["llvm"].append(deepcopy(seen["owners"]["llvm"][0]))
    else:
        seen["owners"]["llvm"][0]["fallback_path"] = LLVM
    with pytest.raises(model.Refused, match=diagnostic):
        check(observed=seen)


def test_ambiguous_lld_members_and_duplicate_owner_ids_are_refused():
    want, seen = expected_fixture(), observation_fixture()
    seen["members"]["lld-link"].append(deepcopy(seen["members"]["lld-link"][0]))
    with pytest.raises(model.Refused, match="lld-link member: ambiguous"):
        check(want, seen)
    want["owners"]["sdk"]["id"] = "VS-INSTANCE-A"
    with pytest.raises(model.Refused, match="sdk owner: invalid or duplicate"):
        check(want, seen)


@pytest.mark.parametrize(("field", "value"), (
    ("kind", "historical-observation"), ("scope", "archived-v1"), ("runner", "windows-2022"),
    ("schema", True), ("host_arch", "arm64"), ("target_arch", "x86"),
))
def test_historical_and_unsupported_scope_refused_despite_correct_members(field, value):
    seen = observation_fixture()
    seen[field] = value
    with pytest.raises(model.Refused, match="wrong schema or inactive candidate scope"):
        check(observed=seen)


@pytest.mark.parametrize("bad", (
    b'{"x":{"dup":1,"dup":1}}', b'{"schema":NaN}', b'{"schema":1.0}',
    b'{"schema":-111111}', b'{"x":"' + b"x" * (24 * 1024) + b'"}',
    b'{"x":' + b"[" * 1500 + b"]" * 1500 + b"}", b"\xff", b"[]", "not bytes",
))
def test_strict_bounded_bytes_loader_refuses_bad_frames(bad):
    with pytest.raises(model.Refused):
        model.check(bad, encode(observation_fixture()))
