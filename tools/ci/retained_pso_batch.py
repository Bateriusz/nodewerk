"""Frozen R2 retained-PSO diagnostic input contract (issue #191).

This is an offline planning and archive authentication entry point, not a
physical runner or an integration verdict. Historical ZIPs are never executed
or extracted here. Later producers/collectors consume this closed inventory.
"""
from __future__ import annotations

import argparse
from dataclasses import asdict, dataclass
import hashlib
import json
import math
from pathlib import Path

PROFILE = "retained-pso-batch-v1"
PYTHON_SHA="4acbed6dd1c744b0376e3b1cf57ce906f9dc9e95e68824584c8099a63025a3c3"
PYTHON_BYTES=11133606
PYTHON_URL="https://www.python.org/ftp/python/3.12.10/python-3.12.10-embed-amd64.zip"
BASELINE = "f34a48da10bf7c118a6ff5a118e65a49961279cf"
REPOSITORY_ID = 1451966100
PREFLIGHT = 180
FINALIZATION = 240
RESERVE = 225
TOTAL = 3300
CLEANUP = 5
CORE_COUNT = 38
H01_REASON = "nominated historical main archive contains no Debris sample"
H01_EVIDENCE = "https://github.com/Bateriusz/nodewerk/issues/191#issuecomment-7614414196"


@dataclass(frozen=True)
class Archive:
    source: str
    run: int
    attempt: int
    artifact: int
    name: str
    size: int
    sha256: str


def _production(source, run, artifact, sample, size, digest):
    return Archive(source, run, 1, artifact,
                   f"demo-sample-{sample}-FHD-QHD-UHD-{source}-attempt-1",
                   size, digest)


ARCHIVES = {
    "P0": _production("1b916dd584f252e3542a3b153d3037f14887d35c", 48684666959,
                      16475273315, "debris-village-study-58db0fb152f4", 19424117,
                      "987b5aef596a0d71078add1f9f4c4281219c7fb67839dee618fd1f5bc7339c66"),
    "P1": _production(BASELINE, 48721710875, 16492274745,
                      "debris-village-study-58db0fb152f4", 19994663,
                      "c2b67b1afdcc2cc8e9a54a1101e60a00eaa2f72692d1dec0097a9a07afec3891"),
    "K": _production(BASELINE, 48721710875, 16491992010,
                     "theta-688064e419be", 3092517,
                     "a741087f51e8f94bd6229f42c8d1758294568b34b76504405c720787b27a467d"),
}
RED_DXIL_SHA = "1b2a730d4a1e761204ca8789d724814fe40897817670a76c3dd283c85eb46bd2"
RED_ROOT_SHA = "f3993ffce3bc5c4c56b2a2e60ee0fa0e2f2eaccc8dc123789e49f563671f5d28"


@dataclass(frozen=True)
class Case:
    id: str
    backend: str
    cap: int
    input: str
    operation: str
    alias: str = ""
    eligibility: str = ""


# Order and caps are normative for the diagnostic profile, not shipping fences.
CASES = (
    Case("H02", "HW", 90, "P0/FHD", "ordinary startup"),
    Case("H03", "HW", 90, "P1/FHD", "ordinary startup"),
    Case("I01", "HW", 45, "T", "trivial checked dispatch"),
    Case("I02", "HW", 45, "K", "isolated PSO"),
    Case("I03", "HW", 45, "F0", "isolated PSO"),
    Case("I04", "HW", 45, "F1", "isolated PSO"),
    Case("C01", "HW", 120, "P1/FHD", "stock initialization trace"),
    Case("C02", "HW", 120, "P0/FHD", "stock initialization trace"),
    Case("I05", "HW", 45, "G1 archived", "checked geometry"),
    Case("I06", "HW", 45, "G2 archived", "checked geometry"),
    Case("I07", "HW", 45, "P1 receiver", "isolated PSO"),
    Case("N01", "HW", 45, "N static O2/A", "checked geometry"),
    Case("N02", "HW", 45, "N01 DXIL/A+", "checked geometry"),
    Case("N03", "HW", 45, "N SRV O2/A+", "checked geometry"),
    Case("R01", "HW", 45, "G1 static O2/A", "checked geometry", "I05"),
    Case("R02", "HW", 45, "R01 DXIL/A+", "checked geometry"),
    Case("R03", "HW", 45, "G1 SRV O2/A+", "checked geometry"),
    Case("R04", "HW", 45, "G1 static O1/A", "checked geometry"),
    Case("R05", "HW", 45, "G2 static O2/A", "checked geometry", "I06"),
    Case("R06", "HW", 45, "R05 DXIL/A+", "checked geometry"),
    Case("R07", "HW", 45, "G2 SRV O2/A+", "checked geometry"),
    Case("R08", "HW", 45, "G2 static O1/A", "checked geometry"),
    Case("O01", "HW", 90, "P0", "compute/root projection hold/reuse"),
    Case("O02", "HW", 90, "P1", "compute/root projection hold/reuse"),
    Case("O03", "HW", 90, "P1", "compute/root projection release"),
    Case("O04", "HW", 60, "G1,G2", "matched producer order hold"),
    Case("O05", "HW", 60, "G2,G1", "matched producer order hold"),
    Case("D01", "HW+debug", 45, "F0", "isolated PSO", eligibility="debug layer"),
    Case("D02", "HW+debug", 45, "F1", "isolated PSO", eligibility="debug layer"),
    Case("D03", "WARP", 90, "T", "trivial checked dispatch"),
    Case("D04", "WARP", 90, "F0", "isolated PSO", eligibility="D03"),
    Case("D05", "WARP", 90, "F1", "isolated PSO", eligibility="D03"),
    Case("S01", "HW", 45, "G1 quarter", "checked geometry"),
    Case("S02", "HW", 45, "G1 half", "checked geometry"),
    Case("S03", "HW", 45, "G2 quarter", "checked geometry"),
    Case("S04", "HW", 45, "G2 half", "checked geometry"),
    Case("S05", "HW", 45, "N plus 8 steps", "checked geometry"),
    Case("S06", "HW", 45, "N plus 32 steps", "checked geometry"),
    Case("S07", "HW", 45, "N grid 2x2x1", "checked geometry", "N01"),
    Case("S08", "HW", 45, "N grid 8x8x1", "checked geometry"),
    Case("H01", "HW", 90, "B unavailable", "NOT_AVAILABLE"),
    Case("E01", "HW", 45, "P1/QHD G1", "extent pair or byte identity"),
    Case("E02", "HW", 45, "P1/QHD G2", "extent pair or byte identity"),
    Case("E03", "HW", 45, "P1/UHD G1", "extent pair or byte identity"),
    Case("E04", "HW", 45, "P1/UHD G2", "extent pair or byte identity"),
    Case("X01", "HW", 45, "F0", "isolated PSO drift recheck"),
)


# R2 selected CI envelope: two 9-minute generation/replay phases, up
# to 18 unique variants per phase, 10 minutes for the eight hosted
# controls. Measurements are conservative admission estimates, not
# promises about unmeasured variants or hard OS/I/O limits.
CI_VARIANTS=18
CI_VARIANT_PHASE_SECONDS=540
CI_VARIANT_OTHER_SECONDS=120
# The workflow gives the early validation/N01 gate two minutes and
# the remaining PS5.1 smoke eight minutes. These are separate hard caps.
CI_EARLY_GATE_SECONDS=120
CI_EARLY_OTHER_SECONDS=10
CI_SMOKE_SECONDS=480
CI_HOSTED_OTHER_SECONDS=120
CI_BUNDLE_BYTES=256*1024**2
CI_BUNDLE_OTHER_BYTES=64*1024**2


def compile_measurement_gate(samples):
    """Stop a slow/oversized DXC spike before the opt-in native build."""
    if type(samples) is not dict or set(samples)!={"neutral","red"}:
        raise ValueError("missing measured DXC samples")
    for row in samples.values():
        if type(row) is not dict:raise ValueError("invalid measured DXC sample")
        seconds=row.get("seconds")
        if type(seconds) not in (int,float) or not math.isfinite(seconds) or seconds<=0:
            raise ValueError("missing/invalid measured seconds")
        for key in ("dxil_bytes","hlsl_bytes"):
            value=row.get(key)
            if type(value) is not int or not 0<value<=16*1024**2:
                raise ValueError("missing/invalid measured "+key)
    seconds=CI_VARIANTS*2*max(row["seconds"] for row in samples.values())+CI_VARIANT_OTHER_SECONDS
    extent=CI_BUNDLE_OTHER_BYTES+CI_VARIANTS*2*max(row["dxil_bytes"]+row["hlsl_bytes"] for row in samples.values())
    reasons=[]
    if seconds>CI_VARIANT_PHASE_SECONDS:reasons.append("variant_phase_estimate_exceeds_cap")
    if extent>CI_BUNDLE_BYTES:reasons.append("bundle_estimate_exceeds_cap")
    return {"decision":"STOP" if reasons else "PROCEED","reasons":reasons,
            "variant_phase_estimated_seconds":round(seconds,3),"bundle_estimated_bytes":extent}


def measured_gate(samples,neutral=None,*,historical_bytes=0):
    """Fail closed on missing/invalid samples and enforce R2 phase estimates.

    Use twice the slower measured sample for each remaining compile/validator/
    disassembly operation, plus a fixed reserve for native admission, source
    reconstruction and staging. Later actual inventory/timeout checks remain.
    """
    compile_measurement_gate(samples)
    if type(historical_bytes) is not int or historical_bytes<0:
        raise ValueError("invalid measured historical extent")
    for row in samples.values():
        for key in ("seconds","validation_seconds"):
            val=row.get(key)
            if type(val) not in (int,float) or not math.isfinite(val) or val<0 or (key=="seconds" and val==0):
                raise ValueError("missing/invalid measured "+key)
        for key in ("dxil_bytes","hlsl_bytes","ir_bytes"):
            val=row.get(key)
            if type(val) is not int or not 0<val<=16*1024**2:
                raise ValueError("missing/invalid measured "+key)
    per=max(row["seconds"]+row["validation_seconds"] for row in samples.values())
    phase=CI_VARIANTS*2*per+CI_VARIANT_OTHER_SECONDS
    # HLSL and DXIL are retained (disassembly is not), plus bounded recipe,
    # witness, native/runtime overhead and exact already staged history.
    extent=historical_bytes+CI_BUNDLE_OTHER_BYTES+CI_VARIANTS*2*max(
        row["dxil_bytes"]+row["hlsl_bytes"] for row in samples.values())
    reasons=[]
    if phase>CI_VARIANT_PHASE_SECONDS:reasons.append("variant_phase_estimate_exceeds_cap")
    if extent>CI_BUNDLE_BYTES:reasons.append("bundle_estimate_exceeds_cap")
    early=remaining=overhead=None
    validation=sum(row["validation_seconds"] for row in samples.values())
    if neutral is not None:
        if type(neutral) is not dict:raise ValueError("invalid neutral WARP measurement")
        seconds=neutral.get("seconds");elapsed=neutral.get("gate_elapsed_seconds")
        if type(seconds) not in (int,float) or not math.isfinite(seconds) or seconds<=0:
            raise ValueError("missing/invalid neutral WARP measurement")
        if type(elapsed) not in (int,float) or not math.isfinite(elapsed) or elapsed<validation+seconds:
            raise ValueError("missing/inconsistent early gate elapsed measurement")
        if neutral.get("passed") is not True:reasons.append("neutral_warp_not_verified")
        # Actual elapsed includes both native validations, source/witness
        # preparation, execution and receipt collection; leave publication
        # headroom. The remaining estimate includes only seven hosted arms,
        # plus the existing PS5.1/process/lifecycle reserve.
        overhead=elapsed-validation-seconds
        early=elapsed+CI_EARLY_OTHER_SECONDS
        remaining=7*2*seconds+CI_HOSTED_OTHER_SECONDS
        if early>CI_EARLY_GATE_SECONDS:reasons.append("early_gate_estimate_exceeds_cap")
        if remaining>CI_SMOKE_SECONDS:reasons.append("hosted_remaining_estimate_exceeds_cap")
    else:
        reasons.append("neutral_warp_missing")
    return {"decision":"STOP" if reasons else "PROCEED","reasons":reasons,
            "variant_phase_estimated_seconds":round(phase,3),"variant_phase_cap_seconds":CI_VARIANT_PHASE_SECONDS,
            "bundle_estimated_bytes":extent,"bundle_cap_bytes":CI_BUNDLE_BYTES,
            "early_validation_seconds":round(validation,3),
            "early_other_measured_seconds":None if overhead is None else round(overhead,3),
            "early_gate_estimated_seconds":None if early is None else round(early,3),"early_gate_cap_seconds":CI_EARLY_GATE_SECONDS,
            "remaining_hosted_estimated_seconds":None if remaining is None else round(remaining,3),"remaining_hosted_cap_seconds":CI_SMOKE_SECONDS}


def plan():
    rows = [dict(asdict(case), priority="core" if i < CORE_COUNT else "optional")
            for i, case in enumerate(CASES)]
    return {
        "version": 1, "profile": PROFILE, "baseline": BASELINE,
        "kind": "diagnostic-plan-not-qualification",
        "archives": {key: asdict(value) for key, value in ARCHIVES.items()},
        "red_pair": {"P0_shader": 85, "P1_shader": 112, "root": 2,
                     "dxil_bytes": 68448, "root_bytes": 148,
                     "dxil_sha256": RED_DXIL_SHA, "root_sha256": RED_ROOT_SHA},
        "h01": {"status": "NOT_AVAILABLE", "reason": H01_REASON,
                "evidence": H01_EVIDENCE},
        "budget": {"total": TOTAL, "preflight": PREFLIGHT,
                   "finalization": FINALIZATION, "reserve": RESERVE,
                   "cleanup_per_case_included": CLEANUP,
                   "core": sum(c.cap for c in CASES[:CORE_COUNT]),
                   "cases": sum(c.cap for c in CASES)},
        "cases": rows,
    }


def validate_plan(value):
    """Reject any change to the reviewed closed inventory before execution."""
    if json.dumps(value, sort_keys=True) != json.dumps(plan(), sort_keys=True):
        raise ValueError("retained PSO plan differs from frozen R2 contract")


def verify_archive(pin: Archive, metadata: dict, path: Path):
    """Authenticate listed identity and ZIP bytes; no extraction or trust in names alone."""
    expected = {"id": pin.artifact, "name": pin.name, "size_in_bytes": pin.size,
                "digest": "sha256:" + pin.sha256, "expired": False}
    run = {"id": pin.run, "repository_id": REPOSITORY_ID,
           "head_repository_id": REPOSITORY_ID, "head_sha": pin.source,
           "head_branch": "main"}
    for key, value in expected.items():
        if type(metadata.get(key)) is not type(value) or metadata[key] != value:
            raise ValueError("artifact identity mismatch: " + key)
    actual_run = metadata.get("workflow_run")
    if not isinstance(actual_run, dict):
        raise ValueError("artifact workflow run missing")
    for key, value in run.items():
        if type(actual_run.get(key)) is not type(value) or actual_run[key] != value:
            raise ValueError("artifact run mismatch: " + key)
    if pin.attempt != 1 or not pin.name.endswith(f"-attempt-{pin.attempt}"):
        raise ValueError("artifact attempt mismatch")
    digest = hashlib.sha256()
    count = 0
    if path.is_symlink() or not path.is_file():
        raise ValueError("artifact must be a regular file")
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            count += len(chunk)
            if count > pin.size:
                raise ValueError("artifact exceeds pinned size")
            digest.update(chunk)
    if count != pin.size or digest.hexdigest() != pin.sha256:
        raise ValueError("artifact bytes differ from pinned archive")
    return {"artifact": pin.artifact, "run": pin.run, "attempt": pin.attempt,
            "source": pin.source, "bytes": count, "sha256": digest.hexdigest(),
            "status": "archive-identity-verified"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("plan")
    verify = sub.add_parser("verify-archive")
    verify.add_argument("role", choices=sorted(ARCHIVES))
    verify.add_argument("metadata", type=Path)
    verify.add_argument("archive", type=Path)
    args = parser.parse_args()
    try:
        result = plan() if args.command == "plan" else verify_archive(
            ARCHIVES[args.role], json.loads(args.metadata.read_text(encoding="utf-8")), args.archive)
    except (ValueError, OSError) as exc:
        parser.exit(1, f"retained PSO batch: {exc}\n")
    print(json.dumps(result, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
