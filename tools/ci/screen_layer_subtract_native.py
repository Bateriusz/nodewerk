"""Neutral Common screen-layer readback and independent focused receipt replay."""
from __future__ import annotations

import argparse
from fractions import Fraction
import json
import math
import os
from pathlib import Path
import shutil
import struct
import sys
from tempfile import mkdtemp
import time

import bunt_raster_native as native
import focused_native_setup as focused
from joint_material_native import FIXED_DXC_EXE
from linux_owned import Command, LinuxOwner
from nw45_point_shadow_native import require_session, role_key, verify_observer
from nw45_rounded_rect_native import EXTENT, observer_source, parsed, rewrite
import payload
from point_shadow_native import EVIDENCE_SECONDS, NATIVE_SECONDS, SOURCE_SECONDS
import runner_budget
from solid_surface_shader_verify import SolidSurfaceReplay, shared_replay_archive

from film_role_demand import authored_cues, known_material_markers, resolve
import nw03_compiler as compiler
import nw20_whole_film as whole


ROOT = native.ROOT
SELECTOR = "tests/focused_windows_screen_layers.py::test_subtractive_common_native_readback"
ROLE = "focused-common-screen-subtract.v1"
FIXTURE = "fixtures/release-samples/screen-layers/neutral.nwgraph"
ARMS = ("off", "ordered", "reversed")
TICKS = (0, 600)
SESSIONS = tuple((name, name, TICKS) for name in ARMS) + (("fresh", "ordered", TICKS[1:]),)
FRAMES = sum(len(ticks) for _, _, ticks in SESSIONS)
WIDTH, HEIGHT = EXTENT
RECT = (16384, 0, 49152, 65536)
MISS = (1.25, .625, .375)
ADD = (16, 48, 80)
MULTIPLY = (128, 192, 224)
SUBTRACT = ((64, 96, 32), (192, 16, 128))
RGB_ROUNDING = 8 * 2**-24


def need(condition, reason):
    if not condition:
        raise ValueError("Common screen subtract: " + reason)


def source_bytes(name):
    """Keep the stock scene and move the view so every ray misses its objects."""
    original = (ROOT / FIXTURE).read_bytes()
    _, _, scene, settings = parsed(original)
    shot, = scene["cameras"][0]["shots"]
    shot["target"] = [0, 0, 4]
    settings.pop("effects")
    settings.pop("flashes")
    settings["rendering"].update(width=WIDTH, height=HEIGHT, miss_radiance=list(MISS), shadows=False)
    if name != "off":
        def layer(blend, codes):
            return {"blend": blend, "rect_q16": list(RECT), "base_rgb_q16": [0, 0, 0],
                    "offset_q16": [code * 256 for code in codes]}

        subtract = layer("subtract", SUBTRACT[0])
        del subtract["offset_q16"]
        subtract["offset_track"] = {"interpolation": "step", "keys": [
            {"tick": tick, "value_q16": [code * 256 for code in codes]}
            for tick, codes in zip(TICKS, SUBTRACT, strict=True)]}
        rows = [layer("add", ADD), subtract, layer("multiply", MULTIPLY)]
        settings["screen_layers"] = {"version": 2, "layers": rows if name == "ordered" else list(reversed(rows))}
    return rewrite(original, {"setting nw05_output_width": str(WIDTH), "setting nw05_output_height": str(HEIGHT),
                              "  param production": json.dumps(json.dumps(settings, sort_keys=True)),
                              "  param scene": json.dumps(json.dumps(scene, sort_keys=True))})


def observer(path):
    document, program = observer_source(path)
    atlas = whole.overlay_atlas(program, EXTENT, observer=True)
    lowering = whole.lower_program(document, program, atlas, EXTENT, observer=True)
    cues = tuple(authored_cues(program))
    cue, = cues
    demands = resolve(lowering[3], lowering[5], cues, known_markers=known_material_markers())
    expected = () if path.stem == "off" else (("screen_layers", 2),)
    need(tuple((f.name, f.version) for f in cue.features) == expected and cue.begin == cue.local_start == 0
         and cue.end > max(TICKS) and tuple(r.entry for r in demands) == (() if not expected else ("CSMain",)),
         "wrong one-cue source, feature, or scheduled primary")
    return document, program, atlas, lowering


def rgb_reference(rgb, tick, name):
    """Independent rational operation order applied to the measured off pixel."""
    steps = ("add", "subtract", "multiply") if name == "ordered" else ("multiply", "subtract", "add")
    factors = {"add": ADD, "subtract": SUBTRACT[int(tick >= TICKS[1])], "multiply": MULTIPLY}
    result = tuple(map(Fraction, rgb))
    for operation in steps:
        codes = factors[operation]
        clamped = [max(0, min(1, value)) for value in result]
        if operation == "add":
            result = tuple(min(1, value + Fraction(code, 255)) for value, code in zip(clamped, codes, strict=True))
        elif operation == "subtract":
            result = tuple(max(0, value - Fraction(code, 255)) for value, code in zip(clamped, codes, strict=True))
        else:
            result = tuple(value * Fraction(code, 255) for value, code in zip(clamped, codes, strict=True))
    return tuple(map(float, result))


def verify_frames(out):
    count = WIDTH * HEIGHT

    def frame(name, tick):
        raw = (out / name / f"tick_{tick}.rgba32f").read_bytes()
        need(len(raw) == count * 16, "wrong native readback extent")
        return raw, struct.iter_unpack("<4f", raw)

    maximum, difference = 0., 0.
    for tick in TICKS:
        data, base = frame("off", tick)
        ordered_data, ordered = frame("ordered", tick)
        reversed_data, reversed_pixels = frame("reversed", tick)
        need(len({data, ordered_data, reversed_data}) == 3, "off and both operation orders must differ")
        tangent = math.tan(math.pi / 8)
        for index, (before, left, right) in enumerate(zip(base, ordered, reversed_pixels, strict=True)):
            y, x = divmod(index, WIDTH)
            qx = ((2*x + 1)/WIDTH - 1) * (WIDTH/HEIGHT) * tangent
            qy = (1 - (2*y + 1)/HEIGHT) * tangent
            sky = max(0., qy / math.sqrt(1 + qx*qx + qy*qy))
            analytic = tuple(c + sky*v for c, v in zip(MISS, (.10, .14, .22), strict=True))
            need(all(a == 1 and all(map(math.isfinite, (r, g, b))) for r, g, b, a in (before, left, right))
                 and max(abs(a - b) for a, b in zip(before[:3], analytic, strict=True)) <= 2e-6,
                 "off frame is not the independent miss-radiance control")
            # The exact half-open coverage contains x=40 through x=119.
            if not 40 <= x < 120:
                need(before == left == right, "layer changed an uncovered pixel")
                continue
            for name, actual in (("ordered", left), ("reversed", right)):
                expected = rgb_reference(before[:3], tick, name)
                error = max(abs(a - b) for a, b in zip(actual[:3], expected, strict=True))
                need(error <= RGB_ROUNDING, "covered output differs from ordered rational RGB")
                maximum = max(maximum, error)
            difference = max(difference, *(abs(a-b) for a, b in zip(left[:3], right[:3], strict=True)))
        if tick == TICKS[-1]:
            fresh, _ = frame("fresh", tick)
            need(fresh == ordered_data, "fresh session changed the same authored tick")
    need((out / "ordered" / f"tick_{TICKS[0]}.rgba32f").read_bytes() != ordered_data,
         "keyed distinction is absent")
    return {"max_rgb_error": maximum, "max_order_difference": difference, "frames": FRAMES, "pixels_per_frame": count}


def owned_environment(root, slots):
    temporary = root / "tmp"
    temporary.mkdir()
    env = runner_budget.child_environment(slots)
    for key in ("NODEWERK_NW03_TEST_DIGEST", "NW_CI_SHARED_DIGEST_HELPER", "NW_CI_SHARED_DIGEST_SHA256",
                "NW_CI_SHARED_DIGEST_SOURCE"):
        env.pop(key, None)
    env.update(TEMP=str(temporary), TMP=str(temporary), TMPDIR=str(temporary), PYTHONDONTWRITEBYTECODE="1")
    return env


def windows_phase(name, scratch, deadline):
    context = focused.focused_context(SELECTOR)
    work = focused.guard.Deadline(deadline, "focused common " + name)
    native._command_deadline = deadline
    stage = scratch / "evidence"
    reader = stage / "reader"
    runtime = scratch / "runtime"
    request = scratch / "runtime.json"
    if name == "graphics":
        cleanup = focused.guard.Deadline(deadline + focused.CLEANUP_SECONDS, "Common graphics tools retirement")
        focused.prepare_graphics_tools(reader, work, cleanup)
        return
    if name == "runtime":
        started = time.monotonic()
        cleanup = focused.guard.Deadline(deadline + focused.CLEANUP_SECONDS, "Common runtime retirement")
        tools = focused.prepare_reader_runtime(reader, scratch, context, work, cleanup, minimal=True)
        helper = runtime / "nw_graph_cli.exe"
        identity = {"path": str(helper), "sha256": native.digest(helper)}
        with compiler._verified_nw02_executable(helper, runtime, expected_hash=identity["sha256"]):
            work.remaining("authenticate private graph helper")
        native.save(request, {"identity": context, "started": started, "tools": tools, "nw02": identity})
        return

    prepared = focused.read(request)
    need(prepared["identity"] == context, "foreign runtime predecessor")
    if name == "reader":
        focused.build_reader(reader, scratch, context, extra_inputs=(FIXTURE,),
                             expires=deadline + focused.CLEANUP_SECONDS,
                             prepared_runtime=(prepared["started"], prepared["tools"], prepared["nw02"]))
        return

    if name in ARMS:
        arm = stage / name
        arm.mkdir()
        graph = arm / (name + ".nwgraph")
        graph.write_bytes(source_bytes(name))
        helper = prepared["nw02"]
        dxc = {key: prepared["tools"]["files"][file] for key, file in zip(
            ("dxc", "dxcompiler.dll", "dxil.dll"), focused.DXC_FILES, strict=True)}
        tools = {**dxc, "nw02": helper}
        focused.guard.verify_tools(tools, work)
        os.environ.update(NW_CI_SHARED_DIGEST_HELPER=helper["path"], NW_CI_SHARED_DIGEST_SHA256=helper["sha256"],
                          NW_CI_SHARED_DIGEST_SOURCE=context["source_sha"])
        document, program = observer_source(graph)
        atlas = whole.overlay_atlas(program, EXTENT, observer=True)
        parts = scratch / name / "dxc"
        parts.mkdir()
        raw, _, _, _ = whole.compile_whole(document, program, atlas, dxc=dxc["dxc"]["path"],
                                           cache_dir=None, optimization="O2", allow_unpinned_dxc=False,
                                           stage=parts, render_extent=EXTENT, observer=True)
        (arm / "scene.nwp").write_bytes(raw)
        focused.guard.verify_tools(tools, work)
        return

    need(name == "capture", "unknown Common producer phase")
    bound = focused.read(reader / "setup.json")
    need(bound["identity"] == context and bound["tools"]["nw02"] == prepared["nw02"], "reader is from a foreign setup")
    focused.guard.verify_tools(bound["tools"], work)
    inputs = stage / "reader-inputs"
    inputs.mkdir()
    for who in ("reader", "nw02"):
        tool = Path(bound["tools"][who]["path"])
        shutil.copyfile(tool, inputs / tool.name)
    for header in focused.RUNTIME_HEADERS:
        shutil.copyfile(runtime / "shaders" / "generated" / header, inputs / header)
    verify_reader_inputs(inputs, bound)
    frames = stage / "frames"
    frames.mkdir()
    receipt = {"identity": context, "reader_sha256": bound["tools"]["reader"]["sha256"],
               "sessions": [], "frames_submitted": 0, "frames_captured": 0}
    for session, arm, ticks in SESSIONS:
        package = stage / arm / "scene.nwp"
        work.remaining("begin isolated WARP " + session)
        print(f"START Common readback {session} ticks={ticks}", flush=True)
        began = time.monotonic()
        folder = frames / session
        observed = native.capture_session(Path(bound["tools"]["reader"]["path"]), package, ticks,
                                          folder, receipt, deadline, validation=True, warp_only=True,
                                          extent=EXTENT, frame_budget=FRAMES, linear_rgb=True)
        native.save(folder / "events.json", observed["events"])
        print(f"END Common readback {session} elapsed={time.monotonic()-began:.3f}s", flush=True)
    need(receipt["frames_submitted"] == receipt["frames_captured"] == FRAMES, "incomplete WARP readback")
    receipt["comparison"] = work.call("validate all raw RGB against exact controls", verify_frames, frames)
    focused.guard.verify_tools(bound["tools"], work)
    native.save(stage / "receipt.json", receipt)


def produce():
    need(sys.platform == "win32" and focused.development.selectors(os.environ["FOCUSED_TESTS_JSON"]) == [SELECTOR],
         "select exactly the Common subtract Windows focused node")
    out = ROOT / "build/pr-focused/evidence/common-screen-subtract"
    need(out.resolve().is_relative_to(ROOT) and not out.exists(), "expected a fresh focused evidence directory")
    out.mkdir(parents=True)
    scratch = Path(mkdtemp(prefix="common-screen-subtract-", dir=os.environ["RUNNER_TEMP"])).resolve()
    need(not scratch.is_relative_to(ROOT), "private builds must be outside the checkout")
    (scratch / "evidence" / "reader").mkdir(parents=True)
    setup_work = focused.SETUP_SECONDS - focused.CLEANUP_SECONDS
    owner = runner_budget.OwnedBuilds(setup_work + SOURCE_SECONDS + NATIVE_SECONDS + EVIDENCE_SECONDS,
                                      setup_work, max(SOURCE_SECONDS, NATIVE_SECONDS), focused.CLEANUP_SECONDS)
    setup_end = owner.work_end - SOURCE_SECONDS - NATIVE_SECONDS - EVIDENCE_SECONDS
    stage = "runtime"

    def command(name, slots, family, cutoff, phase="build"):
        private = scratch / name
        private.mkdir()
        limit = min(cutoff, owner.work_end)
        left = limit - time.monotonic()
        need(left > 0, "phase expired before launch: " + name)
        args = [sys.executable, "-B", __file__, "_windows", name, str(scratch), str(limit)]
        command_window = runner_budget.OwnedBuilds(left, owner.configure_work, owner.build_work,
                                                   owner.cleanup, hard_end=limit + owner.cleanup)
        command_window.call("screen-subtract/" + name, family, args, cwd=private,
                            env=owned_environment(private, slots), phase=phase)

    try:
        began = time.monotonic()
        command("runtime", runner_budget.hosted_build_slots(), owner.family(), setup_end, "configure")
        runtime_seconds = time.monotonic() - began
        stage = "independent shader arms and reader"
        began = time.monotonic()
        source_end = min(began + SOURCE_SECONDS, owner.work_end - NATIVE_SECONDS - EVIDENCE_SECONDS)
        tasks = [("screen-subtract/reader", ROLE,
                  lambda slots, family: command("reader", slots, family, setup_end, "configure")),
                 ("screen-subtract/graphics", ROLE,
                  lambda slots, family: command("graphics", slots, family, setup_end, "configure"))]
        for name in ARMS:
            tasks.append(("screen-subtract/" + name, ROLE,
                          lambda slots, family, arm=name: command(arm, slots, family, source_end)))
        runner_budget.run_independent_owned(tasks, owner=owner).require_success()
        prepare_seconds = time.monotonic() - began
        stage = "serial WARP readbacks"
        began = time.monotonic()
        command("capture", 1, owner.family(), min(began + NATIVE_SECONDS, owner.work_end - EVIDENCE_SECONDS))
        capture_seconds = time.monotonic() - began
        stage = "closed evidence seal"
        terminal = focused.guard.Deadline(owner.work_end, "completed Common proof evidence")
        staged = scratch / "evidence"
        report = focused.read(staged / "receipt.json")
        report.update(status="passed", runtime_seconds=runtime_seconds, prepare_seconds=prepare_seconds,
                      capture_seconds=capture_seconds)
        native.save(staged / "receipt.json", report)
        terminal.call("copy retired evidence", shutil.copytree, staged, out, dirs_exist_ok=True)
        terminal.call("retire the private reader and compiler roots", shutil.rmtree, scratch)
        focused.seal(out, ROLE, report["identity"], terminal)
    except BaseException as first:
        # This directory is never a TemporaryDirectory. A possibly live worker
        # or descendant keeps its exact inputs, temporary files and build roots.
        try:
            focused.guard.save_failure(out / "receipt.json", {"status": "stopped", "phase": stage,
                                       "reason": str(first), "scratch": str(scratch)})
        except Exception as secondary:
            first.add_note("capture failure receipt: " + str(secondary))
        raise


def receive_owned(out, focused_receipt, expected, scratch, archive, cutoff):
    work = focused.guard.Deadline(cutoff, "Common subtract independent program replay")
    context = focused.receive(out, focused_receipt, ROLE, SELECTOR, expected)
    need({p.name for p in out.iterdir()} == {"reader", "reader-inputs", "frames", "receipt.json", payload.FILE, *ARMS},
         "foreign or missing native evidence member")
    bound, _ = focused.verify_setup(out / "reader", context, extra_inputs=(FIXTURE,))
    verify_reader_inputs(out / "reader-inputs", bound)
    receipt = focused.read(out / "receipt.json")
    need(receipt["identity"] == context and receipt["status"] == "passed"
         and receipt["reader_sha256"] == bound["tools"]["reader"]["sha256"]
         and 0 < receipt["runtime_seconds"] < focused.SETUP_SECONDS
         and 0 < receipt["prepare_seconds"] < focused.SETUP_SECONDS + SOURCE_SECONDS
         and 0 < receipt["capture_seconds"] <= NATIVE_SECONDS
         and receipt["frames_submitted"] == receipt["frames_captured"] == FRAMES,
         "missing exact-source observed reader, budget, or frame count")
    need({p.name for p in (out / "frames").iterdir()} == {name for name, _, _ in SESSIONS},
         "wrong capture directory inventory")
    models, packages, roles, keys = {}, {}, {}, {}
    latest = Path(archive).resolve(strict=True) if archive else None
    with shared_replay_archive(scratch / "dxc.tar.gz", owned_group=True), SolidSurfaceReplay(
            archive=latest, expires=work.expires) as replay:
        for arm in ARMS:
            work.remaining("start source and role replay " + arm)
            directory = out / arm
            graph = directory / (arm + ".nwgraph")
            package = directory / "scene.nwp"
            need({p.name for p in directory.iterdir()} == {graph.name, package.name} and graph.read_bytes() == source_bytes(arm),
                 "neutral source or package inventory differs: " + arm)
            raw = package.read_bytes()
            packages[arm] = native.digest(package)
            independent = observer(graph)
            model = verify_observer(raw, *independent)
            models[arm] = model
            roles[arm] = []
            for generated, actual in zip(independent[3][5], model.shaders, strict=True):
                slot = keys.setdefault(role_key(generated), len(keys))
                options = {"hlsl": generated.hlsl, "slot": slot, "actual_dxil": actual.blob}
                if generated.entry_point == "FilmCompose":
                    result = replay.verify_layered_compositor(**options)
                else:
                    result = replay.verify(**options, entry_point=generated.entry_point)
                roles[arm].append({"slot": actual.shader_id, "entry": generated.entry_point, **result})
                if arm == "ordered" and generated.entry_point == "CSMain":
                    ordered_primary = generated, slot
        expected, slot = ordered_primary
        donor, = (s for s in models["reversed"].shaders if s.entry_point == expected.entry_point)
        try:
            replay.verify(hlsl=expected.hlsl, slot=slot, actual_dxil=donor.blob, entry_point=expected.entry_point)
        except ValueError as exc:
            need("sealed primary differs from independently compiled program" in str(exc), "wrong donor rejection: " + str(exc))
        else:
            raise ValueError("a valid reversed-order shader inherited ordered approval")
        metrics = replay.metrics()
    need(metrics["matched_slots"] == len(ARMS) * 4 and metrics["distinct_compiles"] == len(keys),
         "incomplete independent shader replay")
    for arm in ARMS[1:]:
        for stock, actual in zip(models["off"].shaders, models[arm].shaders, strict=True):
            need((stock.blob != actual.blob) == (stock.entry_point == "CSMain"),
                 "nonprimary shader changed or subtraction did not affect the primary")
    for (name, arm, ticks), session in zip(SESSIONS, receipt["sessions"], strict=True):
        work.call("verify retired reader " + name, require_session, out / "frames" / name, session,
                  original=packages[arm], final=packages[arm], extent=EXTENT, ticks=ticks,
                  filenames=tuple(f"tick_{tick}.rgba32f" for tick in ticks), adapter=receipt["adapter"], linear_rgb=True)
    comparison = work.call("recompute every raw RGB comparison", verify_frames, out / "frames")
    need(comparison == receipt["comparison"], "producer RGB record differs from independent verification")
    native.save(scratch / "result.json", {"identity": context, "status": "passed", "adapter": receipt["adapter"],
                                         "reader_sha256": receipt["reader_sha256"], "packages": packages,
                                         "roles": roles, "replay": metrics, "comparison": comparison})


def verify_reader_inputs(directory, bound):
    expected = {**bound["runtime_headers"], "nw_graph_cli.exe": bound["tools"]["nw02"]["sha256"],
                "nodewerk-studio-preview.exe": bound["tools"]["reader"]["sha256"]}
    need({p.name for p in directory.iterdir()} == set(expected)
         and all(native.digest(directory / name) == digest for name, digest in expected.items())
         and bound["tools"]["dxc"]["sha256"] == FIXED_DXC_EXE, "foreign reader, graph helper, headers, or pinned compiler")


def receive(out, focused_receipt, expected, archive=None):
    scratch = Path(mkdtemp(prefix="common-screen-subtract-receive-")).resolve()
    need(not scratch.is_relative_to(ROOT), "independent replay needs private external scratch")
    # Keep one private replay instance so exact duplicate generated source
    # keys reuse compiled programs. All four entries per arm are verified.
    owner = LinuxOwner(600, EVIDENCE_SECONDS)
    dxc_archive = str(archive.resolve(strict=True)) if archive else ""
    argv = [sys.executable, "-B", __file__, "_receive", str(out.resolve(strict=True)),
            str(focused_receipt.resolve(strict=True)), json.dumps(expected), str(scratch), dxc_archive,
            str(owner.work_end)]
    owner.run([Command("screen-subtract-receiver", argv, scratch, owned_environment(scratch, 1), 600)], workers=1)
    result = focused.read(scratch / "result.json")
    shutil.rmtree(scratch)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest="mode", required=True)
    windows = modes.add_parser("_windows")
    windows.add_argument("phase", choices=("runtime", "reader", "graphics", *ARMS, "capture"))
    windows.add_argument("scratch", type=Path)
    windows.add_argument("cutoff", type=float)
    worker = modes.add_parser("_receive")
    worker.add_argument("evidence", type=Path)
    worker.add_argument("focused_receipt", type=Path)
    worker.add_argument("identity", type=json.loads)
    worker.add_argument("scratch", type=Path)
    worker.add_argument("archive")
    worker.add_argument("cutoff", type=float)
    verify = modes.add_parser("verify")
    verify.add_argument("evidence", type=Path)
    verify.add_argument("focused_receipt", type=Path)
    for name in ("repository", "run", "attempt", "source", "base", "ref"):
        verify.add_argument("--" + name, required=True)
    verify.add_argument("--pr", required=True, type=int)
    verify.add_argument("--dxc-archive", type=Path)
    args = parser.parse_args()
    if args.mode == "_windows":
        windows_phase(args.phase, args.scratch, args.cutoff)
    elif args.mode == "_receive":
        receive_owned(args.evidence, args.focused_receipt, args.identity, args.scratch, args.archive, args.cutoff)
    else:
        expected = {"repository": args.repository, "run_id": args.run, "run_attempt": args.attempt,
                    "source_sha": args.source, "head_sha": args.source, "base_sha": args.base,
                    "pr_number": args.pr, "source_ref": args.ref}
        print(json.dumps(receive(args.evidence, args.focused_receipt, expected, args.dxc_archive), sort_keys=True))


if __name__ == "__main__":
    main()
