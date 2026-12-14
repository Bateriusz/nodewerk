"""Disposable authored start003 source controls and FHD comparisons."""
from copy import deepcopy
import json
from pathlib import Path
import struct
import sys

HERE = Path(__file__).resolve()
sys.path[:0] = [str(HERE.parents[1]), str(HERE.parents[2])]

import nw03_compiler as compiler
import nw06_raster as raster
import nw20_composition as composition
import nw20_whole_film as whole
import production_distribution as shipping
import start003_actor_source as source
import start004_actor_native as actor
import start004_projection_native as history

ROOT = history.ROOT
EXTENT = (1920, 1080)
DIRECT = "direct"
MASTER = "master"
ACTIVE = (174541, 356582)
TICKS = {
    DIRECT: (174541, 349082, 349083, 356582),
    MASTER: (698166, 872707, 1876322, 1883821),
    "far-only": ACTIVE,
    "near-only": ACTIVE,
    "room-baseline": ACTIVE,
    "room-isolated": ACTIVE,
    "return-held": (ACTIVE[-1],),
}
ROLE_COUNTS = {name: source.ROLES for name in TICKS} | {MASTER: 185, "room-baseline": 34}
FRAME_COUNT = sum(map(len, TICKS.values()))
ROI = (584, 1376)


def source_path(directory, name):
    if name == MASTER:
        return directory / "source" / history.MASTER
    if name == DIRECT:
        return directory / "source" / source.SOURCE
    return directory / (name + ".nwgraph")


def write_document(path, document):
    path.write_bytes(compiler.emit_semantic_graph_text(document).encode("utf-8"))


def edit_motion(document, edit):
    scene = document.nodes["actor_scene"]
    motion = json.loads(scene.params["transforms"][0])
    edit(motion)
    scene.params["transforms"] = [json.dumps(motion, separators=(",", ":"))]


def isolate_motion(motion, room):
    right = raster.rotation(room.camera["euler_radians"], False)[0]
    translation = struct.unpack("<3f", struct.pack("<3f", *(24 * x for x in right)))
    motion["stages"].append({"scale": [1, 1, 1], "rotation_turns": [0, 0, 0],
                             "translation": list(translation), "tracks": []})


def hold_motion(motion):
    motion["windows"].pop()
    stage = motion["stages"][0]
    track = stage["tracks"][0]
    end = track["end_q16"]
    stage["rotation_turns"] = [x / 65536 for x in end]
    track["start_q16"] = [a - b for a, b in zip(track["start_q16"], end, strict=True)]
    track["end_q16"] = [0, 0, 0]


def prepare(directory, revision, tree):
    target = actor.current_target(revision, tree)
    shipping.stage_sources(ROOT, target, directory)
    master = source_path(directory, MASTER)
    direct = source_path(directory, DIRECT)
    source.need(history.sha(master.read_bytes()) == source.MASTER_SHA256, "twenty-cue master changed")
    authored = source.current_graph(direct.read_bytes())
    room = source.frozen_room()[source.SOURCE]
    source_path(directory, "room-baseline").write_bytes(room)
    room_raster = raster.read(history.parse(room, source.SOURCE))
    for name, lamp in (("far-only", "point_near"), ("near-only", "point")):
        variant = deepcopy(authored)
        variant.nodes[lamp].params["amplitude"] = ["0"]
        write_document(source_path(directory, name), variant)
    isolated = deepcopy(authored)
    edit_motion(isolated, lambda motion: isolate_motion(motion, room_raster))
    write_document(source_path(directory, "room-isolated"), isolated)
    held = deepcopy(authored)
    edit_motion(held, hold_motion)
    write_document(source_path(directory, "return-held"), held)
    return {path.relative_to(directory).as_posix(): history.sha(path.read_bytes())
            for path in sorted(directory.rglob("*")) if path.is_file()}


def selected_joins(film):
    source.need(len(film.clips) == 20 and film.end == film.score_end == 4712621
                and film.titles == () and film.credit is None, "wrong cue, score or title bounds")
    selected = tuple(film.clips[i] for i in source.OCCURRENCES)
    source.need(tuple((clip.start, clip.end, clip.local_start) for clip in selected) == source.CUTS
                and all(history.sha(clip.graph.encode()) == source.SOURCE_SHA256 for clip in selected),
                "wrong source or local origin in either start003 occurrence")
    source.need(tuple(next(clip.local_start + tick - clip.start for clip in selected
                           if clip.start <= tick < clip.end) for tick in TICKS[MASTER]) == TICKS[DIRECT],
                "wrong direct and linked sample mapping")


def count_preflight(directory):
    counts = {}
    for name in TICKS:
        graph = compiler.load_graph(source_path(directory, name))
        if name == MASTER:
            film = composition.read(graph)
            selected_joins(film)
            roles = whole.lower_program(graph, film, whole.overlay_atlas(film, EXTENT), EXTENT)[5]
        else:
            roles = raster.lower_program(graph, EXTENT).shaders
        counts[name] = len(roles)
    source.need(counts == ROLE_COUNTS and len(TICKS) == 7 and FRAME_COUNT == 17, "wrong frozen proof matrix")
    return counts


def rgb8_difference(left, right):
    x0, x1 = ROI
    width, height = EXTENT
    peak = changed = 0
    row = struct.Struct("<" + "4f" * (x1 - x0))
    with left.open("rb") as a, right.open("rb") as b:
        for y in range(height):
            position = (y * width + x0) * 16
            a.seek(position)
            b.seek(position)
            x, z = a.read(row.size), b.read(row.size)
            if x == z:
                continue
            lhs, rhs = row.unpack(x), row.unpack(z)
            for i in range(0, len(lhs), 4):
                if lhs[i:i + 3] == rhs[i:i + 3]:
                    continue
                delta = max(abs(round(lhs[j] * 255) - round(rhs[j] * 255)) for j in range(i, i + 3))
                peak = max(peak, delta)
                changed += delta >= 2
    return {"max_rgb8": peak, "pixels_ge_two": changed}


def check_frames(directory, frame_hashes):
    def frame(name, tick):
        return directory / name / f"tick_{tick}.rgba32f"

    source.need(frame_hashes[DIRECT] == frame_hashes[MASTER], "direct and linked presentation frames differ")
    source.need(frame_hashes["room-baseline"] == frame_hashes["room-isolated"], "isolated room frame changed")
    comparisons = {}
    for name, ticks in (("room-isolated", ACTIVE), ("near-only", ACTIVE), ("far-only", ACTIVE),
                        ("return-held", TICKS["return-held"])):
        comparisons[name] = [rgb8_difference(frame(DIRECT, tick), frame(name, tick)) for tick in ticks]
        source.need(all(row["max_rgb8"] >= 4 and row["pixels_ge_two"] >= 256 for row in comparisons[name]),
                    f"{name} did not distinguish active actor, separate lamp or wrong return")
    return {"frame_sha256": frame_hashes, "rgb8": comparisons}
