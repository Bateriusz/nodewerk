"""Produce NW12A's exact generated transfer inputs; do not launch or publish them."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import struct
import subprocess
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import audio_demo
import audio_demo_capture
if __package__:
    from .nw12a_producer_plan import KIND, exact_producer_budget
else:
    from nw12a_producer_plan import KIND, exact_producer_budget

ROOT = Path(__file__).resolve().parents[2]
_PRODUCT = ("neon-breach.exe", "README.txt", "PLAY-NEON-BREACH.cmd", "CUE-TABLE.json",
            "SHA256SUMS.txt", *(f"chapters/{name}.exe" for name in audio_demo.CHAPTERS))
_DIAGNOSTIC = (audio_demo_capture.CAPTURE_EXE, audio_demo_capture.BUILD_REPORT)
_PROBE_NAME = "nw12a-warp-probe.exe"
_PROBE_SOURCE = "tools/ci/nw12a_warp_probe.cpp"
_MAX_MEMBER = 70 * 1024 * 1024
_MAX_TRANSFER = 350 * 1024 * 1024
_sha = re.compile(r"[0-9a-f]{64}")
_positive = re.compile(r"[1-9][0-9]{0,15}")


def _windows_job():
    """Limit the provider's descendants to the lifetime of this process."""
    import ctypes
    from ctypes import wintypes

    class Basic(ctypes.Structure):
        _fields_ = [
            ("ProcessUserTime", ctypes.c_longlong), ("JobUserTime", ctypes.c_longlong),
            ("LimitFlags", wintypes.DWORD), ("MinWorkingSet", ctypes.c_size_t),
            ("MaxWorkingSet", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
            ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD), ("Scheduling", wintypes.DWORD),
        ]

    class Counters(ctypes.Structure):
        _fields_ = [(name, ctypes.c_ulonglong) for name in
                    ("ReadOps", "WriteOps", "OtherOps", "ReadBytes", "WriteBytes", "OtherBytes")]

    class Limits(ctypes.Structure):
        _fields_ = [("Basic", Basic), ("Io", Counters)] + [
            (name, ctypes.c_size_t) for name in ("ProcessMemory", "JobMemory", "PeakProcess", "PeakJob")
        ]

    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateJobObjectW.argtypes = (ctypes.c_void_p, wintypes.LPCWSTR)
    k32.CreateJobObjectW.restype = wintypes.HANDLE
    k32.SetInformationJobObject.argtypes = (wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD)
    k32.SetInformationJobObject.restype = wintypes.BOOL
    k32.GetCurrentProcess.restype = wintypes.HANDLE
    k32.AssignProcessToJobObject.argtypes = (wintypes.HANDLE, wintypes.HANDLE)
    k32.AssignProcessToJobObject.restype = wintypes.BOOL
    k32.CloseHandle.argtypes = (wintypes.HANDLE,)
    k32.CloseHandle.restype = wintypes.BOOL
    job = k32.CreateJobObjectW(None, None)
    if not job:
        raise ctypes.WinError(ctypes.get_last_error())
    limits = Limits()
    limits.Basic.LimitFlags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    if not k32.SetInformationJobObject(job, 9, ctypes.byref(limits), ctypes.sizeof(limits)) or not (
        k32.AssignProcessToJobObject(job, k32.GetCurrentProcess())
    ):
        error = ctypes.get_last_error()
        k32.CloseHandle(job)
        raise ctypes.WinError(error)
    # This plain handle is intentionally retained until process exit. Its
    # final OS close terminates descendants on timeout/failure/ordinary exit.
    return job


def _plain(path: Path, *, directory: bool = False) -> os.stat_result:
    attrs = path.lstat()
    correct_kind = stat.S_ISDIR(attrs.st_mode) if directory else stat.S_ISREG(attrs.st_mode)
    if not correct_kind or getattr(attrs, "st_file_attributes", 0) & 0x400:
        raise ValueError(f"NW12A transfer object is not a plain file or directory: {path.name}")
    return attrs


def _sha_file(path: Path) -> str:
    attrs = _plain(path)
    if attrs.st_size > _MAX_MEMBER:
        raise ValueError(f"NW12A transfer member exceeds the byte bound: {path.name}")
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _inventory(root: Path, allowed: tuple[str, ...]) -> dict[str, str]:
    _plain(root, directory=True)
    values = {}
    total = 0
    expected_dirs = {".", *(Path(p).parent.as_posix() for p in allowed)}
    stack = [root]
    while stack:
        parent = stack.pop()
        for path in parent.iterdir():
            rel = path.relative_to(root).as_posix()
            if rel in expected_dirs:
                _plain(path, directory=True)
                stack.append(path)
                continue
            if rel not in allowed or rel in values:
                raise ValueError(f"unexpected NW12A transfer member: {rel}")
            total += _plain(path).st_size
            if total > _MAX_TRANSFER:
                raise ValueError("NW12A transfer exceeds the aggregate byte bound")
            values[rel] = _sha_file(path)
    if set(values) != set(allowed):
        raise ValueError("missing required NW12A transfer members")
    return values


def _strict_json(raw: bytes) -> dict:
    if len(raw) > 1024 * 1024:
        raise ValueError("NW12A transfer receipt is oversized")

    def mapping(rows):
        value = {}
        for key, item in rows:
            if key in value:
                raise ValueError("duplicate NW12A receipt key")
            value[key] = item
        return value

    value = json.loads(raw, object_pairs_hook=mapping)
    if type(value) is not dict:
        raise ValueError("NW12A transfer receipt must be an object")
    return value


def _witness(release: Path, diagnostic: Path, verify_identity=None) -> tuple[dict, dict]:
    current = {"release": _inventory(release, _PRODUCT), "diagnostic": _inventory(diagnostic, _DIAGNOSTIC)}
    verify = verify_identity or audio_demo_capture.embedded_identity
    release_package, release_manifest, release_identity = verify((release / "neon-breach.exe").read_bytes())
    capture_package, capture_manifest, capture_identity = verify(
        (diagnostic / audio_demo_capture.CAPTURE_EXE).read_bytes())
    report = _strict_json((diagnostic / audio_demo_capture.BUILD_REPORT).read_bytes())
    if ((release_package, release_manifest, release_identity)
            != (capture_package, capture_manifest, capture_identity)
            or report.get("exact_release_payload") != release_identity
            or report.get("release_executable_sha256") != current["release"]["neon-breach.exe"]
            or report.get("diagnostic_executable_sha256")
            != current["diagnostic"][audio_demo_capture.CAPTURE_EXE]
            or report.get("ticks") != list(audio_demo_capture.CAPTURE_TICKS)):
        raise ValueError("NW12A diagnostic is not bound to the exact staged release")
    for chapter in audio_demo.CHAPTERS:
        # Chapters need not carry the full-story audio. Independently validate
        # their actual footer and decoded ordinary package before transfer.
        member = release / "chapters" / f"{chapter}.exe"
        package_bytes, manifest = audio_demo.export.extract_embedded_package(member.read_bytes())
        audio_demo.nwp.decode_package(package_bytes, allow_dev=False)
        if not isinstance(json.loads(manifest), dict):
            raise ValueError("invalid NW12A chapter manifest")
    return current, release_identity


def tracked_probe_source(revision: str) -> str:
    if type(revision) is not str or not re.fullmatch(r"[0-9a-f]{40}", revision):
        raise ValueError("invalid revision for NW12A probe authority")
    raw = subprocess.check_output(
        ("git", "--no-replace-objects", "show", f"{revision}:{_PROBE_SOURCE}"),
        stderr=subprocess.PIPE, timeout=5,
    )
    if raw != (ROOT / _PROBE_SOURCE).read_bytes():
        raise ValueError("NW12A probe source changed outside the exact tested tree")
    return hashlib.sha256(raw).hexdigest()


def _probe_entry(path: Path, source_sha: str) -> dict:
    if not _sha.fullmatch(source_sha):
        raise ValueError("invalid NW12A WARP probe source identity")
    attrs = _plain(path)
    if not 128 <= attrs.st_size <= 4 * 1024 * 1024:
        raise ValueError("invalid NW12A WARP probe PE size")
    raw = path.read_bytes()
    offset = struct.unpack_from("<I", raw, 0x3c)[0]
    if (raw[:2] != b"MZ" or not 64 <= offset <= len(raw) - 26
            or raw[offset:offset+6] != b"PE\0\0\x64\x86"
            or raw[offset+24:offset+26] != b"\x0b\x02"):
        raise ValueError("NW12A requires a real PE32+ x64 probe")
    return {"source_sha256": source_sha, "executable_sha256": hashlib.sha256(raw).hexdigest()}


def accept_runtime_transfer(transfer_root: Path, context: dict, *, probe_source_sha: str,
                            verify_identity=None) -> dict:
    """Reopen only source-bound generated inputs; this is not WARP or delivery evidence."""
    _plain(transfer_root, directory=True)
    if transfer_root.resolve() != transfer_root:
        raise ValueError("NW12A runtime transfer root is aliased")
    dest = transfer_root / "nw12a"
    _plain(dest, directory=True)
    if {member.name for member in dest.iterdir()} != {"release", "diagnostic", "producer.json", _PROBE_NAME}:
        raise ValueError("incorrect NW12A runtime transfer member roles")
    receipt_path = dest / "producer.json"
    attrs = _plain(receipt_path)
    if attrs.st_size > 1024 * 1024:
        raise ValueError("NW12A transfer receipt is oversized")
    receipt = _strict_json(receipt_path.read_bytes())
    current, release_identity = _witness(dest / "release", dest / "diagnostic", verify_identity)
    expected = {"role": KIND, "context": context, "members": current,
                "release_identity": release_identity, "runtime_executed": False,
                "warp_probe": _probe_entry(dest / _PROBE_NAME, probe_source_sha)}
    if json.dumps(receipt, sort_keys=True) != json.dumps(expected, sort_keys=True):
        raise ValueError("NW12A sealed receipt disagrees with exact runtime inputs or run context")
    return receipt


def stage_transfer(
    release: Path, diagnostic: Path, transfer_root: Path, context: dict, *,
    probe: Path, probe_source_sha: str, verify_identity=None,
) -> Path:
    """Stage exact closed members and their data-only producer receipt before generated seal."""
    _plain(transfer_root, directory=True)
    if transfer_root.resolve() != transfer_root:
        raise ValueError("NW12A transfer root is aliased")
    dest = transfer_root / "nw12a"
    if os.path.lexists(dest) or any(root.is_relative_to(dest) or dest.is_relative_to(root)
                                  for root in (release.resolve(), diagnostic.resolve())):
        raise ValueError("NW12A transfer destination must be fresh and disjoint")
    current, release_identity = _witness(release, diagnostic, verify_identity)
    probe_identity = _probe_entry(probe, probe_source_sha)
    dest.mkdir()
    try:
        with probe.open("rb") as stream, (dest / _PROBE_NAME).open("xb") as target:
            shutil.copyfileobj(stream, target)
        if _probe_entry(dest / _PROBE_NAME, probe_source_sha) != probe_identity:
            raise ValueError("NW12A WARP probe changed during transfer")
        for role, src, files in (("release", release, _PRODUCT), ("diagnostic", diagnostic, _DIAGNOSTIC)):
            for name in files:
                output = dest / role / name
                output.parent.mkdir(parents=True, exist_ok=True)
                with (src / name).open("rb") as fh, output.open("xb") as target:
                    shutil.copyfileobj(fh, target)
            if _inventory(dest / role, files) != current[role]:
                raise ValueError("NW12A transfer changed while sealing")
        (dest / "producer.json").write_text(json.dumps({
            "role": KIND, "context": context, "members": current,
            "release_identity": release_identity, "runtime_executed": False,
            "warp_probe": probe_identity,
        }, sort_keys=True, indent=2) + "\n", encoding="utf-8")
    except BaseException:
        shutil.rmtree(dest)
        raise
    return dest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest="command", required=True)
    build = modes.add_parser("produce")
    for name in ("template", "dxc", "transfer", "scratch"):
        build.add_argument(f"--{name}", type=Path, required=True)
    runtime = modes.add_parser("verify-runtime-input")
    runtime.add_argument("--transfer", type=Path, required=True)
    args = parser.parse_args()
    from product_plan import check
    plan = json.loads(os.environ["PLAN"])
    check(plan)
    role = plan.get("nw12a_side_proof")
    if not isinstance(role, dict) or role.get("role") != KIND or role.get("required") is not True:
        raise ValueError("no exact authenticated NW12A producer admission")
    for value in (os.environ["GITHUB_RUN_ID"], os.environ["GITHUB_RUN_ATTEMPT"]):
        if not _positive.fullmatch(value):
            raise ValueError("invalid NW12A run/attempt")
    if not _sha.fullmatch(plan.get("id", "")):
        raise ValueError("invalid NW12A exact plan identity")
    context = {
        "revision": plan["revision"], "tree": plan["tree"], "base": plan["base"],
        "head": role["head"], "plan": plan["id"], "run": int(os.environ["GITHUB_RUN_ID"]),
        "attempt": int(os.environ["GITHUB_RUN_ATTEMPT"]), "producer": "windows-native-proofs",
    }
    runner_temp = Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
    transfer = args.transfer.absolute()
    if not transfer.is_relative_to(runner_temp) or transfer.resolve() != transfer:
        raise ValueError("NW12A transfer must be inside the actual runner temp")
    if args.command == "verify-runtime-input":
        accept_runtime_transfer(transfer, context, probe_source_sha=tracked_probe_source(plan["revision"]))
        print("NW12A generated producer inputs admitted as data only; no runtime qualification")
        return
    budget = exact_producer_budget(plan)
    if os.name != "nt":
        raise RuntimeError("NW12A exact producer requires the approved pinned Windows runner")
    scratch = args.scratch.absolute()
    if (scratch.resolve() != scratch or transfer.resolve() != transfer or scratch == transfer
            or not scratch.is_relative_to(runner_temp) or not transfer.is_relative_to(runner_temp)):
        raise ValueError("NW12A outputs must be distinct and inside the approved runner temp")
    job = _windows_job()
    assert job  # Keep the OS handle open until process exit.
    scratch.mkdir(mode=0o700)
    deadline = time.monotonic() + budget

    def execute(args):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError("NW12A producer aggregate budget exhausted")
        subprocess.run(args, cwd=ROOT, timeout=remaining, check=True)

    release, cap = scratch / "release", scratch / "diagnostic"
    stock, dxc = args.template.resolve(strict=True), args.dxc.resolve(strict=True)
    if not stock.is_relative_to(runner_temp) or stock.is_relative_to(scratch):
        raise ValueError("NW12A exact provider requires the current immutable generated template")
    probe_source_sha = tracked_probe_source(plan["revision"])
    setup = audio_demo.export._template_build_configuration(stock)
    probe_root = scratch / "warp-probe"
    probe_root.mkdir()
    obj, probe = probe_root / "warp.obj", probe_root / _PROBE_NAME
    execute([setup["CMAKE_CXX_COMPILER"], "/nologo", "/c", "/std:c++20", "/O2", "/MT", "/W4", "/WX",
             f"/Fo{obj}", str(ROOT / _PROBE_SOURCE)])
    execute([setup["CMAKE_LINKER"], "/nologo", "/machine:x64", "/subsystem:console", "/incremental:no",
             f"/out:{probe}", str(obj), "dxgi.lib", "d3d12.lib"])
    if tracked_probe_source(plan["revision"]) != probe_source_sha:
        raise ValueError("NW12A WARP probe source moved during build")
    # Keep four release roots, the dev template and dev specialized link distinct.
    execute([sys.executable, "tools/audio_demo.py", "build", "--build-only",
             "--player-template", str(stock), "--dxc", str(dxc), "--output", str(release),
             "--specialized-root", str(scratch / "shipping-roots")])
    dev = scratch / "capture-template"
    execute(["cmake", "--preset", "nw07-diagnostics", "-DNW_ENFORCE_PINNED_TOOLCHAIN=ON", "-B", str(dev)])
    execute(["cmake", "--build", str(dev), "--target", "nw_procedural_image_player", "--parallel", "2"])
    template = dev / "staging" / "procedural_image_player" / "nw_procedural_image_player.exe"
    execute([sys.executable, "tools/audio_demo_capture.py", "build", "--release", str(release / "neon-breach.exe"),
             "--player-template", str(template), "--output", str(cap), "--build-root", str(scratch / "capture-player"),
             "--controlled-ci"])
    stage_transfer(release, cap, transfer, context, probe=probe, probe_source_sha=probe_source_sha)
    if time.monotonic() > deadline:
        shutil.rmtree(transfer / "nw12a")
        raise TimeoutError("NW12A transfer staging exceeded its producer budget")
    shutil.rmtree(scratch)


if __name__ == "__main__":
    main()
