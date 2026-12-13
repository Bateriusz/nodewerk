"""Disposable full-source order/depth witness through the existing dispatcher.

This arm does not close linked/export/edit qualification. It compiles the full
private source and a neutral foreground discriminator, observes complete INIT,
compares every pixel in both orders, and binds fixed54 ordinary/isolated D32
samples. No original player, universal raster precision or physical GPU claim.
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass, fields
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
from unittest.mock import patch
import urllib.request

ROOT = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "tools/ci"), str(Path(__file__).parent)]
import bunt_raster_native as native
import focused_native_setup as focused
from linux_owned import Command, LinuxOwner
import nw03_compiler as compiler
import nw06_retained as retained
import nw06_retained_layout as abi
import nw06_retained_surface_layout as layout
import nwp_package as nwp
import nwp_retained
import ordered_surfaces_native as init_witness
import ordered_surfaces_source_controls as controls
import ordered_surfaces_source_geometry as geometry
import ordered_surfaces_source_overlay as overlay
import ordered_surfaces_source_prefix as prefix
import ordered_surfaces_stable_interval as intervals
import payload
import runner_budget
from screen_layer_subtract_native import owned_environment, verify_reader_inputs
from solid_surface_shader_verify import SolidSurfaceReplay, shared_replay_archive

SELECTOR = "tests/pr_focused/test_ordered_surfaces_source_native.py::test_ordered_surfaces_source_order_windows"
ROLE = "focused-full-ordered-surfaces-order.v1"
EVIDENCE = "ordered-surfaces-source-order"
EXTRA_INPUTS = ("samples/theta", "fixtures/graphs/channels15")
EXTENT = (1920, 1080)
FRONT_EXTENT = (96, 96)
MANIFEST = Path(__file__).with_name("ordered_surfaces_stable_crops.json")
SOURCE_SECONDS, NATIVE_SECONDS, EVIDENCE_SECONDS, RECEIVE_SECONDS = 180, 300, 30, 600
FRAME_COUNT = 66  # 13 full source +48 original targets +3 legacy owners +2 small negative.
STOPPED_BYTES = 512*1024**2
STOPPED_MEMBERS = 2048
GENERATED = ("CMakeLists.txt", "package_player.h", "package_player.cpp", "nw_studio_preview_host.cpp")
LEGACY_WINNERS = ((0, 24, 93), (38260, 25, 17), (250434, 25, 30))


def need(condition, reason):
    if not condition:
        raise ValueError("ordered surface source observation: " + reason)


def package_snapshot(model):
    # NwpPackage owns mutable top-level lists of frozen records. Snapshot their
    # contents so accidental in-place changes cannot reuse an old ownership
    # parse merely because the package object itself still has the same ID.
    need(type(model) is nwp.NwpPackage, "diagnostic context needs a public decoded package")
    return tuple(tuple(value) if isinstance(value, (list, tuple)) else value
                 for value in (getattr(model, row.name) for row in fields(model)))


@dataclass(frozen=True)
class DiagnosticContext:
    package: object
    snapshot: tuple
    bank: object

    def rows(self, model):
        need(model is self.package and package_snapshot(model) == self.snapshot,
             "foreign or mutated package diagnostic context")
        return self.bank.rows


def diagnostic_context(model):
    bank, = nwp_retained.parse_ownership(model).banks
    need(bank.version == 7, "diagnostic context needs the complete validated RDL7 bank")
    return DiagnosticContext(model, package_snapshot(model), bank)


def diagnostic_rows(model, context):
    return (context if context is not None else diagnostic_context(model)).rows(model)


def manifest():
    need(native.digest(MANIFEST) == controls.MANIFEST_SHA, "frozen54 manifest changed")
    value = focused.read(MANIFEST)
    need(value["minimum_required_samples"] == 54 and value["background_layers"] == 7,
         "empty or narrowed fixed sample set")
    return value


def download_original(path):
    # One immutable public input, bounded in bytes and time. Only the derived
    # ordinary source and scalar record receipt leave this private directory.
    with urllib.request.urlopen(controls.ORIGINAL_URL, timeout=30) as response:
        data = response.read(2*1024*1024)
        need(not response.read(1), "original input exceeds its byte bound")
    need(len(data) == 1276504 and sha256(data).hexdigest() == controls.source.PROJECT_SHA,
         "pinned original input differs")
    path.write_bytes(data)


def direct(document, model, extent):
    return init_witness.bind_program(document, model, extent=extent)


def complete_init(folder, document, model, package_sha):
    """Bind every captured role. New prototype positions and integer IA are exact.

    Source image words are captured in full, with independent shader/source
    reconstruction and cross-session equality. This is not a claim that the
    original application's feathered bitmap is byte-identical to this adapter.
    The separately accepted neutral INIT witness supplies the integer mip oracle.
    """
    scene = retained.read(document)
    table, = (p for p in model.parameters if p.type == abi.V7_TABLE_TYPE)
    owner, rows = nwp_retained.decode(table.value)
    vertices = init_witness.reference_vertices(scene)
    reference = b"".join(struct.pack("<8f", *row) for row in vertices)
    exact = {"indices": (abi.INDICES, struct.pack("<"+"I"*len(vertices), *range(len(vertices))))}
    for index, row in enumerate(rows):
        exact[f"arguments_{index}"] = (row.arguments, struct.pack("<5I", row.index_count,
            row.instance_count, row.first_index, 0, row.first_instance))
    expected = {"vertices": (abi.VERTICES, len(reference)), **{key: (rid, len(raw)) for key, (rid, raw) in exact.items()}}
    descriptors = {r.resource_id: r for r in model.resources}
    expected.update({f"image_{i}": (rid, descriptors[rid].size_bytes) for i, rid in enumerate(layout.IMAGES)})
    record = focused.read(folder / "surface-init.json")
    need(set(record) == {"package_sha256", "all_readbacks_completed", "buffers"} and
         record["package_sha256"] == package_sha and record["all_readbacks_completed"] is True and
         type(record["buffers"]) is list and len(record["buffers"]) == len(expected), "incomplete INIT inventory")
    observed, numeric = {}, None
    for row in record["buffers"]:
        need(type(row) is dict and set(row) == {"owner", "resource", "bytes", "role", "file"}, "foreign INIT fields")
        role = row["role"]
        need(type(role) is str and role in expected and role not in observed, "foreign or repeated INIT role")
        rid, length = expected[role]
        filename = f"surface_{owner}_{role}.bin"
        need(row == dict(owner=owner, resource=rid, bytes=length, role=role, file=filename), "foreign INIT ownership")
        path = folder / filename
        need(path.is_file() and not path.is_symlink() and path.stat().st_size == length, "incomplete INIT bytes")
        raw = path.read_bytes()
        if role == "vertices":
            need(all(raw[i:i+12] == reference[i:i+12] for i in range(0, length, 32)), "source INIT position words differ")
            numeric = init_witness.numeric_differences(raw, reference)
        elif role in exact:
            need(raw == exact[role][1], "source INIT exact IA bytes differ: " + role)
        observed[role] = dict(resource=rid, bytes=length, file=filename, sha256=sha256(raw).hexdigest())
    need(numeric is not None, "no observed vertices")
    return dict(owner=owner, package_sha256=package_sha, buffers=observed, numeric=numeric,
        image_scope="complete adapter-produced packed mip chains; exact neutral mip oracle and source-program reconstruction are separate")


def actions(model, *, isolated=False, front=False, context=None):
    rows = diagnostic_rows(model, context)
    if front:
        return [dict(tick=0, mode=1, order=order, row=0, instance=0, triangle=0, crop=[47, 47, 3, 3]) for order in (0, 1)]
    fixed = manifest()["rows"]
    if not isolated:
        return [dict(tick=item["tick"], mode=1, order=order, row=0, instance=0, triangle=0,
                     crop=[*item["crop"][:2], 3, 3])
                for order, collection in ((0, fixed), (1, fixed), (0, fixed[:1])) for item in collection]
    body = next(row for row in rows if row.role == layout.OPAQUE_ROLE)
    background, = (row for row in rows if row.role == layout.ADDITIVE_ROLE and row.reserved[1] == 0)
    result = []
    for item in fixed:
        selected = [(body, 0, item["body"]["triangle"])] + [
            (background, i, entry["triangle"]) for i, entry in enumerate(item["background"])]
        result.extend(dict(tick=item["tick"], mode=2, order=0, row=row.draw, instance=i, triangle=tri,
                           crop=[*item["crop"][:2], 3, 3]) for row, i, tri in selected)
    for tick, number, triangle in LEGACY_WINNERS:
        item, = (item for item in fixed if item["tick"] == tick)
        row = rows[number]
        need(row.role == abi.AMBIENT_ROLE and row.first_instance == 0 and row.instance_count == 1 and
             triangle < row.index_count//3, "legacy owner is not its original validated ambient row")
        result.append(dict(tick=tick, mode=2, order=0, row=number, instance=0, triangle=triangle,
                           crop=[*item["crop"][:2], 3, 3]))
    need(len(result) == 51, "missing original target or added legacy owner")
    return result


def diagnostic(action, model, context=None):
    rows = diagnostic_rows(model, context)
    shaders = [row.vs for row in rows]
    opaque = [row for row in rows if row.role == layout.OPAQUE_ROLE]
    additive = [row for row in rows if row.role == layout.ADDITIVE_ROLE and row.reserved[1] == 0]
    if action["order"]:
        first, past = opaque[0].draw, additive[-1].draw+1
        shaders[first:past] = [r.vs for r in (*additive, *opaque)]
    selected = None
    if action["mode"] == 2:
        row = rows[action["row"]]
        need(row.first_instance == 0, "prefix diagnostic requires original zero-based instances")
        selected = dict(row=row.draw, vertex_shader=row.vs, pixel_shader=row.ps, arguments_resource=row.arguments,
            depth_resource=row.depth, original_state=row.state, instance=action["instance"], triangle=action["triangle"],
            draw_indexed_instanced=[3, action["instance"]+1, row.first_index+3*action["triangle"], 0, 0],
            crop=action["crop"], depth_write_mask="ALL", peer_draws_suppressed=True,
            earlier_same_row_instances=action["instance"])
    return dict(mode=action["mode"], reversed=bool(action["order"]), draw_shaders=shaders,
                crop=action["crop"], selection=selected, depth_copy=None)


def check_depth_report(report, action, model, extent, package_sha, context=None):
    need(set(report) == {"package_sha256", "tick", "diagnostic"} and report["package_sha256"] == package_sha and
         type(report["tick"]) is int and report["tick"] == action["tick"], "foreign depth report")
    actual = dict(report["diagnostic"])
    copied = actual.get("depth_copy")
    actual["depth_copy"] = None
    need(actual == diagnostic(action, model, context), "different selection, order, original shaders or isolated state delta")
    rows = diagnostic_rows(model, context)
    expected_depth = next(row.depth for row in rows if row.role == layout.OPAQUE_ROLE)
    need(type(copied) is dict and set(copied) == {"resource", "texture_format", "footprint_format", "offset", "row_pitch",
        "row_bytes", "rows", "copy_bytes", "fence_value", "fence_completed", "restored_state"} and
        all(type(x) is int for x in copied.values()), "malformed actual copy footprint or fence")
    width, height = extent
    pitch = ((4*width+255)//256)*256
    need(copied["resource"] == expected_depth and copied["texture_format"] == 40 and copied["footprint_format"] in (39, 40, 41)
         and copied["offset"] == 0 and copied["row_pitch"] == pitch and copied["row_bytes"] == 4*width
         and copied["rows"] == height and copied["copy_bytes"] == pitch*(height-1)+4*width
         and 0 < copied["fence_value"] <= copied["fence_completed"] < 2**64 and copied["restored_state"] == 0x10,
         "actual D32 copy, original depth state or retired readback fence differs")
    return copied


def scan_rgba(path, extent):
    from array import array
    raw = path.read_bytes()
    need(len(raw) == extent[0]*extent[1]*16, "partial full RGBA frame")
    rgba = array('f')
    need(rgba.itemsize == 4, "host float array does not carry binary32")
    rgba.frombytes(raw)
    if sys.byteorder != 'little': rgba.byteswap()
    need(all(math.isfinite(x) and 0 <= x <= 1 for x in rgba) and
         all(x == 1 for x in rgba[3::4]), "invalid full RGBA capture")
    red, green, blue = rgba[0::4], rgba[1::4], rgba[2::4]
    return dict(file=str(path), sha256=sha256(raw).hexdigest(), bytes=len(raw), pixels=len(rgba)//4,
                nonblack_pixels=sum(r != 0 or g != 0 or b != 0 for r,g,b in zip(red,green,blue)),
                maximum_rgb=max(max(red),max(green),max(blue)))


def scan_depth(path):
    raw = path.read_bytes()
    need(len(raw) == 36, "fixed 3x3 D32 crop changed")
    values = tuple(x for x, in struct.iter_unpack("<f", raw))
    need(all(math.isfinite(x) and 0 < x < 1 for x in values), "blank, clipped or nonfinite stable D32 sample")
    return dict(file=str(path), sha256=sha256(raw).hexdigest(), bytes=len(raw), pixels=9, depth=list(values))


def observe_session(reader, package, document, model, selected, folder, receipt, cutoff, extent, context=None):
    package_sha = native.digest(package)
    context = diagnostic_context(model) if context is None else context
    mode, = {row["mode"] for row in selected}
    def before(index, tick, send, event):
        action = selected[index]
        need(action["tick"] == tick, "observation action tick changed")
        command = "surface-select " + " ".join(map(str, (action["order"], action["row"], action["instance"],
            action["triangle"], *action["crop"])))
        send(command)
        result = event()
        need(result == {"event": "surface-select", "ok": True, "diagnostic": diagnostic(action, model, context)},
             "native diagnostic selection did not bind the exact validated rows")
        return dict(command=command, event=result)
    def read_frame(directory, index, tick):
        action = selected[index]
        prefix = f"frame_{index:03d}"
        depth = (directory / f"tick_{tick}.d32").rename(directory / (prefix+".d32"))
        report_path = (directory / f"tick_{tick}.depth.json").rename(directory / (prefix+".depth.json"))
        report = focused.read(report_path)
        check_depth_report(report, action, model, extent, package_sha, context)
        depth_receipt = scan_depth(depth)
        shutil.copyfile(directory / "stats.json", directory / (prefix+".stats.json"))
        if mode == 2:
            path, measured = depth, depth_receipt
        else:
            path = (directory / f"tick_{tick}.rgba32f").rename(directory / (prefix+".rgba32f"))
            measured = scan_rgba(path, extent)
        measured.update(depth_sha256=depth_receipt["sha256"], depth_report_sha256=native.digest(report_path),
                        frame_stats_sha256=native.digest(directory / (prefix+".stats.json")))
        return path, measured
    return native.capture_session(reader, package, tuple(row["tick"] for row in selected), folder, receipt, cutoff,
        validation=True, extent=extent, frame_budget=FRAME_COUNT, warp_only=True, observe_retained_surfaces=True,
        on_init=lambda folder: complete_init(folder, document, model, package_sha), record_stdout=True,
        observation_argv=("--surface-order-observation" if mode == 1 else "--surface-depth-observation",),
        before_frame=before, capture_reader=read_frame)


def compare_orders(folder, *, front=False):
    count = 1 if front else 6
    rows = []
    for index in range(count):
        first = folder / f"frame_{index:03d}.rgba32f"
        second = folder / f"frame_{index+count:03d}.rgba32f"
        width, height = FRONT_EXTENT if front else EXTENT
        a, b = first.read_bytes(), second.read_bytes()
        need(len(a) == len(b) == width*height*16, "partial full order image")
        if front:
            differences = [(i, max(abs(x-y) for x,y in zip(p,q))) for i,(p,q) in
                enumerate(zip(struct.iter_unpack('<4f',a),struct.iter_unpack('<4f',b),strict=True)) if p != q]
            need(bool(differences), "foreground discriminator did not distinguish order")
            xx, yy = [i%width for i,_ in differences], [i//width for i,_ in differences]
            different, maximum = len(differences), max(d for _,d in differences)
            bbox = [min(xx),min(yy),max(xx)+1,max(yy)+1]
        else:
            need(a == b, "unaccounted complete source order discrepancy")
            different, maximum, bbox = 0, 0.0, None
        need((folder / f"frame_{index:03d}.d32").read_bytes() ==
             (folder / f"frame_{index+count:03d}.d32").read_bytes(), "ordinary full-scene depth changed across order")
        rows.append(dict(first=native.digest(first), second=native.digest(second), compared_pixels=width*height,
                         changed_pixels=different, changed_pixel_bbox=bbox, maximum_difference=maximum))
    if not front:
        need((folder / "frame_000.rgba32f").read_bytes() == (folder / "frame_012.rgba32f").read_bytes() and
             (folder / "frame_000.d32").read_bytes() == (folder / "frame_012.d32").read_bytes(),
             "direct A/B/A return changed the complete frame or depth")
    return rows


def verify_session(folder, session, selected, document, model, extent, package_sha, reader, context=None):
    context = diagnostic_context(model) if context is None else context
    mode, = {row["mode"] for row in selected}
    initial = complete_init(folder, document, model, package_sha)
    need(session["surface_init"] == initial and session["package_sha256"] == package_sha and
         session["reader_sha256"] == reader["sha256"] and session["command"][0] == reader["path"] and
         session["return_code"] == 0 and session["d3d12_debug_layer_requested"] is True,
         "foreign source package or actually launched reader")
    flag = "--surface-order-observation" if mode == 1 else "--surface-depth-observation"
    command = session["command"]
    need(len(command) == 17 and command[1:] == ["--package", command[2], "--session", "--allow-software-adapter",
         "--width", str(extent[0]), "--height", str(extent[1]), "--stats-json", command[10], "--capture-dir", command[12],
         "--validation", "--software-adapter-only", "--observe-retained-surfaces", flag],
         "wrong observed reader mode or adapter path")
    capture_path, package_path = PureWindowsPath(command[12]), PureWindowsPath(command[2])
    need(capture_path.is_absolute() and capture_path.name == folder.name and capture_path.parent == package_path.parent
         and package_path.name == ("front.nwp" if folder.name == "front" else "source.nwp") and
         PureWindowsPath(command[10]) == capture_path / "stats.json", "foreign package or capture command path")
    names = {row["file"] for row in initial["buffers"].values()} | {
        "surface-init.json", "stats.json", "stderr.log", "stdout.jsonl", "events.json", "commands.jsonl"}
    names |= {f"frame_{i:03d}"+suffix for i in range(len(selected)) for suffix in
              ((".d32", ".depth.json", ".stats.json") + ((".rgba32f",) if mode == 1 else ()))}
    need({p.name for p in folder.iterdir()} == names, "foreign, overwritten or missing native evidence member")
    events = [json.loads(line) for line in (folder / "stdout.jsonl").read_bytes().splitlines()]
    need(events == json.loads((folder / "events.json").read_bytes()) == session["events"] and len(events) == 3+2*len(selected),
         "native stdout/event transcript differs")
    adapter = focused.guard.adapter_identity(events[0], package_sha, "ready")
    need(events[1] == {"event": "surface-init", "ok": True} and
         events[-1] == dict(event="shutdown", ok=True, fence_retired=True, session_renders=len(selected)),
         "INIT or shutdown did not retire")
    commands = [json.loads(line) for line in (folder / "commands.jsonl").read_bytes().splitlines()]
    expected_commands = ["surface-init"]
    need(len(session["captures"]) == len(session["observation_steps"]) == len(selected), "incomplete native action inventory")
    last_fence = 0
    for index, action in enumerate(selected):
        command = "surface-select " + " ".join(map(str, (action["order"], action["row"], action["instance"],
            action["triangle"], *action["crop"])))
        expected_commands += [command, f"render {action['tick']}"]
        event = dict(event="surface-select", ok=True, diagnostic=diagnostic(action, model, context))
        need(events[2+2*index] == event and session["observation_steps"][index] == dict(command=command, event=event),
             "native selection transcript differs")
        native.check_rendered(events[3+2*index], action["tick"])
        prefix = f"frame_{index:03d}"
        report_path = folder / (prefix+".depth.json")
        copied = check_depth_report(focused.read(report_path), action, model, extent, package_sha, context)
        need(copied["fence_value"] > last_fence, "replayed readback fence")
        last_fence = copied["fence_value"]
        d32 = scan_depth(folder / (prefix+".d32"))
        measured = d32 if mode == 2 else scan_rgba(folder / (prefix+".rgba32f"), extent)
        stats_path = folder / (prefix+".stats.json")
        stats = focused.read(stats_path)
        need(stats["package_sha256"] == package_sha and stats["fence_retired"] is True and
             stats["session_renders"] == stats["frames_rendered"] == index+1 and
             (stats["width"], stats["height"]) == extent and
             stats["post_initialization_allocation_violation"] is False and
             all(stats[k] == adapter[k] for k in native.ADAPTER_KEYS), "foreign per-frame source/adapter/fence")
        measured.update(tick=action["tick"], depth_sha256=d32["sha256"], depth_report_sha256=native.digest(report_path),
                        frame_stats_sha256=native.digest(stats_path))
        recorded = dict(session["captures"][index])
        need(PureWindowsPath(recorded.pop("file")).name == Path(measured.pop("file")).name and recorded == measured,
             "native captured bytes or measured fields differ")
    expected_commands.append("quit")
    need([row["command"] for row in commands] == expected_commands and all(set(row) == {"command", "at"}
         and type(row["at"]) in (int, float) and math.isfinite(row["at"]) for row in commands) and
         all(a["at"] <= b["at"] for a, b in zip(commands, commands[1:])), "native commands differ or are unordered")
    need(native.digest(folder / "stats.json") == session["stats_sha256"], "final reader stats changed")
    terminal = focused.read(folder / "stats.json")
    need(terminal["session_renders"] == terminal["frames_rendered"] == len(selected) and
         terminal["package_sha256"] == package_sha and terminal["fence_retired"] is True and
         focused.guard.adapter_identity(terminal, package_sha, None) == adapter and
         (terminal["width"], terminal["height"]) == extent and
         terminal["post_initialization_allocation_violation"] is False,
         "final source session did not retire")
    return initial, adapter


def bind_stable_depth(out, certificate):
    """No portable raster algorithm is assumed; bound this observed adapter.

    If A encloses ideal depth uncertainty about the nominal value and d is
    the measured displacement, A+abs(d) conservatively encloses the observed
    raster residual. Require A+(A+abs(d))<=3e-6 at every frozen sample. No sample
    removal or post-capture reselection is allowed.
    """
    from fractions import Fraction as F
    need(certificate["observed_initialization"] is True and certificate["samples"] == 54 and
         certificate["manifest_sha256"] == controls.MANIFEST_SHA, "stable certificate lacks actual INIT binding")
    result = []
    for index, fixed in enumerate(certificate["rows"]):
        full = scan_depth(out / "order" / f"frame_{index:03d}.d32")["depth"]
        body = scan_depth(out / "depth" / f"frame_{8*index:03d}.d32")["depth"]
        if index < len(LEGACY_WINNERS):
            tick, row, triangle = LEGACY_WINNERS[index]
            need(fixed["tick"] == tick, "legacy owner belongs to a different frozen tick")
            owner = scan_depth(out / "depth" / f"frame_{48+index:03d}.d32")["depth"]
            need(full == owner and all(a <= b for a,b in zip(full,body)),
                 "ordinary source winner differs from the separately isolated legacy owner")
            winner = dict(row=row, triangle=triangle, exact_native_legacy_owner=True)
        else:
            need(full == body, "ordinary source winner differs from the frozen isolated body triangle")
            winner = dict(row=44, triangle=fixed["triangles"][0]["triangle"], exact_native_body_owner=True)
        groups = []
        for layer, triangle in enumerate(fixed["triangles"]):
            actual = scan_depth(out / "depth" / f"frame_{8*index+layer:03d}.d32")["depth"]
            q0, q1, q2 = [tuple(F(x) for x in row) for row in triangle["nominal_projected"]]
            determinant = (q0[0]-q2[0])*(q1[1]-q2[1])-(q1[0]-q2[0])*(q0[1]-q2[1])
            left, top, right, bottom = fixed["crop"]
            errors, combined = [], []
            for sample, (y, x) in enumerate((y, x) for y in range(top, bottom) for x in range(left, right)):
                dx, dy = F(2*x+1, 2)-q2[0], F(2*y+1, 2)-q2[1]
                b0 = ((q1[1]-q2[1])*dx-(q1[0]-q2[0])*dy)/determinant
                b1 = (-(q0[1]-q2[1])*dx+(q0[0]-q2[0])*dy)/determinant
                nominal = b0*q0[2]+b1*q1[2]+(1-b0-b1)*q2[2]
                error = abs(F(actual[sample])-nominal)
                bound = 2*F(triangle["analytic_geometry_depth_error"])+error
                need(bound <= F(3, 1000000), "fixed stable observed/analytic depth budget exceeded")
                errors.append(float(error)); combined.append(float(bound))
                if layer:
                    need(F(actual[sample])-F(body[sample]) > F(1, 1000), "native source depth separation disappeared")
            groups.append(dict(instance=triangle["instance"], triangle=triangle["triangle"],
                maximum_observed_nominal_error=max(errors), maximum_combined_bound=max(combined), samples=9))
        result.append(dict(tick=fixed["tick"], crop=fixed["crop"], triangles=groups,
                           ordinary_winner=winner))
    need(len(result) == 6 and all(len(row["triangles"]) == 8 for row in result), "stable sample set was narrowed")
    return dict(samples=54, required_layers=8, depth_ceiling=3e-6, rows=result,
        scope="Identified stable samples on the recorded adapter; isolated probes change only documented draw/depth state. Full source orders are compared separately at every pixel.")


def bind_complete_owners(out, nominal, fixed):
    """Keep the complete-source owner diagnosis separate from the depth bound.

    Legacy curves are admitted by exact native full/isolated D32 equality, not
    by the restricted new-surface interval model. Nominal residuals are retained
    as diagnostics; they do not supply a portable legacy raster certificate.
    """
    need(nominal["observed_initialization"] is True and nominal["samples"] == 54 and
         nominal["native_raster_acceptance"] is False and len(nominal["rows"]) == len(fixed) == 6 and
         [row["row"] for row in nominal["depth_writer_rows"]] == [24,25,44,45,46,47],
         "incomplete complete-source depth-owner inventory")
    result = []
    for index,(actual,item) in enumerate(zip(nominal["rows"],fixed,strict=True)):
        need(actual["tick"] == item["tick"] and actual["crop"] == item["crop"],
             "complete-source owner belongs to another frozen crop")
        left,top,right,bottom = item["crop"]
        pixels = [[x,y] for y in range(top,bottom) for x in range(left,right)]
        need([row["pixel"] for row in actual["samples"]] == pixels and len(pixels) == 9,
             "complete-source owner sample set was narrowed")
        owner_row,triangle = ((LEGACY_WINNERS[index][1],LEGACY_WINNERS[index][2]) if index < 3
                              else (44,item["body"]["triangle"]))
        isolated_index = 48+index if index < 3 else 8*index
        full = scan_depth(out / "order" / f"frame_{index:03d}.d32")["depth"]
        isolated = scan_depth(out / "depth" / f"frame_{isolated_index:03d}.d32")["depth"]
        need(full == isolated, "complete-source owner differs from its isolated native depth")
        values = []
        for sample,measured in zip(actual["samples"],full,strict=True):
            owner = sample["nearest_nominal"]
            need(owner is not None and (owner["row"],owner["instance"],owner["triangle"]) == (owner_row,0,triangle),
                 "complete-source nominal owner differs from the frozen native owner")
            values.append(dict(pixel=sample["pixel"],actual_depth=measured,
                nominal_depth=owner["depth"],observed_nominal_error=abs(measured-owner["depth"])))
        result.append(dict(tick=item["tick"],crop=item["crop"],row=owner_row,instance=0,triangle=triangle,
                           isolated_frame=isolated_index,exact_native_owner=True,samples=values))
    return dict(nominal=nominal,rows=result,samples=54,
        scope="Complete-source nominal owner diagnosis plus exact ordinary/isolated native D32 identity; legacy nominal residuals are diagnostic only. The original eight-surface analytic/native bound is checked separately.")


def build_diagnostic_reader(directory, scratch, context, prepared, expires):
    cmake_source = scratch / "diagnostic-cmake"
    overlay.stage_cmake(ROOT, cmake_source)
    ordinary = native.build_reader
    def specialized(repo, runtime, output, identity, *, build_slots, run):
        def exact_run(argv, **kwargs):
            argv = list(argv)
            if argv[:3] == ["cmake", "-S", repo / "src/studio"]:
                argv[2] = cmake_source
            return run(argv, **kwargs)
        return ordinary(repo, runtime, output, identity, build_slots=build_slots, run=exact_run)
    with patch.object(native, "build_reader", specialized):
        bound, _ = focused.build_reader(directory, scratch, context, extra_inputs=EXTRA_INPUTS,
            expires=expires,
            prepared_runtime=(prepared["started"], prepared["tools"], prepared["nw02"]))
    destination = scratch / "evidence/observer"
    destination.mkdir()
    reader = Path(bound["tools"]["reader"]["path"])
    shutil.copyfile(cmake_source / "CMakeLists.txt", destination / "CMakeLists.txt")
    generated = reader.parent / "generated/nw08-authoring-runtime"
    for name in GENERATED[1:]:
        shutil.copyfile(generated / name, destination / name)


def verify_observer_build(directory, bound):
    """The altered generator must be the one selected by the real configure."""
    reader = PureWindowsPath(bound["tools"]["reader"]["path"])
    build = reader.parent
    source = build.parent / "diagnostic-cmake"
    configure = json.loads((directory / "reader-configure.log").read_bytes().splitlines()[0])
    need(len(configure) == 12 and configure[:2] == ["cmake", "-S"] and
         PureWindowsPath(configure[2]) == source and configure[3] == "-B" and PureWindowsPath(configure[4]) == build and
         configure[5:9] == ["-G", "Ninja", "-DCMAKE_BUILD_TYPE=Debug", "-DNW_BUILD_PROFILE=dev"] and
         configure[9].startswith("-DCMAKE_TOOLCHAIN_FILE=") and
         configure[10].startswith("-DNW_STUDIO_ROOT=") and configure[11].startswith("-DNW_STUDIO_RUNTIME_BUILD_DIR="),
         "private observer configure command differs")
    root = PureWindowsPath(configure[10].split("=", 1)[1])
    need(PureWindowsPath(configure[9].split("=", 1)[1]) == root / "cmake/toolchains/clang-cl-x64.cmake" and
         PureWindowsPath(configure[11].split("=", 1)[1]) == build.parent / "runtime", "private observer build inputs differ")
    command = json.loads((directory / "reader-build.log").read_bytes().splitlines()[0])
    need(command == ["cmake", "--build", str(build), "--target", "nodewerk-studio-preview", "--parallel", str(bound["slots"])],
         "private observer build command differs")
    cache = (directory / "reader-CMakeCache.txt").read_text(encoding="utf-8")
    import re
    home = re.findall(r"^CMAKE_HOME_DIRECTORY:INTERNAL=(.*)$", cache, re.M)
    need(len(home) == 1 and PureWindowsPath(home[0]) == source, "private observer CMake source differs")


def windows_phase(name, scratch, cutoff):
    context = focused.focused_context(SELECTOR)
    out, reader, runtime = scratch / "evidence", scratch / "evidence/reader", scratch / "runtime"
    work = focused.guard.Deadline(cutoff, "source order " + name)
    cleanup = focused.guard.Deadline(cutoff+EVIDENCE_SECONDS, "source order cleanup")
    native._command_deadline = cutoff
    if name == "graphics":
        focused.prepare_graphics_tools(reader, work, cleanup)
        return
    if name == "runtime":
        started = time.monotonic()
        tools = focused.prepare_reader_runtime(reader, scratch, context, work, cleanup, minimal=True)
        helper = runtime / "nw_graph_cli.exe"
        identity = dict(path=str(helper), sha256=native.digest(helper))
        with compiler._verified_nw02_executable(helper, runtime, expected_hash=identity["sha256"]):
            work.remaining("authenticate native semantic helper")
        native.save(scratch / "runtime.json", dict(identity=context, started=started, tools=tools, nw02=identity))
        return
    prepared = focused.read(scratch / "runtime.json")
    need(prepared["identity"] == context, "foreign runtime preparation")
    if name == "reader":
        build_diagnostic_reader(reader, scratch, context, prepared, cleanup.expires)
        return
    if name == "packages":
        tools = init_witness.prepared_tools(prepared)
        focused.guard.verify_tools(tools, work)
        original = scratch / "original.k"
        work.call("download authenticated original project", download_original, original)
        work.call("regenerate complete ordinary source", controls.stage_sources, original, out / "source")
        original.unlink()
        helper = tools["nw02"]
        env = {**os.environ, "NW_CI_SHARED_DIGEST_HELPER": helper["path"],
               "NW_CI_SHARED_DIGEST_SHA256": helper["sha256"], "NW_CI_SHARED_DIGEST_SOURCE": context["source_sha"]}
        # This worker has one bounded CPU allocation. Compatible immutable
        # compiler keys reuse its private cache; no foreign process writes it.
        for role, graph, extent in (("source", "counterorbit.nwgraph", EXTENT), ("front", "front.nwgraph", FRONT_EXTENT)):
            source = out / "source" / graph
            focused.setup_command(work, cleanup, [sys.executable, "-B", ROOT / "tools/nodewerkc.py", "compile-package",
                source, out / (role+".nwp"), "--dxc", tools["dxc"]["path"]], cwd=Path.cwd(),
                log=out / (role+"-compile.log"), env=env, timeout=SOURCE_SECONDS)
            direct(compiler.load_graph(source), nwp.decode_package((out / (role+".nwp")).read_bytes(), allow_dev=False), extent)
        focused.guard.verify_tools(tools, work)
        return
    need(name == "capture", "unknown owned source phase")
    bound = focused.read(reader / "setup.json")
    need(bound["identity"] == context, "foreign reader")
    focused.guard.verify_tools(bound["tools"], work)
    inputs = out / "reader-inputs"
    inputs.mkdir()
    for role in ("reader", "nw02"):
        path = Path(bound["tools"][role]["path"])
        shutil.copyfile(path, inputs / path.name)
    for header in focused.RUNTIME_HEADERS:
        shutil.copyfile(runtime / "shaders/generated" / header, inputs / header)
    verify_reader_inputs(inputs, bound)
    docs = {role: compiler.load_graph(out / "source" / filename)
            for role, filename in (("source", "counterorbit.nwgraph"), ("front", "front.nwgraph"))}
    models = {role: nwp.decode_package((out / (role+".nwp")).read_bytes(), allow_dev=False) for role in docs}
    contexts = {role: diagnostic_context(model) for role,model in models.items()}
    receipt = dict(identity=context, sessions=[], frames_submitted=0, frames_captured=0,
        reader=bound["tools"]["reader"], source_sha256=native.digest(out / "source/counterorbit.nwgraph"),
        manifest_sha256=controls.MANIFEST_SHA, packages={role: native.digest(out / (role+".nwp")) for role in docs})
    try:
        for role, isolated, front in (("order", False, False), ("depth", True, False), ("front", False, True)):
            source_role = "front" if front else "source"
            model, document = models[source_role], docs[source_role]
            selected = actions(model, isolated=isolated, front=front, context=contexts[source_role])
            observe_session(Path(receipt["reader"]["path"]), out / (source_role+".nwp"), document, model, selected,
                            out / role, receipt, cutoff, FRONT_EXTENT if front else EXTENT, contexts[source_role])
        need(receipt["frames_submitted"] == receipt["frames_captured"] == FRAME_COUNT, "wrong source frame inventory")
        receipt["orders"] = compare_orders(out / "order")
        receipt["foreground_negative"] = compare_orders(out / "front", front=True)
        need(receipt["sessions"][0]["surface_init"] == receipt["sessions"][1]["surface_init"], "mode2 INIT differs")
        focused.guard.verify_tools(bound["tools"], work)
    finally:
        # The outer owner publishes this only after process-tree retirement.
        # Preserve the actual first failing action and all completed captures.
        native.save(out / "receipt.json", receipt)


def retain_stopped(stage, out, record, commands, deadline):
    """Retain bounded, retired evidence without a successful payload seal."""
    safe = all(row["safe_to_release"] is True for row in commands)
    record.update(commands=commands, mutable_processes_retired=safe, accepted=False)
    if safe:
        # If copying succeeded but the final seal failed after scratch removal,
        # the already-copied retired tree is the remaining diagnostic source.
        if not stage.exists():
            stage = out
        members = deadline.call("inventory stopped evidence", lambda: list(stage.rglob("*")))
        need(len(members) <= STOPPED_MEMBERS and all(not p.is_symlink() and (p.is_file() or p.is_dir()) for p in members),
             "stopped evidence is not a bounded ordinary tree")
        files = [p for p in members if p.is_file()]
        need(all(p.stat().st_size <= 64*1024**2 for p in files) and
             sum(p.stat().st_size for p in files) <= STOPPED_BYTES, "stopped evidence exceeds its closed byte bound")
        partial = stage / "receipt.json"
        if partial.is_file():
            record["partial_observation"] = focused.read(partial)
        if stage != out:
            deadline.call("preserve retired first-failure evidence", shutil.copytree, stage, out, dirs_exist_ok=True)
        # A partial sealing failure must not leave a success-looking manifest.
        (out / payload.FILE).unlink(missing_ok=True)
        record["retained_files"] = len(files)
    else:
        record["evidence_state"] = "quarantined: at least one command has unconfirmed process-tree retirement"
    focused.guard.save_failure(out / "receipt.json", record)


def produce(*, final_fields=None, prepare=None):
    context = focused.focused_context(SELECTOR)
    need(focused.development.selectors(os.environ["FOCUSED_TESTS_JSON"]) == [SELECTOR], "select the exact source-order singleton")
    out = ROOT / "build/pr-focused/evidence" / EVIDENCE
    need(not out.exists(), "fresh evidence root required")
    out.mkdir(parents=True)
    scratch = Path(mkdtemp(prefix=EVIDENCE+"-", dir=os.environ["RUNNER_TEMP"])).resolve()
    need(not scratch.is_relative_to(ROOT), "private mutable roots must be external")
    (scratch / "evidence/reader").mkdir(parents=True)
    setup = focused.SETUP_SECONDS-focused.CLEANUP_SECONDS
    owner = runner_budget.OwnedBuilds(setup+SOURCE_SECONDS+NATIVE_SECONDS, setup, setup, EVIDENCE_SECONDS)
    started, timing, commands = time.monotonic(), {}, []
    def run(name, slots, family, cutoff):
        working = scratch / (name+"-worker")
        working.mkdir()
        began = time.monotonic()
        need(cutoff > began, "expired source phase")
        window = runner_budget.OwnedBuilds(cutoff-began, cutoff-began, cutoff-began, EVIDENCE_SECONDS, hard_end=owner.hard_end)
        if prepare is not None:
            # Preserve the links arm's one absolute preparation/compile cutoff
            # even across time spent constructing a new phase owner.
            window.work_end = min(window.work_end, cutoff)
        command = dict(phase=name, safe_to_release=False)
        commands.append(command)
        try:
            result = window.call("source-order/"+name, family,
                [sys.executable, "-B", __file__, "_windows", name, str(scratch), str(window.work_end)],
                cwd=working, env=owned_environment(working, slots), phase="build")
            command.update(safe_to_release=result.safe_to_release, status=result.status, returncode=result.returncode)
        except runner_budget.BoundedCommandFailure as error:
            command.update(safe_to_release=error.result.safe_to_release, status=error.result.status,
                           returncode=error.result.returncode, failure=str(error))
            raise
        timing[name] = dict(start_seconds=began-started, elapsed_seconds=time.monotonic()-began, slots=slots)
    def runtime_tree(slots, family):
        run("runtime", slots, family, min(time.monotonic()+setup, owner.work_end-NATIVE_SECONDS))
        def child(name, limit, allocated, _local_family):
            run(name, allocated, family, min(time.monotonic()+limit, owner.work_end-NATIVE_SECONDS))
        runner_budget.run_independent_owned([
            ("source-order/reader", ROLE, partial(child, "reader", setup)),
            ("source-order/packages", ROLE, partial(child, "packages", SOURCE_SECONDS)),
        ], owner=owner, total=slots).require_success()
    phase = "owned source, reader and graphics preparation"
    try:
        total = runner_budget.hosted_build_slots()
        preparation_fields = {}
        if prepare is None:
            runner_budget.run_independent_owned([
                ("source-order/runtime-tree", ROLE, runtime_tree),
                ("source-order/graphics", ROLE, partial(run, "graphics", cutoff=min(time.monotonic()+setup, owner.work_end-NATIVE_SECONDS))),
            ], owner=owner, total=total).require_success()
        else:
            # The disposable links arm may split source preparation from
            # compilation only through these same bounded, retiring commands.
            # The default first-arm path and receipt remain unchanged.
            preparation_fields = prepare(run, owner, total, setup, started)
        phase = "exclusive ordered source and D32 observation"
        run("capture", 1, owner.family(), min(time.monotonic()+NATIVE_SECONDS, owner.work_end))
        phase = "seal exact attempt evidence"
        stage = scratch / "evidence"
        receipt = focused.read(stage / "receipt.json")
        receipt.update(status="observed", timing=timing, cpu_slots=total, stable_depth="pending independent interval receiving",
                       remaining_scope="valid-edited native/linked/profile/title/subtract qualification is a separate required arm")
        receipt.update(final_fields or {})
        receipt.update(preparation_fields)
        native.save(stage / "receipt.json", receipt)
        terminal = focused.guard.Deadline(min(owner.hard_end, time.monotonic()+EVIDENCE_SECONDS), "source evidence seal")
        terminal.call("copy retired evidence", shutil.copytree, stage, out, dirs_exist_ok=True)
        terminal.call("remove retired private scratch", shutil.rmtree, scratch)
        focused.seal(out, ROLE, context, terminal)
    except BaseException as first:
        failure = dict(status="stopped", identity=context, phase=phase, reason=str(first))
        try:
            terminal = focused.guard.Deadline(min(owner.hard_end, time.monotonic()+EVIDENCE_SECONDS), "stopped source evidence")
            retain_stopped(scratch / "evidence", out, failure, commands, terminal)
        except Exception as second:
            first.add_note("failure receipt: "+str(second))
            failure.update(accepted=False, retention_failure=str(second))
            focused.guard.save_failure(out / "receipt.json", failure)
        raise


def receive_worker(evidence, focused_receipt, expected, scratch, archive, original, cutoff):
    work = focused.guard.Deadline(cutoff, "independent source order receiver")
    context = focused.receive(evidence, focused_receipt, ROLE, SELECTOR, expected)
    run = focused.read(focused_receipt)
    need(run["requested"] == run["collected"] == [SELECTOR], "foreign singleton selection")
    bound, _ = focused.verify_setup(evidence / "reader", context, extra_inputs=EXTRA_INPUTS)
    verify_reader_inputs(evidence / "reader-inputs", bound)
    verify_observer_build(evidence / "reader", bound)
    need({p.name for p in evidence.iterdir()} == {payload.FILE, "receipt.json", "reader", "reader-inputs",
        "observer", "source", "source.nwp", "front.nwp", "source-compile.log", "front-compile.log", "order", "depth", "front"},
        "foreign top-level evidence members")
    generated = scratch / "generated"
    overlay.generate(ROOT, generated)
    overlay.stage_cmake(ROOT, scratch / "cmake")
    need({p.name for p in (evidence / "observer").iterdir()} == set(GENERATED), "incomplete generated observer inputs")
    for name in GENERATED:
        local = (scratch / "cmake" if name == "CMakeLists.txt" else generated) / name
        need(local.read_bytes() == (evidence / "observer" / name).read_bytes(), "observer input does not regenerate: "+name)
    if not original:
        original = scratch / "original.k"
        work.call("retrieve pinned original independently", download_original, original)
    work.call("regenerate complete ordinary source independently", controls.stage_sources, Path(original), scratch / "source")
    need({p.name for p in (evidence / "source").iterdir()} == {"counterorbit.nwgraph", "front.nwgraph", "source.json"},
         "foreign ordinary source inputs")
    for name in ("counterorbit.nwgraph", "front.nwgraph", "source.json"):
        need((scratch / "source" / name).read_bytes() == (evidence / "source" / name).read_bytes(), "source regeneration differs: "+name)
    docs = {role: compiler.load_graph(evidence / "source" / filename)
            for role, filename in (("source", "counterorbit.nwgraph"), ("front", "front.nwgraph"))}
    models = {role: nwp.decode_package((evidence / (role+".nwp")).read_bytes(), allow_dev=False) for role in docs}
    contexts = {role: diagnostic_context(model) for role,model in models.items()}
    receipt = focused.read(evidence / "receipt.json")
    need(receipt["identity"] == context and receipt["status"] == "observed" and receipt["reader"] == bound["tools"]["reader"]
         and receipt["frames_submitted"] == receipt["frames_captured"] == FRAME_COUNT and len(receipt["sessions"]) == 3
         and receipt["source_sha256"] == controls.SOURCE_SHA and receipt["manifest_sha256"] == controls.MANIFEST_SHA,
         "wrong source/reader/frame receipt")
    need(receipt["packages"] == {role: native.digest(evidence / (role+".nwp")) for role in docs}, "package identity changed")
    need(set(receipt["timing"]) == {"runtime", "reader", "graphics", "packages", "capture"}
         and type(receipt["cpu_slots"]) is int and receipt["cpu_slots"] > 0, "incomplete owned phase timings")
    for name, row in receipt["timing"].items():
        limit = SOURCE_SECONDS if name == "packages" else NATIVE_SECONDS if name == "capture" else focused.SETUP_SECONDS
        need(set(row) == {"start_seconds", "elapsed_seconds", "slots"}
             and all(type(row[k]) in (float, int) and math.isfinite(row[k]) and row[k] >= 0
                     for k in ("start_seconds", "elapsed_seconds"))
             and 0 < row["elapsed_seconds"] <= limit and type(row["slots"]) is int
             and 1 <= row["slots"] <= receipt["cpu_slots"], "invalid owned phase timing: " + name)
    for index, (role, isolated, front) in enumerate((("order", False, False), ("depth", True, False), ("front", False, True))):
        source_role = "front" if front else "source"
        extent = FRONT_EXTENT if front else EXTENT
        direct(docs[source_role], models[source_role], extent)
        selected = actions(models[source_role], isolated=isolated, front=front, context=contexts[source_role])
        _, adapter = verify_session(evidence / role, receipt["sessions"][index], selected, docs[source_role], models[source_role], extent,
                       receipt["packages"][source_role], receipt["reader"], contexts[source_role])
        need(adapter == receipt["adapter"], "actual adapter differs between source sessions")
    need(receipt["sessions"][0]["surface_init"] == receipt["sessions"][1]["surface_init"], "source INIT changed across diagnostic modes")
    orders = compare_orders(evidence / "order")
    negative = compare_orders(evidence / "front", front=True)
    need(receipt["orders"] == orders and receipt["foreground_negative"] == negative, "producer order measurements differ")
    buffers = receipt["sessions"][0]["surface_init"]["buffers"]
    vertices = evidence / "order" / buffers["vertices"]["file"]
    indices = evidence / "order" / buffers["indices"]["file"]
    certificate_path = scratch / "stable-certificate.json"
    work.call("enclose integrated operations using actual observed vertices", intervals.main,
        [str(ROOT), str(evidence / "source/counterorbit.nwgraph"), str(MANIFEST), str(certificate_path), "--vertices", str(vertices)])
    certificate = json.loads(certificate_path.read_bytes())
    frozen = manifest()
    prefix_receipt = work.call("prove original-shader prefix noninterference",prefix.verify,
        docs["source"],contexts["source"].bank,vertices.read_bytes(),indices.read_bytes(),frozen,certificate)
    nearest = work.call("enumerate every complete-source depth writer",geometry.nearest,
        docs["source"],contexts["source"].bank,vertices.read_bytes(),indices.read_bytes(),frozen["rows"])
    owners = bind_complete_owners(evidence,nearest,frozen["rows"])
    stable = bind_stable_depth(evidence, certificate)
    with shared_replay_archive(scratch / "dxc.tar.gz", owned_group=True), SolidSurfaceReplay(
            archive=Path(archive) if archive else None, expires=cutoff) as tooling:
        programs = {role: work.call("recompile every source-bound program: "+role, init_witness.replay_program,
                    docs[role], models[role], tooling, extent=FRONT_EXTENT if role == "front" else EXTENT) for role in docs}
    native.save(scratch / "result.json", dict(identity=context, status="received", reader=receipt["reader"],
        packages=receipt["packages"], source_sha256=controls.SOURCE_SHA, orders=orders, foreground_negative=negative,
        stable=stable, certificate=certificate, prefix=prefix_receipt, complete_source_owners=owners,
        programs=programs, timing=receipt["timing"],
        remaining_scope=receipt["remaining_scope"]))


def receive(evidence, focused_receipt, expected, archive=None, original=None):
    scratch = Path(mkdtemp(prefix=EVIDENCE+"-receive-")).resolve()
    owner = LinuxOwner(RECEIVE_SECONDS, EVIDENCE_SECONDS)
    argv = [sys.executable, "-B", __file__, "_receive", str(evidence.resolve(strict=True)),
        str(focused_receipt.resolve(strict=True)), json.dumps(expected), str(scratch),
        str(archive.resolve(strict=True)) if archive else "", str(original.resolve(strict=True)) if original else "", str(owner.work_end)]
    owner.run([Command(ROLE, argv, scratch, owned_environment(scratch, 1), RECEIVE_SECONDS)], workers=1)
    result = json.loads((scratch / "result.json").read_bytes())
    shutil.rmtree(scratch)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest="mode", required=True)
    windows = modes.add_parser("_windows")
    windows.add_argument("phase", choices=("runtime", "graphics", "reader", "packages", "capture"))
    windows.add_argument("scratch", type=Path); windows.add_argument("cutoff", type=float)
    worker = modes.add_parser("_receive")
    worker.add_argument("evidence", type=Path); worker.add_argument("receipt", type=Path)
    worker.add_argument("expected", type=json.loads); worker.add_argument("scratch", type=Path)
    worker.add_argument("archive"); worker.add_argument("original"); worker.add_argument("cutoff", type=float)
    verify = modes.add_parser("verify")
    verify.add_argument("evidence", type=Path); verify.add_argument("receipt", type=Path)
    verify.add_argument("--archive", type=Path); verify.add_argument("--original", type=Path)
    for key in ("repository", "run", "attempt", "source", "base", "ref"):
        verify.add_argument("--"+key, required=True)
    verify.add_argument("--pr", required=True, type=int)
    args = parser.parse_args()
    if args.mode == "_windows":
        windows_phase(args.phase, args.scratch, args.cutoff)
    elif args.mode == "_receive":
        receive_worker(args.evidence, args.receipt, args.expected, args.scratch, args.archive, args.original, args.cutoff)
    else:
        need(args.pr > 0, "positive PR required")
        expected = dict(repository=args.repository, run_id=args.run, run_attempt=args.attempt, source_sha=args.source,
            base_sha=args.base, source_ref=args.ref, pr_number=args.pr)
        print(json.dumps(receive(args.evidence, args.receipt, expected, args.archive, args.original), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
