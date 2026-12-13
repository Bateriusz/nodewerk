"""Run the approved thirty 64x48 captures on the existing Windows worker.

This command uses the existing Studio PackagePlayer presented-output reader:
the NW-04 fixture has hashes but no raw file capture. It builds no new native
API, queues one render at a time, and never retries a failed or missing frame.
The seven explicitly diagnostic packages are separate from the nine unchanged
source frames. Six ordinary lighting fixtures follow those unchanged controls.
This is native raster semantics evidence, not FHD release or original-demo
visual-equivalence evidence.
"""
from __future__ import annotations

import argparse
from contextlib import nullcontext
import hashlib
import json
import math
import os
from pathlib import Path
import queue
import re
import shutil
import struct
import subprocess
import sys
import threading
import time
import native_wait_observation as wait_observation

ROOT = Path(__file__).resolve().parents[2]
WIDTH, HEIGHT = 64, 48
FRAME_BYTES = WIDTH * HEIGHT * 16
TICKS = (0, 23088, 30000, 40000, 60000, 100000, 140000, 150882, 174541)
BLACK_TICKS = frozenset((0, 23088, 150882, 174541))
NATIVE_SECONDS = 360
OFFLINE_FRAME_WAIT_MS = NATIVE_SECONDS * 1000
COMMAND_SECONDS = 1500
CLEANUP_SECONDS = 20
_command_deadline = math.inf
ADAPTER_KEYS = ("adapter_vendor_id", "adapter_device_id", "adapter_subsystem_id",
                "adapter_luid_low", "adapter_luid_high", "adapter_is_software",
                "driver_version", "windows_build_number")


def need(condition, reason):
    if not condition:
        raise ValueError(reason)


def digest(path):
    path = Path(path)
    need(path.is_file() and not path.is_symlink(), "missing ordinary file: " + str(path))
    return hashlib.sha256(path.read_bytes()).hexdigest()


def observation_roles():
    import bunt_raster_witness as witness
    return {"source": TICKS, **{name: (witness.TICK,) for name in witness.NAMES}}


def save(path, value):
    Path(path).write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def phase(receipt, name):
    now = time.monotonic()
    previous = receipt.pop("_phase_started", now)
    receipt.setdefault("phase_seconds", {})[receipt["phase"]] = round(now - previous, 6)
    receipt["phase"], receipt["_phase_started"] = name, now


def remaining(limit):
    seconds = min(limit, _command_deadline - time.monotonic())
    need(seconds > 0, "full native command work budget exhausted; cleanup reserve retained")
    return seconds


def command(args, *, cwd, log, timeout=360, env=None):
    """Keep the actual command and both output streams, including failures."""
    with Path(log).open("w", encoding="utf-8") as out:
        out.write(json.dumps([str(a) for a in args]) + "\n")
        out.flush()
        result = subprocess.run([str(a) for a in args], cwd=cwd, stdout=out,
                                stderr=subprocess.STDOUT, timeout=remaining(timeout), check=False, env=env)
    need(result.returncode == 0, f"command failed ({result.returncode}); see {Path(log).name}")


def git(repo, *args):
    result = subprocess.run(["git", "-C", str(repo), *args], capture_output=True,
                            text=True, timeout=remaining(20), check=True)
    return result.stdout.strip()


def toolchain(repo, bootstrap_path, dxc, revision, *, probe=None):
    """Bind real executable paths/hashes to the existing bootstrap receipt."""
    data = json.loads(bootstrap_path.read_text(encoding="utf-8-sig"))
    need(data.get("schema_version") == "1" and data.get("source_commit") == revision,
         "bootstrap provenance is not for the exact checked-out revision")
    names = {"CMake": "cmake.exe", "Ninja": "ninja.exe", "DXC": "dxc.exe",
             "LLVM clang-cl/lld-link": "clang-cl.exe"}
    files = {}
    for label, name in names.items():
        measured = shutil.which(name)
        declared = data.get("tools", {}).get(label, {}).get("executable")
        need(measured and declared and Path(measured).resolve() == Path(declared).resolve(),
             "active tool differs from bootstrap: " + name)
        path = Path(measured).resolve()
        files[name] = {"path": str(path), "sha256": digest(path)}
    need(dxc.resolve() == Path(files["dxc.exe"]["path"]), "DXC argument differs from bootstrapped DXC")
    linker = Path(data["tools"]["LLVM clang-cl/lld-link"]["linker_executable"]).resolve()
    need(shutil.which("lld-link.exe") and linker == Path(shutil.which("lld-link.exe")).resolve(),
         "active linker differs from bootstrap")
    files["lld-link.exe"] = {"path": str(linker), "sha256": digest(linker)}
    for name in ("dxcompiler.dll", "dxil.dll"):
        path = dxc.parent / name
        files[name] = {"path": str(path), "sha256": digest(path)}
    args = [str(dxc), "--version"]
    if probe is None:
        version = subprocess.run(args, capture_output=True, text=True, timeout=remaining(20), check=True)
    else:
        version = probe("dxc-version", args, cwd=repo, timeout=20)
        need(version.returncode == 0, "DXC version probe failed")
    banner = (version.stdout + "\n" + version.stderr).strip()
    identities = json.loads((repo / "tools/nw01/tool-version-identities.json").read_bytes())
    # The pinned distribution reports separate compiler and DXIL-validator
    # versions. The validator's 101.8 prefix is not a compiler release number.
    # Match the observed full banner exactly; do not strip digits or accept a
    # known compiler token alongside an unknown validator/version token.
    compiler_banner = identities["dxc"]["1.8.2407"]["reported_banner"]
    expected = compiler_banner + " (416fab6b5); dxil.dll: 1.8(101.8.2407.12)"
    need(banner == expected, "unqualified actual DXC banner: " + banner)
    sdk = data["visual_studio"]["windows_sdk_version"]
    need(os.environ.get("WindowsSDKVersion", "").rstrip("\\/") == sdk,
         "active Windows SDK differs from bootstrap")
    return {"bootstrap_sha256": digest(bootstrap_path), "files": files,
            "dxc_banner": banner, "windows_sdk_version": sdk,
            "identity_rules_sha256": digest(repo / "tools/nw01/tool-version-identities.json")}


def reader_build_command(build, build_slots):
    need(type(build_slots) is int and build_slots > 0, "invalid reader build CPU budget")
    return ["cmake", "--build", build, "--target", "nodewerk-studio-preview", "--parallel", str(build_slots)]


def build_reader(repo, runtime, output, identity, *, build_slots=2, run=None):
    """Reuse root-generated shaders; legacy qualification defaults to two slots."""
    run = run or command
    for name in ("compute_fixture_dxil.h", "display_fixture_dxil.h"):
        need((runtime / "shaders/generated" / name).is_file(), "existing runtime header missing: " + name)
    build = output.parent / (output.name + "-reader-build")
    need(not build.exists(), "reader build directory must be fresh")
    run(["cmake", "-S", repo / "src/studio", "-B", build, "-G", "Ninja",
             "-DCMAKE_BUILD_TYPE=Debug", "-DNW_BUILD_PROFILE=dev",
             "-DCMAKE_TOOLCHAIN_FILE=" + str(repo / "cmake/toolchains/clang-cl-x64.cmake"),
             "-DNW_STUDIO_ROOT=" + str(repo), "-DNW_STUDIO_RUNTIME_BUILD_DIR=" + str(runtime)],
            cwd=repo, log=output / "reader-configure.log", timeout=180)
    run(reader_build_command(build, build_slots),
            cwd=repo, log=output / "reader-build.log", timeout=180)
    compiler_files = list((build / "CMakeFiles").glob("*/CMakeCXXCompiler.cmake"))
    need(len(compiler_files) == 1, "ambiguous configured compiler metadata")
    compiler_text = compiler_files[0].read_text(encoding="utf-8")
    compilers = re.findall(r'^set\(CMAKE_CXX_COMPILER "([^";]+)"\)$', compiler_text, re.M)
    need(len(compilers) == 1 and Path(compilers[0]).resolve() ==
         Path(identity["files"]["clang-cl.exe"]["path"]).resolve(),
         "preview was not configured with the measured compiler")
    linkers = re.findall(r'^set\(CMAKE_(?:CXX_COMPILER_)?LINKER "([^";]+)"\)$', compiler_text, re.M)
    cache = build / "CMakeCache.txt"
    cache_text = cache.read_text(encoding="utf-8")
    ninja = re.findall(r"^CMAKE_MAKE_PROGRAM:FILEPATH=(.+)$", cache_text, re.M)
    need(len(ninja) == 1 and Path(ninja[0]).resolve() ==
         Path(identity["files"]["ninja.exe"]["path"]).resolve(), "preview used a different Ninja")
    linkers.extend(re.findall(r"^CMAKE_LINKER:FILEPATH=(.+)$", cache_text, re.M))
    need(linkers and all(Path(linker).resolve() == Path(identity["files"]["lld-link.exe"]["path"]).resolve()
                         for linker in linkers), "preview used a different or unidentified linker")
    shutil.copyfile(cache, output / "reader-CMakeCache.txt")
    shutil.copyfile(compiler_files[0], output / "reader-CMakeCXXCompiler.cmake")
    reader = build / "nodewerk-studio-preview.exe"
    digest(reader)
    return reader


def scan_capture(path, *, source_tick=None, extent=(WIDTH, HEIGHT), linear_rgb=False):
    # Common films expose linear float output before display clipping. Raster
    # witnesses retain their normalized [0,1] contract unless explicitly opted in.
    need(type(linear_rgb) is bool and (not linear_rgb or source_tick is None),
         "linear-film readback cannot select a normalized raster source control")
    raw = Path(path).read_bytes()
    need(len(raw) == extent[0] * extent[1] * 16, "incomplete RGBA32F capture")
    nonblack = 0
    maximum = 0.0
    for rgba in struct.iter_unpack("<4f", raw):
        need(all(math.isfinite(v) and v >= 0 for v in rgba) and rgba[3] == 1
             and (linear_rgb or all(v <= 1 for v in rgba[:3])),
             "nonfinite, out-of-range or nonopaque presented pixel")
        nonblack += any(v != 0 for v in rgba[:3])
        maximum = max(maximum, *rgba[:3])
    if source_tick is not None:
        need(source_tick in TICKS, "unapproved source capture tick")
        need(nonblack == 0 if source_tick in BLACK_TICKS else nonblack > 0,
             "source black/interior control differs at tick " + str(source_tick))
    return {"file": str(path), "sha256": hashlib.sha256(raw).hexdigest(),
            "bytes": len(raw), "pixels": extent[0] * extent[1], "nonblack_pixels": nonblack,
            "maximum_rgb": maximum}


def check_ready(event, package_sha):
    need(event.get("event") == "ready" and event.get("package_sha256") == package_sha and
         event.get("adapter_identity_queried") is True, "reader did not admit the exact package/adapter")
    need(all(k in event for k in ADAPTER_KEYS) and type(event["adapter_is_software"]) is bool and
         type(event["windows_build_number"]) is int and event["windows_build_number"] > 0,
         "missing observed Windows adapter identity")
    return {k: event[k] for k in ADAPTER_KEYS}


def check_rendered(event, tick):
    need(event == {"event": "rendered", "ok": True, "tick": tick,
                   "capture": True, "stats": True, "exit_code": 0},
         "native frame stopped: " + json.dumps(event, sort_keys=True))


def capture_session(reader, package, ticks, folder, receipt, deadline, *, source=False, validation=False,
                    extent=(WIDTH, HEIGHT), frame_budget=16, reload_after_first=None,
                    reload_expected_init_counts=None,
                    offline_frame_wait_ms=None, observe_native_failure=False, observation_role=None,
                    on_frame=None, warp_only=False, linear_rgb=False, record_stdout=False,
                    physical_snapshot=None, observe_retained_surfaces=False, on_init=None,
                    observation_argv=(), before_frame=None, capture_reader=None):
    """Do not enqueue another frame until the current result/capture is valid."""
    need(type(record_stdout) is bool, "invalid stdout transcript selection")
    need(type(warp_only) is bool and (not warp_only or validation), "WARP-only sessions require validation")
    need(type(linear_rgb) is bool and (not linear_rgb or not source),
         "linear-film readback cannot select a normalized raster source control")
    need(type(observe_retained_surfaces) is bool and
         (not observe_retained_surfaces or (warp_only and validation and reload_after_first is None
                                            and offline_frame_wait_ms is None and not source)),
         "surface INIT observation requires an ordinary validated WARP session")
    need((on_init is None) == (not observe_retained_surfaces), "surface INIT receiver required")
    need(type(observation_argv) is tuple and observation_argv in (
        (), ("--surface-order-observation",), ("--surface-depth-observation",)),
        "unknown explicit surface observation mode")
    need((not observation_argv and before_frame is None and capture_reader is None) or
         (bool(observation_argv) and observe_retained_surfaces and record_stdout and
          callable(before_frame) and callable(capture_reader)),
         "explicit surface observation requires INIT, command transcript and bounded frame receivers")
    need(offline_frame_wait_ms is None or
         (type(offline_frame_wait_ms) is int and 1 <= offline_frame_wait_ms <= 360000), "invalid offline frame wait")
    roles = observation_roles() if offline_frame_wait_ms is not None else {}
    need((offline_frame_wait_ms is None and observation_role is None) or
         (offline_frame_wait_ms is not None and observation_role in roles), "invalid Bunt observation role")
    need(reload_expected_init_counts is None or reload_after_first is not None,
         "invalid expected INIT counts without an edited reload")
    physical = physical_snapshot is not None
    options = {}
    if physical:
        from film_local_device import reader_identity
        need(not any((validation, warp_only, source, offline_frame_wait_ms, reload_after_first))
             and record_stdout and observe_native_failure and linear_rgb and len(ticks) == 1,
             "hardware session requires one ordinary linear capture with full custody")
        expected_adapter = reader_identity(physical_snapshot)
        options["env"] = {**os.environ,
                          "NODEWERK_ADAPTER_LUID": physical_snapshot["adapter"]["adapter_luid"]}
    folder.mkdir()
    package_sha, reader_sha = digest(package), digest(reader)
    final_package_sha = package_sha
    if reload_after_first is not None:
        edited_path, dispatch_count = reload_after_first
        need(len(ticks) == 2 and ticks[0] == ticks[1] and type(dispatch_count) is int and dispatch_count > 0,
             "invalid edited reload capture")
        # Existing callers require full replay. A scoped witness may instead
        # assert an exact executed/skipped split of this same complete bank.
        expected_init_counts = ((dispatch_count, 0) if reload_expected_init_counts is None
                                else reload_expected_init_counts)
        need(type(expected_init_counts) is tuple and len(expected_init_counts) == 2 and
             all(type(count) is int and count >= 0 for count in expected_init_counts) and
             sum(expected_init_counts) == dispatch_count, "invalid expected INIT counts")
        final_package_sha = digest(edited_path)
        need(final_package_sha != package_sha, "reload must change the package")
    stats_path = folder / "stats.json"
    commands_path = folder / "commands.jsonl"
    argv = [str(reader), "--package", str(package), "--session", "--allow-software-adapter",
            "--width", str(extent[0]), "--height", str(extent[1]), "--stats-json", str(stats_path),
            "--capture-dir", str(folder)]
    if physical:
        argv.remove("--allow-software-adapter")
    if validation:
        argv.append("--validation")
    if warp_only:
        argv.append("--software-adapter-only")
    if observe_native_failure:
        argv.append("--observe-native-failure")
    if observe_retained_surfaces:
        argv.append("--observe-retained-surfaces")
    argv.extend(observation_argv)
    if offline_frame_wait_ms is not None:
        argv.extend(("--offline-frame-wait-ms", str(offline_frame_wait_ms)))
    events, pending = [], queue.Queue()
    body = {"command": argv, "package_sha256": package_sha, "events": events, "captures": [],
            "d3d12_debug_layer_requested": validation, "return_code": None}
    if observe_retained_surfaces:
        body["reader_sha256"] = reader_sha
    receipt["sessions"].append(body)
    if offline_frame_wait_ms is not None:
        body["offline_frame_wait_ms"] = offline_frame_wait_ms
        body["native_wait_observation_requested"] = observe_native_failure
    outer_expired = False
    journal = None
    def expiry():
        nonlocal outer_expired
        if offline_frame_wait_ms is not None:
            outer_expired = True
            receipt["outer_deadline"] = wait_observation.outer_expiry_record(
                folder / "stderr.log", "small_native_phase", commands=commands_path, events=events,
                roles=roles, package_sha256=package_sha)
            raise wait_observation.OuterDeadlineExpired()
        raise ValueError("native capture time budget exhausted")
    phase_end = deadline

    def begin_phase(name, seconds):
        nonlocal phase_end
        if physical:
            now = time.monotonic()
            phase_end = min(deadline, now + seconds)
            body.setdefault("phase_starts", {})[name] = now
            print(f"START hardware session {name}", flush=True)

    def time_left():
        remaining = phase_end - time.monotonic()
        if remaining <= 0:
            expiry()
        return remaining
    time_left()
    if offline_frame_wait_ms is not None:
        journal = wait_observation.CommandJournal(commands_path, observation_role, package_sha, roles)
    transcript = (folder / "stdout.jsonl").open("xb", buffering=0) if record_stdout else nullcontext()
    with transcript as raw_stdout, (folder / "stderr.log").open("w", encoding="utf-8") as errors:
        begin_phase("load", 15)
        proc = subprocess.Popen(argv, cwd=reader.parent, **options, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                stderr=errors, text=not record_stdout, encoding=None if record_stdout else "utf-8")
        def pump():
            try:
                for line in proc.stdout:
                    if raw_stdout is not None:
                        need(raw_stdout.write(line) == len(line), "incomplete native stdout transcript write")
                    pending.put(line)
            except (OSError, ValueError) as error:
                pending.put(error)
            finally:
                pending.put(None)
        thread = threading.Thread(target=pump, daemon=True)
        thread.start()
        def event():
            try:
                line = pending.get(timeout=time_left())
            except queue.Empty:
                expiry()
            time_left()
            need(line is not None, "reader exited before the required event")
            if isinstance(line, Exception):
                raise ValueError("could not read or retain native stdout transcript") from line
            row = json.loads(line)
            need(type(row) is dict, "invalid reader event")
            events.append(row)
            return row
        def send(text):
            line = text + "\n"
            if physical or observation_argv or (observe_retained_surfaces and record_stdout):
                with commands_path.open("ab", buffering=0) as log:
                    log.write((json.dumps({"command": text, "at": time.monotonic()}) + "\n").encode())
            proc.stdin.write(line.encode("utf-8") if record_stdout else line)
            proc.stdin.flush()
        succeeded = False
        try:
            ready = event()
            if warp_only:
                from debris_retained_geometry import adapter_identity
                adapter = adapter_identity(ready, package_sha, "ready")
            else:
                adapter = check_ready(ready, package_sha)
            if physical:
                need(adapter == expected_adapter and
                     all(type(adapter[k]) is type(v) for k, v in expected_adapter.items()),
                     "reader differs from queried hardware before first submission")
                time_left()
                begin_phase("render", 24)
            previous = receipt.setdefault("adapter", adapter)
            need(previous == adapter, "adapter changed between diagnostic/source sessions: "
                 f"expected {previous!r}, observed {adapter!r}")
            if observe_retained_surfaces:
                time_left()
                send("surface-init")
                need(event() == {"event": "surface-init", "ok": True}, "surface INIT readback failed")
                body["surface_init"] = on_init(folder)
                time_left()
            for index, tick in enumerate(ticks):
                if index == 1 and reload_after_first is not None:
                    send("load " + str(edited_path.resolve()))
                    loaded = event()
                    need(loaded.get("event") == "reload" and loaded.get("ok") is True and
                         loaded.get("requires_device_recreation") is False and loaded.get("exit_code") == 0 and
                         loaded.get("package_sha256") == final_package_sha and loaded.get("reused_resources", 0) > 0 and
                         type(loaded.get("executed_init_dispatches")) is int and
                         type(loaded.get("skipped_init_dispatches")) is int and
                         (loaded["executed_init_dispatches"], loaded["skipped_init_dispatches"]) == expected_init_counts,
                         ("edited package did not replay the full bank in this reader: " if reload_expected_init_counts is None
                          else "edited package did not satisfy expected reload INIT counts: ") + json.dumps(loaded))
                    body["reload"] = loaded
                need(receipt["frames_submitted"] < frame_budget, "native frame budget exceeded")
                time_left()
                if before_frame is not None:
                    step = before_frame(index, tick, send, event)
                    need(type(step) is dict and len(json.dumps(step, allow_nan=False)) <= 65536,
                         "invalid surface observation step receipt")
                    body.setdefault("observation_steps", []).append(step)
                    time_left()
                if journal is not None:
                    journal.submit(tick, os.fstat(errors.fileno()).st_size)
                send(f"render {tick}")
                receipt["frames_submitted"] += 1
                check_rendered(event(), tick)
                if journal is not None:
                    journal.acknowledge(tick)
                if capture_reader is not None:
                    capture_path, measured = capture_reader(folder, index, tick)
                    need(isinstance(capture_path, Path) and capture_path.parent.resolve() == folder.resolve()
                         and capture_path.is_file() and not capture_path.is_symlink() and type(measured) is dict
                         and measured.get("file") == str(capture_path)
                         and type(measured.get("bytes")) is int
                         and measured["bytes"] == capture_path.stat().st_size
                         and 0 < measured["bytes"] <= extent[0]*extent[1]*16
                         and measured.get("sha256") == digest(capture_path)
                         and len(json.dumps(measured, allow_nan=False)) <= 65536,
                         "surface capture receiver escaped its bounded ordinary file")
                else:
                    capture_path = folder / f"tick_{tick}.rgba32f"
                    if index == 0 and reload_after_first is not None:
                        capture_path = capture_path.rename(folder / "before-edit.rgba32f")
                    measured = scan_capture(capture_path, source_tick=tick if source else None,
                                            extent=extent, linear_rgb=linear_rgb)
                body["captures"].append({"tick": tick, **measured})
                receipt["frames_captured"] += 1
                if on_frame is not None:
                    on_frame(tick, capture_path)
            if physical:
                time_left()
                begin_phase("retire", 10)
            if journal is not None:
                journal.quit("normal")
            send("quit")
            need(event() == {"event": "shutdown", "ok": True, "fence_retired": True,
                             "session_renders": len(ticks)}, "reader did not retire the final fence")
            need(proc.wait(timeout=min(10, time_left())) == 0, "reader shutdown failed")
            thread.join(timeout=min(1, time_left()))
            need(pending.get(timeout=min(1, time_left())) is None and pending.empty(), "unexpected extra reader event")
            stats = json.loads(stats_path.read_bytes())
            need(stats.get("package_sha256") == final_package_sha and stats.get("fence_retired") is True and
                 stats.get("session_renders") == len(ticks) and stats.get("frames_rendered") == len(ticks) and
                 (stats.get("width"), stats.get("height")) == extent and
                 stats.get("post_initialization_allocation_violation") is False and
                 all(stats.get(k) == adapter[k] for k in ADAPTER_KEYS), "inconsistent reader statistics")
            if offline_frame_wait_ms is not None:
                need(type(stats.get("offline_frame_wait_ms")) is int and
                     stats["offline_frame_wait_ms"] == offline_frame_wait_ms, "wrong effective offline frame wait")
            if physical:
                need(stats.get("adapter_identity_queried") is True
                     and all(type(stats[k]) is type(v) for k, v in expected_adapter.items()),
                     "unqueried or ill-typed hardware statistics")
                body["retired_at"] = time.monotonic()
            body["stats_sha256"] = digest(stats_path)
            need(digest(package) == package_sha and digest(reader) == reader_sha, "native input changed during capture")
            if reload_after_first is not None:
                need(digest(edited_path) == final_package_sha, "edited package changed during capture")
            time_left()
            succeeded = True
            return body
        finally:
            # Session and command deadlines exclude the same reserved cleanup.
            # Never grant each wait/join a fresh budget or replace an observed
            # frame failure with a secondary retirement/pipe failure.
            cleanup_deadline = min(time.monotonic() + CLEANUP_SECONDS,
                                   deadline + CLEANUP_SECONDS, _command_deadline + CLEANUP_SECONDS)
            def cleanup_left():
                return max(0., cleanup_deadline - time.monotonic())
            cleanup_error = None
            def cleanup_failed(operation, exc):
                nonlocal cleanup_error
                if cleanup_error is not None:
                    return
                cleanup_error = exc
                if cleanup_left() > 0:
                    name = re.sub(r"[^A-Za-z0-9_]", "_", type(exc).__name__)[:48]
                    record = f"\nNW_HOST_CLEANUP_FAILURE operation={operation} exception={name}\n".encode("ascii")
                    try:
                        # One bounded raw write: no buffered flush can fail
                        # again on context exit and replace the first error.
                        os.write(errors.fileno(), record)
                    except Exception:
                        pass
            try:
                save(folder / "events.json", events)
            except Exception as exc:
                cleanup_failed("events_save", exc)
            # Quit can retire pending work, but never requests another frame.
            operation = "quit_poll"
            quit_pipe_error = None
            quit_pipe_reaped = False
            try:
                if proc.poll() is None:
                    if journal is not None:
                        operation = "quit_journal"
                        journal.quit("cleanup")
                    if cleanup_left() > 0:
                        operation = "quit_send"
                        try:
                            send("quit")
                        except BrokenPipeError as exc:
                            # The reader can close its input and exit between
                            # poll and send. Only an actually reaped process
                            # makes that pipe race harmless; a live reader
                            # still requires failure reporting and termination.
                            quit_pipe_error = exc
                        operation = "quit_wait"
                        proc.wait(timeout=min(5 if physical else 10, cleanup_left()))
                        quit_pipe_reaped = quit_pipe_error is not None and proc.returncode is not None
            except Exception as exc:
                cleanup_failed("quit_send" if quit_pipe_error is not None else operation,
                               quit_pipe_error if quit_pipe_error is not None else exc)
            operation = "kill_poll"
            try:
                if proc.poll() is None:
                    operation = "kill"
                    proc.kill()
                    operation = "kill_wait"
                    proc.wait(timeout=min(10, cleanup_left()))
            except Exception as exc:
                cleanup_failed(operation, exc)
            body["return_code"] = proc.returncode
            # Do not flush a live reader's pipe after failed termination. A
            # live pump can hold stdout's buffered lock; leave that daemon's
            # stream alone instead of blocking while closing it on this thread.
            if proc.returncode is not None:
                try:
                    proc.stdin.close()
                except BrokenPipeError as exc:
                    # close may flush the same unsent quit bytes after wait
                    # confirmed the child exited; it cannot retire more work.
                    if not quit_pipe_reaped:
                        cleanup_failed("stdin_close", exc)
                except Exception as exc:
                    cleanup_failed("stdin_close", exc)
            operation = "pump_join"
            try:
                thread.join(timeout=min(1, cleanup_left()))
                operation = "pump_status"
                if not thread.is_alive():
                    operation = "stdout_close"
                    proc.stdout.close()
            except Exception as exc:
                cleanup_failed(operation, exc)
            if outer_expired:
                try:
                    receipt["outer_deadline"] = wait_observation.outer_expiry_record(
                        folder / "stderr.log", "small_native_phase", commands=commands_path, events=events,
                        roles=roles, package_sha256=package_sha)
                except Exception as exc:
                    cleanup_failed("outer_observation", exc)
            if succeeded and cleanup_error is not None:
                raise cleanup_error


def execute(args, receipt):
    repo, output = args.repo.resolve(), args.output.resolve()
    need(sys.platform == "win32", "actual Windows D3D12 execution is required; no portable substitute")
    need(repo == ROOT.resolve(), "runner must execute its checked-out source tree")
    revision = git(repo, "rev-parse", "HEAD")
    need(re.fullmatch(r"[0-9a-f]{40}", args.expected_revision) and revision == args.expected_revision,
         "expected revision differs from the checked-out source")
    receipt.update(revision=revision, tree=git(repo, "rev-parse", "HEAD^{tree}"))
    source_roots = ("CMakeLists.txt", "CMakePresets.json", "src/player", "src/package", "src/studio",
                    "src/graph", "fixtures/nw04_package_player", "tools", "schemas", "cmake", "shaders",
                    "samples/candytron-opening/bunt.nwgraph", "fixtures/nw06/raster-lighting",
                    "fixtures/nw06/raster-spatial")
    need(not git(repo, "diff", "--name-only", "HEAD", "--", *source_roots), "tracked native/source inputs changed")
    source_files = git(repo, "ls-files", "--", *source_roots).splitlines()
    closure = {p: digest(repo / p) for p in source_files}
    save(output / "source-files.json", closure)
    receipt["source_files_sha256"] = digest(output / "source-files.json")
    phase(receipt, "toolchain")
    identity = toolchain(repo, args.bootstrap_provenance.resolve(), args.dxc.resolve(), revision)
    save(output / "toolchain.json", identity)
    shutil.copyfile(args.bootstrap_provenance, output / "bootstrap-provenance.json")
    receipt["toolchain_sha256"] = digest(output / "toolchain.json")
    receipt["fixture"] = {"path": str(args.fixture.resolve()), "sha256": digest(args.fixture)}
    phase(receipt, "reader-build")
    reader = build_reader(repo, args.runtime_build.resolve(), output, identity)
    receipt["reader"] = {"path": str(reader), "sha256": digest(reader),
                         "observer": "PackagePlayer.readbackPresentedOutput", "width": WIDTH, "height": HEIGHT,
                         "d3d12_debug_layer_requested": True,
                         "d3d12_debug_layer_scope": "all thirty small source, diagnostic, ordinary lighting and spatial captures",
                         "runtime_headers": {name: digest(args.runtime_build.resolve() / "shaders/generated" / name)
                             for name in ("compute_fixture_dxil.h", "display_fixture_dxil.h")}}
    phase(receipt, "offline-packages")
    source = repo / "samples/candytron-opening/bunt.nwgraph"
    original = source.read_bytes()
    small = original
    for old, new in ((b"setting nw06_output_width 1920", b"setting nw06_output_width 64"),
                     (b"setting nw06_output_height 1080", b"setting nw06_output_height 48")):
        need(small.count(old) == 1, "source extent marker changed")
        small = small.replace(old, new, 1)
    source_copy = output / "bunt-64x48.nwgraph"
    source_copy.write_bytes(small)
    receipt["source"] = {"parent_sha256": digest(source), "file": source_copy.name,
                         "sha256": digest(source_copy), "changes": {"nw06_output_width": 64, "nw06_output_height": 48}}
    package = output / "bunt-64x48.nwp"
    command([sys.executable, repo / "tools/nodewerkc.py", "compile-package", source_copy, package,
             "--dxc", args.dxc.resolve(), "--report", output / "source-compile.json"],
            cwd=repo, log=output / "source-compile.log")
    diagnostics = output / "diagnostics"
    command([sys.executable, repo / "tools/ci/bunt_raster_witness.py", "--source", source_copy,
             "--output", diagnostics, "--dxc", args.dxc.resolve()],
            cwd=repo, log=output / "diagnostic-build.log")
    sys.path[:0] = [str(repo / "tools/ci"), str(repo / "tools")]
    import bunt_raster_witness as witness
    import bunt_raster_lighting as lighting
    import bunt_raster_spatial as spatial
    import nwp_package
    manifest_path = diagnostics / "manifest.json"
    manifest = json.loads(manifest_path.read_bytes())
    need(manifest.get("diagnostic_only") is True and [c["name"] for c in manifest["cases"]] == list(witness.NAMES)
         and len(manifest["cases"]) == 7 and (manifest["width"], manifest["height"]) == (WIDTH, HEIGHT),
         "diagnostic manifest is not the approved seven controls")
    package_files = [package]
    for case in manifest["cases"]:
        path = diagnostics / case["package"]
        need(path.parent == diagnostics and digest(path) == case["sha256"] and case["tick"] == 40000,
             "changed diagnostic package identity/tick")
        package_files.append(path)
    lighting_packages = {}
    receipt["lighting_sources"] = []
    for name, tick in lighting.CASES:
        source_path = repo / lighting.FIXTURES / (name + ".nwgraph")
        copied = output / (name + ".nwgraph")
        shutil.copyfile(source_path, copied)
        need(digest(copied) == closure[lighting.FIXTURES + "/" + copied.name],
             "lighting source differs from the checked-out closure")
        path = output / (name + ".nwp")
        started = time.monotonic()
        command([sys.executable, repo / "tools/nodewerkc.py", "compile-package", copied, path,
                 "--dxc", args.dxc.resolve(), "--report", output / (name + "-compile.json")],
                cwd=repo, log=output / (name + "-compile.log"))
        receipt["lighting_sources"].append({"name": name, "source": lighting.FIXTURES + "/" + copied.name,
            "file": copied.name, "sha256": digest(copied), "tick": tick,
            "compile_seconds": round(time.monotonic() - started, 6)})
        lighting_packages[name] = path
        package_files.append(path)
    for name in ("bunt-prefix.nwgraph", "source-room-linked.nwgraph", "source-room-film.nwgraph", "room-clock.song.json"):
        shutil.copyfile(repo / lighting.FIXTURES / name, output / name)
        need(digest(output / name) == closure[lighting.FIXTURES + "/" + name],
             "linked lighting source differs from the checked-out closure")
    linked = output / "source-room-film.nwp"
    command([sys.executable, repo / "tools/nodewerkc.py", "compile-package",
             output / "source-room-film.nwgraph", linked, "--dxc", args.dxc.resolve(),
             "--report", output / "source-room-film-compile.json"],
            cwd=repo, log=output / "source-room-film-compile.log")
    package_files.append(linked)
    spatial_packages = spatial.compile_packages(repo, output, closure, args.dxc.resolve(), command, receipt)
    package_files.extend(spatial_packages.values())
    receipt["packages"] = []
    for path in package_files:
        model = nwp_package.decode_package(path.read_bytes())
        receipt["packages"].append({"file": str(path.relative_to(output)), "sha256": digest(path),
            "flags": model.flags, "shader_records": len(model.shaders),
            "capability_dxc_version": model.capability.toolchain_dxc_version,
            "allow_test_payloads": False, "allow_unpinned_dxc": False, "allow_dev": False})
    receipt["diagnostic_manifest_sha256"] = digest(manifest_path)
    phase(receipt, "native-capture")
    deadline = time.monotonic() + remaining(NATIVE_SECONDS)
    # Separate hosted attempts stopped at the first source frame and the first
    # diagnostic frame. Observe both paths with the existing synchronous
    # D3D12 InfoQueue; this neither repairs nor explains either timeout.
    source_run = capture_session(reader, package, TICKS, output / "source-captures", receipt, deadline,
                                 source=True, validation=True, offline_frame_wait_ms=OFFLINE_FRAME_WAIT_MS,
                                 observe_native_failure=True, observation_role="source")
    interior = [r["sha256"] for r in source_run["captures"] if r["tick"] not in BLACK_TICKS]
    need(len(set(interior)) == len(interior), "distinct authored source times produced identical interior frames")
    readbacks = {}
    for case in manifest["cases"]:
        folder = output / ("control-" + case["name"])
        capture_session(reader, diagnostics / case["package"], (case["tick"],), folder, receipt, deadline,
                        validation=True, offline_frame_wait_ms=OFFLINE_FRAME_WAIT_MS, observe_native_failure=True,
                        observation_role=case["name"])
        readbacks[case["name"]] = folder / f"tick_{case['tick']}.rgba32f"
    lighting_readbacks = {}
    for name, tick in lighting.CASES:
        folder = output / ("lighting-" + name)
        # These ordinary fixtures have their own fixed ticks, not the Bunt
        # source's black/interior whitelist. Keep the default 5000ms wait and
        # the same absolute phase deadline, with no new observer protocol.
        capture_session(reader, lighting_packages[name], (tick,), folder, receipt, deadline,
                        validation=True, frame_budget=22)
        lighting_readbacks[name] = folder / f"tick_{tick}.rgba32f"
    spatial_readbacks = spatial.observe(reader, spatial_packages, lighting_packages["source-room-mixed"],
        lighting_readbacks["source-room-mixed"], output, receipt, deadline, capture_session)
    need(time.monotonic() <= deadline, "native setup/capture/shutdown exceeded the 360-second phase budget")
    phase(receipt, "independent-witness")
    remaining(COMMAND_SECONDS)
    receipt["diagnostics"] = witness.verify(manifest_path, readbacks)
    receipt["lighting"] = lighting.verify(lighting_readbacks)
    receipt["lighting_source_proof"] = lighting.verify_sources(output, args.dxc.resolve(), command)
    receipt["spatial"]["independent"] = spatial.verify_mutants(output, spatial_readbacks)
    receipt["spatial_source_proof"] = spatial.verify_sources(output, args.dxc.resolve(), command)
    receipt["spatial"]["status"] = "passed"
    need(digest(manifest_path) == receipt["diagnostic_manifest_sha256"], "diagnostic manifest changed")
    need(receipt["frames_submitted"] == receipt["frames_captured"] == 30 and len(receipt["sessions"]) == 19,
         "incomplete native frame/session budget")
    receipt["capture_bytes"] = FRAME_BYTES * 30
    receipt["adapter_meaning"] = ("Windows D3D12 software raster semantics; no hardware/performance claim"
        if receipt["adapter"]["adapter_is_software"] else "Observed Windows D3D12 hardware adapter; no performance claim")
    receipt["status"] = "passed"
    phase(receipt, "complete")


def main(argv=None):
    global _command_deadline
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, default=ROOT)
    parser.add_argument("--runtime-build", type=Path, required=True)
    parser.add_argument("--fixture", type=Path, required=True)
    parser.add_argument("--dxc", type=Path, required=True)
    parser.add_argument("--bootstrap-provenance", type=Path, required=True)
    parser.add_argument("--expected-revision", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    need(not args.output.exists(), "output directory must be fresh; evidence is never overwritten")
    args.output.mkdir(parents=True)
    started = time.monotonic()
    # Every old/new compile and source replay consumes this same work budget.
    # Reader configure/build keep their 180-second caps; each ordinary compile,
    # all seven diagnostic compiles and the whole native phase retain their
    # 360-second caps. No later package or phase gets a fresh whole-command cap.
    _command_deadline = started + COMMAND_SECONDS - CLEANUP_SECONDS
    receipt = {"format": "nodewerk.bunt-raster-native", "version": 1, "status": "stopped",
               "phase": "eligibility", "width": WIDTH, "height": HEIGHT, "source_ticks": list(TICKS),
               "frame_budget": 30, "native_timeout_seconds": NATIVE_SECONDS, "_phase_started": started,
               "command_timeout_seconds": COMMAND_SECONDS,
               "phase_limits_seconds": {"reader_configure": 180, "reader_build": 180,
                   "ordinary_source_compile": 360, "seven_diagnostic_compiles": 360,
                   "all_native_session_setup_capture_shutdown": NATIVE_SECONDS, "failure_cleanup": CLEANUP_SECONDS},
               "frames_submitted": 0, "frames_captured": 0, "sessions": [],
               "capture_policy": {"mode": "studio-headless-offline", "frame_wait_ms": OFFLINE_FRAME_WAIT_MS,
                   "ordinary_lighting_frame_wait_ms": 5000,
                   "ordinary_spatial_frame_wait_ms": 5000,
                   "native_phase_ms": NATIVE_SECONDS * 1000, "command_ms": COMMAND_SECONDS * 1000,
                   "failure_cleanup_ms": CLEANUP_SECONDS * 1000},
               "scope": "Nine Bunt source frames, seven diagnostic frames, six ordinary lighting frames and eight ordinary spatial frames; excludes FHD release, performance and original-demo equivalence"}
    try:
        execute(args, receipt)
    except Exception as exc:
        receipt["reason"] = str(exc)
        print("Bunt native stopped: " + str(exc), file=sys.stderr)
    finally:
        phase(receipt, receipt["phase"])
        receipt.pop("_phase_started", None)
        receipt["elapsed_seconds"] = round(time.monotonic() - started, 6)
        if receipt["elapsed_seconds"] > COMMAND_SECONDS:
            receipt["status"] = "stopped"
            receipt.setdefault("reason", "full native command deadline exceeded including cleanup")
        save(args.output / "receipt.json", receipt)
    print(json.dumps({"status": receipt["status"], "phase": receipt["phase"],
                      "frames_submitted": receipt["frames_submitted"], "frames_captured": receipt["frames_captured"],
                      "receipt": str(args.output / "receipt.json")}))
    return 0 if receipt["status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
