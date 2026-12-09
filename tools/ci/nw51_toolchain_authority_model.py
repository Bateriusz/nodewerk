"""Inactive NW-51 U9a stock selection contract. No host discovery or activation.

The caller supplies separately sourced expectation and observation JSON bytes.
An observation is a single reported candidate per role, including independently
observed ownership, exact version tokens, hashes and unaliased final paths.
This module checks those records, not the actual files, registry, provenance of
the inputs, or what a build used. The file roles anchor selected include/library
coordinates, not a complete transitive SDK, STL or CRT measurement.
"""
import json
import re


_MAX_RECORD_BYTES = 24 * 1024
_SCOPE = {
    "scope": "nw51-u9a-inactive-stock",
    "runner": "windows-2025",
    "host_arch": "x64",
    "target_arch": "x64",
}
_VC_PACKAGE = "14.44.35207"
_SDK_VERSION = "10.0.26100.0"
_OWNERS = {
    "vs": {
        "provider": "registered-vs-instance",
        "product": "VS2026",
        "major": 18,
        "component": "Microsoft.VisualStudio.Component.VC.14.44.17.14.x86.x64",
        "toolset": "v143",
        "package_directory": _VC_PACKAGE,
    },
    "llvm": {"provider": "stock-llvm", "version": "20.1.8"},
    "sdk": {"provider": "registered-windows-kit", "registration": "KitsRoot10",
            "version": _SDK_VERSION},
    "dxc": {"provider": "pinned-portable-distribution", "version": "1.8.2407",
            "archive_sha256": "e2627f004f0f9424d8c71ea1314d04f38c5a5096884ae9217f1f18bd320267b5"},
    "cmake": {"provider": "pinned-portable-distribution", "version": "3.30.2",
              "archive_sha256": "48bf4b3dc2d668c578e0884cac7878e146b036ca6b5ce4f8b5572f861b004c25"},
    "ninja": {"provider": "pinned-portable-distribution", "version": "1.12.1",
              "archive_sha256": "f550fec705b6d6ff58f2db3c374c2277a37691678d6aba463adcbb129108467a"},
}
_VC = rf"VC\Tools\MSVC\{_VC_PACKAGE}"
_SDK_BIN = rf"bin\{_SDK_VERSION}\x64"
_SDK_INC = rf"Include\{_SDK_VERSION}"
_SDK_LIB = rf"Lib\{_SDK_VERSION}"

# SHA-256 is required for every member, not only the tools reporting a
# version. RC/MT are bound by owner, exact kit coordinates and digest; the
# SDK package version need not be the PE file version of those executables.
# DXC's exact observed tokens retain the existing v1 distribution mapping.
#
# BuildProfiles.cmake: ordinary release /MT uses static VC CRT and STL and
# the SDK static UCRT; dev /MDd uses the debug DLL import libraries. The
# separately scoped NW_USE_INBOX_UCRT release variant keeps VC CRT/STL static
# and substitutes only SDK ucrt.lib for libucrt.lib. This model does not
# admit that variant in its ordinary release slot or select alternate flags.
_MEMBERS = {
    "cl": ("vs", _VC + r"\bin\Hostx64\x64\cl.exe", "x64", ("19.44.35230",)),
    "link": ("vs", _VC + r"\bin\Hostx64\x64\link.exe", "x64", ("14.44.35230.0",)),
    "clang-cl": ("llvm", r"bin\clang-cl.exe", "x64", ("20.1.8",)),
    "lld-link": ("llvm", r"bin\lld-link.exe", "x64", ("20.1.8",)),
    "rc": ("sdk", _SDK_BIN + r"\rc.exe", "x64", ()),
    "mt": ("sdk", _SDK_BIN + r"\mt.exe", "x64", ()),
    "sdk-um-header": ("sdk", _SDK_INC + r"\um\Windows.h", None, ()),
    "sdk-shared-header": ("sdk", _SDK_INC + r"\shared\sdkddkver.h", None, ()),
    "sdk-ucrt-header": ("sdk", _SDK_INC + r"\ucrt\corecrt.h", None, ()),
    "sdk-um-library": ("sdk", _SDK_LIB + r"\um\x64\kernel32.lib", "x64", ()),
    "sdk-ucrt-release-library": ("sdk", _SDK_LIB + r"\ucrt\x64\libucrt.lib", "x64", ()),
    "sdk-ucrt-dev-library": ("sdk", _SDK_LIB + r"\ucrt\x64\ucrtd.lib", "x64", ()),
    "vc-stl-header": ("vs", _VC + r"\include\yvals_core.h", None, ()),
    "vc-stl-release-library": ("vs", _VC + r"\lib\x64\libcpmt.lib", "x64", ()),
    "vc-crt-release-library": ("vs", _VC + r"\lib\x64\libcmt.lib", "x64", ()),
    "vc-crt-dev-library": ("vs", _VC + r"\lib\x64\msvcrtd.lib", "x64", ()),
    "dxc": ("dxc", r"bin\x64\dxc.exe", "x64", ("1.8.2407.7", "1.8.2407.12")),
    "dxcompiler": ("dxc", r"bin\x64\dxcompiler.dll", "x64", ()),
    "cmake": ("cmake", r"bin\cmake.exe", "x64", ("3.30.2",)),
    "ninja": ("ninja", "ninja.exe", "x64", ("1.12.1",)),
}
_COMPONENT = re.compile(r"[A-Za-z0-9_(). +&-]{1,120}")
_DEVICE = re.compile(r"(?:CON|PRN|AUX|NUL|COM[0-9]|LPT[0-9])", re.IGNORECASE)
_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,95}")
_SHA256 = re.compile(r"[0-9a-f]{64}")


class Refused(ValueError):
    """Malformed or nonmatching candidate record; no fallback is provided."""


def _require(condition, diagnostic):
    if not condition:
        raise Refused(diagnostic)


def _record(raw, kind):
    def unique(pairs):
        result = dict(pairs)
        _require(len(result) == len(pairs), f"{kind}: duplicate JSON field")
        return result

    def not_an_integer(_):
        raise Refused(f"{kind}: only integer JSON numbers are allowed")

    def bounded_integer(token):
        _require(len(token) <= 4, f"{kind}: oversized JSON integer")
        return int(token)

    _require(type(raw) is bytes and 0 < len(raw) <= _MAX_RECORD_BYTES,
             f"{kind}: expected bounded UTF-8 JSON bytes")
    try:
        obj = json.loads(raw.decode("utf-8"), object_pairs_hook=unique,
                         parse_float=not_an_integer, parse_constant=not_an_integer,
                         parse_int=bounded_integer)
    except (UnicodeError, json.JSONDecodeError, RecursionError):
        raise Refused(f"{kind}: invalid or overnested UTF-8 JSON") from None
    _shape(obj, {"schema", "kind", "owners", "members", *_SCOPE}, kind)
    _require(type(obj["schema"]) is int and obj["schema"] == 1 and obj["kind"] == kind
             and all(obj[key] == value for key, value in _SCOPE.items()),
             f"{kind}: wrong schema or inactive candidate scope")
    _shape(obj["owners"], _OWNERS, f"{kind} owners")
    _shape(obj["members"], _MEMBERS, f"{kind} members")
    return obj


def _shape(obj, keys, label):
    _require(type(obj) is dict, f"{label}: expected a closed object")
    for key in keys:
        _require(key in obj, f"{label}: missing {key}")
    _require(len(obj) == len(keys), f"{label}: unexpected fields")


def _path_parts(path, label):
    # One deliberately conservative grammar: drive-absolute ANSI subset,
    # no normalization of case/spelling, no short names or namespace/UNC/ADS
    # forms, and no empty, traversing, device or trailing dot/space component.
    _require(type(path) is str and 4 <= len(path) <= 240
             and re.match(r"\A[A-Z]:\\", path), f"{label}: noncanonical Windows path")
    parts = path.split("\\")
    for part in parts[1:]:
        _require(_COMPONENT.fullmatch(part) and not part.startswith(" ")
                 and not part.endswith((".", " "))
                 and not _DEVICE.fullmatch(part.split(".", 1)[0].rstrip(" ")),
                 f"{label}: noncanonical Windows path")
    return tuple(part.casefold() for part in parts)


def _singleton(value, label):
    _require(type(value) is list and bool(value), f"{label}: missing observation")
    _require(len(value) == 1, f"{label}: ambiguous observations")
    return value[0]


def _unaliased(observed, path, label):
    final = observed["resolved_path"]
    _path_parts(final, label)
    _require(final == path and observed["unaliased"] is True,
             f"{label}: redirected, aliased or unproven path")


def check(expected_json, observed_json):
    """Return None on the exact inactive synthetic match; otherwise raise Refused."""
    expected = _record(expected_json, "expected")
    observed = _record(observed_json, "observed")
    owners = expected["owners"]
    roots, identities = [], set()
    provenance = {"resolved_path", "unaliased"}
    for role, pins in _OWNERS.items():
        label = f"{role} owner"
        want = owners[role]
        fields = {"id", "root", *pins}
        _shape(want, fields, label)
        _require(all(type(want[key]) is type(value) and want[key] == value
                     for key, value in pins.items()), f"{label}: wrong exact candidate pin")
        identity = want["id"]
        _require(type(identity) is str and _ID.fullmatch(identity)
                 and identity.casefold() not in identities, f"{label}: invalid or duplicate owner identity")
        identities.add(identity.casefold())
        root = _path_parts(want["root"], label)
        _require(not any(root[:len(prior)] == prior or prior[:len(root)] == root for prior in roots),
                 f"{label}: duplicate or overlapping owner roots")
        roots.append(root)
        seen = _singleton(observed["owners"][role], label)
        _shape(seen, fields | provenance, label)
        _unaliased(seen, want["root"], label)
        _require(all(type(seen[key]) is type(want[key]) and seen[key] == want[key] for key in fields),
                 f"{label}: foreign owner, root or pin")

    for role, (owner, relative, machine, versions) in _MEMBERS.items():
        label = f"{role} member"
        want = expected["members"][role]
        fields = {"owner_id", "path", "sha256"}
        if machine:
            fields.add("machine")
        if versions:
            fields.add("version")
        _shape(want, fields, label)
        _path_parts(want["path"], label)
        owning = owners[owner]
        _require(want["path"] == owning["root"] + "\\" + relative and want["owner_id"] == owning["id"],
                 f"{label}: wrong owning path or identity")
        _require(type(want["sha256"]) is str and _SHA256.fullmatch(want["sha256"]),
                 f"{label}: noncanonical expected digest")
        _require(not machine or want["machine"] == machine, f"{label}: wrong machine")
        _require(not versions or want["version"] in versions, f"{label}: wrong exact version")
        seen = _singleton(observed["members"][role], label)
        _shape(seen, fields | provenance, label)
        _unaliased(seen, want["path"], label)
        _require(all(type(seen[key]) is type(want[key]) and seen[key] == want[key] for key in fields),
                 f"{label}: foreign path, owner, hash, version or machine")
