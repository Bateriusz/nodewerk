"""Portable, manual witness for this study; no GPU, assets, player or catalog writes."""
from copy import deepcopy
from hashlib import sha256
import json
from math import isfinite, isinf
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[4] / "tools"))

import nw03_compiler as compiler
from nw08_editor import GraphEditorSession
from nw08_studio import StudioApplication
from nw13_film import FrameOracle
import nw20_composition as composition
import nw20_whole_film as whole


def main():
    path = HERE / "credits-street.nwgraph"
    graph = compiler.load_graph(path)
    oracle = FrameOracle(graph, graph.nodes["film"])

    def boundary(beat):
        return (beat * 8 * 1687 * 48000 + 44100 - 1) // 44100

    first, join, end = map(boundary, (32, 48, 64))
    assert (first, join, end) == (470065, 705098, 940130)
    offset = join - first
    assert oracle.scene.duration_ticks == end-first

    frozen = deepcopy(graph)
    root = frozen.nodes["film"]
    raw = json.loads(root.params["scene"][0])
    cube = next(obj for obj in raw["objects"] if obj["id"] == "cube_1259")
    del cube["tracks"]
    root.params["scene"] = [json.dumps(raw)]
    wrong = FrameOracle(frozen, root)

    def sample(film, tick, x, y):
        rgb, depth, camera = film.sample(tick, (x, y, x+1, y+1))
        return rgb[:3], depth[0], camera

    # These cube pixels cross the upper edge of the source aperture. Breaking
    # either its motion or the event phase changes geometry hits into misses.
    for tick, x in [(offset, 743), (352549, 652), (end-first-1, 553)]:
        rgb, depth, camera = sample(oracle, tick, x, 60)
        assert isfinite(depth) and min(rgb) > 0
        assert isinf(sample(oracle, tick-offset, x, 60)[1])  # wrong local_start=0; still advances
        assert isinf(sample(oracle, 0, x, 60)[1])
        assert isinf(sample(wrong, tick, x, 60)[1])
        assert sample(oracle, tick, x, 59)[:2] == ([0.0]*3, float("inf"))
        assert isfinite(sample(oracle, tick, 960, 1000)[1])
        assert .44 < camera.vertical_tangent < .48

    # Deleting each real parent placement changes only that copy. The far
    # nonuniform, half-turned instance is not a second copy of the near pose.
    for prefix, (x, y) in [("city_south_", (1145, 510)), ("city_north_", (995, 735))]:
        without = deepcopy(graph)
        root = without.nodes["film"]
        source_scene = json.loads(root.params["scene"][0])
        removed = [item for item in source_scene["objects"] if item["id"].startswith(prefix)]
        assert len(removed) == 10
        source_scene["objects"] = [item for item in source_scene["objects"] if item not in removed]
        root.params["scene"] = [json.dumps(source_scene)]
        missing = FrameOracle(without, root)
        for t in (offset, 352549, end-first-1):
            rgb, depth, _ = sample(oracle, t, x, y)
            wrong_rgb, wrong_depth, _ = sample(missing, t, x, y)
            assert isfinite(depth) and depth + .1 < wrong_depth and rgb != wrong_rgb

    def read(name, suffix):
        assert name == path.name and suffix == path.suffix
        return path.read_bytes()

    name, source, child_end, hashes = composition._linked_graph(read, path.name, 1920, 1080)
    assert child_end == end-first and hashes == {"graph": sha256(path.read_bytes()).hexdigest()}
    clip = composition.Clip("event55", "Event 55", name, join, end, offset, source, hashes)
    for extent in ((1920, 1080), (2560, 1440), (3840, 2160)):
        data, scratch, shaders, frame = whole.scene_program(clip, 0, 8, 100, extent, portable_scene=True)
        assert data and scratch and [s.entry_point for s in shaders] == ["CSMain", "FilmPrepare", "FilmRefit"]
        assert frame[0] == whole.select(join, end, offset)
        assert len({s.hlsl_sha256 for s in shaders}) == 3

    with TemporaryDirectory() as tmp:
        session = GraphEditorSession.open(path)
        # Use the actual Studio command and editor transaction; no display device.
        app = StudioApplication(session=session, pipeline=SimpleNamespace(apply_edit=lambda value: value))
        original = session.parameter("film", "production")[0]
        before = session.semantic_digest
        options = json.loads(original)
        options["camera_optics"]["layers"][0]["amplitude"] = [0, 0, 0]
        assert app.set_parameter("film", "production", [json.dumps(options)]).valid
        saved = session.save(Path(tmp) / path.name)
        assert GraphEditorSession.open(saved).semantic_digest == session.semantic_digest != before
        assert app.undo().valid and session.semantic_digest == before
        assert session.parameter("film", "production")[0] == original
    print("Debris credits-street: CPU visibility/negative controls, three linked source profiles, Studio round trip passed.")


if __name__ == "__main__":
    main()
