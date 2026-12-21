"""Source camera/road and ordinary three-cue linkage control; no shipping edits."""
if not __debug__:
    raise SystemExit("Debris Event 52 proof requires assertions; disable -O and PYTHONOPTIMIZE.")

from copy import deepcopy
from hashlib import sha256
import json
from math import isfinite, isinf
from pathlib import Path
import runpy
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[4]
sys.path.insert(0, str(REPO / "tools"))

import audio_song
import nw03_compiler as compiler
from nw08_editor import GraphEditorSession
from nw08_studio import StudioApplication
import nw13_audio
from nw13_film import FrameOracle
import nw20_composition as composition
import nw20_whole_film as whole

PATH = HERE / "visuals-02.nwgraph"
PREFIX = runpy.run_path(str(HERE.parent / "check-linked-prefix.py"))


def source_clock(beat):
    return (beat * 8 * 1687 * 48000 + 44100 - 1) // 44100


def visible_scene():
    graph = compiler.load_graph(PATH)
    root = graph.nodes["film"]
    oracle = FrameOracle(graph, root)
    wrong = deepcopy(graph)
    wrong_root = wrong.nodes["film"]
    scene = json.loads(wrong_root.params["scene"][0])
    donor_graph = compiler.load_graph(HERE.parent / "credits-street" / "credits-street.nwgraph")
    donor_scene = json.loads(donor_graph.nodes["film"].params["scene"][0])
    road_objects = [o for o in scene["objects"] if o["id"].startswith("street_13497_")]
    house_objects = [o for o in scene["objects"] if o["id"].startswith("ms02_south_")]
    donor_house = [o for o in donor_scene["objects"] if o["id"].startswith("ms02_south_")]
    assert len(house_objects) == 11 and house_objects == donor_house
    assert len(scene["objects"]) == 15 and len(road_objects) == 4 and len(scene["lights"]) == 1
    assert {o["transform"]["position"][1] for o in road_objects} == {-0.1015625}
    assert scene["lights"][0]["position"] == [-1.3125, 1.65625, -0.5625]
    for obj in house_objects:
        section = obj["geometry"]
        assert graph.nodes[section].operator_key == donor_graph.nodes[section].operator_key
        assert graph.nodes[section].params == donor_graph.nodes[section].params
    owners = {"owner_12256", "owner_31512"}
    assert {o["material"] for o in house_objects} == owners
    assert [m for m in scene["materials"] if m["id"] in owners] == [
        m for m in donor_scene["materials"] if m["id"] in owners]
    assert set(json.loads(root.params["production"][0])["point_shadow_casters"]["exclude"]) == {
        o["id"] for o in road_objects}

    removed = deepcopy(graph)
    removed_root = removed.nodes["film"]
    reduced = deepcopy(scene)
    reduced["objects"] = [o for o in reduced["objects"] if o["id"].startswith("street_13497_")]
    removed_root.params["scene"] = [json.dumps(reduced)]
    old_road = FrameOracle(removed, removed_root)
    for obj in road_objects:
        obj["transform"]["position"][1] += .25/32  # the Event 55 parent, not Event 52
    wrong_root.params["scene"] = [json.dumps(scene)]
    omission = FrameOracle(wrong, wrong_root)

    def primary(film, t, x, y):
        names = []
        actual = film.renderer.shade
        def observe(hit, *args, **kwargs):
            names.append(hit.object_id)
            return actual(hit, *args, **kwargs)
        with patch.object(film.renderer, "shade", observe):
            rgb, depth, camera = film.sample(t, (x, y, x+1, y+1))
        assert len(names) == int(isfinite(depth[0]))
        return names[0] if names else None, tuple(rgb[:3]), depth[0], camera

    roof_depths = []
    for t, tangent in ((0, .5), (235032, 8/17), (470064, 4/9)):
        owner, rgb, depth, camera = primary(oracle, t, 960, 540)
        prior = primary(old_road, t, 960, 540)
        wrong_depth = primary(omission, t, 960, 540)[2]
        assert owner == "street_13497_1_0" and (owner, rgb, depth) == prior[:3]
        assert isfinite(wrong_depth) and depth - wrong_depth > .01
        assert min(rgb) > 0 and abs(camera.vertical_tangent - tangent) < 2**-20
        for (x,y), expected in (
                ((960,900), "ms02_south_18823_8"),
                ((1320,800), "ms02_south_18821_1"),
                ((1680,1010), "ms02_south_18857_10")):
            hit = primary(oracle, t, x, y)
            without = primary(old_road, t, x, y)
            assert hit[0] == expected and without[0].startswith("street_13497_")
            assert isfinite(hit[2]) and isfinite(without[2]) and without[2] - hit[2] > 1
            assert hit[1] != without[1]
            if x == 960:
                roof_depths.append(hit[2])
        assert isfinite(primary(oracle, t, 960, 1019)[2])
        outside = primary(oracle, t, 960, 1020)
        assert outside[:3] == (None, (0.,0.,0.), float("inf"))
    assert roof_depths[0] < roof_depths[1] < roof_depths[2], roof_depths
    print(json.dumps({"roof_depths": roof_depths, "shot_ticks": [0,235032,470064]}))


def link_check(folder):
    master, text, join, credits_end, event55_start, clock_sha = PREFIX["make_prefix"](folder)
    assert (join, credits_end, event55_start) == (705098, 940130, 235033)
    end = source_clock(96)
    assert end == 1410195
    (folder / PATH.name).write_bytes(PATH.read_bytes())
    clock_path = folder / "test-clock.song.json"
    clock = json.loads(clock_path.read_bytes())
    clock["duration_ticks"] = end
    clock_path.write_text(json.dumps(clock, sort_keys=True), encoding="utf-8")
    nwas = nw13_audio.compile_to_nwas(clock)
    assert audio_song.decode_song(nwas)["duration_ticks"] == end
    assert text.count(clock_sha) == 1 and text.count("input clips event55.out") == 1
    text = text.replace(clock_sha, sha256(nwas).hexdigest()).replace("input clips event55.out", "input clips event52.out")
    text += f'''node event52 nw.film.clip@1.0.0 frequency=initialization residency=logical
  param duration {end - credits_end}
  param local_start 0
  param label "Source visuals beats 64-96"
  param production {PATH.name}
  input previous event55.out
'''
    master.write_text(text, encoding="utf-8")
    code, cli = PREFIX["validate_cli"](master)
    assert not code and cli["composition"] == {"clips":3,"titles":0,"score_end":end,"presentation_end":end}, cli
    graph = compiler.load_graph(master)
    film = composition.read(graph)
    expected = ((0, join, 0), (join, credits_end, event55_start), (credits_end, end, 0))
    assert tuple((c.start,c.end,c.local_start) for c in film.clips) == expected
    assert film.clips[-1].sources == {"graph":sha256(PATH.read_bytes()).hexdigest()}
    for extent in PREFIX["PROFILES"]:
        atlas = whole.overlay_atlas(film, extent)
        _, params, _, frame, _, shaders, scratch = whole.lower_program(graph, film, atlas, extent)
        blocks = PREFIX["cue_blocks"](frame)
        assert tuple(PREFIX["operands"](b[0]) for b in blocks) == expected
        assert len(shaders) == 10 and scratch
        for ordinal, block in enumerate(blocks):
            PREFIX["verify_dispatches"](block, shaders, ordinal, 16+ordinal)
        table, = (p for p in params if p.parameter_id == 18 and p.type == "film_scene_v1")
        print(json.dumps({"extent": extent,"ranges":expected,"roles":len(shaders),
                          "event52_table_sha256":sha256(table.value).hexdigest()}))
    # Owner A starts exactly after B's half-open end; any tail clipping or
    # whole-film scope change is outside this disposable composition.


def studio_round_trip(folder):
    session = GraphEditorSession.open(PATH)
    app = StudioApplication(session=session,pipeline=SimpleNamespace(apply_edit=lambda value:value))
    original = session.parameter("film","scene")[0]
    digest = session.semantic_digest
    scene = json.loads(original)
    scene["lights"][0]["intensity"] = 1.75
    assert app.set_parameter("film","scene",[json.dumps(scene)]).valid
    saved = session.save(folder/"studio-visuals-02.nwgraph")
    assert GraphEditorSession.open(saved).semantic_digest == session.semantic_digest != digest
    assert app.undo().valid and session.semantic_digest == digest
    assert session.parameter("film","scene")[0] == original


def main():
    code, result = PREFIX["validate_cli"](PATH)
    assert not code and result["valid"], result
    visible_scene()
    with TemporaryDirectory(prefix="debris-event52-") as tmp:
        folder = Path(tmp)
        link_check(folder)
        studio_round_trip(folder)
    print("PASS: stock CLI and three-link source lowering at FHD/QHD/UHD; Event 52 facade occlusion, road, camera and Studio controls.")


if __name__ == "__main__":
    main()
