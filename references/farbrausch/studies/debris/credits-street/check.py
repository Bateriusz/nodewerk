"""Portable, manual witness for this study; no GPU, assets, player or catalog writes."""
from copy import deepcopy
from hashlib import sha256
import json
from math import isfinite, isinf
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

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

    def primary(film, tick, x, y):
        # Record the stock primary on the actual renderer path. This scene's
        # reflection count is zero. Shading still executes without alteration.
        actual = film.renderer.shade
        owners = []

        def observed(hit, *args, **kwargs):
            owners.append(hit.object_id)
            return actual(hit, *args, **kwargs)

        with patch.object(film.renderer, "shade", observed):
            rgb, depth, camera = sample(film, tick, x, y)
        assert len(owners) == int(isfinite(depth))
        return (owners[0] if owners else None), rgb, depth, camera

    # These cube pixels cross the upper edge of the source aperture. Breaking
    # either its motion or the event phase changes geometry hits into misses.
    times = (offset, 352549, end-first-1)
    for tick, x, street in zip(times, (743, 652, 632),
                               ((1116, 988), (228, 996), (24, 1012)), strict=True):
        owner, rgb, depth, camera = primary(oracle, tick, x, 60)
        assert owner == "cube_1259" and isfinite(depth) and min(rgb) > 0
        assert isinf(sample(oracle, tick-offset, x, 60)[1])  # wrong local_start=0; still advances
        assert isinf(sample(oracle, 0, x, 60)[1])
        assert isinf(sample(wrong, tick, x, 60)[1])
        assert sample(oracle, tick, x, 59)[:2] == ([0.0]*3, float("inf"))
        assert primary(oracle, tick, *street)[0] == "street_13497_0_1"
        assert .44 < camera.vertical_tangent < .48

    # Source structural counts are independently fixed per copy, including the
    # house whose walls may stand behind its neighbors in the sampled picture.
    objects = oracle.scene.objects
    for house, count in (("ms01", 5), ("ms02", 11), ("ms03", 9), ("city", 10), ("ms05", 10)):
        for side in ("south", "north"):
            assert sum(n.startswith(f"{house}_{side}_") for n in objects) == count

    def without(prefix):
        changed = deepcopy(graph)
        root = changed.nodes["film"]
        z = json.loads(root.params["scene"][0])
        z["objects"] = [o for o in z["objects"] if not o["id"].startswith(prefix)]
        root.params["scene"] = [json.dumps(z)]
        return FrameOracle(changed, root)

    # Real architecture at left, right and center. Removing only its placement
    # exposes different, farther geometry or a miss, not the same painted pixel.
    for prefix, (x, y), front in (
            ("city_south_", (1145, 510), "city_south_18539"),
            ("ms01_south_", (1015, 375), "ms01_south_18133_2"),
            ("ms02_north_", (295, 460), "ms02_north_18822_3"),
            ("ms05_south_", (925, 555), "ms05_south_18138_4")):
        missing = without(prefix)
        for t in times:
            owner, rgb, depth, _ = primary(oracle, t, x, y)
            other, wrong_rgb, wrong_depth, _ = primary(missing, t, x, y)
            assert owner == front and owner != other and depth + .1 < wrong_depth and rgb != wrong_rgb
        if prefix == "ms02_north_":
            # The old sparse reconstruction showed the cube at this point.
            # Keep the new foreground wall and verify what it actually hides.
            assert primary(oracle, times[-1], 553, 60)[0] == "ms02_north_18820_5"
            assert primary(missing, times[-1], 553, 60)[0] == "cube_1259"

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
