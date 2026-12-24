"""Portable display-output witnesses on the actual master-linked clothes child."""
from copy import deepcopy
import json
from math import isfinite
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / "tools"))

from film_screen_layers import apply_pixel
import nw03_compiler as compiler
from nw13_film import FrameOracle
import nw20_composition as composition
import nw20_whole_film as whole


def main():
    sample = ROOT / "samples/debris-village-study"
    master = compiler.load_graph(sample / "debris-village-study.nwgraph")
    film = composition.read(master)
    clip = film.clips[0]
    assert (clip.target, clip.start, clip.end, clip.local_start) == (
        "intro-clothes-01.nwgraph", 0, 705098, 0)
    assert film.clips[1].start == clip.end
    assert not any(t.start < clip.end and t.end > clip.start for t in film.titles)

    graph, issues = compiler.parse_graph_text(clip.graph, source_name=clip.target)
    assert graph is not None and not issues
    oracle = FrameOracle(graph, graph.nodes["film"])

    # This represents the previous color path; keep its first-beat hold.
    bare = deepcopy(graph)
    root = bare.nodes["film"]
    options = json.loads(root.params["production"][0])
    options["screen_layers"]["layers"] = options["screen_layers"]["layers"][:1]
    root.params["production"] = [json.dumps(options)]
    old = FrameOracle(bare, root)

    def pixel(renderer, tick, x, y):
        rgb, depth, camera = renderer.sample(tick, (x, y, x + 1, y + 1))
        return tuple(rgb[:3]), depth[0], camera

    # A rope crosses both adjacent rows in each shot. A no-op matte or an
    # asymmetric/off-by-one crop must fail even against a black background.
    for tick, x, outside, inside in ((14690, 1422, 1020, 1019),
                                     (235033, 387, 59, 60),
                                     (470065, 842, 1020, 1019)):
        rgb, depth, camera = pixel(old, tick, x, outside)
        assert min(rgb) > .04 and isfinite(depth)
        assert pixel(oracle, tick, x, outside) == ((0., 0., 0.), depth, camera)
        rgb, depth, camera = pixel(old, tick, x, inside)
        assert min(rgb) > .04 and isfinite(depth)
        assert pixel(oracle, tick, x, inside) == (rgb, depth, camera)

    for w, h in ((1920, 1080), (2560, 1440), (3840, 2160)):
        # The original release's selected 16:9 output; integer operations,
        # independent of the graph's Q16 bounds and the stock rasterizer.
        inner = 16 * h // (2 * 9)
        top, bottom = (h - inner) // 2, (h + inner) // 2
        for t in (0, 14689, 14690, 235032, 235033, 470064, 470065, clip.end - 1):
            for x in (0, w // 2, w - 1):
                for y in (0, top - 1, top, bottom - 1, bottom, h - 1):
                    rgb = (.75, .5, .25)
                    want = rgb if (t >= 14690 and top <= y < bottom) else (0., 0., 0.)
                    assert apply_pixel(oracle.scene.film_screen_layers, rgb, x, y, w, h, t) == want

        data, scratch, shaders, frame = whole.scene_program(
            clip, 0, 8, 100, (w, h), portable_scene=True)
        assert data and scratch and frame[0] == whole.select(0, clip.end, 0)
        assert [s.entry_point for s in shaders] == ["CSMain", "FilmPrepare", "FilmRefit"]
        hlsl = shaders[0].hlsl
        for a, b in ((0, top), (bottom, h)):
            assert f"pixel.x>=0u && pixel.x<{w}u && pixel.y>={a}u && pixel.y<{b}u" in hlsl

    print("Debris opening: exact master clip, three camera passes, CPU color and three shader apertures passed.")


if __name__ == "__main__":
    main()
