"""Disposable four-frame grouped pre-filter proof; remove before final qualification."""
from argparse import ArgumentParser
from collections import Counter
from copy import deepcopy
from functools import partial
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import sys
from tempfile import mkdtemp
import time

ROOT = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "tools/ci")]
import bunt_raster_native as native
import bunt_raster_spatial as spatial
import bunt_raster_spatial_reference as reference
import focused_native_setup as focused
from indexed_cage_native import _environment, verify_inputs
from joint_material_native import FIXED_DXC_EXE
from linux_owned import Command, LinuxOwner
from nw45_point_shadow_native import require_session
from point_shadow_native import SOURCE_SECONDS, NATIVE_SECONDS, EVIDENCE_SECONDS
from raster_shader_verify import RasterShaderReplay
import runner_budget
from solid_surface_shader_verify import SolidSurfaceReplay, shared_replay_archive
import nw03_compiler as compiler
import nw05_optimizer as optimizer
import nw06_export
import nw06_raster as raster
import nwp_package as nwp
import nwp_raster as ownership
import payload

SELECTOR = "tests/pr_focused/prefilter_check.py::test_prefilter_hot_reload_native"
ROLE = "focused-prefilter-rgb-v1"
FIXTURE = "ci/pr-focused/nw254-prefilter"
EXTRA_INPUTS = (FIXTURE, SELECTOR.split("::")[0])
ARMS = ("off", "a", "b")
EXTENT = (64, 48)
RECT = (8, 0, 48, 48)
LATE = (173, 211, 239)
# The off-atlas zero-radius layers leave every texel at RGB 248. The two
# emissive factors map that flat sample to integer RTV codes, away from ties.
CAGE_RGB8 = (186, 31, 124)
BOX_RGB8 = (31, 155, 62)
VERSION = "1.8.2407.7"
REPLAY_SECONDS, RETIRE_SECONDS = 510, 90
SOURCE_HASHES = {
    "off": "8be8836670905d735d449a69cbdee124e7d30df27d9362527a0e5ec1d57f639e",
    "a": "fe99264d17384bc34d407bd94051e2495cceb390c1cffb39c378be19f7303ed5",
    "b": "bfb5bc3a77031691e191542061a8a19681417050e02002e77a3f2a988dc63f35",
}


def need(condition, reason):
    if not condition:
        raise ValueError("prefilter native: " + reason)


def sources():
    need({p.name for p in (ROOT / FIXTURE).iterdir()} == {name + ".nwgraph" for name in ARMS},
         "unexpected fixed source members")
    graphs = {}
    for name in ARMS:
        path = ROOT / FIXTURE / (name + ".nwgraph")
        need(native.digest(path) == SOURCE_HASHES[name], "frozen neutral source changed: " + name)
        graphs[name] = compiler.load_graph(path)
    recipes = {name: json.loads(graphs[name].nodes["render"].params["rgb_filter"][0]) for name in ("a", "b")}
    need(recipes["a"]["input_add_rgb8"] == [0, 0, 0]
         and recipes["b"]["input_add_rgb8"] == [128, 17, 61]
         and dict(recipes["a"], input_add_rgb8=recipes["b"]["input_add_rgb8"]) == recipes["b"],
         "edit changes more than the fixed RGB addition")
    restored = deepcopy(graphs["b"])
    restored.nodes["render"].params["rgb_filter"] = graphs["a"].nodes["render"].params["rgb_filter"]
    need(compiler.emit_semantic_graph_text(restored) == compiler.emit_semantic_graph_text(graphs["a"]),
         "A/B ordinary graph difference is not the addition")
    restored.nodes["render"].version = "6.0.0"
    del restored.nodes["render"].params["rgb_filter"]
    need(compiler.emit_semantic_graph_text(restored) == compiler.emit_semantic_graph_text(graphs["off"]),
         "Off differs in unrelated geometry or appearance")
    return graphs, recipes


def reload_contract(a, b):
    for key in ("resources", "parameters", "root_signatures", "initialization", "frame"):
        need(getattr(a, key) == getattr(b, key), "addition edit changed " + key)
    need((len(a.resources), len(a.root_signatures), len(a.parameters), len(a.shaders),
          len(a.initialization), len(a.frame)) == (18, 10, 11, 16, 75, 40), "fixed grouped program shape changed")
    need(a.frame[-1].opcode == "frame.present", "39-record body lacks its ordinary terminal present")
    changed = [(left.entry_point, right.entry_point) for left, right in zip(a.shaders, b.shaders, strict=True) if left != right]
    need(changed == [("RasterSpatialSeedCS", "RasterSpatialSeedCS")], "reload changed a role other than seed")
    need(sum(row.opcode == "init.dispatch" for row in a.initialization) == 8, "fixed INIT bank changed")
    roots = [row for row in a.root_signatures if row.family == ownership.INIT]
    need(roots and all(row.convention == ownership.INIT + ".v3" for row in roots), "not grouped v3 INIT roots")
    pools = [row for row in a.resources if row.pass_family == ownership.SPATIAL]
    need(len(pools) == 2 and all((r.width, r.height, r.size_bytes) == (17, 13, 884) for r in pools),
         "fixed scratch resources changed")
    return (8, 0)


def recovered_base(path, recipe):
    base = spatial.input_codes(path, RECT, LATE)
    counts = Counter(base.pixels)
    need(counts[CAGE_RGB8] > 0 and counts[BOX_RGB8] > 0,
         "Off lacks the two distinct neutral geometry groups")
    middle = base.width // 2
    need(all(x % base.width < middle for x, rgb in enumerate(base.pixels) if rgb == CAGE_RGB8)
         and all(x % base.width >= middle for x, rgb in enumerate(base.pixels) if rgb == BOX_RGB8),
         "Off neutral groups cross their expected content halves")
    expected, _ = reference.render(base, recipe)
    expected = reference.values(expected, LATE)
    controls = {}
    for name in ("omit-add", "omit-pre-gain-clamp"):
        changed, _ = reference.render(base, recipe, mutant=name)
        result = reference.compare(reference.float32(reference.values(changed, LATE)), expected, LATE)
        need(result["pixels_outside_value_tolerance"] > 0 or result["lattice"]["failed_pixels"] > 0,
             "fixed Off cannot reject " + name + "; stop for design amendment")
        controls[name] = result
    return base, {"rgb8_sha256": reference.code_hash(base),
                  "cage_pixels": counts[CAGE_RGB8], "box_pixels": counts[BOX_RGB8],
                  "counterfactuals": controls}


def reject_stale(a, base, recipe):
    try:
        spatial.check_output(a, RECT, base, recipe, LATE)
    except ValueError as exc:
        need("RGB differs from exact independent reference" in str(exc), "stale control failed for unrelated reason")
    else:
        raise ValueError("prefilter native: stale A accepted as B")
    return True


def capture_checks(out, packages, receipt, recipes):
    need(receipt["frames_submitted"] == receipt["frames_captured"] == 4 and len(receipt["sessions"]) == 3,
         "fixed four-frame/three-session matrix changed")
    matrix = (("off", "off", "off", ("tick_0.rgba32f",), None),
              ("hot", "a", "b", ("before-edit.rgba32f", "tick_0.rgba32f"), (8, 0)),
              ("cold", "b", "b", ("tick_0.rgba32f",), None))
    for (name, first, last, files, counts), session in zip(matrix, receipt["sessions"], strict=True):
        require_session(out / name, session, original=packages[first], final=packages[last], extent=EXTENT,
                        ticks=(0,) * len(files), filenames=files, adapter=receipt["adapter"], reload_counts=counts)
        need("--offline-frame-wait-ms" not in session["command"]
             and "offline_frame_wait_ms" not in session
             and "offline_frame_wait_ms" not in focused.read(out / name / "stats.json"),
             "ordinary frame wait was overridden")
    paths = {"a": out / "hot/before-edit.rgba32f", "hot-b": out / "hot/tick_0.rgba32f",
             "cold-b": out / "cold/tick_0.rgba32f"}
    base, off = recovered_base(out / "off/tick_0.rgba32f", recipes["b"])
    checks = {name: spatial.check_output(path, RECT, base, recipes["a" if name == "a" else "b"], LATE)
              for name, path in paths.items()}
    need(paths["a"].read_bytes() != paths["hot-b"].read_bytes(), "A/B did not change the actual capture")
    need(paths["hot-b"].read_bytes() == paths["cold-b"].read_bytes(), "hot/cold B differs bytewise")
    return {"off": off, "frames": checks, "stale_a_rejected_as_b": reject_stale(paths["a"], base, recipes["b"]),
            "hot_cold_bytes_equal": True, "frame_bytes": 4 * 64 * 48 * 16}


def worker(phase, scratch, cutoff):
    context = focused.focused_context(SELECTOR)
    out = scratch / "evidence"
    deadline = focused.guard.Deadline(cutoff, "prefilter " + phase)
    native._command_deadline = cutoff
    graphs, recipes = deadline.call("authenticate fixed neutral sources", sources)
    if phase == "setup":
        focused.build_reader(out / "reader", scratch, context, extra_inputs=EXTRA_INPUTS,
                             expires=cutoff + focused.CLEANUP_SECONDS)
        return
    bound = focused.read(out / "reader/setup.json")
    need(bound["identity"] == context, "foreign shared setup predecessor")
    tools = bound["tools"]
    deadline.call("authenticate immutable setup tools", focused.guard.verify_tools, tools, deadline)
    if phase in ARMS:
        began = time.monotonic()
        need(tools["dxc"]["sha256"] == FIXED_DXC_EXE, "foreign pinned DXC")
        build = scratch / ("build-" + phase)
        build.mkdir()
        image = build / "program.nwp"
        helper = tools["nw02"]
        env = {**os.environ, "NW_CI_SHARED_DIGEST_HELPER": helper["path"],
               "NW_CI_SHARED_DIGEST_SHA256": helper["sha256"], "NW_CI_SHARED_DIGEST_SOURCE": context["source_sha"]}
        argv = [sys.executable, "-B", str(ROOT / "tools/nodewerkc.py"), "compile-package",
                str(ROOT / FIXTURE / (phase + ".nwgraph")), str(image), "--dxc", tools["dxc"]["path"]]
        cleanup = focused.guard.Deadline(cutoff + focused.CLEANUP_SECONDS, "prefilter source retirement")
        focused.setup_command(deadline, cleanup, argv, cwd=build, env=env, log=build / "compiler.log", timeout=SOURCE_SECONDS)
        model = nwp.decode_package(image.read_bytes(), allow_dev=False)
        need(model.capability.toolchain_dxc_version == VERSION, "ordinary package uses foreign DXC")
        shutil.copyfile(image, out / "packages" / (phase + ".nwp"))
        shutil.copyfile(build / "compiler.log", out / "packages" / (phase + ".log"))
        native.save(out / "packages" / (phase + ".json"), {
            "source_sha256": SOURCE_HASHES[phase], "package_sha256": native.digest(image),
            "slots": runner_budget.build_slots(), "elapsed_seconds": time.monotonic() - began,
            "status": "passed", "compiler_retired": True})
        deadline.remaining("retire ordinary package preparation")
        return
    need(phase == "capture", "unknown private phase")
    inputs = out / "reader-inputs"
    inputs.mkdir()
    for key in ("reader", "nw02"):
        path = Path(tools[key]["path"])
        shutil.copyfile(path, inputs / path.name)
    for name in focused.RUNTIME_HEADERS:
        shutil.copyfile(scratch / "runtime/shaders/generated" / name, inputs / name)
    verify_inputs(inputs, bound)
    models = {name: nwp.decode_package((out / "packages" / (name + ".nwp")).read_bytes()) for name in ARMS}
    reload_contract(models["a"], models["b"])
    frames = out / "frames"
    frames.mkdir()
    paths = {name: out / "packages" / (name + ".nwp") for name in ARMS}
    receipt = {"identity": context, "status": "capturing", "reader_sha256": tools["reader"]["sha256"],
               "sessions": [], "frames_submitted": 0, "frames_captured": 0,
               "packages": {name: native.digest(path) for name, path in paths.items()}}
    base = None
    observed = []
    def frame(name, tick, path):
        nonlocal base
        need(tick == 0, "unexpected capture tick")
        if name == "off":
            base, _ = recovered_base(path, recipes["b"])
        else:
            spatial.check_output(path, RECT, base, recipes["a" if name == "a" else "b"], LATE)
            if name == "hot-b":
                reject_stale(frames / "hot/before-edit.rgba32f", base, recipes["b"])
            if name == "cold-b":
                need(path.read_bytes() == (frames / "hot/tick_0.rgba32f").read_bytes(), "cold B differs from hot B")
        observed.append(name)
        native.save(out / "receipt.json", receipt)
    try:
        def capture(package, ticks, folder, **options):
            began = time.monotonic()
            print("START prefilter native " + folder.name, flush=True)
            native.capture_session(Path(tools["reader"]["path"]), package, ticks, folder,
                                   receipt, cutoff, validation=True, extent=EXTENT, frame_budget=4,
                                   warp_only=True, **options)
            print(f"END prefilter native {folder.name} elapsed={time.monotonic()-began:.3f}s", flush=True)
        capture(paths["off"], (0,), frames / "off", on_frame=partial(frame, "off"))
        names = iter(("a", "hot-b"))
        capture(paths["a"], (0, 0), frames / "hot", reload_after_first=(paths["b"], 8),
                reload_expected_init_counts=(8, 0), on_frame=lambda tick, path: frame(next(names), tick, path))
        capture(paths["b"], (0,), frames / "cold", on_frame=partial(frame, "cold-b"))
        need(observed == ["off", "a", "hot-b", "cold-b"], "capture order changed")
        receipt["comparison"] = deadline.call("verify complete native observations", capture_checks,
                                               frames, receipt["packages"], receipt, recipes)
        receipt["status"] = "captured"
    except BaseException as exc:
        receipt.update(status="stopped", failure=str(exc), observed=observed)
        raise
    finally:
        native.save(out / "receipt.json", receipt)


def direct(graph, model):
    leaf = raster.lower_program(graph, EXTENT)
    generated = tuple(role.generated for role in leaf.shaders)
    shader_rows = [dict(shader_id=role.shader_id, entry_point=g.entry_point, target=g.target, family=g.family,
                        hlsl_sha256=g.hlsl_sha256, blob=s.blob,
                        measured_dxc_version=model.capability.toolchain_dxc_version)
                   for role, g, s in zip(leaf.shaders, generated, model.shaders, strict=True)]
    source_model = nw06_export.build_package(optimizer.optimize_graph(graph), document=graph, shader_rows=shader_rows,
                                            width=EXTENT[0], height=EXTENT[1], allow_test_payloads=False)
    need(source_model == model, "ordinary package differs from independently lowered source")
    return generated


def reject_control(label, call, fragment):
    try:
        call()
    except ValueError as exc:
        need(fragment in str(exc), label + " failed for an unrelated reason: " + str(exc))
    else:
        raise ValueError("prefilter native: accepted " + label)
    return True


def programs(out, graphs, replay):
    packages, roles, models, generated = {}, {}, {}, {}
    for name in ARMS:
        raw = (out / (name + ".nwp")).read_bytes()
        model = nwp.decode_package(raw, allow_dev=False)
        need(model.capability.toolchain_dxc_version == VERSION
             and model.capability.toolchain_identity == "dxc:" + VERSION
             and nwp.encode_package(model) == raw, "foreign compiler or noncanonical package")
        generated[name] = direct(graphs[name], model)
        models[name] = model
        packages[name] = sha256(raw).hexdigest()
        roles[name] = []
        for shader, source in zip(model.shaders, generated[name], strict=True):
            result = replay.verify(hlsl=source.hlsl, slot=shader.shader_id, actual_dxil=shader.blob,
                                   entry_point=source.entry_point, target=source.target, family=source.family,
                                   thread_group=source.thread_group)
            roles[name].append({"slot": shader.shader_id, "entry": source.entry_point,
                                "hlsl_sha256": source.hlsl_sha256, **result})
    need(tuple(map(len, (roles[name] for name in ARMS))) == (13, 16, 16), "delivered role matrix changed")
    reload_contract(models["a"], models["b"])
    before = replay.tooling.metrics()
    need(before["matched_slots"] == 45, "incomplete independent role attribution")
    donor = next(s for s in models["a"].shaders if s.entry_point == "RasterSpatialSeedCS")
    target = next((s, g) for s, g in zip(models["b"].shaders, generated["b"], strict=True)
                  if s.entry_point == "RasterSpatialSeedCS")
    shader, source = target
    need(donor.blob != shader.blob, "A/B have indistinguishable seed DXIL")
    seed_control = reject_control("valid A seed in B", lambda: replay.verify(
        hlsl=source.hlsl, slot=shader.shader_id, actual_dxil=donor.blob, entry_point=source.entry_point,
        target=source.target, family=source.family, thread_group=source.thread_group),
        "differs from independently compiled program")
    changed = deepcopy(graphs["b"])
    recipe = json.loads(changed.nodes["render"].params["rgb_filter"][0])
    recipe["input_add_rgb8"][0] -= 1
    changed.nodes["render"].params["rgb_filter"] = [json.dumps(recipe)]
    source_control = reject_control("changed source addition", lambda: direct(changed, models["b"]),
                                    "ordinary package differs from independently lowered source")
    need(replay.tooling.metrics()["matched_slots"] == 45, "negative replay was counted as a matched role")
    return packages, roles, {"valid_foreign_seed_rejected": seed_control, "changed_recipe_rejected": source_control}


def envelope(evidence, receipt_file, expected):
    context = focused.receive(evidence, receipt_file, ROLE, SELECTOR, expected)
    need({p.name for p in evidence.iterdir()} ==
         {payload.FILE, "receipt.json", "packages", "frames", "reader", "reader-inputs"}
         and {p.name for p in (evidence / "packages").iterdir()} ==
         {name + suffix for name in ARMS for suffix in (".nwp", ".log", ".json")}
         and {p.name for p in (evidence / "frames").iterdir()} == {"off", "hot", "cold"},
         "unexpected closed evidence members")
    bound, _ = focused.verify_setup(evidence / "reader", context, extra_inputs=EXTRA_INPUTS)
    verify_inputs(evidence / "reader-inputs", bound)
    report = focused.read(evidence / "receipt.json")
    need(report["identity"] == context and report["status"] == "passed"
         and report["reader_sha256"] == bound["tools"]["reader"]["sha256"]
         and 0 < report["setup_seconds"] <= 460 and 0 < report["source_seconds"] <= SOURCE_SECONDS
         and 0 < report["capture_seconds"] <= NATIVE_SECONDS, "foreign producer or exceeded phase budgets")
    for name in ARMS:
        row = focused.read(evidence / "packages" / (name + ".json"))
        need(row["status"] == "passed" and row["compiler_retired"] is True
             and row["source_sha256"] == SOURCE_HASHES[name]
             and row["package_sha256"] == report["packages"][name] == native.digest(evidence / "packages" / (name + ".nwp"))
             and type(row["slots"]) is int and row["slots"] > 0 and 0 < row["elapsed_seconds"] <= SOURCE_SECONDS,
             "foreign ordinary package preparation")
    return context, report


def custody_controls(evidence, receipt_file, expected, scratch):
    checks = {}
    for key, value in (("run_attempt", "999999999"), ("source_sha", "0" * 40), ("base_sha", "0" * 40)):
        need(expected[key] != value, "negative identity collides with selected identity")
        checks[key] = reject_control("foreign " + key,
            lambda: focused.receive(evidence, receipt_file, ROLE, SELECTOR, dict(expected, **{key: value})),
            "foreign focused source or attempt")
    copy = scratch / "mutated-evidence"
    shutil.copytree(evidence, copy)
    seal = focused.read(copy / payload.FILE)
    seal["files"]["packages/b.nwp"] = "0" * 64
    native.save(copy / payload.FILE, seal)
    checks["hash"] = reject_control("changed package hash", lambda: focused.receive(
        copy, receipt_file, ROLE, SELECTOR, expected), "focused payload custody differs")
    native.save(copy / payload.FILE, focused.read(evidence / payload.FILE))
    package = copy / "packages/b.nwp"
    package.write_bytes(package.read_bytes() + b"tamper")
    checks["package"] = reject_control("changed package bytes", lambda: focused.receive(
        copy, receipt_file, ROLE, SELECTOR, expected), "focused payload custody differs")
    frame = copy / "frames/off/tick_0.rgba32f"
    raw = bytearray(frame.read_bytes())
    import struct
    struct.pack_into("<f", raw, 0, 1.)
    frame.write_bytes(raw)
    checks["frame"] = reject_control("changed actual bar pixel", lambda: spatial.input_codes(frame, RECT, LATE),
                                      "letterbox bars differ from exact opaque black")
    return checks


def receive_worker(evidence, receipt_file, expected, scratch, archive, cutoff):
    deadline = focused.guard.Deadline(cutoff, "prefilter independent receiving")
    context, report = deadline.call("authenticate selected attempt and closed custody", envelope,
                                    evidence, receipt_file, expected)
    graphs, recipes = deadline.call("authenticate exact ordinary sources", sources)
    with shared_replay_archive(scratch / "dxc.tar.gz", owned_group=True), SolidSurfaceReplay(
            archive=Path(archive) if archive else None, expires=cutoff) as tooling:
        packages, roles, controls = programs(evidence / "packages", graphs, RasterShaderReplay(tooling))
        metrics = tooling.metrics()
    measured = deadline.call("independently recompute actual frame observations", capture_checks,
                              evidence / "frames", packages, report, recipes)
    need(packages == report["packages"] and measured == report["comparison"], "producer comparison differs")
    controls["custody"] = deadline.call("reject foreign attempt, source, hash, package and frame",
        custody_controls, evidence, receipt_file, expected, scratch)
    deadline.call("write complete independent result", native.save, scratch / "result.json", {
        "identity": context, "status": "passed", "packages": packages, "roles": roles,
        "replay": metrics, "comparison": measured, "negative_controls": controls})


def receive(evidence, receipt, expected, output, archive=None):
    need(not output.exists(), "fresh independent receiver output required")
    output.mkdir(parents=True)
    scratch = Path(mkdtemp(prefix="prefilter-receive-")).resolve()
    need(not scratch.is_relative_to(ROOT), "receiver scratch must be outside source checkout")
    owner = LinuxOwner(REPLAY_SECONDS, RETIRE_SECONDS)
    argv = [sys.executable, "-B", __file__, "_receive", str(evidence.resolve(strict=True)),
            str(receipt.resolve(strict=True)), json.dumps(expected), str(scratch),
            str(archive.resolve(strict=True)) if archive else "", str(owner.work_end)]
    began = time.monotonic()
    observed = {"status": "started", "work_seconds": REPLAY_SECONDS, "retire_seconds": RETIRE_SECONDS,
                "scratch": str(scratch), "identity": expected, "workers": 1}
    try:
        owner.run([Command("prefilter-receiver", argv, scratch, _environment(scratch, 1), REPLAY_SECONDS)], workers=1)
        result = focused.read(scratch / "result.json")
        terminal = focused.guard.Deadline(owner.hard_end, "prefilter retired receiver")
        terminal.call("save closed independent result", native.save, output / "result.json", result)
        terminal.call("remove retired receiver scratch", shutil.rmtree, scratch)
        observed.update(status="passed", owners_retired=True, result_sha256=native.digest(output / "result.json"))
        return result
    except BaseException as exc:
        observed.update(status="stopped", failure=str(exc), notes=getattr(exc, "__notes__", []))
        raise
    finally:
        observed["elapsed_seconds"] = time.monotonic() - began
        native.save(output / "owner.json", observed)


def main():
    parser = ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="mode", required=True)
    windows = commands.add_parser("_windows")
    windows.add_argument("phase", choices=("setup", *ARMS, "capture"))
    windows.add_argument("scratch", type=Path)
    windows.add_argument("cutoff", type=float)
    worker_parser = commands.add_parser("_receive")
    worker_parser.add_argument("evidence", type=Path)
    worker_parser.add_argument("receipt", type=Path)
    worker_parser.add_argument("expected", type=json.loads)
    worker_parser.add_argument("scratch", type=Path)
    worker_parser.add_argument("archive")
    worker_parser.add_argument("cutoff", type=float)
    verify = commands.add_parser("verify")
    verify.add_argument("evidence", type=Path)
    verify.add_argument("receipt", type=Path)
    verify.add_argument("output", type=Path)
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
        print(json.dumps(receive(args.evidence, args.receipt, expected, args.output, args.dxc_archive), sort_keys=True))


def seal_evidence(stage, output, scratch, context, owner, phase_start, timings):
    terminal = focused.guard.Deadline(min(phase_start + EVIDENCE_SECONDS, owner.work_end),
                                      "retired pre-filter custody")
    focused.command_notice(f"START prefilter evidence seal work_seconds={max(0., terminal.expires-phase_start):.3f}")
    try:
        receipt = terminal.call("read captured receipt", focused.read, stage / "receipt.json")
        receipt.update(status="passed", **timings)
        terminal.call("record completed native phases", native.save, stage / "receipt.json", receipt)
        terminal.call("copy retired evidence", shutil.copytree, stage, output, dirs_exist_ok=True)
        terminal.call("remove retired private scratch", shutil.rmtree, scratch)
        terminal.call("seal retired evidence", focused.seal, output, ROLE, context, terminal)
    except BaseException as first:
        focused.command_notice(f"FAIL prefilter evidence seal elapsed={time.monotonic()-phase_start:.3f}s reason={first}")
        raise
    # Timing stays in the phase log; a successful sealed payload is immutable.
    focused.command_notice(f"END prefilter evidence seal elapsed={time.monotonic()-phase_start:.3f}s")


def retain_failure(first, phase, phase_start, stage, output, scratch, owner):
    observed = time.monotonic()
    cleanup = focused.guard.Deadline(min(owner.hard_end, observed + focused.CLEANUP_SECONDS),
                                     "prefilter failure custody")
    record = {"status": "stopped", "phase": phase, "reason": str(first),
              "phase_elapsed_seconds": observed - phase_start, "secondary_errors": [],
              "stage_copy": "pending" if stage.is_dir() else "not_needed"}

    def note(operation, error):
        detail = operation + ": " + str(error)
        record["secondary_errors"].append(detail)
        first.add_note(detail)

    def stopped_record():
        record["surviving_paths"] = {name: str(path) for name, path in
            (("output", output), ("stage", stage), ("scratch", scratch)) if path.is_dir()}
        record["success_seal_present"] = (output / payload.FILE).is_file()
        try:
            cleanup.call("record stopped evidence", focused.guard.save_failure, output / "failure.json", record)
        except BaseException as secondary:
            note("stopped evidence record failed", secondary)

    # Retain the causal failure before a best-effort copy can fail or expire.
    stopped_record()
    if stage.is_dir():
        try:
            cleanup.call("retain stopped partial evidence", shutil.copytree, stage, output, dirs_exist_ok=True)
            record["stage_copy"] = "copied"
        except BaseException as secondary:
            record["stage_copy"] = "failed"
            note("partial evidence copy failed", secondary)
    try:
        cleanup.call("invalidate unsuccessful seal", (output / payload.FILE).unlink, missing_ok=True)
    except BaseException as secondary:
        note("unsuccessful seal invalidation failed", secondary)
    # This is a stopped receipt, never an edit to a successful sealed result.
    stopped_record()
    first.add_note("surviving evidence paths: " + json.dumps(record["surviving_paths"], sort_keys=True))


def produce():
    need(sys.platform == "win32" and focused.development.selectors(os.environ["FOCUSED_TESTS_JSON"]) == [SELECTOR],
         "select exactly the frozen native pre-filter proof")
    context = focused.focused_context(SELECTOR)
    output = ROOT / "build/pr-focused/evidence/prefilter"
    need(not output.exists(), "fresh evidence root required")
    output.mkdir(parents=True)
    scratch = Path(mkdtemp(prefix="prefilter-", dir=os.environ["RUNNER_TEMP"])).resolve()
    need(not scratch.is_relative_to(ROOT), "private scratch must be outside checkout")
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
        need(remaining > 0, "worker expired before launch")
        command = runner_budget.OwnedBuilds(remaining, setup_work, setup_work, reserve, hard_end=cutoff + reserve)
        argv = [sys.executable, "-B", __file__, "_windows", phase, str(scratch), str(cutoff)]
        command.call("prefilter/" + phase, family, argv, cwd=working, env=_environment(working, slots), phase="build")
    phase = "setup"
    try:
        began = time.monotonic()
        run("setup", runner_budget.hosted_build_slots(), owner.family(),
            owner.work_end - SOURCE_SECONDS - NATIVE_SECONDS - EVIDENCE_SECONDS)
        setup_seconds = time.monotonic() - began
        phase, began = "parallel ordinary packages", time.monotonic()
        end = min(began + SOURCE_SECONDS, owner.work_end - NATIVE_SECONDS - EVIDENCE_SECONDS)
        tasks = [("prefilter/" + name, ROLE, partial(run, name, cutoff=end)) for name in ARMS]
        allocation = runner_budget.run_independent_owned(tasks, owner=owner)
        allocation.require_success()
        source_seconds = time.monotonic() - began
        phase, began = "serial WARP capture", time.monotonic()
        run("capture", 1, owner.family(), min(began + NATIVE_SECONDS, owner.work_end - EVIDENCE_SECONDS))
        capture_seconds = time.monotonic() - began
        phase, began = "closed evidence seal", time.monotonic()
        seal_evidence(stage, output, scratch, context, owner, began,
                      {"setup_seconds": setup_seconds, "source_seconds": source_seconds,
                       "capture_seconds": capture_seconds})
    except BaseException as first:
        retain_failure(first, phase, began, stage, output, scratch, owner)
        raise


if __name__ == "__main__":
    main()
