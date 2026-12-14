"""Disposable start01 and neutral directional observation and independent receiver."""

from argparse import ArgumentParser
from dataclasses import replace
from functools import partial
from hashlib import sha256
import json
import os
from pathlib import Path, PureWindowsPath
import shutil
from struct import iter_unpack, pack, unpack, unpack_from
import subprocess
import sys
from tempfile import mkdtemp
import time

ROOT = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "tools/ci")]

import bunt_raster_native as native
import focused_native_setup as focused
from indexed_cage_native import _environment, verify_inputs
from linux_owned import Command, LinuxOwner
import nw03_compiler as compiler
import nw06_raster as raster
import nw20_composition as composition
import nw20_whole_film as whole
from nw45_point_shadow_native import require_session
import nwp_package as nwp
import payload
from raster_shader_verify import RasterShaderReplay
from release_sample_delivery import check_raster_program, raster_role_sources
import runner_budget
from solid_surface_shader_verify import SolidSurfaceReplay, shared_replay_archive
from start004_projection_native import direct_model
import start01_reference as reference


SELECTOR = "tests/pr_focused/start01_check.py::test_start01_candidate_two_lights_and_linked_cues"
ROLE = "focused-start01-source-adoption-v2"
SOURCE = "samples/candytron"
INPUTS = (SOURCE, "fixtures/nw06/indexed-cage/two-points.nwgraph", SELECTOR.split("::")[0],
          "tests/nw06_raster_package_contract.cpp")
COMPACT_ARMS = ("compact-direct", "compact-isolated")
CAPTURE_ARMS = (*reference.NEUTRAL, *COMPACT_ARMS)
EXPORT_ARMS = ("linked", "direct", *COMPACT_ARMS, *reference.NEUTRAL)
FHD = (1920, 1080)
COMPACT = (384, 216)
LOCAL_TICKS = (174541, 352832, 370218)
MASTER_TICKS = (1047249, 1847345, 1897457)
CUES = ((3, 872708, 1221791, 0), (6, 1843596, 1858595, 349083), (9, 1891321, 1907685, 364082))
TICKS = {"compact-direct": LOCAL_TICKS, "compact-isolated": (LOCAL_TICKS[0],),
         **{role: (0,) for role in reference.NEUTRAL}}
ACTOR_RECT = (198, 70, 250, 122)
FRAMES = sum(len(ticks) for ticks in TICKS.values())
RAW_BYTES = 5750784
INSPECTOR = "nodewerkc.exe"
EXPANDED_LIMIT = 256 * 1024**2
SCRATCH_LIMIT = 1024**3
PIN = "1.8.2407.7"
SOURCE_SECONDS, SEAL_SECONDS, CLEANUP_SECONDS = 150, 20, 30
OWNER_SECONDS, CAPTURE_SECONDS = 420, 330


def need(condition, reason):
    if not condition:
        raise ValueError("start01 proof: " + reason)


def extent(role):
    if role in reference.NEUTRAL:
        return reference.COMPACT
    return COMPACT if role in COMPACT_ARMS else FHD


def tree_bytes(directory):
    return sum(path.stat().st_size for path in directory.rglob("*") if path.is_file())


def release_package(raw, role):
    model = nwp.decode_package(raw, allow_dev=False)
    flags = 1 | (nwp.AUDIO_EXTENSION_FLAG if role == "linked" else 0)
    need(model.flags == flags and model.capability.toolchain_identity == "dxc:" + PIN
         and nwp.encode_package(model) == raw, "foreign or noncanonical authored package")
    return model


def inspector_command(runtime, slots):
    return ["cmake", "--build", str(runtime), "--target", "nodewerkc", "--parallel", str(slots)]


def command_log(path):
    with path.open(encoding="utf-8") as source:
        return json.loads(source.readline()), source.read()


def verify_inspector(directory, bound, context):
    need({p.name for p in directory.iterdir()} == {INSPECTOR, "build.log", "tool.json"},
         "foreign native package inspector inventory")
    row = focused.read(directory / "tool.json")
    runtime = PureWindowsPath(bound["tools"]["nw02"]["path"]).parent
    preview = PureWindowsPath(bound["tools"]["reader"]["path"])
    command, _ = command_log(directory / "build.log")
    needed = {"identity", "path", "sha256", "retired", "build_seconds", "reader_setup_sha256"}
    need(set(row) == needed and row["identity"] == context and row["retired"] is True
         and runtime.is_absolute() and runtime.name == "runtime" and runtime.parent == preview.parent.parent
         and PureWindowsPath(row["path"]) == runtime / INSPECTOR
         and native.digest(directory / INSPECTOR) == row["sha256"]
         and row["reader_setup_sha256"] == native.digest(directory.parent / "reader/setup.json")
         and 0 < row["build_seconds"] <= focused.SETUP_SECONDS - focused.CLEANUP_SECONDS
         and command == inspector_command(runtime, bound["slots"]), "foreign native inspector build")
    return row


def check_native_inspection(log, raw, model, argv):
    command, result = command_log(log)
    report = json.loads(result)
    need(command == argv and report["valid"] is True and report["format"] == "nwp"
         and report["size_bytes"] == len(raw) and report["checksum"]["digest"] == raw[-32:].hex()
         and report["diagnostics"] == [] and report["leak_scan"] == {"valid": True, "findings": []}
         and report["release"] == {key: False for key in ("contains_authoring_metadata", "contains_source_paths",
                                                          "contains_source_text", "contains_reflection_tables")},
         "native inspector rejected or named different package bytes")
    fields = {
        "resources": ("resource_id", "name", "kind", "format", "usage", "pass_family", "binding_slot",
                      "binding_space", "width", "height", "depth", "size_bytes"),
        "parameters": ("parameter_id", "name", "type", "phase", "component_count", "timeline_start_frame",
                       "timeline_end_frame", "timeline_step", "timeline_interpolation"),
        "root_signatures": ("root_signature_id", "family", "convention", "dword_cost", "blob_size", "blob_sha256"),
        "shaders": ("shader_id", "entry_point", "target", "blob_size", "blob_sha256", "root_signature_id", "family"),
        "initialization": ("opcode",), "frame": ("opcode",),
    }
    for group, keys in fields.items():
        values = [entry.to_dict() for entry in getattr(model, group)]
        need(report[group] == [{k: entry[k] for k in keys} for entry in values],
             "native/Python package inventory differs for " + group)
    cap = report["capability"]
    need(all(cap[key] == getattr(model.capability, key) for key in
             ("profile_id", "requirements_digest", "compiler_fingerprint"))
         and cap["runtime_requirements"]["toolchain_identity"] == model.capability.toolchain_identity,
         "native/Python package capability identity differs")
    audio = report.get("audio_extension")
    if model.audio_song is None:
        need(audio is None, "unexpected stock package audio")
    else:
        need(audio["song_bytes"] == len(model.audio_song)
             and audio["song_sha256"] == sha256(model.audio_song).hexdigest(), "native/Python score differs")


def verify_portable_packages(packages, scratch, deadline):
    cxx = shutil.which("c++") or shutil.which("clang++")
    need(cxx is not None, "portable C++ package checker unavailable")
    reader = scratch / "public-package-reader"
    argv = [cxx, "-std=c++20", "-O1", "-Werror=shadow", "-I", str(ROOT / "src"),
            str(ROOT / "tests/nw06_raster_package_contract.cpp"), str(ROOT / "src/package/nwp_format.cpp"),
            str(ROOT / "src/player/resource_plan.cpp"), "-o", str(reader)]
    for label, command, timeout in [("compile portable package checker", argv, 120),
                                    *((role, [str(reader), str(packages / (role + ".nwp")),
                                              str(scratch / (role + "-roundtrip.nwp")), "roundtrip"], 20)
                                      for role in EXPORT_ARMS)]:
        result = subprocess.run(command, cwd=scratch, capture_output=True,
                                timeout=min(timeout, deadline.remaining(label)), check=False)
        need(result.returncode == 0, f"portable C++ {label} failed ({result.returncode}): {result.stderr[-2048:]!r}")
    checked = {}
    for role in EXPORT_ARMS:
        original, roundtrip = packages / (role + ".nwp"), scratch / (role + "-roundtrip.nwp")
        checked[role] = native.digest(original)
        need(roundtrip.read_bytes() == original.read_bytes(), "portable C++ changed the original " + role)
    return {"sha256": native.digest(reader), "roundtripped": checked}


def inputs(scratch, *, write=True):
    child, master = (ROOT / SOURCE / name for name in ("start01.nwgraph", "candytron.nwgraph"))
    paths = {"direct": child, "linked": master, **{role: scratch / (role + ".nwgraph") for role in COMPACT_ARMS},
             **{role: scratch / (role + ".nwgraph") for role in reference.NEUTRAL}}
    predecessor = scratch / "compiled-input-hashes.json"
    if write:
        authored = compiler.load_graph(child)
        scene = raster.read(authored)
        need((scene.width, scene.height, scene.viewport) == (*FHD, (240, 0, 1440, 1080)),
             "unexpected authored FHD camera viewport")
        authored.settings.update(nw06_output_width=str(COMPACT[0]), nw06_output_height=str(COMPACT[1]))
        compact = raster.read(authored)
        need(compact == replace(scene, width=COMPACT[0], height=COMPACT[1]) and compact.viewport == (48, 0, 288, 216),
             "compact source changes more than the ordinary raster extent")
        paths["compact-direct"].write_bytes(compiler.emit_semantic_graph_text(authored).encode())
        camera = compact.camera
        right = raster.rotation(camera["euler_radians"], False)[0]
        shift = [unpack("<f", pack("<f", 24 * v))[0] for v in right]
        actor = authored.nodes["actor_scene"]
        motion = json.loads(actor.params["transforms"][0])
        motion["stages"].append({"scale": [1, 1, 1], "rotation_turns": [0, 0, 0], "translation": shift, "tracks": []})
        actor.params["transforms"] = [json.dumps(motion, separators=(",", ":"))]
        paths["compact-isolated"].write_bytes(compiler.emit_semantic_graph_text(authored).encode())
        for role, graph in reference.neutral_documents(ROOT).items():
            paths[role].write_bytes(compiler.emit_semantic_graph_text(graph).encode())
        native.save(predecessor, {role: native.digest(path) for role, path in paths.items()})
    else:
        need(focused.read(predecessor) == {role: native.digest(path) for role, path in paths.items()},
             "prepared ordinary input changed")
    return paths


def compare_images(directory, expected):
    width, height = COMPACT
    left, top, content_width, content_height = 48, 0, 288, 216
    black_bar = pack("<4f", 0., 0., 0., 1.) * left
    stride = width * 16
    paths = {(role, tick): directory / role / f"tick_{tick}.rgba32f" for role in CAPTURE_ARMS for tick in TICKS[role]}
    need(sum(path.stat().st_size for path in paths.values()) == RAW_BYTES, "wrong aggregate raw frame size")

    def image(role, tick):
        raw = paths[role, tick].read_bytes()
        w, h = extent(role)
        need(len(raw) == w*h*16, "wrong frame byte count")
        return raw

    def bars(value):
        return all(value[y*stride:y*stride+len(black_bar)] == black_bar and
                   value[(y+1)*stride-len(black_bar):(y+1)*stride] == black_bar for y in range(height))

    result = []
    for local in LOCAL_TICKS:
        direct = image("compact-direct", local)
        need(any(r > 0 or g > 0 or b > 0 for r, g, b, _ in iter_unpack("<4f", direct)),
             "black authored frame at positive source tick " + str(local))
        need(bars(direct), "compact viewport bars differ")
        result.append(dict(local_tick=local, direct_sha256=sha256(direct).hexdigest()))
    local = LOCAL_TICKS[0]
    direct, isolated = image("compact-direct", local), image("compact-isolated", local)
    need(bars(isolated), "isolated compact viewport bars differ")
    x0, y0, x1, y1 = ACTOR_RECT
    need(left <= x0 < x1 <= left+content_width and top <= y0 < y1 <= top+content_height
         and (x1-x0)*(y1-y0) == 2704, "compact actor rectangle is outside the frozen viewport")
    peak = count = 0
    for row in range(y0, y1):
        begin, end = row*stride+x0*16, row*stride+x1*16
        for a,b in zip(iter_unpack("<4f", direct[begin:end]), iter_unpack("<4f", isolated[begin:end]), strict=True):
            delta = max(abs(round(x*255)-round(y*255)) for x,y in zip(a[:3],b[:3],strict=True))
            peak = max(peak, delta)
            count += delta >= 2
    need(peak >= 4 and count >= 256, "actor contrast is below the frozen gate")
    actor = dict(local_tick=local, isolated_sha256=sha256(isolated).hexdigest(),
                 peak_rgb8_delta=peak, pixels_with_two_code_delta=count)

    compact = {role: image(role, 0) for role in reference.NEUTRAL}
    samples = []
    for point in expected:
        x,y = point["x"],point["y"]
        w,h = reference.COMPACT
        need(0 <= x < w and 0 <= y < h, "invalid neutral sample")
        observed = {}
        for role, raw in compact.items():
            rgba = unpack_from("<4f",raw,16*(x+w*y))
            rgb = [round(v*255) for v in rgba[:3]]
            agree = all(abs(a-b)<=2 for a,b in zip(rgb,point["expected_rgb8"][role],strict=True))
            need(agree and rgba[3] == 1, "neutral directional response differs: " + role)
            observed[role] = rgb
        for off in ("a-only", "b-only"):
            need(max(a-b for a,b in zip(observed["pair"],observed[off],strict=True)) >= 4,
                 "one directional contribution was not observed on " + point["group"])
        samples.append(dict(x=x,y=y,group=point["group"],rgb8=observed))
    need({row["group"] for row in samples} == {"actor","room"}, "missing neutral mesh-group response")
    return {"compact_direct":result,"actor":actor,"neutral":samples}


def check_sessions(frames, receipt, bound):
    need(receipt["frames_submitted"] == receipt["frames_captured"] == FRAMES
         and len(receipt["sessions"]) == len(CAPTURE_ARMS)
         and set(receipt["cold_first_checked_seconds"]) == set(CAPTURE_ARMS),
         "wrong frozen frame/session count")
    reader = PureWindowsPath(bound["tools"]["reader"]["path"])
    need(reader.is_absolute() and reader.name == "nodewerk-studio-preview.exe"
         and reader.parent.name == "reader-evidence-reader-build", "wrong authenticated reader path")
    # The stock reader build and evidence directories are siblings on the
    # producer. The receiver's extracted paths do not describe that invocation.
    producer = reader.parent.parent / "evidence"
    for role, session in zip(CAPTURE_ARMS, receipt["sessions"], strict=True):
        ticks = TICKS[role]
        directory = producer / "frames" / role
        package = producer / "packages" / (role + ".nwp")
        command = [str(reader), "--package", str(package), "--session", "--allow-software-adapter",
                   "--width", str(extent(role)[0]), "--height", str(extent(role)[1]), "--stats-json", str(directory / "stats.json"),
                   "--capture-dir", str(directory), "--validation", "--software-adapter-only"]
        need(session["command"] == command and "offline_frame_wait_ms" not in session,
             "foreign native command for " + role)
        need([capture["file"] for capture in session["captures"]] ==
             [str(directory / f"tick_{tick}.rgba32f") for tick in ticks], "foreign capture path for " + role)
        cold = receipt["cold_first_checked_seconds"][role]
        need(session["return_code"] == 0 and type(cold) in (int, float) and 0 < cold <= CAPTURE_SECONDS,
             "invalid cold-frame or return receipt for " + role)
    for role, session in zip(CAPTURE_ARMS, receipt["sessions"], strict=True):
        ticks = TICKS[role]
        digest = receipt["packages"][role]
        require_session(frames / role, session, original=digest, final=digest, extent=extent(role), ticks=ticks,
                        filenames=tuple(f"tick_{tick}.rgba32f" for tick in ticks), adapter=receipt["adapter"])


def worker(phase, scratch, cutoff):
    context = focused.focused_context(SELECTOR)
    evidence = scratch / "evidence"
    deadline = focused.guard.Deadline(cutoff, "start01 " + phase)
    native._command_deadline = cutoff
    if phase == "reader":
        cleanup = focused.guard.Deadline(cutoff + focused.CLEANUP_SECONDS, "start01 setup retirement")
        bound, _ = focused.build_reader(evidence / "reader", scratch, context, extra_inputs=INPUTS,
                                        expires=cleanup.expires)
        directory = evidence / "inspector"
        directory.mkdir()
        runtime = scratch / "runtime"
        started = time.monotonic()
        focused.setup_command(deadline, cleanup, inspector_command(runtime, bound["slots"]), cwd=ROOT,
                              log=directory / "build.log")
        inspector = runtime / INSPECTOR
        deadline.call("retain stock package inspector", shutil.copyfile, inspector, directory / INSPECTOR)
        deadline.call("bind stock package inspector", native.save, directory / "tool.json", {
            "identity": context, "path": str(inspector), "sha256": native.digest(inspector), "retired": True,
            "build_seconds": time.monotonic()-started,
            "reader_setup_sha256": native.digest(evidence / "reader/setup.json"),
        })
        deadline.call("validate stock package inspector custody", verify_inspector, directory, bound, context)
        return
    bound = focused.read(evidence / "reader/setup.json")
    need(bound["identity"] == context, "foreign reader predecessor")
    tools = bound["tools"]
    focused.guard.verify_tools(tools, deadline)
    if phase == "prepare":
        staged = scratch / "sources"
        staged.mkdir()
        deadline.call("materialize authenticated controls once", inputs, staged)
        return
    if phase in EXPORT_ARMS:
        started = time.monotonic()
        sources = deadline.call("verify shared immutable controls", inputs, scratch / "sources", write=False)
        helper = tools["nw02"]
        env = {**os.environ, "NW_CI_SHARED_DIGEST_HELPER": helper["path"],
               "NW_CI_SHARED_DIGEST_SHA256": helper["sha256"], "NW_CI_SHARED_DIGEST_SOURCE": context["source_sha"]}
        path = Path.cwd() / (phase + ".nwp")
        args = [sys.executable, "-B", str(ROOT / "tools/nodewerkc.py")]
        if phase == "linked":
            args += ["export", str(sources[phase]), str(path), "--render-profile", "1080p"]
        else:
            args += ["compile-package", str(sources[phase]), str(path)]
        args += ["--dxc", tools["dxc"]["path"]]
        folder = evidence / "packages"
        cleanup = focused.guard.Deadline(cutoff + CLEANUP_SECONDS, "start01 export retirement")
        focused.setup_command(deadline, cleanup, args, cwd=Path.cwd(), env=env,
                              log=folder / (phase + ".log"), timeout=SOURCE_SECONDS)
        raw = path.read_bytes()
        model = release_package(raw, phase)
        retained = folder / path.name
        deadline.call("retain package", shutil.copyfile, path, retained)
        inspector = verify_inspector(evidence / "inspector", bound, context)
        focused.guard.verify_tools({"inspector": {key: inspector[key] for key in ("path", "sha256")}}, deadline)
        inspect_log = folder / (phase + ".inspect.log")
        argv = [inspector["path"], "inspect", str(retained)]
        need(retained.read_bytes() == raw, "retained package differs before native inspection")
        focused.setup_command(deadline, cleanup, argv, cwd=Path.cwd(), log=inspect_log, timeout=20)
        deadline.call("verify native package inspection", check_native_inspection, inspect_log, raw, model, argv)
        need(retained.read_bytes() == raw, "retained package bytes changed during native inspection")
        deadline.call("retain export receipt", native.save, folder / (phase + ".json"), {
            "source_sha256": native.digest(sources[phase]), "package_sha256": sha256(raw).hexdigest(),
            "elapsed_seconds": time.monotonic() - started, "compiler_retired": True,
            "slots": runner_budget.build_slots(), "inspector": {"argv": argv, "sha256": inspector["sha256"],
                                                                 "retired": True, "exit_code": 0}})
        return
    need(phase == "capture", "unknown private proof phase")
    retained = evidence / "reader-inputs"
    retained.mkdir()
    for key in ("reader", "nw02"):
        path = Path(tools[key]["path"])
        deadline.call("copy reader input", shutil.copyfile, path, retained / path.name)
    for name in focused.RUNTIME_HEADERS:
        deadline.call("copy reader header", shutil.copyfile, scratch / "runtime/shaders/generated" / name, retained / name)
    verify_inputs(retained, bound)
    expected = deadline.call("project neutral scalar controls", reference.neutral_expected, reference.neutral_documents(ROOT))
    frames = evidence / "frames"
    frames.mkdir()
    paths = {name: evidence / "packages" / (name + ".nwp") for name in EXPORT_ARMS}
    identities = {name: native.digest(path) for name, path in paths.items()}
    for role, digest in identities.items():
        export = focused.read(evidence / "packages" / (role + ".json"))
        need(export["package_sha256"] == digest and export["compiler_retired"] is True
             and export["inspector"]["retired"] is True and export["inspector"]["exit_code"] == 0,
             "package changed after retired compiler/inspector: " + role)
    receipt = {"identity": context, "status": "capturing", "reader_sha256": tools["reader"]["sha256"],
               "sessions": [], "frames_submitted": 0, "frames_captured": 0, "cold_first_checked_seconds": {},
               "packages": identities}
    try:
        for role in CAPTURE_ARMS:
            path = paths[role]
            started = time.monotonic()
            def observed(tick, _):
                if tick == TICKS[role][0]:
                    receipt["cold_first_checked_seconds"][role] = time.monotonic() - started

            focused.command_notice("START start01 serial WARP " + role)
            native.capture_session(Path(tools["reader"]["path"]), path, TICKS[role], frames / role, receipt,
                                   cutoff, validation=True, extent=extent(role), frame_budget=FRAMES, warp_only=True,
                                   on_frame=observed)
            focused.command_notice(f"END start01 serial WARP {role} elapsed={time.monotonic()-started:.3f}s")
        receipt["comparison"] = deadline.call("compare compact authored and neutral readbacks", compare_images, frames, expected)
        receipt["status"] = "captured"
    except BaseException as exc:
        receipt.update(status="stopped", reason=str(exc))
        raise
    finally:
        native.save(evidence / "receipt.json", receipt)


def produce():
    context = focused.focused_context(SELECTOR)
    need(focused.development.selectors(os.environ["FOCUSED_TESTS_JSON"]) == [SELECTOR], "exact singleton required")
    out = ROOT / "build/pr-focused/evidence/start01"
    out.mkdir(parents=True, exist_ok=False)
    scratch = Path(mkdtemp(prefix="start01-proof-", dir=os.environ["RUNNER_TEMP"])).resolve()
    need(not scratch.is_relative_to(ROOT), "proof work must live outside source")
    stage = scratch / "evidence"
    (stage / "packages").mkdir(parents=True)

    def run(phase, slots, family, cutoff, cleanup):
        directory = scratch / ("worker-" + phase)
        directory.mkdir()
        remaining = cutoff - time.monotonic()
        need(remaining > 0, "phase expired before launch")
        owner = runner_budget.OwnedBuilds(remaining, remaining, remaining, cleanup, hard_end=cutoff + cleanup)
        argv = [sys.executable, "-B", __file__, "_windows", phase, str(scratch), str(cutoff)]
        owner.call("start01/" + phase, family, argv, cwd=directory, env=_environment(directory, slots), phase="build")

    phase = "reader"
    try:
        reserve = focused.CLEANUP_SECONDS
        work = focused.SETUP_SECONDS - reserve
        setup_owner = runner_budget.OwnedBuilds(work, work, work, reserve)
        started = time.monotonic()
        run(phase, runner_budget.hosted_build_slots(), setup_owner.family(), setup_owner.work_end, reserve)
        timings = {"setup_seconds": time.monotonic() - started}
        work = OWNER_SECONDS - CLEANUP_SECONDS
        owner = runner_budget.OwnedBuilds(work, work, work, CLEANUP_SECONDS)
        phase = "source"
        started = time.monotonic()
        cutoff = min(started + SOURCE_SECONDS, owner.work_end - SEAL_SECONDS)
        run("prepare", 1, owner.family(), cutoff, CLEANUP_SECONDS)
        tasks = [("start01/" + name, ROLE, partial(run, name, cutoff=cutoff, cleanup=CLEANUP_SECONDS)) for name in EXPORT_ARMS]
        runner_budget.run_independent_owned(tasks, owner=owner, max_workers=2).require_success()
        timings["source_seconds"] = time.monotonic() - started
        need(tree_bytes(stage) + RAW_BYTES < EXPANDED_LIMIT, "packages and frames exceed expanded proof limit")
        need(tree_bytes(scratch) + RAW_BYTES <= SCRATCH_LIMIT, "preflight scratch exceeds proof envelope")
        phase = "capture"
        started = time.monotonic()
        cutoff = min(started + CAPTURE_SECONDS, owner.work_end - SEAL_SECONDS)
        run(phase, 1, owner.family(), cutoff, CLEANUP_SECONDS)
        timings["capture_seconds"] = time.monotonic() - started
        need(tree_bytes(scratch) <= SCRATCH_LIMIT, "observed scratch exceeds proof envelope")
        phase = "seal"
        started = time.monotonic()
        terminal = focused.guard.Deadline(min(started + SEAL_SECONDS, owner.work_end), "start01 seal")
        focused.command_notice("START start01 evidence seal")
        receipt = terminal.call("read capture receipt", focused.read, stage / "receipt.json")
        terminal.call("record passed producer", native.save, stage / "receipt.json", dict(receipt, status="passed", **timings))
        need(terminal.call("account expanded proof", tree_bytes, stage) < EXPANDED_LIMIT,
             "expanded proof exceeds fixed envelope")
        terminal.call("retain producer output", shutil.copytree, stage, out, dirs_exist_ok=True)
        terminal.call("retire scratch", shutil.rmtree, scratch)
        terminal.call("seal exact observations", focused.seal, out, ROLE, context, terminal)
        need(terminal.call("account sealed observations", tree_bytes, out) <= EXPANDED_LIMIT,
             "sealed proof exceeds fixed envelope")
        focused.command_notice(f"END start01 evidence seal elapsed={time.monotonic()-started:.3f}s")
    except BaseException as exc:
        focused.command_notice(f"FAIL start01 {phase} reason={exc}")
        owner = setup_owner if phase == "reader" else owner
        stop = focused.guard.Deadline(min(owner.hard_end, time.monotonic() + CLEANUP_SECONDS), "start01 stopped custody")
        try:
            (out / payload.FILE).unlink(missing_ok=True)
            stop.call("preserve causal failure", native.save, out / "failure.json",
                      {"status": "stopped", "phase": phase, "reason": str(exc), "scratch": str(scratch) if scratch.exists() else None})
            if stage.is_dir():
                stop.call("retain partial outputs", shutil.copytree, stage, out, dirs_exist_ok=True)
        except Exception as secondary:
            exc.add_note("partial evidence recovery: " + str(secondary))
        raise


def check_compact_program(full, compact):
    width, height = COMPACT
    screen = {
        2: {"size_bytes": width*height*16},
        20: {"width": width, "height": height, "size_bytes": width*height*4},
        21: {"width": width, "height": height, "size_bytes": width*height*4},
    }
    axes = {2: width, 3: height}
    need({row.parameter_id: row.name for row in full.parameters if row.parameter_id in axes}
         == {2: "nw05.present.width", 3: "nw05.present.height"}, "unexpected present parameters")
    parameters = [replace(row, value=pack("<I", axes[row.parameter_id])) if row.parameter_id in axes else row
                  for row in full.parameters]
    need(compact.resources == [replace(row, **screen.get(row.resource_id, {})) for row in full.resources]
         and compact.parameters == parameters
         and compact.root_signatures == full.root_signatures and compact.initialization == full.initialization,
         "compact package changes more than present dimensions and resources")
    expected = list(full.frame)
    viewport, = [i for i, row in enumerate(expected) if row.opcode == "frame.set_viewport_scissor"]
    output, = [i for i, row in enumerate(expected) if row.opcode == "frame.dispatch" and row.operands[-1].value == 57]
    need(tuple(op.value for op in expected[viewport].operands) == (240, 0, 1440, 1080),
         "unexpected FHD viewport command")
    expected[viewport] = whole.ins("frame.set_viewport_scissor", *(("u32", v) for v in (48, 0, 288, 216)))
    expected[output] = whole.ins("frame.dispatch", ("u32", 48), ("u32", 27), ("u32", 1), ("shader_ref", 57))
    need(compact.frame == expected, "compact package changes more than viewport and output grid")


def program_checks(evidence, sources, replay):
    raw = {name: (evidence / "packages" / (name + ".nwp")).read_bytes() for name in EXPORT_ARMS}
    models = {name: release_package(data, name) for name, data in raw.items()}
    direct, linked = [models[name] for name in ("direct", "linked")]
    compact, isolated = [models[name] for name in COMPACT_ARMS]
    direct_leaf = direct_model(compiler.load_graph(sources["direct"]), direct)
    compact_leaf, isolated_leaf = [direct_model(compiler.load_graph(sources[name]), models[name]) for name in COMPACT_ARMS]
    master = compiler.load_graph(sources["linked"])
    film = composition.read(master)
    generated = check_raster_program(master, film, linked)
    origins = raster_role_sources(film, linked)
    direct_sha = native.digest(sources["direct"])
    linked_slots = [slot for slot, owner in origins.items() if owner == [[3, direct_sha], [6, direct_sha], [9, direct_sha]]]
    overlay, = [slot for slot, owner in origins.items() if not owner]
    need(len(linked_slots) == len(direct.shaders) == len(compact.shaders) == len(isolated.shaders) == 57
         and len(generated) == 284 and generated[overlay-1].entry_point == "FilmCompose", "authored replay selector differs")
    cue_rows = []
    for (ordinal, start, end, local_start), local_tick, master_tick in zip(CUES, LOCAL_TICKS, MASTER_TICKS, strict=True):
        cue = film.clips[ordinal]
        need((cue.start, cue.end, cue.local_start) == (start, end, local_start)
             and start <= master_tick < end and local_start + master_tick - start == local_tick,
             "FHD master cue does not select the observed compact tick")
        cue_rows.append({"ordinal": ordinal, "local_tick": local_tick, "master_tick": master_tick})
    check_compact_program(direct, compact)
    for key in ("resources", "parameters", "root_signatures", "initialization", "frame"):
        need(getattr(compact, key) == getattr(isolated, key), "isolated actor changes a nonshader record")

    def role(package_role, source_role):
        return replay.verify(hlsl=source_role.hlsl, slot=package_role.shader_id, actual_dxil=package_role.blob,
                             entry_point=source_role.entry_point, target=source_role.target, family=source_role.family,
                             thread_group=source_role.thread_group)

    rows, extent_changed, isolated_changed = [], [], []
    for slot, direct_rec, ordinary, small_rec, small_source, isolated_rec, diagnostic in zip(
            linked_slots, direct.shaders, direct_leaf.shaders, compact.shaders, compact_leaf.shaders,
            isolated.shaders, isolated_leaf.shaders, strict=True):
        related = linked.shaders[slot-1]
        source = ordinary.generated
        need(generated[slot-1].hlsl_sha256 == source.hlsl_sha256 and related.blob == direct_rec.blob,
             "relocated start01 role differs from authenticated direct shader")
        rows.append({"direct_slot": direct_rec.shader_id, "linked_slot": slot,
                     "entry": source.entry_point, "hlsl_sha256": source.hlsl_sha256, **role(direct_rec, source)})
        if source.hlsl_sha256 == small_source.generated.hlsl_sha256:
            need(small_rec.blob == direct_rec.blob, "compact extent changes a shared role byte")
        else:
            need(small_rec.blob != direct_rec.blob, "extent-dependent role has identical observed shader")
            extent_changed.append({"slot": small_rec.shader_id, **role(small_rec, small_source.generated)})
        if small_source.generated.hlsl_sha256 == diagnostic.generated.hlsl_sha256:
            need(isolated_rec.blob == small_rec.blob, "isolated scene changes an unrelated blob")
        else:
            need(isolated_rec.blob != small_rec.blob, "isolated actor has identical observed shader")
            isolated_changed.append({"slot": isolated_rec.shader_id, **role(isolated_rec, diagnostic.generated)})
    need([row["slot"] for row in extent_changed] == [51, 57], "compact shader delta changes more than seed/output")
    need([row["slot"] for row in isolated_changed] == [43, 45], "isolated shader delta changes more than actor VS")
    compositor = role(linked.shaders[overlay-1], generated[overlay-1])
    neutral_models = {name: models[name] for name in reference.NEUTRAL}
    neutral_leaves = {name: direct_model(compiler.load_graph(sources[name]), model)
                      for name,model in neutral_models.items()}
    pair = neutral_models["pair"]
    neutral_rows = []
    for name in reference.NEUTRAL:
        current = neutral_models[name]
        need(len(current.shaders) == 13, "neutral role count differs")
        for key in ("resources", "parameters", "root_signatures", "initialization", "frame"):
            need(getattr(current,key) == getattr(pair,key), "neutral edit changed a nonshader record")
        changed = [a.shader_id for a,b in zip(current.shaders,pair.shaders,strict=True) if a.blob != b.blob]
        need(changed == ([] if name=="pair" else [9,11]), "neutral gain edit changes unexpected roles")
        for record,expected in zip(current.shaders,neutral_leaves[name].shaders,strict=True):
            neutral_rows.append(dict(arm=name, slot=record.shader_id, **role(record,expected.generated)))
    donor = neutral_models["a-only"].shaders[8]
    try:
        role(donor, neutral_leaves["pair"].shaders[8].generated)
    except ValueError as exc:
        need("differs from independently compiled program" in str(exc), "unexpected donor error")
    else:
        raise ValueError("start01 proof: accepted valid foreign actor shader")
    need(replay.tooling.metrics()["matched_slots"] == 101, "incomplete selected replay")
    return {"packages": {k: sha256(value).hexdigest() for k, value in raw.items()}, "selected_roles": rows,
            "film_compose": compositor, "compact_extent_roles": extent_changed, "isolated_changed_roles": isolated_changed,
            "neutral_roles": neutral_rows, "offline_cue_ticks": cue_rows, "valid_donor_rejected": True,
            "replay": replay.tooling.metrics()}


def receive_worker(evidence, focused_receipt, expected, archive, scratch, cutoff):
    deadline = focused.guard.Deadline(cutoff, "start01 independent reception")
    keys = {"repository", "run_id", "run_attempt", "source_sha", "head_sha", "base_sha", "pr_number", "source_ref"}
    need(set(expected) == keys, "complete expected focused identity required")
    context = deadline.call("authenticate attempt", focused.receive, evidence, focused_receipt, ROLE, SELECTOR, expected)
    selected = focused.read(focused_receipt)
    need(tree_bytes(evidence) <= EXPANDED_LIMIT, "received proof exceeds fixed envelope")
    need(selected["requested"] == selected["collected"] == [SELECTOR] and set(selected["results"]) == {SELECTOR}
         and {p.name for p in evidence.iterdir()}
         == {payload.FILE, "receipt.json", "packages", "frames", "reader", "reader-inputs", "inspector"}
         and {p.name for p in (evidence / "frames").iterdir()} == set(CAPTURE_ARMS)
         and {p.name for p in (evidence / "packages").iterdir()}
         == {arm+suffix for arm in EXPORT_ARMS for suffix in (".nwp", ".log", ".json", ".inspect.log")},
         "unexpected focused collection or evidence inventory")
    staged = scratch / "source"
    staged.mkdir()
    sources = deadline.call("derive frozen source arms", inputs, staged)
    neutral = deadline.call("independently project the neutral controls", reference.neutral_expected, reference.neutral_documents(ROOT))
    bound, _ = deadline.call("authenticate ordinary reader", focused.verify_setup, evidence / "reader", context,
                            extra_inputs=INPUTS)
    verify_inputs(evidence / "reader-inputs", bound)
    inspector = deadline.call("authenticate stock C++ inspector", verify_inspector, evidence / "inspector", bound, context)
    receipt = focused.read(evidence / "receipt.json")
    need(receipt["identity"] == context and receipt["status"] == "passed" and
         receipt["reader_sha256"] == bound["tools"]["reader"]["sha256"] and
         0 < receipt["setup_seconds"] <= focused.SETUP_SECONDS and
         0 < receipt["source_seconds"] <= SOURCE_SECONDS and 0 < receipt["capture_seconds"] <= CAPTURE_SECONDS and
         receipt["source_seconds"] + receipt["capture_seconds"] < OWNER_SECONDS - CLEANUP_SECONDS,
         "foreign producer or exceeded source/frame budgets")
    package_dir = evidence / "packages"
    producer = PureWindowsPath(inspector["path"]).parent.parent / "evidence/packages"
    for arm, source in sources.items():
        row = focused.read(package_dir / (arm + ".json"))
        argv = [inspector["path"], "inspect", str(producer / (arm + ".nwp"))]
        raw = (package_dir / (arm + ".nwp")).read_bytes()
        need(row["source_sha256"] == native.digest(source) and row["package_sha256"] == receipt["packages"][arm]
             == sha256(raw).hexdigest()
             and row["compiler_retired"] is True and type(row["slots"]) is int and row["slots"] > 0
             and 0 < row["elapsed_seconds"] <= SOURCE_SECONDS, "foreign export arms")
        need(row["inspector"] == {"argv": argv, "sha256": inspector["sha256"], "retired": True, "exit_code": 0}
             and type(row["inspector"]["exit_code"]) is int, "foreign inspector invocation or lifecycle")
        deadline.call("check Windows C++ package output for " + arm, check_native_inspection,
                      package_dir / (arm + ".inspect.log"), raw, release_package(raw, arm), argv)
    deadline.call("verify native capture sessions", check_sessions, evidence / "frames", receipt, bound)
    comparison = deadline.call("independently compare frames", compare_images, evidence / "frames", neutral)
    portable = deadline.call("independently open exact Windows bytes in portable C++", verify_portable_packages,
                             package_dir, scratch, deadline)
    with shared_replay_archive(scratch / "dxc.tar.gz", owned_group=True), SolidSurfaceReplay(
            archive=archive, expires=cutoff) as tooling:
        result = program_checks(evidence, sources, RasterShaderReplay(tooling))
    need(result["packages"] == receipt["packages"] and comparison == receipt["comparison"], "producer or package replay differs")
    deadline.call("record independent reception", native.save, scratch / "result.json",
                  dict(result, status="passed", identity=context, comparison=comparison,
                       windows_inspector_sha256=inspector["sha256"], portable_cpp=portable,
                       cold_first_checked_seconds=receipt["cold_first_checked_seconds"]))


def receive(evidence, receipt, expected, archive, output):
    output.mkdir(exist_ok=False, parents=True)
    scratch = Path(mkdtemp(prefix="start01-receive-")).resolve()
    need(not scratch.is_relative_to(ROOT), "receiver work must live outside source")
    owner = LinuxOwner(510, 90)
    argv = [sys.executable, "-B", __file__, "_receive", str(evidence), str(receipt), str(expected),
            str(archive), str(scratch), str(owner.work_end)]
    started = time.monotonic()
    state = {"status": "stopped", "scratch": str(scratch)}
    try:
        owner.run([Command("start01-independent-receiver", argv, scratch, _environment(scratch, 1), 510)], workers=1)
        terminal = focused.guard.Deadline(owner.hard_end, "start01 receiver retirement")
        terminal.call("retain independently verified result", shutil.copyfile, scratch / "result.json", output / "result.json")
        terminal.call("retire receiver scratch", shutil.rmtree, scratch)
        state = {"status": "passed", "owners_retired": True, "result_sha256": native.digest(output / "result.json")}
    except BaseException as exc:
        state["reason"] = str(exc)
        raise
    finally:
        native.save(output / "owner.json", dict(state, elapsed_seconds=time.monotonic()-started))


def main():
    parser = ArgumentParser(description=__doc__)
    roles = parser.add_subparsers(dest="mode", required=True)
    windows = roles.add_parser("_windows")
    windows.add_argument("phase", choices=("reader", "prepare", *EXPORT_ARMS, "capture"))
    windows.add_argument("scratch", type=Path)
    windows.add_argument("cutoff", type=float)
    for command in ("verify", "_receive"):
        receiver = roles.add_parser(command)
        for member in ("evidence", "receipt", "expected", "archive", "output"):
            receiver.add_argument(member, type=lambda s: Path(s).resolve())
        if command == "_receive":
            receiver.add_argument("cutoff", type=float)
    args = parser.parse_args()
    if args.mode == "_windows":
        worker(args.phase, args.scratch, args.cutoff)
    elif args.mode == "verify":
        receive(args.evidence, args.receipt, args.expected, args.archive, args.output)
    else:
        receive_worker(args.evidence, args.receipt, focused.read(args.expected), args.archive, args.output, args.cutoff)


if __name__ == "__main__":
    main()
