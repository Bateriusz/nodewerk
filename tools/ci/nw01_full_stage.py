"""NW-51 U8.1: synthetic Full staging and a narrow, nonextracting ZIP projection.

Expected DTOs are independently seeded test inputs, not authority issued by this
module. These helpers neither consume real Full output nor qualify a delivery.
"""
from enum import Enum
from hashlib import sha256
from io import BytesIO
import re
import stat
from struct import Struct
from typing import NamedTuple
from zipfile import BadZipFile, ZIP_DEFLATED, ZIP_STORED, ZipFile
from zlib import crc32, decompressobj, error as ZlibError


class Mode(Enum):
    FULL = "Full"


class FullStatus(Enum):
    PHYSICAL_PENDING = "physical-pending"


class Profile(Enum):
    CLANG = "clang-cl-lld"
    MSVC = "msvc-ltcg"


class Fixture(Enum):
    EMPTY_PLAYER = "empty_player"
    CLEAR_PRESENT = "clear_present"
    COMPUTE_SHADER = "compute_shader"


class PhysicalRole(Enum):
    CLEAN_SYSTEM = "clean-system"
    RTX_4060_TI = "rtx_4060_desktop"
    RTX_50 = "rtx_50_series_desktop"


class Disposition(Enum):
    ABSENT = "absent"
    PASS = "pass"
    FAILED = "failed"
    STALE = "stale"
    INVALID = "invalid"


class StageOutcome(Enum):
    INVALID = "invalid"
    NOT_STAGEABLE = "not-stageable"
    SYNTHETIC_PHYSICAL_PENDING = "synthetic-physical-pending"


class ArchiveRole(Enum):
    SYNTHETIC_FULL_CANDIDATE = "synthetic-full-candidate"


class ProjectionOutcome(Enum):
    INVALID = "invalid"
    SYNTHETIC_MATCH = "synthetic-match"


class RepositoryRun(NamedTuple):
    repository_id: int
    run_id: int


class FullContext(NamedTuple):
    run: RepositoryRun
    source: str
    tree: str
    authored_manifest_sha256: str
    configuration_sha256: str
    invocation_sha256: str
    attempt: int


class RoleAnchor(NamedTuple):
    role: PhysicalRole
    verified_evidence_sha256: str | None


class RoleObservation(NamedTuple):
    role: PhysicalRole
    context: FullContext
    disposition: Disposition
    evidence_sha256: str | None


class Check(NamedTuple):
    passed: bool
    skipped: bool


class FileMeasurement(NamedTuple):
    size: int
    sha256: str


class ReleaseArm(NamedTuple):
    root_sha256: str
    # In stock fixture order, independently measured from this clean arm.
    files: tuple[FileMeasurement, ...]


class FixtureRun(NamedTuple):
    fixture: Fixture
    pe_sha256: str
    exit_code: int
    validation_clean: bool
    receipt_sha256: str


class PdbWitness(NamedTuple):
    fixture: Fixture
    dev_pe_sha256: str
    pdb_sha256: str
    guid: str
    age: int


class ClosureWitness(NamedTuple):
    fixture: Fixture
    release_pe_sha256: str
    receipt_sha256: str


class SchemaWitness(NamedTuple):
    # Slot is the position in this stock revision's schema validation roster.
    slot: int
    document_sha256: str
    schema_sha256: str


class RecordedFixture(NamedTuple):
    file: FileMeasurement
    verified: bool


class ProfileMeasurement(NamedTuple):
    profile: Profile
    release: Check
    arm_a: ReleaseArm
    arm_b: ReleaseArm
    all_artifacts_match: bool
    debug_symbols: Check
    dev_root_sha256: str
    dev_built: bool
    pdb_verified: bool
    pdbs: tuple[PdbWitness, ...]
    fixture_validation: Check
    # Exact per-fixture successful run receipts, in the same fixture order.
    fixture_runs: tuple[FixtureRun, ...]
    closures: tuple[ClosureWitness, ...]
    compute_readback_verified: bool
    ledger_recording: Check
    # Both profiles need verified recorded rows, backed by the release PEs.
    recorded_fixtures: tuple[RecordedFixture, ...]


class OfflineShader(NamedTuple):
    check: Check
    hlsl_constraints_passed: bool
    dxil_validated: bool
    dxc_version_matches_pin: bool
    compiled_offline_with_dxc: bool


class ProfileAnchors(NamedTuple):
    release_a_root_sha256: str
    release_b_root_sha256: str
    dev_root_sha256: str
    fixture_runs: tuple[FixtureRun, ...]
    pdbs: tuple[PdbWitness, ...]
    closures: tuple[ClosureWitness, ...]


class EligibleMeasurement(NamedTuple):
    profile: Profile
    context: FullContext
    eligible: bool
    files: tuple[FileMeasurement, ...]
    anchors: ProfileAnchors


class FullChecks(NamedTuple):
    schemas: Check
    validated_schema_count: int
    schema_roster: tuple[SchemaWitness, ...]
    dependency_closures: Check
    verified_closure_ledger_count: int
    offline_shader: OfflineShader
    reproducibility_build: ProfileMeasurement
    msvc_ltcg_build: ProfileMeasurement
    failure_recovery: Check
    # Stock negative controls must all recover with their distinct exact codes.
    recovered_exit_codes: tuple[int, ...]
    size_ledgers: Check
    contracts_valid: bool
    comparison_verified: bool
    measured_winner: Profile


class ExpectedFull(NamedTuple):
    context: FullContext
    authored_selection: Profile
    applicable: tuple[RoleAnchor, ...]
    # Supplied outside FullReport: the independently eligible measurements
    # are not inferred from that report's claimed comparison or selection.
    measured: tuple[EligibleMeasurement, ...]
    schema_roster: tuple[SchemaWitness, ...]


class FullReport(NamedTuple):
    context: FullContext
    mode: Mode
    status: FullStatus
    exit_code: int
    full_baseline_passed: bool
    missing_prerequisites: tuple
    missing_build_coverage: tuple
    concrete_failures: tuple
    checks: FullChecks
    declared_pending: tuple[PhysicalRole, ...]
    physical: tuple[RoleObservation, ...]


class StageDecision(NamedTuple):
    outcome: StageOutcome
    outstanding: tuple[PhysicalRole, ...] = ()


class ArchiveContext(NamedTuple):
    full: FullContext
    role: ArchiveRole
    seal_sha256: str
    selected_profile: Profile


class MemberSpec(NamedTuple):
    path: str
    size: int
    sha256: str


class ExpectedArchive(NamedTuple):
    context: ArchiveContext
    inner_zip_sha256: str
    members: tuple[MemberSpec, ...]
    raw_limit: int
    member_limit: int
    total_limit: int


class ArchiveSnapshot(NamedTuple):
    context: ArchiveContext
    raw: bytes


_HASH = re.compile(r"[0-9a-f]{64}")
_GIT = re.compile(r"[0-9a-f]{40}")
_GUID = re.compile(r"[0-9a-f]{32}")
_FIXTURE_COUNT = len(Fixture)
# 36 entries in schema_validator.ARTIFACT_SCHEMA_MAPPINGS on the reviewed
# base. A different stock roster needs a new, explicit fixture projection.
_SCHEMA_COUNT = 36
_RECOVERY_CODES = (11, 25, 36, 60, 61)
_UINT63 = (1 << 63) - 1
_INVALID = StageDecision(StageOutcome.INVALID)
_NOT_STAGEABLE = StageDecision(StageOutcome.NOT_STAGEABLE)


def _hex(value, pattern=_HASH):
    return type(value) is str and pattern.fullmatch(value) is not None


def _positive(value, ceiling=_UINT63):
    return type(value) is int and 0 < value <= ceiling


def _true(*values):
    return all(value is True for value in values)


def _empty(value):
    return type(value) is tuple and len(value) == 0


def _full_context(value):
    return (
        type(value) is FullContext and type(value.run) is RepositoryRun
        and _positive(value.run.repository_id) and _positive(value.run.run_id)
        and _hex(value.source, _GIT) and _hex(value.tree, _GIT)
        and all(_hex(field) for field in (value.authored_manifest_sha256,
                value.configuration_sha256, value.invocation_sha256))
        and _positive(value.attempt)
    )


def _passed(value):
    return type(value) is Check and value.passed is True and value.skipped is False


def _files(value):
    return (
        type(value) is tuple and len(value) == _FIXTURE_COUNT
        and all(type(row) is FileMeasurement and _positive(row.size) and _hex(row.sha256)
                for row in value)
    )


def _arm(value):
    return type(value) is ReleaseArm and _hex(value.root_sha256) and _files(value.files)


def _runs(value, files):
    return (
        type(value) is tuple and len(value) == _FIXTURE_COUNT
        and all(type(run) is FixtureRun and run.fixture is fixture
                and _hex(run.pe_sha256) and run.pe_sha256 == file.sha256
                and type(run.exit_code) is int and run.exit_code == 0 and run.validation_clean is True
                and _hex(run.receipt_sha256) for fixture, run, file in zip(Fixture, value, files))
    )


def _pdbs(value):
    return (
        type(value) is tuple and len(value) == _FIXTURE_COUNT
        and all(type(row) is PdbWitness and row.fixture is fixture
                and _hex(row.dev_pe_sha256) and _hex(row.pdb_sha256)
                and _hex(row.guid, _GUID) and row.guid != "0" * 32 and _positive(row.age, (1 << 32) - 1)
                for fixture, row in zip(Fixture, value))
    )


def _closures(value, files):
    return (
        type(value) is tuple and len(value) == _FIXTURE_COUNT
        and all(type(row) is ClosureWitness and row.fixture is fixture
                and _hex(row.release_pe_sha256) and row.release_pe_sha256 == file.sha256
                and _hex(row.receipt_sha256) for fixture, row, file in zip(Fixture, value, files))
    )


def _schema_roster(value):
    return (
        type(value) is tuple and len(value) == _SCHEMA_COUNT
        and all(type(row) is SchemaWitness and type(row.slot) is int and row.slot == slot
                and _hex(row.document_sha256) and _hex(row.schema_sha256)
                for slot, row in enumerate(value))
        and len({row.document_sha256 for row in value}) == _SCHEMA_COUNT
    )


def _recorded(value, files):
    return (
        type(value) is tuple and len(value) == _FIXTURE_COUNT
        and all(type(row) is RecordedFixture and row.verified is True for row in value)
        and _files(tuple(row.file for row in value)) and tuple(row.file for row in value) == files
    )


def _measured_profile(value, profile):
    if not (
        type(value) is ProfileMeasurement and value.profile is profile
        and _passed(value.release) and _arm(value.arm_a) and _arm(value.arm_b)
        and value.all_artifacts_match is True and value.arm_a.files == value.arm_b.files
        and _passed(value.debug_symbols) and _hex(value.dev_root_sha256)
        and _true(value.dev_built, value.pdb_verified) and _pdbs(value.pdbs)
        and _passed(value.fixture_validation) and value.compute_readback_verified is True
        and _runs(value.fixture_runs, value.arm_a.files) and _closures(value.closures, value.arm_a.files)
        and _passed(value.ledger_recording) and _recorded(value.recorded_fixtures, value.arm_a.files)
    ):
        return False
    return True


def _profile_anchors(anchors, result, files):
    return (
        type(anchors) is ProfileAnchors
        and all(_hex(field) for field in (anchors.release_a_root_sha256, anchors.release_b_root_sha256,
                                         anchors.dev_root_sha256))
        and (anchors.release_a_root_sha256, anchors.release_b_root_sha256, anchors.dev_root_sha256)
        == (result.arm_a.root_sha256, result.arm_b.root_sha256, result.dev_root_sha256)
        and _runs(anchors.fixture_runs, files) and anchors.fixture_runs == result.fixture_runs
        and _pdbs(anchors.pdbs) and anchors.pdbs == result.pdbs
        and _closures(anchors.closures, files) and anchors.closures == result.closures
    )


def _full_checks(checks, expected):
    if not (
        type(checks) is FullChecks and _passed(checks.schemas)
        and type(checks.validated_schema_count) is int and checks.validated_schema_count == _SCHEMA_COUNT
        and _schema_roster(expected.schema_roster) and _schema_roster(checks.schema_roster)
        and checks.schema_roster == expected.schema_roster
        and _passed(checks.dependency_closures) and type(checks.verified_closure_ledger_count) is int
        and checks.verified_closure_ledger_count == len(Profile) * _FIXTURE_COUNT
        and type(checks.offline_shader) is OfflineShader and _passed(checks.offline_shader.check)
        and _true(checks.offline_shader.hlsl_constraints_passed, checks.offline_shader.dxil_validated,
                  checks.offline_shader.dxc_version_matches_pin, checks.offline_shader.compiled_offline_with_dxc)
        and _measured_profile(checks.reproducibility_build, Profile.CLANG)
        and _measured_profile(checks.msvc_ltcg_build, Profile.MSVC)
        and _passed(checks.failure_recovery)
        and type(checks.recovered_exit_codes) is tuple
        and len(checks.recovered_exit_codes) == len(_RECOVERY_CODES)
        and all(type(code) is int for code in checks.recovered_exit_codes)
        and checks.recovered_exit_codes == _RECOVERY_CODES
        and _passed(checks.size_ledgers) and _true(checks.contracts_valid, checks.comparison_verified)
    ):
        return False
    rows = (checks.reproducibility_build, checks.msvc_ltcg_build)
    roots = {root for row in rows
             for root in (row.arm_a.root_sha256, row.arm_b.root_sha256, row.dev_root_sha256)}
    pdbs = tuple(pdb for row in rows for pdb in row.pdbs)
    evidence = {item.receipt_sha256 for row in rows for item in (*row.fixture_runs, *row.closures)}
    evidence.update(pdb.pdb_sha256 for pdb in pdbs)
    fixture_coverage = len(Profile) * _FIXTURE_COUNT
    if (len(roots) != len(Profile) * 3 or len(evidence) != 3 * fixture_coverage
            or len({pdb.guid for pdb in pdbs}) != fixture_coverage):
        return False
    observations = expected.measured
    if type(observations) is not tuple or len(observations) != len(rows):
        return False
    for observed, result in zip(observations, rows):
        if not (
            type(observed) is EligibleMeasurement and observed.profile is result.profile
            and _full_context(observed.context) and observed.context == expected.context
            and observed.eligible is True and _files(observed.files)
            and observed.files == tuple(row.file for row in result.recorded_fixtures)
            and _profile_anchors(observed.anchors, result, observed.files)
        ):
            return False
    clang, msvc = (sum(file.size for file in row.files) for row in observations)
    authored = expected.authored_selection
    # Both are independently eligible and join the preceding positive checks. Match
    # size_ledger._winner_from_eligible; retain the independently authored
    # selected profile on an aggregate tie. Never correct a stale authored pin.
    measured = authored if clang == msvc else (Profile.CLANG if clang < msvc else Profile.MSVC)
    return authored is measured and checks.measured_winner is measured


def _applicable(expected):
    if type(expected) is not tuple or not 1 <= len(expected) <= len(PhysicalRole):
        return None
    anchors = {}
    for row in expected:
        if not (type(row) is RoleAnchor and type(row.role) is PhysicalRole
                and (row.verified_evidence_sha256 is None or _hex(row.verified_evidence_sha256))
                and row.role not in anchors):
            return None
        anchors[row.role] = row.verified_evidence_sha256
    admitted = [sha for sha in anchors.values() if sha is not None]
    if len(set(admitted)) != len(admitted):
        return None
    return anchors


def assess_full_stage(expected: ExpectedFull, report: FullReport) -> StageDecision:
    """Admit only the exact pending case; never change Full's original outcome."""
    if not (
        type(expected) is ExpectedFull and _full_context(expected.context)
        and type(expected.authored_selection) is Profile
        and type(report) is FullReport and _full_context(report.context)
        and report.context == expected.context and report.mode is Mode.FULL
        and type(report.exit_code) is int
    ):
        return _INVALID
    if report.exit_code != 2:
        return _NOT_STAGEABLE
    anchors = _applicable(expected.applicable)
    if not (
        anchors is not None and report.status is FullStatus.PHYSICAL_PENDING
        and report.full_baseline_passed is False and _empty(report.missing_prerequisites)
        and _empty(report.missing_build_coverage) and _empty(report.concrete_failures)
        and _full_checks(report.checks, expected)
        and type(report.physical) is tuple and len(report.physical) == len(anchors)
        and type(report.declared_pending) is tuple and 1 <= len(report.declared_pending) <= len(anchors)
        and all(type(role) is PhysicalRole for role in report.declared_pending)
    ):
        return _INVALID
    seen = set()
    absent = set()
    for row in report.physical:
        if not (
            type(row) is RoleObservation and type(row.role) is PhysicalRole
            and row.role in anchors and row.role not in seen and _full_context(row.context)
            and row.context == expected.context
        ):
            return _INVALID
        seen.add(row.role)
        if (row.disposition is Disposition.ABSENT and row.evidence_sha256 is None
                and anchors[row.role] is None):
            absent.add(row.role)
        elif not (row.disposition is Disposition.PASS and _hex(row.evidence_sha256)
                  and row.evidence_sha256 == anchors[row.role]):
            return _INVALID
    pending = set(report.declared_pending)
    if not absent or len(pending) != len(report.declared_pending) or pending != absent:
        return _INVALID
    return StageDecision(StageOutcome.SYNTHETIC_PHYSICAL_PENDING,
                         tuple(role for role in PhysicalRole if role in absent))

# Narrow synthetic wire profile: single-disk ZIP, ordinary named members,
# stored/deflated only, no comments, descriptors, extras, ZIP64 or overlays.
# Limits are ceilings, not assumptions supplied by the ZIP producer.
_MAX_RAW = 32 * 1024 * 1024
_MAX_FILE = 16 * 1024 * 1024
_MAX_TOTAL = 32 * 1024 * 1024
_MAX_MEMBERS = 32
_MAX_PATH = 160
_CHUNK = 64 * 1024
_RATIO = 256
_EOCD = Struct("<4s4H2LH")
_CENTRAL = Struct("<4s6H3L5H2L")
_LOCAL = Struct("<4s5H3L2H")
_COMPONENT = re.compile(r"[a-z0-9][a-z0-9_.-]*")
_DEVICES = frozenset({"con", "prn", "aux", "nul", "conin$", "conout$"}
                     | {f"{p}{n}" for p in ("com", "lpt") for n in range(10)})
_DEPLOY = frozenset("deploy/nw_" + name + ".exe" for name in
                    ("empty_player", "clear_present_fixture", "compute_shader_fixture"))
_DOCUMENTED = _DEPLOY | frozenset({
    "evidence/artifact-manifest.json", "evidence/build-checks.json",
    "evidence/shaders-manifest.json", "evidence/toolchain-manifest.v1.json",
    "evidence/reproducibility/release-build-reproducibility.json",
    "evidence/reproducibility/msvc-ltcg-release-reproducibility.json",
} | {"evidence/ledgers/" + fixture + "-" + compiler + "-release.json"
     for fixture in ("empty-player", "clear-present", "compute-fixture")
     for compiler in ("clang-cl", "msvc-ltcg")})


def _archive_context(value):
    return (
        type(value) is ArchiveContext and _full_context(value.full)
        and value.role is ArchiveRole.SYNTHETIC_FULL_CANDIDATE
        and _hex(value.seal_sha256) and type(value.selected_profile) is Profile
    )


def _safe_path(value):
    # No normalization: reject Windows alternate names (drive/UNC, ADS,
    # backslashes, trailing dot/space, case variants, device and 8.3 aliases),
    # POSIX traversal, Unicode and separator ambiguities rather than rewrite.
    return (
        type(value) is str and 0 < len(value) <= _MAX_PATH
        and all(_COMPONENT.fullmatch(component) and not component.endswith(".")
                and component.partition(".")[0] not in _DEVICES
                for component in value.split("/"))
    )


def _expected_members(expected):
    if not (
        type(expected.members) is tuple and 1 <= len(expected.members) <= _MAX_MEMBERS
        and _positive(expected.raw_limit, _MAX_RAW)
        and _positive(expected.member_limit, _MAX_FILE)
        and _positive(expected.total_limit, _MAX_TOTAL)
    ):
        return None
    rows = {}
    total = 0
    for row in expected.members:
        if not (
            type(row) is MemberSpec and _safe_path(row.path)
            and row.path in _DOCUMENTED and row.path not in rows
            and _positive(row.size, expected.member_limit) and _hex(row.sha256)
        ):
            return None
        rows[row.path] = row
        total += row.size
        if total > expected.total_limit:
            return None
    return rows if _DEPLOY.issubset(rows) else None


def _central_offset(raw, count):
    """Bound even the entries ZipFile could instantiate, before constructing it."""
    end = len(raw) - _EOCD.size
    if end < 0:
        return None
    sig, disk, first_disk, disk_count, all_count, size, offset, comment = _EOCD.unpack_from(raw, end)
    if not (
        sig == b"PK\x05\x06" and not (disk or first_disk or comment)
        and disk_count == all_count == count and offset + size == end
        and count * (_CENTRAL.size + 1) <= size <= count * (_CENTRAL.size + _MAX_PATH)
    ):
        return None
    pos = offset
    for _ in range(count):
        if pos + _CENTRAL.size > end:
            return None
        fields = _CENTRAL.unpack_from(raw, pos)
        name_size, extra_size, comment_size, member_disk = fields[10:14]
        if (fields[0] != b"PK\x01\x02" or not 1 <= name_size <= _MAX_PATH
                or extra_size or comment_size or member_disk):
            return None
        pos += _CENTRAL.size + name_size
    return offset if pos == end else None


def _ordinary(info):
    attr = info.external_attr
    # DOS flags may be read-only or archive, but never volume/device, directory,
    # reparse point, etc. For Unix, demand explicit regular-file mode and no
    # setuid/setgid/sticky file, instead of treating absent type as ordinary.
    if attr & 0xFFFF & ~0x21:
        return False
    mode = attr >> 16
    return (
        (info.create_system == 0 and mode == 0)
        or (info.create_system == 3 and stat.S_ISREG(mode) and mode & 0o7000 == 0)
    )


def _payload(raw, start, end, info, member):
    digest = sha256()
    crc = 0
    count = 0
    view = memoryview(raw)
    inflater = decompressobj(-15) if info.compress_type == ZIP_DEFLATED else None

    def add(data):
        nonlocal count, crc
        count += len(data)
        if count > member.size:
            return False
        digest.update(data)
        crc = crc32(data, crc)
        return True

    for offset in range(start, end, _CHUNK):
        chunk = view[offset:min(offset + _CHUNK, end)]
        if inflater is None:
            if not add(chunk):
                return False
            continue
        while len(chunk):
            if inflater.eof:
                return False
            size = min(_CHUNK, member.size - count + 1)
            out = inflater.decompress(chunk, size)
            if inflater.unused_data or not add(out):
                return False
            chunk = inflater.unconsumed_tail
    if inflater is not None:
        while not inflater.eof:
            out = inflater.decompress(b"", min(_CHUNK, member.size - count + 1))
            if not out:
                break
            if not add(out):
                return False
    # No flush() of attacker-controlled data. An EOF, not a header's claimed
    # uncompressed size, proves the exact end of a well-formed deflate stream.
    return (
        (inflater is None or inflater.eof) and count == member.size
        and crc == info.CRC and digest.hexdigest() == member.sha256
    )


def _local_end(raw, offset, central, info, member):
    if offset + _LOCAL.size > central:
        return None
    sig, version, flags, compression, _, _, crc, packed, size, name_size, extra = _LOCAL.unpack_from(raw, offset)
    name = member.path.encode("ascii")
    name_start = offset + _LOCAL.size
    start = name_start + name_size
    end = start + packed
    if not (
        sig == b"PK\x03\x04" and version == info.extract_version
        and flags == info.flag_bits and compression == info.compress_type
        and crc == info.CRC and packed == info.compress_size and size == info.file_size
        and name_size == len(name) and not extra and start <= end <= central
        and raw[name_start:start] == name
        and (compression != ZIP_STORED or packed == size)
    ):
        return None
    return end if _payload(raw, start, end, info, member) else None


def verify_projected_archive(expected: ExpectedArchive, snapshot: ArchiveSnapshot) -> ProjectionOutcome:
    """Compare one immutable inner ZIP snapshot to a separately supplied projection."""
    invalid = ProjectionOutcome.INVALID
    if not (
        type(expected) is ExpectedArchive and _archive_context(expected.context)
        and type(snapshot) is ArchiveSnapshot and _archive_context(snapshot.context)
        and snapshot.context == expected.context and _hex(expected.inner_zip_sha256)
        and type(snapshot.raw) is bytes
    ):
        return invalid
    raw = snapshot.raw
    members = _expected_members(expected)
    if members is None or not 0 < len(raw) <= expected.raw_limit:
        return invalid
    if sha256(raw).hexdigest() != expected.inner_zip_sha256:
        return invalid
    central = _central_offset(raw, len(members))
    if central is None:
        return invalid

    try:
        # ZipFile is used for central metadata only. Its stream reader can
        # stop at a falsely short declared size; validate and stream the same
        # raw local records to actual EOF within the independent bounds.
        with ZipFile(BytesIO(raw), "r") as archive:
            entries = archive.infolist()
        if len(entries) != len(members):
            return invalid
        seen = set()
        for info in entries:
            path = info.orig_filename  # Not ZipInfo's silently truncated/normalized filename.
            if not (
                _safe_path(path) and path == info.filename and path in members and path not in seen
                and _ordinary(info)
                and info.flag_bits in (0, 0x800)  # Only an optional UTF-8 name flag; ASCII whitelist remains.
                and info.compress_type in (ZIP_STORED, ZIP_DEFLATED)
                and info.extract_version in (10, 20)
                and info.file_size == members[path].size
                and 0 < info.compress_size <= expected.raw_limit
                and info.file_size <= _RATIO * info.compress_size + 4096
            ):
                return invalid
            seen.add(path)
        # No unused/gapped/local-only members, shared offsets or hidden prefix.
        offset = 0
        for info in sorted(entries, key=lambda member: member.header_offset):
            if info.header_offset != offset:
                return invalid
            offset = _local_end(raw, offset, central, info, members[info.orig_filename])
            if offset is None:
                return invalid
    except (BadZipFile, UnicodeError, NotImplementedError, ZlibError, ValueError):
        return invalid
    if offset != central:
        return invalid
    return ProjectionOutcome.SYNTHETIC_MATCH
