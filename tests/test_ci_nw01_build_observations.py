"""Portable U6.3 parent observation controls; native tools are never invoked."""
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import struct
import sys
import unittest
from unittest.mock import patch
from types import SimpleNamespace

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "tools" / "ci"))
import nw01_build_observations as obs  # noqa: E402
import nw01_build_checks_evidence as issuer  # noqa: E402

from test_dependency_closure_and_accounting import build_synthetic_msf_pdb, build_synthetic_pe64
from test_offline_shader_and_compute_fixture import make_test_signed_dxil_container

OUT = REPO.parent / "isolated-virtual-buildchecks" / "outputs"
DXC = OUT.parent / "activated" / "dxc.exe"
RELEASE = ("clang-a", "clang-b", "msvc-a", "msvc-b")
DEV = ("clang-dev", "msvc-dev")
WORK = OUT / "work"
FIXTURES = ("empty_player", "clear_present", "compute_shader")
EXES = ("nw_empty_player.exe", "nw_clear_present_fixture.exe", "nw_compute_shader_fixture.exe")
PIN = "benchmarks/toolchain-manifest.v1.json"


def digest(data):
    return sha256(data).hexdigest()


def encode(data):
    return (json.dumps(data, sort_keys=True) + "\n").encode()


def put_pe(imports, *, dxil=None, timestamp=0, pdb_path=None, pdb_guid=bytes(range(16))):
    data = bytearray(build_synthetic_pe64(
        imports, time_date_stamp=timestamp, pdb_path=pdb_path, pdb_guid=pdb_guid))
    if dxil is not None:
        rdata = obs.parse_pe64_sections_and_imports(data)["sections"][1]
        offset = rdata["raw_ptr"] + 512
        assert offset + len(dxil) <= rdata["raw_ptr"] + rdata["raw_size_bytes"]
        pe_offset = struct.unpack_from("<I", data, 0x3C)[0]
        optional_size = struct.unpack_from("<H", data, pe_offset + 20)[0]
        struct.pack_into("<I", data, pe_offset + 24 + optional_size + 40 + 8, rdata["raw_size_bytes"])
        data[offset:offset + len(dxil)] = dxil
    return bytes(data)


class VirtualWork:
    """Mock only private reads/paths. Actual stock PE/closure/PDB parsers run."""
    def __init__(self):
        self.files = {DXC: b"synthetic independently activated tool"}
        self.dirs = {OUT, WORK, WORK / "tmp"}
        self.context = {"source": "a" * 40, "tree": "b" * 40, "pin_sha256": digest((REPO / PIN).read_bytes()),
                        "dxc_path": DXC.as_posix(), "dxc_sha256": digest(self.files[DXC]),
                        "dxc_version": "1.8.2407.12", "run": 80, "attempt": 1}
        self.docs = {}
        self.dxil = make_test_signed_dxil_container()
        pins = json.loads((REPO / PIN).read_bytes())["pinned_dependencies"]
        cmake = pins["cmake_version"]
        hlsl = (REPO / "shaders/compute_fixture.hlsl").read_bytes()
        caches, shader_rows, pe_rows, sizes, closures = {}, {}, {}, [], []
        inv = json.loads((REPO / "benchmarks/dependency-inventory.v1.json").read_bytes())
        identity = {"clang": ("clang-cl-lld", "clang-cl.exe", "lld-link.exe"),
                    "msvc": ("msvc-ltcg", "cl.exe", "link.exe")}
        for i, role in enumerate((*RELEASE, *DEV)):
            compiler, arm = role.split("-")
            toolchain, cc, linker = identity[compiler]
            build = WORK / role
            self.dirs.update((build, WORK / "tmp" / role, build / "staging"))
            build_type = "Debug" if arm == "dev" else "MinSizeRel"
            profile = "dev" if arm == "dev" else "release"
            tool_names = {"CMAKE_CXX_COMPILER": cc, "CMAKE_LINKER": linker, "NW_DXC_EXECUTABLE": "dxc.exe",
                          "CMAKE_MAKE_PROGRAM": "ninja.exe", "CMAKE_COMMAND": "cmake.exe"}
            records = {key: DXC.parent / value for key, value in tool_names.items()}
            for file in records.values():
                self.files.setdefault(file, file.name.encode())
            cache = {"CMAKE_HOME_DIRECTORY": REPO, "CMAKE_CACHEFILE_DIR": build,
                     "NW_BUILD_PROFILE": profile, "NW_ACTIVE_TOOLCHAIN_ID": toolchain,
                     "NW_ENFORCE_PINNED_TOOLCHAIN": "ON", "CMAKE_GENERATOR": "Ninja",
                     "CMAKE_BUILD_TYPE": build_type, **records}
            cache.update({f"CMAKE_CACHE_{field}_VERSION": item for field, item in zip(
                ("MAJOR", "MINOR", "PATCH"), cmake.split("."), strict=True)})
            payload = "".join(f"{key}:INTERNAL={val}\n" for key, val in cache.items()).encode()
            pin = self.context["pin_sha256"]
            payload += (f"NW_HOSTED_CONFIGURE_AUTHORITY:STRING=current-source-v1\n"
                        f"NW_HOSTED_CONFIGURE_PIN_SHA256:STRING={pin}\n"
                        f"NW_TOOLCHAIN_MANIFEST_JSON:FILEPATH={(REPO / PIN).as_posix()}\n").encode()
            self.files[build / ".nw-hosted-configure-v1"] = f"current-source-v1\n{role}\n{pin}\n".encode()
            metadata = "".join(f'set({key} "{records[key].as_posix()}")\n'
                               for key in ("CMAKE_CXX_COMPILER", "CMAKE_LINKER")).encode()
            self.files[build / "CMakeCache.txt"] = payload
            self.files[build / f"CMakeFiles/{cmake}/CMakeCXXCompiler.cmake"] = metadata
            caches[role] = {"cache_sha256": digest(payload), "compiler_metadata_sha256": digest(metadata),
                            "profile": profile, "toolchain": toolchain, "tools": {
                                key: {"executable": name, "sha256": digest(self.files[records[key]])}
                                for key, name in tool_names.items()}}
            if arm != "dev":
                self.dirs.add(build / "shaders")
                self.files[build / "shaders/compute_fixture.dxil"] = self.dxil
                shader_rows[role] = {"sha256": digest(self.dxil), "size_bytes": len(self.dxil),
                                     "measured_dxc_version": "1.8.2407.12"}
            dev_rows = []
            for j, (fixture, exe) in enumerate(zip(FIXTURES, EXES, strict=True)):
                directory = build / "staging" / fixture
                self.dirs.add(directory)
                imports = json.loads((REPO / "fixtures" / fixture / "fixture.json").read_bytes())[
                    "expected_release_imports"]
                if arm == "dev":
                    pdb_name = exe.removesuffix(".exe") + ".pdb"
                    guid = bytes([20 + i * 3 + j]) * 16
                    pe = put_pe(imports, pdb_path=pdb_name, pdb_guid=guid)
                    pdb = build_synthetic_msf_pdb(guid)
                    self.files[directory / pdb_name] = pdb
                    dev_rows.append({"executable": exe, "codeview_rsds": True, "pdb_file": pdb_name,
                                     "pdb_member": f"staging/{fixture}/{pdb_name}",
                                     "pdb_msf_signature": True, "pdb_guid_age_match": True,
                                     "pdb_guid": guid.hex(), "pdb_age": 1, "pdb_mismatches": [],
                                     "pe_sha256": digest(pe), "pdb_sha256": digest(pdb)})
                else:
                    shader = self.dxil if fixture == "compute_shader" else None
                    stamp = 5 if compiler == "clang" else 8
                    pe = put_pe(imports, dxil=shader, timestamp=stamp)
                    measured = obs.parse_pe64_sections_and_imports(pe)
                    closure = {"build": role, "toolchain": toolchain, "executable": exe,
                               "size_bytes": len(pe), "sha256": digest(pe), **obs.verify_closure(
                                   profile="release", fixture_id=fixture, imported_dlls=imports,
                                   sidecar_files=[], inventory=inv, expected_fixture_release_imports=imports)}
                    closures.append(closure)
                    pe_rows[(role, fixture)] = (pe, stamp)
                    if arm == "a":
                        sizes.append({"build": role, "toolchain": toolchain, **obs.measure_nw01_build_size(
                            closure, measured, inv, dxil_sha256=digest(shader) if shader else None,
                            dxil_bytes=len(shader) if shader else None)})
                self.files[directory / exe] = pe
            if arm == "dev":
                self.docs[compiler + "-pdb"] = {"built": True, "verified": True, "artifacts": dev_rows,
                                               "missing_or_invalid": []}
        for compiler in ("clang", "msvc"):
            rows = []
            for fixture, exe in zip(FIXTURES, EXES, strict=True):
                pe, stamp = pe_rows[(compiler + "-a", fixture)]
                rows.append({"artifact_name": exe, "fixture_id": fixture, "size_bytes_a": len(pe),
                             "size_bytes_b": len(pe), "sha256_a": digest(pe), "sha256_b": digest(pe),
                             "hash_match": True, "time_date_stamp_a": stamp, "time_date_stamp_b": stamp,
                             "time_date_stamp_identical": True})
            self.docs[compiler + "-repro"] = {
                "schema_version": "1.0.0", "report_id": "nw01-" + (
                    "clang-cl" if compiler == "clang" else "msvc-ltcg") + "-release-reproducibility-v1",
                "toolchain_manifest_ref": PIN, "build_profile": "release", "directory_a": compiler + "-a",
                "directory_b": compiler + "-b", "verification_status": "verified",
                "all_artifacts_match": True, "missing_files": [], "artifacts": rows,
                "mismatch_investigation": {"mismatches_found": 0, "root_causes_investigated": [
                    "PE COFF header TimeDateStamp determinism achieved via /Brepro on both clang-cl/lld-link and MSVC; "
                    "deterministic zero and deterministic hash-derived timestamps are both accepted.",
                    "Embedded absolute build-directory PDB paths mitigated via /PDBALTPATH:%_PDB%.",
                    "Compiler __FILE__ and debug prefix paths normalized via -ffile-prefix-map=${CMAKE_SOURCE_DIR}=.",
                ], "remediation_applied": "All artifacts matched bit-for-bit across independent clean directories."},
                "unavailable_measurements": [],
            }
        self.docs["shader"] = {"passed": True, "hlsl_constraints_passed": True, "dxc_version_matches_pin": True,
                               "pinned_dxc_version": pins["dxc_version"], "hlsl_sha256": digest(hlsl),
                               "hlsl_source_bytes": len(hlsl), "observations": shader_rows, "build_caches": caches}
        self.docs["closure"] = {"passed": True, "release_fixtures": closures}
        self.docs["size"] = {"contracts_valid": True, "physical_fixture_execution_verified": False,
                             "release_fixtures": sizes}
        check_reports = dict(zip(("offline_shader", "reproducibility_build", "msvc_ltcg_build",
                                  "clang_debug_symbols", "msvc_debug_symbols"),
                                 ("shader", "clang-repro", "msvc-repro", "clang-pdb", "msvc-pdb"),
                                 strict=True))
        self.summary = {
            "mode": "BuildChecks", "source_commit": self.context["source"], "gate_status": "build_checks_ready_for_parent_recovery",
            "invocation_context": {k: v for k, v in self.context.items() if k != "dxc_path"},
            "missing_prerequisites": [], "concrete_failures": [], "missing_required_checks": [],
            "physical_fixture_execution_verified": False, "build_checks_passed": False, "full_baseline_passed": False,
            "required_check_names": ["schemas", "dependency_closures", *check_reports],
            "checks": {"schemas": {"passed": True, "validated_count": 40},
                       "dependency_closures": {"passed": True, "measured_fixture_count": 12},
                       "size_ledgers": {"passed": False, "contracts_valid": True, "comparison_verified": False,
                                        "recorded_to": "measurements/size.json"},
                       **{name: {"passed": True, "recorded_to": f"measurements/{stem}.json"}
                          for name, stem in check_reports.items()}},
        }

    def run(self, *, real_dxil=False):
        members = {f"measurements/{key}.json": encode(value) for key, value in self.docs.items()}
        self.summary["observed_member_sha256"] = {name: digest(raw) for name, raw in members.items()}
        members["build-checks.json"] = encode(self.summary)
        real_read, real_resolve, real_ordinary = obs._read, Path.resolve, obs._ordinary

        def read(path, limit, *, digest_only=False):
            if path.is_relative_to(OUT.parent):
                raw = self.files[path]
                if not 0 < len(raw) <= limit:
                    raise ValueError("outside size bound")
                return digest(raw) if digest_only else raw
            return real_read(path, limit, digest_only=digest_only)

        def resolve(path, *args, **kwargs):
            return path if path.is_relative_to(OUT.parent) else real_resolve(path, *args, **kwargs)

        def ordinary(path, *, directory=False):
            if not path.is_relative_to(OUT.parent):
                return real_ordinary(path, directory=directory)
            if directory and path not in self.dirs:
                raise ValueError("missing private directory")
            return None

        def names(path, required, *, exact=True):
            actual = {p.name for p in (*self.dirs, *self.files) if p.parent == path}
            if not required <= actual or (exact and required != actual):
                raise ValueError("bad fixture inventory")

        real_validate = obs.validate_dxil_container
        with (patch.object(Path, "resolve", resolve), patch.object(obs, "_read", side_effect=read),
              patch.object(obs, "_ordinary", side_effect=ordinary), patch.object(obs, "_names", side_effect=names),
              patch.object(obs, "validate_all_repository_artifacts", return_value={"validated_count": 40}),
              patch.object(obs, "validate_dxil_container", side_effect=lambda raw, **kw: real_validate(
                  raw, allow_test_container=False if real_dxil else True))):
            return obs.verify_private_work(REPO, OUT, self.context, members)


class TestPrivateWork(unittest.TestCase):
    def test_exact_independent_nonphysical_work(self):
        fixture = VirtualWork()
        self.assertEqual(fixture.run(), digest(fixture.files[WORK / "clang-a/staging/empty_player/nw_empty_player.exe"]))

    def test_parent_refuses_missing_latched_role_and_rehashed_cache_omit(self):
        fixture = VirtualWork()
        fixture.files[WORK / "msvc-a/.nw-hosted-configure-v1"] = (
            fixture.files[WORK / "msvc-b/.nw-hosted-configure-v1"]
        )
        with self.assertRaisesRegex(ValueError, "latch differs"):
            fixture.run()
        fixture = VirtualWork()
        target = WORK / "clang-b/CMakeCache.txt"
        fixture.files[target] = b"".join(row for row in fixture.files[target].splitlines(keepends=True)
                                        if not row.startswith(b"NW_HOSTED_CONFIGURE_"))
        cache = fixture.docs["shader"]["build_caches"]["clang-b"]
        old_cache = cache["cache_sha256"]
        old_shard = digest(encode(fixture.docs["shader"]))
        cache["cache_sha256"] = digest(fixture.files[target])
        self.assertNotEqual(cache["cache_sha256"], old_cache)
        self.assertEqual(cache["cache_sha256"], digest(fixture.files[target]))
        with self.assertRaisesRegex(ValueError, "cache does not bind exact hosted configure"):
            fixture.run()
        shard = digest(encode(fixture.docs["shader"]))
        self.assertNotEqual(shard, old_shard)
        self.assertEqual(fixture.summary["observed_member_sha256"]["measurements/shader.json"], shard)

    def test_nonphysical_status_report_roster_and_actual_files(self):
        for change in (
            lambda v: v.summary.update(missing_prerequisites=["Ninja"]),
            lambda v: v.summary["checks"].update(offline_shader={"passed": True}),
            lambda v: v.summary["invocation_context"].update(attempt=2),
            lambda v: v.docs.pop("clang-pdb"),
            lambda v: v.docs["closure"]["release_fixtures"].pop(),
            lambda v: v.docs["size"]["release_fixtures"][0].update(total_distributed_bytes=True),
            lambda v: v.docs["msvc-repro"].update(directory_b="clang-b"),
            lambda v: v.files.pop(WORK / "msvc-b/staging/empty_player/nw_empty_player.exe"),
            lambda v: v.files.update({WORK / "msvc-b/staging/empty_player/extra.dll": b"sidecar"}),
        ):
            with self.subTest(change=change):
                fixture = VirtualWork()
                change(fixture)
                with self.assertRaises((ValueError, KeyError)):
                    fixture.run()

    def test_shader_embedded_mapped_bytes_dxc_and_release_imports(self):
        with self.assertRaisesRegex(ValueError, "synthetic"):
            VirtualWork().run(real_dxil=True)
        for change in (
            lambda v: v.files.update({DXC: b"other activated binary"}),
            lambda v: v.docs["shader"]["observations"]["clang-a"].update(measured_dxc_version="1.8.2407.99"),
            lambda v: v.files.update({WORK / "clang-b/shaders/compute_fixture.dxil":
                                      make_test_signed_dxil_container(unsigned_digest=True)}),
            lambda v: v.files.update({WORK / "clang-a/staging/compute_shader/nw_compute_shader_fixture.exe":
                                      put_pe(["kernel32.dll"], dxil=v.dxil)}),
            lambda v: v.files.update({WORK / "msvc-b/staging/compute_shader/nw_compute_shader_fixture.exe":
                                      v.files[WORK / "msvc-b/staging/compute_shader/nw_compute_shader_fixture.exe"]
                                      .replace(v.dxil, b"\0" * len(v.dxil)) + v.dxil}),
        ):
            with self.subTest(change=change):
                fixture = VirtualWork()
                change(fixture)
                with self.assertRaises(ValueError):
                    fixture.run()

    def test_role_bound_dev_genuine_guid_age_and_refuses_child_recovery(self):
        for change in (
            lambda v: v.docs["clang-pdb"]["artifacts"][0].update(pdb_member="../msvc-dev/nw_empty_player.pdb"),
            lambda v: v.files.update({WORK / "msvc-dev/staging/empty_player/nw_empty_player.pdb":
                                      build_synthetic_msf_pdb(b"\x20" * 16, age=2)}),
            lambda v: v.docs.update({"failure-recovery": {"passed": True}}),
            lambda v: v.summary["checks"].update(failure_recovery={
                "passed": True, "recorded_to": "measurements/failure-recovery.json"}),
        ):
            with self.subTest(change=change):
                fixture = VirtualWork()
                change(fixture)
                with self.assertRaises(ValueError):
                    fixture.run()

    def test_bounded_snapshot_rejects_nonregular_and_hardlinks_before_open(self):
        for mode, links, attrs in ((0o120777, 1, 0), (0o100644, 2, 0), (0o100644, 1, 0x400)):
            with self.subTest(mode=mode, links=links, attrs=attrs):
                path = OUT / "forged"
                from types import SimpleNamespace
                with (patch.object(Path, "lstat", return_value=SimpleNamespace(
                    st_mode=mode, st_nlink=links, st_file_attributes=attrs)),
                      patch.object(obs.os, "open", side_effect=AssertionError("unexpected file open"))):
                    with self.assertRaises(ValueError):
                        obs._read(path, 1)


class TestStatCustody(unittest.TestCase):
    def exercise(self, reader, *, windows=True, path=None, handle=None,
                 path_last=None, handle_last=None, data=b"ABC", stage=None, pre_read=False):
        baseline = dict(st_mode=0o100644, st_nlink=1, st_file_attributes=0, st_dev=41,
                        st_ino=(1 << 112) | 13, st_size=3, st_mtime_ns=300, st_birthtime_ns=100,
                        st_ctime_ns=100)
        path_stat = {**baseline, **(path or {})}
        handle_stat = {**baseline, "st_ctime_ns": 200 if windows else 100, **(handle or {})}
        if not windows:
            path_stat.pop("st_birthtime_ns")
            handle_stat.pop("st_birthtime_ns")
        paths = iter((path_stat, {**path_stat, **(path_last or {})}))
        handles = iter((handle_stat, {**handle_stat, **(handle_last or {})}))
        events = []

        class FakeFile(BytesIO):
            def fileno(self):
                assert not self.closed
                return 13

            def read(self, length):
                events.append("read")
                return super().read(length)

        stream = FakeFile(data)

        def pathname(_):
            assert not stream.closed, "path identity must be rechecked before closing the original handle"
            events.append("path")
            return SimpleNamespace(**next(paths))

        def descriptor(fd):
            assert fd == 13 and not stream.closed
            events.append("handle")
            return SimpleNamespace(**next(handles))

        if reader == "issuer":
            module, ordinary, invoke = issuer, "ordinary", issuer.snapshot
        elif reader == "raw":
            module, ordinary, invoke = obs, "_ordinary", obs._read
        else:
            module, ordinary = obs, "_ordinary"
            invoke = lambda path, limit: obs._read(path, limit, digest_only=True)
        self.assertIs(issuer.custody, obs.custody)
        with (patch.object(obs.custody, "WINDOWS", windows), patch.object(module, ordinary, pathname),
              patch.object(module.os, "open", return_value=13) as opened,
              patch.object(module.os, "fdopen", return_value=stream),
              patch.object(module.os, "fstat", descriptor)):
            if stage is None:
                self.assertEqual(invoke(OUT / "member", 4), digest(data) if reader == "digest" else data)
                self.assertEqual(events[:2], ["path", "handle"])
                self.assertEqual(events[-2:], ["handle", "path"])
                if getattr(module.os, "O_NOFOLLOW", 0):
                    self.assertTrue(opened.call_args.args[1] & module.os.O_NOFOLLOW)
            else:
                with self.assertRaises(obs.custody.CustodyError) as caught:
                    invoke(OUT / "member", 4)
                self.assertIs(caught.exception.stage, stage)
                if pre_read:
                    self.assertNotIn("read", events)
        if opened.called:
            self.assertTrue(stream.closed)

    def test_windows_uses_birth_across_methods_but_keeps_both_raw_ctimes(self):
        stage = obs.custody.Stage
        for reader in ("issuer", "raw", "digest"):
            for case in (
                {},
                {"path_last": {"st_ctime_ns": 101}, "stage": stage.IDENTITY},
                {"handle_last": {"st_ctime_ns": 201}, "stage": stage.IDENTITY},
                {"handle": {"st_birthtime_ns": 101}, "stage": stage.IDENTITY, "pre_read": True},
                {"handle": {"st_ino": (1 << 113) | 13}, "stage": stage.IDENTITY, "pre_read": True},
                {"handle": {"st_dev": 42}, "stage": stage.IDENTITY, "pre_read": True},
            ):
                with self.subTest(reader=reader, case=case):
                    self.exercise(reader, **case)

    def test_windows_missing_fields_and_nonordinary_owners_fail_closed(self):
        stage = obs.custody.Stage
        for reader in ("issuer", "raw", "digest"):
            for case in (
                {"path": {"st_birthtime_ns": None}, "stage": stage.IDENTITY},
                {"handle": {"st_birthtime_ns": True}, "stage": stage.IDENTITY},
                {"handle": {"st_dev": 0}, "stage": stage.IDENTITY},
                {"handle": {"st_ino": 0}, "stage": stage.IDENTITY},
                {"handle": {"st_mtime_ns": "300"}, "stage": stage.IDENTITY},
                {"path": {"st_mode": 0o040755}, "stage": stage.PATH},
                {"handle": {"st_mode": 0o040755}, "stage": stage.HANDLE},
                {"handle": {"st_nlink": 2}, "stage": stage.HANDLE},
                {"handle": {"st_file_attributes": None}, "stage": stage.HANDLE},
                {"handle": {"st_file_attributes": 0x400}, "stage": stage.HANDLE},
                {"handle": {"st_size": True}, "stage": stage.LENGTH},
                {"path": {"st_size": 5}, "stage": stage.LENGTH},
            ):
                with self.subTest(reader=reader, case=case):
                    self.exercise(reader, pre_read=True, **case)

    def test_length_checks_and_posix_ctime_equality_are_unchanged(self):
        stage = obs.custody.Stage
        for reader in ("issuer", "raw", "digest"):
            for case in (
                {},
                {"handle": {"st_ctime_ns": 200}, "stage": stage.IDENTITY, "pre_read": True},
                {"data": b"AB", "stage": stage.LENGTH},
                {"data": b"ABCD", "stage": stage.LENGTH},
            ):
                with self.subTest(reader=reader, case=case):
                    self.exercise(reader, windows=False, **case)


if __name__ == "__main__":
    unittest.main()
