"""Bounded neutral caster execution and independent immutable-artifact replay.

Two ordinary packages, one frame per package, one already observed reader.
Source preparation/compilation/replay gets 100 seconds; the two sessions and
their shared cleanup get 120; final evidence sealing gets 20. No retries.
"""
from __future__ import annotations

import argparse
from dataclasses import fields, replace
import json
import math
import os
from pathlib import Path, PureWindowsPath
import shutil
import subprocess
import sys
import tempfile
import time

import point_shadow_reference as ref
from point_shadow_reference import digest, encoded, need
import bunt_raster_native as native
import common_reader_transfer as reader_proof
import debris_retained_geometry as process_budget
import nwp_package as nwp
import nw03_compiler as compiler
import product_plan as pp
import payload
import rebind_package
from retained_geometry_native import binding as retained_binding, bounded_file, SPATIAL_FILES
from production_distribution import object_json
from nw13_physical_film import json_record_array

ROLE = "neutral-point-shadow-casters.v1"
SOURCE_SECONDS, NATIVE_SECONDS, EVIDENCE_SECONDS = 100, 120, 20
COMMAND_SECONDS = SOURCE_SECONDS + NATIVE_SECONDS + EVIDENCE_SECONDS
ARMS = ("stock", "selected")
ARM_FILES = {"source.nwgraph", "scene.nwp", "build.json", "programs.json",
             "frame.rgba32f", "stats.json", "events.json"}
DXC_COMPONENTS = ("dxc", "dxcompiler.dll", "dxil.dll")


def read_records(path):
    return json_record_array(bounded_file(path))


def binding(spatial, receipt, tools, expected):
    result = retained_binding(spatial, receipt, tools, expected)
    executable = PureWindowsPath(result["tools"]["dxc"]["path"])
    for name in DXC_COMPONENTS[1:]:
        member = tools["files"][name]
        need(set(member) == {"path", "sha256"}
             and PureWindowsPath(member["path"]) == executable.with_name(name)
             and isinstance(member["sha256"], str) and len(member["sha256"]) == 64
             and all(c in "0123456789abcdef" for c in member["sha256"]),
             "DXC library is outside the observed compiler distribution")
        result["tools"][name] = dict(member)
    return result


def identity(plan):
    need(plan.get("point_shadow_pair") is True and plan.get("hosted_render_policy") == "bounded-v1",
         "current source plan does not require the neutral caster pair")
    return reader_proof.spatial_identity(plan)


def same_structure(before, after):
    """The selected object remains in all ordinary resource/schedule state."""
    for field in fields(before):
        if field.name in {"shaders", "capability"}:
            continue
        need(getattr(before, field.name) == getattr(after, field.name),
             "caster pair changed non-program package field " + field.name)
    # Both fingerprints bind the source/program and legitimately change. The
    # package decoder checks each fingerprint; compare the actual capabilities.
    need(replace(before.capability, compiler_fingerprint="", profile_fingerprint="") ==
         replace(after.capability, compiler_fingerprint="", profile_fingerprint=""),
         "caster pair changed capability requirements")
    need(len(before.shaders) == len(after.shaders) == 3, "caster pair has extra or missing roles")
    for old, new in zip(before.shaders, after.shaders, strict=True):
        need(replace(old, blob=b"") == replace(new, blob=b""), "caster pair changed shader descriptor")
        need((old.blob != new.blob) == (new.entry_point == "CSMain"),
             "caster pair changed a helper or did not change its primary")


def admitted(raw, source):
    model = nwp.decode_package(raw, allow_dev=False)
    roles = ref.roles(source)
    need(model.flags == 1 and not model.stateful and model.audio_song is None
         and model.capability.profile_id == nwp.COMMON_PROFILE_ID
         and not model.capability.optional_profile_id
         and model.capability.toolchain_dxc_version == "1.8.2407.7"
         and model.capability.toolchain_identity == "dxc:1.8.2407.7"
         and len(model.shaders) == 3, "nonordinary or foreign-toolchain neutral package")
    for i, (actual, expected) in enumerate(zip(model.shaders, roles, strict=True), 1):
        need((actual.shader_id, actual.entry_point, actual.target, actual.family,
              actual.thread_group_x, actual.thread_group_y, actual.thread_group_z) ==
             (i, expected.entry_point, expected.target, expected.family, *expected.thread_group),
             "neutral shader descriptor differs from the original source")
    return model, roles


def source_identity(report, source, model):
    """Ordinary film reports have a different identity schema from raster."""
    graph, tools = report["source_graph"], report["toolchain"]
    need(graph["sha256"] == digest(source) and tools["semantic_digest_test_identity"] is False
         and tools["pinned"] is True and tools["test_payload"] is False
         and tools["identity"] == model.capability.toolchain_identity
         and tools["dxc_version"] == model.capability.toolchain_dxc_version
         and tools["optimization"] == "O2" and tools["runtime_dxc_dependency"] is False
         and tools["runtime_slang_dependency"] is False
         and report["compiler"]["fingerprint"] == model.capability.compiler_fingerprint
         and report["profile"]["profile_fingerprint"] == model.capability.profile_fingerprint,
         "ordinary source report differs from the native package identity")
    return graph["semantic_digest"]


def prepare(request_path):
    """Private bounded child; actual standard compiler with the existing helper."""
    from start004_projection_native import compile_windows_source, dumped_role, require_role_bytes

    request = object_json(request_path.read_bytes())
    out = request_path.parent
    tools = request["binding"]["tools"]
    process_budget.verify_tools(tools)
    dxc, helper = (Path(tools[name]["path"]) for name in ("dxc", "nw02"))
    deadline = process_budget.Deadline(request["deadline"], "point-shadow source/compile/replay")
    native._command_deadline = deadline.expires
    oracle = deadline.call("freeze independent controls before any native frame", ref.reference)
    (out / "oracle.json").write_bytes(encoded(oracle))
    cache, models = {}, []
    with compiler._verified_nw02_executable(helper, helper.parent, expected_hash=tools["nw02"]["sha256"]):
        for arm, source in ref.sources().items():
            folder = out / arm
            deadline.call("create source arm", folder.mkdir)
            (folder / "source.nwgraph").write_bytes(source)
            report = deadline.call("ordinary source package compile", compiler.compile_package,
                folder / "source.nwgraph", folder / "scene.nwp", report_path=folder / "build.json",
                dxc_executable=str(dxc), cache_dir=out / "shader-cache", optimization="O2")
            raw = deadline.read(folder / "scene.nwp")
            model, shaders = admitted(raw, source)
            source_identity(report, source, model)
            models.append(model)
            rows = []
            for slot, (shader, actual) in enumerate(zip(shaders, model.shaders, strict=True), 1):
                key = (shader.hlsl_sha256, shader.entry_point, shader.target, shader.family,
                       shader.thread_group, tuple(tools[k]["sha256"] for k in DXC_COMPONENTS),
                       "-HV 2021 -O2 -Qstrip_reflect -Qstrip_debug")
                if key not in cache:
                    location = out / ("expected-" + str(len(cache)))
                    expected = deadline.call("compile independent expected role", compile_windows_source,
                        shader, "expected", location, dxc, run=native.command)
                    cache[key] = (location, expected, digest(expected))
                location, expected, expected_sha = cache[key]
                need(digest(deadline.read(location / "expected.dxil")) == expected_sha,
                     "independent expected program changed")
                deadline.call("compare this actual slot", require_role_bytes, expected, actual.blob)
                dump = folder / ("actual-" + str(slot))
                dump.mkdir()
                ir = deadline.call("type-check this actual slot", dumped_role, shader, actual.blob,
                                   dump, dxc, run=native.command)
                rows.append(dict(slot=slot, entry=shader.entry_point, hlsl_sha256=shader.hlsl_sha256,
                                 windows_dxil_sha256=digest(actual.blob), canonical_ir_sha256=digest(ir)))
            (folder / "programs.json").write_bytes(encoded(rows))
    deadline.call("compare unchanged paired resources/schedules", same_structure, *models)
    process_budget.verify_tools(tools, deadline)
    need(len(cache) == 4, "neutral expected compile inventory changed")
    (out / "prepared.json").write_bytes(encoded(dict(distinct_expected_compiles=len(cache),
        actual_comparisons=6, ordinary_packages=2, oracle_sha256=digest((out / "oracle.json").read_bytes()))))
    deadline.remaining("finish source phase")


def seal_payload(bundle, plan, deadline):
    """The complete immutable inventory belongs inside the evidence budget."""
    record = deadline.call("hash closed point-shadow payload", payload.bind, bundle, plan, ROLE)
    process_budget.seal(bundle / payload.FILE, record, deadline)
    return pp.digest(record)


def copy_evidence(out, spatial, receipt, deadline, plan):
    bundle = out / "evidence"
    bundle.mkdir()
    (bundle / "oracle.json").write_bytes((out / "run/oracle.json").read_bytes())
    provenance = bundle / "spatial"
    provenance.mkdir()
    for name in SPATIAL_FILES:
        if name != reader_proof.OBJECTS:
            shutil.copyfile(spatial / name, provenance / name)
    (provenance / reader_proof.OBJECTS).write_bytes(encoded(reader_proof.source_objects(
        object_json((provenance / "source-files.json").read_bytes()))))
    for arm in ARMS:
        source, destination = out / "run" / arm, bundle / arm
        destination.mkdir()
        for name in ("source.nwgraph", "scene.nwp", "build.json", "programs.json"):
            shutil.copyfile(source / name, destination / name)
        for name, old in (("frame.rgba32f", "tick_0.rgba32f"), ("stats.json", "stats.json"),
                          ("events.json", "events.json")):
            shutil.copyfile(source / "capture" / old, destination / name)
        deadline.remaining("copy closed evidence")
    receipt["elapsed_before_seal_seconds"] = time.monotonic() - receipt.pop("_started")
    receipt["status"] = "pass"
    process_budget.seal(bundle / "observation.json", receipt, deadline)
    return seal_payload(bundle, plan, deadline)


def build(out, spatial, dxc, plan):
    started = time.monotonic()
    expected = identity(plan)
    need(sys.platform == "win32", "actual Windows D3D12 execution required")
    need(out.resolve() == out and not out.exists(), "fresh ordinary evidence output required")
    reader = spatial.parent / (spatial.name + "-reader-build") / reader_proof.READER
    spatial_receipt, toolchain = reader_proof.validate_observed_reader(spatial, reader, expected)
    bound = binding(spatial, spatial_receipt, toolchain, expected)
    need(Path(bound["tools"]["reader"]["path"]).resolve() == reader
         and Path(bound["tools"]["dxc"]["path"]).resolve() == dxc.resolve(),
         "native tools differ from the successful observed reader")
    process_budget.verify_tools(bound["tools"])
    out.mkdir(parents=True)
    work = out / "run"
    work.mkdir()
    total = process_budget.Deadline(started + COMMAND_SECONDS, "point-shadow full witness")
    source_deadline = process_budget.Deadline(started + SOURCE_SECONDS, "point-shadow source phase")
    receipt = dict(format="nodewerk.point-shadow-native", version=1, role=ROLE, status="fail", **expected,
                   binding=bound, limits=dict(source=SOURCE_SECONDS, native=NATIVE_SECONDS, evidence=EVIDENCE_SECONDS),
                   adapter=spatial_receipt["adapter"],
                   frames_submitted=0, frames_captured=0, frames_checked=0, sessions=[], _started=started)
    process = None
    print("START neutral point-shadow source/compile/replay (100 s)", flush=True)
    try:
        request = work / "request.json"
        request.write_bytes(encoded(dict(binding=bound, deadline=source_deadline.expires)))
        with (work / "compile.log").open("w") as log:
            try:
                process = subprocess.Popen([sys.executable, str(Path(__file__).resolve()), "prepare", str(request)],
                                           cwd=ref.ROOT, stdout=log, stderr=subprocess.STDOUT)
                need(process.wait(timeout=source_deadline.remaining("compile source pair")) == 0,
                     "ordinary compilation or source replay failed; see compile.log")
                source_deadline.remaining("finish source pair")
            finally:
                process_budget.cleanup_process(process, total, receipt, tree=True)
        receipt["source_seconds"] = time.monotonic() - started
        receipt["prepared"] = object_json(bounded_file(work / "prepared.json"))
        oracle = object_json(bounded_file(work / "oracle.json"))
        native_started = time.monotonic()
        # Reserve one shared 20-second cleanup inside the 120-second native
        # phase. Both calls see the same work expiry, never fresh per-arm time.
        native_end = min(native_started + NATIVE_SECONDS, total.expires - EVIDENCE_SECONDS)
        native._command_deadline = native_end - native.CLEANUP_SECONDS
        receipt["anchors"] = {}
        print("END neutral point-shadow source; START two serial native frames (120 s including cleanup)", flush=True)
        for arm in ARMS:
            process_budget.verify_tools(bound["tools"])
            def on_frame(tick, path):
                need(tick == ref.TICK, "unapproved neutral capture tick")
                session = receipt["sessions"][-1]
                process_budget.adapter_identity(session["events"][0], session["package_sha256"], "ready")
                receipt["anchors"][arm] = ref.compare(path.read_bytes(), arm, oracle)
                receipt["frames_checked"] += 1
            native.capture_session(reader, work / arm / "scene.nwp", (ref.TICK,), work / arm / "capture",
                receipt, native._command_deadline, validation=True, extent=ref.EXTENT, frame_budget=2,
                on_frame=on_frame, warp_only=True, linear_rgb=True)
            need(time.monotonic() <= native_end, "native phase exceeded shared cleanup budget")
        receipt["native_seconds"] = time.monotonic() - native_started
        need(receipt["frames_submitted"] == receipt["frames_captured"] == receipt["frames_checked"] == 2
             and len(receipt["sessions"]) == 2, "incomplete neutral point-shadow frame inventory")
        process_budget.verify_tools(bound["tools"])
        evidence = process_budget.Deadline(min(time.monotonic() + EVIDENCE_SECONDS, total.expires),
                                          "point-shadow evidence")
        native._command_deadline = evidence.expires
        payload_digest = copy_evidence(out, spatial, receipt, evidence, plan)
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as output:
            print("digest=" + payload_digest, file=output)
        evidence.remaining("publish complete payload digest")
        print("END neutral point-shadow: two retired sessions and 98,304 checked RGBA32F bytes", flush=True)
    except Exception as exc:
        receipt.update(status="fail", failure=str(exc), elapsed_seconds=time.monotonic() - started)
        receipt.pop("_started", None)
        process_budget.save_failure(work / "observation.json", receipt)
        raise


def checked_duration(value, maximum, *, positive=False):
    return type(value) in (int, float) and math.isfinite(value) and (value > 0 if positive else value >= 0) and value <= maximum


def verify(bundle, plan, *, archive=None):
    from solid_surface_shader_verify import SolidSurfaceReplay

    expected = identity(plan)
    need({p.name for p in bundle.iterdir()} == {"observation.json", "oracle.json", "spatial", *ARMS, "ci-payload.json"},
         "unexpected neutral evidence inventory")
    spatial = bundle / "spatial"
    need({p.name for p in spatial.iterdir()} == set(SPATIAL_FILES), "unexpected spatial provenance inventory")
    observation, toolchain = reader_proof.validate_spatial_provenance(spatial, expected, verify_sources=False)
    need(object_json(bounded_file(spatial / reader_proof.OBJECTS)) ==
         reader_proof.source_objects(object_json(bounded_file(spatial / "source-files.json"))),
         "observed native reader source objects differ")
    bound = binding(spatial, observation, toolchain, expected)
    receipt = object_json(bounded_file(bundle / "observation.json"))
    need(all(receipt.get(k) == v for k, v in expected.items()) and receipt["binding"] == bound
         and receipt["role"] == ROLE and receipt["status"] == "pass"
         and receipt["limits"] == dict(source=SOURCE_SECONDS, native=NATIVE_SECONDS, evidence=EVIDENCE_SECONDS)
         and checked_duration(receipt["source_seconds"], SOURCE_SECONDS)
         and checked_duration(receipt["native_seconds"], NATIVE_SECONDS)
         and checked_duration(receipt["elapsed_before_seal_seconds"], COMMAND_SECONDS, positive=True)
         and receipt["source_seconds"] + receipt["native_seconds"] <= receipt["elapsed_before_seal_seconds"]
         and receipt["elapsed_before_seal_seconds"] - receipt["source_seconds"] - receipt["native_seconds"] <= EVIDENCE_SECONDS
         and receipt["frames_submitted"] == receipt["frames_captured"] == receipt["frames_checked"] == 2
         and len(receipt["sessions"]) == 2, "incomplete, failed or foreign neutral observation")
    oracle = ref.reference()
    need(bounded_file(bundle / "oracle.json") == encoded(oracle), "neutral oracle differs from original source")
    need(receipt["prepared"] == dict(distinct_expected_compiles=4, actual_comparisons=6, ordinary_packages=2,
                                     oracle_sha256=digest(encoded(oracle))), "neutral compilation accounting differs")
    cache, models, adapters = {}, [], []
    with tempfile.TemporaryDirectory(prefix="point-shadow-receiver-") as temporary, SolidSurfaceReplay(archive=archive) as replay:
        for arm, session in zip(ARMS, receipt["sessions"], strict=True):
            folder = bundle / arm
            need({p.name for p in folder.iterdir()} == ARM_FILES, "unexpected neutral arm evidence inventory")
            source = bounded_file(folder / "source.nwgraph")
            need(source == ref.sources()[arm], "neutral arm source differs from the frozen source")
            raw = bounded_file(folder / "scene.nwp")
            model, shaders = admitted(raw, source)
            models.append(model)
            identity_result = rebind_package.rebind(folder / "source.nwgraph", raw,
                                                    Path(temporary) / (arm + ".nwp"), return_report=True)
            report = object_json(bounded_file(folder / "build.json"))
            need(source_identity(identity_result, source, model) == source_identity(report, source, model),
                 "neutral source did not have independently reconstructed native identity")
            programs = []
            for slot, (shader, actual) in enumerate(zip(shaders, model.shaders, strict=True), 1):
                key = (shader.hlsl_sha256, shader.entry_point, shader.target, shader.family, shader.thread_group)
                ordinal = cache.setdefault(key, len(cache))
                matched = replay.verify(hlsl=shader.hlsl, slot=ordinal, actual_dxil=actual.blob,
                                        entry_point=shader.entry_point)
                programs.append(dict(slot=slot, entry=shader.entry_point, hlsl_sha256=shader.hlsl_sha256,
                                     **{k: matched[k] for k in ("windows_dxil_sha256", "canonical_ir_sha256")}))
            need(encoded(read_records(folder / "programs.json")) == encoded(programs),
                 "producer program records differ from the independent expected/actual replay")
            events = read_records(folder / "events.json")
            need(len(events) == 3 and encoded(session["events"]) == encoded(events) and session["return_code"] == 0
                 and session["d3d12_debug_layer_requested"] is True and session["package_sha256"] == digest(raw),
                 "native session did not execute the authenticated ordinary package")
            adapter = process_budget.adapter_identity(events[0], digest(raw), "ready")
            adapters.append(adapter)
            native.check_rendered(events[1], ref.TICK)
            need(events[2] == {"event": "shutdown", "ok": True, "fence_retired": True, "session_renders": 1},
                 "native session did not retire its final fence")
            pixels = bounded_file(folder / "frame.rgba32f")
            measured = ref.compare(pixels, arm, oracle)
            need(receipt["anchors"][arm] == measured and len(session["captures"]) == 1,
                 "native frame comparisons differ from independent frozen anchors")
            capture, = session["captures"]
            need(capture["tick"] == ref.TICK and capture["sha256"] == measured["sha256"]
                 and capture["bytes"] == ref.FRAME_BYTES, "native capture identity differs")
            stats_raw = bounded_file(folder / "stats.json")
            stats = object_json(stats_raw)
            need(session["stats_sha256"] == digest(stats_raw)
                 and process_budget.adapter_identity(stats, digest(raw), None) == adapter
                 and stats["fence_retired"] is True and stats["session_renders"] == stats["frames_rendered"] == 1
                 and (stats["width"], stats["height"]) == ref.EXTENT
                 and stats["post_initialization_allocation_violation"] is False,
                 "native statistics do not prove retirement on the same queried WARP adapter")
        metrics = replay.metrics()
    same_structure(*models)
    need(adapters[0] == adapters[1] == receipt["adapter"] == observation["adapter"]
         and metrics["distinct_compiles"] == 4
         and metrics["matched_slots"] == 6, "neutral native adapter or replay accounting differs")
    print("Verified source-selected caster pair: two WARP frames, unchanged primary visibility, six actual programs.", flush=True)
    return metrics


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("prepare", "build", "verify"))
    parser.add_argument("directory", type=Path)
    parser.add_argument("--spatial", type=Path)
    parser.add_argument("--dxc", type=Path)
    parser.add_argument("--archive", type=Path, help="Pinned Linux DXC archive for independent verify only")
    args = parser.parse_args()
    if args.archive is not None and args.mode != "verify":
        parser.error("--archive is only available for verify")
    if args.mode == "prepare":
        prepare(args.directory)
        return
    plan = json.loads(os.environ["PLAN"])
    pp.check(plan)
    if args.mode == "build":
        if args.spatial is None or args.dxc is None:
            parser.error("build requires --spatial and --dxc")
        build(args.directory.absolute(), args.spatial.resolve(), args.dxc.resolve(), plan)
    else:
        verify(args.directory, plan, archive=args.archive)


if __name__ == "__main__":
    main()
