"""E1.2: portable consistency checks for one bounded NW11 stock-child observation.

No launch, OS observation, native eligibility or pixel check is performed here.
The caller, not the candidate JSON, supplies a qualified arm, live scout and
process supervisor custody. Two copied identifiers do not establish that trust.
"""
from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
import json
import math
from pathlib import PureWindowsPath
import re
from subprocess import list2cmdline

from nw11_hosted_contract import Origin, UpstreamArm
from nw11_warp_scout_receipt import CAPABLE, ExpectedScout, inspect_receipt

MAX_OUTPUT = 4 * 1024 * 1024  # This bounded diagnostic record only.
DEADLINE_MS = 60_000
U64 = (1 << 64) - 1


def require(ok, what):
    if not ok:
        raise ValueError(what)


def hexword(value, width):
    return type(value) is str and re.fullmatch(r"[a-f0-9]{%d}" % width, value) is not None


def uint(value, maximum):
    return type(value) is int and 0 < value <= maximum


def finite(value):
    return (type(value) in (float, int) and abs(value) <= 1e308
            and math.isfinite(value))


def win_path(value):
    if type(value) is not str or '"' in value or any(ord(c) < 32 for c in value):
        return False
    p = PureWindowsPath(value)
    return p.is_absolute() and ".." not in p.parts and str(p) == value


@dataclass(frozen=True)
class Scope:
    """Trusted, host-local live supervisor epoch; opaque digests, no host names."""
    job: int
    run: int
    attempt: int
    boot: str
    epoch: str

    def check(self, origin):
        require(all(uint(x, U64) for x in (self.job, self.run, self.attempt)) and
                (self.job, self.run, self.attempt) == (origin.job, origin.run, origin.attempt)
                and hexword(self.boot, 64) and hexword(self.epoch, 64), "foreign execution scope")


@dataclass(frozen=True)
class Plan:
    producer: Origin
    arm: UpstreamArm
    scout_origin: ExpectedScout
    scope: Scope
    image: str
    cwd: str
    report: str
    luid: str
    nonce: str

    def argv(self):
        return (self.image, "--allow-software", "--headless", "--benchmark-json", self.report,
                "--warmup-seconds", "0", "--runs", "1", "--run-seconds", "1",
                "--adapter-luid", self.luid, "--launch-id", self.nonce)

    def check(self):
        a, b = self.producer.fields(), self.scout_origin.fields()
        self.arm.fields()
        require(all(a[key] == b[key] for key in
                    ("repository", "source", "tree", "plan_sha256", "run", "attempt")),
                "foreign producer or scout")
        self.scope.check(self.scout_origin)
        require(all(win_path(v) for v in (self.image, self.cwd, self.report))
                and PureWindowsPath(self.report).parent == PureWindowsPath(self.cwd)
                and PureWindowsPath(self.report) != PureWindowsPath(self.image)
                and hexword(self.nonce, 32) and type(self.luid) is str
                and re.fullmatch(r"[0-9a-f]{8}:[0-9a-f]{8}", self.luid)
                and self.luid != "00000000:00000000", "invalid launch prescription")


@dataclass(frozen=True)
class ScoutCapture:
    scope: Scope
    # Fresh E0 bytes captured from the trusted scout handle in this epoch.
    digest: str


@dataclass(frozen=True)
class SpawnObservation:
    # Parent-owned record at direct spawn, exit and completed capture. This
    # must not be reconstructed from, or deserialized out of, the child report.
    scope: Scope
    image: str
    image_sha256: str
    argv: tuple[str, ...]
    command_line: str
    cwd: str
    exclusive_report: str
    direct: bool
    nonce: str
    pid: int
    created_filetime: int
    started_qpc_ms: float
    finished_qpc_ms: float
    deadline_ms: int
    exit_code: int
    timed_out: bool
    cleanup_ok: bool
    stdout_sha256: str
    stderr_sha256: str
    report_sha256: str


def _pairs(items):
    result = {}
    for key, value in items:
        require(key not in result, "duplicate JSON key")
        result[key] = value
    return result


def _read(data):
    def invalid(_):
        raise ValueError("nonfinite JSON")
    try:
        return json.loads(data.decode("utf-8"), object_pairs_hook=_pairs, parse_constant=invalid)
    except RecursionError as exc:
        raise ValueError("excessive JSON depth") from exc


def match_bytes(data, expected):
    require(type(data) is bytes and len(data) <= MAX_OUTPUT and hexword(expected, 64)
            and sha256(data).hexdigest() == expected, "foreign or oversized captured bytes")


def verify(plan: Plan, scout: ScoutCapture, child: SpawnObservation, *,
           scout_bytes: bytes, stdout: bytes, stderr: bytes, report: bytes) -> str:
    """Validate supplied evidence, never turn a portable pass into native proof."""
    plan.check()
    for scope in (scout.scope, child.scope):
        scope.check(plan.scout_origin)
        require(scope == plan.scope, "foreign live observation epoch")
    match_bytes(scout_bytes, scout.digest)
    roles = inspect_receipt(scout_bytes, expected=plan.scout_origin)
    warp = _read(scout_bytes)["warp"]
    require(roles[plan.arm.role] == CAPABLE and warp["luid"] == plan.luid,
            "scout did not qualify this role on the selected software device")

    argv = plan.argv()
    require(child.direct is True and child.image == plan.image
            and child.image_sha256 == plan.arm.pe_sha256 and child.argv == argv
            and child.command_line == list2cmdline(argv) and child.cwd == plan.cwd
            and child.exclusive_report == plan.report and child.nonce == plan.nonce,
            "wrong effective launch or output custody")
    require(uint(child.pid, 0xffffffff) and uint(child.created_filetime, U64)
            and type(child.exit_code) is int and child.exit_code == 0
            and child.timed_out is False and child.cleanup_ok is True,
            "unsuccessful process lifetime")
    start, end = child.started_qpc_ms, child.finished_qpc_ms
    require(type(child.deadline_ms) is int and child.deadline_ms == DEADLINE_MS
            and finite(start) and finite(end) and 0 <= start < end
            and end - start <= DEADLINE_MS, "invalid deadline or clock span")
    for data, digest in ((stdout, child.stdout_sha256), (stderr, child.stderr_sha256),
                         (report, child.report_sha256)):
        match_bytes(data, digest)
    prefix = b"NODEWERK_SELECTED_ADAPTER_LUID="
    markers = [line for line in stderr.splitlines() if prefix in line]
    require(markers == [prefix + plan.luid.upper().encode("ascii")], "wrong selected adapter")

    doc = _read(report)
    try:
        require(doc["format"] == "nw11-raw-run.v1" and type(doc["version"]) is int
                and doc["version"] == 1 and doc["task"] == "NW-11" and doc["status"] == "eligible"
                and doc["launch_id"] == plan.nonce and doc["executable_sha256"] == plan.arm.pe_sha256
                and doc["package_sha256"] == plan.arm.nwp_sha256
                and type(doc["process_id"]) is int and doc["process_id"] == child.pid
                and type(doc["process_creation_filetime"]) is int
                and doc["process_creation_filetime"] == child.created_filetime,
                "wrong child identity or report format")
        adapter = doc["adapter"]
        require(adapter["adapter_luid"] == plan.luid and all(
            type(adapter[k]) is int and adapter[k] == warp[k] for k in ("vendor_id", "device_id")),
            "contradictory reported adapter")
        t = doc["timing"]
        warm, begin, finish = (t[k] for k in ("warmup_start_qpc_ms", "measurement_start_qpc_ms",
                                              "measurement_end_qpc_ms"))
        require(all(finite(v) for v in (warm, begin, finish))
                and start <= warm <= begin < finish <= end, "invalid measurement clock")
        m = doc["measurement"]
        gpu, cpu = m["gpu_time_samples"], m["cpu_submit_samples"]
        require(type(gpu) is list and type(cpu) is list and len(gpu) == len(cpu) > 0
                and all(finite(v) and v > 0 for v in gpu)
                and all(finite(v) and v >= 0 for v in cpu), "missing or invalid paired samples")
    except (KeyError, TypeError) as exc:
        raise ValueError("malformed stock child report") from exc
    return "PORTABLE_E1_CONSISTENT"
