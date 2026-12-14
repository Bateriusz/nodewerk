"""Disposable neutral grouped v6 focused producer and independent receiver."""
import argparse
from functools import partial
import json
import math
import os
from pathlib import Path
import shutil
import struct
import sys
import tempfile
import time

HERE = Path(__file__).resolve()
sys.path[:0] = [str(HERE.parents[1]), str(HERE.parents[2])]

import bunt_raster_native as native
import focused_native_setup as focused
import indexed_cage_native as indexed
from linux_owned import Command, LinuxOwner
import nw03_compiler as compiler
import nw20_composition as composition
import nw20_whole_film as whole
from nw45_point_shadow_native import require_session
import nwp_package as nwp
import nwp_raster
import nwp_raster_cage as cage
import payload
from point_shadow_native import EVIDENCE_SECONDS, NATIVE_SECONDS, SOURCE_SECONDS
from raster_shader_verify import RasterShaderReplay
from release_sample_delivery import raster_program_rows
import runner_budget
from solid_surface_shader_verify import SolidSurfaceReplay, shared_replay_archive


ROOT = native.ROOT
FIXTURE = "fixtures/nw06/indexed-cage"
SELECTOR = "tests/pr_focused/test_grouped_v6_points_native.py::test_grouped_v6_two_points_windows"
ROLE = "focused-grouped-v6-points-v1"
DIRECT = ("both", "point-a", "point-b", "exchange")
ARMS = (*DIRECT, "linked")
TICKS = {**{name: (800,) for name in DIRECT}, "linked": (800, 2400, 4000)}
FRAME_COUNT = sum(map(len, TICKS.values()))
EXTENT = (1920, 1080)
SITES = ((624, 512), (704, 562), (1185, 546), (1214, 512))
EXPECTED = {
    "both": ((112, 64, 73), (115, 68, 77), (77, 48, 52), (69, 42, 46)),
    "point-a": ((106, 31, 51), (108, 32, 53), (73, 24, 36), (66, 23, 34)),
    "point-b": ((22, 49, 38), (23, 53, 40), (20, 39, 32), (19, 35, 29)),
    "exchange": ((70, 97, 80), (74, 99, 84), (52, 68, 57), (45, 61, 52)),
}


def need(condition, reason):
    if not condition:
        raise ValueError("grouped v6 native: " + reason)


def release_package(path, name):
    model = nwp.decode_package(path.read_bytes(), allow_dev=False)
    flags = 1 | (nwp.AUDIO_EXTENSION_FLAG if name == "linked" else 0)
    need(model.flags == flags and model.capability.toolchain_dxc_version == indexed.VERSION
         and model.capability.toolchain_identity == "dxc:" + indexed.VERSION,
         "unexpected release flags or foreign Windows compiler")
    return model


def prepare_sources(directory):
    directory.mkdir()
    for name in DIRECT:
        graph = compiler.load_graph(ROOT / FIXTURE / "two-points.nwgraph")
        a, b = graph.nodes["light"], graph.nodes["light_b"]
        if name == "point-a":
            b.params["amplitude"] = ["0"]
        elif name == "point-b":
            a.params["amplitude"] = ["0"]
        elif name == "exchange":
            for field in ("diffuse", "ambient", "specular"):
                a.params[field], b.params[field] = b.params[field], a.params[field]
        (directory / f"{name}.nwgraph").write_bytes(compiler.emit_semantic_graph_text(graph).encode())
    master = compiler.load_graph(ROOT / FIXTURE / "cage-film.nwgraph")
    for node_id, production, label in (("smooth", "both", "Both point lights"),
                                        ("crease", "exchange", "Exchanged light colors"),
                                        ("return", "both", "Both point lights return")):
        master.nodes[node_id].params["production"] = [production + ".nwgraph"]
        master.nodes[node_id].params["label"] = [label]
    (directory / "linked.nwgraph").write_bytes(compiler.emit_semantic_graph_text(master).encode())
    shutil.copyfile(ROOT / FIXTURE / "clock.song.json", directory / "clock.song.json")
    return {path.name: native.digest(path) for path in sorted(directory.iterdir())}


def code_at(frame, x, y):
    with frame.open("rb") as stream:
        stream.seek((y * EXTENT[0] + x) * 16)
        rgba = struct.unpack("<4f", stream.read(16))
    need(all(math.isfinite(value) and 0 <= value <= 1 for value in rgba) and rgba[3] == 1,
         "unexpected sampled channel domain")
    return tuple(round(value * 255) for value in rgba[:3])


def capture_checks(directory, packages, receipt, *, receive=False):
    need(receipt["frames_submitted"] == receipt["frames_captured"] == FRAME_COUNT, "wrong observed frame count")
    frames, codes = {}, {}
    for name, session in zip(ARMS, receipt["sessions"], strict=True):
        folder = directory / name
        ticks = TICKS[name]
        filenames = tuple(f"tick_{tick}.rgba32f" for tick in ticks)
        if receive:
            require_session(folder, session, original=packages[name], final=packages[name], extent=EXTENT,
                            ticks=ticks, filenames=filenames, adapter=receipt["adapter"])
        # The stock capture owner already scanned, hashed and retired every frame.
        # Only the independent receiver repeats that whole-file verification.
        frames[name] = [capture["sha256"] for capture in session["captures"]]
        if name in DIRECT:
            path = folder / filenames[0]
            actual = tuple(code_at(path, x, y) for x, y in SITES)
            need(all(abs(a - b) <= 2 for rgb, expected in zip(actual, EXPECTED[name], strict=True)
                     for a, b in zip(rgb, expected, strict=True)), f"{name} exceeds two RGB8 codes")
            need(code_at(path, 960, 540) == (0, 0, 0), f"{name} changed the clear control")
            codes[name] = [list(rgb) for rgb in actual]
    need(frames["linked"] == [frames["both"][0], frames["exchange"][0], frames["both"][0]],
         "direct and linked occurrence frames differ")
    for name in DIRECT[1:]:
        need(all(max(abs(a - b) for a, b in zip(rgb, both, strict=True)) >= 15
                 for rgb, both in zip(codes[name], codes["both"], strict=True)),
             f"{name} did not distinguish both groups")
    return {"codes": codes, "frame_sha256": frames}


def capture_arm(reader, package, digest, ticks, folder, receipt, cutoff):
    started = time.monotonic()
    label = f"grouped v6 capture {folder.name} ticks={ticks} package={digest}"
    existing = len(receipt["sessions"])
    focused.command_notice(f"START {label}")
    try:
        native.capture_session(reader, package, ticks, folder, receipt, cutoff, validation=True,
                               extent=EXTENT, frame_budget=FRAME_COUNT, warp_only=True)
    except BaseException:
        try:
            sessions = receipt["sessions"]
            session = sessions[-1] if len(sessions) > existing else {}
            events = session.get("events", ())
            last = json.dumps(events[-1])[:focused.COMMAND_TAIL_BYTES] if events else "unavailable"
            focused.command_notice(f"FAIL {label} elapsed={time.monotonic()-started:.3f}s "
                                   f"exit={session.get('return_code')} last_event={last}")
            focused.command_progress(folder / "stderr.log", folder.name + "-stderr", 0)
        except Exception:
            pass  # Failure reporting cannot replace the original reader error.
        raise
    focused.command_notice(f"END {label} elapsed={time.monotonic()-started:.3f}s "
                           f"exit={receipt['sessions'][-1]['return_code']}")


def worker(phase, scratch, cutoff):
    context = focused.focused_context(SELECTOR)
    directory = scratch / "evidence"
    deadline = focused.guard.Deadline(cutoff, "grouped v6 " + phase)
    if phase == "setup":
        focused.build_reader(directory / "reader", scratch, context, extra_inputs=(FIXTURE,),
                             expires=cutoff + focused.CLEANUP_SECONDS)
        return

    bound = focused.read(directory / "reader/setup.json")
    need(bound["identity"] == context and bound["tools"]["dxc"]["sha256"] == indexed.FIXED_DXC_EXE,
         "wrong reader or compiler predecessor")
    deadline.call("authenticate checked setup tools", focused.guard.verify_tools, bound["tools"], deadline)
    if phase in ARMS:
        helper, dxc = (bound["tools"][name] for name in ("nw02", "dxc"))
        source = scratch / "sources" / (phase + ".nwgraph")
        package = Path.cwd() / "program.nwp"
        env = {**os.environ, "NW_CI_SHARED_DIGEST_HELPER": helper["path"],
               "NW_CI_SHARED_DIGEST_SHA256": helper["sha256"], "NW_CI_SHARED_DIGEST_SOURCE": context["source_sha"]}
        cleanup = focused.guard.Deadline(cutoff + focused.CLEANUP_SECONDS, phase + " retirement")
        operation = "export" if phase == "linked" else "compile-package"
        argv = [sys.executable, "-B", ROOT / "tools/nodewerkc.py", operation, source, package, "--dxc", dxc["path"]]
        focused.setup_command(deadline, cleanup, argv, cwd=Path.cwd(), env=env,
                              log=Path.cwd() / "compiler.log", timeout=SOURCE_SECONDS)
        release_package(package, phase)
        shutil.copyfile(package, directory / "packages" / (phase + ".nwp"))
        return

    need(phase == "capture", "unknown grouped v6 worker phase")
    native._command_deadline = cutoff
    inputs = directory / "reader-inputs"
    inputs.mkdir()
    for name in ("reader", "nw02"):
        path = Path(bound["tools"][name]["path"])
        shutil.copyfile(path, inputs / path.name)
    for name in focused.RUNTIME_HEADERS:
        shutil.copyfile(scratch / "runtime/shaders/generated" / name, inputs / name)
    indexed.verify_inputs(inputs, bound)
    frames = directory / "frames"
    frames.mkdir()
    receipt = {"identity": context, "reader_sha256": bound["tools"]["reader"]["sha256"], "sessions": [],
               "frames_submitted": 0, "frames_captured": 0}
    packages = {}
    for name in ARMS:
        package = directory / "packages" / (name + ".nwp")
        packages[name] = native.digest(package)
        capture_arm(inputs / "nodewerk-studio-preview.exe", package, packages[name], TICKS[name],
                    frames / name, receipt, cutoff)
    receipt["comparison"] = capture_checks(frames, packages, receipt)
    receipt["packages"] = packages
    native.save(directory / "receipt.json", receipt)


def produce():
    need(sys.platform == "win32" and focused.development.selectors(os.environ["FOCUSED_TESTS_JSON"]) == [SELECTOR],
         "select exactly the grouped v6 native node")
    context = focused.focused_context(SELECTOR)
    output = ROOT / "build/pr-focused/evidence/grouped-v6-points"
    output.mkdir(parents=True)
    scratch = Path(tempfile.mkdtemp(prefix="grouped-v6-", dir=os.environ["RUNNER_TEMP"])).resolve()
    need(not scratch.is_relative_to(ROOT), "private evidence must be outside the checkout")
    directory = scratch / "evidence"
    (directory / "packages").mkdir(parents=True)
    cleanup = focused.CLEANUP_SECONDS
    setup_work = focused.SETUP_SECONDS - cleanup
    owner = runner_budget.OwnedBuilds(setup_work + SOURCE_SECONDS + NATIVE_SECONDS + EVIDENCE_SECONDS,
                                     setup_work, setup_work, cleanup)

    def run(phase, slots, family, cutoff):
        work = scratch / ("worker-" + phase)
        work.mkdir()
        remaining = cutoff - time.monotonic()
        need(remaining > 0, "phase expired before admission")
        command = runner_budget.OwnedBuilds(remaining, remaining, remaining, cleanup, hard_end=cutoff + cleanup)
        argv = [sys.executable, "-B", HERE, "_worker", phase, str(scratch), str(cutoff)]
        command.call("grouped-v6/" + phase, family, argv, cwd=work,
                     env=indexed._environment(work, slots), phase="build")

    timings = {}
    phase = "reader setup"
    try:
        began = time.monotonic()
        setup_end = owner.work_end - SOURCE_SECONDS - NATIVE_SECONDS - EVIDENCE_SECONDS
        run("setup", runner_budget.hosted_build_slots(), owner.family(), setup_end)
        timings["setup_seconds"] = time.monotonic() - began
        phase = "parallel source exports"
        began = time.monotonic()
        source_end = min(began + SOURCE_SECONDS, owner.work_end - NATIVE_SECONDS - EVIDENCE_SECONDS)
        sources = prepare_sources(scratch / "sources")
        tasks = [(f"grouped-v6/{name}", ROLE, partial(run, name, cutoff=source_end)) for name in ARMS]
        runner_budget.run_independent_owned(tasks, owner=owner).require_success()
        timings["source_seconds"] = time.monotonic() - began
        phase = "serial WARP capture"
        began = time.monotonic()
        run("capture", 1, owner.family(), min(began + NATIVE_SECONDS, owner.work_end - EVIDENCE_SECONDS))
        timings["capture_seconds"] = time.monotonic() - began
        phase = "closed evidence"
        deadline = focused.guard.Deadline(owner.work_end, "grouped v6 retired evidence")
        receipt = focused.read(directory / "receipt.json")
        receipt.update(status="passed", sources=sources, **timings)
        native.save(directory / "receipt.json", receipt)
        deadline.call("copy retired evidence", shutil.copytree, directory, output, dirs_exist_ok=True)
        deadline.call("remove retired private scratch", shutil.rmtree, scratch)
        focused.seal(output, ROLE, context, deadline)
    except BaseException as first:
        try:
            focused.guard.save_failure(output / "receipt.json", {"status": "stopped", "phase": phase,
                                       "reason": str(first), "scratch": str(scratch), **timings})
        except Exception as secondary:
            first.add_note("failed evidence receipt: " + str(secondary))
        raise


def receive_worker(evidence, focused_receipt, expected, scratch, archive, cutoff):
    need({"repository", "pr_number", "source_sha", "base_sha", "run_id", "run_attempt"} <= expected.keys(),
         "receiver requires the exact repository, PR, source, base and run attempt")
    context = focused.receive(evidence, focused_receipt, ROLE, SELECTOR, expected)
    need({p.name for p in evidence.iterdir()} == {payload.FILE, "receipt.json", "packages", "frames", "reader", "reader-inputs"}
         and {p.name for p in (evidence / "packages").iterdir()} == {name + ".nwp" for name in ARMS}
         and {p.name for p in (evidence / "frames").iterdir()} == set(ARMS), "unexpected evidence inventory")
    bound, _ = focused.verify_setup(evidence / "reader", context, extra_inputs=(FIXTURE,))
    indexed.verify_inputs(evidence / "reader-inputs", bound)
    report = focused.read(evidence / "receipt.json")
    sources = scratch / "sources"
    need(report["identity"] == context and report["status"] == "passed"
         and report["reader_sha256"] == bound["tools"]["reader"]["sha256"]
         and report["sources"] == prepare_sources(sources)
         and 0 < report["setup_seconds"] < focused.SETUP_SECONDS
         and 0 < report["source_seconds"] <= SOURCE_SECONDS and 0 < report["capture_seconds"] <= NATIVE_SECONDS,
         "wrong observed source, producer or stage bounds")

    programs, packages, roles = {}, {}, {}
    with shared_replay_archive(scratch / "dxc.tar.gz", owned_group=True), SolidSurfaceReplay(
            archive=Path(archive) if archive else None, expires=cutoff) as tooling:
        replay = RasterShaderReplay(tooling)
        for name in ARMS:
            path = evidence / "packages" / (name + ".nwp")
            model = release_package(path, name)
            graph = compiler.load_graph(sources / (name + ".nwgraph"))
            programs[name] = model
            if name == "linked":
                film = composition.read(graph)
                lowered = whole.lower_program(graph, film, whole.overlay_atlas(film, EXTENT), EXTENT)
                raster_program_rows(graph, film, model, lowered)
                generated = lowered[5]
            else:
                generated = indexed._direct(graph, model)
            roles[name] = [replay.verify(hlsl=source.hlsl, slot=shader.shader_id, actual_dxil=shader.blob,
                                           entry_point=source.entry_point, target=source.target, family=source.family,
                                           thread_group=source.thread_group)["canonical_ir_sha256"]
                           for shader, source in zip(model.shaders, generated, strict=True)]
            packages[name] = native.digest(path)
        metrics = tooling.metrics()
    need(metrics["matched_slots"] == sum(map(len, roles.values())), "incomplete independent role replay")

    def mesh(model):
        return tuple(p.value for p in model.parameters if p.type in cage.TYPES)

    baseline_mesh = mesh(programs["both"])
    need(len(baseline_mesh) == 2 and all(mesh(programs[name]) == baseline_mesh for name in DIRECT),
         "lighting variants changed the cage bank")
    linked = programs["linked"]
    ownership = nwp_raster.parse_ownership(linked)
    need(len(ownership.banks) == 2 and len(ownership.body_spans) == 3
         and mesh(linked) == baseline_mesh * 2, "wrong linked immutable banks")
    deadline = focused.guard.Deadline(cutoff, "grouped v6 independent receiving")
    measured = deadline.call("recompute native RGB8 and re-entry", capture_checks, evidence / "frames",
                             packages, report, receive=True)
    need(packages == report["packages"] and report["comparison"] == measured, "independent observations differ")
    native.save(scratch / "result.json", {"identity": context, "status": "passed", "packages": packages,
                                          "replay": metrics, "roles": roles, "comparison": measured})


def receive(evidence, receipt, expected, archive=None):
    scratch = Path(tempfile.mkdtemp(prefix="grouped-v6-receive-")).resolve()
    need(not scratch.is_relative_to(ROOT), "independent replay needs external private scratch")
    owner = LinuxOwner(indexed.REPLAY_SECONDS, focused.CLEANUP_SECONDS)
    argv = [sys.executable, "-B", str(HERE), "_receive", str(evidence.resolve(strict=True)),
            str(receipt.resolve(strict=True)), json.dumps(expected), str(scratch),
            str(archive.resolve(strict=True)) if archive else "", str(owner.work_end)]
    owner.run([Command("grouped-v6-receiver", argv, scratch, indexed._environment(scratch, 1),
                       indexed.REPLAY_SECONDS)], workers=1)
    result = focused.read(scratch / "result.json")
    shutil.rmtree(scratch)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    work = sub.add_parser("_worker")
    work.add_argument("phase", choices=("setup", *ARMS, "capture"))
    work.add_argument("scratch", type=Path)
    work.add_argument("cutoff", type=float)
    raw = sub.add_parser("_receive")
    check = sub.add_parser("receive")
    for command in (raw, check):
        command.add_argument("evidence", type=Path)
        command.add_argument("receipt", type=Path)
        command.add_argument("expected", type=json.loads)
    raw.add_argument("scratch", type=Path)
    raw.add_argument("archive")
    raw.add_argument("cutoff", type=float)
    check.add_argument("--archive", type=Path)
    args = parser.parse_args()
    if args.command == "_worker":
        worker(args.phase, args.scratch, args.cutoff)
    elif args.command == "_receive":
        receive_worker(args.evidence, args.receipt, args.expected, args.scratch, args.archive, args.cutoff)
    else:
        print(json.dumps(receive(args.evidence, args.receipt, args.expected, args.archive), indent=2))


if __name__ == "__main__":
    main()
