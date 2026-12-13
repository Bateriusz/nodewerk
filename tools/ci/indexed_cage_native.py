"""Bounded neutral WARP and independent program replay for indexed cages."""

from argparse import ArgumentParser
from functools import partial
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
from tempfile import mkdtemp
import time

import bunt_raster_native as native
import focused_native_setup as focused
from joint_material_native import FIXED_DXC_EXE
from linux_owned import Command, LinuxOwner
from nw45_point_shadow_native import require_session
from point_shadow_native import EVIDENCE_SECONDS, NATIVE_SECONDS, SOURCE_SECONDS
from raster_shader_verify import RasterShaderReplay
from release_sample_delivery import raster_program_rows
import runner_budget
from solid_surface_shader_verify import SolidSurfaceReplay, shared_replay_archive

import nw03_compiler as compiler
import nw05_optimizer as optimizer
import nw06_export
import nw06_raster as raster
import nw20_composition as composition
import nw20_whole_film as whole
import nwp_package as nwp
import nwp_raster_cage as cage
import payload

ROOT = native.ROOT
FIXTURE = "fixtures/nw06/indexed-cage"
SELECTOR = "tests/focused_windows_indexed_cage.py::test_indexed_cage_direct_linked_native"
ROLE = "focused-indexed-cage-v1"
EXTENT = (1920, 1080)
ARMS = ("smooth", "creased", "cage-film")
TICKS = ((0,), (0,), (0, 1600, 3200))
FRAME_COUNT = sum(map(len, TICKS))
VERSION = "1.8.2407.7"
REPLAY_SECONDS = 600


def need(condition, reason):
    if not condition:
        raise ValueError("indexed cage native: " + reason)


def capture_checks(out, packages, receipt):
    need(receipt["frames_submitted"] == receipt["frames_captured"] == FRAME_COUNT, "wrong observed frame count")
    for name, ticks, session in zip(ARMS, TICKS, receipt["sessions"], strict=True):
        package = packages[name]
        folder = out / name
        require_session(folder, session, original=package, final=package, extent=EXTENT,
                        ticks=ticks, filenames=tuple(f"tick_{tick}.rgba32f" for tick in ticks), adapter=receipt["adapter"])
        stats = focused.read(folder / "stats.json")
        need(stats["engine_upload_bytes"] == 2 * 65536, "native aligned upload ring differs from the two-slot plan")
    first = (out / "smooth/tick_0.rgba32f").read_bytes()
    second = (out / "creased/tick_0.rgba32f").read_bytes()
    for tick, raw in zip(TICKS[-1], (first, second, first), strict=True):
        need((out / f"cage-film/tick_{tick}.rgba32f").read_bytes() == raw,
             "direct raster differs from linked cue or stateless re-entry")
    width, height = EXTENT
    first, second = memoryview(first), memoryview(second)
    different = 0
    maximum = 0.
    for y in range(height):
        begin = y * width * 16
        end = begin + width * 16
        if first[begin:end] == second[begin:end]:
            continue
        for x, (a, b) in enumerate(zip(struct.iter_unpack("<4f", first[begin:end]),
                                        struct.iter_unpack("<4f", second[begin:end]), strict=True)):
            if a == b:
                continue
            need(680 <= x < 1240 and any(a[:3]) and any(b[:3]),
                 "normal crease changed room pixels or raster coverage")
            different += 1
            maximum = max(maximum, *(abs(l - r) for l, r in zip(a[:3], b[:3], strict=True)))
    need(different > 1 and maximum >= 1 / 255, "normal crease did not distinguish native cage shading")
    return {"changed_cage_pixels": different, "max_rgb_delta": maximum, "aligned_ring_bytes": 2 * 65536}


def _environment(stage, slots):
    temporary = stage / "tmp"
    temporary.mkdir()
    result = runner_budget.child_environment(slots)
    for key in ("NODEWERK_NW03_TEST_DIGEST", "PYTHONPATH", "PYTHONHOME", "NW_CI_SHARED_DIGEST_HELPER",
                "NW_CI_SHARED_DIGEST_SHA256", "NW_CI_SHARED_DIGEST_SOURCE"):
        result.pop(key, None)
    result.update(TEMP=str(temporary), TMP=str(temporary), TMPDIR=str(temporary), PYTHONDONTWRITEBYTECODE="1")
    return result


def worker(phase, scratch, cutoff):
    context = focused.focused_context(SELECTOR)
    out = scratch / "evidence"
    deadline = focused.guard.Deadline(cutoff, "indexed cage " + phase)
    native._command_deadline = cutoff
    if phase == "setup":
        focused.build_reader(out / "reader", scratch, context, extra_inputs=(FIXTURE,),
                             expires=cutoff + focused.CLEANUP_SECONDS)
        return
    bound = focused.read(out / "reader/setup.json")
    need(bound["identity"] == context, "foreign reader predecessor")
    tools = bound["tools"]
    deadline.call("authenticate checked setup tools", focused.guard.verify_tools, tools, deadline)
    if phase in ARMS:
        dxc = tools["dxc"]
        helper = tools["nw02"]
        need(dxc["sha256"] == FIXED_DXC_EXE, "foreign active pinned DXC")
        source = ROOT / FIXTURE / (phase + ".nwgraph")
        build = scratch / ("build-" + phase)
        build.mkdir()
        image = build / "program.nwp"
        env = {**os.environ, "NW_CI_SHARED_DIGEST_HELPER": helper["path"],
               "NW_CI_SHARED_DIGEST_SHA256": helper["sha256"], "NW_CI_SHARED_DIGEST_SOURCE": context["source_sha"]}
        mode = "export" if phase == "cage-film" else "compile-package"
        args = [sys.executable, "-B", str(ROOT / "tools/nodewerkc.py"), mode, str(source), str(image), "--dxc", dxc["path"]]
        log = build / "compiler.log"
        cleanup = focused.guard.Deadline(cutoff + focused.CLEANUP_SECONDS, "indexed cage shader retirement")
        focused.setup_command(deadline, cleanup, args, cwd=build, env=env, log=log, timeout=SOURCE_SECONDS)
        model = nwp.decode_package(image.read_bytes(), allow_dev=False)
        need(model.capability.toolchain_dxc_version == VERSION, "native package comes from a foreign shader compiler")
        packages = out / "packages"
        shutil.copyfile(image, packages / (phase + ".nwp"))
        deadline.remaining("retire ordinary export")
        return
    need(phase == "capture", "unknown indexed cage phase")
    inputs = out / "reader-inputs"
    inputs.mkdir()
    for key in ("reader", "nw02"):
        path = Path(tools[key]["path"])
        shutil.copyfile(path, inputs / path.name)
    for name in focused.RUNTIME_HEADERS:
        shutil.copyfile(scratch / "runtime/shaders/generated" / name, inputs / name)
    verify_inputs(inputs, bound)
    frames = out / "frames"
    frames.mkdir()
    receipt = {"identity": context, "reader_sha256": tools["reader"]["sha256"], "sessions": [],
               "frames_submitted": 0, "frames_captured": 0}
    packages = {}
    for name, ticks in zip(ARMS, TICKS, strict=True):
        path = out / "packages" / (name + ".nwp")
        packages[name] = native.digest(path)
        print(f"START indexed cage readback {name} ticks={ticks}", flush=True)
        began = time.monotonic()
        native.capture_session(Path(tools["reader"]["path"]), path, ticks, frames / name, receipt, cutoff,
                               validation=True, extent=EXTENT, frame_budget=FRAME_COUNT, warp_only=True)
        print(f"END indexed cage readback {name} elapsed={time.monotonic() - began:.3f}s", flush=True)
    receipt["comparison"] = deadline.call("compare native direct and linked frames", capture_checks, frames, packages, receipt)
    receipt["packages"] = packages
    native.save(out / "receipt.json", receipt)


def produce():
    need(sys.platform == "win32" and focused.development.selectors(os.environ["FOCUSED_TESTS_JSON"]) == [SELECTOR],
         "select exactly the native cage focused node")
    context = focused.focused_context(SELECTOR)
    output = ROOT / "build/pr-focused/evidence/indexed-cage"
    need(output.resolve().is_relative_to(ROOT) and not output.exists(), "expected a fresh evidence root")
    output.mkdir(parents=True)
    scratch = Path(mkdtemp(prefix="indexed-cage-", dir=os.environ["RUNNER_TEMP"])).resolve()
    need(not scratch.is_relative_to(ROOT), "private evidence must be outside the checkout")
    stage = scratch / "evidence"
    (stage / "packages").mkdir(parents=True)
    reserve = focused.CLEANUP_SECONDS
    setup_work = focused.SETUP_SECONDS - reserve
    owner = runner_budget.OwnedBuilds(setup_work + SOURCE_SECONDS + NATIVE_SECONDS + EVIDENCE_SECONDS,
                                      setup_work, setup_work, reserve)

    def run(phase, slots, family, cutoff):
        working = scratch / ("worker-" + phase)
        working.mkdir()
        remaining = cutoff - time.monotonic()
        need(remaining > 0, "worker deadline before launch")
        command = runner_budget.OwnedBuilds(remaining, setup_work, setup_work, reserve, hard_end=cutoff + reserve)
        argv = [sys.executable, "-B", __file__, "_windows", phase, str(scratch), str(cutoff)]
        command.call("indexed-cage/" + phase, family, argv, cwd=working, env=_environment(working, slots), phase="build")

    phase = "reader and shared graph helper setup"
    try:
        started = time.monotonic()
        setup_end = owner.work_end - SOURCE_SECONDS - NATIVE_SECONDS - EVIDENCE_SECONDS
        run("setup", runner_budget.hosted_build_slots(), owner.family(), setup_end)
        setup_seconds = time.monotonic() - started
        phase = "parallel ordinary exports"
        started = time.monotonic()
        source_end = min(started + SOURCE_SECONDS, owner.work_end - NATIVE_SECONDS - EVIDENCE_SECONDS)
        tasks = [(f"indexed-cage/{name}", ROLE, partial(run, name, cutoff=source_end)) for name in ARMS]
        runner_budget.run_independent_owned(tasks, owner=owner).require_success()
        source_seconds = time.monotonic() - started
        phase = "serial native adapter readbacks"
        started = time.monotonic()
        run("capture", 1, owner.family(), min(started + NATIVE_SECONDS, owner.work_end - EVIDENCE_SECONDS))
        capture_seconds = time.monotonic() - started
        phase = "closed output seal"
        receipt = focused.read(stage / "receipt.json")
        receipt.update(status="passed", setup_seconds=setup_seconds, source_seconds=source_seconds,
                       capture_seconds=capture_seconds)
        native.save(stage / "receipt.json", receipt)
        terminal = focused.guard.Deadline(owner.work_end, "retired indexed cage custody")
        terminal.call("copy retired evidence", shutil.copytree, stage, output, dirs_exist_ok=True)
        terminal.call("remove retired private scratch", shutil.rmtree, scratch)
        focused.seal(output, ROLE, context, terminal)
    except BaseException as first:
        try:
            focused.guard.save_failure(output / "receipt.json", {"status": "stopped", "phase": phase,
                                       "reason": str(first), "scratch": str(scratch)})
        except Exception as secondary:
            first.add_note("failed evidence receipt: " + str(secondary))
        raise


def verify_inputs(directory, bound):
    expected = {**bound["runtime_headers"], "nw_graph_cli.exe": bound["tools"]["nw02"]["sha256"],
                "nodewerk-studio-preview.exe": bound["tools"]["reader"]["sha256"]}
    need({p.name for p in directory.iterdir()} == set(expected)
         and all(native.digest(directory / name) == digest for name, digest in expected.items())
         and bound["tools"]["dxc"]["sha256"] == FIXED_DXC_EXE, "foreign reader, graph helper, headers or pinned compiler")


def _direct(graph, model):
    leaf = raster.lower_program(graph, EXTENT)
    made = tuple(role.generated for role in leaf.shaders)
    shader_rows = [dict(shader_id=role.shader_id, entry_point=g.entry_point, target=g.target, family=g.family,
                        hlsl_sha256=g.hlsl_sha256, blob=s.blob, measured_dxc_version=VERSION)
                   for role, g, s in zip(leaf.shaders, made, model.shaders, strict=True)]
    source_model = nw06_export.build_package(optimizer.optimize_graph(graph), document=graph, shader_rows=shader_rows,
                                              width=EXTENT[0], height=EXTENT[1], allow_test_payloads=False)
    need(source_model == model, "ordinary direct package differs from the independently lowered source")
    return made


def _position_uv(pair):
    vertices, triangles = pair
    rows = tuple(struct.iter_unpack("<8I", vertices))
    return tuple(rows[i][:3] + rows[i][6:] for i, in struct.iter_unpack("<I", triangles))


def _programs(out, replay):
    packages, fingerprints = {}, {}
    arms = []
    for name in ARMS:
        graph = compiler.load_graph(ROOT / FIXTURE / (name + ".nwgraph"))
        path = out / (name + ".nwp")
        raw = path.read_bytes()
        model = nwp.decode_package(raw, allow_dev=False)
        need(model.capability.toolchain_dxc_version == VERSION and model.capability.toolchain_identity == "dxc:" + VERSION,
             "wrong compiler identity in ordinary package")
        if name == "cage-film":
            film = composition.read(graph)
            atlas = whole.overlay_atlas(film, EXTENT)
            lowered = whole.lower_program(graph, film, atlas, EXTENT)
            raster_program_rows(graph, film, model, lowered)
            generated = lowered[5]
            params = {p.parameter_id: p for p in model.parameters if p.type in cage.TYPES}
            import nwp_raster
            proof = nwp_raster.parse_ownership(model)
            need(len(proof.banks) == 2 and len(proof.body_spans) == 3, "wrong linked cage re-entry")
            for bank, direct in zip(proof.banks, arms, strict=True):
                need((params[bank.vertex].value, params[bank.index].value) == direct,
                     "linked immutable mesh differs from exact direct payloads")
        else:
            generated = _direct(graph, model)
            arms.append(tuple(next(p.value for p in model.parameters if p.type == kind)
                              for kind in (cage.VERTEX_TYPE, cage.INDEX_TYPE)))
        fingerprints[name] = []
        for shader, source in zip(model.shaders, generated, strict=True):
            observation = replay.verify(hlsl=source.hlsl, slot=shader.shader_id, actual_dxil=shader.blob,
                                        entry_point=source.entry_point, target=source.target, family=source.family,
                                        thread_group=source.thread_group)
            fingerprints[name].append(observation["canonical_ir_sha256"])
        packages[name] = sha256(raw).hexdigest()
    need(len(arms) == 2 and _position_uv(arms[0]) == _position_uv(arms[1]) and arms[0] != arms[1],
         "native source control changes geometry or UV, or has no crease distinction")
    return packages, fingerprints


def receive_worker(evidence, receipt_file, expected, scratch, archive, cutoff):
    deadline = focused.guard.Deadline(cutoff, "indexed cage independent receiving")
    context = focused.receive(evidence, receipt_file, ROLE, SELECTOR, expected)
    need({p.name for p in evidence.iterdir()} == {payload.FILE, "receipt.json", "packages", "frames", "reader", "reader-inputs"}
         and {p.name for p in (evidence / "packages").iterdir()} == {name + ".nwp" for name in ARMS}
         and {p.name for p in (evidence / "frames").iterdir()} == set(ARMS), "unexpected receipt members")
    bound, _ = focused.verify_setup(evidence / "reader", context, extra_inputs=(FIXTURE,))
    verify_inputs(evidence / "reader-inputs", bound)
    report = focused.read(evidence / "receipt.json")
    need(report["identity"] == context and report["status"] == "passed"
         and report["reader_sha256"] == bound["tools"]["reader"]["sha256"]
         and 0 < report["setup_seconds"] < focused.SETUP_SECONDS
         and 0 < report["source_seconds"] <= SOURCE_SECONDS and 0 < report["capture_seconds"] <= NATIVE_SECONDS,
         "wrong observed source, producer or stage budgets")
    with shared_replay_archive(scratch / "dxc.tar.gz", owned_group=True), SolidSurfaceReplay(
            archive=Path(archive) if archive else None, expires=cutoff) as tooling:
        packages, roles = _programs(evidence / "packages", RasterShaderReplay(tooling))
        metrics = tooling.metrics()
    need(metrics["matched_slots"] == sum(map(len, roles.values())), "independent shader replay is incomplete")
    measured = deadline.call("recompute capture observations", capture_checks, evidence / "frames", packages, report)
    need(packages == report["packages"] and measured == report["comparison"], "independent observations differ")
    native.save(scratch / "result.json", {"identity": context, "status": "passed", "packages": packages,
                                          "replay": metrics, "roles": roles, "comparison": measured})


def receive(evidence, receipt, expected, archive=None):
    scratch = Path(mkdtemp(prefix="indexed-cage-receive-")).resolve()
    need(not scratch.is_relative_to(ROOT), "independent replay needs external private scratch")
    owner = LinuxOwner(REPLAY_SECONDS, focused.CLEANUP_SECONDS)
    argv = [sys.executable, "-B", __file__, "_receive", str(evidence.resolve(strict=True)),
            str(receipt.resolve(strict=True)), json.dumps(expected), str(scratch),
            str(archive.resolve(strict=True)) if archive else "", str(owner.work_end)]
    owner.run([Command("indexed-cage-receiver", argv, scratch, _environment(scratch, 1), REPLAY_SECONDS)], workers=1)
    result = focused.read(scratch / "result.json")
    shutil.rmtree(scratch)
    return result


def main():
    parser = ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="mode", required=True)
    windows = commands.add_parser("_windows")
    windows.add_argument("phase", choices=("setup", *ARMS, "capture"))
    windows.add_argument("scratch", type=Path)
    windows.add_argument("cutoff", type=float)
    verifier = commands.add_parser("_receive")
    verifier.add_argument("evidence", type=Path)
    verifier.add_argument("receipt", type=Path)
    verifier.add_argument("expected", type=json.loads)
    verifier.add_argument("scratch", type=Path)
    verifier.add_argument("archive")
    verifier.add_argument("cutoff", type=float)
    verify = commands.add_parser("verify")
    verify.add_argument("evidence", type=Path)
    verify.add_argument("receipt", type=Path)
    for key in ("repository", "run", "attempt", "source", "base", "ref"):
        verify.add_argument("--" + key, required=True)
    verify.add_argument("--pr", type=int, required=True)
    verify.add_argument("--dxc-archive", type=Path)
    args = parser.parse_args()
    if args.mode == "_windows":
        worker(args.phase, args.scratch, args.cutoff)
    elif args.mode == "_receive":
        receive_worker(args.evidence, args.receipt, args.expected, args.scratch, args.archive, args.cutoff)
    else:
        expected = {"repository": args.repository, "run_id": args.run, "run_attempt": args.attempt,
                    "source_sha": args.source, "head_sha": args.source, "base_sha": args.base,
                    "pr_number": args.pr, "source_ref": args.ref}
        print(json.dumps(receive(args.evidence, args.receipt, expected, args.dxc_archive), sort_keys=True))


if __name__ == "__main__":
    main()
