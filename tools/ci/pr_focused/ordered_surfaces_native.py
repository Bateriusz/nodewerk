"""Disposable neutral RDL7 INIT observation and independent Linux receiving.

This establishes a bounded native buffer observation with the approved RDL7
normal/UV limits. Tick zero is a lifecycle smoke, not a pixel oracle.
Delete this helper with the other focused-only machinery before final review.
"""
from __future__ import annotations

import argparse
from dataclasses import replace
from functools import partial
from hashlib import sha256
import json
import math
import os
from pathlib import Path, PureWindowsPath
import shutil
import struct
import sys
from tempfile import mkdtemp
import time

ROOT = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "tools/ci")]
import bunt_raster_native as native
import channels15_reference as image_reference
import focused_native_setup as focused
from joint_material_native import FIXED_DXC_EXE
from linux_owned import Command, LinuxOwner
import nw03_compiler as compiler
import nw06_retained as retained
import nw06_retained_layout as abi
import nw06_retained_prototype as prototype
import nw06_retained_surface_layout as layout
import nw06_static_group as groups
import nwp_package as nwp
import nwp_retained
import payload
from point_shadow_native import SOURCE_SECONDS, NATIVE_SECONDS, EVIDENCE_SECONDS
from raster_shader_verify import RasterShaderReplay
import runner_budget
from screen_layer_subtract_native import owned_environment, verify_reader_inputs
from solid_surface_shader_verify import SolidSurfaceReplay, shared_replay_archive

FIXTURE = "fixtures/graphs/channels15/neutral-ordered-surfaces.nwgraph"
SELECTOR = "tests/pr_focused/test_ordered_surfaces_native.py::test_ordered_surfaces_init_windows"
ROLE = "focused-neutral-ordered-surfaces-init.v1"
EVIDENCE = "ordered-surfaces-init"
EXTENT = (96, 96)
VERSION = "1.8.2407.7"
RECEIVE_SECONDS = 600
NUMERIC_STATUS = "within approved INIT normal/UV bounds; no pixel acceptance"
NUMERIC_LIMITS = {"normal": 2e-5, "uv": 2e-5}


def need(condition, reason):
    if not condition:
        raise ValueError("ordered surfaces INIT: " + reason)


def source_document():
    """Ordinary source10 authoring with four distinguishable integer controls."""
    document = compiler.load_graph(ROOT / FIXTURE)
    # This accepted source edit exercises the non-power-of-two cap reciprocal
    # and exact cylindrical-branch cancellation on the actual native kernel.
    # Raw subnormal controls remain a separately admitted packet-only case;
    # source10 keeps its normal-or-zero numeric spelling contract.
    recipe = json.loads(document.nodes["shell"].params["recipe"][0])
    recipe.update(sectors=27, stacks=20, uv_scale=4,
                  uv_offset=[-4.423782229423523e-9, .125, -.125])
    document.nodes["shell"].params["recipe"] = [json.dumps(recipe, separators=(",", ":"))]
    for index in range(4):
        node = document.nodes[f"image{index}"]
        recipe = json.loads(node.params["recipe"][0])
        rectangle, = recipe["branches"][0]["rectangles"]
        rectangle.update(radius=[0, 0], half_size=[.125, .25],
                         center=[.25 if index & 1 else .75, .25 if index & 2 else .75], power=1)
        node.params["recipe"] = [json.dumps(recipe, separators=(",", ":"))]
    return document


def source_bytes():
    return compiler.emit_semantic_graph_text(source_document()).encode("utf-8")


def stage_source(folder):
    folder.mkdir()
    path = folder / "neutral.nwgraph"
    path.write_bytes(source_bytes())
    return path


def image_bytes(recipe):
    """All packed mip bytes from the existing independent source15 integer oracle.

    Each mip averages the complete preceding 15-bit level, with +2 then >>2.
    Quantization to packed8 happens independently at each level, never before
    computing the following level. The fixture has no transforms or blur.
    """
    need(recipe["width"] == recipe["height"] == 8 and not recipe["transforms"],
         "unexpected neutral image recipe")
    width = height = 8
    level = [image_reference.hard_pixel(recipe, x, y) for y in range(height) for x in range(width)]
    result = bytearray()
    while True:
        result.extend(bytes(component >> 7 for texel in level for component in texel))
        if min(width, height) == 1:
            return bytes(result)
        next_level = []
        for y in range(height // 2):
            for x in range(width // 2):
                children = [level[(2*y+dy)*width + 2*x+dx] for dy in range(2) for dx in range(2)]
                next_level.append(tuple((sum(texel[lane] for texel in children) + 2) >> 2 for lane in range(4)))
        width //= 2
        height //= 2
        level = next_level


def reference_vertices(scene):
    """Use the already admitted staged CPU references, in source triangle order."""
    result = []
    for group in scene.assembly:
        primitives = {p["id"]: p for p in group["prototypes"]}
        for placement in group["placements"]:
            primitive = primitives[placement["prototype"]]
            for face, keys in enumerate(groups.topology(primitive)):
                points, uvs, normals = groups.evaluate_face(
                    primitive, face, keys, placement["steps"], group["transform"])
                for end in range(2, len(points)):
                    for lane in (0, end-1, end):
                        result.append((*points[lane], *normals[lane], *uvs[lane][:2]))
    for packet in scene.prototypes:
        result.extend(prototype.evaluate(packet))
    need(len(result) == 3*sum(scene.triangles), "CPU geometry inventory differs")
    return tuple(result)


def bind_program(document, model, *, release=True, extent=EXTENT):
    """Reconstruct all source-selected data, commands and shader role metadata."""
    leaf = retained.lower_program(document)
    expected_frame = (*leaf.frame_body, nwp.Instruction("frame.present", (
        nwp.InstructionOperand("resource_ref", leaf.output_id),)))
    for label, actual, expected in (
        ("resources", model.resources, leaf.resources), ("parameters", model.parameters, leaf.parameters),
        ("initialization", model.initialization, leaf.initialization), ("frame", model.frame, expected_frame),
        ("roots", model.root_signatures, leaf.roots),
    ):
        need(tuple(actual) == tuple(expected), "package differs from independently lowered source: " + label)
    need(not model.audio_song and len(model.shaders) == len(leaf.shaders), "foreign direct package inventory")
    if release:
        need(model.flags == 1 and model.capability.toolchain_dxc_version == VERSION
             and model.capability.toolchain_identity == "dxc:" + VERSION, "unqualified direct compiler")
    for actual, role in zip(model.shaders, leaf.shaders, strict=True):
        generated = role.generated
        need(actual == nwp.ShaderRecord(role.shader_id, generated.entry_point, generated.target, actual.blob,
            role.root_signature_id, generated.family, *generated.thread_group), "source shader role differs")
    bank, = nwp_retained.parse_ownership(model).banks
    need(bank.version == 7 and (bank.width, bank.height) == extent, "expected one ordinary direct RDL7 bank")
    return leaf, bank


def expected_buffers(document, model):
    scene = retained.read(document)
    table, = (p for p in model.parameters if p.type == abi.V7_TABLE_TYPE)
    owner, rows = nwp_retained.decode(table.value)
    vertices = reference_vertices(scene)
    expected = {
        "vertices": (abi.VERTICES, b"".join(struct.pack("<8f", *row) for row in vertices)),
        "indices": (abi.INDICES, struct.pack("<" + "I"*len(vertices), *range(len(vertices)))),
    }
    for index, row in enumerate(rows):
        expected[f"arguments_{index}"] = (row.arguments, struct.pack(
            "<5I", row.index_count, row.instance_count, row.first_index, 0, row.first_instance))
    for index, resource in enumerate(layout.IMAGES):
        recipe = json.loads(document.nodes[f"image{index}"].params["recipe"][0])
        expected[f"image_{index}"] = resource, image_bytes(recipe)
    resources = {r.resource_id: r for r in model.resources}
    need(all(resources[rid].size_bytes == len(raw) for rid, raw in expected.values()),
         "source readback capacities differ from the package")
    need(len({sha256(expected[f"image_{i}"][1]).digest() for i in range(4)}) == 4,
         "four independent image controls collapsed")
    return owner, expected


def numeric_differences(actual, expected):
    """Enforce the independently proved R2/R3 local normal/UV limits."""
    result = {name: {"different_words": 0, "max_absolute_difference": 0., "max_ulp_difference": 0}
              for name in ("normal", "uv")}
    for observed, reference in zip(struct.iter_unpack("<8f", actual), struct.iter_unpack("<8f", expected), strict=True):
        need(all(math.isfinite(x) for x in observed), "nonfinite initialized vertex")
        for name, lanes in (("normal", range(3, 6)), ("uv", range(6, 8))):
            row = result[name]
            for lane in lanes:
                a, b = observed[lane], reference[lane]
                aw, bw = (struct.unpack("<I", struct.pack("<f", x))[0] for x in (a, b))
                # This ordering treats -0 and +0 as the same numeric position.
                ordered = lambda word: (0x80000000 - (word & 0x7fffffff) if word & 0x80000000
                                        else 0x80000000 + word)
                row["different_words"] += aw != bw
                row["max_absolute_difference"] = max(row["max_absolute_difference"], abs(a-b))
                row["max_ulp_difference"] = max(row["max_ulp_difference"], abs(ordered(aw)-ordered(bw)))
    for name, row in result.items():
        need(row["max_absolute_difference"] <= NUMERIC_LIMITS[name],
             "initialized " + name + " exceeds the approved absolute bound")
    return {"status": NUMERIC_STATUS, "absolute_limits": NUMERIC_LIMITS, **result}


def check_init(folder, document, model, package_sha):
    """Accept only the complete independently reconstructed owner/role mapping."""
    manifest = focused.read(folder / "surface-init.json")
    need(set(manifest) == {"package_sha256", "all_readbacks_completed", "buffers"}
         and manifest["package_sha256"] == package_sha and manifest["all_readbacks_completed"] is True
         and type(manifest["buffers"]) is list, "foreign or incomplete INIT report")
    owner, expected = expected_buffers(document, model)
    need(len(manifest["buffers"]) == len(expected), "INIT buffer inventory differs")
    seen, records, numeric = set(), {}, None
    for row in manifest["buffers"]:
        need(type(row) is dict and set(row) == {"owner", "resource", "bytes", "role", "file"},
             "unknown INIT manifest fields")
        role = row["role"]
        need(type(role) is str and role in expected and role not in seen, "foreign or duplicate INIT role")
        seen.add(role)
        resource, reference = expected[role]
        filename = f"surface_{owner}_{role}.bin"
        need(type(row["owner"]) is int and row["owner"] == owner
             and type(row["resource"]) is int and row["resource"] == resource
             and type(row["bytes"]) is int and row["bytes"] == len(reference) and row["file"] == filename,
             "INIT ownership, resource, path or size differs: " + role)
        path = folder / filename
        need(path.is_file() and not path.is_symlink() and path.stat().st_size == len(reference),
             "incomplete INIT buffer: " + role)
        raw = path.read_bytes()
        if role == "vertices":
            need(all(raw[i:i+12] == reference[i:i+12] for i in range(0, len(raw), 32)),
                 "canonical INIT position words differ")
            numeric = numeric_differences(raw, reference)
        else:
            need(raw == reference, "exact INIT bytes differ: " + role)
        records[role] = {"owner": owner, "resource": resource, "bytes": len(raw), "file": filename,
                         "sha256": sha256(raw).hexdigest()}
    return {"package_sha256": package_sha, "manifest_sha256": native.digest(folder / "surface-init.json"),
            "buffers": records, "positions": "exact float32 words", "integer_buffers": "exact bytes",
            "numeric": numeric}


def check_session(folder, receipt, document, model, package_sha):
    need(receipt["frames_submitted"] == receipt["frames_captured"] == 1 and len(receipt["sessions"]) == 1,
         "expected one tick-zero session")
    session, = receipt["sessions"]
    measured = check_init(folder, document, model, package_sha)
    names = {r["file"] for r in measured["buffers"].values()}
    need({p.name for p in folder.iterdir()} == names | {
        "surface-init.json", "events.json", "stats.json", "stderr.log", "tick_0.rgba32f"},
        "foreign session evidence members")
    events = json.loads((folder / "events.json").read_bytes())
    need(type(events) is list and len(events) == 4 and events == session["events"]
         and session["return_code"] == 0 and session["d3d12_debug_layer_requested"] is True
         and session["package_sha256"] == package_sha and session["surface_init"] == measured,
         "failed or foreign native session")
    adapter = focused.guard.adapter_identity(events[0], package_sha, "ready")
    need(adapter == receipt["adapter"] and events[1] == {"event": "surface-init", "ok": True},
         "INIT observation did not precede the frame on the admitted WARP adapter")
    native.check_rendered(events[2], 0)
    need(events[3] == {"event": "shutdown", "ok": True, "fence_retired": True, "session_renders": 1},
         "missing final retired fence")
    stats = focused.read(folder / "stats.json")
    need(focused.guard.adapter_identity(stats, package_sha, None) == adapter
         and stats["fence_retired"] is True and stats["frames_rendered"] == stats["session_renders"] == 1
         and (stats["width"], stats["height"]) == EXTENT
         and stats["post_initialization_allocation_violation"] is False
         and native.digest(folder / "stats.json") == session["stats_sha256"], "native retirement statistics differ")
    observed, = session["captures"]
    frame = native.scan_capture(folder / "tick_0.rgba32f", extent=EXTENT)
    need(PureWindowsPath(observed["file"]).name == "tick_0.rgba32f", "foreign frame path")
    frame["file"] = observed["file"]
    need(observed == {"tick": 0, **frame}, "frame transport differs")
    command = session["command"]
    need(command[1:] == ["--package", command[2], "--session", "--allow-software-adapter",
        "--width", "96", "--height", "96", "--stats-json", command[10], "--capture-dir", command[12],
        "--validation", "--software-adapter-only", "--observe-retained-surfaces"],
        "unexpected reader launch or diagnostic cutoff")
    return {"init": measured, "adapter": adapter, "fence_retired": True,
            "tick_zero": "transport and lifecycle only; no pixel acceptance"}


def prepared_tools(prepared):
    selected = {key: prepared["tools"]["files"][name] for key, name in zip(
        ("dxc", "dxcompiler.dll", "dxil.dll"), focused.DXC_FILES, strict=True)}
    need(selected["dxc"]["sha256"] == FIXED_DXC_EXE, "foreign active DXC")
    return {**selected, "nw02": prepared["nw02"]}


def windows_phase(name, scratch, cutoff):
    context = focused.focused_context(SELECTOR)
    work = focused.guard.Deadline(cutoff, "ordered surfaces " + name)
    cleanup = focused.guard.Deadline(cutoff + EVIDENCE_SECONDS, "ordered surfaces retirement")
    native._command_deadline = cutoff
    out, reader, runtime = scratch / "evidence", scratch / "evidence/reader", scratch / "runtime"
    if name == "graphics":
        focused.prepare_graphics_tools(reader, work, cleanup)
        return
    if name == "runtime":
        began = time.monotonic()
        tools = focused.prepare_reader_runtime(reader, scratch, context, work, cleanup, minimal=True)
        helper = runtime / "nw_graph_cli.exe"
        identity = {"path": str(helper), "sha256": native.digest(helper)}
        with compiler._verified_nw02_executable(helper, runtime, expected_hash=identity["sha256"]):
            work.remaining("authenticate immutable NW02 helper")
        native.save(scratch / "runtime.json", {"identity": context, "started": began, "tools": tools, "nw02": identity})
        return
    prepared = focused.read(scratch / "runtime.json")
    need(prepared["identity"] == context, "foreign runtime predecessor")
    if name == "reader":
        focused.build_reader(reader, scratch, context, extra_inputs=(FIXTURE,), expires=cleanup.expires,
            prepared_runtime=(prepared["started"], prepared["tools"], prepared["nw02"]))
        return
    if name == "package":
        tools = prepared_tools(prepared)
        focused.guard.verify_tools(tools, work)
        graph = stage_source(out / "source")
        helper = tools["nw02"]
        environment = {**os.environ, "NW_CI_SHARED_DIGEST_HELPER": helper["path"],
                       "NW_CI_SHARED_DIGEST_SHA256": helper["sha256"], "NW_CI_SHARED_DIGEST_SOURCE": context["source_sha"]}
        package = scratch / "package.nwp"
        focused.setup_command(work, cleanup, [sys.executable, "-B", ROOT / "tools/nodewerkc.py", "compile-package", graph,
            package, "--dxc", tools["dxc"]["path"]], cwd=Path.cwd(), log=out / "compile.log", env=environment,
            timeout=SOURCE_SECONDS)
        model = nwp.decode_package(package.read_bytes(), allow_dev=False)
        bind_program(compiler.load_graph(graph), model)
        work.call("retain ordinary direct package", shutil.copyfile, package, out / "neutral.nwp")
        focused.guard.verify_tools(tools, work)
        return
    need(name == "capture", "unknown owned phase")
    bound = focused.read(reader / "setup.json")
    need(bound["identity"] == context, "foreign reader predecessor")
    focused.guard.verify_tools(bound["tools"], work)
    inputs = out / "reader-inputs"
    inputs.mkdir()
    for role in ("reader", "nw02"):
        path = Path(bound["tools"][role]["path"])
        work.call("retain " + role, shutil.copyfile, path, inputs / path.name)
    for header in focused.RUNTIME_HEADERS:
        work.call("retain generated header", shutil.copyfile, runtime / "shaders/generated" / header, inputs / header)
    verify_reader_inputs(inputs, bound)
    graph, package = out / "source/neutral.nwgraph", out / "neutral.nwp"
    document, model = compiler.load_graph(graph), nwp.decode_package(package.read_bytes(), allow_dev=False)
    bind_program(document, model)
    package_sha = native.digest(package)
    receipt = {"identity": context, "reader_sha256": bound["tools"]["reader"]["sha256"],
               "source_sha256": native.digest(graph), "fixture_sha256": native.digest(ROOT / FIXTURE),
               "package_sha256": package_sha, "sessions": [], "frames_submitted": 0, "frames_captured": 0}
    native.capture_session(Path(bound["tools"]["reader"]["path"]), package, (0,), out / "capture", receipt, cutoff,
        validation=True, extent=EXTENT, frame_budget=1, warp_only=True, observe_retained_surfaces=True,
        on_init=lambda folder: check_init(folder, document, model, package_sha))
    receipt["observation"] = work.call("verify retired INIT session", check_session,
        out / "capture", receipt, document, model, package_sha)
    focused.guard.verify_tools(bound["tools"], work)
    native.save(out / "receipt.json", receipt)


def produce():
    context = focused.focused_context(SELECTOR)
    need(focused.development.selectors(os.environ["FOCUSED_TESTS_JSON"]) == [SELECTOR],
         "select exactly the native INIT singleton")
    out = ROOT / "build/pr-focused/evidence" / EVIDENCE
    need(not out.exists(), "fresh evidence root required")
    out.mkdir(parents=True)
    scratch = Path(mkdtemp(prefix=EVIDENCE + "-", dir=os.environ["RUNNER_TEMP"])).resolve()
    need(not scratch.is_relative_to(ROOT), "private mutable roots must be outside the checkout")
    (scratch / "evidence/reader").mkdir(parents=True)
    setup = focused.SETUP_SECONDS - focused.CLEANUP_SECONDS
    owner = runner_budget.OwnedBuilds(setup + SOURCE_SECONDS + NATIVE_SECONDS, setup, setup, EVIDENCE_SECONDS)
    started = time.monotonic()
    timing = {}

    def run(name, slots, family, cutoff):
        working = scratch / (name + "-worker")
        working.mkdir()
        began = time.monotonic()
        need(cutoff > began, "phase deadline before launch: " + name)
        window = runner_budget.OwnedBuilds(cutoff-began, cutoff-began, cutoff-began, EVIDENCE_SECONDS,
                                          hard_end=owner.hard_end)
        window.call("ordered-surfaces/" + name, family,
            [sys.executable, "-B", __file__, "_windows", name, str(scratch), str(window.work_end)],
            cwd=working, env=owned_environment(working, slots), phase="build")
        timing[name] = {"start_seconds": began-started, "elapsed_seconds": time.monotonic()-began, "slots": slots}

    def runtime_tree(slots, family):
        # Graphics installation is already running independently. Consumers
        # begin immediately after authenticated immutable headers/NW02 exist;
        # they have separate build/cache roots and divide this owner's slots.
        run("runtime", slots, family, min(time.monotonic()+setup, owner.work_end-NATIVE_SECONDS))
        def child(name, limit, allocated, _local_family):
            # The nested allocator only divides CPU slots. Every actual
            # command remains in the outer cancellation family, so a failed
            # Graphics Tools peer also cancels reader/package descendants.
            run(name, allocated, family, min(time.monotonic()+limit, owner.work_end-NATIVE_SECONDS))
        tasks = [("ordered-surfaces/" + name, ROLE, partial(child, name, limit))
                 for name, limit in (("reader", setup), ("package", SOURCE_SECONDS))]
        runner_budget.run_independent_owned(tasks, owner=owner, total=slots).require_success()

    phase = "owned setup and package"
    try:
        total = runner_budget.hosted_build_slots()
        runner_budget.run_independent_owned([
            ("ordered-surfaces/runtime-tree", ROLE, runtime_tree),
            ("ordered-surfaces/graphics", ROLE, partial(run, "graphics", cutoff=min(
                time.monotonic()+setup, owner.work_end-NATIVE_SECONDS))),
        ], owner=owner, total=total).require_success()
        phase = "exclusive WARP INIT and tick zero"
        run("capture", 1, owner.family(), min(time.monotonic()+NATIVE_SECONDS, owner.work_end))
        phase = "seal retired evidence"
        stage = scratch / "evidence"
        receipt = focused.read(stage / "receipt.json")
        receipt.update(status="observed", numeric_status=NUMERIC_STATUS, timing=timing, cpu_slots=total)
        native.save(stage / "receipt.json", receipt)
        terminal = focused.guard.Deadline(min(owner.hard_end, time.monotonic()+EVIDENCE_SECONDS), "INIT evidence seal")
        terminal.call("copy retired evidence", shutil.copytree, stage, out, dirs_exist_ok=True)
        terminal.call("remove retired private scratch", shutil.rmtree, scratch)
        focused.seal(out, ROLE, context, terminal)
    except BaseException as first:
        try:
            focused.guard.save_failure(out / "receipt.json", {"status": "stopped", "phase": phase, "reason": str(first)})
        except Exception as secondary:
            first.add_note("failed receipt: " + str(secondary))
        raise


def replay_program(document, model, tooling, *, extent=EXTENT):
    leaf, _ = bind_program(document, model, extent=extent)
    replay, checked, results = RasterShaderReplay(tooling), {}, {}
    for actual, role in zip(model.shaders, leaf.shaders, strict=True):
        generated = role.generated
        # Verify exact identical program/byte pairs once. Every role's metadata
        # was independently checked above; no distinct byte donor is coalesced.
        key = (generated.hlsl, generated.entry_point, generated.target, generated.family,
               generated.thread_group, actual.blob)
        if key not in checked:
            checked[key] = replay.verify(hlsl=generated.hlsl, slot=len(checked), actual_dxil=actual.blob,
                entry_point=generated.entry_point, target=generated.target,
                thread_group=generated.thread_group, family=generated.family)
        results[str(actual.shader_id)] = checked[key]
    return {"roles": results, "distinct_program_byte_pairs": len(checked), "tooling": tooling.metrics()}


def receive_worker(evidence, focused_receipt, expected, scratch, archive, cutoff):
    work = focused.guard.Deadline(cutoff, "independent ordered surfaces receiver")
    context = focused.receive(evidence, focused_receipt, ROLE, SELECTOR, expected)
    run = focused.read(focused_receipt)
    need(run["requested"] == run["collected"] == [SELECTOR], "not the selected INIT singleton")
    bound, _ = focused.verify_setup(evidence / "reader", context, extra_inputs=(FIXTURE,))
    verify_reader_inputs(evidence / "reader-inputs", bound)
    need({p.name for p in evidence.iterdir()} == {payload.FILE, "receipt.json", "reader", "reader-inputs",
        "source", "neutral.nwp", "compile.log", "capture"}
        and {p.name for p in (evidence / "source").iterdir()} == {"neutral.nwgraph"}, "foreign evidence members")
    graph = evidence / "source/neutral.nwgraph"
    need(graph.read_bytes() == source_bytes(), "staged neutral authoring differs from current source")
    document = compiler.load_graph(graph)
    package_sha = native.digest(evidence / "neutral.nwp")
    model = nwp.decode_package((evidence / "neutral.nwp").read_bytes(), allow_dev=False)
    bind_program(document, model)
    report = focused.read(evidence / "receipt.json")
    need(report["status"] == "observed" and report["numeric_status"] == NUMERIC_STATUS and report["identity"] == context
         and report["source_sha256"] == native.digest(graph) and report["fixture_sha256"] == native.digest(ROOT / FIXTURE)
         and report["reader_sha256"] == bound["tools"]["reader"]["sha256"]
         and report["package_sha256"] == package_sha, "foreign producer/source/package identity")
    need(len(report["sessions"]) == 1 and
         report["sessions"][0]["command"][0] == bound["tools"]["reader"]["path"] and
         report["sessions"][0]["reader_sha256"] == bound["tools"]["reader"]["sha256"],
         "launched executable differs from the authenticated reader")
    need(set(report["timing"]) == {"runtime", "reader", "graphics", "package", "capture"}
         and type(report["cpu_slots"]) is int and report["cpu_slots"] > 0, "incomplete owned phase timings")
    for name, row in report["timing"].items():
        limit = SOURCE_SECONDS if name == "package" else NATIVE_SECONDS if name == "capture" else focused.SETUP_SECONDS
        need(set(row) == {"start_seconds", "elapsed_seconds", "slots"}
             and all(type(row[k]) in (float, int) and math.isfinite(row[k]) and row[k] >= 0
                     for k in ("start_seconds", "elapsed_seconds"))
             and 0 < row["elapsed_seconds"] <= limit and type(row["slots"]) is int
             and 1 <= row["slots"] <= report["cpu_slots"], "invalid owned phase timing: " + name)
    observation = work.call("authenticate INIT bytes and final retirement", check_session,
        evidence / "capture", report, document, model, package_sha)
    need(observation == report["observation"], "producer measurements differ from independent receiving")
    # One private mutable validator/compiler root reuses each exact source key;
    # authenticated source/data checks precede any execution of downloaded tools.
    with shared_replay_archive(scratch / "dxc.tar.gz", owned_group=True), SolidSurfaceReplay(
            archive=Path(archive) if archive else None, expires=cutoff) as tooling:
        programs = work.call("recompile every distinct program and bind all roles", replay_program, document, model, tooling)
    work.call("save independent observation", native.save, scratch / "result.json",
        {"identity": context, "status": "observed", "numeric_status": NUMERIC_STATUS, "package_sha256": package_sha,
         "source_sha256": native.digest(graph), "reader_sha256": report["reader_sha256"],
         "observation": observation, "programs": programs, "timing": report["timing"]})


def receive(evidence, focused_receipt, expected, archive=None):
    scratch = Path(mkdtemp(prefix=EVIDENCE + "-receive-")).resolve()
    need(not scratch.is_relative_to(ROOT), "independent receiver requires private external scratch")
    owner = LinuxOwner(RECEIVE_SECONDS, EVIDENCE_SECONDS)
    argv = [sys.executable, "-B", __file__, "_receive", str(evidence.resolve(strict=True)),
        str(focused_receipt.resolve(strict=True)), json.dumps(expected), str(scratch),
        str(archive.resolve(strict=True)) if archive else "", str(owner.work_end)]
    owner.run([Command(ROLE, argv, scratch, owned_environment(scratch, 1), RECEIVE_SECONDS)], workers=1)
    result = focused.read(scratch / "result.json")
    shutil.rmtree(scratch)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest="mode", required=True)
    windows = modes.add_parser("_windows")
    windows.add_argument("phase", choices=("runtime", "graphics", "reader", "package", "capture"))
    windows.add_argument("scratch", type=Path)
    windows.add_argument("cutoff", type=float)
    worker = modes.add_parser("_receive")
    worker.add_argument("evidence", type=Path)
    worker.add_argument("receipt", type=Path)
    worker.add_argument("expected", type=json.loads)
    worker.add_argument("scratch", type=Path)
    worker.add_argument("archive")
    worker.add_argument("cutoff", type=float)
    verify = modes.add_parser("verify")
    verify.add_argument("evidence", type=Path)
    verify.add_argument("receipt", type=Path)
    verify.add_argument("--archive", type=Path)
    for key in ("repository", "run", "attempt", "source", "base", "ref"):
        verify.add_argument("--" + key, required=True)
    verify.add_argument("--pr", required=True, type=int)
    args = parser.parse_args()
    if args.mode == "_windows":
        windows_phase(args.phase, args.scratch, args.cutoff)
    elif args.mode == "_receive":
        receive_worker(args.evidence, args.receipt, args.expected, args.scratch, args.archive, args.cutoff)
    else:
        need(args.pr > 0, "positive exact PR required")
        expected = {"repository": args.repository, "run_id": args.run, "run_attempt": args.attempt,
            "source_sha": args.source, "base_sha": args.base, "source_ref": args.ref, "pr_number": args.pr}
        print(json.dumps(receive(args.evidence, args.receipt, expected, args.archive), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
