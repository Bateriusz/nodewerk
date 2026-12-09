"""Check a pinned, offline publisher-reference receipt without creating trust.

The caller supplies immutable receipt bytes and the separately reviewed exact
digest. This boundary cannot authenticate the caller's digest, recheck any
signatures or CRLs, qualify an installation, or be used as live tool selection.
The source snapshot records only selected publisher reference coordinates.
"""
from datetime import datetime
from hashlib import sha256
from hmac import compare_digest
import json
import re
from types import MappingProxyType
from typing import NamedTuple

CHECKED_OFFLINE_REFERENCE = "CHECKED_OFFLINE_REFERENCE"
_MAX_INPUT = 64 * 1024
_MIB = 1024 * 1024
_MS_POLICY = "microsoft-explicit-root-2010"
_LLVM_POLICY = "llvm-official-release-key"
_MS_ROOT = "df545bf919a2439c36983b54cdfc903dfa4f37d3996d8d84b4c31eec6f3c163e"
_LLVM_ASSET = "3197846a2b19063687dd56e93e34cd941e3548d907f23a6131571321bdf9fe7b"
_LLVM_KEY = "B6C8F98282B944E3B0D5C2530FC3042E345AD05D"
_LLVM_DETACHED = "71b99180765fd38bd961b69567ce41aedc1ea546e9a856cf337d1976d36fb2c0"
_EXPIRED_WARNING = "CRL_VALIDATION_IGNORED_CERTIFICATE_HAS_EXPIRED"
_WARNING_ASSETS = frozenset({
    "shared-headers.msi", "a1e2a83aa8a71c48c742eeaff6e71928.cab", "e89e3dcbb016928c7e426238337d69eb.cab",
})
_POLICY_INSTANT = "2026-12-09T04:38:17Z"
_ROOT_COVERAGE = (
    "3300000015c5e76b9e029b4999000000000015",
    "330000001c489f81dfa1b0b77700000000001c",
)
_CANDIDATE = MappingProxyType({
    'arch': 'x64',
    'llvm': '20.1.8',
    'msvc_cl': '19.44.35230',
    'msvc_link': '14.44.35230.0',
    'msvc_package': '14.44.35207',
    'runner_label': 'windows-2025',
    'sdk': '10.0.26100.0',
    'vs_product': 'VS2026',
})
_EVIDENCE = MappingProxyType({
    'inventory_sha256': '040fb458034b91ee16014f8f182c2ef4c1fac7522d747781fb360948af0d2669',
    'passive_pe_fields_sha256': '8dbadae6a0bd94e51af6bfcb407fd23e150a9b0eed0a68bf3b4ffa63a71b4d5b',
    'sdk_layout_rows_sha256': '05728137545801aa6c96d8df834322a7dd76c9b0da3415d28f561218bd094e76',
})
_ASSET_SPECS = MappingProxyType({
    '69661e20556b3ca9456b946c2c881ddd.cab': ('CAB', 'windows-sdk-x64', 'sdk-tools-payload', 'microsoft-authenticode-external-cabinet-rfc3161'),
    '8125ee239710f33ea485965f76fae646.cab': ('CAB', 'windows-sdk-x64', 'sdk-um-headers-payload', 'microsoft-authenticode-external-cabinet-rfc3161'),
    'LLVM-20.1.8-win64.exe': ('LLVM_EXE', 'llvm-official-x64', 'llvm-release-x64', 'llvm-release-key-detached-signature'),
    'a1e2a83aa8a71c48c742eeaff6e71928.cab': ('CAB', 'windows-sdk-x64', 'sdk-ucrt-payload', 'microsoft-authenticode-external-cabinet-rfc3161'),
    'b2f03f34ff83ec013b9e45c7cd8e8a73.cab': ('CAB', 'windows-sdk-x64', 'sdk-ucrt-payload', 'microsoft-authenticode-external-cabinet-rfc3161'),
    'e89e3dcbb016928c7e426238337d69eb.cab': ('CAB', 'windows-sdk-x64', 'sdk-shared-headers-payload', 'microsoft-authenticode-external-cabinet-rfc3161'),
    'f9b24c8280986c0683fbceca5326d806.cab': ('CAB', 'windows-sdk-x64', 'sdk-um-libs-payload', 'microsoft-authenticode-external-cabinet-rfc3161'),
    'msvc-crt-headers-14.44.35220.vsix': ('VSIX', 'visual-studio-v143-x64', 'vs-crt-headers', 'microsoft-opc-bound-part-rfc3161'),
    'msvc-crt-x64-14.44.35226.vsix': ('VSIX', 'visual-studio-v143-x64', 'vs-desktop-release-crt-x64', 'microsoft-opc-bound-part-rfc3161'),
    'msvc-crt-x64-store-14.44.35226.vsix': ('VSIX', 'visual-studio-v143-x64', 'vs-store-package-plain-dev-crt-x64', 'microsoft-opc-bound-part-rfc3161'),
    'msvc-x64-14.44.35230.vsix': ('VSIX', 'visual-studio-v143-x64', 'vs-compiler-link-x64', 'microsoft-opc-bound-part-rfc3161'),
    'onecore-shared-headers.msi': ('MSI', 'windows-sdk-x64', 'sdk-shared-headers-layout', 'microsoft-authenticode-signed-layout-rfc3161'),
    'shared-headers.msi': ('MSI', 'windows-sdk-x64', 'sdk-um-headers-layout', 'microsoft-authenticode-signed-layout-rfc3161'),
    'shared-libs.msi': ('MSI', 'windows-sdk-x64', 'sdk-um-libs-layout', 'microsoft-authenticode-signed-layout-rfc3161'),
    'shared-tools.msi': ('MSI', 'windows-sdk-x64', 'sdk-tools-layout', 'microsoft-authenticode-signed-layout-rfc3161'),
    'ucrt-headers-libs.msi': ('MSI', 'windows-sdk-x64', 'sdk-ucrt-layout', 'microsoft-authenticode-signed-layout-rfc3161'),
})
_ROLES = MappingProxyType({
    'cl': ('vs', 'VC/Tools/MSVC/14.44.35207/bin/Hostx64/x64/cl.exe', 'PE', '19.44.35230', 'msvc-x64-14.44.35230.vsix'),
    'clang-cl': ('llvm', 'bin/clang-cl.exe', 'PE', '20.1.8', 'LLVM-20.1.8-win64.exe'),
    'link': ('vs', 'VC/Tools/MSVC/14.44.35207/bin/Hostx64/x64/link.exe', 'PE', '14.44.35230.0', 'msvc-x64-14.44.35230.vsix'),
    'lld-link': ('llvm', 'bin/lld-link.exe', 'PE', '20.1.8', 'LLVM-20.1.8-win64.exe'),
    'llvm-ar': ('llvm', 'bin/llvm-ar.exe', 'PE', '20.1.8', 'LLVM-20.1.8-win64.exe'),
    'llvm-lib': ('llvm', 'bin/llvm-lib.exe', 'PE', '20.1.8', 'LLVM-20.1.8-win64.exe'),
    'mt': ('sdk', 'bin/10.0.26100.0/x64/mt.exe', 'PE', '10.0.26100.0', '69661e20556b3ca9456b946c2c881ddd.cab'),
    'rc': ('sdk', 'bin/10.0.26100.0/x64/rc.exe', 'PE', '10.0.26100.0', '69661e20556b3ca9456b946c2c881ddd.cab'),
    'sdk-shared-header': ('sdk', 'Include/10.0.26100.0/shared/sdkddkver.h', 'HEADER', '10.0.26100.0', 'e89e3dcbb016928c7e426238337d69eb.cab'),
    'sdk-ucrt-dev-library': ('sdk', 'Lib/10.0.26100.0/ucrt/x64/ucrtd.lib', 'LIBRARY', '10.0.26100.0', 'a1e2a83aa8a71c48c742eeaff6e71928.cab'),
    'sdk-ucrt-header': ('sdk', 'Include/10.0.26100.0/ucrt/corecrt.h', 'HEADER', '10.0.26100.0', 'b2f03f34ff83ec013b9e45c7cd8e8a73.cab'),
    'sdk-ucrt-release-library': ('sdk', 'Lib/10.0.26100.0/ucrt/x64/libucrt.lib', 'LIBRARY', '10.0.26100.0', 'a1e2a83aa8a71c48c742eeaff6e71928.cab'),
    'sdk-um-header': ('sdk', 'Include/10.0.26100.0/um/Windows.h', 'HEADER', '10.0.26100.0', '8125ee239710f33ea485965f76fae646.cab'),
    'sdk-um-library': ('sdk', 'Lib/10.0.26100.0/um/x64/kernel32.Lib', 'LIBRARY', '10.0.26100.0', 'f9b24c8280986c0683fbceca5326d806.cab'),
    'vc-crt-dev-library': ('vs', 'VC/Tools/MSVC/14.44.35207/lib/x64/msvcrtd.lib', 'LIBRARY', '14.44.35207', 'msvc-crt-x64-store-14.44.35226.vsix'),
    'vc-crt-release-library': ('vs', 'VC/Tools/MSVC/14.44.35207/lib/x64/libcmt.lib', 'LIBRARY', '14.44.35207', 'msvc-crt-x64-14.44.35226.vsix'),
    'vc-stl-dev-library': ('vs', 'VC/Tools/MSVC/14.44.35207/lib/x64/msvcprtd.lib', 'LIBRARY', '14.44.35207', 'msvc-crt-x64-store-14.44.35226.vsix'),
    'vc-stl-header': ('vs', 'VC/Tools/MSVC/14.44.35207/include/yvals_core.h', 'HEADER', '14.44.35207', 'msvc-crt-headers-14.44.35220.vsix'),
    'vc-stl-release-library': ('vs', 'VC/Tools/MSVC/14.44.35207/lib/x64/libcpmt.lib', 'LIBRARY', '14.44.35207', 'msvc-crt-x64-14.44.35226.vsix'),
    'vc-vcruntime-dev-library': ('vs', 'VC/Tools/MSVC/14.44.35207/lib/x64/vcruntimed.lib', 'LIBRARY', '14.44.35207', 'msvc-crt-x64-store-14.44.35226.vsix'),
})
_SDK_ROWS = MappingProxyType({
    'mt': ('shared-tools.msi', '9b9257041997ceef1359e571f6dfcd10cbcbbbb17db6d90e1d0676d619ec110f'),
    'rc': ('shared-tools.msi', '35c762443fac4865b8def16a0b09e135052fca1a65e84b66cfe0178364d9d90b'),
    'sdk-shared-header': ('onecore-shared-headers.msi', '3bccbe07d8856829303b1479127e5bacc1257297ecff365cd591a89a1d6df35a'),
    'sdk-ucrt-dev-library': ('ucrt-headers-libs.msi', '189f57c92de452627da0528fd3c127e0e94b2a94d5a2c259ef2f8aa07621a92d'),
    'sdk-ucrt-header': ('ucrt-headers-libs.msi', '0f9b5d77c740dd11369c0518c3f56f708158e2ae438fcfd996b4707aafe76112'),
    'sdk-ucrt-release-library': ('ucrt-headers-libs.msi', 'ec92dfedf061fc745a92316bbfbd3e3b8cf9f25eb774742725592aa78bed2bc7'),
    'sdk-um-header': ('shared-headers.msi', '48e5996bba892ad0b1502a39c0710b9c75f4a20d980d3961a339777c9fb32138'),
    'sdk-um-library': ('shared-libs.msi', '604cc4d8e086d03dab86b58eab7c421a395ae90982ba5ce805daa2c26f5d5320'),
})
_CRLS = MappingProxyType({
    'code-signing-2024': (
        'Microsoft Windows Code Signing PCA 2024',
        'fe229efc927f6d77b738896752a21803a59736baa17bf5be9a50c72e219cbcd2',
        'https://www.microsoft.com/pkiops/crl/Microsoft%20Windows%20Code%20Signing%20PCA%202024.crl',
        '0x40',
        'bbd90daf2bae8c5818351d53de54c33cd849c01c366857067ce29a0ef0f4f8fc',
        '2026-11-02T19:06:40Z',
        '2027-02-01T07:26:40Z',
        'examined-code-signing-leaf-serials',
    ),
    'root-2010': (
        'Microsoft Root Certificate Authority 2010',
        'df545bf919a2439c36983b54cdfc903dfa4f37d3996d8d84b4c31eec6f3c163e',
        'https://crl.microsoft.com/pki/crl/products/MicRooCerAut_2010-06-23.crl',
        '0x58',
        '2bd740a48f969968150a47f57689ff0c79c7d85ea546cd1ee816dfefbbd28371',
        '2026-11-16T21:38:53Z',
        '2027-02-15T09:58:53Z',
        'examined-intermediate-ca-serials',
    ),
    'timestamp-2010': (
        'Microsoft Time-Stamp PCA 2010',
        'ebec1edd9e140d9c105cc62b15a915c5443ddc514a35e5773c09afb0274c7ba5',
        'https://www.microsoft.com/pkiops/crl/Microsoft%20Time-Stamp%20PCA%202010%281%29.crl',
        '0x9f',
        'c02a31d03a5caad7aba4e6358a800c70e37dbdc7e64aed737f027597890f5420',
        '2026-10-26T19:33:19Z',
        '2027-01-25T07:53:19Z',
        'examined-time-stamp-leaf-serials',
    ),
})

_LOCATORS = MappingProxyType({
    "69661e20556b3ca9456b946c2c881ddd.cab": ("Win11SDK_10.0.26100", "Installers/69661e20556b3ca9456b946c2c881ddd.cab", 18765376),
    "8125ee239710f33ea485965f76fae646.cab": ("Win11SDK_10.0.26100", "Installers/8125ee239710f33ea485965f76fae646.cab", 5798683),
    "a1e2a83aa8a71c48c742eeaff6e71928.cab": ("Win11SDK_10.0.26100", "Installers/a1e2a83aa8a71c48c742eeaff6e71928.cab", 27745069),
    "b2f03f34ff83ec013b9e45c7cd8e8a73.cab": ("Win11SDK_10.0.26100", "Installers/b2f03f34ff83ec013b9e45c7cd8e8a73.cab", 157078),
    "e89e3dcbb016928c7e426238337d69eb.cab": ("Win11SDK_10.0.26100", "Installers/e89e3dcbb016928c7e426238337d69eb.cab", 922291),
    "f9b24c8280986c0683fbceca5326d806.cab": ("Win11SDK_10.0.26100", "Installers/f9b24c8280986c0683fbceca5326d806.cab", 7284850),
    "msvc-crt-headers-14.44.35220.vsix": ("Microsoft.VC.14.44.17.14.CRT.Headers.base", "Microsoft.VC.14.44.17.14.CRT.Headers.base.vsix", 2128977),
    "msvc-crt-x64-14.44.35226.vsix": ("Microsoft.VC.14.44.17.14.CRT.x64.Desktop.base", "Microsoft.VC.14.44.17.14.CRT.x64.Desktop.base.vsix", 51521199),
    "msvc-crt-x64-store-14.44.35226.vsix": ("Microsoft.VC.14.44.17.14.CRT.x64.Store.base", "Microsoft.VC.14.44.17.14.CRT.x64.Store.base.vsix", 28032384),
    "msvc-x64-14.44.35230.vsix": ("Microsoft.VC.14.44.17.14.Tools.HostX64.TargetX64.base", "Microsoft.VC.14.44.17.14.Tools.HostX64.TargetX64.base.vsix", 26662736),
    "onecore-shared-headers.msi": ("Win11SDK_10.0.26100", "Installers/Windows SDK for Windows Store Apps Headers OnecoreUap-x86_en-us.msi", 471040),
    "shared-headers.msi": ("Win11SDK_10.0.26100", "Installers/Windows SDK for Windows Store Apps Headers-x86_en-us.msi", 1064960),
    "shared-libs.msi": ("Win11SDK_10.0.26100", "Installers/Windows SDK for Windows Store Apps Libs-x86_en-us.msi", 528384),
    "shared-tools.msi": ("Win11SDK_10.0.26100", "Installers/Windows SDK for Windows Store Apps Tools-x86_en-us.msi", 516096),
    "ucrt-headers-libs.msi": ("Win11SDK_10.0.26100", "Installers/Universal CRT Headers Libraries and Sources-x86_en-us.msi", 589824),
})

_PE_KEYS = ("file_literal", "product_literal", "fixed_file", "fixed_product")
_SDK_FIXED = (10, 0, 26100, 9457)
_SDK_LITERAL = "10.0.26100.9457"
_LINK_FIXED = (14, 44, 35230, 0)
_LLVM_FIXED = (20, 1, 8, 0)
_ZERO_VERSION = (0, 0, 0, 0)
_PE_VALUES = MappingProxyType({
    "cl": ("19.44.35230.0", "14.44.35230.0", (19, 44, 35230, 0), _LINK_FIXED),
    "link": ("14.44.35230.0", "14.44.35230.0", _LINK_FIXED, _LINK_FIXED),
    "clang-cl": ("20.1.8", "20.1.8", _LLVM_FIXED, _ZERO_VERSION),
    "lld-link": ("0", "0", _LLVM_FIXED, _ZERO_VERSION),
    "llvm-ar": ("0", "0", _LLVM_FIXED, _ZERO_VERSION),
    "llvm-lib": ("0", "0", _LLVM_FIXED, _ZERO_VERSION),
    "rc": (_SDK_LITERAL + " (WinBuild.160101.0800)", _SDK_LITERAL, _SDK_FIXED, _SDK_FIXED),
    "mt": (_SDK_LITERAL + " (WinBuild.160101.0800)", _SDK_LITERAL, _SDK_FIXED, _SDK_FIXED),
})
_ASSET_CAPS = MappingProxyType({"CAB": 256 * _MIB, "MSI": 64 * _MIB,
                                "VSIX": 256 * _MIB, "LLVM_EXE": 512 * _MIB})
_MEMBER_KEYS = {"asset", "kind", "machine", "original_member", "owner", "passive_versions",
                "relative_path", "release_or_selected_root_label", "size", "sha256", "version_resource_zero_tail_bytes"}
_CRL_KEYS = ("issuer_name", "issuer_cert_sha256", "https_url", "number", "sha256",
             "this_update", "next_update", "coverage")
_MSI_KEY = re.compile(r"[A-Za-z_][A-Za-z0-9_.]{0,95}")
_MSI_NAMES = re.compile(r"[A-Za-z0-9_. -]{1,63}(?:\|[A-Za-z0-9_. -]{1,63})?")
_SERIAL = re.compile(r"[1-9a-f][0-9a-f]{1,39}")
_UTC = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,3})?Z")


class Refused(ValueError):
    """The input is outside this exact, offline reference contract."""


class MemberCoordinate(NamedTuple):
    role: str
    relative_path: str
    size: int
    sha256: str
    asset: str
    asset_sha256: str
    original_member: str


class CheckedReceipt(NamedTuple):
    status: str
    sha256: str
    members: tuple[MemberCoordinate, ...]


def _need(condition, reason):
    if not condition:
        raise Refused(reason)


def _shape(obj, keys, reason):
    _need(type(obj) is dict and obj.keys() == set(keys), reason)


def _hex(value, count=64):
    return (type(value) is str and len(value) == count and value != "0" * count
            and all(c in "0123456789abcdef" for c in value))


def _bounded(value, end, begin=1):
    return type(value) is int and begin <= value <= end


def _match(pattern, value):
    return type(value) is str and pattern.fullmatch(value) is not None


def _coordinate_time(value):
    _need(_match(_UTC, value), "invalid recorded UTC coordinate")
    try:
        # The clock is intentionally not read. This is purely a signed-audit
        # date coordinate, never a present certificate/CRL validity check.
        return datetime.fromisoformat(value[:-1])
    except ValueError:
        raise Refused("invalid recorded calendar date") from None


def _canonical(obj):
    return (json.dumps(obj, sort_keys=True, indent=2, separators=(",", ": "), ensure_ascii=True) + "\n").encode("ascii")


def _digest(data):
    return sha256(data).hexdigest()


def _load(raw, expected_sha256):
    def pairs(items):
        values = dict(items)
        _need(len(values) == len(items), "duplicate receipt field")
        return values

    def integer(value):
        _need(len(value) <= 16, "oversized receipt integer")
        return int(value)

    def wrong(_):
        raise Refused("float or nonfinite receipt number")

    _need(_hex(expected_sha256), "separate exact receipt digest required")
    _need(type(raw) is bytes and 0 < len(raw) <= _MAX_INPUT, "bounded immutable receipt bytes required")
    _need(compare_digest(_digest(raw), expected_sha256), "receipt differs from separately pinned digest")
    try:
        obj = json.loads(raw.decode("ascii"), object_pairs_hook=pairs, parse_int=integer,
                         parse_constant=wrong, parse_float=wrong)
        canonical = _canonical(obj)
    except (UnicodeError, json.JSONDecodeError, RecursionError):
        raise Refused("malformed or overnested offline reference") from None
    _need(raw == canonical, "noncanonical receipt bytes")
    return obj


def _asset_audit(asset_name, item, kind, audit_instant):
    audit = item["audit"]
    if kind == "LLVM_EXE":
        _shape(audit, {"key_fingerprint", "detached_signature_sha256", "method", "caveats", "tool_warning_literals"},
               "wrong detached LLVM evidence shape")
        _need(item["publisher_policy"] == _LLVM_POLICY and item["sha256"] == _LLVM_ASSET
              and audit["key_fingerprint"] == _LLVM_KEY and audit["detached_signature_sha256"] == _LLVM_DETACHED
              and audit["method"] == "gpg-validsig-exact-published-fingerprint"
              and audit["caveats"] == ["GPG_KEYRING_TRUST_NOT_ASSERTED"]
              and audit["tool_warning_literals"] == ["gpg: WARNING: Using untrusted key!"],
              "wrong LLVM reference coordinates")
        return None
    _locator(asset_name, item)
    _need(item["publisher_policy"] == _MS_POLICY, "foreign Microsoft offline policy")
    shared = {"method", "authenticated_timestamp", "signer_serial", "timestamp_signer_serial",
              "caveats", "tool_warning_literals"}
    if kind == "VSIX":
        extra = {"signer_cert_sha256", "timestamp_signer_cert_sha256"}
        _shape(audit, shared | extra, "wrong OPC audit shape")
        _need(all(_hex(audit[k]) for k in extra) and audit["method"] == "opc-part-and-rfc3161-imprint-audit"
              and audit["caveats"] == audit["tool_warning_literals"] == [], "wrong offline OPC signer/part scope")
    else:
        _shape(audit, shared, "wrong MSI or CAB audit shape")
        codes = ["HTTP_CRL_RETRIEVAL_FAILED_CHECKED_LOCAL_SNAPSHOTS_USED"]
        literals = []
        if asset_name in _WARNING_ASSETS:
            codes.append(_EXPIRED_WARNING)
            literals.append("Warning: Ignoring 'certificate has expired' error for CRL validation")
        _need(audit["method"] == "authenticode-rfc3161-with-explicit-local-crls" and audit["caveats"] == codes
              and audit["tool_warning_literals"] == literals,
              "wrong SDK certificate/CRL audit caveats")
    _need(_match(_SERIAL, audit["signer_serial"]) and _match(_SERIAL, audit["timestamp_signer_serial"])
          and _coordinate_time(audit["authenticated_timestamp"]) < audit_instant,
          "invalid or out-of-order offline signer coordinates")
    return audit["signer_serial"], audit["timestamp_signer_serial"]


def _locator(name, item):
    locator = item["catalog_locator"]
    _shape(locator, {"package_id", "payload_name", "advertised_size", "reported_sha256",
                     "scope", "size_relationship"}, "wrong unsigned locator row fields")
    package, payload, size = _LOCATORS[name]
    relationship = "matches-retained-asset" if item["size"] == size else "differs-from-retained-asset"
    _need(locator["scope"] == "unsigned-locator-row-only" and
          (locator["package_id"], locator["payload_name"], locator["advertised_size"]) == (package, payload, size)
          and locator["reported_sha256"] == item["sha256"] and locator["size_relationship"] == relationship,
          "wrong signed asset/unauthenticated locator identity or size disclosure")


def _assets(assets, audit_instant):
    _shape(assets, _ASSET_SPECS, "wrong exact publisher asset names")
    keys = ("kind", "owner_type", "family", "proof_kind")
    immutable_assets = set()
    signing, stamping = set(), set()
    for name, spec in _ASSET_SPECS.items():
        row = assets[name]
        fields = {*keys, "publisher_policy", "size", "sha256", "audit"}
        if name in _LOCATORS:
            fields.add("catalog_locator")
        _shape(row, fields, "wrong publisher asset fields")
        _need(tuple(row[k] for k in keys) == spec, "wrong publisher package family, owner or proof")
        kind = spec[0]
        digest = row["sha256"]
        _need(_hex(digest) and digest not in immutable_assets and _bounded(row["size"], _ASSET_CAPS[kind]),
              "aliased or invalid immutable publisher asset bytes")
        immutable_assets.add(digest)
        signatures = _asset_audit(name, row, kind, audit_instant)
        if signatures:
            signing.add(signatures[0])
            stamping.add(signatures[1])
    return signing, stamping


def _microsoft(microsoft, assets):
    _shape(microsoft, {"policy_id", "root_cert_sha256", "catalog_authority", "sdk_join", "crl_audit"},
           "wrong Microsoft offline trust coordinates")
    _need(microsoft["policy_id"] == _MS_POLICY and microsoft["root_cert_sha256"] == _MS_ROOT
          and microsoft["catalog_authority"] == "locator-only-channel-advertised-digest-did-not-match"
          and microsoft["sdk_join"] == "locator-row-digest-plus-signed-msi-media-member-and-independently-signed-cab",
          "wrong Microsoft root, unauthenticated locator, or separate SDK CAB proof")
    crl_audit = microsoft["crl_audit"]
    _shape(crl_audit, {"observed_at", "scope", "result", "snapshots"}, "wrong CRL audit fields")
    _need(crl_audit["observed_at"] == _POLICY_INSTANT
          and crl_audit["scope"] == "dated-signed-snapshots-no-historical-or-current-revocation-conclusion"
          and crl_audit["result"] == "examined-serials-not-listed-in-these-snapshots",
          "wrong date-bounded CRL observation scope")
    instant = _coordinate_time(crl_audit["observed_at"])
    signers, timestamps = _assets(assets, instant)
    coverage = {"root-2010": list(_ROOT_COVERAGE), "code-signing-2024": sorted(signers),
                "timestamp-2010": sorted(timestamps)}
    snapshots = crl_audit["snapshots"]
    _shape(snapshots, _CRLS, "wrong dated CRL inventory")
    for identity, spec in _CRLS.items():
        row = snapshots[identity]
        _shape(row, {*_CRL_KEYS, "examined_serials"}, "wrong CRL snapshot fields")
        _need(tuple(row[k] for k in _CRL_KEYS) == spec and row["examined_serials"] == coverage[identity]
              and _coordinate_time(row["this_update"]) <= instant < _coordinate_time(row["next_update"]),
              "wrong exact CRL issuer, digest, snapshot interval or serial coverage")


def _literal_and_fixed(role, version, zero_tail):
    _shape(version, _PE_KEYS, "wrong passive version field inventory")
    expected = _PE_VALUES.get(role)
    tail = (4 if role in {"rc", "mt"} else 0) if expected is not None else None
    _need(type(zero_tail) is type(tail) and zero_tail == tail, "wrong passive resource diagnostic")
    for i, key in enumerate(_PE_KEYS):
        field = version[key]
        _shape(field, {"state", "value"}, "wrong typed passive version field")
        state, value = field["state"], field["value"]
        if state == "OBSERVED":
            if i < 2:
                _need(type(value) is str and 0 < len(value) <= 160 and value.isascii() and value.isprintable(),
                      "invalid passive version literal")
            else:
                _need(type(value) is list and len(value) == 4 and all(_bounded(n, 65535, 0) for n in value),
                      "invalid fixed version words")
                value = tuple(value)
        else:
            _need(state in ("ABSENT", "UNOBSERVED", "NOT_APPLICABLE") and value is None,
                  "missing or ambiguous passive version field")
        if expected is None:
            _need(state == "NOT_APPLICABLE", "non-PE member carries passive version evidence")
        else:
            # There were observations for all eight exact PEs in this v1
            # reference. Missing and unobserved values cannot substitute.
            _need(state == "OBSERVED" and value == expected[i], "wrong exact passive version observation")


def _unique_key(registry, key, original):
    _need(registry.setdefault(key, original) == original, "case-aliased or contradictory MSI key")


def _sdk_role(role, member, expected_path, layout_keys):
    layout_asset, row_digest = _SDK_ROWS[role]
    _need(member["layout_asset"] == layout_asset, "wrong signed MSI source for SDK role")
    row = member["layout_row"]
    _shape(row, {"component_key", "directory_key", "directory_lineage", "file_key",
                 "file_name", "file_size", "media", "sequence"}, "wrong signed MSI row fields")
    file_key, component, dir_key, spelling = (
        row[k] for k in ("file_key", "component_key", "directory_key", "file_name")
    )
    _need(all(_match(_MSI_KEY, k) for k in (file_key, component, dir_key))
          and _match(_MSI_NAMES, spelling), "invalid normalized MSI original keys")
    _need(file_key == member["original_member"] and _bounded(row["file_size"], 64 * _MIB)
          and row["file_size"] == member["size"], "wrong MSI File key, CAB member or equal-sized row")
    for domain, key in (("File", file_key), ("Component", component)):
        alias = (layout_asset, domain, key.casefold())
        _need(alias not in layout_keys, "duplicated or case-aliased MSI File/Component key")
        layout_keys[alias] = key

    lineage = row["directory_lineage"]
    _need(type(lineage) is list and 6 <= len(lineage) <= 12, "invalid signed MSI directory lineage")
    current, visited, names = dir_key, set(), []
    for entry in lineage:
        _need(type(entry) is list and len(entry) == 3, "invalid normalized MSI Directory row")
        key, parent, exact_name = entry
        _need(_match(_MSI_KEY, key) and (parent == "" or _match(_MSI_KEY, parent))
              and _match(_MSI_NAMES, exact_name) and key == current and key.casefold() not in visited,
              "broken or case-aliased signed MSI directory chain")
        visited.add(key.casefold())
        _unique_key(layout_keys, (layout_asset, "Directory", key.casefold()), tuple(entry))
        current = parent
        if key != "TARGETDIR" and exact_name != ".":
            names.append(exact_name.split("|")[-1])
    _need(lineage[-1] == ["TARGETDIR", "", "SourceDir"]
          and "/".join([*reversed(names), spelling.split("|")[-1]]) == "Windows Kits/10/" + expected_path,
          "signed MSI original spelling/installed role mismatch")

    media = row["media"]
    _shape(media, {"disk_id", "external_cabinet_name", "last_sequence", "previous_last_sequence"},
           "wrong signed MSI Media row fields")
    prev, last, seq = media["previous_last_sequence"], media["last_sequence"], row["sequence"]
    _need(_bounded(media["disk_id"], 65535) and _bounded(prev, 65535, 0)
          and _bounded(last, 65535) and _bounded(seq, 65535) and prev < seq <= last
          and media["external_cabinet_name"] == member["asset"],
          "wrong external cabinet or MSI sequence interval")
    # Independent reviewed source-row coordinates protect original selectors
    # and Media interval even if a different receipt digest is supplied.
    _need(_digest(_canonical(row)) == row_digest, "foreign exact signed MSI layout role row")


def _members(roles, assets):
    _shape(roles, _ROLES, "wrong exact 20 publisher reference roles")
    seen, seen_paths, layout_keys, checked = set(), set(), {}, []
    for role, spec in _ROLES.items():
        owner, path, kind, label, asset = spec
        member = roles[role]
        _shape(member, _MEMBER_KEYS | ({"layout_asset", "layout_row"} if owner == "sdk" else set()),
               "wrong publisher member role fields")
        _need((member["owner"], member["relative_path"], member["kind"],
               member["release_or_selected_root_label"], member["asset"]) == spec,
              "wrong original asset, family, role, or installed coordinate")
        ceiling = (128 if owner == "llvm" else 32) if kind == "PE" else (4 if kind == "HEADER" else 64)
        _need(_bounded(member["size"], ceiling * _MIB) and _hex(member["sha256"])
              and member["machine"] == ("x64" if kind == "PE" else None), "invalid member byte or machine evidence")
        selector = member["original_member"]
        if owner == "sdk":
            _sdk_role(role, member, path, layout_keys)
        else:
            _need(selector == ("Contents/" + path if owner == "vs" else path),
                  "wrong exact original OPC or LLVM member selector")
        key = (assets[asset]["sha256"], selector)
        path_key = (owner, path.casefold())
        _need(key not in seen and path_key not in seen_paths, "aliased publisher asset/member or path identity")
        seen.add(key)
        seen_paths.add(path_key)
        _literal_and_fixed(role, member["passive_versions"], member["version_resource_zero_tail_bytes"])
        checked.append(MemberCoordinate(role, path, member["size"], member["sha256"],
                                        asset, assets[asset]["sha256"], selector))
    return tuple(checked)


def check_offline_reference(raw, *, expected_sha256):
    """Validate immutable offline reference bytes; never authenticate the anchor.

    Only code already holding the externally reviewed exact digest may select
    the receipt. This module has no selecting callers, defaults, host source,
    certificate checks, lifecycle decisions, or live/production mode.
    """
    doc = _load(raw, expected_sha256)
    _shape(doc, {"schema", "purpose", "candidate", "evidence", "assets", "roles", "microsoft", "llvm"},
           "wrong offline publisher reference envelope")
    _need(type(doc["schema"]) is int and doc["schema"] == 1
          and doc["purpose"] == "nw51-offline-publisher-reference-only"
          and doc["candidate"] == _CANDIDATE and doc["evidence"] == _EVIDENCE
          and doc["llvm"] == {"policy_id": _LLVM_POLICY,
                             "proof": "detached-signature-and-independently-checked-published-key"},
          "wrong reference-only purpose, candidate, or independent audit coordinates")
    _microsoft(doc["microsoft"], doc["assets"])
    checked = _members(doc["roles"], doc["assets"])
    return CheckedReceipt(CHECKED_OFFLINE_REFERENCE, expected_sha256, checked)
