"""Explicit NW-45 source pair and FHD receiving-path donor qualification."""
from __future__ import annotations

import argparse
from contextlib import contextmanager
from dataclasses import fields, replace
from functools import partial
import json
import math
import os
from pathlib import Path, PureWindowsPath
import re
import shutil
import struct
import sys
import tempfile
import time
from unittest.mock import patch

import bunt_raster_native as native
import bunt_raster_spatial as spatial
import common_reader_transfer as reader_proof
import debris_retained_geometry as guard
import film_pe
import focused_native_setup as focused
import nw03_compiler as compiler
import nw13_film as film
import nw20_whole_film as whole
import nw45_point_shadow_source as source
from nw45_rounded_rect_native import observer_source, parsed
import nwp_package as nwp
import payload
import point_shadow_shader_verify as shaders
import production_distribution as distribution
from release_inputs import cache_entries
import runner_budget
from point_shadow_native import NATIVE_SECONDS, SOURCE_SECONDS, EVIDENCE_SECONDS, checked_duration, read_records
from point_shadow_reference import digest, encoded, need
from retained_geometry_native import bounded_file
from solid_surface_shader_verify import SolidSurfaceReplay, _layout, _program
from start004_projection_native import compile_windows_source, require_role_bytes

ROOT = native.ROOT
ROLE = "explicit-nw45-point-shadow-source.v1"
SELECTOR = "tests/test_ci_nw45_point_shadow_native.py::test_nw45_reduced_source_pair_and_fhd_receiving_windows"
FHD_ROLE = "explicit-nw45-point-shadow-fhd.v1"
FHD_SELECTOR = "tests/test_ci_nw45_point_shadow_native.py::test_nw45_offline_fhd_and_donors_windows"
ARMS = ("stock", "selected")
STAGE_LIMITS = {"source": SOURCE_SECONDS, "native": NATIVE_SECONDS, "evidence": EVIDENCE_SECONDS}
TOTAL_SECONDS = sum(STAGE_LIMITS.values())
FHD_SECONDS = 300
FOCUSED_SECONDS = 900
FRAME_BYTES = math.prod(source.EXTENT) * 16
ENTRIES = ("CSMain", "FilmPrepare", "FilmRefit", "FilmCompose")
PROGRAM_COUNT = 5
SPATIAL_INPUTS = tuple(spatial.FIXTURES + "/" + name for name in
                       ("neutral-off.nwgraph", "neutral-filter-a.nwgraph", "neutral-filter-b.nwgraph",
                        "neutral-recipe.json", "provenance.json"))
EXTRA_INPUTS = (*SPATIAL_INPUTS, "samples/nw45-stairwell")
FHD_INPUTS = ("samples/nw45-stairwell",)
FHD_SETUP_HASHES = ("bootstrap-provenance.json", "toolchain.json", "source-files.json",
                    reader_proof.OBJECTS, "CMakeCache.txt", "CMakeCXXCompiler.cmake")
FHD_SETUP_FILES = {*FHD_SETUP_HASHES, "setup.json", "configure.log", "helper-build.log"}
FHD_FAILURE_TAIL_BYTES = 16 * 1024
ELIGIBLE = ("spatial-neutral-off", "spatial-neutral-hot", "spatial-neutral-cold")
# These observed source-side RGBs are fixed before any Windows execution.
DARK = (.14200000095367432, .09891999983787537, .08403999948501586)
CLEAR = (.15555645127631726, .10817940740212124, .09098998330472677)
RIB_OFF = (.15071793992969862, .10490179895475495, .08855127417047587)
ROOF_VISIBLE = (.08005163369600933, .05118305876074421, .03933480970099884)
ROOF_REMOVED = (.1651531004662945, .11437178300564377, .09535274940806726)
RGB = {"stock": (DARK, DARK, ROOF_VISIBLE), "selected": (CLEAR, DARK, ROOF_VISIBLE),
       "global-off": (CLEAR, RIB_OFF, ROOF_VISIBLE), "rib-roof": (CLEAR, RIB_OFF, ROOF_VISIBLE),
       "removed": (CLEAR, DARK, ROOF_REMOVED)}
NEGATIVES = ((0, "stock"), (1, "global-off"), (1, "rib-roof"), (2, "removed"))


def reference(variants):
    """Check all CPU rays and policy donors against frozen RGB before capture."""
    views = {}
    for arm, raw in variants.items():
        document, root, _, _ = parsed(raw)
        oracle = film.FrameOracle(document, root)
        need((oracle.width, oracle.height) == source.EXTENT and oracle.renderer.samples == 1,
             "source observer raster or sample count differs")
        rows = []
        trace = oracle.renderer.trace
        for pixel, rgb in zip(source.ANCHORS, RGB[arm], strict=True):
            calls = []

            def observe(*args, **kwargs):
                hit = trace(*args, **kwargs)
                calls.append((kwargs.get("ignore"), None if hit is None else hit.object_id))
                return hit

            x, y = pixel
            with patch.object(oracle.renderer, "trace", observe):
                rgba, (depth,), _ = oracle.sample(source.TICK, (x, y, x + 1, y + 1))
            need(rgba[3] == 1 and math.isfinite(depth) and all(
                abs(a - b) < 1e-10 for a, b in zip(rgba[:3], rgb, strict=True)), "frozen source RGB changed")
            (ignore, primary), *shadows = calls
            need(ignore is None and (len(shadows) == 0 if arm == "global-off" else
                 len(shadows) == 1 and shadows[0][0] == primary), "wrong primary or point-query ownership")
            rows.append((primary, None if not shadows else shadows[0][1], depth))
        views[arm] = rows
    expected_primary = (source.RECEIVER, source.RECEIVER, source.ROOF)
    expected_blockers = ((source.ROOF, source.ROOF, None), (None, source.RIB, None))
    for arm, blockers in zip(ARMS, expected_blockers, strict=True):
        need(tuple(row[0] for row in views[arm]) == expected_primary
             and tuple(row[1] for row in views[arm]) == blockers, "frozen source hit ownership changed")
    need([row[2] for row in views["stock"]] == [row[2] for row in views["selected"]]
         and views["removed"][2][0] == source.RECEIVER
         and views["removed"][2][2] > views["selected"][2][2]
         and [row[1] for row in views["rib-roof"]] == [None, None, None],
         "source negative did not remove its expected blocker or roof")
    need(all(max(abs(a-b) for a,b in zip(RGB["selected"][i], RGB[other][i], strict=True)) > 2*source.TOLERANCE
             for i, other in NEGATIVES), "prospective RGB intervals overlap a negative")
    return dict(extent=list(source.EXTENT), tick=source.TICK, tolerance=source.TOLERANCE,
                anchors=[list(p) for p in source.ANCHORS], alpha=1, rgb=RGB,
                source_sha256={k: digest(v) for k, v in variants.items()},
                trace={k: [[primary, blocker] for primary, blocker, _ in rows] for k, rows in views.items()},
                rejects=[list(row) for row in NEGATIVES])


def compare_frame(path, arm):
    raw = bounded_file(path, FRAME_BYTES)
    measured = native.scan_capture(path, extent=source.EXTENT, linear_rgb=True)
    need(measured["sha256"] == digest(raw) and measured["bytes"] == FRAME_BYTES, "source readback bytes changed")
    observed = []
    for (x, y), expected in zip(source.ANCHORS, RGB[arm], strict=True):
        actual = struct.unpack_from("<3f", raw, 16 * (y * source.EXTENT[0] + x))
        error = max(abs(a-b) for a,b in zip(actual, expected, strict=True))
        need(error <= source.TOLERANCE, f"{arm} at {(x, y)} differs from the predeclared source RGB interval")
        observed.append(list(actual))
    if arm == "selected":
        for index, other in NEGATIVES:
            need(max(abs(a-b) for a,b in zip(observed[index], RGB[other][index], strict=True)) > source.TOLERANCE,
                 "selected source ray registered a predeclared negative")
    return {"sha256": measured["sha256"], "bytes": measured["bytes"], "rgb": observed}


def compare_pair(measurements):
    stock, selected = (measurements[name]["rgb"][0] for name in ARMS)
    need(all(b > a for a,b in zip(stock, selected, strict=True)), "natively selected wall did not brighten in every channel")


def compiler_environment(tools, revision):
    return {**os.environ, "NW_CI_SHARED_DIGEST_HELPER": tools["nw02"]["path"],
            "NW_CI_SHARED_DIGEST_SHA256": tools["nw02"]["sha256"], "NW_CI_SHARED_DIGEST_SOURCE": revision}


def observation_start():
    return {"frames_submitted": 0, "frames_captured": 0, "sessions": []}


def spatial_eligibility(out, context, tools, closure, run, work):
    out.mkdir()
    receipt = observation_start()
    receipt.update(status="failed", identity=context, reader_sha256=tools["reader"]["sha256"])
    try:
        packages = spatial.compile_packages(ROOT, out, closure, Path(tools["dxc"]["path"]),
            partial(run, env=compiler_environment(tools, context["source_sha"])), receipt, neutral_only=True)
        result = {"semantic_frames": {}}
        observed = spatial.observe_neutral(Path(tools["reader"]["path"]), packages, out, receipt, work.expires,
                                           partial(native.capture_session, warp_only=True), result, {}, frame_budget=4)
        result["independent"] = spatial.reject_stale_neutral_output(out, observed)
        first = receipt["sessions"][0]
        need(guard.adapter_identity(first["events"][0], first["package_sha256"], "ready") == receipt["adapter"],
             "same-session spatial eligibility lacked a queried WARP adapter")
        need(receipt["frames_submitted"] == receipt["frames_captured"] == 4, "incomplete eligible reader")
        receipt.update(spatial=result, status="passed")
        guard.seal(out / "receipt.json", receipt, work)
    except Exception as error:
        receipt.update(status="failed", failure=str(error))
        guard.save_failure(out / "receipt.json", receipt)
        raise
    return {"adapter": receipt["adapter"], "receipt_sha256": native.digest(out / "receipt.json")}


def observer_roles(path):
    document, program = observer_source(path)
    atlas = whole.overlay_atlas(program, source.EXTENT, observer=True)
    lowering = whole.lower_program(document, program, atlas, source.EXTENT, observer=True)
    _, _, _, frame, _, generated, _ = lowering
    demands, compositor = shaders.source_demands(program, frame, generated)
    cue, = program.clips
    need(cue.start == cue.local_start == 0 and cue.start <= source.TICK < cue.end and
         tuple(g.entry_point for g in generated) == ENTRIES and
         ((tuple(row.entry for row in demands) == ("FilmPrepare", "FilmRefit", "CSMain") and compositor == 4)
          if path.stem == "selected" else (not demands and compositor is None)),
         "observer source did not select the expected one-cue program")
    return document, program, atlas, lowering


def verify_observer(raw, document, program, atlas, lowering):
    resources, params, init, frame, root, generated, _ = lowering
    model = nwp.decode_package(raw, allow_dev=False)
    version = "1.8.2407.7"
    fingerprint = {"graph": document.semantic_identity().digest, "dxil": version, "optimization": "O2",
                   "scenes": [c.sources for c in program.clips],
                   "shaders": [(s.hlsl_sha256, s.entry_point, s.target) for s in generated],
                   "overlay_sha256": digest(atlas), "score_sha256": digest(program.score)}
    need(model.capability.profile_id == nwp.COMMON_PROFILE_ID and model.capability.toolchain_dxc_version == version
         and model.capability.toolchain_identity == "dxc:" + version
         and model.capability.compiler_fingerprint == "sha256:v1:" + digest(nwp.canonical_json_bytes(fingerprint))
         and model.flags == (1 | nwp.AUDIO_EXTENSION_FLAG) and not model.history
         and (list(model.resources), list(model.parameters), list(model.initialization), list(model.frame),
              list(model.root_signatures), model.audio_song) == (resources, params, init, frame, whole.program_roots(root), program.score)
         and nwp.encode_package(model) == raw, "ordinary package differs from independently lowered observer source")
    roots = whole.shader_root_ids(init)
    for slot, (expected, actual) in enumerate(zip(generated, model.shaders, strict=True), 1):
        need(actual == nwp.ShaderRecord(slot, expected.entry_point, expected.target, actual.blob,
                                       roots[slot], expected.family, *expected.thread_group), "observer slot differs")
    return model


def compare_packages(stock, selected):
    for field in fields(stock):
        if field.name not in ("capability", "shaders"):
            need(getattr(stock, field.name) == getattr(selected, field.name), "caster declaration changed linked package layout")
    for a, b in zip(stock.shaders, selected.shaders, strict=True):
        need((a.blob != b.blob) == (a.entry_point == "CSMain"), "source pair changed a peer or did not change its primary")


def role_key(shader):
    return shader.hlsl_sha256, shader.entry_point, shader.target


def windows_program(shader, blob, stage, dxc, run):
    file = stage / "program.dxil"
    file.write_bytes(blob)
    log = stage / "dump.txt"
    run([dxc, "-dumpbin", file], cwd=stage, log=log)
    dump = log.read_bytes().replace(b"\r\n", b"\n").split(b"\n", 1)[1]
    _, checked = _layout(blob)
    return _program(dump, "windows", checked, shader.entry_point,
                    layered_compositor=shader.entry_point == "FilmCompose")


def role_record(slot, shader, blob, canonical_ir_sha):
    return {"slot": slot, "entry": shader.entry_point, "hlsl_sha256": shader.hlsl_sha256,
            "windows_dxil_sha256": digest(blob), "canonical_ir_sha256": canonical_ir_sha}


def prepare_pair(request):
    """A deadline-bounded child owns the ordinary compiler and independent replay."""
    packet = focused.read(request)
    out = Path(packet["output"])
    tools = packet["tools"]
    work = guard.Deadline(packet["deadline"], "NW-45 source/compile/replay")
    native._command_deadline = work.expires
    guard.verify_tools(tools, work)
    variants = work.call("derive five authenticated gallery source variants", source.reduced_sources,
                         (ROOT / source.SOURCE).read_bytes())
    oracle = work.call("freeze five independent source controls", reference, variants)
    guard.seal(out / "oracle.json", oracle, work)
    dxc, helper = (Path(tools[key]["path"]) for key in ("dxc", "nw02"))
    models, cache = [], {}
    producer_count = 0
    replay_run = partial(native.command, timeout=SOURCE_SECONDS)
    with compiler._verified_nw02_executable(helper, helper.parent, expected_hash=tools["nw02"]["sha256"]):
        for arm in ARMS:
            directory = out / arm
            directory.mkdir()
            path = directory / (arm + ".nwgraph")
            path.write_bytes(variants[arm])
            document, program = observer_source(path)
            atlas = whole.overlay_atlas(program, source.EXTENT, observer=True)
            stage = request.parent / (arm + "-compile")
            stage.mkdir()
            stats = {}
            package, _, _, _ = work.call("compile ordinary linked " + arm, whole.compile_whole,
                document, program, atlas, dxc=str(dxc), cache_dir=request.parent / "producer-cache", optimization="O2",
                allow_unpinned_dxc=False, stage=stage, render_extent=source.EXTENT, stats=stats, observer=True)
            producer_count += stats["shader_dxil_compiles"]
            (directory / "scene.nwp").write_bytes(package)
            independent = work.call("derive exact one-cue " + arm, observer_roles, path)
            model = work.call("authenticate exact one-cue " + arm, verify_observer, package, *independent)
            models.append(model)
            generated = independent[3][5]
            guard.verify_tools(tools, work)
            records = []
            for slot, (shader, actual) in enumerate(zip(generated, model.shaders, strict=True), 1):
                key = (*role_key(shader), *(tools[name]["sha256"] for name in ("dxc", *focused.DXC_FILES[1:])))
                if key not in cache:
                    expected_dir = request.parent / ("expected-" + str(len(cache)))
                    expected = work.call("compile independent expected role", compile_windows_source,
                                         shader, "expected", expected_dir, dxc, run=replay_run)
                    ir = work.call("decode exact Windows role", windows_program, shader, expected, expected_dir,
                                   dxc, replay_run)
                    cache[key] = (expected, digest(ir))
                expected, ir_sha = cache[key]
                work.call("compare actual linked slot", require_role_bytes, expected, actual.blob)
                records.append(role_record(slot, shader, actual.blob, ir_sha))
            guard.seal(directory / "programs.json", records, work)
    work.call("compare unchanged package bindings", compare_packages, *models)
    guard.verify_tools(tools, work)
    need(producer_count == len(cache) == PROGRAM_COUNT, "ordinary/emitted compile counts differ")
    guard.seal(out / "prepared.json", {"producer_compiles": producer_count, "expected_compiles": len(cache),
                                      "compared_slots": len(ARMS) * len(ENTRIES), "oracle_sha256": digest(encoded(oracle))}, work)


def observe_pair(out, scratch, bound, context, total):
    out.mkdir()
    started = time.monotonic()
    end = min(started + TOTAL_SECONDS, total.expires)
    source_work = guard.Deadline(min(started + SOURCE_SECONDS, end - NATIVE_SECONDS - EVIDENCE_SECONDS),
                                 "NW-45 source/compile/replay")
    tools = bound["tools"]
    receipt = {**observation_start(), "identity": context, "status": "failed", "limits": STAGE_LIMITS,
               "binding": bound, "adapter": bound["eligibility"]["adapter"], "frames_checked": 0, "anchors": {}}
    active = source_work
    active_arm = None
    previous = native._command_deadline
    try:
        request = scratch / "pair.json"
        source_work.write(request, encoded({"output": str(out), "deadline": source_work.expires, "tools": tools}))
        print("START exact NW-45 source controls and linked role replay (100s)", flush=True)
        focused.setup_command(source_work, guard.Deadline(min(source_work.expires + focused.CLEANUP_SECONDS, end),
                              "NW-45 pair compiler cleanup"), [sys.executable, __file__, "prepare", request],
                              cwd=ROOT, log=out / "compile.log")
        prepared = focused.read(out / "prepared.json")
        receipt["source_seconds"] = time.monotonic() - started
        begin = time.monotonic()
        native_end = min(begin + NATIVE_SECONDS, end - EVIDENCE_SECONDS)
        active = guard.Deadline(native_end - native.CLEANUP_SECONDS, "NW-45 two serial frames")
        native._command_deadline = active.expires
        print("END source roles; START two serial source frames (120s including cleanup)", flush=True)
        for arm in ARMS:
            active_arm = arm
            guard.verify_tools(tools, active)
            folder = out / arm

            def check_frame(tick, path):
                need(tick == source.TICK, "unapproved NW-45 source tick")
                receipt["anchors"][arm] = active.call("compare frozen source anchors", compare_frame, path, arm)
                receipt["frames_checked"] += 1

            active.remaining(f"capture {arm} source frame at tick {source.TICK}")
            print(f"START {active.operation}", flush=True)
            native.capture_session(Path(tools["reader"]["path"]), folder / "scene.nwp", (source.TICK,),
                                   folder / "capture", receipt, active.expires, validation=True,
                                   extent=source.EXTENT, frame_budget=2, on_frame=check_frame,
                                   warp_only=True, linear_rgb=True)
            active.remaining("finish " + arm + " retirement")
        active_arm = None
        active.call("compare changed receiver direction", compare_pair, receipt["anchors"])
        guard.verify_tools(tools, active)
        receipt["native_seconds"] = time.monotonic() - begin
        active = guard.Deadline(min(time.monotonic() + EVIDENCE_SECONDS, end), "NW-45 pair evidence seal")
        native._command_deadline = active.expires
        need(receipt["frames_submitted"] == receipt["frames_captured"] == receipt["frames_checked"] == 2,
             "wrong exact source frame inventory")
        receipt.update(status="passed", prepared=prepared, elapsed_before_seal_seconds=time.monotonic() - started)
        guard.seal(out / "receipt.json", receipt, active)
        focused.seal(out, ROLE + ".pair", context, active)
        print("END exact NW-45 pair: two independently checked and retired source frames", flush=True)
    except Exception as error:
        receipt.update(status="failed", failure=str(error), first_operation=active.operation)
        if active_arm is not None:
            receipt["first_arm"] = active_arm
        guard.save_failure(out / "receipt.json", receipt)
        print("HOLD exact source pair at " + active.operation + ": " + str(error), file=sys.stderr, flush=True)
        raise
    finally:
        native._command_deadline = previous


def shipping_target(revision):
    target, = (entry for entry in distribution.catalog(ROOT, revision) if entry["id"] == "sample.nw45-stairwell")
    need(target["kind"] == "sample" and target["graph"] == "samples/nw45-stairwell/nw45-stairwell.nwgraph",
         "source target differs from the ordinary shipping owner")
    return target


@contextmanager
def fhd_phase(name):
    started = time.monotonic()
    focused.command_notice(f"START NW-45 FHD {name}")
    try:
        yield
    except Exception as error:
        focused.command_notice(f"FAIL NW-45 FHD {name} elapsed={time.monotonic() - started:.3f}s: {error}")
        raise
    else:
        focused.command_notice(f"END NW-45 FHD {name} elapsed={time.monotonic() - started:.3f}s")


def save_fhd_donor_failure(destination, arm, operation, log, error):
    """Keep the causal command and bounded output before the private tree retires."""
    receipt = {"arm": arm, "operation": operation, "failure": str(error)}
    if log is not None:
        try:
            with log.open("rb") as stream:
                command = stream.readline(FHD_FAILURE_TAIL_BYTES)
                start = stream.tell()
                end = stream.seek(0, os.SEEK_END)
                tail = max(start, end - FHD_FAILURE_TAIL_BYTES)
                stream.seek(tail)
                receipt.update(command=command.decode("utf-8", errors="replace").rstrip("\r\n"),
                               output=stream.read(FHD_FAILURE_TAIL_BYTES).decode("utf-8", errors="replace"),
                               omitted_output_bytes=tail - start)
        except OSError as log_error:
            receipt["log_error"] = str(log_error)
    try:
        guard.save_failure(destination / "failure.json", receipt)
    except OSError as evidence_error:
        error.add_note(f"Could not retain NW-45 FHD {arm} failure: {evidence_error}")


def deliver_fhd(out, scratch, tools, context, run, deadline):
    out.mkdir()
    target = shipping_target(context["source_sha"])
    profile = distribution.PROFILES[0]
    deadline.call("stage exact named editable input blobs", distribution.stage_sources, ROOT, target, out)
    deadline.call("verify editable shipping sources", distribution.verify_sources, ROOT, target, out)
    dxc = Path(tools["dxc"]["path"])
    player = scratch / "nodewerk-player.exe"
    guard.verify_tools(tools, deadline)
    with fhd_phase("ordinary export"):
        run([sys.executable, ROOT / "tools/nodewerkc.py", "export", distribution.film_source(target, out), player,
             "--render-profile", profile["render_profile"], "--dxc", dxc,
             "--film-build-dir", scratch / "shipping-build"], cwd=ROOT, log=out / "export.log",
             timeout=FHD_SECONDS, env=compiler_environment(tools, context["source_sha"]))
    original = out / profile["name"]
    original.mkdir()
    for path in (player, player.with_suffix(".export") / "film.nwp", player.with_suffix(".export") / "composition.json"):
        deadline.call("retain ordinary FHD file", shutil.copyfile, path, original / path.name)
    guard.verify_tools(tools, deadline)
    row = {"role": distribution.FILM_ROLE, "extent": profile["extent"], "shared_build": "shared-film-build",
           "inbox_imports": distribution.pe_imports(original / player.name)}
    helper = Path(tools["nw02"]["path"])
    with (fhd_phase("derive two donor programs"),
          compiler._verified_nw02_executable(helper, helper.parent, expected_hash=tools["nw02"]["sha256"])):
        donors, slot, selected = deadline.call("derive two exact FHD donor programs", fhd_roles, target, out, scratch)
    raw = bounded_file(original / "film.nwp", nwp.MAX_PACKAGE_BYTES)
    model = nwp.decode_package(raw, allow_dev=False)
    need(model.capability.toolchain_identity == "dxc:1.8.2407.7" and len(model.shaders) == 40
         and model.shaders[slot - 1].entry_point == selected.entry_point, "foreign FHD shipping package")
    evidence = {}
    for name, shader in donors.items():
        destination = out / name
        destination.mkdir()
        sandbox = scratch / ("compiler-" + name)
        operation, log = "verify tools", None
        with fhd_phase(name + " donor compile, disassemble and reseal"):
            try:
                guard.verify_tools(tools, deadline)
                operation, log = "compile", sandbox / "compile.log"
                binary = compile_windows_source(shader, "source-donor", sandbox, dxc, run=run)
                operation, log = "disassemble", sandbox / "dump.txt"
                ir = windows_program(shader, binary, sandbox, dxc, run)
                operation, log = "verify tools after disassembly", None
                guard.verify_tools(tools, deadline)
                operation = "reseal PE"
                deadline.write(destination / "source-donor.dxil", binary)
                record = role_record(slot, shader, binary, digest(ir))
                record.update(deadline.call("reseal private " + name + " PE and report", reseal,
                                            target, original, destination / profile["name"], slot, binary))
                evidence[name] = record
            except Exception as error:
                save_fhd_donor_failure(destination, name, operation, log, error)
                raise
    need(len({data["windows_dxil_sha256"] for data in evidence.values()} |
             {digest(model.shaders[slot - 1].blob)}) == 3, "FHD selected and two donor programs must differ")
    guard.seal(out / "receipt.json", {"role": distribution.FILM_ROLE, "identity": context, "profile": profile,
                                      "binding": tools, "shipping_row": row, "donors": evidence,
                                      "slot": slot, "donor_compiles": 2, "ordinary_fhd_exports": 1}, deadline)


def fhd_roles(target, out, scratch):
    profile = distribution.PROFILES[0]
    extent = tuple(profile["extent"])
    document, program = distribution.read_film(target, out)
    live = (out / "source/end-gallery.nwgraph").read_bytes()
    original = whole.lower_program(document, program, whole.overlay_atlas(program, extent), extent)
    demands, _ = shaders.source_demands(program, original[3], original[5])
    slots = [row.slot for row in demands if row.entry == "CSMain"]
    need(slots == [22, 25, 28] and len({role_key(original[5][i-1]) for i in slots}) == 1,
         "FHD gallery no longer has three identical source-selected primary programs")
    # Change the last occurrence, so the actual reader must compare repeated slots.
    slot = slots[-1]
    donors = {}
    for name, graph in source.full_source_variants(live).items():
        work = scratch / ("derive-" + name)
        shutil.copytree(out / "source", work / "source")
        (work / "source/end-gallery.nwgraph").write_bytes(graph)
        peer_doc, peer_program = distribution.read_film(target, work)
        lowered = whole.lower_program(peer_doc, peer_program, whole.overlay_atlas(peer_program, extent), extent)
        need(all(original[i] == lowered[i] for i in (0, 1, 2, 3, 4, 6)) and
             [i for i, (a,b) in enumerate(zip(original[5], lowered[5], strict=True), 1) if a != b] == slots,
             "FHD donor changed a peer or the ordinary schedule")
        donors[name] = lowered[5][slot - 1]
    selected = original[5][slot - 1]
    need(len({role_key(shader) for shader in (*donors.values(), selected)}) == 3, "source donor programs overlap")
    return donors, slot, selected


def install_package_resource(path, package):
    """Update one resource in a private PE copy, using the existing language."""
    import ctypes
    from ctypes import wintypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    callback_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HMODULE, ctypes.c_void_p, ctypes.c_void_p,
                                      wintypes.WORD, wintypes.LPARAM)
    kernel.LoadLibraryExW.argtypes = [wintypes.LPCWSTR, wintypes.HANDLE, wintypes.DWORD]
    kernel.LoadLibraryExW.restype = wintypes.HMODULE
    kernel.EnumResourceLanguagesW.argtypes = [wintypes.HMODULE, ctypes.c_void_p, ctypes.c_void_p,
                                              callback_type, wintypes.LPARAM]
    kernel.FreeLibrary.argtypes = [wintypes.HMODULE]
    kernel.BeginUpdateResourceW.argtypes = [wintypes.LPCWSTR, wintypes.BOOL]
    kernel.BeginUpdateResourceW.restype = wintypes.HANDLE
    kernel.UpdateResourceW.argtypes = [wintypes.HANDLE, ctypes.c_void_p, ctypes.c_void_p, wintypes.WORD,
                                     ctypes.c_void_p, wintypes.DWORD]
    kernel.EndUpdateResourceW.argtypes = [wintypes.HANDLE, wintypes.BOOL]
    handle = kernel.LoadLibraryExW(str(path), None, 0x00000002 | 0x00000020)
    if not handle:
        raise ctypes.WinError(ctypes.get_last_error())
    languages = []

    @callback_type
    def record(_module, _type, _name, language, _context):
        languages.append(language)
        return True

    try:
        if not kernel.EnumResourceLanguagesW(handle, film_pe.RT_RCDATA, film_pe.PACKAGE_ID, record, 0):
            raise ctypes.WinError(ctypes.get_last_error())
    finally:
        kernel.FreeLibrary(handle)
    language, = languages
    update = kernel.BeginUpdateResourceW(str(path), False)
    if not update:
        raise ctypes.WinError(ctypes.get_last_error())
    content = ctypes.create_string_buffer(package)
    if not kernel.UpdateResourceW(update, film_pe.RT_RCDATA, film_pe.PACKAGE_ID, language, content, len(package)):
        error = ctypes.get_last_error()
        kernel.EndUpdateResourceW(update, True)
        raise ctypes.WinError(error)
    if not kernel.EndUpdateResourceW(update, False):
        raise ctypes.WinError(ctypes.get_last_error())


def reseal(target, original, destination, slot, binary):
    destination.mkdir()
    original_package = bounded_file(original / "film.nwp", nwp.MAX_PACKAGE_BYTES)
    model = nwp.decode_package(original_package, allow_dev=False)
    records = list(model.shaders)
    need(records[slot - 1].blob != binary, "source donor left the actual primary unchanged")
    records[slot - 1] = replace(records[slot - 1], blob=binary)
    body = nwp.encode_package(replace(model, shaders=records))
    need(nwp.encode_package(nwp.decode_package(body, allow_dev=False)) == body, "resealed native package no longer admits")
    (destination / "film.nwp").write_bytes(body)
    executable = destination / "nodewerk-player.exe"
    shutil.copyfile(original / executable.name, executable)
    install_package_resource(executable, body)
    raw = bounded_file(executable, film_pe.IMAGE_MAX)
    need(film_pe.embedded_package(raw) == body and distribution.pe_imports(executable) == distribution.pe_imports(original / executable.name),
         "resealed PE does not contain the unchanged-import private package")
    report = focused.read(original / "composition.json")
    changed = dict(package_bytes=len(body), package_sha256=digest(body), executable_bytes=len(raw), executable_sha256=digest(raw))
    need(report["source"] == target["slug"] + ".nwgraph", "foreign FHD compiler report")
    report.update(changed)
    (destination / "composition.json").write_bytes(encoded(report))
    return changed


def run_fhd_stage(out, scratch, tools, context, total):
    scratch.mkdir()
    started = time.monotonic()
    end = min(started + FHD_SECONDS, total.expires - EVIDENCE_SECONDS)
    work = guard.Deadline(end - focused.CLEANUP_SECONDS, "exact FHD donor production")
    run = partial(focused.setup_command, work, guard.Deadline(end, "FHD tool retirement"))
    previous = native._command_deadline
    native._command_deadline = work.expires
    try:
        deliver_fhd(out, scratch, tools, context, run, work)
    finally:
        native._command_deadline = previous
    return time.monotonic() - started


def run_focused(out):
    context = focused.focused_context(SELECTOR)
    need(context["pr_number"] == 224, "NW-45 qualification belongs to PR #224")
    need(out.resolve() == out and not out.exists(), "fresh ordinary focused output required")
    out.mkdir(parents=True)
    started = time.monotonic()
    total = guard.Deadline(started + FOCUSED_SECONDS, "complete explicit NW-45 qualification")
    receipt = {"identity": context, "status": "failed", "budget_seconds": FOCUSED_SECONDS}
    with tempfile.TemporaryDirectory(prefix="nw45-focused-") as name:
        scratch = Path(name).resolve()
        try:
            stage = "private reader and spatial eligibility"
            bound, _ = focused.build_reader(out / "reader", scratch, context, extra_inputs=EXTRA_INPUTS,
                                            qualify=partial(spatial_eligibility, out / "eligibility", context),
                                            expires=total.expires - TOTAL_SECONDS)
            stage = "two exact gallery source frames"
            observe_pair(out / "pair", scratch, bound, context, total)
            stage = "FHD shipping negatives"
            receipt["fhd_seconds"] = run_fhd_stage(out / "fhd", scratch / "fhd", bound["tools"], context, total)
        except Exception as error:
            receipt.update(status="failed", failure=str(error), first_phase=stage)
            guard.save_failure(out / "receipt.json", receipt)
            raise
    stage = "complete immutable focused payload"
    try:
        receipt.update(status="passed", elapsed_before_seal_seconds=time.monotonic() - started)
        guard.seal(out / "receipt.json", receipt, total)
        focused.seal(out, ROLE, context, total)
    except Exception as error:
        receipt.update(status="failed", failure=str(error), first_phase=stage)
        guard.save_failure(out / "receipt.json", receipt)
        raise


def fhd_build_paths(directory):
    cache = cache_entries(directory)
    for key, value in {**reader_proof.PROFILE, "NW_ACTIVE_TOOLCHAIN_ID": "clang-cl-lld",
                       "CMAKE_GENERATOR": "Ninja"}.items():
        need(cache.get(key, (None, None))[1] == value, "offline helper build profile differs: " + key)
    metadata = (directory / "CMakeCXXCompiler.cmake").read_text(encoding="utf-8")
    selected = {}
    for key, program in (("CMAKE_CXX_COMPILER", "clang-cl.exe"), ("CMAKE_LINKER", "lld-link.exe"),
                         ("CMAKE_CXX_COMPILER_LINKER", "lld-link.exe")):
        values = re.findall(r'^set\(' + key + r' "([^";]+)"\)$', metadata, re.M)
        need(len(values) == 1, "missing or ambiguous offline helper metadata: " + key)
        selected["compiler:" + key] = (program, values[0])
    for key, program in (("CMAKE_MAKE_PROGRAM", "ninja.exe"), ("CMAKE_LINKER", "lld-link.exe"),
                         ("CMAKE_CXX_COMPILER", "clang-cl.exe")):
        if key in cache:
            selected["cache:" + key] = (program, cache[key][1])
    need("cache:CMAKE_MAKE_PROGRAM" in selected and "CMAKE_CACHEFILE_DIR" in cache,
         "offline helper cache lacks Ninja or its owned build directory")
    return selected, PureWindowsPath(cache["CMAKE_CACHEFILE_DIR"][1])


def fhd_tool_bindings(directory, tools, helper_path, *, resolve=None):
    paths, build_dir = fhd_build_paths(directory)
    need(PureWindowsPath(helper_path) == build_dir / "nw_graph_cli.exe",
         "offline graph helper is outside its configured build directory")
    bindings = {}
    for key, (program, path) in paths.items():
        observed = PureWindowsPath(path)
        pinned = tools["files"][program]
        canonical = PureWindowsPath(pinned["path"])
        need(observed.is_absolute() and canonical.is_absolute() and observed.name.lower() == program
             and observed.drive.lower() == canonical.drive.lower() and len(observed.parts) == len(canonical.parts)
             and all(actual.lower() == expected.lower() or re.fullmatch(r"[^ .~]{1,6}~[1-9][0-9]*", actual)
                     for actual, expected in zip(observed.parts, canonical.parts, strict=True)),
             "invalid observed offline helper tool path: " + key)
        if resolve is not None:
            need(resolve(path) == resolve(pinned["path"]), "offline helper tool differs from pinned " + program)
        bindings[key] = {"observed": path, "pinned": pinned}
    return bindings


def resolve_fhd_tool(path):
    return Path(path).resolve(strict=True)


def build_fhd_setup(directory, scratch, context, total):
    started = time.monotonic()
    end = min(started + focused.SETUP_SECONDS, total.expires - FHD_SECONDS - EVIDENCE_SECONDS)
    work = guard.Deadline(end - focused.CLEANUP_SECONDS, "offline FHD private graph helper")
    terminal = guard.Deadline(end, "offline FHD setup retirement")
    run = partial(focused.setup_command, work, terminal, cwd=ROOT)
    previous = native._command_deadline
    native._command_deadline = work.expires
    directory.mkdir()
    try:
        bootstrap = Path(os.environ["RUNNER_TEMP"]) / "nw01-bootstrap-provenance.json"
        selected_dxc = shutil.which("dxc.exe")
        need(selected_dxc is not None, "pinned Windows DXC is missing")
        dxc = Path(selected_dxc).resolve(strict=True)
        tools = work.call("verify pinned offline tools", native.toolchain, ROOT, bootstrap, dxc, context["source_sha"])
        slots = runner_budget.build_slots()
        runtime = scratch / "graph-helper"
        run(["cmake", "--preset", "clang-cl-dev", "-B", runtime], log=directory / "configure.log")
        metadata = list((runtime / "CMakeFiles").glob("*/CMakeCXXCompiler.cmake"))
        need(len(metadata) == 1, "ambiguous configured offline helper compiler")
        work.call("retain CMake cache", shutil.copyfile, runtime / "CMakeCache.txt", directory / "CMakeCache.txt")
        work.call("retain CMake compiler", shutil.copyfile, metadata[0], directory / "CMakeCXXCompiler.cmake")
        helper = runtime / "nw_graph_cli.exe"
        bindings = work.call("bind observed CMake tool paths", fhd_tool_bindings, directory, tools, helper,
                             resolve=resolve_fhd_tool)
        run(["cmake", "--build", runtime, "--target", "nw_graph_cli", "--parallel", str(slots)],
            log=directory / "helper-build.log")
        need(helper.resolve(strict=True) == helper, "offline graph helper left its private build directory")
        paths = {"nw02": helper, "dxc": dxc, **{name: dxc.with_name(name) for name in focused.DXC_FILES[1:]}}
        active = {name: {"path": str(path), "sha256": work.call("hash " + name, native.digest, path)}
                  for name, path in paths.items()}
        bound = {"identity": context, "tools": active, "tool_paths": bindings, "slots": slots,
                 "setup_seconds_limit": focused.SETUP_SECONDS}
        focused.recorded_tools(bound, tools, reader_required=False)
        with compiler._verified_nw02_executable(helper, runtime, expected_hash=active["nw02"]["sha256"]):
            work.remaining("verify private offline graph helper")
        sources = work.call("hash offline source closure", lambda: {
            path: native.digest(ROOT / path) for path in focused.tracked_inputs(FHD_INPUTS)})
        work.write(directory / "source-files.json", encoded(sources))
        objects = work.call("bind offline source Git objects", reader_proof.source_objects, sources)
        work.write(directory / reader_proof.OBJECTS, encoded(objects))
        work.write(directory / "toolchain.json", encoded(tools))
        work.call("retain offline bootstrap", shutil.copyfile, bootstrap, directory / "bootstrap-provenance.json")
        guard.verify_tools(active, work)
        bound["sha256"] = {name: work.call("hash " + name, native.digest, directory / name)
                           for name in FHD_SETUP_HASHES}
        bound["setup_seconds"] = time.monotonic() - started
        guard.seal(directory / "setup.json", bound, terminal)
        return active
    finally:
        native._command_deadline = previous


def run_offline_fhd(out):
    context = focused.focused_context(FHD_SELECTOR)
    need(context["pr_number"] == 224 and focused.development.selectors(os.environ["FOCUSED_TESTS_JSON"]) == [FHD_SELECTOR],
         "select only the exact NW-45 offline FHD proof")
    need(out.resolve() == out and not out.exists(), "fresh ordinary offline FHD output required")
    out.mkdir(parents=True)
    started = time.monotonic()
    total = guard.Deadline(started + FOCUSED_SECONDS, "complete offline FHD qualification")
    receipt = {"role": FHD_ROLE, "identity": context, "status": "failed", "budget_seconds": FOCUSED_SECONDS}
    stage = "private graph helper and compiler"
    try:
        with tempfile.TemporaryDirectory(prefix="nw45-offline-fhd-") as name:
            scratch = Path(name).resolve(strict=True)
            with fhd_phase(stage):
                tools = build_fhd_setup(out / "setup", scratch, context, total)
            stage = "shipping export and donor checks"
            with fhd_phase(stage):
                receipt["fhd_seconds"] = run_fhd_stage(out / "fhd", scratch / "fhd", tools, context, total)
        stage = "seal offline FHD payload"
        with fhd_phase(stage):
            seal = guard.Deadline(min(time.monotonic() + EVIDENCE_SECONDS, total.expires), stage)
            receipt.update(status="passed", elapsed_before_seal_seconds=time.monotonic() - started)
            guard.seal(out / "receipt.json", receipt, seal)
            focused.seal(out, FHD_ROLE, context, seal)
    except Exception as error:
        receipt.update(status="failed", failure=str(error), first_phase=stage)
        try:
            guard.save_failure(out / "receipt.json", receipt)
        except OSError as evidence_error:
            error.add_note(f"Could not retain NW-45 offline failure receipt: {evidence_error}")
        raise


def require_session(directory, session, *, original, final, extent, ticks, filenames, adapter,
                    reload_counts=None, linear_rgb=False):
    need({p.name for p in directory.iterdir()} == {"events.json", "stats.json", "stderr.log", *filenames},
         "unexpected native capture members")
    events = read_records(directory / "events.json")
    expected_events = len(ticks) + (3 if reload_counts is not None else 2)
    need(len(events) == expected_events and encoded(events) == encoded(session["events"]) and session["return_code"] == 0
         and session["d3d12_debug_layer_requested"] is True and session["package_sha256"] == original
         and guard.adapter_identity(events[0], original, "ready") == adapter,
         "native events are foreign or unsuccessful")
    render_events = events[1:-1]
    if reload_counts is not None:
        hot = render_events.pop(1)
        need(hot == session["reload"] and hot["event"] == "reload" and hot["ok"] is True
             and hot["requires_device_recreation"] is False and hot["exit_code"] == 0
             and hot["package_sha256"] == final and hot["reused_resources"] > 0
             and (hot["executed_init_dispatches"], hot["skipped_init_dispatches"]) == reload_counts,
             "wrong ordinary hot reload evidence")
    else:
        need("reload" not in session, "unexpected reload in independent session")
    for tick, event, capture, file in zip(ticks, render_events, session["captures"], filenames, strict=True):
        native.check_rendered(event, tick)
        measured = native.scan_capture(directory / file, extent=extent, linear_rgb=linear_rgb)
        retained_name = PureWindowsPath(capture["file"]).name
        measured["file"] = capture["file"]
        need(retained_name == file and capture == {"tick": tick, **measured},
             "actual native readback bytes differ from session receipt")
    stats_raw = bounded_file(directory / "stats.json")
    stats = distribution.object_json(stats_raw)
    need(events[-1] == {"event": "shutdown", "ok": True, "fence_retired": True, "session_renders": len(ticks)}
         and session["stats_sha256"] == digest(stats_raw) and guard.adapter_identity(stats, final, None) == adapter
         and stats["fence_retired"] is True and stats["session_renders"] == stats["frames_rendered"] == len(ticks)
         and (stats["width"], stats["height"]) == extent and stats["post_initialization_allocation_violation"] is False,
         "reader did not retire on the same queried WARP adapter")


def verify_eligibility(out, context, bound):
    receipt = focused.read(out / "receipt.json")
    adapter = bound["eligibility"]["adapter"]
    need(bound["eligibility"]["receipt_sha256"] == native.digest(out / "receipt.json")
         and receipt["identity"] == context and receipt["adapter"] == adapter and receipt["status"] == "passed"
         and receipt["reader_sha256"] == bound["tools"]["reader"]["sha256"]
         and receipt["frames_submitted"] == receipt["frames_captured"] == 4 and len(receipt["sessions"]) == 3,
         "private reader lacks successful associated spatial eligibility")
    for name in SPATIAL_INPUTS:
        file = Path(name).name
        if file == "provenance.json":
            file = "spatial-provenance.json"
        need(bounded_file(out / file) == bounded_file(ROOT / name), "same-reader neutral source member differs")
    off, a, b = (out / (item + ".nwp") for item in spatial.VARIANTS[:3])
    reload = spatial.neutral_reload_init_counts(nwp.decode_package(a.read_bytes()), nwp.decode_package(b.read_bytes()))
    runs = ((off, off, ("tick_0.rgba32f",), None), (a,b,("before-edit.rgba32f", "tick_0.rgba32f"),reload),
            (b,b,("tick_0.rgba32f",),None))
    for name, run, spec in zip(ELIGIBLE, receipt["sessions"], runs, strict=True):
        original, final, paths, counts = spec
        require_session(out / name, run, original=native.digest(original), final=native.digest(final),
                        extent=(spatial.WIDTH, spatial.HEIGHT), ticks=(0,)*len(paths), filenames=paths,
                        adapter=adapter, reload_counts=counts)
    off_frame, a_frame, b_hot, b_cold = (out / folder / name for folder, name in
        ((ELIGIBLE[0], "tick_0.rgba32f"), (ELIGIBLE[1], "before-edit.rgba32f"),
         (ELIGIBLE[1], "tick_0.rgba32f"), (ELIGIBLE[2], "tick_0.rgba32f")))
    base = spatial.input_codes(off_frame, spatial.NEUTRAL_RECT, spatial.NEUTRAL_LATE)
    a_recipe, b_recipe = spatial.neutral_recipes(out)
    observed = receipt["spatial"]["semantic_frames"]
    need(observed["neutral-off"] == {"file": off_frame.relative_to(out).as_posix(),
                                    "rgb8_sha256": spatial.reference.code_hash(base)}, "neutral off source differs")
    for name, path, recipe in (("neutral-a", a_frame, a_recipe), ("neutral-b-hot", b_hot, b_recipe),
                               ("neutral-b-cold", b_cold, b_recipe)):
        check = spatial.check_output(path, spatial.NEUTRAL_RECT, base, recipe, spatial.NEUTRAL_LATE)
        need(observed[name] == {"file": path.relative_to(out).as_posix(), **check}, "neutral eligibility RGB receipt differs")
    readbacks = {"neutral-off": off_frame, "neutral-a": a_frame, "neutral-b-hot": b_hot, "neutral-b-cold": b_cold}
    need(receipt["spatial"]["independent"] == spatial.reject_stale_neutral_output(out, readbacks)
         and b_hot.read_bytes() == b_cold.read_bytes() != a_frame.read_bytes(), "eligible hot/cold control differs")


def verify_pair(out, context, bound, *, archive=None):
    need({p.name for p in out.iterdir()} == {"oracle.json", "prepared.json", "compile.log", "receipt.json", payload.FILE,
                                            *ARMS}, "unexpected source pair evidence members")
    need(focused.read(out / payload.FILE) == {"role": ROLE + ".pair", "identity": context,
                                             "files": payload.inventory(out)}, "source pair payload differs")
    variants = source.reduced_sources((ROOT / source.SOURCE).read_bytes())
    oracle = reference(variants)
    need(bounded_file(out / "oracle.json") == encoded(oracle), "gallery source controls differ")
    receipt = focused.read(out / "receipt.json")
    need(receipt["identity"] == context and receipt["binding"] == bound and receipt["status"] == "passed"
         and receipt["limits"] == STAGE_LIMITS and receipt["adapter"] == bound["eligibility"]["adapter"]
         and checked_duration(receipt["source_seconds"], SOURCE_SECONDS, positive=True)
         and checked_duration(receipt["native_seconds"], NATIVE_SECONDS, positive=True)
         and checked_duration(receipt["elapsed_before_seal_seconds"], TOTAL_SECONDS, positive=True)
         and receipt["frames_submitted"] == receipt["frames_captured"] == receipt["frames_checked"] == 2,
         "source pair identity, retirement, budget or count differs")
    prepared = {"producer_compiles": PROGRAM_COUNT, "expected_compiles": PROGRAM_COUNT,
                "compared_slots": 8, "oracle_sha256": digest(encoded(oracle))}
    need(receipt["prepared"] == focused.read(out / "prepared.json") == prepared, "observer replay accounting differs")
    cache, models, measured = {}, [], {}
    with SolidSurfaceReplay(archive=archive) as replay:
        for arm, session in zip(ARMS, receipt["sessions"], strict=True):
            folder = out / arm
            path = folder / (arm + ".nwgraph")
            need({p.name for p in folder.iterdir()} == {path.name,"scene.nwp","programs.json","capture"}
                 and bounded_file(path) == variants[arm], "observed gallery source or membership differs")
            raw = bounded_file(folder / "scene.nwp", nwp.MAX_PACKAGE_BYTES)
            independent = observer_roles(path)
            model = verify_observer(raw, *independent)
            models.append(model)
            role_rows = []
            for slot, (expected, actual) in enumerate(zip(independent[3][5], model.shaders, strict=True), 1):
                ordinal = cache.setdefault(role_key(expected), len(cache))
                options = {"hlsl": expected.hlsl, "slot": ordinal, "actual_dxil": actual.blob}
                checked = (replay.verify_layered_compositor(**options) if expected.entry_point == "FilmCompose" else
                           replay.verify(**options, entry_point=expected.entry_point))
                role_rows.append(role_record(slot, expected, actual.blob, checked["canonical_ir_sha256"]))
            need(encoded(read_records(folder / "programs.json")) == encoded(role_rows), "gallery role replay differs")
            capture = folder / "capture"
            frame = f"tick_{source.TICK}.rgba32f"
            require_session(capture, session, original=digest(raw), final=digest(raw), extent=source.EXTENT,
                            ticks=(source.TICK,), filenames=(frame,), adapter=receipt["adapter"], linear_rgb=True)
            measured[arm] = compare_frame(capture / frame, arm)
        metrics = replay.metrics()
    compare_packages(*models)
    compare_pair(measured)
    need(measured == receipt["anchors"] and metrics["distinct_compiles"] == PROGRAM_COUNT
         and metrics["matched_slots"] == 8, "actual source pixels or replay inventory differ")
    return metrics


def verify_fhd(out, context, tools, *, archive=None):
    profile = distribution.PROFILES[0]
    target = shipping_target(context["source_sha"])
    receipt = focused.read(out / "receipt.json")
    selected = out / profile["name"]
    need({p.name for p in out.iterdir()} == {"source", "export.log", profile["name"], "receipt.json", "stock", "wrong-mask"}
         and receipt["identity"] == context and receipt["profile"] == profile and receipt["binding"] == tools
         and receipt["role"] == distribution.FILM_ROLE and receipt["donor_compiles"] == 2
         and receipt["ordinary_fhd_exports"] == 1, "unexpected FHD source, toolchain or evidence inventory")
    profile_files = {f"{profile['name']}/{name}" for name in ("film.nwp", "nodewerk-player.exe", "composition.json")}
    expected_files = {"export.log", "receipt.json", *profile_files,
                      *("source/" + entry["name"] for entry in target["inputs"].values())}
    for arm in ("stock", "wrong-mask"):
        expected_files.update({arm + "/source-donor.dxil", *(arm + "/" + name for name in profile_files)})
    need({p.relative_to(out).as_posix() for p in out.rglob("*") if p.is_file()} == expected_files,
         "foreign or missing FHD source, PE or donor member")
    distribution.verify_sources(ROOT, target, out)
    verified = distribution.verify_film(target, out, profile, receipt["shipping_row"], archive=archive)
    point_proof = verified.get(distribution.POINT_SHADOW_PROGRAMS, verified) if verified is not None else None
    need(point_proof is not None and point_proof["primary_compiles"] == 1 and point_proof["primary_comparisons"] == 3,
         "ordinary FHD receiving path did not check all authored primary occurrences")
    selected_raw = bounded_file(selected / "film.nwp", nwp.MAX_PACKAGE_BYTES)
    original = nwp.decode_package(selected_raw, allow_dev=False)
    with tempfile.TemporaryDirectory(prefix="exact-fhd-donors-") as name, SolidSurfaceReplay(archive=archive) as replay:
        scratch = Path(name)
        expected, slot, _ = fhd_roles(target, out, scratch)
        need(receipt["slot"] == slot, "FHD donor did not target the repeated selected slot")
        for ordinal, (key, shader) in enumerate(expected.items()):
            peer = out / key
            donor = bounded_file(peer / "source-donor.dxil")
            _layout(donor)
            private = peer / profile["name"]
            raw = bounded_file(private / "film.nwp", nwp.MAX_PACKAGE_BYTES)
            amended = nwp.decode_package(raw, allow_dev=False)
            changes = list(original.shaders)
            changes[slot - 1] = replace(changes[slot - 1], blob=donor)
            program = receipt["donors"][key]
            checked = replay.verify(hlsl=shader.hlsl, slot=ordinal, actual_dxil=donor, entry_point="CSMain")
            need(checked["canonical_ir_sha256"] == program["canonical_ir_sha256"]
                 and checked["windows_dxil_sha256"] == program["windows_dxil_sha256"],
                 "FHD negative does not contain its independently replayed donor program")
            need(nwp.encode_package(amended) == nwp.encode_package(replace(original, shaders=changes))
                 and program["slot"] == slot and program["hlsl_sha256"] == shader.hlsl_sha256
                 and program["windows_dxil_sha256"] == digest(donor) and donor != original.shaders[slot - 1].blob,
                 "FHD donor replacement differs from its exact authored role")
            for file, field in (("film.nwp", "package_sha256"), ("nodewerk-player.exe", "executable_sha256")):
                need(native.digest(private / file) == program[field], "wrong sealed FHD donor bytes")
            # The actual production receiving function authenticates the complete
            # source, structured NWP, PE and report before rejecting the shader.
            receiving = scratch / key
            shutil.copytree(out / "source", receiving / "source")
            shutil.copytree(private, receiving / profile["name"])
            distribution.verify_sources(ROOT, target, receiving)
            try:
                distribution.verify_film(target, receiving, profile, receipt["shipping_row"], archive=archive)
            except ValueError as error:
                need("sealed primary differs from independently compiled program" in str(error),
                     "FHD donor failed before the actual source-selected program comparison")
            else:
                raise ValueError("actual FHD receiving path admitted the " + key + " donor")
    return {"verified": verified, "rejected_donors": sorted(expected), "slot": slot}


def verify_focused(out, focused_receipt, expected, *, archive=None):
    context = focused.receive(out, focused_receipt, ROLE, SELECTOR, expected)
    receipt = focused.read(out / "receipt.json")
    need({p.name for p in out.iterdir()} == {"reader", "eligibility", "pair", "fhd", "receipt.json", payload.FILE}
         and receipt["identity"] == context and receipt["status"] == "passed" and receipt["budget_seconds"] == FOCUSED_SECONDS
         and checked_duration(receipt["elapsed_before_seal_seconds"], FOCUSED_SECONDS, positive=True)
         and checked_duration(receipt["fhd_seconds"], FHD_SECONDS, positive=True), "foreign or failed focused proof")
    bound, _ = focused.verify_setup(out / "reader", context, extra_inputs=EXTRA_INPUTS)
    verify_eligibility(out / "eligibility", context, bound)
    pair = verify_pair(out / "pair", context, bound, archive=archive)
    fhd = verify_fhd(out / "fhd", context, bound["tools"], archive=archive)
    return {"identity": context, "pair": pair, "fhd": fhd}


def verify_fhd_setup(directory, context):
    need({p.name for p in directory.iterdir()} == FHD_SETUP_FILES, "unexpected offline helper evidence inventory")
    bound, toolchain = (focused.read(directory / file) for file in ("setup.json", "toolchain.json"))
    need(set(bound) == {"identity", "tools", "tool_paths", "slots", "setup_seconds", "setup_seconds_limit", "sha256"}
         and bound["identity"] == context and bound["setup_seconds_limit"] == focused.SETUP_SECONDS
         and checked_duration(bound["setup_seconds"], focused.SETUP_SECONDS - focused.CLEANUP_SECONDS, positive=True)
         and type(bound["slots"]) is int and bound["slots"] > 0, "offline helper source, timing or layout differs")
    need(bound["sha256"] == {name: native.digest(directory / name) for name in FHD_SETUP_HASHES},
         "changed offline helper provenance")
    bootstrap = focused.read(directory / "bootstrap-provenance.json")
    need(bootstrap["schema_version"] == "1" and bootstrap["source_commit"] == context["source_sha"]
         and toolchain["bootstrap_sha256"] == bound["sha256"]["bootstrap-provenance.json"],
         "offline bootstrap belongs to another checkout")
    sources = focused.read(directory / "source-files.json")
    need(set(sources) == set(focused.tracked_inputs(FHD_INPUTS))
         and focused.read(directory / reader_proof.OBJECTS) == reader_proof.source_objects(sources),
         "offline source Git scope differs")
    active = focused.recorded_tools(bound, toolchain, reader_required=False)
    need(bound["tool_paths"] == fhd_tool_bindings(directory, toolchain, active["nw02"]["path"]),
         "offline helper tool path bindings differ from observed CMake metadata or pinned tools")
    return active


def verify_offline_fhd(out, focused_receipt, expected, *, archive=None):
    context = focused.receive(out, focused_receipt, FHD_ROLE, FHD_SELECTOR, expected)
    run = focused.read(focused_receipt)
    need(run["requested"] == run["collected"] == [FHD_SELECTOR] and context["pr_number"] == 224,
         "offline receipt did not select the single NW-45 FHD test")
    receipt = focused.read(out / "receipt.json")
    need({p.name for p in out.iterdir()} == {"setup", "fhd", "receipt.json", payload.FILE}
         and set(receipt) == {"role", "identity", "status", "budget_seconds", "fhd_seconds", "elapsed_before_seal_seconds"}
         and receipt["role"] == FHD_ROLE and receipt["identity"] == context and receipt["status"] == "passed"
         and receipt["budget_seconds"] == FOCUSED_SECONDS
         and checked_duration(receipt["elapsed_before_seal_seconds"], FOCUSED_SECONDS, positive=True)
         and checked_duration(receipt["fhd_seconds"], FHD_SECONDS, positive=True), "foreign or failed offline FHD proof")
    tools = verify_fhd_setup(out / "setup", context)
    return {"role": FHD_ROLE, "identity": context, "fhd": verify_fhd(out / "fhd", context, tools, archive=archive)}


def main(argv=None):
    args = sys.argv[1:] if argv is None else argv
    if len(args) == 2 and args[0] == "prepare":
        prepare_pair(Path(args[1]))
        return
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("evidence", type=Path)
    parser.add_argument("focused_receipt", type=Path)
    parser.add_argument("--run", required=True)
    parser.add_argument("--attempt", required=True)
    parser.add_argument("--repository", required=True)
    parser.add_argument("--base", required=True)
    parser.add_argument("--archive", type=Path)
    parser.add_argument("--offline-fhd", action="store_true", help="receive the offline FHD and donor role")
    options = parser.parse_args(args)
    expected = {"run_id": options.run, "run_attempt": options.attempt, "repository": options.repository,
                "base_sha": options.base, "pr_number": 224}
    verify = verify_offline_fhd if options.offline_fhd else verify_focused
    print(json.dumps(verify(options.evidence, options.focused_receipt, expected, archive=options.archive),
                     indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
