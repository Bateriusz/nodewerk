"""Dormant comparison of synthetic installed observations and reference values.

All three arguments are independent immutable wire bytes. This API has no
production mode, signer, evidence promotion or verification of actual tool use.
The expected record is a separately seeded test fixture; its digest is not
provided by either candidate. The one positive result is synthetic only.
"""
from hashlib import sha256
import json
import re
from types import MappingProxyType

SYNTHETIC_REFERENCE_PARITY = "SYNTHETIC_REFERENCE_PARITY"
_MAX_EXPECTED = 8 * 1024
_MAX_DOCUMENT = 48 * 1024
_EXACT_WORKFLOW = "synthetic/nw51-reference-parity"
_EXACT_ROLE = "synthetic-reference-comparison"
_TOKEN = re.compile(r"[A-Za-z0-9][A-Za-z0-9._+:-]{0,95}")
_ROOT = re.compile(r"S:/Synthetic/[A-Za-z0-9][A-Za-z0-9_-]{0,47}")
_REPO = re.compile(r"synthetic/[a-z0-9][a-z0-9-]{0,47}")
_LITERAL = re.compile(r"[\x20-\x7e]{1,160}")
_OWNERS = MappingProxyType({
    "vs": ("registered-vs-instance", "fixture-vs-v143"),
    "sdk": ("registered-windows-kit", "fixture-windows-sdk"),
    "llvm": ("independent-stock-allowlist", "fixture-llvm"),
})
_VC = "VC/Tools/MSVC/14.44.35207"
_LIB = f"{_VC}/lib/x64"
_INC = "Include/10.0.26100.0"
_SDKLIB = "Lib/10.0.26100.0"
# Role tuple: exact owner, original relative path, binary kind, noncomparable
# manifest label. These are selected anchors, not a dependency census.
_ROLES = MappingProxyType({
    "cl": ("vs", f"{_VC}/bin/Hostx64/x64/cl.exe", "PE", "19.44.35230"),
    "link": ("vs", f"{_VC}/bin/Hostx64/x64/link.exe", "PE", "14.44.35230.0"),
    "clang-cl": ("llvm", "bin/clang-cl.exe", "PE", "20.1.8"),
    "lld-link": ("llvm", "bin/lld-link.exe", "PE", "20.1.8"),
    "llvm-ar": ("llvm", "bin/llvm-ar.exe", "PE", "20.1.8"),
    "llvm-lib": ("llvm", "bin/llvm-lib.exe", "PE", "20.1.8"),
    "rc": ("sdk", "bin/10.0.26100.0/x64/rc.exe", "PE", "10.0.26100.0"),
    "mt": ("sdk", "bin/10.0.26100.0/x64/mt.exe", "PE", "10.0.26100.0"),
    "sdk-um-header": ("sdk", f"{_INC}/um/Windows.h", "HEADER", "10.0.26100.0"),
    "sdk-shared-header": ("sdk", f"{_INC}/shared/sdkddkver.h", "HEADER", "10.0.26100.0"),
    "sdk-ucrt-header": ("sdk", f"{_INC}/ucrt/corecrt.h", "HEADER", "10.0.26100.0"),
    "sdk-um-library": ("sdk", f"{_SDKLIB}/um/x64/kernel32.Lib", "LIBRARY", "10.0.26100.0"),
    "sdk-ucrt-release-library": ("sdk", f"{_SDKLIB}/ucrt/x64/libucrt.lib", "LIBRARY", "10.0.26100.0"),
    "sdk-ucrt-dev-library": ("sdk", f"{_SDKLIB}/ucrt/x64/ucrtd.lib", "LIBRARY", "10.0.26100.0"),
    "vc-stl-header": ("vs", f"{_VC}/include/yvals_core.h", "HEADER", "14.44.35207"),
    "vc-stl-release-library": ("vs", f"{_LIB}/libcpmt.lib", "LIBRARY", "14.44.35207"),
    "vc-crt-release-library": ("vs", f"{_LIB}/libcmt.lib", "LIBRARY", "14.44.35207"),
    "vc-crt-dev-library": ("vs", f"{_LIB}/msvcrtd.lib", "LIBRARY", "14.44.35207"),
    "vc-stl-dev-library": ("vs", f"{_LIB}/msvcprtd.lib", "LIBRARY", "14.44.35207"),
    "vc-vcruntime-dev-library": ("vs", f"{_LIB}/vcruntimed.lib", "LIBRARY", "14.44.35207"),
})
_CONTEXT = frozenset({
    "repository", "repository_id", "merge", "head", "tree", "workflow", "role",
    "run", "attempt", "host_arch", "target_arch", "image_id", "owner_enrollment_sha256",
})
_OWNER_FIELDS = frozenset({
    "owner", "owner_type", "owner_id", "root", "volume_guid", "volume_serial", "root_file_id",
})
_MEMBER_FIELDS = frozenset({
    "role", "owner", "owner_id", "relative_path", "kind", "machine", "size", "sha256", "metadata",
})
_METADATA_FIELDS = frozenset({"state", "file", "product", "fixed_file", "fixed_product"})
_FRAME = frozenset({"schema", "kind", "context", "owners"})
_SELECTOR_FIELDS = frozenset({
    "asset_id", "asset_sha256", "signer_policy_id", "family", "component",
    "member_selector", "member_original_path",
})


class Refused(ValueError):
    """No synthetic parity result is permitted for these inputs."""


def _need(condition, reason):
    if not condition:
        raise Refused(reason)


def _token(value):
    return type(value) is str and _TOKEN.fullmatch(value) is not None


def _hex(value, length):
    return (type(value) is str and len(value) == length and value != "0" * length
            and all(c in "0123456789abcdef" for c in value))


def _positive(value, ceiling):
    return type(value) is int and 0 < value <= ceiling


def _shape(obj, keys, message):
    _need(type(obj) is dict and obj.keys() == keys, message)


def _canonical(obj):
    return (json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True) + "\n").encode("ascii")


def _parse(raw, ceiling, kind, extra):
    def pairs(items):
        obj = dict(items)
        _need(len(obj) == len(items), "duplicate wire field")
        return obj

    def integer(text):
        _need(len(text) <= 20, "oversized wire integer")
        return int(text)

    def rejected(_):
        raise Refused("nonintegral or nonfinite wire number")

    _need(type(raw) is bytes and 0 < len(raw) <= ceiling, "expected bounded immutable bytes")
    try:
        obj = json.loads(raw.decode("ascii"), object_pairs_hook=pairs, parse_int=integer,
                         parse_constant=rejected, parse_float=rejected)
        canonical = _canonical(obj)
    except (UnicodeError, json.JSONDecodeError, RecursionError):
        raise Refused("malformed or overnested synthetic wire document") from None
    _need(raw == canonical, "noncanonical synthetic wire document")
    _shape(obj, _FRAME | extra, "wrong synthetic document fields")
    _need(type(obj["schema"]) is int and obj["schema"] == 1 and obj["kind"] == kind,
          "wrong synthetic schema or domain")
    _context(obj["context"])
    owners = _owners(obj["owners"])
    return obj, owners


def _context(obj):
    _shape(obj, _CONTEXT, "wrong synthetic context fields")
    name = obj["repository"]
    image = obj["image_id"]
    _need(type(name) is str and _REPO.fullmatch(name)
          and all(_positive(obj[k], (1 << 64) - 1) for k in ("repository_id", "run", "attempt"))
          and all(_hex(obj[k], 40) for k in ("merge", "head", "tree")) and obj["merge"] != obj["head"]
          and obj["workflow"] == _EXACT_WORKFLOW and obj["role"] == _EXACT_ROLE
          and obj["host_arch"] == obj["target_arch"] == "x64"
          and _token(image) and image.startswith("fixture-")
          and _hex(obj["owner_enrollment_sha256"], 64), "foreign or invalid synthetic context")


def _rows(rows, specifications, tag, message):
    _need(type(rows) is list and len(rows) == len(specifications), message)
    keys = sorted(specifications)
    _need(all(type(row) is dict and row.get(tag) == key for key, row in zip(keys, rows)), message)
    return dict(zip(keys, rows))


def _owners(rows):
    owners = _rows(rows, _OWNERS, "owner", "wrong, repeated or unsorted owner roster")
    names, roots, identities = set(), set(), set()
    serial_by_guid, guid_by_serial = {}, {}
    for owner, row in owners.items():
        _shape(row, _OWNER_FIELDS, "wrong owner fields")
        root = row["root"]
        _need(type(root) is str and _ROOT.fullmatch(root), "noncanonical synthetic owner root")
        _need(row["owner_type"] == _OWNERS[owner][0] and _token(row["owner_id"])
              and _hex(row["volume_guid"], 32) and _hex(row["volume_serial"], 16)
              and _hex(row["root_file_id"], 32), "wrong owner type or file authority")
        name, path = row["owner_id"].casefold(), root.casefold()
        guid, serial, file_id = row["volume_guid"], row["volume_serial"], row["root_file_id"]
        key = (guid, serial, file_id)
        _need(name not in names and path not in roots and key not in identities
              and serial_by_guid.setdefault(guid, serial) == serial
              and guid_by_serial.setdefault(serial, guid) == guid, "aliased or ambiguous synthetic owner")
        names.add(name)
        roots.add(path)
        identities.add(key)
    return owners


def _fixed(value):
    return (type(value) is list and len(value) == 4
            and all(type(n) is int and 0 <= n <= 65535 for n in value))


def _metadata(obj, kind, role, allowed_absent):
    _shape(obj, _METADATA_FIELDS, "wrong passive metadata fields")
    state = obj["state"]
    strings = (obj["file"], obj["product"])
    fixed = (obj["fixed_file"], obj["fixed_product"])
    if kind != "PE":
        _need(state == "NOT_APPLICABLE" and all(v is None for v in strings + fixed),
              "non-PE member carries PE metadata")
    elif role in allowed_absent:
        _need(state == "ABSENT" and all(v is None for v in strings + fixed),
              "independently selected absent format does not match")
    else:
        _need(any(v is not None for v in strings)
              and all(v is None or (type(v) is str and _LITERAL.fullmatch(v)) for v in strings)
              and ((state == "LITERAL_AND_FIXED" and all(_fixed(v) for v in fixed))
                   or (state == "LITERAL_WITH_NO_FIXED" and all(v is None for v in fixed))),
              "unavailable, malformed, or ambiguous passive metadata")


def _byte_cap(kind, owner):
    if kind == "PE":
        return (128 if owner == "llvm" else 32) * 1024 * 1024
    return (4 if kind == "HEADER" else 64) * 1024 * 1024


def _member(row, role, owners, allowed_absent):
    owner, path, kind, _ = _ROLES[role]
    _need(row["owner"] == owner and row["owner_id"] == owners[owner]["owner_id"]
          and row["relative_path"] == path and row["kind"] == kind
          and row["machine"] == ("x64" if kind == "PE" else None),
          "wrong member coordinates, kind or machine")
    _need(_positive(row["size"], _byte_cap(kind, owner)) and _hex(row["sha256"], 64),
          "invalid or oversized member byte evidence")
    _metadata(row["metadata"], kind, role, allowed_absent)


def _reference(obj, owners, allowed_absent):
    rows = _rows(obj["members"], _ROLES, "role", "wrong, repeated or unsorted reference roles")
    assets, assets_by_digest, selectors = {}, {}, set()
    for role, row in rows.items():
        _shape(row, _MEMBER_FIELDS | {"selector", "manifest_semantic_version"}, "wrong reference member fields")
        _member(row, role, owners, allowed_absent)
        owner, path, _, label = _ROLES[role]
        _need(row["manifest_semantic_version"] == label, "wrong reference-only manifest label")
        selector = row["selector"]
        _shape(selector, _SELECTOR_FIELDS, "wrong immutable reference selector fields")
        _need(all(_token(selector[k]) for k in ("asset_id", "signer_policy_id", "component", "member_selector"))
              and selector["member_original_path"] == path and selector["family"] == _OWNERS[owner][1]
              and _hex(selector["asset_sha256"], 64), "wrong reference asset, family or member selector")
        key = selector["asset_id"]
        immutable = selector["asset_sha256"]
        policy = (selector["signer_policy_id"], selector["family"])
        asset = (immutable, *policy)
        # Renaming the asset does not create a second member of the same bytes.
        member = (immutable, selector["member_selector"])
        _need(assets.setdefault(key, asset) == asset and member not in selectors,
              "conflicting reference asset or aliased original member selector")
        _need(assets_by_digest.setdefault(immutable, (key, *policy)) == (key, *policy),
              "conflicting canonical identity for immutable reference asset")
        selectors.add(member)
    return rows


def _observed(obj, owners, allowed_absent):
    rows = _rows(obj["members"], _ROLES, "role", "wrong, repeated or unsorted observed roles")
    file_keys = {(o["volume_guid"], o["volume_serial"], o["root_file_id"]) for o in owners.values()}
    for role, row in rows.items():
        _shape(row, _MEMBER_FIELDS | {"final_path", "file_id"}, "wrong observed member fields")
        _member(row, role, owners, allowed_absent)
        owner = owners[_ROLES[role][0]]
        _need(row["final_path"] == owner["root"] + "/" + _ROLES[role][1]
              and _hex(row["file_id"], 32), "observation does not belong to exact original owner path")
        key = (owner["volume_guid"], owner["volume_serial"], row["file_id"])
        _need(key not in file_keys, "aliased observed file identity")
        file_keys.add(key)
    return rows


def compare_synthetic_reference(expected, reference, observed):
    """Compare three canonical JSON byte documents. Refusal raises Refused.

    Only the external expected fixture supplies the pinned exact reference
    digest, context/owners and explicitly absent PE roles. The observed frame
    cannot carry selectors or declare the absence exception. The synthetic
    namespaces, role tables and bounded canonical encoding are not a
    production reference provider or a format for external attestations.
    """
    want, wanted_owners = _parse(expected, _MAX_EXPECTED, "nw51-synthetic-expected",
                                 {"reference_sha256", "absence_fixture"})
    _need(_hex(want["reference_sha256"], 64), "independent synthetic reference digest is required")
    absent = want["absence_fixture"]
    if absent is None:
        allowed_absent = frozenset()
    else:
        _shape(absent, {"format", "roles"}, "wrong independent absence fixture fields")
        roles = absent["roles"]
        _need(absent["format"] == "synthetic-pe-version-absent-v1" and type(roles) is list
              and 0 < len(roles) <= len(_ROLES)
              and all(type(k) is str and k in _ROLES and _ROLES[k][2] == "PE" for k in roles)
              and roles == sorted(set(roles)), "wrong independent absence fixture format or roles")
        allowed_absent = frozenset(roles)
    ref, ref_owners = _parse(reference, _MAX_DOCUMENT, "nw51-synthetic-reference", {"members"})
    seen, seen_owners = _parse(observed, _MAX_DOCUMENT, "nw51-synthetic-observed", {"members"})
    left = _reference(ref, ref_owners, allowed_absent)
    right = _observed(seen, seen_owners, allowed_absent)
    _need(sha256(reference).hexdigest() == want["reference_sha256"],
          "reference differs from independent synthetic digest")
    _need(ref["context"] == seen["context"] == want["context"]
          and ref_owners == seen_owners == wanted_owners,
          "foreign synthetic context or independently enrolled owners")
    for role in left:
        _need(all(left[role][field] == right[role][field] for field in _MEMBER_FIELDS),
              "synthetic measured member does not match its exact reference role")
    return SYNTHETIC_REFERENCE_PARITY
