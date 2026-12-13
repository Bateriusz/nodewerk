"""Mandatory neutral renderer9 source, program, reload and pixel qualification."""
from __future__ import annotations

import argparse
from dataclasses import replace
from functools import partial
import json
import os
from pathlib import Path, PureWindowsPath
import shutil
import struct
import sys
import tempfile
import time
from unittest.mock import patch

import bunt_raster_native as native
import common_reader_transfer as reader_proof
from focused_native_setup import setup_command
import debris_retained_geometry as guard
from debris_sampled_init import _channel
import nw03_compiler as compiler
import nwp_package as nwp
import payload
import product_plan as pp
from raster_shader_verify import layout, program, role_contract
import rebind_package
from retained_geometry_native import binding, bounded_file, elapsed, require_hash, SPATIAL_FILES
import retained_sampled_recipe_controls as control
from start004_projection_native import require_role_bytes, windows_role

ROOT = native.ROOT
ROLE = pp.RETAINED_SAMPLING_ROLE
OWNER = pp.NATIVE_RASTER_BASE
ARMS = ("neutral", "neutral-black")
EXTENT = (48, 48)
RAW_FRAME_BYTES = EXTENT[0] * EXTENT[1] * 16
RAW_TOTAL_BYTES = 3 * RAW_FRAME_BYTES
POSITIVE = ((31,19,33,21), (33,25,35,27))
NEGATIVE = ((11,23,13,25),)
SOURCE_SECONDS, HOT_SECONDS, COLD_SECONDS, TERMINAL_SECONDS = 150, 60, 40, 20
TOTAL_SECONDS = SOURCE_SECONDS + HOT_SECONDS + COLD_SECONDS + TERMINAL_SECONDS
RECEIVE_SECONDS = 120
DIRECT_CALLS, REPLAY_KEYS, ACTUAL_SLOTS, INIT_COUNT = 68, 69, 204, 52
DONOR_SLOT = 828
DXC_COMPONENTS = ("dxc", "dxcompiler.dll", "dxil.dll")
DXC_FLAGS = ("-HV", "2021", "-O2", "-Qstrip_reflect", "-Qstrip_debug")
ARM_FILES = {"source.nwgraph", "material.nwp", "build.json", "compile-count.json"}
SESSION_FRAMES = {"hot": ("before-edit.rgba32f", "tick_0.rgba32f"), "cold": ("tick_0.rgba32f",)}


def need(condition, reason):
    if not condition:
        raise ValueError("neutral retained sampling: " + reason)


def json_file(path):
    from production_distribution import object_json
    return object_json(bounded_file(path, 8 * 1024**2))


def source_text(arm):
    return compiler.emit_semantic_graph_text(control.raw_document(arm)).encode()


def compare_pixels(before, after, extent, positive, negative):
    """Check every pixel's native representation and the frozen half-open boxes."""
    width, height = extent
    values = []
    for raw in (before, after):
        need(len(raw) == width*height*16, "wrong RGBA32F capture length")
        pixels = []
        for pixel in struct.iter_unpack("<4f", raw):
            need(pixel[3] == 1, "capture includes nonopaque alpha")
            pixels.append(tuple(_channel(value) for value in pixel[:3]))
        need(any(any(rgb) for rgb in pixels), "capture has no nonblack foreground")
        values.append(pixels)
    a, b = values

    def indices(box):
        x0,y0,x1,y1 = box
        need(0 <= x0 < x1 <= width and 0 <= y0 < y1 <= height, "frozen pixel box outside extent")
        return [x + width*y for y in range(y0,y1) for x in range(x0,x1)]

    positives = []
    for box in positive:
        offsets = indices(box)
        drop = max(x-y for i in offsets for x,y in zip(a[i], b[i], strict=True))
        need(drop > 0, f"positive box {box} did not darken")
        positives.append({"box": list(box), "largest_rgb8_decrease": drop})
    negatives = []
    for box in negative:
        offsets = indices(box)
        need(any(any(a[i]) for i in offsets) and all(before[16*i:16*i+16] == after[16*i:16*i+16] for i in offsets),
             f"negative box {box} lost nonblack foreground or changed bytes")
        negatives.append({"box": list(box), "pixels_unchanged": len(offsets)})
    return {"positive": positives, "negative": negatives, "alpha8": 255}


def compare_neutral(before, hot, cold):
    result = compare_pixels(before, hot, EXTENT, POSITIVE, NEGATIVE)
    need(hot == cold, "native hot and cold bytes differ")
    return {**result, "bytes_compared": RAW_TOTAL_BYTES, "preflight_nearest_address_hits": 176}


def identity(plan):
    need(plan.get("retained_sampling_pair") is True and plan.get("hosted_render_policy") == "bounded-v1",
         "current plan does not select this bounded proof")
    return {**reader_proof.spatial_identity(plan), "owner": OWNER}


def spatial_binding(directory, observation, toolchain, expected):
    result = binding(directory, observation, toolchain, expected)
    executable = PureWindowsPath(result["tools"]["dxc"]["path"])
    for name in DXC_COMPONENTS[1:]:
        member = toolchain["files"][name]
        need(set(member) == {"path","sha256"} and PureWindowsPath(member["path"]) == executable.with_name(name),
             "active compiler DLL is outside the pinned distribution")
        require_hash(member["sha256"])
        result["tools"][name] = member
    return result


def verify_active(tools, deadline):
    for row in tools.values():
        path = Path(row["path"])
        need(path.is_absolute() and path.is_file() and not path.is_symlink(), "active tool is missing, relative or linked")
    guard.verify_tools(tools, deadline)


def copy_spatial(directory, spatial, source_identity):
    reader = spatial.parent / (spatial.name + "-reader-build") / reader_proof.READER
    receipt, toolchain = reader_proof.validate_observed_reader(spatial, reader, source_identity)
    directory.mkdir()
    for name in SPATIAL_FILES:
        if name != reader_proof.OBJECTS:
            shutil.copyfile(spatial / name, directory / name)
    source_hashes = json_file(directory / "source-files.json")
    (directory / reader_proof.OBJECTS).write_bytes(guard.encoded(reader_proof.source_objects(source_hashes)))
    bound = spatial_binding(directory, receipt, toolchain, source_identity)
    need(Path(bound["tools"]["reader"]["path"]).resolve() == reader, "the paired proof reader differs from the observed build")
    return bound, toolchain


def package_models(packages, scratch, deadline):
    """Reopen each exact graph and reassemble its complete typed ordinary NWP."""
    result = {}
    for arm in ARMS:
        directory = packages / arm
        path = directory / "source.nwgraph"
        need(bounded_file(path) == deadline.call("derive frozen raw " + arm, source_text, arm), "renderer9 source projection changed")
        raw = bounded_file(directory / "material.nwp", nwp.MAX_PACKAGE_BYTES)
        model = deadline.call("admit ordinary retained sampling package", nwp.decode_package, raw, allow_dev=False)
        leaf = deadline.call("re-lower frozen " + arm, control.raw_projection, arm)
        raw_recipes = deadline.call("bind all three raw recipes", control.check_raw_ownership, leaf, arm)
        actual_recipes = {p.parameter_id: guard.digest(p.value) for p in model.parameters if p.type == control.wire.TYPE}
        need(actual_recipes == {recipe[1]: recipe[-1] for recipe in raw_recipes} and len(actual_recipes) == 3
             and (len(leaf.resources), len(leaf.initialization), len(leaf.frame_body), len(leaf.shaders), len(leaf.roots))
             == (65,407,198,102,21) and sum(op.opcode == "init.dispatch" for op in model.initialization) == INIT_COUNT,
             "wrong complete recipe, image or INIT inventory")
        reassembled = deadline.call("reassemble the full source-selected NWP", rebind_package.rebind_raster,
                                    path, raw, scratch / (arm + "-rebound.nwp"))
        report = json_file(directory / "build.json")
        need(model.flags == 1 and model.capability.toolchain_identity == "dxc:1.8.2407.7"
             and model.capability.toolchain_dxc_version == "1.8.2407.7"
             and reassembled["canonical_semantic_digest"] == report["source_graph"]["canonical_semantic_digest"]
             and reassembled["semantic_digest_test_identity"] is report["source_graph"]["semantic_digest_test_identity"] is False
             and json_file(directory / "compile-count.json") == {"actual_compiles": DIRECT_CALLS, "shader_slots": 102},
             "foreign release compiler or incomplete direct compile accounting")
        result[arm] = (model, leaf.shaders)
    a,b = (result[arm][0] for arm in ARMS)
    need((a.resources,a.parameters,a.root_signatures,a.initialization,a.frame) ==
         (b.resources,b.parameters,b.root_signatures,b.initialization,b.frame)
         and [left.shader_id for left,right in zip(a.shaders,b.shaders,strict=True) if left.blob!=right.blob] == [DONOR_SLOT],
         "image edit changed geometry, schedule or a non-WorkCS program")
    return result


def role_key(shader, tools):
    return (shader.hlsl, shader.entry_point, shader.target, shader.family, tuple(shader.thread_group),
            tuple(tools[name]["sha256"] for name in DXC_COMPONENTS), "1.8.2407.7", DXC_FLAGS)


def role_slots(model, roles):
    for actual, expected in zip(model.shaders, roles, strict=True):
        shader = expected.generated
        role_contract(shader.entry_point, shader.target, shader.thread_group, shader.family)
        need(actual == nwp.ShaderRecord(expected.shader_id, shader.entry_point, shader.target,
             actual.blob, expected.root_signature_id, shader.family, *shader.thread_group),
             "actual scheduled program descriptor differs from the source")
        yield actual, shader


def seen_program(folder, token, shader, deadline):
    expected = deadline.call("reopen independent Windows DXIL", bounded_file, folder / (token + ".dxil"))
    dump = deadline.call("reopen independent Windows DXIL dump", bounded_file, folder / (token + ".ll"), 4*1024**2)
    _, shader_hash = layout(expected, shader.target)
    ir = deadline.call("type-check the sealed expected program", program, dump, "windows", shader_hash,
                       entry=shader.entry_point, target=shader.target, group=shader.thread_group, family=shader.family)
    return expected, guard.digest(ir)


def compare_programs(models, folder, tools, deadline, *, prepare=None, expected_keys=REPLAY_KEYS,
                     expected_slots=ACTUAL_SLOTS, donor_pairs=(ARMS, ARMS[::-1])):
    """One independent program per exact key; each actual slot checked separately."""
    # A fresh compile runs once per expected key on the Windows producer.
    # Offline readback checks its sealed programs and every actual occurrence,
    # retaining the producer count without invoking DXC again.
    cache, slot_rows = {}, {}
    for arm, (model, roles) in models.items():
        slots = []
        for actual, shader in role_slots(model, roles):
            key = role_key(shader, tools)
            if key not in cache:
                token = f"role-{len(cache):02d}"
                if prepare is not None:
                    prepare(shader, actual.blob, token)
                expected, ir = seen_program(folder, token, shader, deadline)
                cache[key] = (token, expected, ir)
            token, expected, ir = cache[key]
            deadline.call("compare independently compiled actual slot", require_role_bytes, expected, actual.blob)
            slots.append({"shader_id": actual.shader_id, "root_id": actual.root_signature_id, "entry": shader.entry_point,
                          "target": shader.target, "family": shader.family, "thread_group": list(shader.thread_group),
                          "hlsl_sha256": shader.hlsl_sha256, "windows_dxil_sha256": guard.digest(actual.blob),
                          "expected_dxil_sha256": guard.digest(expected), "checked_ir_sha256": ir, "expected_key": token})
        slot_rows[arm] = slots
    count = sum(map(len,slot_rows.values()))
    need(len(cache) == expected_keys and count == expected_slots and {p.name for p in folder.iterdir()} ==
         {token + ext for token, _, _ in cache.values() for ext in (".dxil", ".ll")}, "Windows replay or slot inventory differs")
    donor_proofs = []
    for arm, donor_arm in donor_pairs:
        model, roles = models[arm]
        donor, = (r for r in models[donor_arm][0].shaders if r.shader_id == DONOR_SLOT)
        original, = (r for r in model.shaders if r.shader_id == DONOR_SLOT)
        need(replace(donor, blob=original.blob) == original and donor.blob != original.blob, "same-type alternate program was not distinct")
        alternate = replace(model, shaders=[donor if row.shader_id == DONOR_SLOT else row for row in model.shaders])
        decoded = nwp.decode_package(nwp.encode_package(alternate), allow_dev=False)
        wrong, compiler_role = next((actual, shader) for actual,shader in role_slots(decoded,roles) if actual.shader_id == DONOR_SLOT)
        _, expected, _ = cache[role_key(compiler_role,tools)]
        try:
            require_role_bytes(expected, wrong.blob)
        except ValueError as exc:
            need("source-selected material role bytes differ" in str(exc), "same-type donor was rejected for an unrelated reason")
        else:
            raise ValueError("same-type retained WorkCS donor was accepted")
        donor_proofs.append({"arm": arm, "donor": donor_arm, "shader_id": DONOR_SLOT, "structural_admission": True,
                             "donor_sha256": guard.digest(wrong.blob), "expected_sha256": guard.digest(expected)})
    return {"fresh_compiles": len(cache), "compared_slots": count, "recorded_roles": slot_rows, "donors": donor_proofs}


def capture_expected(shader, blob, token, *, expected, scratch, dxc, deadline):
    stage = scratch / token

    def run(arguments, *, cwd, log):
        timeout = deadline.remaining("launch pinned Windows shader operation")
        deadline.call("finish pinned Windows shader operation", native.command, arguments, cwd=cwd,
                      log=log, timeout=timeout)

    checked = deadline.call("compile and inspect expected Windows program", windows_role,
                            shader, blob, "expected", stage, dxc, run=run)
    dxil = deadline.read(stage / "expected.dxil")
    dump = deadline.read(stage / "dump.txt").replace(b"\r\n", b"\n").split(b"\n", 1)[1]
    need(checked["windows_dxil_sha256"] == guard.digest(dxil), "independent replay bytes changed")
    deadline.write(expected / (token + ".dxil"), dxil)
    deadline.write(expected / (token + ".ll"), dump)


def prepare_child(path):
    request = json_file(path)
    deadline = guard.Deadline(request["deadline"], "retained sampling source, compile and replay")
    native._command_deadline = deadline.expires
    tools = request["tools"]
    verify_active(tools, deadline)
    out, scratch = Path(request["output"]), path.parent
    helper, dxc = (Path(tools[name]["path"]) for name in ("nw02", "dxc"))
    packages = out / "packages"
    packages.mkdir()
    with compiler._verified_nw02_executable(helper, helper.parent, expected_hash=tools["nw02"]["sha256"]):
        for arm in ARMS:
            print("START direct neutral retained sampling package " + arm, flush=True)
            folder = packages / arm
            folder.mkdir()
            graph = folder / "source.nwgraph"
            deadline.write(graph, source_text(arm))
            with patch.object(compiler, "compile_generated_shader", wraps=compiler.compile_generated_shader) as actual:
                deadline.call("compile direct ordinary " + arm, compiler.compile_package, graph, folder / "material.nwp",
                              dxc_executable=str(dxc), optimization="O2", report_path=folder / "build.json")
            need(actual.call_count == DIRECT_CALLS, "direct uncached compiler calls differ from R1")
            guard.seal(folder / "compile-count.json", {"actual_compiles": actual.call_count, "shader_slots": 102}, deadline)
            verify_active(tools, deadline)
            print("END direct neutral retained sampling package " + arm, flush=True)
        models = package_models(packages, scratch, deadline)
    expected = out / "expected"
    expected.mkdir()
    print("START 69 independent Windows programs and 204 actual slot comparisons", flush=True)

    prepare = partial(capture_expected, expected=expected, scratch=scratch, dxc=dxc, deadline=deadline)
    compared = compare_programs(models, expected, tools, deadline, prepare=prepare)
    verify_active(tools, deadline)
    guard.seal(out / "programs.json", compared, deadline)
    print("END exact neutral Windows program comparison", flush=True)


def verify_frame_stats(path, package_sha, adapter, session_frames):
    stats = json_file(path)
    need(guard.adapter_identity(stats, package_sha, None) == adapter
         and stats["fence_retired"] is True and stats["frames_rendered"] == stats["session_renders"] == session_frames
         and (stats["width"],stats["height"]) == EXTENT and stats["post_initialization_allocation_violation"] is False,
         "native frame did not retire on the exact WARP package and adapter")
    return stats


def captures(out, run, bound, receipt, deadline):
    begin = time.monotonic()
    native_end = min(begin + HOT_SECONDS + COLD_SECONDS, deadline.expires - TERMINAL_SECONDS)
    reader = Path(bound["tools"]["reader"]["path"])
    packages = {name: out / "packages" / name / "material.nwp" for name in ARMS}
    a, b = ARMS
    captures = {}
    def run_session(name, arm, ticks, limit, reload=None):
        start = time.monotonic()
        stop = guard.Deadline(min(native_end, start + limit), "neutral native " + name)
        native._command_deadline = native_end
        verify_active(bound["tools"], stop)
        folder = run / name
        before_stats = folder / "before-edit-stats.json"

        def on_frame(tick, file):
            need(tick == 0, "unexpected neutral capture tick")
            raw = stop.call("reopen exact neutral RGBA32F", bounded_file, file, RAW_FRAME_BYTES)
            if name == "hot" and file.name == "before-edit.rgba32f":
                captures["before"] = raw
                stop.call("retain pre-reload WARP stats", shutil.copyfile, folder / "stats.json", before_stats)
                verify_frame_stats(before_stats, native.digest(packages[a]), receipt["adapter"], 1)
            elif name == "hot":
                captures["hot"] = raw
                stop.call("check frozen hot-edit boxes before cold capture", compare_pixels,
                          captures["before"], raw, EXTENT, POSITIVE, NEGATIVE)
            else:
                captures["cold"] = raw
                stop.call("compare complete hot and cold readbacks", compare_neutral, captures["before"], captures["hot"], raw)
        print(f"START neutral retained sampling {name} ({limit}s)", flush=True)
        native.capture_session(reader, packages[arm], ticks, folder, receipt, stop.expires,
                               validation=True, extent=EXTENT, frame_budget=3, reload_after_first=reload,
                               on_frame=on_frame, warp_only=True)
        verify_active(bound["tools"], stop)
        stop.remaining("finish successful " + name + " session")
        spent = time.monotonic() - start
        receipt["stage_seconds"][name] = spent
        print(f"END neutral retained sampling {name} after {spent:.3f}s", flush=True)

    run_session("hot", a, (0,0), HOT_SECONDS, (packages[b], INIT_COUNT))
    run_session("cold", b, (0,), COLD_SECONDS)
    need(receipt["frames_submitted"] == receipt["frames_captured"] == 3 and len(receipt["sessions"]) == 2,
         "neutral frame/session budget differs")
    receipt["pixel_controls"] = compare_neutral(captures["before"], captures["hot"], captures["cold"])


def prepare(out, run, tools, work, cleanup, receipt):
    request = run / "compile-request.json"
    work.write(request, guard.encoded({"output": str(out), "tools": tools, "deadline": work.expires}))
    setup_command(work, cleanup, [sys.executable, Path(__file__), "--prepare", request],
                  cwd=ROOT, log=run / "compile.log", timeout=SOURCE_SECONDS)


def build(out, spatial, plan, *, started):
    context = identity(plan)
    need(sys.platform == "win32" and os.environ.get("GITHUB_JOB") == OWNER, "actual Windows raster job required")
    need(out.resolve() == out and not out.exists(), "fresh ordinary observation directory required")
    out.mkdir(parents=True)
    evidence, run = out / "evidence", out / "run"
    evidence.mkdir()
    run.mkdir()
    total = guard.Deadline(started + TOTAL_SECONDS, "neutral retained sampling full witness")
    source_work = guard.Deadline(started + SOURCE_SECONDS, "neutral retained sampling source preparation")
    cleanup = guard.Deadline(min(source_work.expires + TERMINAL_SECONDS, total.expires), "source child retirement")
    stage = "authenticate the successfully observed spatial reader"
    receipt = {"role": ROLE, "status": "failed", "identity": context, "frames_submitted": 0, "frames_captured": 0,
               "sessions": [], "stage_seconds": {}, "limits": {"source": SOURCE_SECONDS, "hot": HOT_SECONDS,
                   "cold": COLD_SECONDS, "terminal": TERMINAL_SECONDS}}
    previous = native._command_deadline
    native._command_deadline = source_work.expires
    try:
        print("START neutral retained sampling source, two direct packages and independent roles (150s)", flush=True)
        bound, _ = source_work.call(stage, copy_spatial, evidence / "spatial", spatial, reader_proof.spatial_identity(plan))
        receipt["binding"] = bound
        stage = "prepare ordinary source and independent role replay"
        prepare(evidence, run, bound["tools"], source_work, cleanup, receipt)
        receipt["stage_seconds"]["source"] = time.monotonic() - started
        stage = "serial WARP native capture"
        captures(evidence, run, bound, receipt, total)
        stage = "terminal evidence seal"
        terminal = guard.Deadline(min(total.expires, time.monotonic()+TERMINAL_SECONDS), "final sampling evidence and publication")
        native._command_deadline = terminal.expires
        sessions = evidence / "sessions"
        sessions.mkdir()
        for (name, members), record in zip(SESSION_FRAMES.items(), receipt["sessions"], strict=True):
            terminal.call("retain closed native session " + name, shutil.copytree, run / name, sessions / name)
            for capture, filename in zip(record["captures"], members, strict=True):
                capture["file"] = f"sessions/{name}/{filename}"
        receipt.update(status="passed", elapsed_before_seal_seconds=time.monotonic()-started)
        terminal.call("retain compiler transcript", shutil.copyfile, run / "compile.log", evidence / "compile.log")
        guard.seal(evidence / "receipt.json", receipt, terminal)
        seal = terminal.call("hash the complete retained sampling payload", payload.bind, evidence, plan, ROLE)
        guard.seal(evidence / payload.FILE, seal, terminal)
        def output_digest():
            with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as output:
                print("digest=" + pp.digest(seal), file=output)
        terminal.call("emit completed payload digest", output_digest)
        print("END neutral retained sampling: three retired WARP captures", flush=True)
    except Exception as error:
        (evidence / payload.FILE).unlink(missing_ok=True)
        receipt.update(status="failed", first_stage=stage, failure=str(error),
                       elapsed_seconds=time.monotonic()-started)
        guard.save_failure(evidence / "receipt.json", receipt)
        print(f"FAIL neutral retained sampling {stage}: {error}", file=sys.stderr, flush=True)
        raise
    finally:
        native._command_deadline = previous


def verify_sessions(bundle, receipt, models, deadline):
    digest = {arm: native.digest(bundle / "packages" / arm / "material.nwp") for arm in models}
    adapter = receipt["adapter"]
    frames = []
    session_folders = bundle / "sessions"
    need({p.name for p in session_folders.iterdir()} == set(SESSION_FRAMES), "wrong native session directory inventory")
    for (name, filenames), record in zip(SESSION_FRAMES.items(), receipt["sessions"], strict=True):
        location = session_folders / name
        hot = name == "hot"
        exact = {"events.json", "stats.json", "stderr.log", *filenames}
        if hot:
            exact.add("before-edit-stats.json")
        need({p.name for p in location.iterdir()} == exact, "missing or extra native capture files")
        events = json.loads(bounded_file(location / "events.json"))
        start = digest[ARMS[0 if hot else 1]]
        end = digest[ARMS[1]]
        need(record["return_code"] == 0 and record["package_sha256"] == start and
             record["d3d12_debug_layer_requested"] is True and isinstance(record["command"], list)
             and record["command"].count("--software-adapter-only") == 1 and record["events"] == events
             and guard.adapter_identity(events[0], start, "ready") == adapter, "wrong selected software reader or events")
        rendered = events[1:-1]
        if hot:
            reload = rendered.pop(1)
            need(reload == record["reload"] and reload["event"] == "reload" and reload["ok"] is True
                 and reload["requires_device_recreation"] is False and reload["exit_code"] == 0
                 and reload["package_sha256"] == end and type(reload["reused_resources"]) is int
                 and reload["reused_resources"] > 0 and type(reload["executed_init_dispatches"]) is int
                 and reload["executed_init_dispatches"] == INIT_COUNT and type(reload["skipped_init_dispatches"]) is int
                 and reload["skipped_init_dispatches"] == 0, "wrong package or partial 52/0 INIT replay")
            verify_frame_stats(location / "before-edit-stats.json", start, adapter, 1)
        else:
            need("reload" not in record, "unexpected cold reload")
        need(events[-1] == {"event": "shutdown", "ok": True, "fence_retired": True, "session_renders": len(filenames)}
             and native.digest(location / "stats.json") == record["stats_sha256"], "missing native shutdown and final stats")
        verify_frame_stats(location / "stats.json", end, adapter, len(filenames))
        for filename, event, capture in zip(filenames, rendered, record["captures"], strict=True):
            native.check_rendered(event, 0)
            path = location / filename
            raw = deadline.call("read sealed RGBA32F bytes", bounded_file, path, RAW_FRAME_BYTES)
            scan = native.scan_capture(path, extent=EXTENT)
            scan["file"] = path.relative_to(bundle).as_posix()
            need(capture == {"tick": 0, **scan}, "reopened native pixels differ from the capture receipt")
            frames.append(raw)
    need(len(frames) == 3 and sum(map(len, frames)) == RAW_TOTAL_BYTES
         and deadline.call("independently replay exact pixel controls", compare_neutral, *frames) == receipt["pixel_controls"],
         "native capture inventory or pixel controls differ")


def verify(bundle, plan, payload_sha, deadline):
    need({p.name for p in bundle.iterdir()} == {"spatial", "packages", "expected", "programs.json", "receipt.json",
                                              "sessions", "compile.log", payload.FILE}, "unexpected neutral result inventory")
    sealed = deadline.call("authenticate complete payload file map", payload.bind, bundle, plan, ROLE)
    need(json_file(bundle / payload.FILE) == sealed and pp.digest(sealed) == payload_sha,
         "foreign source, attempt, payload hash or modified evidence")
    context = identity(plan)
    directory = bundle / "spatial"
    need({p.name for p in directory.iterdir()} == set(SPATIAL_FILES), "wrong spatial reader evidence inventory")
    expected = reader_proof.spatial_identity(plan)
    observed, toolchain = reader_proof.validate_spatial_provenance(directory, expected, verify_sources=False)
    need(json_file(directory / reader_proof.OBJECTS) == reader_proof.source_objects(json_file(directory / "source-files.json")),
         "foreign observed reader Git objects")
    bound = spatial_binding(directory, observed, toolchain, expected)
    receipt = json_file(bundle / "receipt.json")
    limits = {"source": SOURCE_SECONDS, "hot": HOT_SECONDS, "cold": COLD_SECONDS, "terminal": TERMINAL_SECONDS}
    timing = receipt["stage_seconds"]
    before_seal = receipt["elapsed_before_seal_seconds"]
    need(receipt["identity"] == context and receipt["binding"] == bound and receipt["role"] == ROLE
         and receipt["status"] == "passed" and receipt["limits"] == limits
         and set(timing) == {"source", "hot", "cold"} and all(elapsed(value, limits[name], allow_zero=True) for name,value in timing.items())
         and elapsed(before_seal, TOTAL_SECONDS) and 0 <= before_seal - sum(timing.values()) <= TERMINAL_SECONDS
         and receipt["frames_submitted"] == receipt["frames_captured"] == 3 and len(receipt["sessions"]) == 2,
         "failed, foreign, expired or incomplete observation")
    packages = bundle / "packages"
    need({p.name for p in packages.iterdir()} == set(ARMS)
         and all({p.name for p in (packages / arm).iterdir()} == ARM_FILES for arm in ARMS), "wrong package evidence inventory")
    with tempfile.TemporaryDirectory(prefix="sampled-verify-") as temporary:
        models = package_models(packages, Path(temporary), deadline)
        roles = compare_programs(models, bundle / "expected", bound["tools"], deadline)
        need(json_file(bundle / "programs.json") == roles, "Windows expected replay or actual role receipt differs")
        verify_sessions(bundle, receipt, models, deadline)
    deadline.remaining("finish independent source, programs and readbacks")
    print("Verified renderer9 neutral sampling: 204 program slots, three recipes per arm and 110592 WARP readback bytes.", flush=True)


def main(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    if len(args) == 2 and args[0] == "--prepare":
        prepare_child(Path(args[1]))
        return
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("build", "receive"))
    parser.add_argument("directory", type=Path)
    parser.add_argument("--spatial", type=Path)
    candidate = parser.parse_args(args)
    started = time.monotonic()
    plan = json.loads(os.environ["PLAN"])
    pp.check(plan)
    if candidate.mode == "build":
        if candidate.spatial is None:
            parser.error("build requires --spatial")
        build(candidate.directory.absolute(), candidate.spatial.resolve(), plan, started=started)
    else:
        from retained_sampling_artifact import receive
        deadline = guard.Deadline(started + RECEIVE_SECONDS, "independent retained sampling receipt")
        payload_sha = os.environ["EXPECTED_PAYLOAD"]
        receive(candidate.directory, os.environ["EXPECTED_ARTIFACT_ID"], identity(plan), payload_sha,
                os.environ["EXPECTED_ARCHIVE"], os.environ["GH_TOKEN"], deadline)
        verify(candidate.directory, plan, payload_sha, deadline)


if __name__ == "__main__":
    main()
