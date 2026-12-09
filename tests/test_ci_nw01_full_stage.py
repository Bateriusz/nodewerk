from hashlib import sha256
from io import BytesIO
from pathlib import Path
import random
import stat
from struct import pack_into, unpack_from
import sys
import unittest
from unittest.mock import patch
import warnings
from zipfile import ZIP_BZIP2, ZIP_DEFLATED, ZIP_STORED, ZipFile, ZipInfo

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools" / "ci"))
import nw01_full_stage as full  # noqa: E402


TRUE = full.Check(True, False)
PASS = full.StageOutcome.SYNTHETIC_PHYSICAL_PENDING
INVALID = full.StageDecision(full.StageOutcome.INVALID)
MATCH = full.ProjectionOutcome.SYNTHETIC_MATCH
BAD_ZIP = full.ProjectionOutcome.INVALID
CLANG, MSVC = full.Profile
CLEAN, ADA, BLACKWELL = full.PhysicalRole
ABSENT, PRESENT, FAILED, STALE, BAD = full.Disposition


def hash_bytes(value):
    return sha256(value).hexdigest()


def key(number):
    return hash_bytes(str(number).encode())


def context():
    return full.FullContext(full.RepositoryRun(17, 81), "1" * 40, "2" * 40, key(3), key(4), key(5), 1)


def role_anchors(base):
    fixtures = tuple(full.Fixture)
    return full.ProfileAnchors(
        key(base + 3), key(base + 4), key(base + 5),
        tuple(full.FixtureRun(fixture, key(base + n), 0, True, key(base + 6 + n))
              for n, fixture in enumerate(fixtures)),
        tuple(full.PdbWitness(fixture, key(base + 9 + n), key(base + 12 + n),
                              key(base + 15 + n)[:32], 1)
              for n, fixture in enumerate(fixtures)),
        tuple(full.ClosureWitness(fixture, key(base + n), key(base + 18 + n))
              for n, fixture in enumerate(fixtures)),
    )


def profile(which, base, sizes):
    files = tuple(full.FileMeasurement(size, key(base + n)) for n, size in enumerate(sizes))
    observed = role_anchors(base)
    a = full.ReleaseArm(observed.release_a_root_sha256, files)
    b = full.ReleaseArm(observed.release_b_root_sha256, tuple(full.FileMeasurement(*item) for item in files))
    return full.ProfileMeasurement(
        which, TRUE, a, b, True, TRUE, observed.dev_root_sha256, True, True, observed.pdbs, TRUE,
        observed.fixture_runs, observed.closures,
        True, TRUE, tuple(full.RecordedFixture(item, True) for item in files),
    )


def schemas():
    return tuple(full.SchemaWitness(slot, key(10000 + slot), key(20000 + slot % 6))
                 for slot in range(36))


def stage(authored=CLANG, measured=CLANG, clang=(130, 180, 90), msvc=(100, 200, 101)):
    source = context()
    anchors = (full.RoleAnchor(CLEAN, None), full.RoleAnchor(ADA, key(101)),
               full.RoleAnchor(BLACKWELL, None))
    # Seed expectations from the fixture's independent plan, not from FullReport.
    measured_rows = tuple(full.EligibleMeasurement(which, source, True, tuple(
        full.FileMeasurement(size, key(base + n)) for n, size in enumerate(sizes)), role_anchors(base))
        for which, base, sizes in ((CLANG, 10, clang), (MSVC, 1000, msvc)))
    expected = full.ExpectedFull(source, authored, anchors, measured_rows, schemas())
    physical = (full.RoleObservation(CLEAN, source, ABSENT, None),
                full.RoleObservation(ADA, source, PRESENT, anchors[1].verified_evidence_sha256),
                full.RoleObservation(BLACKWELL, source, ABSENT, None))
    checks = full.FullChecks(
        TRUE, 36, schemas(), TRUE, 6, full.OfflineShader(TRUE, True, True, True, True),
        profile(CLANG, 10, clang), profile(MSVC, 1000, msvc), TRUE, (11, 25, 36, 60, 61),
        TRUE, True, True, measured,
    )
    report = full.FullReport(source, full.Mode.FULL, full.FullStatus.PHYSICAL_PENDING,
                             2, False, (), (), (), checks, (CLEAN, BLACKWELL), physical)
    return expected, report


class FullStageTests(unittest.TestCase):
    def assert_invalid(self, expected, report):
        self.assertEqual(full.assess_full_stage(expected, report), INVALID)

    def test_exact_exit2_and_independently_derived_absence_do_not_change_full(self):
        expected, report = stage()
        result = full.assess_full_stage(expected, report)
        self.assertEqual(result, full.StageDecision(PASS, (CLEAN, BLACKWELL)))
        self.assertEqual(report.exit_code, 2)
        self.assertIs(report.full_baseline_passed, False)
        # Roster order is not authority, and an independently enrolled subset is supported.
        self.assertEqual(full.assess_full_stage(expected, report._replace(
            declared_pending=(BLACKWELL, CLEAN), physical=report.physical[::-1])), result)
        self.assertEqual(full.assess_full_stage(
            expected._replace(applicable=(expected.applicable[0],)),
            report._replace(physical=(report.physical[0],), declared_pending=(CLEAN,))),
            full.StageDecision(PASS, (CLEAN,)))

    def test_no_generic_pass_other_exit_or_weak_typed_status(self):
        expected, report = stage()
        for code in (0, 1, 3, 10):
            with self.subTest(code=code):
                self.assertEqual(full.assess_full_stage(expected, report._replace(exit_code=code)),
                                 full.StageDecision(full.StageOutcome.NOT_STAGEABLE))
        for changes in ({"exit_code": True}, {"exit_code": 2.0}, {"exit_code": "2"},
                        {"mode": "Full"}, {"status": "physical-pending"},
                        {"full_baseline_passed": True}, {"full_baseline_passed": 0},
                        {"missing_prerequisites": ("dxc",)}, {"missing_build_coverage": ("PDB",)},
                        {"concrete_failures": ("fixture_validation",)}, {"concrete_failures": []}):
            with self.subTest(changes=changes):
                self.assert_invalid(expected, report._replace(**changes))

    def test_exact_nonempty_roster_not_missing_duplicate_extra_or_foreign(self):
        expected, report = stage()
        clean, ada, blackwell = report.physical
        for changes in (
            {"declared_pending": ()}, {"declared_pending": (CLEAN,)},
            {"declared_pending": (CLEAN, BLACKWELL, ADA)},
            {"declared_pending": (CLEAN, CLEAN, BLACKWELL)},
            {"declared_pending": (CLEAN.value, BLACKWELL)},
            {"physical": (clean, blackwell)}, {"physical": (clean, clean, blackwell)},
            {"physical": (*report.physical, clean)}, {"physical": (clean, None, blackwell)},
            {"physical": (clean, ada._replace(role=ADA.value), blackwell)},
            {"physical": (clean, ada._replace(role=BLACKWELL), blackwell)},
        ):
            with self.subTest(changes=changes):
                self.assert_invalid(expected, report._replace(**changes))
        self.assert_invalid(expected._replace(applicable=()), report)
        self.assert_invalid(expected._replace(applicable=expected.applicable[:2]), report)
        self.assert_invalid(expected._replace(applicable=(expected.applicable[0],) * 3), report)
        self.assert_invalid(expected._replace(applicable=tuple(
            anchor._replace(verified_evidence_sha256=key(88)) for anchor in expected.applicable)), report)

    def test_present_failure_stale_wrong_hash_and_inert_shapes_are_not_absence(self):
        expected, report = stage()
        clean, ada, blackwell = report.physical
        for change in (
            ada._replace(disposition=FAILED), ada._replace(disposition=STALE),
            ada._replace(disposition=BAD), ada._replace(disposition=ABSENT),
            ada._replace(disposition=ABSENT, evidence_sha256=None),
            ada._replace(disposition="pass"), ada._replace(evidence_sha256=None),
            ada._replace(evidence_sha256=key(1010)),
            ada._replace(context=ada.context._replace(attempt=2)),
            ada._replace(context=ada.context._replace(source="a" * 40)),
            ada._replace(context=ada.context._replace(attempt=True)),
        ):
            with self.subTest(change=change):
                self.assert_invalid(expected, report._replace(physical=(clean, change, blackwell)))
        self.assert_invalid(expected, report._replace(
            physical=(clean._replace(evidence_sha256=key(100)), ada, blackwell)))
        all_passed = tuple(row._replace(disposition=PRESENT, evidence_sha256=anchor.verified_evidence_sha256)
                           for row, anchor in zip(report.physical, expected.applicable))
        self.assert_invalid(expected, report._replace(physical=all_passed, declared_pending=()))
        self.assert_invalid(expected, report._replace(context=report.context._replace(tree="b" * 40)))

    def test_complete_stock_positive_check_inventory_not_summary_flags(self):
        expected, report = stage()
        checks = report.checks
        for field in checks._fields:
            with self.subTest(field=field):
                self.assert_invalid(expected, report._replace(checks=checks._replace(**{field: None})))
        for field in ("schemas", "dependency_closures", "failure_recovery", "size_ledgers"):
            for bad in (full.Check(False, False), full.Check(True, True), full.Check(1, False), (True, False)):
                with self.subTest(field=field, bad=bad):
                    self.assert_invalid(expected, report._replace(checks=checks._replace(**{field: bad})))
        for field in ("hlsl_constraints_passed", "dxil_validated", "dxc_version_matches_pin",
                      "compiled_offline_with_dxc"):
            with self.subTest(field=field):
                self.assert_invalid(expected, report._replace(checks=checks._replace(
                    offline_shader=checks.offline_shader._replace(**{field: False}))))
        for changes in ({"comparison_verified": False}, {"contracts_valid": False},
                        {"verified_closure_ledger_count": 1}, {"validated_schema_count": 0},
                        {"recovered_exit_codes": (11, 25, 36, 60, 60)}):
            with self.subTest(changes=changes):
                self.assert_invalid(expected, report._replace(checks=checks._replace(**changes)))

    def test_checks_join_both_clean_release_arms_dev_runs_and_role_ledgers(self):
        expected, report = stage()
        for name in ("reproducibility_build", "msvc_ltcg_build"):
            row = getattr(report.checks, name)
            changes = (
                {"release": full.Check(True, True)}, {"arm_b": row.arm_a},
                {"arm_b": row.arm_b._replace(files=row.arm_b.files[:2])},
                {"arm_b": row.arm_b._replace(files=row.arm_b.files[::-1])},
                {"all_artifacts_match": False}, {"dev_root_sha256": row.arm_b.root_sha256},
                {"debug_symbols": full.Check(True, True)}, {"dev_built": False}, {"pdb_verified": False},
                {"fixture_validation": full.Check(False, False)}, {"fixture_runs": row.fixture_runs[:2]},
                {"fixture_runs": row.fixture_runs[::-1]}, {"compute_readback_verified": False},
                {"fixture_runs": (row.fixture_runs[0]._replace(exit_code=False), *row.fixture_runs[1:])},
                {"fixture_runs": (row.fixture_runs[0]._replace(validation_clean=False), *row.fixture_runs[1:])},
                {"ledger_recording": full.Check(False, False)}, {"recorded_fixtures": row.recorded_fixtures[:2]},
                {"recorded_fixtures": (row.recorded_fixtures[0]._replace(verified=False), *row.recorded_fixtures[1:])},
            )
            for change in changes:
                with self.subTest(name=name, change=change):
                    self.assert_invalid(expected, report._replace(checks=report.checks._replace(
                        **{name: row._replace(**change)})))
        self.assert_invalid(expected, report._replace(checks=report.checks._replace(
            reproducibility_build=report.checks.msvc_ltcg_build)))

    def test_coordinated_report_rewrites_cannot_replace_independent_measurements(self):
        expected, report = stage()
        other, colluding = stage(clang=(129, 180, 90))
        self.assertEqual(full.assess_full_stage(other, colluding).outcome, PASS)
        self.assert_invalid(expected, colluding)
        clang, msvc = expected.measured
        for observations in (
            (), (clang,), (msvc, clang), (clang, clang),
            (clang._replace(eligible=False), msvc),
            (clang._replace(eligible=1), msvc),
            (clang._replace(context=context()._replace(attempt=2)), msvc),
            (clang._replace(files=clang.files[::-1]), msvc),
        ):
            with self.subTest(observations=observations):
                self.assert_invalid(expected._replace(measured=observations), report)

    def test_same_pe_does_not_authorize_foreign_roots_runtime_pdb_or_closure(self):
        expected, report = stage()
        a, b = report.checks.reproducibility_build, report.checks.msvc_ltcg_build
        self.assertEqual(full.assess_full_stage(expected, report).outcome, PASS)
        for changes in (
            {"arm_a": a.arm_a._replace(root_sha256=key(900)), "arm_b": a.arm_b._replace(root_sha256=key(901)),
             "dev_root_sha256": key(902)},
            {"arm_a": a.arm_a._replace(root_sha256=a.arm_b.root_sha256),
             "arm_b": a.arm_b._replace(root_sha256=a.arm_a.root_sha256)},
            {"fixture_runs": tuple(row._replace(receipt_sha256=key(910 + i)) for i, row in enumerate(a.fixture_runs))},
            {"fixture_runs": (a.fixture_runs[0]._replace(fixture=full.Fixture.CLEAR_PRESENT), *a.fixture_runs[1:])},
            {"pdbs": tuple(row._replace(pdb_sha256=key(920 + i)) for i, row in enumerate(a.pdbs))},
            {"pdbs": (a.pdbs[0]._replace(dev_pe_sha256=key(923), guid=key(924)[:32]), *a.pdbs[1:])},
            {"pdbs": (a.pdbs[0]._replace(age=True), *a.pdbs[1:])},
            {"pdbs": a.pdbs[:2]},
            {"closures": tuple(row._replace(receipt_sha256=key(930 + i)) for i, row in enumerate(a.closures))},
            {"closures": (a.closures[0]._replace(release_pe_sha256=b.closures[0].release_pe_sha256), *a.closures[1:])},
            {"closures": a.closures[:2]},
        ):
            with self.subTest(changes=changes):
                changed = a._replace(**changes)
                self.assertEqual(changed.arm_a.files, a.arm_a.files)
                self.assertEqual(changed.arm_b.files, a.arm_b.files)
                self.assert_invalid(expected, report._replace(
                    checks=report.checks._replace(reproducibility_build=changed)))
        # A foreign but internally self-consistent set with original PE rows
        # can pass only if those witness identities are independently enrolled.
        substitute = a._replace(
            arm_a=a.arm_a._replace(root_sha256=key(900)), arm_b=a.arm_b._replace(root_sha256=key(901)),
            dev_root_sha256=key(902),
            fixture_runs=tuple(row._replace(receipt_sha256=key(940 + i)) for i, row in enumerate(a.fixture_runs)),
            pdbs=tuple(row._replace(pdb_sha256=key(950 + i)) for i, row in enumerate(a.pdbs)),
            closures=tuple(row._replace(receipt_sha256=key(960 + i)) for i, row in enumerate(a.closures)))
        self.assert_invalid(expected, report._replace(checks=report.checks._replace(reproducibility_build=substitute)))

    def test_complete_ordered_schema_roster_even_when_both_sides_omit_one(self):
        expected, report = stage()
        checks = report.checks
        first, *rest = checks.schema_roster
        for roster in ((), (*rest,), (first, *rest[:-1], first),
                       (first._replace(slot=False), *rest),
                       (first._replace(document_sha256=key(999)), *rest),
                       (first._replace(schema_sha256=key(999)), *rest)):
            with self.subTest(roster=roster):
                self.assert_invalid(expected, report._replace(checks=checks._replace(schema_roster=roster)))
        self.assert_invalid(expected._replace(schema_roster=tuple(rest)), report._replace(
            checks=checks._replace(validated_schema_count=35, schema_roster=tuple(rest))))
        row = expected.measured[0]
        self.assert_invalid(expected._replace(measured=(row._replace(
            anchors=row.anchors._replace(closures=row.anchors.closures[:-1])), expected.measured[1])), report)

    def test_full_refuses_each_independent_wrong_repository_or_run(self):
        expected, report = stage()
        run = report.context.run
        for foreign in (run._replace(repository_id=18), run._replace(run_id=82),
                        run._replace(repository_id=True), tuple(run)):
            with self.subTest(foreign=foreign):
                self.assert_invalid(expected, report._replace(context=report.context._replace(run=foreign)))
                self.assert_invalid(expected._replace(context=expected.context._replace(run=foreign)), report)
        # Rewriting the immediate context is insufficient: each subordinate
        # physical and profile proof is still joined to its original run.
        foreign_context = report.context._replace(run=run._replace(run_id=82))
        self.assert_invalid(expected._replace(context=foreign_context), report._replace(context=foreign_context))

    def test_aggregate_stock_winner_retains_authored_tie_never_overrides(self):
        # CLANG wins aggregate by one despite being bigger on empty_player.
        expected, report = stage()
        self.assertEqual(full.assess_full_stage(expected, report).outcome, PASS)
        self.assert_invalid(expected._replace(authored_selection=MSVC), report)
        self.assert_invalid(expected, report._replace(checks=report.checks._replace(measured_winner=MSVC)))
        for incumbent in full.Profile:
            expected, report = stage(incumbent, incumbent, msvc=(100, 200, 100))
            self.assertEqual(full.assess_full_stage(expected, report).outcome, PASS)
        expected, report = stage(CLANG, CLANG, msvc=(100, 200, 99))
        self.assert_invalid(expected, report)
        expected, report = stage(MSVC, MSVC, msvc=(100, 200, 99))
        self.assertEqual(full.assess_full_stage(expected, report).outcome, PASS)


DEPLOY = (
    ("deploy/nw_empty_player.exe", b"fixture empty"),
    ("deploy/nw_clear_present_fixture.exe", b"fixture clear"),
    ("deploy/nw_compute_shader_fixture.exe", b"fixture compute"),
)
MEMBERS = (*DEPLOY, ("evidence/artifact-manifest.json", b"synthetic member only"))


def make_zip(entries=MEMBERS, *, compression=ZIP_DEFLATED, system=3, permissions=None, extra=b""):
    out = BytesIO()
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", UserWarning)  # Deliberate duplicate entries in negative fixtures.
        with ZipFile(out, "w") as archive:
            for name, raw in entries:
                info = ZipInfo(name)
                info.create_system = system
                info.external_attr = ((stat.S_IFREG | 0o644) << 16 if permissions is None else permissions)
                info.extra = extra
                archive.writestr(info, raw, compress_type=compression)
    return out.getvalue()


def archive_case(raw=None, *, measured=MEMBERS):
    raw = make_zip(measured) if raw is None else raw
    identity = full.ArchiveContext(context(), full.ArchiveRole.SYNTHETIC_FULL_CANDIDATE, key(90), CLANG)
    entries = tuple(full.MemberSpec(path, len(data), hash_bytes(data)) for path, data in measured)
    expected = full.ExpectedArchive(identity, hash_bytes(raw), entries, len(raw),
                                    max(len(row[1]) for row in measured), sum(len(row[1]) for row in measured))
    return expected, full.ArchiveSnapshot(identity, raw)


class ProjectionTests(unittest.TestCase):
    def assert_bad(self, raw=None, *, measured=MEMBERS):
        expected, snapshot = archive_case(raw, measured=measured)
        self.assertIs(full.verify_projected_archive(expected, snapshot), BAD_ZIP)

    def test_positive_stored_deflated_dos_and_chunked_boundaries(self):
        for raw in (make_zip(), make_zip(compression=ZIP_STORED), make_zip(system=0, permissions=0x20)):
            expected, snapshot = archive_case(raw)
            self.assertIs(full.verify_projected_archive(expected, snapshot), MATCH)
        data = random.Random(1).randbytes(180_000)
        measured = (*DEPLOY, (MEMBERS[-1][0], data))
        expected, snapshot = archive_case(measured=measured)
        self.assertIs(full.verify_projected_archive(expected, snapshot), MATCH)

    def test_independent_snapshot_role_hash_seal_selection_and_context(self):
        expected, snapshot = archive_case()
        extra = snapshot.raw[:-1] + bytes([snapshot.raw[-1] ^ 1])
        for observation in (
            snapshot._replace(raw=extra), snapshot._replace(raw=bytearray(snapshot.raw)),
            snapshot._replace(context=snapshot.context._replace(role="synthetic-full-candidate")),
            snapshot._replace(context=snapshot.context._replace(seal_sha256=key(91))),
            snapshot._replace(context=snapshot.context._replace(selected_profile=MSVC)),
            snapshot._replace(context=snapshot.context._replace(full=context()._replace(attempt=2))),
        ):
            with self.subTest(observation=observation):
                self.assertIs(full.verify_projected_archive(expected, observation), BAD_ZIP)
        self.assertIs(full.verify_projected_archive(expected._replace(inner_zip_sha256=key(95)), snapshot), BAD_ZIP)
        self.assertIs(full.verify_projected_archive(expected, snapshot._replace(
            raw=make_zip(compression=ZIP_STORED))), BAD_ZIP)
        first = expected.members[0]
        self.assertIs(full.verify_projected_archive(expected._replace(
            members=(first._replace(sha256=key(99)), *expected.members[1:])), snapshot), BAD_ZIP)

    def test_identical_zip_bytes_refused_for_each_foreign_repository_or_run(self):
        expected, snapshot = archive_case()
        full_context = snapshot.context.full
        run = full_context.run
        self.assertIs(full.verify_projected_archive(expected, snapshot), MATCH)
        for foreign in (run._replace(repository_id=18), run._replace(run_id=82),
                        run._replace(run_id=True), tuple(run)):
            with self.subTest(foreign=foreign):
                context_other = snapshot.context._replace(full=full_context._replace(run=foreign))
                self.assertIs(full.verify_projected_archive(expected, snapshot._replace(context=context_other)), BAD_ZIP)
                self.assertIs(full.verify_projected_archive(expected._replace(context=context_other), snapshot), BAD_ZIP)

    def test_preparse_raw_count_and_independent_member_total_limits(self):
        expected, snap = archive_case()
        for changed in (
            expected._replace(raw_limit=len(snap.raw) - 1), expected._replace(member_limit=True),
            expected._replace(raw_limit=64 * 1024 * 1024), expected._replace(member_limit=1),
            expected._replace(total_limit=expected.total_limit - 1),
            expected._replace(members=(expected.members[0],) * 33),
        ):
            with patch.object(full, "ZipFile", side_effect=AssertionError("unexpected ZIP parsing")):
                self.assertIs(full.verify_projected_archive(changed, snap), BAD_ZIP)
        excess = make_zip((*MEMBERS, ("evidence/build-checks.json", b"x")))
        expected, snap = archive_case(excess)
        with patch.object(full, "ZipFile", side_effect=AssertionError("unexpected ZIP parsing")):
            self.assertIs(full.verify_projected_archive(expected, snap), BAD_ZIP)

    def test_extra_missing_duplicates_and_member_mismatch_with_outer_hash_matched(self):
        for entries in (
            MEMBERS[:-1], (*MEMBERS, MEMBERS[0]), (*MEMBERS[:-1], MEMBERS[0]),
            (*MEMBERS, ("evidence/build-checks.json", b"x")),
            (*MEMBERS[:-1], (MEMBERS[-1][0], b"x" * len(MEMBERS[-1][1]))),
        ):
            with self.subTest(entries=entries):
                self.assert_bad(make_zip(entries))
        self.assert_bad(make_zip(MEMBERS[1:]), measured=MEMBERS[1:])
        self.assert_bad(make_zip((*MEMBERS, ("deploy/developer.exe", b"x"))),
                        measured=(*MEMBERS, ("deploy/developer.exe", b"x")))

    def test_windows_unsafe_and_case_alias_are_not_normalized(self):
        for name in (
            "Deploy/nw_empty_player.exe", "deploy\\nw_empty_player.exe", "deploy//nw_empty_player.exe",
            "../deploy/nw_empty_player.exe", "/deploy/nw_empty_player.exe", "c:/nw_empty_player.exe",
            "//server/share/nw_empty_player.exe", "deploy/nw_empty_player.exe:ads",
            "deploy/nw_empty_player.exe.", "deploy/nw_empty_player.exe ",
            "deploy/con.txt", "deploy/com1.exe", "deploy/lpt².exe", "deploy/nw_emp~1.exe",
        ):
            with self.subTest(name=name):
                entries = ((*MEMBERS[1:], (name, b"wrong")))
                self.assert_bad(make_zip(entries))
                self.assert_bad(make_zip(entries), measured=entries)

    def test_special_entries_encryption_and_nonadmitted_compression_or_extra(self):
        for mode in (stat.S_IFLNK, stat.S_IFDIR, stat.S_IFIFO, stat.S_IFCHR, stat.S_IFBLK, stat.S_IFSOCK):
            with self.subTest(mode=mode):
                self.assert_bad(make_zip(permissions=(mode | 0o644) << 16))
        for attr in (0x10, 0x400, 0x08, 0x40):
            with self.subTest(attr=attr):
                self.assert_bad(make_zip(system=0, permissions=attr))
        self.assert_bad(make_zip(compression=ZIP_BZIP2))
        self.assert_bad(make_zip(extra=b"\x99\x99\x00\x00"))
        raw = bytearray(make_zip())
        central = unpack_from("<L", raw, len(raw) - 6)[0]
        pack_into("<H", raw, 6, 1)
        pack_into("<H", raw, central + 8, 1)
        self.assert_bad(bytes(raw))

    def test_malformed_packing_and_underdeclared_expansion(self):
        last_path = MEMBERS[-1][0]
        raw = bytearray(make_zip((*DEPLOY, (last_path, MEMBERS[-1][1] + b"hidden expansion"))))
        central = unpack_from("<L", raw, len(raw) - 6)[0]
        for name, _ in DEPLOY:
            central += 46 + len(name)
        last_local = unpack_from("<L", raw, central + 42)[0]
        # An independently matched attacker ZIP digest does not authorize it.
        # Both declared sizes and CRC now match the expected short prefix;
        # hash-on-truncated ZipExtFile data would accept this malformed stream.
        from zlib import crc32
        last_data = MEMBERS[-1][1]
        for at, val in ((last_local + 14, crc32(last_data)), (central + 16, crc32(last_data)),
                        (last_local + 22, len(last_data)), (central + 24, len(last_data))):
            pack_into("<L", raw, at, val)
        self.assert_bad(bytes(raw))
        expected, snapshot = archive_case(bytes(raw))
        with ZipFile(BytesIO(snapshot.raw), "r") as legacy:
            self.assertEqual(legacy.read(last_path), last_data)  # Actual negative discriminator.
        measured = (*DEPLOY, (last_path, b"x" * 200_000))
        self.assert_bad(make_zip(measured), measured=measured)  # Excess compression ratio.
        self.assert_bad(b"prefix" + make_zip())
        self.assert_bad(make_zip() + b"trailing")
        self.assert_bad(make_zip()[:-1])
        raw = bytearray(make_zip())
        raw[30] ^= 0x20  # Local/central filename disagreement.
        self.assert_bad(bytes(raw))


if __name__ == "__main__":
    unittest.main()
