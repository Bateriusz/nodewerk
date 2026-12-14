"""Disposable FHD start02 observation and independent source/package receiver."""

from argparse import ArgumentParser
from functools import partial
from hashlib import sha256
import json
import os
from pathlib import Path, PureWindowsPath
import shutil
from struct import iter_unpack, pack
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


SELECTOR = "tests/pr_focused/start02_check.py::test_start02_candidate_actor_and_linked_cues"
ROLE = "focused-start02-source-adoption-v1"
PLAN = "ci/pr-focused/start02/inputs.json"
PLAN_SHA = "b1d5eef2eefb167d630caa37e5a2f78403127cb4573ba8e6c74e2c675235e013"
SOURCE = "samples/candytron"
INPUTS = (SOURCE, PLAN, SELECTOR.split("::")[0], "tools/ci/pr_focused/start02_native.py")
DIRECT_SHA = "dec22e042d66738bdcf37e64931238ca58bd2564c4d6201a0361deb00fe6c2b1"
MASTER_SHA = "316aec2f27123b4bdef0380e7d26a48c4582e6d7b491fba0e62a35f19516ad74"
ARMS = ("direct", "linked", "isolated")
EXPORT_ARMS = ("linked", "direct", "isolated")
FHD = (1920, 1080)
TICKS = {"direct": (174541, 359992), "linked": (1396332, 1930866), "isolated": (174541, 359992)}
PIN = "1.8.2407.7"
SOURCE_SECONDS, SEAL_SECONDS, CLEANUP_SECONDS = 150, 20, 30
OWNER_SECONDS, CAPTURE_SECONDS = 420, 330


def need(condition, reason):
    if not condition:
        raise ValueError("start02 proof: " + reason)


def inputs(scratch):
    need(native.digest(ROOT / PLAN) == PLAN_SHA, "frozen visibility inputs changed")
    plan = focused.read(ROOT / PLAN)
    child, master = (ROOT / SOURCE / name for name in ("start02.nwgraph", "candytron.nwgraph"))
    need(native.digest(child) == DIRECT_SHA and native.digest(master) == MASTER_SHA,
         "foreign authored child or master")
    diagnostic = compiler.load_graph(child)
    actor = diagnostic.nodes["actor_scene"]
    motion = json.loads(actor.params["transforms"][0])
    motion["stages"].append({"scale": [1, 1, 1], "rotation_turns": [0, 0, 0],
                             "translation": plan["isolated_actor_shift"], "tracks": []})
    actor.params["transforms"] = [json.dumps(motion, separators=(",", ":"))]
    source = compiler.emit_semantic_graph_text(diagnostic).encode()
    need(sha256(source).hexdigest() == plan["diagnostic_source_sha256"], "isolated input differs")
    isolated = scratch / "isolated-start02.nwgraph"
    isolated.write_bytes(source)
    return plan, {"direct": child, "linked": master, "isolated": isolated}


def compare_images(directory, plan):
    need(plan["ordinary_session_frame_wait_ms"] == 5000 and plan["render_extent"] == list(FHD),
         "frozen capture mode differs")
    width, height = FHD
    left, top, content_width, content_height = plan["viewport"]
    need((left, top, content_width, content_height) == (240, 0, 1440, 1080), "viewport changed")
    black_bar = pack("<4f", 0., 0., 0., 1.) * left
    stride = width * 16
    result = []
    for local, master in zip(TICKS["direct"], TICKS["linked"], strict=True):
        def image(role, tick):
            path = directory / role / f"tick_{tick}.rgba32f"
            need(path.stat().st_size == stride * height, "wrong FHD frame byte count")
            return path.read_bytes()

        direct, linked, isolated = image("direct", local), image("linked", master), image("isolated", local)
        need(direct == linked, "linked pixels differ at master tick " + str(master))
        need(any(r > 0 or g > 0 or b > 0 for r, g, b, _ in iter_unpack("<4f", direct)),
             "black authored frame at positive source tick " + str(local))
        for value in (direct, isolated):
            need(all(value[y*stride:y*stride+len(black_bar)] == black_bar and
                     value[(y+1)*stride-len(black_bar):(y+1)*stride] == black_bar for y in range(height)),
                 "FHD viewport bars differ")
        chosen = plan["ticks"][str(local)]
        spans = plan["mask_row_spans"][chosen["mask_sha256"]]
        need(chosen["master_tick"] == master and
             sha256(json.dumps(spans, separators=(",", ":")).encode()).hexdigest() == chosen["mask_sha256"],
             "wrong mask for selected source tick")
        edge = plan["cell_edge"]
        peak = count = pixels = 0
        for y, start, stop in spans:
            need(top <= y < y+edge <= height and left <= start < stop <= left+content_width,
                 "mask extends outside the viewport")
            for row in range(y, y+edge):
                begin, end = row*stride+start*16, row*stride+stop*16
                for a, b in zip(iter_unpack("<4f", direct[begin:end]),
                                iter_unpack("<4f", isolated[begin:end]), strict=True):
                    delta = max(abs(round(x*255)-round(y*255)) for x,y in zip(a[:3],b[:3],strict=True))
                    peak = max(peak, delta)
                    count += delta >= 2
                    pixels += 1
        need(pixels == 720640 and peak >= 4 and count >= 256, "actor contrast is below the frozen gate")
        result.append({"local_tick": local, "master_tick": master, "direct_linked_sha256": sha256(direct).hexdigest(),
                       "isolated_sha256": sha256(isolated).hexdigest(), "interior_pixels": pixels,
                       "peak_rgb8_delta": peak, "pixels_with_two_code_delta": count})
    return result


def check_sessions(frames, receipt, bound):
    need(receipt["frames_submitted"] == receipt["frames_captured"] == 6 and len(receipt["sessions"]) == 3,
         "wrong frozen frame/session count")
    reader = PureWindowsPath(bound["tools"]["reader"]["path"])
    need(reader.is_absolute() and reader.name == "nodewerk-studio-preview.exe"
         and reader.parent.name == "reader-evidence-reader-build", "wrong authenticated reader path")
    # The stock reader build and evidence directories are siblings on the
    # producer. The receiver's extracted paths do not describe that invocation.
    producer = reader.parent.parent / "evidence"
    for role, session in zip(ARMS, receipt["sessions"], strict=True):
        ticks = TICKS[role]
        directory = producer / "frames" / role
        package = producer / "packages" / (role + ".nwp")
        command = [str(reader), "--package", str(package), "--session", "--allow-software-adapter",
                   "--width", str(FHD[0]), "--height", str(FHD[1]), "--stats-json", str(directory / "stats.json"),
                   "--capture-dir", str(directory), "--validation", "--software-adapter-only"]
        need(session["command"] == command and "offline_frame_wait_ms" not in session,
             "foreign native command for " + role)
        need([capture["file"] for capture in session["captures"]] ==
             [str(directory / f"tick_{tick}.rgba32f") for tick in ticks], "foreign capture path for " + role)
        cold = receipt["cold_first_checked_seconds"][role]
        need(session["return_code"] == 0 and type(cold) in (int, float) and 0 < cold <= CAPTURE_SECONDS,
             "invalid cold-frame or return receipt for " + role)
    for role, session in zip(ARMS, receipt["sessions"], strict=True):
        ticks = TICKS[role]
        digest = receipt["packages"][role]
        require_session(frames / role, session, original=digest, final=digest, extent=FHD, ticks=ticks,
                        filenames=tuple(f"tick_{tick}.rgba32f" for tick in ticks), adapter=receipt["adapter"])


def worker(phase, scratch, cutoff):
    context = focused.focused_context(SELECTOR)
    evidence = scratch / "evidence"
    deadline = focused.guard.Deadline(cutoff, "start02 " + phase)
    native._command_deadline = cutoff
    if phase == "reader":
        focused.build_reader(evidence / "reader", scratch, context, extra_inputs=INPUTS,
                             expires=cutoff + focused.CLEANUP_SECONDS)
        return
    bound = focused.read(evidence / "reader/setup.json")
    need(bound["identity"] == context, "foreign reader predecessor")
    tools = bound["tools"]
    focused.guard.verify_tools(tools, deadline)
    if phase in ARMS:
        started = time.monotonic()
        staged = scratch / ("inputs-" + phase)
        staged.mkdir()
        _, sources = deadline.call("materialize authenticated scene control", inputs, staged)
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
        cleanup = focused.guard.Deadline(cutoff + CLEANUP_SECONDS, "start02 export retirement")
        focused.setup_command(deadline, cleanup, args, cwd=Path.cwd(), env=env,
                              log=folder / (phase + ".log"), timeout=SOURCE_SECONDS)
        package = nwp.decode_package(path.read_bytes(), allow_dev=False)
        need(package.capability.toolchain_identity == "dxc:" + PIN, "foreign DXC export")
        deadline.call("retain package", shutil.copyfile, path, folder / path.name)
        deadline.call("retain export receipt", native.save, folder / (phase + ".json"), {
            "source_sha256": native.digest(sources[phase]), "package_sha256": native.digest(path),
            "elapsed_seconds": time.monotonic() - started, "compiler_retired": True,
            "slots": runner_budget.build_slots()})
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
    plan = focused.read(ROOT / PLAN)
    frames = evidence / "frames"
    frames.mkdir()
    paths = {name: evidence / "packages" / (name + ".nwp") for name in ARMS}
    receipt = {"identity": context, "status": "capturing", "reader_sha256": tools["reader"]["sha256"],
               "sessions": [], "frames_submitted": 0, "frames_captured": 0, "cold_first_checked_seconds": {},
               "packages": {name: native.digest(path) for name, path in paths.items()}}
    try:
        for role, path in paths.items():
            started = time.monotonic()
            def observed(tick, _):
                if tick == TICKS[role][0]:
                    receipt["cold_first_checked_seconds"][role] = time.monotonic() - started

            focused.command_notice("START start02 serial WARP " + role)
            native.capture_session(Path(tools["reader"]["path"]), path, TICKS[role], frames / role, receipt,
                                   cutoff, validation=True, extent=FHD, frame_budget=6, warp_only=True,
                                   on_frame=observed)
            focused.command_notice(f"END start02 serial WARP {role} elapsed={time.monotonic()-started:.3f}s")
        receipt["comparison"] = deadline.call("compare FHD cue pairs and calibrated actor", compare_images, frames, plan)
        receipt["status"] = "captured"
    except BaseException as exc:
        receipt.update(status="stopped", reason=str(exc))
        raise
    finally:
        native.save(evidence / "receipt.json", receipt)


def produce():
    context = focused.focused_context(SELECTOR)
    need(focused.development.selectors(os.environ["FOCUSED_TESTS_JSON"]) == [SELECTOR], "exact singleton required")
    out = ROOT / "build/pr-focused/evidence/start02"
    out.mkdir(parents=True, exist_ok=False)
    scratch = Path(mkdtemp(prefix="start02-proof-", dir=os.environ["RUNNER_TEMP"])).resolve()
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
        owner.call("start02/" + phase, family, argv, cwd=directory, env=_environment(directory, slots), phase="build")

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
        tasks = [("start02/" + name, ROLE, partial(run, name, cutoff=cutoff, cleanup=CLEANUP_SECONDS)) for name in EXPORT_ARMS]
        runner_budget.run_independent_owned(tasks, owner=owner, max_workers=2).require_success()
        timings["source_seconds"] = time.monotonic() - started
        phase = "capture"
        started = time.monotonic()
        cutoff = min(started + CAPTURE_SECONDS, owner.work_end - SEAL_SECONDS)
        run(phase, 1, owner.family(), cutoff, CLEANUP_SECONDS)
        timings["capture_seconds"] = time.monotonic() - started
        phase = "seal"
        started = time.monotonic()
        terminal = focused.guard.Deadline(min(started + SEAL_SECONDS, owner.work_end), "start02 seal")
        focused.command_notice("START start02 evidence seal")
        receipt = terminal.call("read capture receipt", focused.read, stage / "receipt.json")
        terminal.call("record passed producer", native.save, stage / "receipt.json", dict(receipt, status="passed", **timings))
        terminal.call("retain producer output", shutil.copytree, stage, out, dirs_exist_ok=True)
        terminal.call("retire scratch", shutil.rmtree, scratch)
        terminal.call("seal exact observations", focused.seal, out, ROLE, context, terminal)
        focused.command_notice(f"END start02 evidence seal elapsed={time.monotonic()-started:.3f}s")
    except BaseException as exc:
        focused.command_notice(f"FAIL start02 {phase} reason={exc}")
        owner = setup_owner if phase == "reader" else owner
        stop = focused.guard.Deadline(min(owner.hard_end, time.monotonic() + CLEANUP_SECONDS), "start02 stopped custody")
        try:
            (out / payload.FILE).unlink(missing_ok=True)
            stop.call("preserve causal failure", native.save, out / "failure.json",
                      {"status": "stopped", "phase": phase, "reason": str(exc), "scratch": str(scratch) if scratch.exists() else None})
            if stage.is_dir():
                stop.call("retain partial outputs", shutil.copytree, stage, out, dirs_exist_ok=True)
        except Exception as secondary:
            exc.add_note("partial evidence recovery: " + str(secondary))
        raise


def program_checks(evidence, sources, replay):
    raw = {name: (evidence / "packages" / (name + ".nwp")).read_bytes() for name in ARMS}
    models = {name: nwp.decode_package(data, allow_dev=False) for name, data in raw.items()}
    for name, model in models.items():
        need(model.capability.toolchain_identity == "dxc:" + PIN and nwp.encode_package(model) == raw[name],
             "foreign or noncanonical authored package")
    direct, linked, isolated = [models[name] for name in ARMS]
    direct_leaf = direct_model(compiler.load_graph(sources["direct"]), direct)
    isolated_leaf = direct_model(compiler.load_graph(sources["isolated"]), isolated)
    master = compiler.load_graph(sources["linked"])
    film = composition.read(master)
    generated = check_raster_program(master, film, linked)
    origins = raster_role_sources(film, linked)
    linked_slots = [slot for slot, owner in origins.items() if owner == [[4, DIRECT_SHA], [11, DIRECT_SHA]]]
    overlay, = [slot for slot, owner in origins.items() if not owner]
    need(len(linked_slots) == len(direct.shaders) == len(isolated.shaders) == 57
         and generated[overlay-1].entry_point == "FilmCompose", "authored replay selector differs")
    for key in ("resources", "parameters", "root_signatures", "initialization", "frame"):
        need(getattr(direct, key) == getattr(isolated, key), "isolated actor changes a nonshader record")

    def role(package_role, source_role):
        return replay.verify(hlsl=source_role.hlsl, slot=package_role.shader_id, actual_dxil=package_role.blob,
                             entry_point=source_role.entry_point, target=source_role.target, family=source_role.family,
                             thread_group=source_role.thread_group)

    rows = []
    isolated_changed = []
    for slot, direct_rec, ordinary, isolated_rec, diagnostic in zip(linked_slots, direct.shaders, direct_leaf.shaders,
                                                                   isolated.shaders, isolated_leaf.shaders, strict=True):
        related = linked.shaders[slot-1]
        source = ordinary.generated
        need(generated[slot-1].hlsl_sha256 == source.hlsl_sha256 and related.blob == direct_rec.blob,
             "relocated start02 role differs from authenticated direct shader")
        rows.append({"direct_slot": direct_rec.shader_id, "linked_slot": slot,
                     "entry": source.entry_point, "hlsl_sha256": source.hlsl_sha256, **role(direct_rec, source)})
        if ordinary.generated.hlsl_sha256 == diagnostic.generated.hlsl_sha256:
            need(isolated_rec.blob == direct_rec.blob, "isolated scene changes an unrelated blob")
        else:
            need(isolated_rec.blob != direct_rec.blob, "isolated actor has identical observed shader")
            isolated_changed.append({"slot": isolated_rec.shader_id, **role(isolated_rec, diagnostic.generated)})
    need([row["slot"] for row in isolated_changed] == [43, 45], "isolated shader delta changes more than actor VS")
    compositor = role(linked.shaders[overlay-1], generated[overlay-1])
    donor = isolated.shaders[42]
    try:
        role(donor, direct_leaf.shaders[42].generated)
    except ValueError as exc:
        need("differs from independently compiled program" in str(exc), "unexpected donor error")
    else:
        raise ValueError("start02 proof: accepted valid foreign actor shader")
    need(replay.tooling.metrics()["matched_slots"] == 60, "incomplete selected replay")
    return {"packages": {k: sha256(value).hexdigest() for k, value in raw.items()}, "selected_roles": rows,
            "film_compose": compositor, "isolated_changed_roles": isolated_changed, "valid_donor_rejected": True,
            "replay": replay.tooling.metrics()}


def receive_worker(evidence, focused_receipt, expected, archive, scratch, cutoff):
    deadline = focused.guard.Deadline(cutoff, "start02 independent reception")
    keys = {"repository", "run_id", "run_attempt", "source_sha", "head_sha", "base_sha", "pr_number", "source_ref"}
    need(set(expected) == keys, "complete expected focused identity required")
    context = deadline.call("authenticate attempt", focused.receive, evidence, focused_receipt, ROLE, SELECTOR, expected)
    selected = focused.read(focused_receipt)
    need(selected["requested"] == selected["collected"] == [SELECTOR] and set(selected["results"]) == {SELECTOR}
         and {p.name for p in evidence.iterdir()} == {payload.FILE, "receipt.json", "packages", "frames", "reader", "reader-inputs"}
         and {p.name for p in (evidence / "frames").iterdir()} == set(ARMS)
         and {p.name for p in (evidence / "packages").iterdir()} == {arm+suffix for arm in ARMS for suffix in (".nwp", ".log", ".json")},
         "unexpected focused collection or evidence inventory")
    staged = scratch / "source"
    staged.mkdir()
    plan, sources = deadline.call("derive frozen source arms", inputs, staged)
    bound, _ = deadline.call("authenticate ordinary reader", focused.verify_setup, evidence / "reader", context,
                            extra_inputs=INPUTS)
    verify_inputs(evidence / "reader-inputs", bound)
    receipt = focused.read(evidence / "receipt.json")
    need(receipt["identity"] == context and receipt["status"] == "passed" and
         receipt["reader_sha256"] == bound["tools"]["reader"]["sha256"] and
         0 < receipt["setup_seconds"] <= focused.SETUP_SECONDS and
         0 < receipt["source_seconds"] <= SOURCE_SECONDS and 0 < receipt["capture_seconds"] <= CAPTURE_SECONDS and
         receipt["source_seconds"] + receipt["capture_seconds"] < OWNER_SECONDS - CLEANUP_SECONDS,
         "foreign producer or exceeded source/frame budgets")
    for arm, source in sources.items():
        row = focused.read(evidence / "packages" / (arm + ".json"))
        need(row["source_sha256"] == native.digest(source) and row["package_sha256"] == receipt["packages"][arm]
             and row["compiler_retired"] is True and type(row["slots"]) is int and row["slots"] > 0
             and 0 < row["elapsed_seconds"] <= SOURCE_SECONDS, "foreign export arms")
    deadline.call("verify native capture sessions", check_sessions, evidence / "frames", receipt, bound)
    comparison = deadline.call("independently compare frames", compare_images, evidence / "frames", plan)
    with shared_replay_archive(scratch / "dxc.tar.gz", owned_group=True), SolidSurfaceReplay(
            archive=archive, expires=cutoff) as tooling:
        result = program_checks(evidence, sources, RasterShaderReplay(tooling))
    need(result["packages"] == receipt["packages"] and comparison == receipt["comparison"], "producer or package replay differs")
    deadline.call("record independent reception", native.save, scratch / "result.json",
                  dict(result, status="passed", identity=context, comparison=comparison,
                       cold_first_checked_seconds=receipt["cold_first_checked_seconds"]))


def receive(evidence, receipt, expected, archive, output):
    output.mkdir(exist_ok=False, parents=True)
    scratch = Path(mkdtemp(prefix="start02-receive-")).resolve()
    need(not scratch.is_relative_to(ROOT), "receiver work must live outside source")
    owner = LinuxOwner(510, 90)
    argv = [sys.executable, "-B", __file__, "_receive", str(evidence), str(receipt), str(expected),
            str(archive), str(scratch), str(owner.work_end)]
    started = time.monotonic()
    state = {"status": "stopped", "scratch": str(scratch)}
    try:
        owner.run([Command("start02-independent-receiver", argv, scratch, _environment(scratch, 1), 510)], workers=1)
        terminal = focused.guard.Deadline(owner.hard_end, "start02 receiver retirement")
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
    windows.add_argument("phase", choices=("reader", *ARMS, "capture"))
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
