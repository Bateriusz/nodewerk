"""Explicit current Babe adoption proof, parallel exports and serial Common captures."""

import argparse
from dataclasses import replace
from functools import partial
import json
import os
from pathlib import Path
import shutil
from struct import iter_unpack
import sys
from tempfile import mkdtemp
import time

import bunt_film_native as capture
import bunt_raster_native as native
import focused_native_setup as setup
from linux_owned import Command, LinuxOwner
import native_wait_observation as waits
import nw03_compiler as compiler
import nw20_whole_film as whole
import nwp_package as nwp
import nwp_raster_cage as cage
import payload
from raster_shader_verify import RasterShaderReplay
from release_sample_delivery import check_raster_program, raster_program_rows
import runner_budget
from screen_layer_subtract_native import owned_environment, verify_reader_inputs
from solid_surface_shader_verify import SolidSurfaceReplay, shared_replay_archive
import start004_actor_native as actor
import start004_focused as focused
import start004_projection_native as historical


ROOT, EXTENT, need = actor.ROOT, historical.FHD, actor.need
SELECTOR = "tests/test_ci_start004_actor_journal.py::test_current_start004_cage_windows"
ROLE = "focused-start004-indexed-cage-v1"
EVIDENCE = "start004-indexed-cage"
TICKS = {"before": (174541,), "direct": actor.DIRECT_TICKS, "linked": actor.LINKED_TICKS[:3]}
CROP = (640, 220, 1280, 920)
FRAMES = sum(map(len, TICKS.values()))
RAW_BYTES = FRAMES * EXTENT[0] * EXTENT[1] * 16
RECEIVE_SECONDS = focused.ACTOR_RECEIVE_SECONDS
PIN = "1.8.2407.7"


def stage(scratch, context):
    from production_distribution import stage_sources

    target = actor.current_target(context["source_sha"], context["tree"])
    shipping = scratch / "shipping"
    stage_sources(ROOT, target, shipping)
    master, film = actor.current_film(target, shipping)
    for (begin, end, origin, _, _), current_tick, direct_tick in zip(
            historical.CUTS, TICKS["linked"], TICKS["direct"], strict=True):
        need(begin <= current_tick < end and origin + current_tick - begin == direct_tick,
             "native ticks no longer address the exact actor cue")
    baseline = scratch / "before.nwgraph"
    raw = actor.frozen_actor_source()
    actor.adopted_graph(raw)
    baseline.write_bytes(raw)
    return {"before": baseline, "direct": shipping / "source" / historical.STOCK,
            "linked": shipping / "source" / historical.MASTER}, master, film


def frame_record(tick, path, elapsed, stats):
    snapshot = path.with_suffix(".stats.json")
    shutil.copyfile(path.parent / "stats.json", snapshot)
    item = native.scan_capture(path, extent=EXTENT, linear_rgb=True)
    item.pop("file")
    return {**item, "elapsed_ms": elapsed, "stats_sha256": native.digest(snapshot)}


def images(folder):
    def open_frame(role, tick):
        raw = (folder / role / f"tick_{tick}.rgba32f").read_bytes()
        need(len(raw) == RAW_BYTES // FRAMES, "invalid FHD capture length")
        return raw

    matching = []
    for direct, linked in zip(TICKS["direct"], TICKS["linked"], strict=True):
        raw = open_frame("direct", direct)
        need(raw == open_frame("linked", linked), "direct and linked actor pixels differ")
        matching.append({"direct": direct, "linked": linked, "sha256": historical.sha(raw)})
    before = open_frame("before", TICKS["before"][0])
    after = open_frame("direct", TICKS["direct"][0])
    x0, y0, x1, y1 = CROP
    changed = inside = 0
    peak = crop_peak = 0.
    left, top, right, bottom = EXTENT[0], EXTENT[1], 0, 0
    for index, (old, new) in enumerate(zip(iter_unpack("<4f", before), iter_unpack("<4f", after), strict=True)):
        if old == new:
            continue
        delta = max(abs(min(1., max(0., a)) - min(1., max(0., b))) for a, b in zip(old[:3], new[:3], strict=True))
        if delta == 0:
            continue
        y, x = divmod(index, EXTENT[0])
        changed += 1
        peak = max(peak, delta)
        left, top, right, bottom = min(left, x), min(top, y), max(right, x+1), max(bottom, y+1)
        if x0 <= x < x1 and y0 <= y < y1:
            inside += 1
            crop_peak = max(crop_peak, delta)
    need(inside > 0 and crop_peak >= 1/255, "stock v4 and source-cage v5 do not differ visibly in the actor crop")
    return {"direct_linked": matching, "changed_pixels": changed, "crop_changed_pixels": inside,
            "peak_display_rgb": peak, "crop_peak_display_rgb": crop_peak,
            "changed_bounds": [left, top, right, bottom], "crop": list(CROP)}


def verify_frames(folder, report, packages):
    need(report["frames_submitted"] == report["frames_captured"] == FRAMES == 7
         and report["adapter"]["adapter_is_software"] is True, "wrong Common software observation scope")
    total = 0
    for (role, ticks), session in zip(TICKS.items(), report["sessions"], strict=True):
        path = folder / role
        expected = {"stats.json", "stderr.log", "commands.jsonl"} | {
            name for tick in ticks for name in (f"tick_{tick}.rgba32f", f"tick_{tick}.stats.json")}
        need({p.name for p in path.iterdir()} == expected, "wrong actor capture files: " + role)
        focused.verify_session(path, session, ticks, report["adapter"], packages[role], EXTENT)
        journal = (path / "commands.jsonl").read_bytes()
        pending, acks, submitted = waits._command_state(journal, {role: ticks}, packages[role], (path / "stderr.log").stat().st_size)
        need(pending is None and tuple(acks) == ticks and submitted == len(ticks)
             and len(journal.splitlines()) == 2*len(ticks) + 2
             and json.loads(journal.splitlines()[-1]) == {"event": "quit", "kind": "normal"}, "wrong capture intent journal")
        for count, (tick, recorded) in enumerate(zip(ticks, session["captures"], strict=True), 1):
            frame = path / f"tick_{tick}.rgba32f"
            stats = path / f"tick_{tick}.stats.json"
            capture.readback_stats(stats, report["adapter"], packages[role], count,
                                   offline_frame_wait_ms=5000, extent=EXTENT)
            actual = native.scan_capture(frame, extent=EXTENT, linear_rgb=True)
            actual.pop("file")
            elapsed = recorded["elapsed_ms"]
            need(actual["nonblack_pixels"] > 0 and type(elapsed) is int and 0 <= elapsed <= session["elapsed_ms"]
                 and recorded == {"tick": tick, **actual, "elapsed_ms": elapsed,
                              "stats_sha256": native.digest(stats)}, "wrong recorded capture tick or bytes")
            total += actual["bytes"]
    need(total == RAW_BYTES == 232243200, "wrong total FHD capture extent")


def cage_upload_ring(model):
    # This current scene has no history or texture uploads. Its two Common
    # frame slots each reserve the largest initial buffer rounded to 64 KiB.
    resources = {resource.resource_id: resource for resource in model.resources}
    uploads = [resources[op.operands[0].value] for op in model.initialization if op.opcode == "init.upload_resource"]
    need(not model.history and all(resource.kind == "buffer" for resource in uploads),
         "current cage no longer has the measured buffer-only upload scope")
    alignment = 65536
    return 2 * alignment * ((max(resource.size_bytes for resource in uploads) + alignment - 1) // alignment)


def export_worker(role, scratch, cutoff):
    context = focused.selected_context(SELECTOR)
    tools = setup.read(scratch / "evidence/reader/setup.json")["tools"]
    deadline = setup.guard.Deadline(cutoff, "source cage export")
    setup.guard.verify_tools(tools, deadline)
    graph = (scratch / "inputs/before.nwgraph" if role == "before" else
             scratch / "inputs/shipping/source" / (historical.STOCK if role == "direct" else historical.MASTER))
    output = Path.cwd() / (role + ".nwp")
    env = focused.digest_environment(context, Path(tools["nw02"]["path"]), tools["nw02"]["sha256"])
    cache = Path.cwd() / "cache"
    if role != "before":
        deadline.call("copy retired v4 shader seed", shutil.copytree, scratch / "before-export/cache", cache)
    entry = [sys.executable, "-B", str(ROOT / "tools/nodewerkc.py")]
    command = ([*entry, "export", graph, output, "--render-profile", "1080p"] if role == "linked" else
               [*entry, "compile-package", graph, output])
    setup.setup_command(deadline, setup.guard.Deadline(cutoff + actor.CLEANUP_SECONDS, "cage export retirement"),
                        [*command, "--dxc", tools["dxc"]["path"], "--cache-dir", cache],
                        cwd=Path.cwd(), log=Path.cwd() / "export.log", env=env, timeout=deadline.remaining("launch export"))
    model = nwp.decode_package(output.read_bytes(), allow_dev=False)
    need(model.capability.toolchain_identity == "dxc:" + PIN, "cage capture export did not use pinned DXC")
    deadline.call("retain compiled package", shutil.copyfile, output, scratch / "evidence/packages" / output.name)


def windows_phase(phase, scratch, cutoff):
    context = focused.selected_context(SELECTOR)
    evidence = scratch / "evidence"
    deadline = setup.guard.Deadline(cutoff, phase)
    native._command_deadline = cutoff
    if phase == "reader":
        setup.build_reader(evidence / "reader", scratch, context, extra_inputs=focused.SOURCE_INPUTS,
                           setup_seconds=focused.SETUP_SECONDS, expires=cutoff + setup.CLEANUP_SECONDS)
        return
    bound = setup.read(evidence / "reader/setup.json")
    need(bound["identity"] == context, "foreign reader predecessor")
    tools = bound["tools"]
    setup.guard.verify_tools(tools, deadline)
    helper = Path(tools["nw02"]["path"])
    with compiler._verified_nw02_executable(helper, helper.parent, expected_hash=tools["nw02"]["sha256"]):
        deadline.call("stage pinned actor and current source kit", stage, scratch / "inputs", context)
    (evidence / "packages").mkdir()
    budget = deadline.remaining("parallel current Common exports")
    owner = runner_budget.OwnedBuilds(budget, budget, budget, actor.CLEANUP_SECONDS,
                                     hard_end=cutoff + actor.CLEANUP_SECONDS)

    def export(role, slots, family):
        work = scratch / (role + "-export")
        work.mkdir()
        args = [sys.executable, "-B", __file__, "_export", role, str(scratch), str(owner.work_end)]
        owner.call(EVIDENCE + "/" + role, family, args, cwd=work, env=owned_environment(work, slots), phase="build")

    export("before", runner_budget.hosted_build_slots(), owner.family())
    runner_budget.run_independent_owned([(EVIDENCE + "/" + role, ROLE, partial(export, role)) for role in ("direct", "linked")],
                                       owner=owner).require_success()
    retained = evidence / "reader-inputs"
    retained.mkdir()
    for key in ("reader", "nw02"):
        item = Path(tools[key]["path"])
        deadline.call("retain " + key, shutil.copyfile, item, retained / item.name)
    for header in setup.RUNTIME_HEADERS:
        deadline.call("retain " + header, shutil.copyfile, scratch / "runtime/shaders/generated" / header, retained / header)
    verify_reader_inputs(retained, bound)
    frames = evidence / "frames"
    frames.mkdir()
    packages = {role: native.digest(evidence / "packages" / (role + ".nwp")) for role in TICKS}
    report = {"identity": context, "source_sha256": actor.CURRENT_SOURCE_SHA256,
              "reader_sha256": tools["reader"]["sha256"], "sessions": [], "frames_submitted": 0,
              "frames_captured": 0, "packages": packages}
    for role, ticks in TICKS.items():
        capture._capture_session(Path(tools["reader"]["path"]), evidence / "packages" / (role + ".nwp"), ticks,
            frames / role, report, frame_record, observation_role=role, observation_roles=TICKS,
            frame_limit=FRAMES, deadline=cutoff + actor.CLEANUP_SECONDS, extent=EXTENT, validation=True, warp_only=True,
            offline_frame_wait_ms=5000, cleanup_seconds=actor.CLEANUP_SECONDS, graceful_quit_seconds=10)
    deadline.call("bind all captured ticks and fences", verify_frames, frames, report, packages)
    report["comparison"] = deadline.call("compare FHD actor and linked pixels", images, frames)
    setup.guard.verify_tools(tools, deadline)
    setup.guard.seal(evidence / "receipt.json", report, deadline)


def produce():
    context = focused.selected_context(SELECTOR)
    out = focused.evidence_root(EVIDENCE)
    scratch = Path(mkdtemp(prefix=EVIDENCE + "-", dir=os.environ["RUNNER_TEMP"])).resolve()
    need(not scratch.is_relative_to(ROOT), "private actor scratch lies in the checkout")
    (scratch / "evidence").mkdir()
    phase = "preflight"
    elapsed = {}
    try:
        elapsed[phase] = focused.preflight(out)
        phase = "reader"
        for phase, total, retire in (("reader", focused.SETUP_SECONDS, setup.CLEANUP_SECONDS),
                                     ("actor", actor.WORK_SECONDS, actor.CLEANUP_SECONDS)):
            began = time.monotonic()
            work = total - retire
            owner = runner_budget.OwnedBuilds(work, work, work, retire)
            private = scratch / (phase + "-phase")
            private.mkdir()
            args = [sys.executable, "-B", __file__, "_windows", phase, str(scratch), str(owner.work_end)]
            owner.call(EVIDENCE + "/" + phase, owner.family(), args, cwd=private,
                       env=owned_environment(private, runner_budget.hosted_build_slots()), phase="build")
            elapsed[phase] = time.monotonic() - began
        phase = "seal"
        terminal = setup.guard.Deadline(owner.hard_end, "actor child 360-second retirement and seal")
        report = setup.read(scratch / "evidence/receipt.json")
        report.update(status="passed", elapsed=elapsed)
        setup.guard.seal(scratch / "evidence/receipt.json", report, terminal)
        terminal.call("retain retired actor files", shutil.copytree, scratch / "evidence", out, dirs_exist_ok=True)
        terminal.call("retire actor scratch", shutil.rmtree, scratch)
        setup.seal(out, ROLE, context, terminal)
    except BaseException as first:
        try:
            setup.guard.save_failure(out / "receipt.json", {"identity": context, "status": "stopped", "phase": phase,
                                     "reason": str(first), "scratch": str(scratch)})
        except Exception as secondary:
            first.add_note("could not retain actor first failure: " + str(secondary))
        raise


def source_negatives(document, film, model, lowered, *, allow_dev=False):
    vertex, = (i for i, p in enumerate(model.parameters) if p.type == cage.VERTEX_TYPE)
    parameters = list(model.parameters)
    data = bytearray(parameters[vertex].value)
    lane = next(i for i in range(0, len(data), 32) if 0x00800000 <=
                (int.from_bytes(data[i:i+4], "little") & 0x7fffffff) < 0x42800000)
    data[lane] ^= 1
    parameters[vertex] = replace(parameters[vertex], value=bytes(data))
    frame = list(model.frame)
    cue = [index for index, command in enumerate(frame) if command.opcode == "frame.select_cue"][1]
    frame[cue] = replace(frame[cue], operands=(*frame[cue].operands[:2], replace(frame[cue].operands[2], value=1)))
    donors = {"one-ulp-cage": replace(model, parameters=parameters), "wrong-local-origin": replace(model, frame=frame)}
    for label, donor in donors.items():
        admitted = nwp.decode_package(nwp.encode_package(donor), allow_dev=allow_dev)
        try:
            check_raster_program(document, film, admitted, lowered)
        except ValueError as exc:
            need("schedule disagrees with source" in str(exc), "wrong source-donor rejection: " + label)
        else:
            raise ValueError("start004 cage admitted a source donor: " + label)
    return list(donors)


def programs(folder, staged, master, film, replay):
    lowered = whole.lower_program(master, film, whole.overlay_atlas(film, EXTENT), EXTENT)
    slots, packages, counts, rings = {}, {}, {}, {}
    for role, graph in staged.items():
        raw = (folder / (role + ".nwp")).read_bytes()
        model = nwp.decode_package(raw, allow_dev=False)
        need(model.capability.toolchain_identity == "dxc:" + PIN, "foreign ordinary actor compiler identity")
        if role == "linked":
            rows = raster_program_rows(master, film, model, lowered)
            actor.current_linked_roles(model, rows, film)
            generated = lowered[5]
            settings = master.semantic_identity()
            fingerprint = dict(graph=settings.digest, dxil=model.capability.toolchain_dxc_version, optimization="O2",
                scenes=[clip.sources for clip in film.clips], shaders=[(role.hlsl_sha256, role.entry_point, role.target)
                for role in generated], overlay_sha256=historical.sha(whole.overlay_atlas(film, EXTENT)),
                score_sha256=historical.sha(film.score))
            need(not settings.is_test and model.capability.compiler_fingerprint ==
                 "sha256:v1:" + historical.sha(nwp.canonical_json_bytes(fingerprint)), "linked cage compiler fingerprint differs")
            negatives = source_negatives(master, film, model, lowered)
            linked_cage = tuple(p.value for p in model.parameters if p.type in cage.TYPES)
            rings[role] = cage_upload_ring(model)
        else:
            leaf = historical.direct_model(compiler.load_graph(graph), model)
            generated = tuple(row.generated for row in leaf.shaders)
            if role == "direct":
                direct_cage = tuple(p.value for p in model.parameters if p.type in cage.TYPES)
                rings[role] = cage_upload_ring(model)
        for expected, observed in zip(generated, model.shaders, strict=True):
            key = expected.hlsl_sha256, expected.entry_point, expected.target
            replay.verify(hlsl=expected.hlsl, slot=slots.setdefault(key, len(slots)), actual_dxil=observed.blob,
                          entry_point=expected.entry_point, target=expected.target, family=expected.family,
                          thread_group=expected.thread_group)
        counts[role], packages[role] = len(generated), historical.sha(raw)
    need(counts == {"before": actor.DIRECT_ROLES, "direct": actor.CURRENT_DIRECT_ROLES, "linked": actor.CURRENT_LINKED_ROLES}
         and direct_cage == linked_cage, "direct and linked source cage bytes or role counts differ")
    return {"counts": counts, "packages": packages, "negative_controls": negatives, "upload_ring_bytes": rings}


def receive_worker(out, receipt, expected, scratch, archive, cutoff):
    deadline = setup.guard.Deadline(cutoff, "current actor independent replay")
    context = setup.receive(out, receipt, ROLE, SELECTOR, expected)
    focused_result = setup.read(receipt)
    need(focused_result["requested"] == focused_result["collected"] == [SELECTOR], "wrong singleton actor collection")
    required = {payload.FILE, "receipt.json", "reader", "reader-inputs", "packages", "frames"}
    fetch_logs = {commit[:8] + "-fetch.log" for commit in
                  (historical.SOURCE_COMMIT, historical.HISTORICAL_V3_COMMIT, actor.HISTORICAL_V4_COMMIT)}
    paths = {path.name for path in out.iterdir()}
    need(required <= paths <= required | fetch_logs
         and {p.name for p in (out / "packages").iterdir()} == {role + ".nwp" for role in TICKS}
         and {p.name for p in (out / "frames").iterdir()} == set(TICKS), "wrong sealed actor observation inventory")
    bound, _ = setup.verify_setup(out / "reader", context, extra_inputs=focused.SOURCE_INPUTS,
                                  setup_seconds=focused.SETUP_SECONDS)
    verify_reader_inputs(out / "reader-inputs", bound)
    report = setup.read(out / "receipt.json")
    elapsed = report["elapsed"]
    need(report["identity"] == context and report["status"] == "passed"
         and report["source_sha256"] == actor.CURRENT_SOURCE_SHA256
         and report["reader_sha256"] == bound["tools"]["reader"]["sha256"]
         and set(elapsed) == {"preflight", "reader", "actor"}
         and all(setup.elapsed(elapsed[name], limit) for name, limit in (("preflight", focused.PREFLIGHT_SECONDS),
                 ("reader", focused.SETUP_SECONDS), ("actor", actor.WORK_SECONDS))), "foreign current actor receipt")
    staged, master, film = deadline.call("reconstruct current and frozen source closures", stage, scratch / "inputs", context)
    packages = {role: native.digest(out / "packages" / (role + ".nwp")) for role in TICKS}
    need(report["packages"] == packages, "native actor package identity differs")
    deadline.call("authenticate all seven native ticks", verify_frames, out / "frames", report, packages)
    comparison = deadline.call("independently compare native actor frames", images, out / "frames")
    need(comparison == report["comparison"], "actor image comparison differs")
    with shared_replay_archive(scratch / "dxc.tar.gz", owned_group=True), SolidSurfaceReplay(
            archive=Path(archive) if archive else None, expires=cutoff) as engine:
        proof = programs(out / "packages", staged, master, film, RasterShaderReplay(engine))
        proof["replay"] = engine.metrics()
    need(proof["packages"] == packages, "verified source package differs from native readback")
    for role, expected in proof["upload_ring_bytes"].items():
        measured = setup.read(out / "frames" / role / "stats.json")["engine_upload_bytes"]
        need(measured == expected, "native aligned cage upload ring differs: " + role)
    setup.guard.seal(scratch / "result.json", {"identity": context, "status": "passed", "comparison": comparison,
                     "programs": proof, "frames": FRAMES, "raw_bytes": RAW_BYTES, "elapsed": elapsed}, deadline)


def receive(out, receipt, expected, archive=None):
    scratch = Path(mkdtemp(prefix=EVIDENCE + "-receive-")).resolve()
    need(not scratch.is_relative_to(ROOT), "private receiver scratch lies in the checkout")
    owner = LinuxOwner(RECEIVE_SECONDS, setup.CLEANUP_SECONDS)
    args = [sys.executable, "-B", __file__, "_receive", str(out.resolve(strict=True)), str(receipt.resolve(strict=True)),
            json.dumps(expected), str(scratch), str(archive.resolve(strict=True)) if archive else "", str(owner.work_end)]
    owner.run([Command(ROLE, args, scratch, owned_environment(scratch, 1), RECEIVE_SECONDS)], workers=1)
    result = setup.read(scratch / "result.json")
    shutil.rmtree(scratch)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest="mode", required=True)
    for name, choices in (("_windows", ("reader", "actor")), ("_export", tuple(TICKS))):
        mode = modes.add_parser(name)
        mode.add_argument("phase", choices=choices)
        mode.add_argument("scratch", type=Path)
        mode.add_argument("cutoff", type=float)
    worker = modes.add_parser("_receive")
    worker.add_argument("out", type=Path)
    worker.add_argument("receipt", type=Path)
    worker.add_argument("expected", type=json.loads)
    worker.add_argument("scratch", type=Path)
    worker.add_argument("archive")
    worker.add_argument("cutoff", type=float)
    verify = modes.add_parser("verify")
    verify.add_argument("out", type=Path)
    verify.add_argument("receipt", type=Path)
    verify.add_argument("--archive", type=Path)
    for flag in ("repository", "run", "attempt", "source", "base", "ref"):
        verify.add_argument("--" + flag, required=True)
    verify.add_argument("--pr", type=int, required=True)
    args = parser.parse_args()
    if args.mode == "_windows":
        windows_phase(args.phase, args.scratch, args.cutoff)
    elif args.mode == "_export":
        export_worker(args.phase, args.scratch, args.cutoff)
    elif args.mode == "_receive":
        receive_worker(args.out, args.receipt, args.expected, args.scratch, args.archive, args.cutoff)
    else:
        expected = {"repository": args.repository, "run_id": args.run, "run_attempt": args.attempt,
                    "source_sha": args.source, "head_sha": args.source, "base_sha": args.base, "source_ref": args.ref,
                    "pr_number": args.pr}
        print(json.dumps(receive(args.out, args.receipt, expected, args.archive), indent=2))


if __name__ == "__main__":
    main()
