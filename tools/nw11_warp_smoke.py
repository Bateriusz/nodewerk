#!/usr/bin/env python3
"""Run the canonical NW-11 command paths, requiring fresh GPU observations."""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import uuid
from pathlib import Path
import subprocess
import sys

COMMON = ("nw11_common_baseline", "nw11_common_analytic", "nw11_fallback_common", "nw11_fallback_analytic")
_RUN_SECONDS = 1
# Conservative allowance for independent QPC/GPU timestamp conversion and
# float32 reporting, not time beyond the reported measurement end.
_TIMING_PRECISION_MS = 1.0


class _DuplicateJsonKey(ValueError):
    pass


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise _DuplicateJsonKey(f"duplicate JSON member {key!r}")
        result[key] = value
    return result


def _failure_trace(trace, message):
    if trace is not None:
        try:
            trace(message)
        except (OSError, ValueError):
            # The retained diagnostics cannot replace the original failing operation.
            print("NW179 hosted WARP: failed to retain terminal diagnostics", file=sys.stderr)


def _stderr_excerpt(stderr):
    if not stderr:
        return '""'
    if isinstance(stderr, bytes):
        stderr = stderr[:1024].decode("utf-8", errors="replace")
    return json.dumps(stderr[:1024], ensure_ascii=True)


def _selected_excerpt(stderr):
    """Retain the selected-marker lines even when they follow the stderr prefix."""
    marker = "NODEWERK_SELECTED_ADAPTER_LUID="
    if isinstance(stderr, bytes):
        # TimeoutExpired supplies bytes even with the text-mode Popen path.
        lines = (line[:80].decode("utf-8", errors="replace")
                 for line in stderr.splitlines() if line.startswith(marker.encode("ascii")))
    else:
        lines = (line[:80] for line in (stderr or "").splitlines() if line.startswith(marker))
    selected = []
    for line in lines:
        selected.append(line)
        if len(selected) == 3:
            break
    return json.dumps(selected, ensure_ascii=True)


def _warp_luid(directory: Path, trace=None) -> str:
    # Input directory is the existing verified gpu-ready payload, after embedding.
    probe = directory / "nw11_capability_probe.exe"
    if trace is not None:
        trace("operation=dxgi-warp-query outcome=begin")
    try:
        result = subprocess.run([str(probe.resolve()), "--hosted-warp-luid"],
                                capture_output=True, timeout=10)
    except subprocess.TimeoutExpired as exc:
        _failure_trace(trace, "operation=dxgi-warp-query outcome=timeout stderr=" + _stderr_excerpt(exc.stderr))
        raise ValueError("DXGI WARP query timed out") from exc
    except OSError:
        _failure_trace(trace, "operation=dxgi-warp-query outcome=launch-error")
        raise
    if result.returncode or not re.fullmatch(rb"[0-9A-F]{8}:[0-9A-F]{8}\r?\n", result.stdout):
        _failure_trace(trace, f"operation=dxgi-warp-query outcome=invalid exit={result.returncode} stderr="
                       + _stderr_excerpt(getattr(result, "stderr", None)))
        raise ValueError(f"DXGI WARP adapter query failed (exit {result.returncode})")
    luid = result.stdout.strip().decode("ascii")
    if trace is not None:
        trace("operation=dxgi-warp-query outcome=observed luid=" + luid)
    return luid


def _bindings(directory: Path, commit: str) -> dict:
    data = json.loads((directory / "nw11-production-binding.json").read_bytes(),
                      object_pairs_hook=_unique_object)
    if not re.fullmatch("[0-9a-f]{40}", commit) or not isinstance(data, dict) or data.get("commit") != commit:
        raise ValueError("missing or stale post-embed source identity")
    rows = data.get("artifacts")
    if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
        raise ValueError("missing post-embed artifacts")
    expected = {}
    for name in COMMON:
        filename = name + ".exe"
        matches = [row for row in rows if row.get("file") == filename]
        if len(matches) != 1:
            raise ValueError(f"{name}: missing or duplicate post-embed binding")
        row = matches[0]
        if (row.get("specialization") != ("analytic" if name.endswith("_analytic") else "common")
                or not all(isinstance(row.get(k), str) and re.fullmatch("[0-9a-f]{64}", row[k])
                           for k in ("sha256", "package_sha256"))
                or hashlib.sha256((directory / filename).read_bytes()).hexdigest() != row["sha256"]):
            raise ValueError(f"{name}: wrong specialization or post-embed PE identity")
        expected[name] = row
    return expected


def _check_observation(name: str, data: dict, stderr: str, luid: str, commit: str,
                       launch: str, bound: dict) -> None:
    marker = "NODEWERK_SELECTED_ADAPTER_LUID="
    selected = [line for line in stderr.splitlines() if line.startswith(marker)]
    fields = {"format": "nw11-raw-run.v1", "task": "NW-11", "launch_id": launch,
              "tested_commit": commit, "role": name, "status": "eligible",
              "executable_sha256": bound["sha256"], "package_sha256": bound["package_sha256"]}
    if selected != [marker + luid] or not isinstance(data, dict) or any(
            data.get(k) != v for k, v in fields.items()):
        raise ValueError(f"{name}: wrong actual selected adapter, launch or embedded identity")
    measured = data.get("measurement")
    if not isinstance(measured, dict):
        raise ValueError(f"{name}: missing frame observations")
    gpu, cpu = measured.get("gpu_time_samples"), measured.get("cpu_submit_samples")

    def numbers(values, *, positive):
        try:
            return isinstance(values, list) and bool(values) and all(
                type(x) in (float, int) and math.isfinite(x) and (x > 0 if positive else x >= 0)
                for x in values)
        except OverflowError:
            return False
    timing = data.get("timing")
    if not isinstance(timing, dict):
        raise ValueError(f"{name}: missing stock measurement interval")
    clock = [timing.get(k) for k in ("warmup_start_qpc_ms", "measurement_start_qpc_ms",
                                     "measurement_end_qpc_ms")]
    if (not numbers(clock, positive=True) or not clock[0] <= clock[1] < clock[2]
            or not _RUN_SECONDS * 1000 <= clock[2] - clock[1] <= 60000):
        raise ValueError(f"{name}: inconsistent one-second stock measurement interval")
    if not numbers(gpu, positive=True) or not numbers(cpu, positive=False) or len(gpu) != len(cpu):
        raise ValueError(f"{name}: missing, invalid or unpaired frame observations")
    # The harness starts each frame before the requested duration, waits for
    # retirement, and only then records the sample. Its end QPC is read after
    # the loop, so the final frame can cross the nominal deadline, but that
    # overrun is already included in the observed window. CPU submission and
    # GPU execution can overlap: independently bound each serial stream.
    elapsed_limit = clock[2] - clock[1] + _TIMING_PRECISION_MS
    for label, samples in (("CPU", cpu), ("GPU", gpu)):
        if any(sample > elapsed_limit for sample in samples) or math.fsum(samples) > elapsed_limit:
            raise ValueError(f"{name}: {label} observations exceed measured window")
    # These intervals are not a draw or pixel oracle.


def run(directory: Path, output: Path, *, observe_commit: str | None = None, trace=None, retain=None) -> None:
    strict = observe_commit is not None
    if (trace is not None or retain is not None) and not strict:
        raise ValueError("trial evidence callbacks require an authenticated strict observation")
    if strict:
        bindings = _bindings(directory, observe_commit)
        luid = _warp_luid(directory, trace)
        launched = set()
    output.mkdir(parents=True, exist_ok=True)
    for name in COMMON:
        executable = directory / (name + ".exe")
        if not executable.is_file():
            raise ValueError(f"missing production-bound executable: {executable}")
        report = output / f"{name}-warp-smoke.json"
        report.unlink(missing_ok=True)
        command = [str(executable.resolve()), "--allow-software", "--headless", "--benchmark-json",
                   str(report.resolve()), "--warmup-seconds", "0", "--runs", "1",
                   "--run-seconds", str(_RUN_SECONDS)]
        if strict:
            launch = uuid.uuid4().hex
            if launch in launched:
                raise ValueError(f"{name}: duplicate stock launch identity")
            launched.add(launch)
            command.extend(["--adapter-luid", luid, "--launch-id", launch, "--commit", observe_commit,
                            "--role", name])
            if trace is not None:
                trace(f"role={name} launch={launch} outcome=begin")
        try:
            result = subprocess.run(command, capture_output=True, text=True, errors="replace", timeout=60)
        except subprocess.TimeoutExpired as exc:
            if trace is not None:
                _failure_trace(trace, f"role={name} launch={launch} outcome=timeout selected_markers="
                               + _selected_excerpt(exc.stderr) + " stderr=" + _stderr_excerpt(exc.stderr))
            raise ValueError(f"{name}: hosted WARP command-path timed out after 60s") from exc
        except OSError:
            if trace is not None:
                _failure_trace(trace, f"role={name} launch={launch} outcome=launch-error")
            raise
        if trace is None:
            for stream in (result.stdout, result.stderr):
                if stream:
                    print(stream, end="", flush=True)
        else:
            message = (f"role={name} launch={launch} outcome=exit exit={result.returncode} "
                       + "selected_markers=" + _selected_excerpt(result.stderr) + " stderr="
                       + _stderr_excerpt(result.stderr))
            if result.returncode:
                _failure_trace(trace, message)
            else:
                trace(message)
        if result.returncode != 0:
            raise ValueError(f"{name}: hosted WARP command-path exited {result.returncode}")
        try:
            raw_report = report.read_text(encoding="utf-8") if retain is None else retain(report)
            data = json.loads(raw_report, object_pairs_hook=_unique_object) if strict else json.loads(raw_report)
            samples = data["measurement"]["gpu_time_samples"]
        except _DuplicateJsonKey as exc:
            raise ValueError(f"{name}: {exc} in GPU timing report at {report}") from exc
        except (OSError, ValueError, KeyError, TypeError) as exc:
            raise ValueError(f"{name}: no fresh, readable GPU timing report at {report}") from exc
        if strict:
            _check_observation(name, data, result.stderr, luid, observe_commit, launch, bindings[name])
            if trace is not None:
                trace(f"role={name} launch={launch} outcome=validated-report")
        if not isinstance(samples, list) or not samples:
            raise ValueError(f"{name}: hosted WARP command-path produced no GPU timestamp samples")
        print(f"{name}: hosted WARP command-path recorded {len(samples)} GPU timestamps", flush=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--executables", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--observe-commit", metavar="FULL_SHA",
                        help="Opt in to DXGI WARP selection and per-launch post-embed identity checks.")
    args = parser.parse_args()
    try:
        run(args.executables, args.output, observe_commit=args.observe_commit)
    except (OSError, ValueError) as exc:
        print(f"NW11 hosted WARP: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
