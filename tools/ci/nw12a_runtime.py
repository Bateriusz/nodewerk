"""Same-runner NW12A WARP authority and immutable hosted execution receipts."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryFile
import time

if __package__:
    from . import nw12a_producer as producer
    from .nw12a_producer_plan import exact_hosted_budget, KIND
else:
    import nw12a_producer as producer
    from nw12a_producer_plan import exact_hosted_budget, KIND

audio_demo = producer.audio_demo
capture = producer.audio_demo_capture
_LUID = re.compile(r"[0-9A-F]{8}:[0-9A-F]{8}")
_LUID_MARKER = "NODEWERK_SELECTED_ADAPTER_LUID"
_SHA256 = re.compile(r"[0-9a-f]{64}")
_MAX_OUTPUT = 4 * 1024 * 1024


def _luid(value: object) -> str:
    if type(value) is not str or not _LUID.fullmatch(value) or value == "00000000:00000000":
        raise ValueError("invalid authoritative NW12A WARP LUID")
    return value


def selected_luid(stderr: str, expected: str) -> str:
    """Only exactly one canonical selected-LUID line from real child stderr qualifies."""
    expected = _luid(expected)
    labels = [line for line in stderr.splitlines() if line.strip().upper().startswith(_LUID_MARKER)]
    if labels != [f"{_LUID_MARKER}={expected}"]:
        raise ValueError("required NW12A child selected LUID missing, malformed, duplicate or wrong")
    return expected


def _markers(stdout: str, name: str) -> tuple[str, ...]:
    matches = [line for line in stdout.splitlines() if line.strip().upper().startswith(name)]
    if any(not match.startswith(name + "=") for match in matches):
        raise ValueError(f"invalid NW12A child receipt field {name}")
    return tuple(value[len(name)+1:] for value in matches)


def _require_marker(stdout: str, name: str, expected: str) -> str:
    if _markers(stdout, name) != (expected,):
        raise ValueError(f"missing, conflicting or wrong NW12A marker {name}")
    return expected


def _read_stdout(result: subprocess.CompletedProcess) -> tuple[str, str]:
    if any(type(s) is not str or len(s.encode("utf-8")) > _MAX_OUTPUT for s in (result.stdout, result.stderr)):
        raise ValueError("NW12A native output is not bounded UTF-8 evidence")
    if result.returncode != 0:
        raise ValueError(f"NW12A required hosted process failed with exit {result.returncode}")
    return result.stdout, result.stderr


def warp_authority(probe: Path, expected_digest: str, run, budget: float) -> dict:
    if type(expected_digest) is not str or not _SHA256.fullmatch(expected_digest):
        raise ValueError("missing exact NW12A WARP probe identity")
    if producer._sha_file(probe) != expected_digest:
        raise ValueError("NW12A WARP probe differs from authenticated producer bytes")
    result = run([str(probe)], timeout=min(20, budget), env=scoped_environment(os.environ))
    stdout, stderr = _read_stdout(result)
    if stderr or producer._sha_file(probe) != expected_digest:
        raise ValueError("NW12A WARP probe emitted an error or changed during execution")
    value = producer._strict_json(stdout.encode("utf-8"))
    required = {"v": 1, "method": "EnumWarpAdapter", "software": True, "feature_level": "12_0",
                "adapter_luid": _luid(value.get("adapter_luid"))}
    if json.dumps(value, sort_keys=True) != json.dumps(required, sort_keys=True):
        raise ValueError("NW12A probe did not attest real DXGI software WARP on this runner")
    return {**required, "executable_sha256": expected_digest,
            "stdout_sha256": hashlib.sha256(stdout.encode()).hexdigest()}


def scoped_environment(base, *, lid: str | None = None) -> dict[str, str]:
    # No Actions credentials, input variables, NODEWERK selectors or legacy
    # graphics switches cross into player/probe processes. Preserve only OS
    # necessities and the distinct existing diagnostic debug CRT PATH.
    allowed = {"SYSTEMROOT", "WINDIR", "SYSTEMDRIVE", "PATH", "TEMP", "TMP",
               "USERPROFILE", "APPDATA", "LOCALAPPDATA", "PROGRAMFILES", "PROGRAMFILES(X86)", "PROGRAMDATA"}
    env = {str(k): str(v) for k, v in base.items() if k.upper() in allowed}
    if lid is not None:
        env["NODEWERK_ADAPTER_LUID"] = _luid(lid)
    return env


def _expectations(root: Path, receipt: dict) -> dict:
    """Same exact transferred PEs and role/tick matrix, not labels chosen by a native receipt."""
    release, diagnostic = root / "release", root / "diagnostic"
    expected = {}
    for cue in audio_demo.cue_frames(audio_demo.load_story()):
        for phase, dt, rgba in (("before", -audio_demo.FRAME_TICKS, "00000000"),
                                ("at", 0, "3f800000")):
            name = f"release:{cue['id']}:{phase}"
            if name in expected:
                raise ValueError("duplicate authored NW12A cue role")
            expected[name] = (
                release / "neon-breach.exe", receipt["members"]["release"]["neon-breach.exe"],
                cue["tick"] + dt, f"{rgba},00000000,00000000,3f800000", None,
            )
    for name, (_, tick) in audio_demo.CHAPTERS.items():
        relative = f"chapters/{name}.exe"
        expected[f"chapter:{name}"] = (
            release / relative, receipt["members"]["release"][relative],
            tick, None, tick // 400 if name != "orbit-atlas" else None,
        )
    expected["diagnostic"] = (
        diagnostic / capture.CAPTURE_EXE, receipt["members"]["diagnostic"][capture.CAPTURE_EXE],
        0, None, None,
    )
    return expected


class ObservedChildren:
    def __init__(self, *, expected: dict, warp: dict, run, deadline: float):
        self.expected = expected
        self.adapter = _luid(warp["adapter_luid"])
        self.run = run
        self.deadline = deadline
        self.results = {}

    def __call__(self, role: str, args: list[str], *, timeout: int, tick: int, environment=None):
        if role not in self.expected or role in self.results:
            raise ValueError("unexpected or repeated required NW12A process role")
        allowed_pe, sha, expected_tick, pixel, history = self.expected[role]
        exe = Path(args[0])
        if exe != allowed_pe or exe.resolve() != exe or tick != expected_tick or producer._sha_file(exe) != sha:
            raise ValueError("NW12A invocation differs from its admitted PE or prepared exact tick")
        remaining = self.deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError("required NW12A runtime aggregate deadline expired")
        process = self.run(args, timeout=min(timeout, remaining),
                           env=scoped_environment(environment if environment is not None else os.environ,
                                                  lid=self.adapter))
        stdout, stderr = _read_stdout(process)
        actual = selected_luid(stderr, self.adapter)
        if producer._sha_file(exe) != sha:
            raise ValueError("NW12A required PE changed while running")
        if time.monotonic() > self.deadline:
            raise TimeoutError("required NW12A runtime aggregate deadline expired")
        fields = {"manifest": _require_marker(stdout, "NW05_LINK_MANIFEST_VERIFIED", "1")}
        if role == "diagnostic":
            shots = _markers(stdout, "NW07_CAPTURE_TICK")
            if shots != tuple(str(value) for value in capture.CAPTURE_TICKS):
                raise ValueError("wrong, missing, duplicate or unordered NW12A Windows capture ticks")
            fields["capture_ticks"] = list(capture.CAPTURE_TICKS)
        else:
            fields["tick"] = int(_require_marker(stdout, "NW05_EXPLICIT_TICK", str(tick)))
            image_hash = _markers(stdout, "NW05_IMAGE_FNV64")
            if len(image_hash) != 1 or not re.fullmatch(r"[0-9a-f]{16}", image_hash[0]):
                raise ValueError("missing or ambiguous exact NW12A fixed-tick image hash")
            fields["image_fnv64"] = image_hash[0]
            if pixel is not None:
                fields["first_pixel"] = _require_marker(stdout, "NW05_FIRST_PIXEL", pixel)
            if history is not None:
                fields["history_tick"] = int(_require_marker(stdout, "NW05_HISTORY_SIMULATION_TICK", str(history)))
        self.results[role] = {
            "pe_sha256": sha, "requested_luid": self.adapter, "selected_luid": actual, "exit": 0,
            "stdout_sha256": hashlib.sha256(stdout.encode()).hexdigest(),
            "stderr_sha256": hashlib.sha256(stderr.encode()).hexdigest(), **fields,
        }
        return process

    def complete(self) -> dict:
        if set(self.results) != set(self.expected):
            raise ValueError("incomplete exact NW12A hosted child evidence")
        return self.results


def _run(args, *, timeout: float, env: dict):
    # Existing immutable source/payload checks bound what is executed. Do not
    # run an archive member directly or follow arbitrary commands from JSON.
    # Buffer bounded evidence in anonymous files rather than unbounded pipes.
    if timeout <= 0:
        raise TimeoutError("no remaining NW12A hosted process budget")
    deadline = time.monotonic() + timeout
    with TemporaryFile() as stdout, TemporaryFile() as stderr:
        with subprocess.Popen(args, env=env, stdin=subprocess.DEVNULL, stdout=stdout, stderr=stderr) as child:
            while True:
                if max(os.fstat(f.fileno()).st_size for f in (stdout, stderr)) > _MAX_OUTPUT:
                    if child.poll() is None:
                        child.kill()
                    raise ValueError("NW12A hosted process exceeded its evidence byte limit")
                now = time.monotonic()
                if now >= deadline:
                    if child.poll() is None:
                        child.kill()
                    raise TimeoutError("NW12A hosted process exceeded its deadline")
                code = child.poll()
                if code is not None:
                    break
                time.sleep(min(0.05, deadline - now))
        def decode(file):
            file.seek(0)
            content = file.read(_MAX_OUTPUT + 1)
            if len(content) > _MAX_OUTPUT:
                raise ValueError("NW12A hosted process exceeded its evidence byte limit")
            return content.decode("utf-8").replace("\r\n", "\n").replace("\r", "\n")
        return subprocess.CompletedProcess(args, code, decode(stdout), decode(stderr))


def perform(root: Path, output: Path, *, context: dict, transfer: dict, generated: dict,
            budget: int, run=_run) -> dict:
    if os.path.lexists(output) or output.resolve() != output or output.is_relative_to(root) or root.is_relative_to(output):
        raise ValueError("NW12A runtime evidence output must be fresh and disjoint")
    if type(budget) is not int or not 1 <= budget <= 900:
        raise ValueError("missing reviewed exact hosted runtime deadline")
    if context != transfer.get("context") or transfer.get("runtime_executed") is not False:
        raise ValueError("NW12A runtime requires current independently admitted generated evidence")
    start = time.monotonic()
    evidence = root / "nw12a"
    warp = warp_authority(evidence / producer._PROBE_NAME,
                          transfer["warp_probe"]["executable_sha256"], run, budget)
    observed = ObservedChildren(expected=_expectations(evidence, transfer), warp=warp, run=run,
                                deadline=start + budget)
    output.mkdir()
    audio_demo.smoke_bundle(evidence / "release", invoke=observed)
    preview = output / "preview"
    capture.capture_bundle(evidence / "diagnostic", evidence / "release" / "neon-breach.exe", preview,
                           invoke=observed)
    result = observed.complete()
    report = producer._strict_json((preview / "capture-report.json").read_bytes())
    if report.get("status") != "passed" or [item.get("tick") for item in report.get("frames", [])] != list(
        capture.CAPTURE_TICKS
    ):
        raise ValueError("NW12A same-package preview has no complete old shot oracle")
    members = tuple(f"frame-{tick:07d}.png" for tick in capture.CAPTURE_TICKS) + (
        "contact-sheet.png", "capture.log", "capture-report.json",
    )
    preview_hashes = producer._inventory(preview, members)
    for frame in report["frames"]:
        if frame["png_sha256"] != preview_hashes[frame["png"]]:
            raise ValueError("NW12A preview bytes differ from actual capture receipt")
    if time.monotonic() > start + budget:
        raise TimeoutError("required NW12A runtime aggregate deadline expired before receipt")
    receipt = {"role": KIND, "context": context, "generated": generated, "warp": warp,
               "release_identity": transfer["release_identity"], "observations": result,
               "preview_members": preview_hashes, "preview_frames": report["frames"],
               "runtime_elapsed_ms": int((time.monotonic() - start) * 1000),
               "runtime_budget_seconds": budget, "physical_execution": False}
    (output / "runtime-proof.json").write_text(json.dumps(receipt, sort_keys=True, indent=2) + "\n",
                                               encoding="utf-8")
    return receipt


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--transfer", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    opts = parser.parse_args()
    from product_plan import check
    plan = json.loads(os.environ["PLAN"])
    check(plan)
    role = plan.get("nw12a_side_proof")
    if not isinstance(role, dict) or role.get("role") != KIND or role.get("required") is not True:
        raise ValueError("missing exact scoped NW12A runtime plan")
    budget = exact_hosted_budget(plan, "runtime")
    if os.name != "nt":
        raise RuntimeError("real NW12A WARP evidence requires the admitted hosted Windows runner")
    run, attempt = os.environ["GITHUB_RUN_ID"], os.environ["GITHUB_RUN_ATTEMPT"]
    transfer_id, inventory = os.environ["NW12A_GENERATED_ARTIFACT_ID"], os.environ["NW12A_GENERATED_DIGEST"]
    if not all(producer._positive.fullmatch(v) for v in (run, attempt, transfer_id)) or not _SHA256.fullmatch(inventory):
        raise ValueError("invalid authenticated NW12A run/attempt/producer artifact identity")
    context = {"revision": plan["revision"], "tree": plan["tree"], "base": plan["base"],
               "head": role["head"], "plan": plan["id"], "run": int(run), "attempt": int(attempt),
               "producer": "windows-native-proofs"}
    runner_temp = Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
    transfer, output = opts.transfer.absolute(), opts.output.absolute()
    if any(not p.is_relative_to(runner_temp) for p in (transfer, output)):
        raise ValueError("NW12A runtime work must be private under the current runner temp")
    admitted = producer.accept_runtime_transfer(
        transfer, context, probe_source_sha=producer.tracked_probe_source(plan["revision"]))
    job = producer._windows_job()
    assert job  # Keep the OS handle open for all probe/player descendants.
    perform(transfer, output, context=context, transfer=admitted,
            generated={"id": int(transfer_id), "inventory_sha256": inventory}, budget=budget)


if __name__ == "__main__":
    main()
