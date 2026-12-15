"""Portable #290 Stage A observation contract; never launches a process or D3D."""
from dataclasses import dataclass
import re

PROFILE = "candytron-stage-a-r1"
ORIGINALS = (
    (16882443882, 2033594, "e7339d48154b2046366cc319be548df6d3e1047a4d87aa0ac297390025134eb3",
     "619445188793d1f60f1c954a9f7ff1ac7beda65cab6deebfc11639c7f8b1fa18"),
    (16883198430, 21055818, "263992523608177760e70a36eb786c15c7dcfdade2f593ac74844029e267680d",
     "bdb502a4b6f4de10e8bf79690402d41809d25bcaf621c7ae7ae76e276840b8d8"),
)
ORIGINAL_RUN = (49543749001, 1)
PREFLIGHT_MS, CASE_MS, CLEANUP_MS, FINALIZATION_MS = 90_000, 45_000, 5_000, 60_000
SESSION_MS = PREFLIGHT_MS + 3 * CASE_MS + FINALIZATION_MS
E_OUTOFMEMORY = 0x8007000E


@dataclass(frozen=True)
class Case:
    role: str
    artifact: int
    shader: int
    root: int
    full_shader: int
    full_root: int
    shader_bytes: int
    shader_sha256: str
    root_sha256: str


CASES = (
    Case("A1", 16882443882, 2, 3, 260, 78, 6004,
         "e6e844e5ae5df7eef3dd2ada8aa84c7589d3dc4e50ce8c3492f68f69d89b8fdc",
         "f3993ffce3bc5c4c56b2a2e60ee0fa0e2f2eaccc8dc123789e49f563671f5d28"),
    Case("A2", 16882443882, 3, 4, 261, 79, 18936,
         "489a068906b170365a657ed9034aa91f263951981eb8c5b88e12faa502a44b49",
         "59ca933c01bf5a0192579c1d15af4029e154d9cd5e476a5437f37db70292b31d"),
    Case("A3", 16883198430, 262, 80, 262, 80, 72516,
         "d8d35b885ca45d4b44f435edcf03973e23b9d832bb10457b939544d1e744199a",
         "620442b07025e636ff6adbadcce750a833649738c0539d38161e186a82da78e2"),
)


@dataclass(frozen=True)
class Session:
    """Independent expectations, not values copied from the submitted receipt."""
    launch_sha256: str
    probe_sha256: str
    identity_sha256: str
    session_id: str
    tokens: tuple[str, str, str]
    preflight_ms: int


@dataclass(frozen=True)
class Observation:
    role: str
    token: str
    launch_sha256: str
    probe_sha256: str
    identity_sha256: str
    session_id: str
    shader_sha256: str
    root_sha256: str
    start_ms: int
    stop_ms: int
    retired: bool
    timeout: bool
    telemetry_complete: bool
    root_hr: int | None
    root_object: bool
    pso_hr: int | None
    pso_object: bool
    device_removed: int | None


def _hex(value, size):
    return type(value) is str and re.fullmatch(r"[a-f0-9]{%d}" % size, value) is not None


def _hresult(value):
    return value is None or (type(value) is int and 0 <= value <= 0xFFFFFFFF)


def _failed(hr):
    return bool(hr & 0x80000000)


def _outcome(row, *, control):
    if row.timeout:
        return "timeout"
    if not row.retired:
        return "not_retired"
    if not row.telemetry_complete or row.device_removed is None:
        return "incomplete_telemetry"
    if row.device_removed != 0:
        return "device_status"
    if row.root_hr is None:
        return "missing_root_call"
    if _failed(row.root_hr):
        return "root_failure" if not row.root_object and row.pso_hr is None else "invalid_call_result"
    if not row.root_object or row.root_hr != 0:
        return "invalid_call_result"
    if row.pso_hr is None:
        return "missing_pso_call"
    if row.pso_hr == 0 and row.pso_object:
        return "control_pass" if control else "isolated_creation"
    if not _failed(row.pso_hr) or row.pso_object:
        return "invalid_call_result"
    if not control and row.pso_hr == E_OUTOFMEMORY:
        return "isolated_signature_observed"
    return "nonmatching_pso_failure"


def classify(session: Session, rows: tuple[Observation, ...]) -> tuple[str, str, str]:
    """Classify already decoded evidence; never infer historical runtime parity.

    The caller must independently verify actual loaded bytes, raw telemetry, call
    sequence and build/session manifests before constructing these records.
    """
    if (type(session) is not Session
            or not all(_hex(v, 64) for v in (session.launch_sha256,
                                            session.probe_sha256, session.identity_sha256))
            or not _hex(session.session_id, 32)
            or type(session.tokens) is not tuple or len(session.tokens) != 3
            or not all(_hex(t, 32) for t in session.tokens)
            or len(set(session.tokens + (session.session_id,))) != 4
            or type(session.preflight_ms) is not int
            or not 0 <= session.preflight_ms <= PREFLIGHT_MS
            or type(rows) is not tuple or len(rows) > 3):
        raise ValueError("invalid Stage A session")
    previous = session.preflight_ms
    outcomes = []
    for index, row in enumerate(rows):
        case = CASES[index]
        if index and outcomes[-1] != "control_pass":
            raise ValueError("case reached after failed control")
        if (type(row) is not Observation
                or (row.role, row.token, row.launch_sha256, row.probe_sha256,
                    row.identity_sha256, row.session_id, row.shader_sha256, row.root_sha256)
                != (case.role, session.tokens[index], session.launch_sha256, session.probe_sha256,
                    session.identity_sha256, session.session_id, case.shader_sha256, case.root_sha256)):
            raise ValueError("foreign observation or wrong original pair")
        if (type(row.start_ms) is not int or type(row.stop_ms) is not int
                or not previous <= row.start_ms <= row.stop_ms <= row.start_ms + CASE_MS
                or row.start_ms + CASE_MS + FINALIZATION_MS > SESSION_MS):
            raise ValueError("invalid Stage A lease")
        if (not all(type(flag) is bool for flag in
                    (row.retired, row.timeout, row.telemetry_complete, row.root_object, row.pso_object))
                or not all(_hresult(hr) for hr in (row.root_hr, row.pso_hr, row.device_removed))
                or (row.root_hr is None and (row.root_object or row.pso_hr is not None))
                or (row.pso_hr is None and row.pso_object)
                or (row.pso_hr is not None and (row.root_hr != 0 or not row.root_object))):
            raise ValueError("malformed call evidence")
        previous = row.stop_ms
        outcomes.append(_outcome(row, control=index < 2))
    return tuple(outcomes + ["not_run"] * (3 - len(outcomes)))
