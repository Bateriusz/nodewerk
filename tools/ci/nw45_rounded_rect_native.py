"""Observe three bounded NW-45 Common frames with the exact stock reader."""

from __future__ import annotations

import argparse
from copy import deepcopy
from fractions import Fraction
from hashlib import file_digest, sha256
import json
import math
import os
from pathlib import Path
from queue import Empty, Full, Queue
import shutil
import struct
import subprocess
import sys
from threading import Thread
import time
import zlib

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
import audio_song
from film_role_demand import authored_cues, known_material_markers, resolve
from film_solid_postlight import RoundedRectArray, factor_error_bound
import joint_material_native as stock
import nw03_compiler as compiler
import nw11_toolchain_identity as toolchain
import nw13_film as film
from nw20_composition import Clip, Composition, _linked_graph
import nw20_whole_film as whole
import nwp_package as nwp
import release_samples as rs

ROLE = "nw45-rounded-rect-common.v1"
ISOLATED_ROLE = "nw45-isolated-wall-common.v1"
ISOLATED_ROI_PATH = "fixtures/nw13/nw45-isolated-wall-roi.json"
ISOLATED_ROI_SHA = "005860b8535de18c2be0da71925122896c4ad6e2e0f7b3ba8b21555345c26d3c"
HISTORICAL_R11_SHA = "c9903a77c8a3fd202ab125d5ec7a15e90c2fc773e35cfb3ba5036b8c6dcb05d5"
LIVE_AFTER_SHA = "35f903f6c1739a428852acdab7a516a511fe54ef4a9f6deeb4a5171dff167b41"
ISOLATED_WALL = "north_terminal_masonry"
ISOLATED_GEOMETRY = "box_north_terminal_masonry"
ISOLATED_ORIGINAL = {
    "before": "a0b5652fae8e28f19311bdf10e8cef44ed950b5ac1fb48757480f336db90a43f",
    "after": LIVE_AFTER_SHA,
}
ISOLATED_NEAR = {
    "before": "924c6a88d16fbf32713c3cb8d179d05a6c9fde71396e712e4373506ed88344cd",
    "after": "89e6ffba10297b6acff1d39cac8e66ca1cc3e04463518f138b606341fc5f6956",
}
DIAGNOSTIC_ROLE = "nw45-room-before-infoqueue.v1"
FAILED_ROOM_PACKAGE = {"bytes": 115038, "sha256": "78834095eb1471e4b13d90635cb5d37c2cf9d467912735363526b8b7f7e06a89"}
FAILED_ROOM_SOURCE_SHA = "924c6a88d16fbf32713c3cb8d179d05a6c9fde71396e712e4373506ed88344cd"
FAILED_ROOM_ARTIFACT = {"run": "48545624736", "artifact": "16403824450",
                        "sha256": "11abc94484c37e0d250a9809257aa76297eca187ca77288cc9fc4616929e37b1"}
SOURCE = "samples/nw45-stairwell/end-gallery.nwgraph"
RECEIVER = "brick_terminal_north"
BEFORE_BLOB = "90727baef583a3757b761b2b1322a0a0b1cd6e62"
BEFORE_SHA = "a0b5652fae8e28f19311bdf10e8cef44ed950b5ac1fb48757480f336db90a43f"
WIDTH, HEIGHT = EXTENT = (160, 90)
FRAME_BYTES = WIDTH * HEIGHT * 16
ARM_TICKS = (("swatches", 0), ("room-before", 540000), ("room-after", 540000))
ADAPTER_POLICY = "allow-software-adapter"
HOST_SECONDS, CLEANUP_SECONDS = 180, 10
LOG_LIMIT = 65536
U = Fraction(2)**-24
Z = Fraction(2)**-126
# The approved source control freezes 3x3 interior pixels about each center.
ANCHORS = ((.5, .5), (.25, .5), (.26, .5), (.24, .5), (.275, .5), (.25, .332),
           (.26, .34), (.5, .332), (.5, .34), (.5, .334), (.49, .668), (0., 0.),
           (-.25, .5), (1.25, .5), (.35, .168), (.35, .834))
ROI_X, ROI_Y = (23, 61, 98, 136), (12, 34, 55, 77)
NEAR_POSITION, NEAR_TARGET = [-26, 4.2, -5.7], [-26, 4.2, -7.76]
FLOAT4 = struct.Struct("<4f")
need = rs.need


def digest(raw):
    return sha256(raw).hexdigest()


def encode(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def identity(path):
    need(path.is_file() and not path.is_symlink(), "missing or linked observation input")
    with path.open("rb") as stream:
        return {"bytes": path.stat().st_size, "sha256": file_digest(stream, "sha256").hexdigest()}


def parsed(raw):
    document, issues = compiler.parse_graph_text(raw.decode("utf-8"), source_name="observer.nwgraph")
    need(document is not None and not issues, "invalid editable observer graph")
    root, = compiler._reachable_shader_roots(document)
    need(root.operator_id == film.OPERATOR, "observer requires one reachable film root")
    return document, root, json.loads(root.params["scene"][0]), json.loads(root.params["production"][0])


def rewrite(raw, values):
    lines = raw.decode("utf-8").splitlines()
    for key, value in values.items():
        matches = [i for i, line in enumerate(lines) if line.startswith(key + " ")]
        need(len(matches) == 1, f"unexpected observer source occurrence of {key}")
        lines[matches[0]] = f"{key} {value}"
    return ("\n".join(lines) + "\n").encode("utf-8")


def room_observer(raw):
    document, _, scene, production = parsed(raw)
    width, height = whole.WIDTH, whole.HEIGHT
    need(tuple(int(document.settings[f"nw05_output_{k}"]) for k in ("width", "height")) == (width, height)
         and tuple(production["rendering"][k] for k in ("width", "height")) == (width, height),
         "actual room source must retain Full HD")
    camera, = scene["cameras"]
    capture_lens = dict(camera["shots"][-1]["projection"], fov_degrees=52, aspect=WIDTH/HEIGHT)
    camera["shots"] = [{"id": "material_near", "start_tick": 0,
                        "end_tick": camera["shots"][-1]["end_tick"],
                        "position": NEAR_POSITION, "target": NEAR_TARGET,
                        "projection": capture_lens, "up": [0, 1, 0]}]
    production["rendering"].update(width=WIDTH, height=HEIGHT)
    return rewrite(raw, {"setting nw05_output_width": WIDTH, "setting nw05_output_height": HEIGHT,
                         "  param production": encode(encode(production)), "  param scene": encode(encode(scene))})


def isolated_wall_source(original, arm, roi):
    """Prune the approved near view to its single source receiver and box."""
    need(digest(original) == ISOLATED_ORIGINAL[arm], f"isolated wall original source drift: {arm}")
    raw = room_observer(original)
    need(digest(raw) == ISOLATED_NEAR[arm], f"isolated wall near-view source drift: {arm}")
    document, _, scene, production = parsed(raw)
    objects = [item for item in scene["objects"] if item["id"] == ISOLATED_WALL]
    materials = [item for item in scene["materials"] if item["id"] == RECEIVER]
    geometry = document.nodes[ISOLATED_GEOMETRY]
    need(len(scene["objects"]) == 200 and len(scene["lights"]) == 6 and
         len(objects) == len(materials) == 1 and objects[0]["geometry"] == ISOLATED_GEOMETRY and
         objects[0]["material"] == RECEIVER and objects[0]["transform"] == {"position": [-23.0, 5.73, -8.0]} and
         geometry.operator_id == "nw.geom.box" and geometry.params == {"half_extents": ["8.02", "6.12", "0.24"]},
         "isolated wall must retain the approved source box and material")
    scene["objects"], scene["materials"] = objects, materials
    bindings = production["solid_surface"]["materials"]
    production["solid_surface"]["materials"] = {RECEIVER: bindings[RECEIVER]}
    filtered = rewrite(raw, {"  param scene": encode(encode(scene)),
                             "  param production": encode(encode(production))})
    header, *nodes = filtered.decode("utf-8").split("\nnode ")
    keep = {"film", "corridor_render", "hotel_screen", ISOLATED_GEOMETRY}
    retained = [node for node in nodes if node.split()[0] in keep]
    filtered = ("\nnode ".join([header, *retained]).rstrip() + "\n").encode("utf-8")
    filtered = rewrite(filtered, {"  input geometry": f"{ISOLATED_GEOMETRY}.out"})
    isolated, _, result_scene, result_production = parsed(filtered)
    need(set(isolated.nodes) == keep and result_scene == scene and result_production == production and
         digest(filtered) == roi["source_sha256"][arm], f"isolated wall derived source drift: {arm}")
    return filtered


def frozen_wall_roi(raw):
    need(digest(raw) == ISOLATED_ROI_SHA, "isolated wall frozen ROI differs from the reviewed table")
    return rs.load(raw)


def wall_pixel_result(raw, arm, roi):
    """Use only the separately fixed independent RGB values at reviewed pixels."""
    need(len(raw) == FRAME_BYTES, "incomplete isolated wall RGBA32F frame")
    rejected = []
    errors = []
    for row in roi["rows"]:
        x, y = row["pixel"]
        *rgb, alpha = FLOAT4.unpack_from(raw, (y * WIDTH + x) * FLOAT4.size)
        need(alpha == roi["alpha"] and all(map(math.isfinite, rgb)), "invalid isolated wall pixel")
        expected = row["arms"][arm]["independent_rgb"]
        error = max(abs(actual - reference) for actual, reference in zip(rgb, expected, strict=True))
        errors.append(error)
        if error > roi["absolute_rgb_tolerance"]:
            rejected.append(row["pixel"])
    return {"tested_pixels": len(errors), "rejected_pixels": rejected, "max_absolute_rgb_error": max(errors)}


def material_comparison_after(live):
    """Reverse only the reviewed target key for the unchanged R10/R11 comparison."""
    need(digest(live) == LIVE_AFTER_SHA, "room live after source drift")
    _, _, scene, _ = parsed(live)
    shots = [shot for camera in scene["cameras"] for shot in camera["shots"]
             if shot["id"] == "the_terminal_gallery"]
    need(len(shots) == 1, "room live after must contain one terminal gallery shot")
    keys = [key for key in shots[0]["target_track"]["keys"] if key["tick"] == 540000]
    need(len(keys) == 1 and keys[0]["value"] == [-26.1, 5.4, -7.76],
         "room live after must contain the reviewed target key")
    # The scene document is stored as a quoted JSON string. Locate the exact
    # raw key record and splice only its value; parsed/serialized bytes cannot
    # prove that unrelated whitespace, duplicate fields, or line endings stayed put.
    prefix = br'{\"interpolation\":\"smoothstep\",\"tick\":540000,\"value\":'
    new = b"[-26.1,5.4,-7.76]"
    record = prefix + new + b"}"
    need(live.count(record) == 1, "room live after must contain the unique raw target record")
    start = live.index(record) + len(prefix)
    projected = live[:start] + b"[-27.9,7.36,-1.44]" + live[start + len(new):]
    need(digest(projected) == HISTORICAL_R11_SHA,
         "room live after differs beyond the reviewed target key")
    return projected


def source_pair(root, revision):
    before = rs.git(root, "cat-file", "blob", BEFORE_BLOB)
    live = rs.git(root, "show", f"{revision}:{SOURCE}")
    need(digest(before) == BEFORE_SHA and (root / SOURCE).read_bytes() == live,
         "room comparison source differs from its authenticated Git bytes")
    after = live
    if digest(live) != LIVE_AFTER_SHA:
        from nw45_point_shadow_source import historical_projection, prior_gallery
        after = historical_projection(prior_gallery(live))
    need(digest(after) == LIVE_AFTER_SHA, "room historical material source drift")
    return before, after


def swatch_source(before, after):
    _, _, _, old = parsed(before)
    _, _, _, selected = parsed(after)
    old_solid, new_solid = old["solid_surface"], selected["solid_surface"]
    original = deepcopy(old_solid["materials"][RECEIVER])
    chosen = deepcopy(new_solid["materials"][RECEIVER])
    new_recipe = chosen["postlight"]
    new_course = new_recipe["course"]
    old_recipe = original["postlight"]
    need(old_solid["version"] == 2 and new_solid["version"] == 3 and
         new_recipe["ground"] == [.25]*3 and new_course["pattern"] == "rounded_rect_array" and
         new_recipe["wash"] == old_recipe["wash"], "wrong actual room material revision")
    for key in ("axes", "phase", "low", "high"):
        need(new_course[key] == old_recipe["course"][key], "room course source authority changed")
    # The before/after edit changes exactly the selected postlight recipe.
    old_solid["version"] = 3
    old_solid["materials"][RECEIVER]["postlight"] = new_recipe
    need(old == selected and rewrite(before, {"  param production": "parameter"}) ==
         rewrite(after, {"  param production": "parameter"}), "room source changed outside the selected material")

    scene = {"format": "nw13.scene", "version": 1, "tick_rate_hz": 48000, "duration_ticks": 2400,
             "bounds": {"minimum": [-16]*3, "maximum": [16]*3}, "cues": [], "cuts": [],
             "cameras": [{"id": "eye", "shots": [{"id": "control", "start_tick": 0, "end_tick": 2400,
                 "position": [0, 0, 4], "target": [0, 0, 0], "up": [0, 1, 0],
                 "projection": {"aspect": WIDTH/HEIGHT, "near": .1, "far": 20, "fov_degrees": 45}}]}],
             "lights": [{"id": "zero", "kind": "point", "position": [0, 0, 2], "color": [1]*3,
                         "intensity": 0, "range": 1}], "materials": [], "objects": []}
    bindings = {}
    for i, phase in enumerate(ANCHORS):
        name = f"phase_{i:02}"
        x = (-1.95, -.65, .65, 1.95)[i % 4]
        y = (1.125, .375, -.375, -1.125)[i // 4]
        scene["objects"].append({"id": name, "geometry": "panel", "material": name,
                                 "transform": {"position": [x, y, 0]}})
        scene["materials"].append({"id": name, "base_color": [0, 0, 0, 1], "emission": [.225]*3,
                                   "metallic": 0, "roughness": 1, "specular": 0})
        recipe = deepcopy(new_recipe)
        recipe["course"].update(axes=[[float(U), 0, 0], [0, float(U), 0]], phase=list(phase))
        bindings[name] = {"postlight": recipe}
    production = {"effects": {}, "geometry_budget": {}, "solid_surface": {"version": 3, "materials": bindings},
                  "rendering": {"width": WIDTH, "height": HEIGHT, "work_profile": "production-v1",
                                "epsilon": .002, "max_distance": 20, "max_steps": 96, "miss_radiance": [0]*3,
                                "reflection_bounces": 0, "samples": 1, "shadows": False}}
    header = before.decode("utf-8").split("\nnode ", 1)[0].rstrip()
    text = f'''{header}
node control_render nw.render.film@1.0.0 frequency=frame residency=gpu
  input shader film.out
node film nw.shader.film@1.0.0 frequency=frame residency=logical
  param production {encode(encode(production))}
  param scene {encode(encode(scene))}
  input geometry panel.out
node control_present nw.render.present@1.0.0 frequency=frame residency=gpu
  input image control_render.image
node panel nw.geom.box@1.0.0 frequency=initialization residency=logical
  param half_extents 0.6 0.35 0.25
'''
    control = rewrite(text.encode(), {"setting nw05_output_width": WIDTH, "setting nw05_output_height": HEIGHT})
    return control, old_recipe["course"]


def offset(step, index):
    """Independent exact-dyadic nearest-even offset for the rational oracle."""
    q = (Fraction(step)*index) % 1
    if q < Z:
        return Fraction(0)
    exponent = q.numerator.bit_length() - q.denominator.bit_length()
    quantum = Fraction(2)**(exponent - 23 - (q < Fraction(2)**exponent))
    rounded = round(q / quantum) * quantum
    return rounded % 1


def analytic_weight(course, *, zero_rows=False):
    total = Fraction(0)
    for row in range(course.rows):
        weight = Fraction(0)
        for column in range(course.columns):
            axes = []
            for i, phase in enumerate(course.phase):
                r = 0 if zero_rows else offset(course.row_step[i], row)
                q = (Fraction(phase) + r + offset(course.column_step[i], column)) % 1
                axes.append(min(1, max(0, (abs(q-Fraction(1,2))-Fraction(course.flat_half[i])) *
                                            Fraction(course.inverse_edge[i]))))
            weight = min(1, weight + max(0, 1 - sum(x*x for x in axes)))
        total = min(1, total + weight)
    return total


def quartic_weight(phase, stagger):
    u, v = map(Fraction, phase)
    if stagger and (v / 2) % 1 >= Fraction(1, 2):
        u += Fraction(1, 2)
    u, v = u % 1, v % 1
    return 256 * (u*(1-u)*v*(1-v))**2


def intervals(control, old_course):
    document, root, scene_source, _ = parsed(control)
    (_, _, _, scene, _, _), _, workload = film.admit_film(document, root, portable_scene=True)
    common = {row["material"]: row for row in workload["solid_surface_rounded_rect_bounds"]
              if row["consumer"] == "Common"}
    need(len(common) == len(scene.film_solid_surfaces) == 16, "wrong admitted sixteen-swatch control")
    # The fixed static translations and near seed have positive margin to 32.
    need(4 + Fraction(5, 4)*20 + max(abs(Fraction(v)) for o in scene_source["objects"]
                                    for v in o["transform"]["position"]) < 32 - U*128,
         "swatch local-position domain exceeds the control allowance")
    rows = []
    for i in range(len(ANCHORS)):
        name = f"phase_{i:02}"
        recipe = scene.film_solid_surfaces[name].postlight
        course = recipe.course
        need(isinstance(course, RoundedRectArray) and recipe.ground == (.25,)*3 and
             recipe.wash.low == recipe.wash.high == (1.,)*3 and
             course.axes == ((float(U),0,0),(0,float(U),0)), "wrong admitted swatch arithmetic")
        phase_error = tuple(Fraction(v) + 32*U for v in common[name]["course_phase_fraction"])
        error = tuple(v/4 + 2*U for v in factor_error_bound(recipe, phase_error, (0,0)))
        weight = analytic_weight(course)
        def rgb(value):
            return tuple((Fraction(lo) + (Fraction(hi)-Fraction(lo))*value)/2
                         for lo, hi in zip(course.low, course.high, strict=True))
        ideal = rgb(weight)
        low, high = tuple(a-b for a,b in zip(ideal,error,strict=True)), tuple(a+b for a,b in zip(ideal,error,strict=True))
        old = rgb(quartic_weight(course.phase, old_course["stagger"]))
        zero = rgb(analytic_weight(course, zero_rows=True))
        def margin(values):
            return max(max(a-v, v-b) for a,b,v in zip(low,high,values,strict=True))
        x, y = ROI_X[i % 4], ROI_Y[i // 4]
        pixels = [(x+dx,y+dy) for dy in (-1,0,1) for dx in (-1,0,1)]
        rows.append({"material":name, "phase":list(course.phase), "pixels":pixels,
                     "lower":list(map(str,low)), "upper":list(map(str,high)),
                     "ideal":list(map(str,ideal)), "tolerance":list(map(str,error)),
                     "quartic_margin":str(margin(old)), "zero_row_margin":str(margin(zero))})
    for negative in ("quartic_margin", "zero_row_margin"):
        need(max(Fraction(r[negative]) for r in rows) > Fraction(1,10), f"weak swatch discriminator {negative}")
    return rows


def observer_source(source):
    raw = source.read_bytes()
    document = compiler.load_graph(source)
    name, text, end, hashes = _linked_graph(lambda *_: raw, source.name, *EXTENT)
    # The stock composition encoder requires a score. The readback session
    # sends no audio commands. This one-tick carrier keeps the visual cue bound.
    score = audio_song.compile_song({"version": 1, "duration_ticks": end, "events": [
        {"tick": 0, "duration": 1, "frequency_millihz": 1000, "gain": 1}]})
    cue = Clip("observation", source.stem, name, 0, end, 0, text, hashes)
    program = Composition(document.semantic_digest(), 48000, *EXTENT, (cue,), (), score, end, end, None)
    return document, program


def replay_package(raw, source, dxc, stage, *, expected_dxc_version=None):
    """Reassemble stock source roles; optionally verify bytes with pinned DXC.

    The independent Linux consumer authenticates the Windows producer receipt
    separately and only uses already validated package DXIL as opaque bytes.
    It does not execute the delivered reader, DXIL or a Windows compiler.
    """
    document, program = observer_source(source)
    atlas = whole.overlay_atlas(program, EXTENT, observer=True)
    resources, params, init, frame, root, shaders, _ = whole.lower_program(
        document, program, atlas, EXTENT, observer=True)
    cues = tuple(authored_cues(program))
    demands = resolve(frame, shaders, cues, known_markers=known_material_markers())
    cue, = cues
    tick = dict(ARM_TICKS)[source.stem]
    local_tick = tick - cue.begin + cue.local_start
    need(cue.begin <= tick < cue.end and tick == local_tick,
         "observer tick does not preserve the recorded source time")
    expected_version = 2 if source.stem == "room-before" else 3
    need(tuple((f.name, f.version) for f in cue.features) == (("solid_surface", expected_version),) and
         {d.entry for d in demands} == {"FilmPrepare", "FilmRefit", "CSMain"},
         "observer shader roles do not match the authored solid material")
    if source.stem == "swatches":
        primary, = (s for s in shaders if s.entry_point == "CSMain")
        need({"#define RAY_SAMPLES 1", "#define TONEMAP_ENABLED 0", "#define BLOOM_GAIN 0.0"}
             <= set(primary.hlsl.splitlines()), "swatch source did not lower to the direct linear control")
    package = nwp.decode_package(raw, allow_dev=False)
    if dxc is None:
        from production_distribution import pinned_dxc_version
        version = pinned_dxc_version(package.capability)
    else:
        version = compiler.query_dxc_version(str(dxc))
    need(expected_dxc_version is None or expected_dxc_version == version, "observer package DXC differs from the observed reader setup")
    need(package.capability.profile_id == nwp.COMMON_PROFILE_ID and
         package.capability.toolchain_dxc_version == version and
         package.capability.toolchain_identity == f"dxc:{version}" and
         package.capability.emitted_shader_targets == ("cs_6_0",) and not package.history and
         nwp.encode_package(package) == raw and (list(package.resources), list(package.parameters),
         list(package.initialization), list(package.frame), list(package.root_signatures), package.audio_song) ==
         (resources, params, init, frame, [root], program.score), "observer package differs from source lowering")
    records = []
    if dxc is not None:
        stage.mkdir()
    for i, (shader, stored) in enumerate(zip(shaders, package.shaders, strict=True), 1):
        if dxc is None:
            validation = compiler.validate_dxil_container(stored.blob, allow_test_container=False,
                                                         reject_debug_reflection=True)
            need(not validation.get("is_test_container"), "observer package contains test DXIL")
            blob = stored.blob
        else:
            result = compiler.compile_generated_shader(shader, stage/f"replay-{i}.dxil", dxc_executable=str(dxc),
                                                       pinned_dxc_version=compiler.load_pinned_dxc_version(ROOT))
            blob = result["blob"]
        need(stored == nwp.ShaderRecord(i, shader.entry_point, shader.target, blob, 1, whole.FAMILY,
                                       *shader.thread_group), "observer scheduled shader differs from its exact replay")
        records.append({"slot": i, "entry": shader.entry_point, "hlsl_sha256": shader.hlsl_sha256,
                        "dxil_sha256": digest(stored.blob)})
    return {"semantic_digest": program.digest, "source_sha256": program.clips[0].sources["graph"],
            "cue_range": [cue.begin,cue.end], "cue_local_start": cue.local_start,
            "global_tick": tick, "source_tick": local_tick,
            "score_sha256": digest(program.score), "shaders": records}


def prepare_package(source, package, dxc, stage):
    document, program = observer_source(source)
    atlas = whole.overlay_atlas(program, EXTENT, observer=True)
    build = stage/"dxc"
    build.mkdir(parents=True)
    raw, _, _, _ = whole.compile_whole(document, program, atlas, dxc=str(dxc), cache_dir=None,
                                       optimization="O2", allow_unpinned_dxc=False, stage=build,
                                       render_extent=EXTENT, observer=True)
    package.write_bytes(raw)
    return replay_package(raw, source, dxc, stage/"replay")


def remaining(deadline):
    left = deadline - time.monotonic()
    if left <= 0:
        raise TimeoutError("180-second stock reader operation budget expired")
    return left


def read_bounded(path, limit):
    need(path.is_file() and not path.is_symlink(), "missing or linked stock output")
    with path.open("rb") as stream:
        data = stream.read(limit+1)
    need(len(data) <= limit, "stock output exceeds its evidence bound")
    return data


def capture_frame(folder, tick, rows, *, wall_roi=None):
    path = folder / f"tick_{tick}.rgba32f"
    raw = read_bounded(path, FRAME_BYTES)
    need(len(raw) == FRAME_BYTES, "incomplete 160x90 stock RGBA32F frame")
    png_rows = bytearray()
    finite_opaque = True
    for i, (r,g,b,a) in enumerate(FLOAT4.iter_unpack(raw)):
        if i % WIDTH == 0:
            png_rows.append(0)
        finite_opaque &= a == 1 and all(map(math.isfinite, (r,g,b)))
        png_rows.extend(round(max(0,min(1,v))*255) if math.isfinite(v) else 0 for v in (r,g,b))
    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag+data))
    png = (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB",WIDTH,HEIGHT,8,2,0,0,0)) +
           chunk(b"IDAT", zlib.compress(png_rows)) + chunk(b"IEND", b""))
    (folder/"presented.png").write_bytes(png)
    need(finite_opaque, "stock frame contains nonfinite RGB or nonopaque alpha")
    tested = set()
    for row in rows:
        bounds = tuple(zip(map(Fraction,row["lower"]),map(Fraction,row["upper"]),strict=True))
        for x,y in row["pixels"]:
            need(0<=x<WIDTH and 0<=y<HEIGHT and (x,y) not in tested, "invalid frozen ROI coordinates")
            tested.add((x,y))
            rgb = FLOAT4.unpack_from(raw, (y*WIDTH+x)*16)[:3]
            need(all(a<=Fraction(v)<=b for (a,b),v in zip(bounds,rgb,strict=True)),
                 f"{row['material']} RGB outside its rational interval at ({x}, {y})")
    need(len(tested) == (144 if rows else 0), "wrong frozen ROI count")
    result = {"raw_sha256": digest(raw), "png_sha256": digest(png), "bytes": len(raw),
              "finite_opaque_pixels": WIDTH*HEIGHT, "tested_roi_pixels": len(tested)}
    if wall_roi is not None:
        arm = folder.name.removeprefix("room-")
        wall = wall_pixel_result(raw, arm, wall_roi)
        result["isolated_wall_rgb"] = wall
        need(not wall["rejected_pixels"], f"isolated wall {arm} RGB outside frozen tolerance at {wall['rejected_pixels']}")
    return result


def adapter_from(ready, package_sha):
    keys = set(stock.ADAPTER)
    need(type(ready) is dict and set(ready) == {"event", "adapter_identity_queried", "package_sha256", *keys}
         and ready["event"] == "ready" and ready["adapter_identity_queried"] is True
         and ready["package_sha256"] == package_sha, "stock ready event does not bind package and adapter")
    adapter = {k: ready[k] for k in stock.ADAPTER}
    need(all(stock._integer(adapter[k],0,2**32-1) for k in stock.ADAPTER[:4]) and
         stock._integer(adapter["adapter_luid_high"],-2**31,2**31-1) and
         stock._integer(adapter["windows_build_number"],1,2**32-1) and
         type(adapter["adapter_is_software"]) is bool and type(adapter["driver_version"]) is str,
         "invalid stock adapter identity")
    return adapter


def capture_session(reader, package, directory, tick, rows, expected_adapter, deadline, receipt, *, validation=False, wall_roi=None):
    stats_path = directory/"stats.json"
    command = [str(reader), "--package", str(package), "--session", f"--{ADAPTER_POLICY}",
               "--observe-native-failure",
               "--width", str(WIDTH), "--height", str(HEIGHT), "--stats-json", str(stats_path),
               "--capture-dir", str(directory)]
    validation_events = Queue(1) if validation else None
    validation_records = []
    if validation:
        command.append("--validation")
    started = time.monotonic()
    remaining(deadline)
    proc = subprocess.Popen(command, cwd=reader.parent, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, bufsize=0)
    events, errors = Queue(8), []
    outstanding = False
    quit_sent = False

    def drain(pipe, path, *, event_stream):
        available = LOG_LIMIT
        try:
            with pipe, path.open("wb") as log:
                for block in iter(lambda: pipe.readline(LOG_LIMIT+1), b""):
                    log.write(block[:available])
                    available = max(0, available-len(block))
                    if not available:
                        if "stock log extent exceeded" not in errors:
                            errors.append("stock log extent exceeded")
                    elif event_stream:
                        try:
                            events.put_nowait(block)
                        except Full:
                            if "too many stock events" not in errors:
                                errors.append("too many stock events")
                    elif validation_events is not None and block.startswith(b"NW_NATIVE_VALIDATION"):
                        if not validation_records:
                            validation_records.append(block.rstrip(b"\r\n"))
                            validation_events.put_nowait(validation_records[0])
                        elif len(validation_records) == 1:
                            validation_records.append(block.rstrip(b"\r\n"))
                            errors.append("duplicate D3D12 validation readiness record")
        except OSError:
            errors.append("stock log read failed")
        finally:
            closed = events if event_stream else validation_events
            if closed is not None:
                try:
                    closed.put_nowait(None)
                except Full:
                    pass

    threads = [Thread(target=drain, args=(p, directory/name), kwargs={"event_stream":is_event}, daemon=True)
               for p, name, is_event in ((proc.stdout,"events.jsonl",True),(proc.stderr,"stderr.txt",False))]
    for thread in threads:
        thread.start()

    def event():
        try:
            line = events.get(timeout=remaining(deadline))
        except Empty:
            raise TimeoutError("stock reader did not acknowledge the outstanding command") from None
        need(line is not None, "stock reader exited before its required event")
        return rs.load(line)

    def send(data):
        proc.stdin.write(data + b"\n")
        proc.stdin.flush()

    def join_logs(until):
        for thread in threads:
            thread.join(timeout=max(0, until-time.monotonic()))
        need(not any(thread.is_alive() for thread in threads), "stock reader logs did not retire")

    try:
        package_sha = receipt["package"]["sha256"]
        adapter = adapter_from(event(), package_sha)
        receipt["adapter"] = adapter
        need(expected_adapter is None or adapter == expected_adapter, "stock reader changed observed adapters")
        if validation_events is not None:
            try:
                validation_ready = validation_events.get(timeout=remaining(deadline))
            except Empty:
                raise TimeoutError("stock reader did not report D3D12 validation readiness") from None
            receipt["validation_callback"] = (validation_ready == b"NW_NATIVE_VALIDATION=enabled:1 callback:1"
                                              and len(validation_records) == 1)
            need(receipt["validation_callback"] and not errors,
                 "stock reader did not register an observable D3D12 InfoQueue callback")
        remaining(deadline)
        send(f"render {tick}".encode("ascii"))
        outstanding = True
        rendered = event()
        outstanding = False
        need(encode(rendered) == encode({"event": "rendered", "ok": True, "tick": tick,
             "capture": True, "stats": True, "exit_code": 0}), "stock reader render or capture failed")
        stats = rs.load(read_bounded(stats_path, LOG_LIMIT))
        actual = dict(adapter, adapter_identity_queried=True, fence_retired=True,
                      package_sha256=package_sha, session_renders=1,width=WIDTH,height=HEIGHT)
        need(type(stats) is dict and set(actual) <= set(stats) and
             encode({k: stats[k] for k in actual}) == encode(actual),
             "stock stats disagree with package, adapter, extent, render count or retired fence")
        receipt["frame"] = capture_frame(directory, tick, rows, wall_roi=wall_roi)
        remaining(deadline)
        send(b"quit")
        quit_sent = True
        need(encode(event()) == encode({"event": "shutdown", "ok": True, "fence_retired": True,
                                        "session_renders": 1}), "stock reader did not retire shutdown")
        need(proc.wait(timeout=remaining(deadline)) == 0, "stock reader exited unsuccessfully")
        join_logs(deadline)
        need(not errors and not events.empty() and events.get_nowait() is None and events.empty(),
             "unexpected output after stock reader shutdown")
        need(identity(package) == receipt["package"], "stock package changed during the session")
        return adapter
    finally:
        # A failed render may still be in flight. Never queue another command
        # over it. Control the one process without changing its fence behavior.
        cleanup = min(deadline,time.monotonic()) + CLEANUP_SECONDS
        try:
            if proc.poll() is None:
                if not quit_sent and not outstanding:
                    try:
                        send(b"quit")
                    except OSError:
                        pass
                try:
                    proc.wait(timeout=max(0,cleanup-time.monotonic()-1))
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=max(0,cleanup-time.monotonic()))
            join_logs(cleanup)
        finally:
            proc.stdin.close()
            receipt["process_exit"] = proc.returncode
            receipt["log_errors"] = errors
            if validation:
                receipt["validation_callback"] = (validation_records == [b"NW_NATIVE_VALIDATION=enabled:1 callback:1"])
            receipt["elapsed_ms"] = round((time.monotonic()-started)*1000)
            receipt["observed_files"] = {}
            for name in ("events.jsonl", "stderr.txt", "stats.json", f"tick_{tick}.rgba32f", "presented.png"):
                path = directory/name
                if path.is_file() and not path.is_symlink() and path.stat().st_size <= FRAME_BYTES:
                    receipt["observed_files"][name] = identity(path)


def capture_all(reader, directory, rows, outcomes, reader_identity, *, wall_roi=None):
    started = time.monotonic()
    deadline = started + HOST_SECONDS
    adapter = None
    for label, tick in ARM_TICKS:
        arm = outcomes[label]
        arm["status"] = "running"
        need(identity(reader) == reader_identity and identity(directory/label/"input.nwp") == arm["package"],
             "stock reader or candidate package differs from its planned bytes")
        adapter = capture_session(reader, directory/label/"input.nwp", directory/label, tick,
                                  rows if label == "swatches" else (), adapter, deadline, arm,
                                  wall_roi=wall_roi if label != "swatches" else None)
        need(identity(reader) == reader_identity, "stock reader changed during the session")
        if wall_roi is not None and label == "room-before":
            before = read_bounded(directory/label/f"tick_{tick}.rgba32f", FRAME_BYTES)
            need(digest(before) == arm["frame"]["raw_sha256"], "isolated wall stale-control input changed")
            stale = wall_pixel_result(before, "after", wall_roi)
            stale.update(input_raw_sha256=digest(before), expectation_arm="room-after")
            arm["stale_before_against_after"] = stale
            need(stale["rejected_pixels"] == [row["pixel"] for row in wall_roi["rows"] if row["kind"] == "joint"],
                 "isolated wall stale-v2 control did not reject all four joint pixels")
        remaining(deadline)
        arm["status"] = "passed"
    return round((time.monotonic()-started)*1000)


def build_reader(revision, dxc, scratch, *, validation=False):
    with stock.exact_reader_sdk(ROOT, ROOT, revision, scratch) as (sdk, _):
        runtime, build = scratch/"runtime", scratch/"reader"
        stock._tool(["cmake", "--preset", "nw07-release", "-B", str(runtime), "-DNW_BUILD_AUDIO=ON",
                     f"-DNW_DXC_EXECUTABLE={dxc}"], sdk, 180)
        files, closure, elapsed = stock.build_reader(ROOT,sdk,revision,runtime,build,validation=validation)
        tools = stock._compiler_paths(build,stock._cmake_version(sdk))
        pins = rs.load((sdk/"benchmarks/toolchain-manifest.v1.json").read_bytes())["pinned_dependencies"]
        windows_sdk = os.environ.get("WindowsSDKVersion", "").rstrip("\\/")
        need(windows_sdk == pins["windows_sdk_version"], "reader build Windows SDK differs from its pin")
        cmake = shutil.which("cmake")
        need(cmake is not None, "missing pinned CMake")
        measured = toolchain.collect(dxc=str(dxc), cl=str(tools["CMAKE_CXX_COMPILER"]), cmake=cmake,
                                     ninja=str(tools["CMAKE_MAKE_PROGRAM"]), windows_sdk_version=windows_sdk)
        tool_paths = {**tools, "cmake": Path(cmake), "dxcompiler.dll": dxc.with_name("dxcompiler.dll"),
                      "dxil.dll": dxc.with_name("dxil.dll"), "dxc.exe": dxc}
        return build/stock.READER, {"source_closure":closure, "build_elapsed_ms":elapsed,
            "build_profile":"dev" if validation else "release",
            "outputs": {name: {"bytes": len(raw), "sha256": digest(raw)} for name,raw in files.items()},
            "toolchain": {**measured, "binary_identities": {name:identity(path) for name,path in tool_paths.items()}}}


def retain_isolated_reader(directory, scratch, reader_record):
    """Retain the already-built PE and generated inputs under their measured identities."""
    original = stock.reader_files(scratch/"runtime",scratch/"reader")
    need(set(original) == set(reader_record["outputs"]) and reader_record["build_profile"] == "release",
         "isolated wall reader inventory does not match the stock release build")
    for name, source in original.items():
        target = directory/"reader"/name
        expected = reader_record["outputs"][name]
        need(identity(source) == expected, f"stock reader build output changed: {name}")
        target.parent.mkdir(parents=True,exist_ok=True)
        shutil.copyfile(source,target)
        need(identity(target) == expected, f"retained stock reader output differs: {name}")
    reader_record["retained_inventory"] = {
        f"reader/{name}": expected for name,expected in reader_record["outputs"].items()
    }


def diagnose_room_before(before, directory, scratch, dxc, revision, receipt):
    """One dev-reader diagnostic on the previously failing release-reader input."""
    label, tick = ARM_TICKS[1]
    arm = receipt["arms"][label]
    folder = directory/label
    folder.mkdir()
    source, package = folder/f"{label}.nwgraph",folder/"input.nwp"
    source.write_bytes(room_observer(before))
    arm["source"] = identity(source)
    need(arm["source"]["sha256"] == FAILED_ROOM_SOURCE_SHA, "diagnostic source differs from the c669 failed arm")
    receipt["stage"] = "compile and replay exact failed Common package"
    arm["replay"] = prepare_package(source,package,dxc,scratch/label)
    arm["package"] = identity(package)
    need(arm["package"] == FAILED_ROOM_PACKAGE and identity(source) == arm["source"] and
         arm["replay"]["source_sha256"] == FAILED_ROOM_SOURCE_SHA,
         "diagnostic can only launch the exact c669 failed package")
    receipt["stage"] = "build exact debug-layer stock reader"
    reader, receipt["reader"] = build_reader(revision,dxc,scratch,validation=True)
    reader_identity = receipt["reader"]["outputs"][stock.READER]
    need(identity(reader) == reader_identity and identity(package) == FAILED_ROOM_PACKAGE,
         "diagnostic reader or package changed before launch")
    receipt["stage"] = "observe one room-before submission with the InfoQueue"
    arm["status"] = "running"
    capture_session(reader,package,folder,tick,(),None,time.monotonic()+HOST_SECONDS,arm,validation=True)
    need(identity(reader) == reader_identity, "diagnostic reader changed during the session")
    arm["status"] = "rendered under validation"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory",type=Path,required=True)
    parser.add_argument("--scratch",type=Path,required=True)
    parser.add_argument("--dxc",type=Path,required=True)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--diagnose-room-before",action="store_true")
    mode.add_argument("--isolated-wall",action="store_true")
    args = parser.parse_args()
    directory,scratch,dxc = (p.resolve() for p in (args.directory,args.scratch,args.dxc))
    need(sys.platform == "win32", "the stock-reader proof requires Windows")
    plan = json.loads(os.environ["PLAN"])
    revision = plan["revision"]
    need(plan["nw45_rounded_rect_proof"] is True and
         rs.git(ROOT,"rev-parse","HEAD").decode().strip() == revision and
         rs.git(ROOT,"rev-parse","HEAD^{tree}").decode().strip() == plan["tree"],
         "observer requires the planned checkout and role")
    directory.mkdir()
    scratch.mkdir()
    arms = ARM_TICKS[1:2] if args.diagnose_room_before else ARM_TICKS
    outcomes = {label:{"tick":tick,"status":"pending"} for label,tick in arms}
    receipt = {"role":ROLE,"plan":plan["id"],"source_commit":revision,"source_tree":plan["tree"],
               "workflow_run":os.environ["GITHUB_RUN_ID"],"workflow_attempt":os.environ["GITHUB_RUN_ATTEMPT"],
               "extent":EXTENT,"adapter_policy":ADAPTER_POLICY,"host_seconds":HOST_SECONDS,
               "reader_observation":"--observe-native-failure",
               "cleanup_seconds":CLEANUP_SECONDS,"arm_order":[label for label,_ in arms],"arms":outcomes,
               "scope":"One-cue, untitled 160x90 diagnostic Common observations.",
               "status":"failed"}
    if args.diagnose_room_before:
        receipt.update(role=DIAGNOSTIC_ROLE,scope="One c669 failed-room submission under D3D12 validation.",
                       reader_observation="--observe-native-failure --validation",
                       diagnostic_against=FAILED_ROOM_ARTIFACT, qualification="failed at c669")
    if args.isolated_wall:
        receipt.update(role=ISOLATED_ROLE, scope="Sixteen swatches and isolated north-wall ray observations.",
                       wall_roi_sha256=ISOLATED_ROI_SHA, retained_objects=1, retained_lights=6,
                       removed_objects=199)
    try:
        receipt["stage"] = "bind pinned setup and source"
        receipt["setup"] = {p:digest(rs.git(ROOT,"show",f"{revision}:{p}")) for p in rs.PINNED_SETUP_INPUTS}
        receipt["dxc"] = {name:identity(dxc.with_name(name)) for name in (dxc.name,"dxcompiler.dll","dxil.dll")}
        need(receipt["dxc"][dxc.name]["sha256"] == stock.FIXED_DXC_EXE, "observer DXC executable differs from its pin")
        receipt["dxc_version"] = compiler.query_dxc_version(str(dxc))
        before,after = source_pair(ROOT,revision)
        live = (ROOT / SOURCE).read_bytes()
        if live != after:
            from nw45_point_shadow_source import projection_record
            receipt["source_projection"] = projection_record(live)
        receipt["room_camera"] = {"position":NEAR_POSITION,"target":NEAR_TARGET,"fov_degrees":52}
        receipt["room_original"] = {"before":digest(before),"before_git_blob":BEFORE_BLOB,"after":digest(after),"path":SOURCE}
        (directory/"room-original-before.nwgraph").write_bytes(before)
        if args.diagnose_room_before:
            diagnose_room_before(before,directory,scratch,dxc,revision,receipt)
            print("NW-45 qualification remains failed at c669; retained the separate D3D12 validation observation.",
                  file=sys.stderr)
            return 1
        control,old_course = swatch_source(before,material_comparison_after(after))
        (directory/"room-original-after.nwgraph").write_bytes(after)
        rows = intervals(control,old_course)
        (directory/"swatch-intervals.json").write_text(encode(rows)+"\n",encoding="utf-8")
        wall_roi = None
        if args.isolated_wall:
            raw_roi = (ROOT / ISOLATED_ROI_PATH).read_bytes()
            wall_roi = frozen_wall_roi(raw_roi)
            (directory/"frozen-wall-roi.json").write_bytes(raw_roi)
            room_sources = tuple(isolated_wall_source(original, name, wall_roi)
                                 for name, original in (("before", before), ("after", after)))
        else:
            room_sources = (room_observer(before), room_observer(after))
        receipt["stage"] = "compile and replay exact Common roles"
        for (label,_),raw in zip(ARM_TICKS,(control,*room_sources),strict=True):
            arm = directory/label
            arm.mkdir()
            graph, package = arm/f"{label}.nwgraph",arm/"input.nwp"
            graph.write_bytes(raw)
            outcomes[label]["source"] = identity(graph)
            outcomes[label]["replay"] = prepare_package(graph,package,dxc,scratch/label)
            need(outcomes[label]["replay"]["source_sha256"] == outcomes[label]["source"]["sha256"] and
                 identity(graph) == outcomes[label]["source"], "observer source changed during compilation or replay")
            if wall_roi is not None and label != "swatches":
                need({row["entry"] for row in outcomes[label]["replay"]["shaders"]} ==
                     {"FilmPrepare", "FilmRefit", "CSMain", "FilmCompose"},
                     "isolated wall did not replay the four ordinary Common entries")
            outcomes[label]["package"] = identity(package)
        receipt["stage"] = "build exact stock reader"
        reader, receipt["reader"] = build_reader(revision,dxc,scratch)
        if args.isolated_wall:
            retain_isolated_reader(directory,scratch,receipt["reader"])
        receipt["stage"] = "observe sequential stock sessions"
        receipt["host_elapsed_ms"] = capture_all(reader,directory,rows,outcomes,
                                                 receipt["reader"]["outputs"][stock.READER],wall_roi=wall_roi)
        receipt["status"] = "passed"
    except Exception as exc:
        receipt["error"] = {"type":type(exc).__name__,"message":str(exc)[:2048]}
        for label,_ in arms:
            path = directory/label/"input.nwp"
            if path.is_file() and "package" not in outcomes[label]:
                outcomes[label]["package"] = identity(path)
            if outcomes[label]["status"] == "running":
                outcomes[label]["status"] = "failed"
        raise
    finally:
        (directory/"receipt.json").write_text(json.dumps(receipt,sort_keys=True,indent=2)+"\n",encoding="utf-8")


if __name__ == "__main__":
    sys.exit(main())
