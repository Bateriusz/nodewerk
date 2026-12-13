"""Explicit Windows material 15704 observation and focused payload receipt."""
from __future__ import annotations

from functools import partial
import json
from pathlib import Path
import shutil
import sys
import tempfile
import time
from unittest.mock import patch

# The --prepare child runs this file directly in a fresh interpreter.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import bunt_raster_native as native
import debris_material_source as source
import debris_retained_geometry as guard
import focused_native_setup as focused
import nw03_compiler as compiler
import payload
import retained_sampling_native as sampled
from retained_geometry_native import bounded_file, elapsed

ROOT = native.ROOT
ROLE = "explicit-retained-sampling.v1"
SELECTOR = "tests/test_nw06_retained_sampled_recipe_source.py::test_material_receiver_windows"
DIRECT_CALLS, REPLAY_KEYS, ACTUAL_SLOTS = 141, 143, 880
INIT_COUNT = 94
DONOR_PAIRS = (("producer", "producer-black"), ("receiver", "receiver-black"))
FRAME_COUNT, RAW_BYTES = 5, 11153408
SETUP_SECONDS, SOURCE_SECONDS, NATIVE_SECONDS, TERMINAL_SECONDS = 220, 400, 250, 20
TOTAL_SECONDS = SETUP_SECONDS + SOURCE_SECONDS + NATIVE_SECONDS + TERMINAL_SECONDS
SESSIONS = {
    "producer": ("producer", None, 50, ("tick_0.rgba32f",)),
    "producer-black": ("producer-black", None, 50, ("tick_0.rgba32f",)),
    "receiver-hot": ("receiver", "receiver-black", 100, ("before-edit.rgba32f", "tick_0.rgba32f")),
    "receiver-cold": ("receiver-black", None, 50, ("tick_0.rgba32f",)),
}
LIMITS = {"setup": SETUP_SECONDS, "source": SOURCE_SECONDS, "native": NATIVE_SECONDS,
          "terminal": TERMINAL_SECONDS, "sessions": {role: row[2] for role,row in SESSIONS.items()}}


def need(ok, reason):
    if not ok:
        raise ValueError("explicit Debris material receiver: " + reason)


def expected_controls():
    views = {}
    for arm in ("producer", "receiver"):
        positive, negative = source.boxes(arm)
        views[arm] = {"extent": list(source.extent(arm)), "positive": [list(box) for box in positive],
                      "negative": [list(box) for box in negative]}
    return views


def source_hashes(packages, deadline):
    need({p.name for p in packages.iterdir()} == set(source.ARMS), "wrong exact four source package folders")
    hashes = {}
    for arm in source.ARMS:
        folder = packages / arm
        need({p.name for p in folder.iterdir()} == sampled.ARM_FILES, "wrong ordinary package evidence: " + arm)
        emitted = deadline.call("reopen exact source projection " + arm, bounded_file, folder / "source.nwgraph", 2*1024**2)
        need(emitted == deadline.call("derive exact source projection " + arm, source.source_text, arm),
             "source projection changed: " + arm)
        hashes[arm] = guard.digest(emitted)
    return hashes


def compile_source_arm(request_path, arm):
    """Compile one independent arm in its own process and private package folder."""
    need(arm in source.ARMS, "unknown ordinary source arm")
    request = focused.read(request_path)
    deadline = guard.Deadline(request["deadline"], "authored material source arm " + arm)
    native._command_deadline = deadline.expires
    tools = request["tools"]
    packages = Path(request["output"]) / "packages"
    helper, dxc = (Path(tools[name]["path"]) for name in ("nw02", "dxc"))
    sampled.verify_active(tools, deadline)
    with compiler._verified_nw02_executable(helper, helper.parent, expected_hash=tools["nw02"]["sha256"]):
        print("START ordinary uncached source arm " + arm, flush=True)
        folder = packages / arm
        folder.mkdir()
        graph = folder / "source.nwgraph"
        raw = deadline.call("derive frozen authored source " + arm, source.source_text, arm)
        deadline.write(graph, raw)
        sampled.verify_active(tools, deadline)
        with patch.object(compiler, "compile_generated_shader", wraps=compiler.compile_generated_shader) as actual:
            deadline.call("compile ordinary " + arm, compiler.compile_package, graph, folder / "material.nwp",
                          dxc_executable=str(dxc), optimization="O2", report_path=folder / "build.json")
        need(actual.call_count == DIRECT_CALLS, "ordinary uncached compilation count differs: " + arm)
        guard.seal(folder / "compile-count.json", {"actual_compiles": actual.call_count, "shader_slots": 220}, deadline)
        sampled.verify_active(tools, deadline)
        print("END ordinary uncached source arm " + arm, flush=True)


def prepare_child(request_path):
    request = focused.read(request_path)
    deadline = guard.Deadline(request["deadline"], "authored material source, compile and Windows replay")
    native._command_deadline = deadline.expires
    out, scratch = Path(request["output"]), request_path.parent
    tools = request["tools"]
    sampled.verify_active(tools, deadline)
    helper, dxc = (Path(tools[name]["path"]) for name in ("nw02", "dxc"))
    packages = out / "packages"
    packages.mkdir()
    if sys.platform == "win32":
        from runner_budget import OwnedBuilds, child_environment, hosted_build_slots, run_independent_owned
        # The source phase owns an existing absolute deadline. Reserve retirement
        # from it, rather than borrowing time from the subsequent capture owner.
        remaining = deadline.expires - time.monotonic() - 15
        need(remaining > 0, "source arm owner has no work/retirement budget")
        owner = OwnedBuilds(remaining, remaining, remaining, 10)
        def run_arm(arm, slots, family):
            return owner.call("sampling-source/" + arm, family,
                              [sys.executable, __file__, "--prepare-arm", str(request_path), arm],
                              cwd=ROOT, env=child_environment(slots), phase="build")
        run_independent_owned([(arm, "sampling-source", partial(run_arm, arm)) for arm in source.ARMS],
                              owner=owner, total=hosted_build_slots()).require_success()
    else:
        for arm in source.ARMS:
            compile_source_arm(request_path, arm)
    with compiler._verified_nw02_executable(helper, helper.parent, expected_hash=tools["nw02"]["sha256"]):
        models = source.package_models(packages, scratch, deadline)
    expected = out / "expected"
    expected.mkdir()
    print("START fresh 143-key Windows source replay and 880 actual comparisons", flush=True)
    prepare = partial(sampled.capture_expected, expected=expected, scratch=scratch, dxc=dxc, deadline=deadline)
    replay = sampled.compare_programs(models, expected, tools, deadline, prepare=prepare,
                                     expected_keys=REPLAY_KEYS, expected_slots=ACTUAL_SLOTS, donor_pairs=DONOR_PAIRS)
    sampled.verify_active(tools, deadline)
    guard.seal(out / "programs.json", replay, deadline)
    print("END exact authored role replay", flush=True)


def check_stats(path, package_sha, adapter, extent, renders):
    stats = focused.read(path)
    need(guard.adapter_identity(stats, package_sha, None) == adapter
         and stats["fence_retired"] is True and stats["frames_rendered"] == stats["session_renders"] == renders
         and (stats["width"],stats["height"]) == extent and stats["post_initialization_allocation_violation"] is False,
         "capture stats do not bind the exact WARP adapter, dimensions, package and retired fence")


def check_pair(before, after, view):
    positive,negative = source.boxes(view)
    return sampled.compare_pixels(before, after, source.extent(view), positive, negative)


def observe(out, tools, receipt, total):
    sessions = out / "sessions"
    sessions.mkdir()
    packages = {arm: out / "packages" / arm / "material.nwp" for arm in source.ARMS}
    begin = time.monotonic()
    native_end = min(begin + NATIVE_SECONDS, total.expires - TERMINAL_SECONDS)
    native._command_deadline = native_end
    capture_paths = {}
    for name, (arm, reload, limit, filenames) in SESSIONS.items():
        began = time.monotonic()
        stop = guard.Deadline(min(native_end, began + limit), "authored material " + name)
        receipt["current_session"] = name
        extent = source.extent(arm)
        folder = sessions / name
        frames = []
        sampled.verify_active(tools, stop)
        print(f"START explicit retained sampling {name} ({limit}s)", flush=True)

        def on_frame(tick, file):
            ordinal = len(frames)
            need(tick == 0 and ordinal < len(filenames) and file.name == filenames[ordinal], "wrong exact source capture order")
            raw = stop.call("retain complete authored RGBA32F", bounded_file, file, extent[0]*extent[1]*16)
            frames.append(raw)
            if name == "producer" or reload is not None and ordinal == 0:
                _, negative = source.boxes(arm)
                stop.call("validate original source pixels before the edit", sampled.compare_pixels,
                          raw, raw, extent, (), negative)
            if reload is not None and ordinal == 0:
                initial = folder / "before-edit-stats.json"
                stop.call("retain first receiver's stats before reload", shutil.copyfile, folder / "stats.json", initial)
                check_stats(initial, native.digest(packages[arm]), receipt["adapter"], extent, 1)
            elif name == "producer-black":
                receipt["measurements"]["producer"] = stop.call("verify fixed producer and underlay boxes", check_pair,
                    capture_paths["producer"][0], raw, "producer")
            elif name == "receiver-hot":
                receipt["measurements"]["receiver"] = stop.call("verify fixed receiver and underlay boxes", check_pair,
                    frames[0], raw, "receiver")
            elif name == "receiver-cold":
                need(raw == capture_paths["receiver-hot"][1], "hot receiver B and cold receiver B differ in raw bytes")

        reload_request = None if reload is None else (packages[reload], INIT_COUNT)
        body = native.capture_session(Path(tools["reader"]["path"]), packages[arm], (0,)*len(filenames), folder,
                                      receipt, stop.expires, validation=True, extent=extent, frame_budget=FRAME_COUNT,
                                      reload_after_first=reload_request, observe_native_failure=True, on_frame=on_frame,
                                      warp_only=True, record_stdout=True)
        for row, filename in zip(body["captures"], filenames, strict=True):
            row["file"] = f"sessions/{name}/{filename}"
        capture_paths[name] = frames
        sampled.verify_active(tools, stop)
        stop.remaining("retire authored " + name)
        spent = time.monotonic() - began
        receipt["session_seconds"][name] = spent
        print(f"END explicit retained sampling {name} after {spent:.3f}s", flush=True)
    receipt.pop("current_session")
    receipt["phase_seconds"]["native"] = time.monotonic() - begin
    need(receipt["frames_submitted"] == receipt["frames_captured"] == FRAME_COUNT and len(receipt["sessions"]) == len(SESSIONS)
         and sum(len(frame) for frames in capture_paths.values() for frame in frames) == RAW_BYTES,
         "wrong exact source witness frame inventory")


def run_focused(out):
    started = time.monotonic()
    context = focused.focused_context(SELECTOR)
    need(context["pr_number"] == 226, "the exact source selector belongs to PR #226")
    need(out.resolve() == out and not out.exists(), "fresh ordinary focused output required")
    out.mkdir(parents=True)
    total = guard.Deadline(started + TOTAL_SECONDS, "complete explicit retained sampling")
    receipt = {"format": ROLE, "status": "failed", "identity": context, "limits": LIMITS,
               "phase_seconds": {}, "session_seconds": {}, "measurements": {}, "sessions": [],
               "frames_submitted": 0, "frames_captured": 0, "raw_byte_budget": RAW_BYTES}
    temporary = tempfile.TemporaryDirectory(prefix="sampled-focused-")
    scratch = Path(temporary.name).resolve()
    phase = "private pinned runtime, header, helper and reader"
    previous = native._command_deadline
    try:
        bound, _ = focused.build_reader(out / "reader", scratch, context, extra_inputs=source.active_sources(),
                                        setup_seconds=SETUP_SECONDS, expires=total.expires-SOURCE_SECONDS-NATIVE_SECONDS-TERMINAL_SECONDS)
        receipt["phase_seconds"]["setup"] = time.monotonic() - started
        receipt["binding"] = bound
        phase = "four exact sources and independent Windows programs"
        source_begin = time.monotonic()
        work = guard.Deadline(min(source_begin+SOURCE_SECONDS, total.expires-NATIVE_SECONDS-TERMINAL_SECONDS), phase)
        native._command_deadline = work.expires
        receipt["frozen_controls"] = work.call("freeze source boxes and extents", expected_controls)
        request = scratch / "request.json"
        work.write(request, guard.encoded({"output": str(out), "tools": bound["tools"], "deadline": work.expires}))
        cleanup = guard.Deadline(min(work.expires+TERMINAL_SECONDS, total.expires), "source compiler failure retirement")
        focused.setup_command(work, cleanup, [sys.executable, __file__, "--prepare", request],
                              cwd=ROOT, log=out/"compile.log", timeout=SOURCE_SECONDS)
        receipt["source_sha256"] = source_hashes(out / "packages", work)
        work.remaining("authenticate exact compiled source arms")
        receipt["phase_seconds"]["source"] = time.monotonic() - source_begin
        phase = "four serial WARP sessions"
        observe(out, bound["tools"], receipt, total)
        phase = "bounded private cleanup and closed evidence seal"
        terminal = guard.Deadline(min(time.monotonic()+TERMINAL_SECONDS,total.expires), phase)
        native._command_deadline = terminal.expires
        terminal.call("retire private setup and compiler working files", temporary.cleanup)
        need(source_hashes(out / "packages", terminal) == receipt["source_sha256"], "authored source changed after capture")
        receipt.update(status="passed", elapsed_before_seal_seconds=time.monotonic()-started)
        guard.seal(out / "receipt.json", receipt, terminal)
        focused.seal(out, ROLE, context, terminal)
        print("END explicit retained sampling: four source arms, five retired WARP captures", flush=True)
    except Exception as error:
        receipt.update(status="failed", first_phase=phase, failure=str(error), elapsed_seconds=time.monotonic()-started)
        try:
            (out / payload.FILE).unlink(missing_ok=True)
        except OSError as cleanup_error:
            receipt["secondary_cleanup_failure"] = str(cleanup_error)
        guard.save_failure(out / "receipt.json", receipt)
        print(f"HOLD explicit retained sampling {phase}: {error}", file=sys.stderr, flush=True)
        raise
    finally:
        native._command_deadline = previous
        if receipt["status"] != "passed":
            try:
                temporary.cleanup()
            except OSError as error:
                print(f"Secondary focused cleanup error: {error}", file=sys.stderr, flush=True)


def verify_sessions(out, receipt, deadline):
    package_sha = {arm:native.digest(out / "packages" / arm / "material.nwp") for arm in source.ARMS}
    sessions = out / "sessions"
    need({p.name for p in sessions.iterdir()} == set(SESSIONS), "wrong exact four session folders")
    adapter = receipt["adapter"]
    all_pixels = {}
    for (name,(arm,reload,_,filenames)), row in zip(SESSIONS.items(), receipt["sessions"], strict=True):
        directory = sessions / name
        expected = {"events.json","stats.json","stdout.jsonl","stderr.log",*filenames}
        if reload is not None:
            expected.add("before-edit-stats.json")
        need({p.name for p in directory.iterdir()} == expected, "wrong exact WARP session file inventory")
        events = json.loads(bounded_file(directory / "events.json"))
        stdout = bounded_file(directory / "stdout.jsonl", 64*1024)
        need([json.loads(line) for line in stdout.splitlines()] == events, "original reader stdout differs from the native events")
        extent = source.extent(arm)
        start, end = package_sha[arm], package_sha[reload or arm]
        need(row["package_sha256"] == start and row["return_code"] == 0 and row["d3d12_debug_layer_requested"] is True
             and isinstance(row["command"], list) and row["command"].count("--software-adapter-only") == 1
             and row["events"] == events and guard.adapter_identity(events[0], start, "ready") == adapter,
             "started source package, WARP adapter or actual events differ")
        rendered = events[1:-1]
        if reload is not None:
            loaded = rendered.pop(1)
            need(loaded == row["reload"] and loaded["event"] == "reload" and loaded["ok"] is True
                 and loaded["exit_code"] == 0 and loaded["requires_device_recreation"] is False
                 and loaded["package_sha256"] == end and type(loaded["reused_resources"]) is int
                 and loaded["reused_resources"] > 0 and type(loaded["executed_init_dispatches"]) is int
                 and loaded["executed_init_dispatches"] == INIT_COUNT and type(loaded["skipped_init_dispatches"]) is int
                 and loaded["skipped_init_dispatches"] == 0, "receiver did not replay the complete 94/0 INIT bank")
            check_stats(directory / "before-edit-stats.json", start, adapter, extent, 1)
        else:
            need("reload" not in row, "unexpected reload in independent source session")
        need(events[-1] == {"event":"shutdown","ok":True,"fence_retired":True,"session_renders":len(filenames)}
             and native.digest(directory / "stats.json") == row["stats_sha256"], "source frame retirement or stats digest differs")
        check_stats(directory / "stats.json", end, adapter, extent, len(filenames))
        frames = []
        for filename,event,capture in zip(filenames,rendered,row["captures"],strict=True):
            native.check_rendered(event, 0)
            raw_path = directory / filename
            bytes_expected = extent[0] * extent[1] * 16
            frame = deadline.call("reopen actual authored frame", bounded_file, raw_path, bytes_expected)
            measure = deadline.call("recompute capture digest, extent and opacity", native.scan_capture, raw_path, extent=extent)
            measure["file"] = raw_path.relative_to(out).as_posix()
            need(capture == {"tick":0, **measure}, "raw source capture differs from the native receipt")
            frames.append(frame)
        all_pixels[name] = frames
    producer = deadline.call("replay frozen producer pixel controls", check_pair, all_pixels["producer"][0],
                             all_pixels["producer-black"][0], "producer")
    receiver = deadline.call("replay frozen receiver pixel controls", check_pair, *all_pixels["receiver-hot"], "receiver")
    need(all_pixels["receiver-hot"][1] == all_pixels["receiver-cold"][0]
         and receipt["measurements"] == {"producer":producer,"receiver":receiver}
         and sum(len(frame) for frames in all_pixels.values() for frame in frames) == RAW_BYTES,
         "actual authored measurements, hot/cold identity or byte inventory differ")


def verify_evidence(directory, focused_receipt, expected, scratch, deadline):
    """Verify already authenticated artifact contents, then return models for Linux replay."""
    need(set(expected) == {"repository","pr_number","base_sha","run_id","run_attempt"} and expected["pr_number"] == 226,
         "independently authenticated focused workflow context required")
    identity = deadline.call("authenticate exact immutable focused receipt and files", focused.receive,
                             directory, focused_receipt, ROLE, SELECTOR, expected)
    need({p.name for p in directory.iterdir()} == {"reader","packages","expected","programs.json","sessions","compile.log",
                                                  "receipt.json",payload.FILE}, "unexpected successful focused evidence inventory")
    bound, _ = deadline.call("verify exact private setup and compiler custody", focused.verify_setup,
                             directory / "reader", identity, extra_inputs=source.active_sources(), setup_seconds=SETUP_SECONDS)
    receipt = focused.read(directory / "receipt.json")
    phases, times = receipt["phase_seconds"], receipt["session_seconds"]
    need(receipt["format"] == ROLE and receipt["identity"] == identity and receipt["status"] == "passed"
         and receipt["binding"] == bound and receipt["limits"] == LIMITS and receipt["frozen_controls"] == expected_controls()
         and receipt["frames_submitted"] == receipt["frames_captured"] == FRAME_COUNT and receipt["raw_byte_budget"] == RAW_BYTES
         and len(receipt["sessions"]) == len(SESSIONS) and set(phases) == {"setup","source","native"}
         and all(elapsed(value, LIMITS[name], allow_zero=True) for name,value in phases.items())
         and set(times) == set(SESSIONS) and all(elapsed(value, LIMITS["sessions"][name], allow_zero=True) for name,value in times.items())
         and sum(times.values()) <= phases["native"] and elapsed(receipt["elapsed_before_seal_seconds"], TOTAL_SECONDS)
         and 0 <= receipt["elapsed_before_seal_seconds"]-sum(phases.values()) <= TERMINAL_SECONDS,
         "foreign, failed, incomplete or expired authored qualification")
    packages = directory / "packages"
    need(source_hashes(packages, deadline) == receipt["source_sha256"], "authored source projection receipt differs")
    models = source.package_models(packages, scratch, deadline)
    replay = sampled.compare_programs(models, directory / "expected", bound["tools"], deadline,
                                     expected_keys=REPLAY_KEYS, expected_slots=ACTUAL_SLOTS, donor_pairs=DONOR_PAIRS)
    need(focused.read(directory / "programs.json") == replay, "producer Windows expected or actual role receipt differs")
    verify_sessions(directory, receipt, deadline)
    deadline.remaining("finish independent authored artifact observation replay")
    return models


if __name__ == "__main__":
    if len(sys.argv) == 4 and sys.argv[1] == "--prepare-arm":
        compile_source_arm(Path(sys.argv[2]), sys.argv[3])
    elif len(sys.argv) == 3 and sys.argv[1] == "--prepare":
        prepare_child(Path(sys.argv[2]))
    else:
        raise SystemExit("internal focused material source preparation only")
