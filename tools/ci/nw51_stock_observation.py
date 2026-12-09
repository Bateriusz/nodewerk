"""Dormant passive observation of externally described Windows stock files.

Nothing in this module authenticates the caller, census, registration, runner
image, member signatures or tool use. The passed backend is the sole source of
immovable, single-read file snapshots. There is deliberately no default backend,
entry point, filesystem, process, environment, registry or Windows API access.
"""
from __future__ import annotations

from hashlib import sha256
import json
import re
import struct

MAX_INPUT = 24 * 1024
MAX_REPORT = 48 * 1024
MAX_PE = 256 * 1024 * 1024
MAX_DATA = 32 * 1024 * 1024
MAX_RESOURCE = 8 * 1024 * 1024
MAX_VERSION = 64 * 1024
ROLE = "nw51-stock-observation"
SDK_KEY = r"HKLM\SOFTWARE\Microsoft\Windows Kits\Installed Roots"
SDK_VALUE = "KitsRoot10"

OWNERS = {
    "vs": {
        "provider": "registered-vs-instance",
        "product": "VS2026",
        "major": 18,
        "component": "Microsoft.VisualStudio.Component.VC.14.44.17.14.x86.x64",
        "toolset": "v143",
        "package": "14.44.35207",
    },
    "sdk": {"provider": "registered-windows-kit", "version": "10.0.26100.0"},
    "llvm": {"provider": "independent-stock-allowlist", "version": "20.1.8"},
}
VC = r"VC\Tools\MSVC\14.44.35207"
SDK_BIN = r"bin\10.0.26100.0\x64"
SDK_INC = r"Include\10.0.26100.0"
SDK_LIB = r"Lib\10.0.26100.0"
# These are observations of anchor files, not a census of transitive inputs.
# /MT release anchors and /MDd dev anchors are deliberately not interchangeable.
MEMBERS = {
    "cl": ("vs", VC + r"\bin\Hostx64\x64\cl.exe", True),
    "link": ("vs", VC + r"\bin\Hostx64\x64\link.exe", True),
    "clang-cl": ("llvm", r"bin\clang-cl.exe", True),
    "lld-link": ("llvm", r"bin\lld-link.exe", True),
    "rc": ("sdk", SDK_BIN + r"\rc.exe", True),
    "mt": ("sdk", SDK_BIN + r"\mt.exe", True),
    "sdk-um-header": ("sdk", SDK_INC + r"\um\Windows.h", False),
    "sdk-shared-header": ("sdk", SDK_INC + r"\shared\sdkddkver.h", False),
    "sdk-ucrt-header": ("sdk", SDK_INC + r"\ucrt\corecrt.h", False),
    "sdk-um-library": ("sdk", SDK_LIB + r"\um\x64\kernel32.lib", False),
    "sdk-ucrt-release-library": ("sdk", SDK_LIB + r"\ucrt\x64\libucrt.lib", False),
    "sdk-ucrt-dev-library": ("sdk", SDK_LIB + r"\ucrt\x64\ucrtd.lib", False),
    "vc-stl-header": ("vs", VC + r"\include\yvals_core.h", False),
    "vc-stl-release-library": ("vs", VC + r"\lib\x64\libcpmt.lib", False),
    "vc-crt-release-library": ("vs", VC + r"\lib\x64\libcmt.lib", False),
    "vc-crt-dev-library": ("vs", VC + r"\lib\x64\msvcrtd.lib", False),
}
_CONTEXT = {"repository", "repository_id", "source", "tree", "role", "run", "attempt"}
_COMMON = {"schema", "kind", "context", "host_arch", "target_arch", "image", "enrollment", "owners"}
_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,95}")
_COMPONENT = re.compile(r"[A-Za-z0-9_(). +&-]{1,120}")
_DEVICE = re.compile(r"(?:CON|PRN|AUX|NUL|COM[0-9]|LPT[0-9])", re.IGNORECASE)
_VERSION = re.compile(r"[A-Za-z0-9][A-Za-z0-9 .,+()_-]{0,119}")


class Refused(ValueError):
    """Foreign, malformed, contradictory or inadmissible observation."""


def need(condition, reason):
    if not condition:
        raise Refused(reason)


def digest(raw):
    return sha256(raw).hexdigest()


def encode(record):
    return (json.dumps(record, sort_keys=True, separators=(",", ":"), ensure_ascii=True) + "\n").encode()


def document(raw, bound):
    def pairs(items):
        result = dict(items)
        need(len(result) == len(items), "duplicate JSON member")
        return result

    def integer(text):
        need(len(text) <= 20, "oversized JSON integer")
        return int(text)

    def rejected(_):
        raise Refused("nonintegral or nonfinite JSON scalar")

    need(type(raw) is bytes and 0 < len(raw) <= bound, "expected bounded JSON bytes")
    try:
        record = json.loads(raw.decode("utf-8"), object_pairs_hook=pairs, parse_int=integer,
                            parse_float=rejected, parse_constant=rejected)
    except (UnicodeError, json.JSONDecodeError, RecursionError):
        raise Refused("malformed or overnested UTF-8 JSON") from None
    need(type(record) is dict, "expected JSON object")
    return record


def fields(obj, keys, reason):
    need(type(obj) is dict and obj.keys() == set(keys), reason)


def hex_value(value, count):
    return type(value) is str and re.fullmatch(rf"[0-9a-f]{{{count}}}", value) is not None


def identity(value, count):
    return hex_value(value, count) and value != "0" * count


def ident(value):
    return type(value) is str and _ID.fullmatch(value) is not None


def natural(value, maximum=(1 << 64) - 1):
    return type(value) is int and 0 < value <= maximum


def path_parts(path):
    need(type(path) is str and 4 <= len(path) <= 240 and re.match(r"\A[A-Z]:\\", path),
         "noncanonical drive-absolute path")
    parts = path.split("\\")
    need(all(_COMPONENT.fullmatch(p) and not p.startswith(" ") and not p.endswith((".", " "))
             and not _DEVICE.fullmatch(p.split(".", 1)[0].rstrip(" ")) for p in parts[1:]),
         "aliased or invalid Windows path component")
    return tuple(p.casefold() for p in parts)


def context(value):
    fields(value, _CONTEXT, "wrong repository or run context fields")
    name = value["repository"]
    need(type(name) is str and name.count("/") == 1 and all(map(ident, name.split("/")))
         and natural(value["repository_id"]) and identity(value["source"], 40)
         and identity(value["tree"], 40) and value["role"] == ROLE
         and natural(value["run"]) and natural(value["attempt"]), "foreign or invalid observation context")


def common(record, kind, rest):
    fields(record, _COMMON | rest, "invalid observation envelope fields")
    need(type(record["schema"]) is int and record["schema"] == 1 and record["kind"] == kind
         and record["host_arch"] == record["target_arch"] == "x64", "wrong envelope or architecture")
    context(record["context"])
    image, enrollment = record["image"], record["enrollment"]
    fields(image, {"id", "version", "runner_label"}, "invalid image fields")
    fields(enrollment, {"source_id", "provenance_sha256"}, "invalid external enrollment fields")
    need(ident(image["id"]) and ident(image["version"]) and image["runner_label"] == "windows-2025"
         and ident(enrollment["source_id"])
         and identity(enrollment["provenance_sha256"], 64), "missing image or external provenance reference")
    fields(record["owners"], OWNERS, "incomplete or unexpected owner matrix")


def registry(value, root):
    need(type(value) is list and 1 <= len(value) <= 2, "missing or ambiguous SDK registry views")
    views = []
    for row in value:
        fields(row, {"key", "value", "view", "root"}, "invalid SDK registered value fields")
        need(row["key"] == SDK_KEY and row["value"] == SDK_VALUE
             and row["view"] in ("64", "32") and row["root"] == root,
             "wrong SDK registered key, view or installed root")
        views.append(row["view"])
    need(views in (["64"], ["64", "32"]), "missing primary or duplicate SDK registry view")


def requested_roles():
    """Return the dormant requested file matrix, not an installed inventory."""
    labels = {"cl": "19.44.35230", "link": "14.44.35230.0",
              "clang-cl": "20.1.8", "lld-link": "20.1.8"}
    return {
        role: {"owner": provider, "relative": rel, "pe_machine": "x64" if pe else None,
               "reference_label_not_observed": labels.get(role)}
        for role, (provider, rel, pe) in MEMBERS.items()
    }


def load_inputs(expected_json, census_json):
    expected = document(expected_json, MAX_INPUT)
    census = document(census_json, MAX_INPUT)
    common(expected, "nw51-stock-expected", {"roles"})
    common(census, "nw51-stock-census", {"expectation_sha256"})
    need(encode(expected["roles"]) == encode(requested_roles()),
         "invalid requested stock role inventory")
    expectation_sha = digest(expected_json)
    need(census["expectation_sha256"] == expectation_sha and
         all(encode(census[k]) == encode(expected[k]) for k in
             ("context", "image", "enrollment", "host_arch", "target_arch")),
         "foreign census, stale attempt or mixed expectation")
    identities, anchors, roots = set(), set(), []
    serial_by_guid, guid_by_serial = {}, {}
    for provider, pins in OWNERS.items():
        wanted = expected["owners"][provider]
        keys = {*pins, "id", "root", "volume_id", "volume_guid", "root_file_id"}
        if provider == "sdk":
            keys.add("registry")
        fields(wanted, keys, "wrong owner fields")
        need(all(type(wanted[k]) is type(v) and wanted[k] == v for k, v in pins.items()),
             "foreign registered component or exact package description")
        root_parts = path_parts(wanted["root"])
        need(ident(wanted["id"]) and wanted["id"].casefold() not in identities
             and identity(wanted["volume_id"], 16) and identity(wanted["volume_guid"], 32)
             and identity(wanted["root_file_id"], 32),
             "invalid or duplicate owner identity")
        guid, serial = wanted["volume_guid"], wanted["volume_id"]
        need(serial_by_guid.setdefault(guid, serial) == serial
             and guid_by_serial.setdefault(serial, guid) == guid,
             "ambiguous independent Windows volume identity")
        anchor = (guid, serial, wanted["root_file_id"])
        need(anchor not in anchors and
             not any(root_parts[:len(prior)] == prior or prior[:len(root_parts)] == root_parts for prior in roots),
             "overlapping or aliased stock owners")
        for member_owner, relative, _ in MEMBERS.values():
            if member_owner == provider:
                path_parts(wanted["root"] + "\\" + relative)
        roots.append(root_parts)
        identities.add(wanted["id"].casefold())
        anchors.add(anchor)
        if provider == "sdk":
            registry(wanted["registry"], wanted["root"])
        observed = census["owners"][provider]
        need(type(observed) is list and len(observed) == 1, "missing or ambiguous census owner")
        fields(observed[0], keys, "wrong census owner fields")
        if provider == "sdk":
            registry(observed[0]["registry"], observed[0]["root"])
        need(encode(observed[0]) == encode(wanted), "foreign census root, owner, registration or volume")
    return expected, expectation_sha, digest(census_json)


class _Malformed(Exception):
    pass


def _check(condition):
    if not condition:
        raise _Malformed


def _get(fmt, data, at):
    _check(0 <= at and at + struct.calcsize(fmt) <= len(data))
    return struct.unpack_from(fmt, data, at)


def _windows_image(data):
    _check(len(data) >= 64 and data[:2] == b"MZ")
    start, = _get("<I", data, 60)
    _check(64 <= start <= 1024 * 1024 and data[start:start + 4] == b"PE\0\0")
    machine, count, _, _, _, optional_size, flags = _get("<HHIIIHH", data, start + 4)
    optional = start + 24
    section_at = optional + optional_size
    _check(flags & 0x0002 and 1 <= count <= 96 and section_at + 40 * count <= len(data))
    magic, = _get("<H", data, optional)
    maps = {0x8664: ("x64", 0x20B), 0x14C: ("x86", 0x10B), 0xAA64: ("arm64", 0x20B)}
    _check(machine in maps and magic == maps[machine][1])
    number_offset = 108 if magic == 0x20B else 92
    _check(optional_size >= number_offset + 4)
    dirs, = _get("<I", data, optional + number_offset)
    _check(dirs <= 16 and optional_size >= number_offset + 4 + 8 * dirs)
    return maps[machine][0], (section_at, count, optional, number_offset, dirs)


def _resource_payload(data, layout):
    section_at, count, optional, offset, dirs = layout
    if dirs <= 2:
        return None
    rva, size = _get("<II", data, optional + offset + 4 + 2 * 8)
    if not rva and not size:
        return None
    _check(rva and rva % 4 == 0 and 16 <= size <= MAX_RESOURCE and rva + size <= (1 << 32))
    header_size, = _get("<I", data, optional + 60)
    _check(section_at + 40 * count <= header_size <= len(data))
    section_candidates, raw_ranges = [], []
    for i in range(count):
        virtual_size, va, raw_size, file_at = _get("<IIII", data, section_at + 40 * i + 8)
        extent = max(virtual_size, raw_size)
        raw_ranges.append((file_at, file_at + raw_size))
        if va < rva + size and rva < va + extent:
            _check(va <= rva and rva + size <= va + raw_size
                   and file_at >= header_size and file_at + raw_size <= len(data))
            section_candidates.append(file_at + rva - va)
    _check(len(section_candidates) == 1)
    file_at = section_candidates[0]
    _check(sum(low < high and low < file_at + size and file_at < high for low, high in raw_ranges) == 1)
    return data[file_at:file_at + size], rva


def _resource_blobs(resource, section_rva):
    ranges = []
    count = 0

    def extent(offset, size):
        _check(offset % 4 == 0 and 0 <= offset < len(resource) and 0 < size <= len(resource) - offset
               and not any(offset < end and start < offset + size for start, end in ranges))
        ranges.append((offset, offset + size))

    def ids(offset, *, version=False):
        nonlocal count
        named, numeric = _get("<HH", resource, offset + 12)
        _check(not version or named == 0)
        count += named + numeric
        _check(count <= 256)
        extent(offset, 16 + 8 * (named + numeric))
        rows = {}
        for i in range(named + numeric):
            name, pointer = _get("<II", resource, offset + 16 + 8 * i)
            # Other resource types may use strings. Their entries are not
            # interpreted, and don't stand in for the numeric RT_VERSION id.
            _check(bool(name & 0x80000000) == (i < named))
            if i >= named:
                _check(name <= 0xFFFF and name not in rows)
                rows[name] = pointer
        return rows

    def directory(ptr):
        _check(ptr & 0x80000000)
        return ids(ptr & 0x7FFFFFFF, version=True)

    top = ids(0)
    if 16 not in top:
        return []
    by_name = directory(top[16])
    _check(by_name and len(by_name) <= 8)
    blobs = []
    for lang_pointer in by_name.values():
        langs = directory(lang_pointer)
        _check(langs and len(langs) <= 16)
        for data_entry in langs.values():
            _check(not data_entry & 0x80000000)
            extent(data_entry, 16)
            start, size, _, reserved = _get("<IIII", resource, data_entry)
            _check(reserved == 0 and 6 <= size <= MAX_VERSION and len(blobs) < 16)
            offset = start - section_rva
            extent(offset, size)
            blobs.append(resource[offset:offset + size])
    return blobs


def _align(at):
    return (at + 3) & ~3


def _version_block(data, start, end):
    size, value_length, typ = _get("<HHH", data, start)
    stop = start + size
    _check(start % 4 == 0 and 8 <= size and stop <= end and typ in (0, 1))
    at = start + 6
    pos = at
    while pos + 2 <= stop and pos - at <= 2 * 64 and data[pos:pos + 2] != b"\0\0":
        pos += 2
    _check(pos + 2 <= stop and pos - at <= 2 * 64 and pos > at)
    key = bytes(data[at:pos]).decode("utf-16-le")
    _check(key.isascii() and key.isprintable())
    key_end = pos + 2
    value_at = _align(key_end)
    width = value_length * (2 if typ == 1 else 1)
    if width:
        _check(value_at + width <= stop and not any(data[key_end:value_at]))
        value_end = value_at + width
    else:
        _check(not any(data[key_end:min(stop, value_at)]))
        value_end = min(stop, value_at)
    children = min(stop, _align(value_end))
    _check(not any(data[value_end:children]))
    return key, typ, data[value_at:value_at + width] if width else data[0:0], children, stop


def _version_children(data, start, end):
    cursor = start
    seen = set()
    while cursor < end:
        if end - cursor < 4 and not any(data[cursor:end]):
            break
        item = _version_block(data, cursor, end)
        key, _, _, _, stop = item
        _check(key.casefold() not in seen and len(seen) < 64)
        seen.add(key.casefold())
        cursor = min(end, _align(stop))
        _check(not any(data[stop:cursor]))
        yield item


def _version_strings(blob):
    key, typ, fixed, start, end = _version_block(blob, 0, len(blob))
    _check(key == "VS_VERSION_INFO" and typ == 0 and len(fixed) == 52 and
           _get("<II", fixed, 0) == (0xFEEF04BD, 0x00010000)
           and len(blob) - end < 4 and not any(blob[end:]))
    values = {"file": set(), "product": set()}
    for key, typ, raw, start_child, end_child in _version_children(blob, start, end):
        _check(key in ("StringFileInfo", "VarFileInfo") and typ == 1 and not raw)
        if key == "VarFileInfo":
            for k, kind, value, a, b in _version_children(blob, start_child, end_child):
                _check(k == "Translation" and kind == 0 and
                       0 < len(value) <= 128 and len(value) % 4 == 0 and a == b)
            continue
        for table, kind, value, aa, bb in _version_children(blob, start_child, end_child):
            _check(re.fullmatch(r"[a-fA-F0-9]{8}", table) and kind == 1 and not value)
            for name, kind, raw_text, a, b in _version_children(blob, aa, bb):
                _check(kind == 1 and a == b)
                if not raw_text:  # an empty optional string contributes no version
                    continue
                _check(len(raw_text) >= 2 and raw_text[-2:] == b"\0\0")
                text = bytes(raw_text[:-2]).decode("utf-16-le")
                _check("\0" not in text)
                if text and name in ("FileVersion", "ProductVersion"):
                    _check(_VERSION.fullmatch(text))
                    values["file" if name == "FileVersion" else "product"].add(text)
    _check(all(len(v) <= 1 for v in values.values()))
    return {key: next(iter(items), None) for key, items in values.items()}


def pe_metadata(payload):
    """Parse only machine and passive strings from one immutable PE snapshot.

    Invalid header returns None. Version absence, inconsistency or error
    leaves the independent machine fact intact with UNAVAILABLE metadata.
    Strings are copied literally; no banner inference, signature or tool use.
    """
    if type(payload) is not bytes or not 0 < len(payload) <= MAX_PE:
        return None
    data = memoryview(payload)
    try:
        machine, layout = _windows_image(data)
    except _Malformed:
        return None
    versions = None
    try:
        section = _resource_payload(data, layout)
        if section:
            blobs = _resource_blobs(*section)
            passive = [_version_strings(blob) for blob in blobs]
            if passive and any(passive[0].values()) and all(row == passive[0] for row in passive):
                versions = passive[0]
    except (_Malformed, UnicodeError):
        pass
    return {"machine": machine, "version_status": "OBSERVED" if versions else "UNAVAILABLE",
            "versions": versions}


def _stock_member(backend, owner, relative, pe):
    maximum = MAX_PE if pe else MAX_DATA
    if backend is None:
        return {"status": "UNSUPPORTED", "reason": "snapshot-primitive"}
    root = owner["root"]
    try:
        frozen = backend.snapshot(root, tuple(relative.split("\\")), maximum,
                                  expected_volume_id=owner["volume_id"],
                                  expected_root_file_id=owner["root_file_id"],
                                  expected_volume_guid=owner["volume_guid"])
    except NotImplementedError:
        return {"status": "UNSUPPORTED", "reason": "snapshot-primitive"}
    except OSError:
        return {"status": "UNAVAILABLE", "reason": "file-snapshot"}
    except ValueError:
        raise Refused("backend refused redirected or unstable snapshot") from None
    try:
        path, volume, guid, root_id, file_id, data = (
            frozen.final_path, frozen.volume_id, frozen.volume_guid, frozen.root_file_id, frozen.file_id,
            frozen.data,
        )
    except AttributeError:
        raise Refused("backend returned an incomplete snapshot") from None
    path_parts(path)
    need(path == root + "\\" + relative and volume == owner["volume_id"]
         and identity(volume, 16) and guid == owner["volume_guid"] and identity(guid, 32)
         and root_id == owner["root_file_id"] and identity(root_id, 32) and identity(file_id, 32)
         and file_id != root_id, "redirected or foreign member snapshot")
    need(type(data) is bytes and 0 < len(data) <= maximum, "nonimmutable, empty or oversized snapshot")
    metadata = pe_metadata(data) if pe else None
    if pe and metadata is None:
        return {"status": "UNAVAILABLE", "reason": "pe-header"}
    need(not pe or metadata["machine"] == "x64", "foreign PE machine")
    return {"status": "OBSERVED", "path": path, "volume_id": volume, "volume_guid": guid, "root_file_id": root_id,
            "file_id": file_id, "owner_id": owner["id"], "size": len(data), "sha256": digest(data),
            "pe": metadata}


def _outcome(members):
    states = {member["status"] for member in members.values()}
    if "UNSUPPORTED" in states:
        return "UNSUPPORTED"
    if "UNAVAILABLE" in states:
        return "UNAVAILABLE"
    return "OBSERVATIONS"


def _report_header(expected, expectation_sha, census_sha):
    return {"schema": 1, "kind": "nw51-stock-observed", "scope": "observe-only",
            "context_echo_not_authenticated": expected["context"],
            "expectation_sha256_echo_not_authentication": expectation_sha,
            "census_sha256_echo_not_authentication": census_sha,
            "externally_supplied_image": expected["image"],
            "externally_supplied_enrollment": expected["enrollment"],
            "externally_supplied_owner_census": expected["owners"],
            "host_arch": expected["host_arch"], "target_arch": expected["target_arch"]}


def observe_stock(expected_json, census_json, backend):
    """Return bounded observations from an explicitly injected snapshot provider."""
    expected, expectation_sha, census_sha = load_inputs(expected_json, census_json)
    members = {
        role: _stock_member(backend, expected["owners"][owner], relative, pe)
        for role, (owner, relative, pe) in MEMBERS.items()
    }
    raw = encode({**_report_header(expected, expectation_sha, census_sha),
                  "status": _outcome(members), "members": members})
    validate_report(expected_json, census_json, raw)
    return raw


def _check_passive_metadata(value):
    fields(value, {"machine", "version_status", "versions"}, "malformed passive PE metadata")
    need(value["machine"] == "x64", "foreign reported PE machine")
    if value["version_status"] == "UNAVAILABLE":
        need(value["versions"] is None, "metadata unavailable but values were supplied")
        return
    need(value["version_status"] == "OBSERVED", "invalid metadata status")
    versions = value["versions"]
    fields(versions, {"file", "product"}, "malformed passive version strings")
    need(any(v is not None for v in versions.values()) and all(
        v is None or (type(v) is str and _VERSION.fullmatch(v)) for v in versions.values()),
        "invalid or absent passive version strings")


def validate_report(expected_json, census_json, report_json):
    """Check a report's frame against independent inputs, not its authenticity."""
    expected, expectation_sha, census_sha = load_inputs(expected_json, census_json)
    want = _report_header(expected, expectation_sha, census_sha)
    report = document(report_json, MAX_REPORT)
    fields(report, {*want, "status", "members"}, "malformed observation report")
    need(all(encode(report[k]) == encode(v) for k, v in want.items()),
         "foreign report or stale independent input digest")
    members = report["members"]
    fields(members, MEMBERS, "incomplete or unexpected observed member inventory")
    existing = {(row["volume_guid"], row["volume_id"], row["root_file_id"])
                for row in expected["owners"].values()}
    for role, (provider, rel, pe) in MEMBERS.items():
        row = members[role]
        need(type(row) is dict, "malformed observed member")
        if row.get("status") != "OBSERVED":
            fields(row, {"status", "reason"}, "unavailable member cannot carry observed values")
            accepted = {"file-snapshot", "pe-header"} if pe else {"file-snapshot"}
            need((row["status"] == "UNSUPPORTED" and row["reason"] == "snapshot-primitive")
                 or (row["status"] == "UNAVAILABLE" and type(row["reason"]) is str
                     and row["reason"] in accepted), "invalid unobserved member status")
            continue
        fields(row, {"status", "path", "volume_id", "volume_guid", "root_file_id", "file_id",
                     "owner_id", "size", "sha256", "pe"}, "wrong observed member fields")
        owner = expected["owners"][provider]
        path_parts(row["path"])
        need(row["path"] == owner["root"] + "\\" + rel and row["owner_id"] == owner["id"]
             and row["volume_id"] == owner["volume_id"] and row["volume_guid"] == owner["volume_guid"]
             and row["root_file_id"] == owner["root_file_id"]
             and identity(row["file_id"], 32) and natural(row["size"], MAX_PE if pe else MAX_DATA)
             and hex_value(row["sha256"], 64), "foreign path, owner role, file identity, size or digest")
        file_key = (row["volume_guid"], row["volume_id"], row["file_id"])
        need(file_key not in existing, "ambiguous aliased member file identity")
        existing.add(file_key)
        if pe:
            _check_passive_metadata(row["pe"])
        else:
            need(row["pe"] is None, "non-PE member carries PE claims")
    need(report["status"] == _outcome(members), "inconsistent overall observation status")
    return report
