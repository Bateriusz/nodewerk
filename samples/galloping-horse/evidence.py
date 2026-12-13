"""Reproduce reduced-raster stills and continuous poses with Nodewerk's existing CPU renderer.

No animation, lighting, image synthesis or renderer is implemented here. This is
inspection only, not a component of the demo or a substitute for native evidence.
Pillow is used strictly to encode the pixels produced by nodewerk.
"""
import argparse
import hashlib
import json
import multiprocessing
import os
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
REPO = Path(os.environ.get("NODEWERK_ROOT", HERE.parents[1])).resolve()
sys.path.insert(0, str(REPO / "tools"))
import nw03_compiler as compiler
import nw13_film
import nw13_production
import nw13_render
from PIL import Image, ImageDraw

RATE = 48000
# Real consecutive sample ticks, not interpolation of generated still images.
MOTION = (("stand", 2.3, 10), ("walk", 11.0, 22), ("trot", 29.0, 18),
          ("canter", 41.0, 18), ("gallop", 48.0, 18))
TRANSITIONS = (("walk-trot", 21.0, 27), ("canter-gallop", 43.0, 27))
STILLS = (("neutral", 2.4), ("trot-three-quarter", 25.0),
          ("front", 94.0), ("rear", 116.0), ("gallop-gather", 48.0),
          ("gallop-extend", 48.28), ("last-light", 242.0))
_renderers = {}


def setup(graph, output):
    global model, settings, film, directory
    directory = Path(output)
    graph = compiler.load_graph(graph)
    root = compiler._reachable_shader_roots(graph)[0]
    film = nw13_film.admit_film(graph, root)[0]
    model, _, _, _, settings, _ = film


def draw(job):
    name, tick, (w, h) = job
    if (w, h) not in _renderers:
        s = settings["rendering"]
        _renderers[w, h] = nw13_render.Renderer(
            film[3], model, width=w, height=h, production_resources=True,
            **{k: s[k] for k in ("max_steps", "samples", "epsilon", "max_distance",
                                "shadows", "reflection_bounces", "miss_radiance")})
    renderer = _renderers[w, h]
    pixels, _ = renderer.render(tick)
    pixels = nw13_production._tone_image(settings, pixels, w, h)
    rgb = bytes(int(min(1.0, max(0.0, pixels[i + channel])) * 255 + .5)
                for i in range(0, len(pixels), 4) for channel in range(3))
    Image.frombytes("RGB", (w, h), rgb).save(directory / f"{name}.png")
    renderer.objects_by_tick.clear()
    return {"name": name, "tick": tick, "raster": [w, h], "rgb8_sha256": hashlib.sha256(rgb).hexdigest()}


def generate(args):
    out = args.output.resolve()
    out.mkdir(parents=True, exist_ok=True)
    stills = () if args.transitions else STILLS
    arcs = TRANSITIONS if args.transitions else MOTION
    jobs = [(name, round(t * RATE), (320, 180)) for name, t in stills]
    motion = []
    for name, t, frames in arcs:
        for i in range(frames):
            key = f"{name}-{i:03d}"
            motion.append((name, key))
            jobs.append((key, round(t * RATE) + i * 4000, (128, 72)))
    with multiprocessing.Pool(args.jobs, initializer=setup, initargs=(args.clip, out)) as pool:
        receipts = list(pool.imap_unordered(draw, jobs))
    sheet = Image.new("RGB", (640, 4 * (180 + 18)), (25, 30, 30))
    pen = ImageDraw.Draw(sheet)
    for i, (name, t) in enumerate(stills):
        x, y = (i % 2)*320, (i // 2)*198
        with Image.open(out / (name+".png")) as img:
            sheet.paste(img, (x, y))
        pen.text((x+4, y+182), f"{name} | {t:.2f} s", fill="white")
    if stills:
        sheet.save(out / "views.png")
    sequence = []
    for gait, name in motion:
        frame = Image.new("RGB", (256, 166), (25, 30, 30))
        with Image.open(out / (name+".png")) as img:
            frame.paste(img.resize((256, 144), Image.Resampling.NEAREST), (0, 0))
        ImageDraw.Draw(frame).text((4, 148), gait.upper()+"   |   CPU reference, 128 x 72, 12 fps", fill="white")
        sequence.append(frame)
    sequence[0].save(out / ("transitions.gif" if args.transitions else "five-gaits.gif"), save_all=True, append_images=sequence[1:],
                     duration=[80 if i%3 else 90 for i in range(len(sequence))], loop=0, disposal=2)
    receipt = {"source": "nw13_render.Renderer + nw13_production._tone_image",
               "frame_timing": "12 actual poses/second within each labelled gait; cuts between gaits",
               "graph_sha256": hashlib.sha256(args.clip.read_bytes()).hexdigest(),
               "frames": sorted(receipts, key=lambda x: x["name"])}
    (out/("transition-receipt.json" if args.transitions else "capture-receipt.json")).write_text(json.dumps(receipt, indent=2)+"\n", encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--clip", required=True, type=Path, help="editable clip imported from the staged project")
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--jobs", default=1, type=int)
    parser.add_argument("--transitions", action="store_true", help="render continuous walk/trot and canter/gallop transition excerpts")
    generate(parser.parse_args())
