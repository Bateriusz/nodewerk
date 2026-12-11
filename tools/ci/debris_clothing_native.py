"""The approved R3 retained clothing witness: four sessions, eight captures.

Ordinary editable packages use the stock presented-output session reader.
Frozen CPU predicates below are independent inputs to this observation; this
caller neither regenerates their reference nor substitutes a product render.
"""
from __future__ import annotations

import argparse
from copy import deepcopy
from dataclasses import replace
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
import nw03_compiler as compiler
from evidence_checks import MANIFEST, immutable_pins
from nw13_physical_film import json_object
import nw06_retained as retained
import nw20_composition as composition
import nw20_whole_film as whole
import nwp_package as nwp
import nwp_retained
import bunt_film_native as session
import bunt_raster_native as host
import debris_retained_native as images
import debris_sampled_init as sampled
from theta_raster_witness import eligible_reader

FIXTURES = "fixtures/nw06/retained-clothing"
SOURCES = {
    "image0": "dual-image0.nwgraph",
    "image1": "dual-image1.nwgraph",
    "mixed": "mixed-return-fhd.nwgraph",
    "wrong-clock": "wrong-clothing-clock-fhd.nwgraph",
}
TICKS = {"image0": (0,), "image1": (0,),
         "mixed": (0, 634587, 705096, 705097, 705098), "wrong-clock": (634587,)}
EXTENTS = {"image0": (512, 512), "image1": (512, 512),
           "mixed": (1920, 1080), "wrong-clock": (1920, 1080)}
CAPTURES = tuple((role, tick) for role, ticks in TICKS.items() for tick in ticks)
FRAME_COUNT = 8
RAW_BYTES = 207454208
NATIVE_SECONDS = 300
SETUP_SECONDS = 20
STARTUP_SECONDS = 30
FRAME_SECONDS = 10
SHUTDOWN_SECONDS = 10
CLEANUP_SECONDS = 15
GRACEFUL_QUIT_SECONDS = 5
SOURCE_ROOTS = ("CMakeLists.txt", "CMakePresets.json", "src", "tools", "schemas", "cmake", "shaders",
                "include", "ci", ".github/workflows/ci.yml", ".github/actions/windows-build",
                "benchmarks/toolchain-manifest.v1.json", "fixtures/nw04_package_player", FIXTURES, sampled.FIXTURES,
                "samples/debris-village-study")
WINDOWS = {"red": (1250, 120, 1350, 1060), "clothing": (660, 0, 740, 150)}

# Centroids are pixel centres, boxes are half-open, and occupancy is measured
# at max(recovered RGB8)>8. These literals are the approved R3 reference, not
# values recomputed by the implementation under test.
GEOMETRY = {
    (0, "red"): ((1297.769874, 177.591004), (1281, 157, 1317, 192), (750, 1200)),
    (0, "clothing"): ((695.484340, 32.714765), (681, 18, 704, 47), (330, 570)),
    (634587, "red"): ((1299.181145, 683.245311), (1278, 660, 1318, 709), (780, 1270)),
    (634587, "clothing"): ((695.484340, 32.714765), (681, 18, 704, 47), (330, 570)),
    (705096, "red"): ((1298.978166, 1005.207424), (1278, 996, 1319, 1016), (340, 580)),
    (705096, "clothing"): ((694.488858, 64.678273), (681, 53, 704, 74), (260, 460)),
}
WRONG_CLOCK = ((696.788835, 78.228155), (685, 64, 712, 92), (300, 530))
PRODUCER_ROIS = {
    "image0": ((160, 320, 168, 328), (153, 151, 142, 255)),
    "image1": ((472, 368, 480, 376), (254, 246, 213, 255)),
}
UNORM8 = {struct.unpack("<f", struct.pack("<f", value / 255))[0]: value for value in range(256)}


def need(condition, message):
    if not condition:
        raise ValueError("retained clothing R3: " + message)


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def _channel(value):
    code = UNORM8.get(value)
    if code is not None:
        return code
    need(math.isfinite(value) and 0 <= value <= 1, "nonfinite or out-of-range channel")
    code = round(value * 255)
    need(abs(value - code / 255) <= 2**-23, "capture is not the selected UNORM8 output")
    return code


def _inside(x, y, box):
    left, top, right, bottom = box
    return left <= x < right and top <= y < bottom


def _roi(rgba, width, box, color, tolerance, *, alpha=True):
    left, top, right, bottom = box
    for y in range(top, bottom):
        for x in range(left, right):
            at = 4 * (width * y + x)
            pixel = rgba[at:at + 4]
            need(all(abs(pixel[i] - color[i]) <= tolerance for i in range(3))
                 and (not alpha or pixel[3] == color[3]),
                 f"fixed colour ROI differs at ({x},{y}): {tuple(pixel)}")


def _geometry(observed, expected, label):
    centroid, bounds, counts = expected
    need(counts[0] <= observed["count"] <= counts[1], label + " occupancy differs")
    need(all(abs(a - b) <= 2 for a, b in zip(observed["centroid"], centroid, strict=True)),
         label + " centroid differs")
    need(all(abs(a - b) <= 2 for a, b in zip(observed["bounds"], bounds, strict=True)),
         label + " bounding box differs")


def measure(raw, role, tick):
    """Check every channel and the frozen image/receiver predicates once."""
    need(role in TICKS and tick in TICKS[role], "unrequested observation")
    width, height = EXTENTS[role]
    count = width * height
    need(len(raw) == 16 * count, "presented-output capture has wrong extent")
    receiver = role in ("mixed", "wrong-clock")
    middle = role == "mixed" and tick == 705097
    local_tick = 0 if role == "mixed" and tick in (705097, 705098) else tick
    rgba = bytearray(4 * count)
    if receiver:
        rgba[3::4] = b"\xff" * count
    # x sum, y sum, left, top, right inclusive, bottom inclusive, count.
    totals = {name: [0, 0, width, height, -1, -1, 0] for name in WINDOWS}
    nonblack = 0
    for ordinal, pixel in enumerate(struct.iter_unpack("<4f", raw)):
        if pixel == ((0., 0., 0., 1.) if receiver else (0., 0., 0., 0.)):
            continue
        codes = tuple(_channel(value) for value in pixel)
        need(not receiver or codes[3] == 255, "receiver alpha is not opaque")
        rgba[4 * ordinal:4 * ordinal + 4] = bytes(codes)
        foreground = max(codes[:3]) > 8
        nonblack += foreground
        if not receiver:
            continue
        y, x = divmod(ordinal, width)
        names = [name for name, box in WINDOWS.items() if _inside(x, y, box)]
        if not names or middle and names == ["clothing"]:
            need(max(codes[:3]) <= 2, "foreground outside the admitted receiver windows or middle red receiver")
        if foreground and names:
            row = totals[names[0]]
            row[0] += x + .5
            row[1] += y + .5
            row[2] = min(row[2], x)
            row[3] = min(row[3], y)
            row[4] = max(row[4], x)
            row[5] = max(row[5], y)
            row[6] += 1
    result = {"bytes": len(raw), "sha256": sha(raw), "rgba8_sha256": sha(rgba),
              "nonblack_pixels": nonblack, "extent": [width, height]}
    if not receiver:
        box, color = PRODUCER_ROIS[role]
        _roi(rgba, width, box, color, 1)
        _roi(rgba, width, (8, 8, 16, 16), (0, 0, 0, 0), 1, alpha=False)
        result["producer_roi"] = {"bounds": list(box), "rgba8": list(color), "rgb_tolerance": 1}
        return bytes(rgba), result
    observed = {}
    for name in (("red",) if middle else ("red", "clothing")):
        sx, sy, left, top, right, bottom, pixels = totals[name]
        item = {"count": pixels, "centroid": [sx / pixels, sy / pixels] if pixels else [],
                "bounds": [left, top, right + 1, bottom + 1]}
        expected = WRONG_CLOCK if role == "wrong-clock" and name == "clothing" else GEOMETRY[local_tick, name]
        _geometry(item, expected, name)
        observed[name] = item
    if local_tick in (0, 634587):
        x, y = (1297, 177) if local_tick == 0 else (1299, 683)
        _roi(rgba, width, (x, y, x + 2, y + 2), (29, 47, 53, 255), 2)
        if not middle:
            x, y = (696, 78) if role == "wrong-clock" else (695, 32)
            _roi(rgba, width, (x, y, x + 2, y + 2), (112, 139, 134, 255), 2)
    result.update(local_tick=local_tick, geometry=observed, opaque_pixels=count,
                  outside_window_rgb_max=2, middle_overwrite=middle)
    return bytes(rgba), result


def window_bytes(raw, extent, box):
    width, _ = extent
    left, top, right, bottom = box
    return b"".join(raw[16 * (y * width + left):16 * (y * width + right)] for y in range(top, bottom))


def equal_files(actual, baseline):
    """Exact return comparison without a second complete FHD memory copy."""
    with actual.open("rb") as a, baseline.open("rb") as b:
        offset = 0
        while True:
            block, expected = a.read(1024 * 1024), b.read(1024 * 1024)
            if block != expected:
                first = next((i for i, pair in enumerate(zip(block, expected)) if pair[0] != pair[1]),
                             min(len(block), len(expected)))
                raise ValueError(f"retained clothing R3: return bytes differ at offset {offset + first}")
            if not block:
                return
            offset += len(block)


def check_frame(role, tick, path, state):
    """Callback work completes before the shared reader submits another frame."""
    records = state.setdefault("records", {})
    need(len(records) < FRAME_COUNT and (role, tick) == CAPTURES[len(records)], "capture order or count differs")
    need(path.is_file() and not path.is_symlink(), "missing ordinary raw capture")
    raw = path.read_bytes()
    rgba, measured = measure(raw, role, tick)
    if role == "mixed" and tick == 634587:
        first = records["mixed", 0]
        initial = first["path"].read_bytes()
        need(sha(initial) == first["measurement"]["sha256"], "first capture changed")
        need(window_bytes(raw, EXTENTS[role], WINDOWS["clothing"]) ==
             window_bytes(initial, EXTENTS[role], WINDOWS["clothing"]),
             "stationary clothing window changed before its own delay")
        measured["clothing_window_identical_to_tick0"] = True
    if role == "mixed" and tick == 705098:
        first = records["mixed", 0]
        need(host.digest(first["path"]) == first["measurement"]["sha256"], "first capture changed")
        equal_files(path, first["path"])
        measured["full_return_bytes_compared"] = len(raw)
    if role == "wrong-clock":
        actual = measured["geometry"]["clothing"]["centroid"]
        reference = GEOMETRY[634587, "clothing"][0]
        gold = records["mixed", 634587]["measurement"]["geometry"]["clothing"]["centroid"]
        need(any(abs(a - b) > 2 for a, b in zip(actual, reference, strict=True)),
             "wrong-clock control unexpectedly satisfies gold centroid")
        separation = abs(actual[1] - gold[1])
        need(separation >= 30, "wrong-clock clothing is not separated from observed gold")
        measured["wrong_clock_gold_separation_y"] = separation
        measured["wrong_clock_rejects_gold"] = True
    image = path.with_suffix(".png")
    with image.open("xb") as output:
        output.write(images.png(rgba, *EXTENTS[role]))
    measured.update(raw=path.name, png=image.name, png_sha256=host.digest(image))
    records[role, tick] = {"path": path, "measurement": measured}
    return measured


def _inputs(scene):
    return (scene.producers, scene.receivers, scene.camera, scene.lights, scene.grade,
            scene.duration, scene.aspect)


def source_programs(root=ROOT):
    """Reopen all six R3 graphs and the real ordinary linked return source."""
    folder = root / FIXTURES
    documents = {role: compiler.load_graph(folder / name) for role, name in SOURCES.items()}
    documents["gold"] = compiler.load_graph(folder / "dual-receiver-fhd.nwgraph")
    documents["middle"] = compiler.load_graph(folder / "v1-red-receiver-fhd.nwgraph")
    scenes = {role: retained.read(document) for role, document in documents.items() if role != "mixed"}
    gold = scenes["gold"]
    need(gold.version == 2 and gold.duration == 705097 and gold.aspect == (1, 1)
         and (gold.width, gold.height, gold.viewport) == (1920, 1080, (420, 0, 1080, 1080)),
         "gold extent, viewport or source clock differs")
    need([len(p.assembly["placements"]) for p in gold.producers] == [1, 1]
         and [len(p.triangles) for p in gold.producers] == [12, 96]
         and [len(r.faces) for r in gold.receivers] == [1, 1]
         and [r.material for r in gold.receivers] == [10264, 9985]
         and [p.assembly["prototypes"][0]["id"] for p in gold.producers] == [26312, 16040]
         and [r.faces[0][1].source_face for r in gold.receivers] == [292, 233],
         "witness is not the selected two producers/two source faces")
    need([p.curve for p in gold.producers] == [None, (1.25, 1.5)]
         and [p.camera["near"] for p in gold.producers] == [.125, 128],
         "source producer curve or near plane differs")
    f32 = lambda value: struct.unpack("<f", struct.pack("<f", value))[0]
    need(gold.camera == {"interpolation": "hermite_time", "keys": tuple(
        {"time": t, "position": (-6., -4., -128.), "rotation_turns": (0., 0., 0.), "zoom": f32(5.76)}
        for t in (0., 1.)), "near": .125, "far": 4096., "time_scale": f32(.7)}
        and len(gold.lights["rows"]) == 2 and all(light["gain"] == 0 for light in gold.lights["rows"])
        and gold.grade == {"c0": (1., 1., 1.), "c1": (1., 1., 1.), "gain": 1.},
        "frozen camera, zero-light or identity-grade control differs")
    for receiver, ambient, placement, clock in zip(gold.receivers,
            ((24, 40, 48), (56, 72, 80)), ((8., 8., -30.), (-28., 24., 15.)),
            ((3.125, .5), (4., -.375)), strict=True):
        motion = receiver.recipe["motion"]
        need(receiver.ambient == tuple(f32(c / 255) for c in ambient)
             and tuple(motion["translation"]) == placement
             and (motion["time_scale"], motion["time_offset"]) == clock
             and motion["seed"] == 1 and motion["source_time_scale"] == f32(.7),
             "frozen receiver ambient, placement, seed or affine clock differs")
    for producer, material, rgb in zip(gold.producers, (15706, 15704), ((153, 151, 142), (196, 192, 175)), strict=True):
        need(len(producer.palette) == 1 and producer.palette[0]["id"] == material
             and producer.palette[0]["kind"] == "flat" and producer.palette[0]["state"] == "opaque"
             and producer.palette[0]["color0"] == producer.palette[0]["color1"] == tuple(f32(c / 255) for c in rgb)
             and producer.palette[0]["modulation"] == 0, "frozen producer palette differs")
    need(sha(struct.pack("<256I", *retained.curve_lut(1.25, 1.5))) ==
         "722ee29674bd889886c43d0d12501e81ac80bdf53206e5e9f94a7251dd8f6e25",
         "canonical source RGB curve differs")
    for role, image in (("image0", 0), ("image1", 1)):
        scene = scenes[role]
        need(_inputs(scene) == _inputs(gold) and (scene.width, scene.height) == (512, 512)
             and scene.output_view == "retained_level0" and scene.observed_image == image,
             "image observation changed producer/receiver inputs or its own extent")
    wrong = scenes["wrong-clock"]
    changed = deepcopy(wrong.receivers[1].recipe)
    need((changed["motion"]["time_scale"], changed["motion"]["time_offset"]) == (3.125, .5),
         "wrong-clock source does not contain its declared affine control")
    changed["motion"].update(time_scale=4., time_offset=-.375)
    corrected = replace(wrong, receivers=(wrong.receivers[0], replace(wrong.receivers[1], recipe=changed)))
    need(_inputs(corrected) == _inputs(gold) and (wrong.width, wrong.height, wrong.output_view) ==
         (1920, 1080, "receiver"), "wrong-clock source differs outside its two affine fields")
    need(gold.output_view == "receiver" and scenes["middle"].version == 1
         and (scenes["middle"].width, scenes["middle"].height, scenes["middle"].output_view) ==
         (1920, 1080, "receiver") and scenes["middle"].faces == gold.receivers[0].faces
         and len(scenes["middle"].producers) == 1,
         "middle source is not the ordinary FHD red-only receiver")
    film = composition.read(documents["mixed"])
    need(tuple((c.start, c.end, c.local_start) for c in film.clips) ==
         ((0, 705097, 0), (705097, 705098, 0), (705098, 705099, 0))
         and film.end == film.score_end == 705099 and not film.titles and film.credit is None,
         "linked source cue clocks, titles or score extent differ")
    need(film.clips[0].graph == film.clips[2].graph == (folder / "dual-receiver-fhd.nwgraph").read_text(encoding="utf-8")
         and film.clips[1].graph == (folder / "v1-red-receiver-fhd.nwgraph").read_text(encoding="utf-8")
         and film.clips[0].sources == film.clips[2].sources,
         "linked first/middle/return source identity differs")
    atlas = whole.overlay_atlas(film, EXTENTS["mixed"])
    need(len(atlas) == 28, "linked witness must use the ordinary empty title atlas")
    leaves = {role: retained.lower_program(document) for role, document in documents.items() if role != "mixed"}
    a, b = leaves["image0"], leaves["image1"]
    need((a.resources, a.parameters, a.roots, a.initialization, a.frame_body[:-7]) ==
         (b.resources, b.parameters, b.roots, b.initialization, b.frame_body[:-7]),
         "same-extent image selection changed non-output ownership")
    need([(r.shader_id, r.root_signature_id, r.generated) for r in a.shaders if r.generated.entry_point != "RetainedOutputCS"] ==
         [(r.shader_id, r.root_signature_id, r.generated) for r in b.shaders if r.generated.entry_point != "RetainedOutputCS"],
         "same-extent image selection changed a non-output shader")
    # Each source extent is lowered independently. No whole-program equality
    # is inferred between the 512-square observations and the FHD film.
    lowered = whole.lower_program(documents["mixed"], film, atlas, EXTENTS["mixed"])
    return documents, leaves, film, lowered


def _leaf_roles(model, leaf):
    present = nwp.Instruction("frame.present", (nwp.InstructionOperand("resource_ref", 2),))
    need((tuple(model.resources), tuple(model.parameters), tuple(model.root_signatures),
          tuple(model.initialization), tuple(model.frame)) ==
         (leaf.resources, leaf.parameters, leaf.roots, leaf.initialization, (*leaf.frame_body, present)),
         "standalone source/program ownership differs")
    expected = {role.shader_id: role for role in leaf.shaders}
    need(len(model.shaders) == len(expected), "standalone source shader count differs")
    roles = []
    for actual in model.shaders:
        need(actual.shader_id in expected, "standalone shader has a foreign role")
        role = expected[actual.shader_id]
        source = role.generated
        need(actual == nwp.ShaderRecord(role.shader_id, source.entry_point, source.target, actual.blob,
            role.root_signature_id, source.family, *source.thread_group), "standalone compiled role metadata differs")
        roles.append((actual, source))
    return roles


def check_packages(models, programs):
    """Bind every compiled role and verify actual cross-package invariants."""
    from release_sample_delivery import check_raster_program
    documents, leaves, film, lowered = programs
    need(set(models) == set(SOURCES), "wrong four-package inventory")
    rows = {}
    for role, model in models.items():
        need(model.flags & 1, "native witness requires ordinary release packages")
        proof = nwp_retained.parse_ownership(model)
        if role == "mixed":
            generated = check_raster_program(documents[role], film, model, lowered)
            rows[role] = list(zip(model.shaders, generated, strict=True))
            need([bank.version for bank in proof.banks] == [2, 1] and len(proof.body_spans) == 3,
                 "linked witness lacks separate v2/v1 banks and three reached bodies")
            first, middle, last = [tuple(model.frame[a:b]) for a, b in proof.body_spans]
            need(first == last and first != middle and proof.banks[0].resources.isdisjoint(proof.banks[1].resources),
                 "linked return does not reuse the same private v2 bank/body")
        else:
            rows[role] = _leaf_roles(model, leaves[role])
            need(len(proof.banks) == 1 and proof.banks[0].version == 2, "standalone witness is not one RDL2 bank")
    canonical = {}
    inventory = {}
    for role, pairs in rows.items():
        inventory[role] = []
        for actual, source in pairs:
            key = (source.hlsl_sha256, source.entry_point, source.target)
            need(key not in canonical or canonical[key] == actual.blob,
                 "identical source role compiled to different package bytes")
            canonical[key] = actual.blob
            inventory[role].append({"shader_id": actual.shader_id, "root_id": actual.root_signature_id,
                "entry": source.entry_point, "target": source.target, "family": source.family,
                "hlsl_sha256": source.hlsl_sha256, "dxil_sha256": sha(actual.blob)})
    before, after = models["image0"], models["image1"]
    need((before.resources, before.parameters, before.root_signatures, before.initialization, before.frame[:-8]) ==
         (after.resources, after.parameters, after.root_signatures, after.initialization, after.frame[:-8]),
         "compiled image observations changed non-output records")
    need([s for s in before.shaders if s.entry_point != "RetainedOutputCS"] ==
         [s for s in after.shaders if s.entry_point != "RetainedOutputCS"],
         "compiled image observers differ outside final output")
    gold_roles = {role.shader_id: role.generated for role in leaves["gold"].shaders}
    gold_blobs = {local: canonical[source.hlsl_sha256, source.entry_point, source.target]
                  for local, source in gold_roles.items()}
    changed = [record.entry_point for record in models["wrong-clock"].shaders
               if record.blob != gold_blobs[record.shader_id]]
    need(changed == ["RetainedPoseCS"], "compiled wrong-clock control changed roles other than its pose")
    return inventory


def _remaining(deadline, ceiling=20):
    left = ceiling if deadline is None else min(ceiling, deadline - time.monotonic())
    need(left > 0, "input authentication/setup deadline expired")
    return left


def _git(*arguments, deadline=None):
    result = subprocess.run(["git", "-C", str(ROOT), *arguments], capture_output=True, text=True,
                            check=True, timeout=_remaining(deadline))
    _remaining(deadline)
    return result.stdout.strip()


def checkout_identity(revision, *, deadline=None):
    need(re.fullmatch(r"[0-9a-f]{40}", revision) is not None, "invalid requested revision")
    current = _git("rev-parse", "HEAD", deadline=deadline)
    tree = _git("rev-parse", "HEAD^{tree}", deadline=deadline)
    need(current == revision and re.fullmatch(r"[0-9a-f]{40}", tree) is not None,
         "requested revision differs from checkout")
    changed = set(_git("diff", "--name-only", "HEAD", "--", *SOURCE_ROOTS, deadline=deadline).splitlines())
    need(not changed - {MANIFEST}, "tracked native or authored source changed")
    # NW-01 BuildChecks records measurements in this mixed manifest. Its
    # source-owned pins remain authoritative; the derived evidence is not an
    # authored change. Strict parsing and canonical bytes preserve pin types.
    manifest = ROOT / MANIFEST
    need(manifest.is_file() and not manifest.is_symlink(), "missing ordinary source-owned toolchain manifest")
    def pins(raw):
        return json.dumps(immutable_pins(json_object(raw)), sort_keys=True, separators=(",", ":"),
                          ensure_ascii=False, allow_nan=False).encode("utf-8")
    committed = _git("show", revision + ":" + MANIFEST, deadline=deadline).encode("utf-8")
    need(pins(manifest.read_bytes()) == pins(committed), "source-owned toolchain pins changed")
    _git("ls-files", "--error-unmatch", "tools/ci/debris_clothing_native.py",
         "tools/ci/debris_sampled_init.py", deadline=deadline)
    paths = _git("ls-files", "--", FIXTURES, sampled.FIXTURES, deadline=deadline).splitlines()
    need(set(SOURCES.values()) | {"dual-receiver-fhd.nwgraph", "v1-red-receiver-fhd.nwgraph", "silent-clock.song.json"}
         <= {Path(name).name for name in paths}, "tracked R3 fixture closure is incomplete")
    need(set(sampled.SOURCES.values()) | {sampled.CONTROL} <=
         {Path(name).name for name in paths if name.startswith(sampled.FIXTURES + "/")},
         "tracked sampled INIT fixture closure is incomplete")
    fixtures = {}
    for name in paths:
        fixtures[name] = host.digest(ROOT / name)
        _remaining(deadline)
    return {"revision": current, "tree": tree, "fixtures": fixtures}


def workflow_identity(identity):
    """Use the existing independently reconstructed product plan and run."""
    import product_plan
    plan = json.loads(os.environ["PLAN"])
    product_plan.check(plan)
    need((plan["revision"], plan["tree"]) == (identity["revision"], identity["tree"])
         and plan["jobs"].get("windows-native-proofs") is True and plan["groups"]["core"] is True
         and bool(plan["release_samples"].get("debris-village-study")), "current plan did not select the owned Debris native role")
    run, attempt = (os.environ.get(name, "") for name in ("GITHUB_RUN_ID", "GITHUB_RUN_ATTEMPT"))
    need(all(re.fullmatch(r"[1-9][0-9]{0,19}", value) for value in (run, attempt)), "missing workflow run or attempt")
    return {"plan": plan["id"], "run": run, "attempt": attempt}


def prepare(args, receipt):
    """Ordinary source/package work stays in the existing build role budget."""
    started = time.monotonic()
    receipt["phase"] = "ordinary package preparation"
    receipt["preparation"] = {"native_budget_included": False, "budget": "existing build role deadline"}
    try:
        identity = checkout_identity(args.revision)
        workflow = workflow_identity(identity)
        reader, reader_info = eligible_reader(args.reader_receipt, identity["revision"], identity["tree"], args.dxc)
        receipt.update(**identity, workflow=workflow, reader={"path": str(reader), "sha256": host.digest(reader),
            "observer": "PackagePlayer.readbackPresentedOutput", "build_status": reader_info["status"],
            "build_phase": reader_info["phase"]}, dxc={"path": str(args.dxc), "sha256": host.digest(args.dxc)})
        provenance = {}
        for name, source in (("reader-build-receipt.json", args.reader_receipt),
                ("toolchain.json", args.reader_receipt.parent / "toolchain.json"),
                ("bootstrap-provenance.json", args.reader_receipt.parent / "bootstrap-provenance.json")):
            digest = host.digest(source)
            shutil.copyfile(source, args.out / name)
            need(host.digest(args.out / name) == digest, "reader provenance copy differs")
            provenance[name] = digest
        receipt["provenance"] = provenance
        programs = source_programs()
        packages, models = {}, {}
        receipt["packages"] = {}
        for role, name in SOURCES.items():
            source = ROOT / FIXTURES / name
            package, report = args.out / (role + ".nwp"), args.out / (role + "-build.json")
            began = time.monotonic()
            # Use the ordinary compiler's existing behavior. Standalone
            # packages do not promise a shared cross-package shader cache.
            result = compiler.compile_package(source, package, report_path=report, dxc_executable=str(args.dxc))
            model = nwp.decode_package(package.read_bytes(), allow_dev=False)
            need(model.flags & 1 and (role == "mixed" or result["source_graph"]["semantic_digest_test_identity"] is False),
                 "native witness requires ordinary release compilation")
            packages[role], models[role] = package, model
            receipt["packages"][role] = {"source": str(source.relative_to(ROOT)),
                "source_sha256": host.digest(source), "path": package.name, "bytes": package.stat().st_size,
                "sha256": host.digest(package), "report": report.name, "report_sha256": host.digest(report),
                "compile_seconds": round(time.monotonic() - began, 6)}
        receipt["compiled_roles"] = check_packages(models, programs)
        need(checkout_identity(args.revision) == identity and workflow_identity(identity) == workflow,
             "source, fixtures or workflow changed during preparation")
        return reader, packages, programs
    finally:
        receipt["preparation"]["elapsed_seconds"] = round(time.monotonic() - started, 6)


def authenticate_native(args, receipt, packages, programs, deadline):
    """Fresh native setup includes every input hash and package extraction."""
    identity = checkout_identity(args.revision, deadline=deadline)
    need(identity == {key: receipt[key] for key in ("revision", "tree", "fixtures")}
         and workflow_identity(identity) == receipt["workflow"], "native source/plan differs from prepared inputs")
    _remaining(deadline)
    reader, _ = eligible_reader(args.reader_receipt, identity["revision"], identity["tree"], args.dxc)
    need(str(reader) == receipt["reader"]["path"] and host.digest(reader) == receipt["reader"]["sha256"]
         and host.digest(args.dxc) == receipt["dxc"]["sha256"], "native reader or DXC changed")
    for name, expected in receipt["provenance"].items():
        source = args.reader_receipt if name == "reader-build-receipt.json" else args.reader_receipt.parent / name
        need(host.digest(source) == host.digest(args.out / name) == expected, "native provenance changed")
        _remaining(deadline)
    models = {}
    for role, package in packages.items():
        record = receipt["packages"][role]
        need(host.digest(package) == record["sha256"] and package.stat().st_size == record["bytes"]
             and host.digest(args.out / record["report"]) == record["report_sha256"], "prepared package/report changed")
        models[role] = nwp.decode_package(package.read_bytes(), allow_dev=False)
        _remaining(deadline)
    need(check_packages(models, programs) == receipt["compiled_roles"], "native package extraction/roles changed")
    _remaining(deadline)
    return reader


def observe(args, receipt, reader, packages, programs):
    started = time.monotonic()
    deadline = started + NATIVE_SECONDS
    receipt["phase"] = "native input authentication"
    receipt["native"] = {"budget_seconds": NATIVE_SECONDS, "setup_limit_seconds": SETUP_SECONDS,
        "startup_limit_seconds": STARTUP_SECONDS, "frame_readback_comparison_limit_seconds": FRAME_SECONDS,
        "shutdown_limit_seconds": SHUTDOWN_SECONDS, "failure_cleanup_limit_seconds": CLEANUP_SECONDS,
        "graceful_quit_limit_seconds": GRACEFUL_QUIT_SECONDS, "gpu_fence_wait_ms": 5000,
        "offline_wait_override": False}
    state = {}
    try:
        need(authenticate_native(args, receipt, packages, programs, started + SETUP_SECONDS) == reader,
             "fresh native reader differs")
        receipt["native"]["setup_seconds"] = round(time.monotonic() - started, 6)
        for role, ticks in TICKS.items():
            receipt["phase"] = "native " + role
            # Preserve the finite role here; the stock shared helper's omitted
            # offline observation map and fence policy remain unchanged.
            def on_frame(tick, path, elapsed_ms, stats, *, role=role):
                full_stats = json.loads((path.parent / "stats.json").read_bytes())
                need(full_stats.get("frames_rendered") == TICKS[role].index(tick) + 1
                     and "offline_frame_wait_ms" not in full_stats, "native count or unchanged default fence policy differs")
                measured = check_frame(role, tick, path, state)
                measured.update(session_elapsed_ms=elapsed_ms, stats_sha256=host.digest(path.parent / "stats.json"))
                return measured
            body = session._capture_session(reader, packages[role], ticks, args.out / role, receipt, on_frame,
                frame_limit=FRAME_COUNT, deadline=deadline, extent=EXTENTS[role], validation=True,
                startup_seconds=STARTUP_SECONDS, frame_seconds=FRAME_SECONDS, shutdown_seconds=SHUTDOWN_SECONDS,
                cleanup_seconds=CLEANUP_SECONDS, graceful_quit_seconds=GRACEFUL_QUIT_SECONDS)
            body.update(role=role, extent=list(EXTENTS[role]), validation_requested=True,
                        default_gpu_fence_wait_ms=5000)
            need(time.monotonic() < deadline - CLEANUP_SECONDS, "aggregate native budget exhausted; cleanup reserve retained")
        need(receipt["frames_submitted"] == receipt["frames_captured"] == len(state["records"]) == FRAME_COUNT
             and len(receipt["sessions"]) == 4, "incomplete four-session/eight-capture native result")
        total = sum(row["measurement"]["bytes"] for row in state["records"].values())
        need(total == RAW_BYTES, "raw capture inventory differs")
        receipt["native"]["raw_capture_bytes"] = total
        # A retained first frame is evidence only while its actual file stays
        # unchanged; this also binds the files after all later sessions.
        for row in state["records"].values():
            need(host.digest(row["path"]) == row["measurement"]["sha256"], "retained capture changed")
        need(checkout_identity(args.revision, deadline=deadline - CLEANUP_SECONDS) ==
             {key: receipt[key] for key in ("revision", "tree", "fixtures")}, "native source changed")
        receipt["phase"] = "complete"
    finally:
        receipt["native"]["elapsed_seconds"] = round(time.monotonic() - started, 6)
        receipt["native"]["setup_started_before_authentication"] = True


def save_evidence(folder, receipt):
    # No extra observation or retry: store the original events and any first
    # pending raw capture alongside the ordinary receipt and already saved PNGs.
    for index, body in enumerate(receipt["sessions"]):
        role = tuple(TICKS)[index]
        destination = folder / role / "events.json"
        if destination.parent.is_dir():
            destination.write_text(json.dumps(body["events"], indent=2, sort_keys=True) + "\n", encoding="utf-8")
    if "sampled_init" in receipt:
        sampled.save_evidence(folder / "sampled-init", receipt["sampled_init"])
    (folder / "receipt.json").write_text(json.dumps(receipt, indent=2, sort_keys=True, default=str) + "\n", encoding="utf-8")


def run(args, receipt):
    need(sys.platform == "win32", "requires the real Windows D3D12 observer")
    receipt["r3_status"] = "stopped"
    receipt.setdefault("sampled_init", sampled.new_receipt())
    reader, packages, programs = prepare(args, receipt)
    owner = sys.modules[__name__]
    receipt["phase"] = "sampled ordinary package preparation"
    sampled_packages = sampled.prepare(args, receipt, owner)
    started = time.monotonic()
    try:
        observe(args, receipt, reader, packages, programs)
    except Exception:
        # A logging problem must not replace the first native error.
        try:
            save_evidence(args.out, receipt)
        except Exception as exc:
            receipt["evidence_save_error"] = {"type": type(exc).__name__, "message": str(exc)}
        raise
    else:
        save_evidence(args.out, receipt)
    finally:
        receipt["native"]["elapsed_including_evidence_seconds"] = round(time.monotonic() - started, 6)
    need(receipt["native"]["elapsed_including_evidence_seconds"] <= NATIVE_SECONDS,
         "native authentication, captures, logging and cleanup exceeded 300 seconds")
    receipt["r3_status"] = "passed"
    receipt["phase"] = "sampled INIT"
    sampled.run(args, receipt, sampled_packages, owner)
    receipt["totals"] = {"frames_submitted": receipt["frames_submitted"] + receipt["sampled_init"]["frames_submitted"],
        "frames_captured": receipt["frames_captured"] + receipt["sampled_init"]["frames_captured"],
        "sessions": len(receipt["sessions"]) + len(receipt["sampled_init"]["sessions"]),
        "raw_capture_bytes": RAW_BYTES + sampled.RAW_BYTES}
    need(receipt["totals"] == {"frames_submitted": 12, "frames_captured": 12, "sessions": 7,
                               "raw_capture_bytes": 224231424}, "combined capture inventory differs")
    receipt["phase"] = "complete"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reader-receipt", type=Path, required=True)
    parser.add_argument("--revision", required=True)
    parser.add_argument("--dxc", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    args.reader_receipt, args.dxc, args.out = (path.resolve() for path in (args.reader_receipt, args.dxc, args.out))
    args.out.mkdir(parents=True, exist_ok=False)
    receipt = {"format": "nodewerk.retained-clothing-r3", "version": 1, "status": "stopped",
        "phase": "preparation", "sessions": [], "frames_submitted": 0, "frames_captured": 0,
        "capture_budget": FRAME_COUNT, "session_budget": 4, "raw_byte_budget": RAW_BYTES,
        "scope": "R3 selected two producers/two fragments at 512 square and ordinary FHD",
        "full_product_native_observation": False, "physical_performance_or_fidelity": False}
    try:
        run(args, receipt)
        receipt["status"] = "passed"
    except Exception as exc:
        receipt["failure"] = {"type": type(exc).__name__, "message": str(exc)}
    finally:
        try:
            save_evidence(args.out, receipt)
        except Exception as exc:
            receipt["status"] = "stopped"
            key = "evidence_save_error" if "failure" in receipt else "failure"
            receipt[key] = {"type": type(exc).__name__, "message": str(exc)}
    print(json.dumps({key: receipt.get(key) for key in ("status", "phase", "failure", "frames_submitted", "frames_captured")}))
    return int(receipt["status"] != "passed")


if __name__ == "__main__":
    raise SystemExit(main())
