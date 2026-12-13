"""Stage the closed editable project; optionally inspect its actual graph and contacts.

The graph, linked editable scene, choreography and geometry are source files, not generated
by the build. Stock NW-24 score blocks are copied verbatim from the repository.
"""
import argparse
import hashlib
import itertools
import json
import math
import os
from pathlib import Path
import shutil
import statistics
import sys

HERE = Path(__file__).resolve().parent
REPO = Path(os.environ.get("NODEWERK_ROOT", HERE.parents[1])).resolve()
sys.path.insert(0, str(REPO / "tools"))
GRAPH = "galloping-horse.nwgraph"
CLIP = "prairie.nwgraph"
MANIFEST = "galloping_horse.song.json"
SCORE_DIR = REPO / "productions" / "nw24" / "score"
SCORE = "e47a38f46f6c90cc404092eb0e7cea21aa4efa0a17c6d9a2cd156d5f9facbc99"
FRAMES = 11717632


def source_files(folder):
    manifest = json.loads((folder / MANIFEST).read_text(encoding="utf-8"))
    # Never use an arbitrary filename from a source manifest as a copy target.
    blocks = manifest["blocks"]
    if blocks != [f"sopho-b-control-{i:02d}.json" for i in range(11)]:
        raise ValueError("the NW-24 release block closure does not match the reviewed manifest")
    return [MANIFEST, *blocks]


def stage(folder):
    # Accept only new directories: do not overwrite a working artist's source
    # or delete stale files by guessing which copy they meant to preserve.
    folder.mkdir(parents=True, exist_ok=False)
    score_folder = HERE if (HERE / MANIFEST).is_file() else SCORE_DIR
    # Keep the distribution closure explicit even when staging from a
    # separately extracted, editable archive. A modified manifest must not
    # be able to copy an arbitrary sibling file, or follow a directory link.
    delivery = json.loads((HERE / "delivery.json").read_text(encoding="utf-8"))
    roles = {
        "children": {"prairie.nwgraph", "prairie-grass-sea.nwgraph",
                     "prairie-cloudburst.nwgraph", "prairie-cloudburst-final.nwgraph", "prairie-moon-run.nwgraph"},
        "titles": set(),
        "docs": {"PROMPT.md", "README.md", "VERIFICATION.md"},
        "tools": {"sample.py", "build.ps1", "evidence.py", "verify_edit.py",
                  "proofs_test.py", "verify-build-root.ps1", "horse_motion.py"},
        "evidence": {"storyboard.json", "contacts.json", "evidence/views.png", "evidence/five-gaits.gif",
                     "evidence/transitions.gif", "evidence/transition-receipt.json",
                     "evidence/capture-receipt.json", "evidence/locomotion.json", "evidence/studio-edit.json"},
    }
    if set(delivery) != {"version", *roles} or delivery["version"] != 1 or any(
        not isinstance(delivery[k], list) or set(delivery[k]) != expected or len(delivery[k]) != len(expected)
        for k, expected in roles.items()
    ):
        raise ValueError("the editable release manifest differs from the reviewed source closure")
    for name in [GRAPH, "delivery.json", *(n for role in roles.values() for n in sorted(role))]:
        rel = Path(name)
        if any((HERE / r).is_symlink() for r in (rel, *rel.parents) if r != Path(".")):
            raise ValueError(f"linked sample dependency: {name}")
        target = folder / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(HERE / rel, target)
    for name in source_files(score_folder):
        shutil.copyfile(score_folder / name, folder / name)
    print(folder / GRAPH)


def inspect_project(folder):
    import nw03_compiler as compiler
    import nw13_scene
    import nw13_film
    import nw20_composition

    film = nw20_composition.read(compiler.load_graph(folder/GRAPH))
    score = hashlib.sha256(film.score).hexdigest()
    if score != SCORE or (film.rate, film.score_end, film.end) != (48000, FRAMES, FRAMES):
        raise ValueError("unexpected NW-24 score, sample clock or end")
    board = json.loads((folder / "storyboard.json").read_text(encoding="utf-8"))["chapters"]
    clip_names = list(dict.fromkeys(c["clip"] for c in board))
    if len(clip_names) != len(film.clips) or not film.clips or film.clips[0].start != 0 or film.clips[-1].end != FRAMES:
        raise ValueError("the editable reel does not span the soundtrack")
    scenes = []
    field_nodes = []
    for name, clip in zip(clip_names, film.clips, strict=True):
        child = compiler.load_graph(folder / name)
        linked_child = compiler.parse_graph_text(clip.graph, source_name=str(folder / name))[0]
        if child.semantic_digest() != linked_child.semantic_digest():
            raise ValueError(f"{name} is not the child embedded in the exported reel")
        roots = compiler._reachable_shader_roots(child)
        if len(roots) != 1:
            raise ValueError(f"{name} must have one render root")
        admitted, _, _ = nw13_film.admit_film(child, roots[0])
        prepared, _, _, scene, _, _ = admitted
        scenes.append((clip, scene))
        definitions = nw13_film.geometry_dag.postorder(prepared.root, lambda n: n.get("children", ()), id)
        # Keep the actual immutable recipes used by the stock renderer; the
        # measurement never fits new shapes to the authored transforms.
        field_nodes.append({node["id"]: node for node in definitions})
        source_start, source_end = clip.local_start, clip.local_start + clip.end - clip.start
        expected = [(c["start_tick"] - clip.start + source_start,
                     c["end_tick"] - clip.start + source_start) for c in board if c["clip"] == name]
        windows = [(s.start_tick,s.end_tick) for s in scene.shots
                   if source_start <= s.start_tick < s.end_tick <= source_end]
        if not expected or (expected[0][0], expected[-1][1]) != (source_start, source_end) or expected != windows:
            raise ValueError(f"edit decision list and {name} disagree")
    if len(board) != 16 or {c["gait"] for c in board} != {"stand","walk","trot","canter","gallop"}:
        raise ValueError("the film must show the five gaits across the 16 authored shots")
    offsets = []
    last = 0.0
    for clip, scene in scenes:
        here = nw13_scene.object_world_position(scene, "ribcage", clip.local_start)[0]
        offsets.append(last - here)
        last = nw13_scene.object_world_position(scene, "ribcage", clip.end-clip.start+clip.local_start)[0] + offsets[-1]
    def foot(leg, t):
        i = next(i for i, (c, _) in enumerate(scenes) if c.start <= t < c.end or t == c.end == FRAMES)
        clip, scene = scenes[i]
        x, y, z = nw13_scene.object_world_position(scene, leg + "_hoof", t - clip.start + clip.local_start)
        return x + offsets[i], y, z
    contacts = json.loads((folder / "contacts.json").read_text(encoding="utf-8"))["contacts"]
    if set(contacts) != {"LH", "RH", "LF", "RF"}:
        raise ValueError("missing limb")
    records, heights = [], []
    for leg, intervals in contacts.items():
        prev = -1
        for event in intervals:
            a, b = event["touch"], event["release"]
            if not prev <= a < b <= FRAMES:
                raise ValueError(f"{leg} contact intervals overlap or are out of range")
            prev = b
            # Join observations in the same authored ground-space, including
            # contacts that cross an editorial cut into a rebased child.
            points = [foot(leg, a + (b-a)*i//8) for i in range(9)]
            # Origins lie at the centre of each hoof, not the sole. Measure
            # horizontal travel in the ground plane without body-relative drift.
            drift = max(math.hypot(u[0]-v[0], u[2]-v[2]) for u, v in itertools.combinations(points, 2))
            records.append(drift)
            heights.extend(p[1] for p in points)
    if max(records) >= .05:
        raise ValueError(f"a physical stance slides by {max(records):.5f} world metres")
    # Verify an ordinary run of two complete gallop strides after the entry.
    # Require both four distinct touchdowns and a measurable interval with all
    # four soles above ground based on actual authoring-world transforms.
    lefts = [x["touch"] for x in contacts["LH"] if x["gait"] == "gallop" and x["touch"] > 46*48000]
    if len(lefts) < 3:
        raise ValueError("two complete gallop strides must be present in the contact record")
    flights = []
    for start, end in zip(lefts[:2], lefts[1:3]):
        falls = sorted((e["touch"], leg) for leg, ev in contacts.items() for e in ev if start <= e["touch"] < end)
        if [leg for _, leg in falls] != ["LH", "RH", "LF", "RF"] or len(set(t for t, _ in falls)) != 4:
            raise ValueError("gallop lacks four separated contacts")
        clear = [start+(end-start)*i//80 for i in range(80) if all(
            foot(leg, start+(end-start)*i//80)[1] > .085 for leg in contacts)]
        if not clear:
            raise ValueError("no gathered suspension in the actual gallop rig")
        flights.append({"begin": start,"end": end,"footfalls": falls,"suspension_observed_at": clear[len(clear)//2]})
    # Measure shoulder travel relative to the body, not the horse travelling
    # across the prairie. A fixed pivot can pass every distal stance check.
    trot = next(v for v in board if v["gait"] == "trot")
    begin, finish = 25 * film.rate, 27 * film.rate
    if not trot["start_tick"] <= begin < finish < trot["end_tick"]:
        raise ValueError("the side-trot witness does not show the authored trot")
    clip, scene = next((c, s) for c, s in scenes if c.start <= begin and finish < c.end)
    slide = {}
    for leg in ("LF", "RF"):
        part = scene.objects[leg + "_upper"]
        sockets = [part.local_matrix(t - clip.start + clip.local_start)[0][3]
                   for t in range(begin, finish + 1, film.rate // 48)]
        slide[leg] = max(sockets) - min(sockets)
        if slide[leg] < .025:
            raise ValueError(f"{leg} lacks the authored fore-aft shoulder translation during trot")
    import horse_motion
    ground_and_speed = horse_motion.verify_motion(scenes, board, contacts, field_nodes)
    articulation = {
        name: horse_motion.verify_forelimbs(sc, contacts, clip.start+96, clip.end-96,
                                           global_origin=clip.start-clip.local_start)
        for name, (clip, sc) in zip(clip_names, scenes, strict=True)
    }
    for leg in ("LF", "RF"):
        seen = {gait for act in articulation.values() for gait in act[leg]}
        if seen != {"walk", "trot", "canter", "gallop"}:
            raise ValueError(f"{leg} lacks the complete motion articulation witnesses")

    return {"graph_digest": film.digest, "score_sha256": score, "rate": film.rate, "end": film.end,
            "ground_and_speed": ground_and_speed, "forelimb_articulation": articulation,
            "forelimb_act_boundaries": horse_motion.verify_forelimb_act_boundaries(scenes),
            "camera_shots": len(board), "children": clip_names, "scene_objects": [len(s.objects) for c,s in scenes], "stances": len(records),
            "stance_samples": 9*len(records), "worst_horizontal_metres": max(records),
            "p95_horizontal_metres": statistics.quantiles(records, n=20)[18],
            "stance_centre_height_range": [min(heights), max(heights)],
            "trot_shoulder_travel_metres": slide, "trot_ticks": [begin, finish], "gallop": flights}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    for action in ("stage", "inspect"):
        sub.add_parser(action).add_argument("folder", type=Path)
    args = parser.parse_args()
    if args.action == "stage":
        stage(args.folder)
    else:
        print(json.dumps(inspect_project(args.folder), indent=2))


if __name__ == "__main__":
    main()
