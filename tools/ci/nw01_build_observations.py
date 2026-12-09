"""Independent parent checks for private, nonphysical NW-01 BuildChecks work."""
from __future__ import annotations

from hashlib import sha256
import json
import os
from pathlib import Path, PureWindowsPath
import re
import stat
import struct
import sys

if __package__:
    from . import nw01_stat_custody as custody
else:
    import nw01_stat_custody as custody

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from dependency_check import DependencyClosureError, parse_pe64_sections_and_imports, verify_closure
from offline_shader_pack import check_hlsl_source_constraints, validate_dxil_container
from schema_validator import validate_all_repository_artifacts
from size_ledger import load_dxc_reported_versions, measure_nw01_build_size
from verify_nw01 import parse_pdb_guid_and_age

_OBSERVATION_ROLES = {
    "clang-a": ("clang-cl-lld", "release"),
    "clang-b": ("clang-cl-lld", "release"),
    "msvc-a": ("msvc-ltcg", "release"),
    "msvc-b": ("msvc-ltcg", "release"),
    "clang-dev": ("clang-cl-lld", "dev"),
    "msvc-dev": ("msvc-ltcg", "dev"),
}
_FIXTURES = {
    "empty_player": "nw_empty_player.exe",
    "clear_present": "nw_clear_present_fixture.exe",
    "compute_shader": "nw_compute_shader_fixture.exe",
}
_CHECK_SHARDS = {
    "offline_shader": "shader",
    "reproducibility_build": "clang-repro",
    "msvc_ltcg_build": "msvc-repro",
    "clang_debug_symbols": "clang-pdb",
    "msvc_debug_symbols": "msvc-pdb",
}
_REQUIRED = ("schemas", "dependency_closures", *_CHECK_SHARDS)
_SHARDS = (*_CHECK_SHARDS.values(), "closure", "size")
_CASES = (
    ("OsVersionUnsupported", "platform_bootstrap", 11),
    ("InboxRuntimeBlocker", "device_and_capability", 25),
    ("PresentationOccluded", "resource_and_queue_init", 36),
    ("ComputeVerificationFailed", "gpu_execution_and_validation", 60),
    ("D3D12ValidationError", "gpu_execution_and_validation", 61),
)
_BLOCKER_FIELDS = ["win_build", "d3d12_dll", "feature", "summary", "recovery"]
_MANIFEST = "benchmarks/toolchain-manifest.v1.json"
_CONFIGURE_AUTHORITY = "current-source-v1"
_CONFIGURE_LATCH = ".nw-hosted-configure-v1"
_MAX_REPORT = 4 * 1024 * 1024
_MAX_PE = 32 * 1024 * 1024
_MAX_PDB = 96 * 1024 * 1024
_MAX_TOOL = 256 * 1024 * 1024


def _need(condition, reason):
    if not condition:
        raise ValueError("NW-01 private work: " + reason)


def _sha(raw):
    return sha256(raw).hexdigest()


def _hex(value, length=64):
    return type(value) is str and re.fullmatch(r"[0-9a-f]{%d}" % length, value) is not None


def _ordinary(path, *, directory=False):
    _need(path.is_absolute() and ".." not in path.parts, "nonabsolute or aliased observation path")
    for item in (path, *path.parents):
        info = item.lstat()
        _need(not (getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT),
              "reparse point in observation path")
        if item == path and not directory:
            _need(stat.S_ISREG(info.st_mode) and info.st_nlink == 1, "nonordinary or linked observation")
            leaf = info
        else:
            _need(stat.S_ISDIR(info.st_mode), "nonordinary observation directory")
            if item == path:
                leaf = info
    _need(path.resolve(strict=True) == path, "redirected observation path")
    return leaf


def _read(path, limit, *, digest_only=False):
    def pathname():
        try:
            info = _ordinary(path)
        except (OSError, ValueError, TypeError, AttributeError):
            raise custody.CustodyError(custody.Stage.PATH) from None
        return custody.signature(info, custody.Stage.PATH)

    original = pathname()
    if not 0 < original.size <= limit:
        raise custody.CustodyError(custody.Stage.LENGTH)
    try:
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0))
        try:
            stream = os.fdopen(fd, "rb")
        except BaseException:
            os.close(fd)
            raise
    except (OSError, ValueError):
        raise custody.CustodyError(custody.Stage.HANDLE) from None

    def descriptor():
        try:
            info = os.fstat(stream.fileno())
        except (OSError, ValueError):
            raise custody.CustodyError(custody.Stage.HANDLE) from None
        return custody.signature(info, custody.Stage.HANDLE)

    with stream:
        before = descriptor()
        if not custody.cross_matches(original, before):
            raise custody.CustodyError(custody.Stage.IDENTITY)
        try:
            if digest_only:
                digest = sha256()
                remaining = original.size
                while remaining:
                    chunk = stream.read(min(remaining, 1024 * 1024))
                    if not chunk:
                        raise custody.CustodyError(custody.Stage.LENGTH)
                    digest.update(chunk)
                    remaining -= len(chunk)
                length_ok = not stream.read(1)
                result = digest.hexdigest()
            else:
                result = stream.read(original.size + 1)
                length_ok = len(result) == original.size
        except (OSError, ValueError):
            raise custody.CustodyError(custody.Stage.LENGTH) from None
        after = descriptor()
        final = pathname()
        if before != after or original != final or not custody.cross_matches(final, after):
            raise custody.CustodyError(custody.Stage.IDENTITY)
        if not length_ok:
            raise custody.CustodyError(custody.Stage.LENGTH)
    return result


def _names(path, expected, *, exact=True):
    _ordinary(path, directory=True)
    # Named observation folders are small. Never recursively inspect an
    # attacker-chosen build subtree or enumerate an unbounded directory.
    with os.scandir(path) as entries:
        found = set()
        for entry in entries:
            _need(entry.name not in found and (not exact or entry.name in expected)
                  and len(found) < 128, "unexpected observation directory inventory")
            found.add(entry.name)
    _need(expected <= found and (not exact or found == expected), "missing observation directory member")


def _json(raw):
    def pairs(items):
        result = dict(items)
        _need(len(result) == len(items), "duplicate report field")
        return result

    def reject_numeric(_value):
        raise ValueError("NW-01 private work: nonfinite report value")

    _need(type(raw) is bytes and 0 < len(raw) <= _MAX_REPORT, "invalid report byte snapshot")
    value = json.loads(raw.decode("utf-8"), object_pairs_hook=pairs, parse_constant=reject_numeric)
    _need(type(value) is dict, "report must be an object")
    return value


def _same(got, expected, reason):
    # JSON round trip is type-sensitive (True != 1 and 1 != 1.0 here).
    def canonical(value):
        return json.dumps(value, sort_keys=True, ensure_ascii=True, separators=(",", ":"), allow_nan=False)
    _need(canonical(got) == canonical(expected), reason)


def _shape(doc, keys, reason):
    _need(type(doc) is dict and doc.keys() == set(keys.split()), reason)


def _path(value):
    _need(type(value) is str and 0 < len(value) <= 8192
          and not any(c in value for c in ("\0", "\r", "\n")), "invalid configured path")
    candidate = Path(value)
    _need(candidate.is_absolute(), "configured path is not absolute")
    return candidate


def _roles(context):
    return {key: value for key, value in context.items() if key != "dxc_path"}


def _verify_claims(summary, context, members, schema_count):
    _same(summary.get("invocation_context"), _roles(context), "foreign child run or tool identity")
    _same({key: summary.get(key) for key in ("mode", "source_commit", "gate_status",
          "physical_fixture_execution_verified", "build_checks_passed", "full_baseline_passed",
          "missing_prerequisites", "concrete_failures", "missing_required_checks", "required_check_names")},
          {"mode": "BuildChecks", "source_commit": context["source"], "gate_status": "build_checks_ready_for_parent_recovery",
           "physical_fixture_execution_verified": False, "build_checks_passed": False,
           "full_baseline_passed": False, "missing_prerequisites": [], "concrete_failures": [],
           "missing_required_checks": [], "required_check_names": list(_REQUIRED)}, "contradictory status or prerequisite")
    _same(summary.get("observed_member_sha256"),
          {name: _sha(raw) for name, raw in members.items() if name != "build-checks.json"},
          "child member identities do not match captured reports")
    _same(summary.get("checks"), {
        "schemas": {"passed": True, "validated_count": schema_count},
        "dependency_closures": {"passed": True, "measured_fixture_count": 12},
        "size_ledgers": {"passed": False, "contracts_valid": True, "comparison_verified": False,
                         "recorded_to": "measurements/size.json"},
        **{check: {"passed": True, "recorded_to": f"measurements/{stem}.json"}
           for check, stem in _CHECK_SHARDS.items()},
    }, "missing, skipped or foreign child check roster")


def _verify_configure_binding(build, repo, role, pin_sha256, cache_text):
    _need(_hex(pin_sha256) and build.name == role, "invalid hosted configure expectation")
    entries = {
        "NW_HOSTED_CONFIGURE_AUTHORITY": f"STRING={_CONFIGURE_AUTHORITY}",
        "NW_HOSTED_CONFIGURE_PIN_SHA256": f"STRING={pin_sha256}",
        "NW_TOOLCHAIN_MANIFEST_JSON": f"FILEPATH={(repo / _MANIFEST).as_posix()}",
    }
    # Count raw entries by exact key even when their spelling has a wrong type.
    # The generic CMake-cache parser below only accepts conventional types.
    found = {key: [] for key in entries}
    for line in cache_text.split("\n"):
        match = re.match(r'^\s*"?([A-Za-z0-9_]+)"?(?=[:=\s]|$)', line)
        if match and match[1] in found:
            found[match[1]].append(line)
    _need(all(found[key] == [f"{key}:{value}"] for key, value in entries.items()),
          "cache does not bind exact hosted configure authority, pin and manifest path")
    _ordinary(repo / _MANIFEST)
    expected = f"{_CONFIGURE_AUTHORITY}\n{role}\n{pin_sha256}\n".encode("ascii")
    _need(_read(build / _CONFIGURE_LATCH, len(expected)) == expected,
          "private hosted configure latch differs from its expected role or pin")


def _cache(build, repo, role, cmake, parent_dxc, tool_digests, pin_sha256):
    toolchain, profile = _OBSERVATION_ROLES[role]
    data = _read(build / "CMakeCache.txt", _MAX_REPORT)
    metadata = _read(build / "CMakeFiles" / cmake / "CMakeCXXCompiler.cmake", _MAX_REPORT)
    cache_text = data.decode("utf-8").replace("\r\n", "\n")
    _verify_configure_binding(build, repo, role, pin_sha256, cache_text)
    pairs = re.findall(r"^(\w+):[A-Z]+=(.*)$", cache_text, re.M)
    cache = dict(pairs)
    _need(len(cache) == len(pairs), "duplicate configured cache identity")
    _need(_path(cache.get("CMAKE_HOME_DIRECTORY")).resolve(strict=True) == repo
          and _path(cache.get("CMAKE_CACHEFILE_DIR")).resolve(strict=True) == build
          and cache.get("NW_ACTIVE_TOOLCHAIN_ID") == toolchain and cache.get("NW_BUILD_PROFILE") == profile
          and cache.get("CMAKE_BUILD_TYPE") == ("Debug" if profile == "dev" else "MinSizeRel")
          and cache.get("NW_ENFORCE_PINNED_TOOLCHAIN") == "ON" and cache.get("CMAKE_GENERATOR") == "Ninja"
          and [cache.get(f"CMAKE_CACHE_{field}_VERSION") for field in ("MAJOR", "MINOR", "PATCH")]
          == cmake.split("."), "cache does not bind source, arm, generator and pinned profile")
    compiler_keys = r"CMAKE_CXX_COMPILER|CMAKE_LINKER|CMAKE_CXX_COMPILER_LINKER"
    generated = {}
    for line in metadata.decode("utf-8").splitlines():
        if re.match(rf"^\s*set\(\s*({compiler_keys})(?=\s|\))", line, re.I):
            item = re.fullmatch(rf'set\(({compiler_keys}) "([^"\\;$<>|&]*)"\)', line)
            _need(item is not None and item[1] not in generated, "ambiguous generated compiler metadata")
            generated[item[1]] = item[2]
    compiler, linker = ("clang-cl.exe", "lld-link.exe") if role.startswith("clang-") else ("cl.exe", "link.exe")
    tools = {}
    for key, name, fields in (
        ("CMAKE_CXX_COMPILER", compiler, generated), ("CMAKE_LINKER", linker, generated),
        ("CMAKE_MAKE_PROGRAM", "ninja.exe", cache), ("CMAKE_COMMAND", "cmake.exe", cache),
        ("NW_DXC_EXECUTABLE", "dxc.exe", cache),
    ):
        configured = _path(fields.get(key))
        candidate = configured.resolve(strict=True)
        _need(candidate.name.lower() == name
              and (key not in generated or key not in cache or _path(cache[key]).resolve(strict=True) == candidate)
              and (key != "CMAKE_LINKER" or not generated.get("CMAKE_CXX_COMPILER_LINKER")
                   or _path(generated["CMAKE_CXX_COMPILER_LINKER"]).resolve(strict=True) == candidate)
              and (key != "NW_DXC_EXECUTABLE" or configured == candidate == parent_dxc), "configured foreign tool")
        if candidate not in tool_digests:
            tool_digests[candidate] = _read(candidate, _MAX_TOOL, digest_only=True)
        tools[key] = {"executable": name, "sha256": tool_digests[candidate]}
    return {"cache_sha256": _sha(data), "compiler_metadata_sha256": _sha(metadata),
            "toolchain": toolchain, "profile": profile, "tools": tools}

def _pe(raw):
    try:
        image = parse_pe64_sections_and_imports(raw)
    except struct.error as exc:
        raise ValueError("NW-01 private work: malformed PE") from exc
    _need(image["machine"] == 0x8664 and image["characteristics"] & 2
          and not image["characteristics"] & 0x2000 and image["sections"], "not an x64 executable image")
    ranges = sorted((s["raw_ptr"], s["raw_ptr"] + s["raw_size_bytes"])
                    for s in image["sections"] if s["raw_size_bytes"])
    _need(all(0 < start < end <= len(raw) for start, end in ranges)
          and all(left[1] <= right[0] for left, right in zip(ranges, ranges[1:])),
          "malformed or overlapping PE sections")
    return image


def _embedded(raw, image, dxil):
    # Mere presence in an append-only PE overlay or padding is not embedding.
    for section in image["sections"]:
        start = section["raw_ptr"]
        size = min(section["raw_size_bytes"], section["virtual_size_bytes"])
        if size >= len(dxil) and raw.find(dxil, start, start + size) != -1:
            return True
    return False


def _release(build, role, toolchain, inventory, fixture_specs, dxil):
    stage = build / "staging"
    _names(stage, set(_FIXTURES), exact=False)
    rows = {}
    for fixture, exe in _FIXTURES.items():
        directory = stage / fixture
        _names(directory, {exe})
        raw = _read(directory / exe, _MAX_PE)
        pe = _pe(raw)
        try:
            closure = verify_closure(
                profile="release", fixture_id=fixture, imported_dlls=pe["imports"],
                delay_imported_dlls=pe["delay_imports"], sidecar_files=[], inventory=inventory,
                expected_fixture_release_imports=fixture_specs[fixture],
            )
        except DependencyClosureError as exc:
            raise ValueError("NW-01 private work: release dependency closure does not match") from exc
        closure = {"build": role, "toolchain": toolchain, **closure, "executable": exe,
                   "size_bytes": len(raw), "sha256": _sha(raw)}
        is_compute = fixture == "compute_shader"
        if is_compute:
            _need(_embedded(raw, pe, dxil), "release compute fixture does not map its exact DXIL")
        size = ({"build": role, "toolchain": toolchain, **measure_nw01_build_size(
            closure, pe, inventory, dxil_sha256=_sha(dxil) if is_compute else None,
            dxil_bytes=len(dxil) if is_compute else None,
        )} if role.endswith("-a") else None)
        rows[fixture] = (closure, size, pe["time_date_stamp"])
    return rows


def _repro(doc, compiler, first, second):
    rows = []
    for fx, exe in _FIXTURES.items():
        a, _, a_stamp = first[fx]
        b, _, b_stamp = second[fx]
        _need((a["size_bytes"], a["sha256"], a_stamp) == (b["size_bytes"], b["sha256"], b_stamp),
              "actual release A/B bytes or COFF timestamp disagree")
        rows.append({"artifact_name": exe, "fixture_id": fx, "size_bytes_a": a["size_bytes"],
                     "size_bytes_b": b["size_bytes"], "sha256_a": a["sha256"], "sha256_b": b["sha256"],
                     "hash_match": True, "time_date_stamp_a": a_stamp, "time_date_stamp_b": b_stamp,
                     "time_date_stamp_identical": True})
    _same(doc, {
        "schema_version": "1.0.0",
        "report_id": f"nw01-{'clang-cl' if compiler == 'clang' else 'msvc-ltcg'}-release-reproducibility-v1",
        "toolchain_manifest_ref": _MANIFEST, "build_profile": "release",
        "directory_a": compiler + "-a", "directory_b": compiler + "-b", "verification_status": "verified",
        "all_artifacts_match": True, "missing_files": [], "artifacts": rows, "unavailable_measurements": [],
        "mismatch_investigation": {
            "mismatches_found": 0,
            "root_causes_investigated": [
                "PE COFF header TimeDateStamp determinism achieved via /Brepro on both clang-cl/lld-link and MSVC; "
                "deterministic zero and deterministic hash-derived timestamps are both accepted.",
                "Embedded absolute build-directory PDB paths mitigated via /PDBALTPATH:%_PDB%.",
                "Compiler __FILE__ and debug prefix paths normalized via -ffile-prefix-map=${CMAKE_SOURCE_DIR}=.",
            ],
            "remediation_applied": "All artifacts matched bit-for-bit across independent clean directories.",
        },
    }, "reproducibility report differs from independently measured A/B roster")


def _dev(doc, build, guids):
    _shape(doc, "built verified artifacts missing_or_invalid", "invalid Dev report shape")
    _need(doc["built"] is True and doc["verified"] is True and doc["missing_or_invalid"] == []
          and type(doc["artifacts"]) is list and len(doc["artifacts"]) == len(_FIXTURES),
          "incomplete Dev fixture roster")
    stage = build / "staging"
    _names(stage, set(_FIXTURES), exact=False)
    for (fixture, exe), claim in zip(_FIXTURES.items(), doc["artifacts"], strict=True):
        stem = exe.removesuffix(".exe")
        pdb_name = stem + ".pdb"
        allowed = {pdb_name, f"staging/{fixture}/{pdb_name}", f"deploy/{pdb_name}",
                   f"deploy/{fixture}/{pdb_name}", f"CMakeFiles/{stem}.dir/{pdb_name}"}
        _need(type(claim) is dict and type(claim.get("pdb_member")) is str
              and claim["pdb_member"] in allowed, "foreign Dev PDB member")
        _names(stage / fixture, {exe}, exact=False)
        pe = _read(stage / fixture / exe, _MAX_PE)
        path = build.joinpath(*claim["pdb_member"].split("/"))
        _names(path.parent, {pdb_name}, exact=False)
        pdb = _read(path, _MAX_PDB)
        try:
            info = parse_pdb_guid_and_age(pdb)
        except struct.error as exc:
            raise ValueError("NW-01 private work: malformed PDB") from exc
        _need(info is not None and _hex(info["guid"], 32) and info["guid"] != "0" * 32 and info["age"] > 0
              and info["guid"] not in guids, "invalid, missing or reused Dev GUID")
        records = [row for row in _pe(pe)["codeview_entries"] if row["signature"] == "RSDS"]
        _need(len(records) == 1 and (records[0]["guid"], records[0]["age"]) == (info["guid"], info["age"])
              and PureWindowsPath(records[0]["pdb_path"]).name.lower() == pdb_name,
              "Dev PE CodeView and staged PDB do not pair")
        guids.add(info["guid"])
        _same(claim, {"executable": exe, "codeview_rsds": True, "pdb_file": pdb_name,
                      "pdb_msf_signature": True, "pdb_guid_age_match": True, "pdb_guid": info["guid"],
                      "pdb_age": info["age"], "pdb_mismatches": [], "pe_sha256": _sha(pe),
                      "pdb_sha256": _sha(pdb), "pdb_member": claim["pdb_member"]},
              "Dev report differs from independently measured PE/PDB pairing")


def verify_recovery_report(doc, clang_empty_sha):
    """Check the wire projection of the parent's own stock process observations."""
    expected = []
    for name, category, code in _CASES:
        expected.append({
            "name": name, "expected_exit_code": code, "observed_exit_code": code,
            "diagnostic_line_matched": True, "missing_blocker_fields": [], "passed": True,
            "diagnostic": {"exit_code": code, "name": name, "category": category,
                           "stage": "simulated_failure_injection", "hr": "80004005",
                           "blocker_fields": _BLOCKER_FIELDS if name == "InboxRuntimeBlocker" else []},
        })
    # These are typed observations retained from the original once-run cases,
    # never the result of relaunching the executable in the parent.
    _same(doc, {"passed": True, "distinct_exit_codes": True, "observed_exit_codes": [v[2] for v in _CASES],
                "cases": expected, "pe_sha256": clang_empty_sha},
          "original failure-recovery case roster, diagnostic or PE identity does not match")


def verify_private_work(repo_root, root, context, members):
    """Refuse inconsistent captured reports or work; inspect only and never run native tools."""
    paths = {"build-checks.json", *(f"measurements/{stem}.json" for stem in _SHARDS)}
    _need(type(members) is dict and set(members) == paths, "unexpected report inventory")
    documents = {name: _json(raw) for name, raw in members.items()}
    repo, root = Path(repo_root).absolute(), Path(root).absolute()
    _ordinary(repo, directory=True)
    _ordinary(root, directory=True)
    _need(not root.is_relative_to(repo) and not repo.is_relative_to(root), "work is not private")
    work = root / "work"
    _names(work, {*_OBSERVATION_ROLES, "tmp"})
    _names(work / "tmp", set(_OBSERVATION_ROLES))
    for leaf in _OBSERVATION_ROLES:
        _ordinary(work / "tmp" / leaf, directory=True)

    def report(stem):
        return documents[f"measurements/{stem}.json"]

    manifest_raw = _read(repo / _MANIFEST, _MAX_REPORT)
    _need(_sha(manifest_raw) == context.get("pin_sha256"), "wrong source pin snapshot")
    pin = _json(manifest_raw)["pinned_dependencies"]
    cmake, dxc = pin["cmake_version"], pin["dxc_version"]
    _need(type(cmake) is str and re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", cmake) is not None
          and type(context.get("dxc_version")) is str
          and context["dxc_version"] in load_dxc_reported_versions(repo, dxc), "unapproved DXC or CMake identity")
    parent_dxc = _path(context.get("dxc_path"))
    _need(parent_dxc.name.lower() == "dxc.exe" and _hex(context.get("dxc_sha256"))
          and _read(parent_dxc, _MAX_TOOL, digest_only=True) == context["dxc_sha256"], "parent DXC bytes changed")
    schema_count = validate_all_repository_artifacts(repo)["validated_count"]
    _verify_claims(documents["build-checks.json"], context, members, schema_count)
    inventory = _json(_read(repo / "benchmarks/dependency-inventory.v1.json", _MAX_REPORT))
    hlsl = _read(repo / "shaders/compute_fixture.hlsl", _MAX_REPORT)
    _need(not check_hlsl_source_constraints(hlsl.decode("utf-8")), "source HLSL violates offline constraints")
    fixture_specs = {}
    for fixture, exe in _FIXTURES.items():
        spec = _json(_read(repo / "fixtures" / fixture / "fixture.json", _MAX_REPORT))
        imports = spec.get("expected_release_imports")
        _need(spec.get("fixture_id") == fixture and spec.get("executable_name") == exe
              and type(imports) is list and imports and all(type(name) is str for name in imports),
              "unexpected stock fixture contract")
        fixture_specs[fixture] = imports

    caches, shader_rows, release, tool_digests = {}, {}, {}, {parent_dxc: context["dxc_sha256"]}
    guids = set()
    baseline_dxil = None
    for role, (toolchain, profile) in _OBSERVATION_ROLES.items():
        build = work / role
        _ordinary(build, directory=True)
        caches[role] = _cache(build, repo, role, cmake, parent_dxc, tool_digests, context["pin_sha256"])
        first = role.split("-")[0] + "-a"
        _same(caches[role]["tools"], caches[first]["tools"], "A/B or Dev executable tool identities differ")
        if profile == "dev":
            _dev(report(role.split("-")[0] + "-pdb"), build, guids)
            continue
        _names(build / "shaders", {"compute_fixture.dxil"}, exact=False)
        dxil = _read(build / "shaders/compute_fixture.dxil", _MAX_REPORT)
        validated = validate_dxil_container(dxil, allow_test_container=False)
        _need(validated["shader_model"] == "cs_6_0", "compute DXIL has wrong shader model")
        if baseline_dxil is None:
            baseline_dxil = dxil
        _need(dxil == baseline_dxil, "four required offline DXIL observations differ")
        shader_rows[role] = {"sha256": _sha(dxil), "size_bytes": len(dxil),
                             "measured_dxc_version": context["dxc_version"]}
        release[role] = _release(build, role, toolchain, inventory, fixture_specs, dxil)

    _same(report("shader"), {"passed": True, "hlsl_constraints_passed": True, "dxc_version_matches_pin": True,
                            "pinned_dxc_version": dxc, "hlsl_sha256": _sha(hlsl), "hlsl_source_bytes": len(hlsl),
                            "observations": shader_rows, "build_caches": caches}, "shader or tool roster differs")
    for compiler in ("clang", "msvc"):
        _repro(report(compiler + "-repro"), compiler, release[compiler + "-a"], release[compiler + "-b"])
    _same(report("closure"), {"passed": True, "release_fixtures": [
        row[0] for fixtures in release.values() for row in fixtures.values()]}, "release import closure differs")
    _same(report("size"), {"contracts_valid": True, "physical_fixture_execution_verified": False, "release_fixtures": [
        row[1] for fixtures in release.values() for row in fixtures.values() if row[1] is not None]},
          "release size or embedded DXIL accounting differs")
    _need(_read(parent_dxc, _MAX_TOOL, digest_only=True) == context["dxc_sha256"],
          "parent DXC bytes changed during independent observation")
    return release["clang-a"]["empty_player"][0]["sha256"]
