"""Finite NW42 sampled INIT extension to the existing retained Debris caller.

The immutable R2 controls are independent CPU references, not native evidence.
Only the existing authenticated Windows reader supplies native observations.
"""
from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
import struct
import time

import nw03_compiler as compiler
import nw05_optimizer as optimizer
import nw06_retained as retained
import nwp_package as nwp
import nwp_retained
import bunt_film_native as session
import bunt_raster_native as host
import debris_retained_native as images
from nw13_physical_film import json_object
from theta_raster_witness import eligible_reader

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = "fixtures/nw06/retained-sampled"
CONTROL = "sampled-controls.json"
CONTROL_SHA256 = "966f8c5c74935e2bdd45785551bff3caefd547015229cb06e61ff8a34ee46fd7"
SOURCES = {"neutral": "proposed-neutral.nwgraph", "source": "proposed-source.nwgraph",
           "edited": "proposed-source-edited.nwgraph"}
TICKS = {"neutral": (0, 1), "source": (0,), "edited": (0,)}
CAPTURES = tuple((role, tick) for role, ticks in TICKS.items() for tick in ticks)
EXTENT = (512, 512)
FRAME_COUNT, RAW_BYTES, NATIVE_SECONDS = 4, 16777216, 240
SETUP_SECONDS, STARTUP_SECONDS, FRAME_SECONDS, SHUTDOWN_SECONDS = 20, 30, 10, 10
CLEANUP_SECONDS, GRACEFUL_QUIT_SECONDS = 15, 5
UNORM8 = {struct.unpack("<f", struct.pack("<f", i / 255))[0]: i for i in range(256)}


def need(condition, reason):
    if not condition:
        raise ValueError("retained sampled INIT: " + reason)


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def controls(root=ROOT):
    raw = (root / FIXTURES / CONTROL).read_bytes()
    need(len(raw) == 9352 and sha(raw) == CONTROL_SHA256, "frozen R2 controls differ")
    return json.loads(raw)


def source_programs(root=ROOT):
    """Reopen the frozen sources through the ordinary optimizer and lowering."""
    frozen = controls(root)
    result = {}
    for role, name in SOURCES.items():
        path = root / FIXTURES / name
        need(path.is_file() and not path.is_symlink()
             and sha(path.read_bytes()) == frozen["fixture_sha256"][name],
             "frozen source differs: " + role)
        document = compiler.load_graph(path)
        optimized = optimizer.optimize_graph(document)
        materialized = optimized.materialize_document(apply_accepted_fusions=False)
        leaf = retained.lower_program(materialized)
        scene = retained.read(materialized)
        need(scene.version == 4 and (scene.width, scene.height) == EXTENT,
             "source renderer or observation extent differs")
        expected = (62, 21, 106, 32732372) if role == "neutral" else (61, 21, 103, 32741728)
        need((len(leaf.resources), len(leaf.roots), len(leaf.shaders), sum(r.size_bytes for r in leaf.resources)) == expected,
             "frozen source logical inventory differs")
        result[role] = (document, optimized, materialized, leaf)
    return result


def check_packages(models, programs):
    """Match every source-selected resource, root, instruction and shader role."""
    from raster_shader_verify import role_contract
    need(set(models) == set(programs) == set(SOURCES), "ordinary package inventory differs")
    inventory, shared = {}, {}
    for role, model in models.items():
        _, optimized, document, leaf = programs[role]
        need(model.flags == 1 and model.capability is not None, "ordinary release package required")
        need(len(model.shaders) == len(leaf.shaders), "source shader count differs")
        rows, checked = [], []
        for actual, expected in zip(model.shaders, leaf.shaders, strict=True):
            source = expected.generated
            need(actual == nwp.ShaderRecord(expected.shader_id, source.entry_point, source.target, actual.blob,
                 expected.root_signature_id, source.family, *source.thread_group), "compiled role metadata differs")
            role_contract(source.entry_point, source.target, source.thread_group, source.family)
            key = (source.hlsl_sha256, source.entry_point, source.target)
            need(key not in shared or actual.blob == shared[key], "identical source role has different compiled bytes")
            shared[key] = actual.blob
            rows.append(dict(shader_id=expected.shader_id, entry_point=source.entry_point,
                target=source.target, family=source.family, hlsl_sha256=source.hlsl_sha256,
                blob=actual.blob, measured_dxc_version=model.capability.toolchain_dxc_version))
            checked.append(dict(shader_id=actual.shader_id, root_id=actual.root_signature_id,
                entry=source.entry_point, target=source.target, family=source.family,
                hlsl_sha256=source.hlsl_sha256, dxil_sha256=sha(actual.blob)))
        expected = retained.build_package(document, rows, EXTENT,
            semantic_digest=optimized.ir_sha256(), allow_test_payloads=False)
        need(model == expected, "ordinary package differs from independently reconstructed source program")
        banks = nwp_retained.parse_ownership(model).banks
        need(len(banks) == 1 and banks[0].version == 4, "sampled package has foreign retained ownership")
        inventory[role] = checked
    return inventory


def verify_windows_roles(models, programs, folder, dxc):
    """Use the existing pinned Windows replay, once per identical source role."""
    from start004_projection_native import windows_role
    folder.mkdir()
    verified, inventory = {}, {}
    for role, model in models.items():
        rows = []
        for actual, expected in zip(model.shaders, programs[role][3].shaders, strict=True):
            source = expected.generated
            key = (source.hlsl_sha256, source.entry_point, source.target, source.family, source.thread_group)
            if key not in verified:
                result = windows_role(source, actual.blob, "raster-" + str(expected.shader_id),
                    folder / (role + "-" + str(expected.shader_id)), dxc)
                verified[key] = actual.blob, result
            blob, result = verified[key]
            need(actual.blob == blob, "compiled source replay differs across ordinary packages")
            rows.append(dict(shader_id=actual.shader_id, **result))
        inventory[role] = rows
    return inventory


def _channel(value):
    need(math.isfinite(value), "nonfinite capture channel")
    need(0 <= value <= 1, "out-of-range capture channel")
    result = UNORM8.get(value)
    if result is None:
        result = round(value * 255)
        need(abs(value - result / 255) <= 2 ** -23, "capture is not UNORM8")
    return result


def _roi(rgba, row, tolerance, label):
    left, top, right, bottom = row["xyxy"]
    wanted = row["rgba8"]
    maximum = 0
    for y in range(top, bottom):
        for x in range(left, right):
            at = 4 * (y * EXTENT[0] + x)
            delta = max(abs(rgba[at + c] - wanted[c]) for c in range(3))
            maximum = max(maximum, delta)
            need(delta <= tolerance and rgba[at + 3] == wanted[3], label + " colour ROI differs")
    return dict(xyxy=row["xyxy"], rgba8=wanted, maximum_rgb8_delta=maximum, tolerance_rgb8=tolerance)


def measure(raw, role, tick, frozen=None):
    frozen = controls() if frozen is None else frozen
    need((role, tick) in CAPTURES and len(raw) == 512 * 512 * 16, "capture role or extent differs")
    rgba = bytearray()
    for values in struct.iter_unpack("<4f", raw):
        pixel = tuple(_channel(value) for value in values)
        need(pixel[3] == 255, "whole-frame alpha differs")
        rgba.extend(pixel)
    measured = dict(bytes=len(raw), sha256=sha(raw), role=role, tick=tick, finite_unorm8=True, alpha8=255)
    if role == "neutral":
        measured["rois"] = [_roi(rgba, row, frozen["neutral_tolerance_rgb8"], "neutral")
                            for row in frozen["neutral_rois"]]
    else:
        measured["points"] = [_roi(rgba, {"xyxy": [*row["xy"], row["xy"][0] + 1, row["xy"][1] + 1],
            "rgba8": row["rgba8"]}, frozen["source_tolerance_rgb8"], role)
            for row in frozen[role + "_points"]]
        row = frozen["unchanged_underlay_roi"]
        measured["underlay"] = _roi(rgba, row, row["tolerance_rgb8"], "underlay")
    return bytes(rgba), measured


def check_frame(role, tick, path, state):
    records = state.setdefault("records", {})
    need(len(records) < FRAME_COUNT and (role, tick) == CAPTURES[len(records)], "capture order or count differs")
    need(path.is_file() and not path.is_symlink(), "missing ordinary raw capture")
    need(path.stat().st_size == 512 * 512 * 16, "capture extent differs")
    frozen = controls()
    raw = path.read_bytes()
    rgba, measured = measure(raw, role, tick, frozen)
    if (role, tick) == ("neutral", 1):
        first = records["neutral", 0]
        baseline = first["path"].read_bytes()
        need(sha(baseline) == first["measurement"]["sha256"], "first neutral capture changed")
        need(raw == baseline, "neutral repeated bytes differ")
        measured["neutral_repeat_bytes_compared"] = len(raw)
    if role == "edited":
        first = records["source", 0]
        baseline = first["path"].read_bytes()
        need(sha(baseline) == first["measurement"]["sha256"], "first source capture changed")
        before, _ = measure(baseline, "source", 0, frozen)
        changed, maximum = 0, 0
        rule = frozen["source_edit_difference"]
        for at in range(0, len(rgba), 4):
            delta = max(abs(rgba[at + c] - before[at + c]) for c in range(3))
            changed += delta > rule["channel_delta_strictly_greater_than"]
            maximum = max(maximum, delta)
        need(changed >= rule["minimum_changed_pixels"] and maximum >= rule["maximum_channel_delta_at_least"],
             "source edit image difference is insufficient")
        measured["source_edit_difference"] = dict(changed_pixels=changed, maximum_channel_delta=maximum)
    png = path.with_suffix(".png")
    with png.open("xb") as stream:
        stream.write(images.png(rgba, *EXTENT))
    measured.update(raw=path.name, png=png.name, png_sha256=host.digest(png))
    records[role, tick] = dict(path=path, measurement=measured)
    return measured


def new_receipt():
    return dict(status="stopped", phase="preparation", sessions=[], frames_submitted=0, frames_captured=0,
        capture_budget=FRAME_COUNT, session_budget=3, raw_byte_budget=RAW_BYTES,
        scope="R2 ordinary sampled INIT at 512 square; fresh source/edit sessions",
        controls_sha256=CONTROL_SHA256, full_product_native_observation=False, physical_performance_or_fidelity=False)


def prepare(args, parent, owner):
    receipt = parent.setdefault("sampled_init", new_receipt())
    started = time.monotonic()
    folder = args.out / "sampled-init"
    folder.mkdir()
    try:
        programs = source_programs()
        packages, models = {}, {}
        receipt["packages"] = {}
        for role, name in SOURCES.items():
            source = ROOT / FIXTURES / name
            package, report = folder / (role + ".nwp"), folder / (role + "-compile.json")
            before = time.monotonic()
            compiled = compiler.compile_package(source, package, report_path=report, dxc_executable=str(args.dxc))
            need(compiled["source_graph"]["semantic_digest_test_identity"] is False,
                 "ordinary source requires the native canonical identity")
            models[role] = nwp.decode_package(package.read_bytes(), allow_dev=False)
            packages[role] = package
            receipt["packages"][role] = dict(source=str(source.relative_to(ROOT)), source_sha256=host.digest(source),
                path=str(package), bytes=package.stat().st_size, sha256=host.digest(package),
                report=str(report), report_sha256=host.digest(report), compile_seconds=time.monotonic() - before)
        receipt["compiled_roles"] = check_packages(models, programs)
        receipt["source_replay"] = verify_windows_roles(models, programs, folder / "source-replay", args.dxc)
        identity = owner.checkout_identity(args.revision)
        need(identity == {key: parent[key] for key in ("revision", "tree", "fixtures")}
             and owner.workflow_identity(identity) == parent["workflow"], "preparation source or workflow changed")
        receipt.update(revision=parent["revision"], tree=parent["tree"], workflow=parent["workflow"],
                       reader_sha256=parent["reader"]["sha256"], dxc=parent["dxc"])
        receipt["phase"] = "prepared"
        return packages
    except Exception as exc:
        receipt["failure"] = dict(type=type(exc).__name__, message=str(exc))
        raise
    finally:
        receipt["preparation_elapsed_seconds"] = time.monotonic() - started


def authenticate(args, parent, packages, deadline, owner):
    receipt = parent["sampled_init"]
    identity = owner.checkout_identity(args.revision, deadline=deadline)
    need(identity == {key: parent[key] for key in ("revision", "tree", "fixtures")}
         and owner.workflow_identity(identity) == parent["workflow"], "source or workflow changed before observation")
    reader, _ = eligible_reader(args.reader_receipt, identity["revision"], identity["tree"], args.dxc)
    need(str(reader) == parent["reader"]["path"] and host.digest(reader) == receipt["reader_sha256"]
         and host.digest(args.dxc) == receipt["dxc"]["sha256"], "reader or pinned DXC changed")
    for name, expected in parent["provenance"].items():
        source = args.reader_receipt if name == "reader-build-receipt.json" else args.reader_receipt.parent / name
        need(host.digest(source) == host.digest(args.out / name) == expected, "reader provenance changed")
        owner._remaining(deadline)
    models = {}
    for role, package in packages.items():
        row = receipt["packages"][role]
        need(package.stat().st_size == row["bytes"] and host.digest(package) == row["sha256"]
             and host.digest(Path(row["report"])) == row["report_sha256"], "prepared package or report changed")
        models[role] = nwp.decode_package(package.read_bytes(), allow_dev=False)
        owner._remaining(deadline)
    need(check_packages(models, source_programs()) == receipt["compiled_roles"], "source/program roles changed")
    owner._remaining(deadline)
    return reader


def observe(args, parent, packages, owner):
    receipt = parent["sampled_init"]
    started = time.monotonic()
    deadline = started + NATIVE_SECONDS
    receipt["phase"] = "native input authentication"
    receipt["native"] = dict(budget_seconds=NATIVE_SECONDS, setup_limit_seconds=SETUP_SECONDS,
        startup_limit_seconds=STARTUP_SECONDS, frame_limit_seconds=FRAME_SECONDS,
        shutdown_limit_seconds=SHUTDOWN_SECONDS, cleanup_reserve_seconds=CLEANUP_SECONDS,
        graceful_quit_limit_seconds=GRACEFUL_QUIT_SECONDS, default_gpu_fence_wait_ms=5000)
    try:
        reader = authenticate(args, parent, packages, started + SETUP_SECONDS, owner)
        receipt["native"]["setup_seconds"] = time.monotonic() - started
        need(time.monotonic() < started + SETUP_SECONDS, "native setup deadline expired")
        state = {}
        for role, ticks in TICKS.items():
            receipt["phase"] = "native " + role
            folder = args.out / "sampled-init" / role
            def compared(tick, path, elapsed, stats, *, selected=role, sequence=ticks, target=folder):
                full = json_object((target / "stats.json").read_bytes())
                need(full.get("frames_rendered") == sequence.index(tick) + 1
                     and "offline_frame_wait_ms" not in full, "frame count or default-fence policy differs")
                result = check_frame(selected, tick, path, state)
                result["stats_sha256"] = host.digest(target / "stats.json")
                return result
            body = session._capture_session(reader, packages[role], ticks, folder, receipt, compared,
                frame_limit=FRAME_COUNT, deadline=deadline, extent=EXTENT, validation=True,
                startup_seconds=STARTUP_SECONDS, frame_seconds=FRAME_SECONDS, shutdown_seconds=SHUTDOWN_SECONDS,
                cleanup_seconds=CLEANUP_SECONDS, graceful_quit_seconds=GRACEFUL_QUIT_SECONDS)
            body.update(role=role, extent=list(EXTENT), validation_requested=True, default_gpu_fence_wait_ms=5000)
            need(time.monotonic() < deadline - CLEANUP_SECONDS, "native deadline expired before evidence cleanup")
        records = state.get("records", {})
        need(receipt["frames_submitted"] == receipt["frames_captured"] == len(records) == FRAME_COUNT
             and len(receipt["sessions"]) == 3, "capture or session inventory differs")
        need(sum(row["measurement"]["bytes"] for row in records.values()) == RAW_BYTES, "raw-byte inventory differs")
        for row in records.values():
            need(host.digest(row["path"]) == row["measurement"]["sha256"], "first capture changed after a later session")
        need(owner.checkout_identity(args.revision, deadline=deadline - CLEANUP_SECONDS) ==
             {key: parent[key] for key in ("revision", "tree", "fixtures")}, "source changed during observation")
        receipt["native"]["raw_capture_bytes"] = RAW_BYTES
        receipt.update(phase="complete", status="passed")
    finally:
        receipt["native"].update(elapsed_seconds=time.monotonic() - started, setup_started_before_authentication=True)


def save_evidence(folder, receipt):
    if not folder.is_dir():
        return
    for role, body in zip(TICKS, receipt.get("sessions", [])):
        target = folder / role
        if target.is_dir():
            (target / "events.json").write_text(json.dumps(body.get("events", []), indent=2, default=str) + "\n")
    (folder / "receipt.json").write_text(json.dumps(receipt, indent=2, sort_keys=True, default=str) + "\n")


def run(args, parent, packages, owner):
    receipt = parent["sampled_init"]
    started = time.monotonic()
    try:
        observe(args, parent, packages, owner)
        save_evidence(args.out / "sampled-init", receipt)
        need(time.monotonic() - started <= NATIVE_SECONDS, "native segment including evidence exceeded 240 seconds")
    except Exception as exc:
        receipt.update(status="stopped", failure=dict(type=type(exc).__name__, message=str(exc)))
        try:
            save_evidence(args.out / "sampled-init", receipt)
        except Exception as cleanup:
            receipt["evidence_save_error"] = dict(type=type(cleanup).__name__, message=str(cleanup))
        raise
    finally:
        receipt.setdefault("native", {})["elapsed_including_evidence_seconds"] = time.monotonic() - started
