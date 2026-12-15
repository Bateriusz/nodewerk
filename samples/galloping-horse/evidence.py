"""Render proof pixels from the authoritative Studio children, without a second demo renderer."""
import argparse
import hashlib
import importlib.util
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

RATE = 48000
STILL_EXTENT = (192, 108)
MOTION_EXTENT = (112, 63)
SHEET_LABEL = 20
# A full moving cycle for each gait plus two editorial/gait transitions.
MOTION = (("stand", 2.3, 10), ("walk", 11.0, 15), ("trot", 29.0, 13),
          ("canter", 41.0, 13), ("gallop", 48.0, 14))
TRANSITIONS = (("walk-trot", 21.3, 17), ("trot-canter", 39.05, 24), ("canter-gallop", 43.1, 21))
STILLS = (("before-the-hoof", 4.65), ("ground-level-walk", 11.0),
          ("trot", 29), ("lead-change", 41), ("first-run", 46.94375), ("draw", 75.0),
          ("fritillary", 91.75), ("cottonwood", 116), ("high-kettle", 127),
          ("gust-front", 139), ("wet-coat", 175), ("cloudburst", 190),
          ("rising-moon", 223.0), ("crossing", 232.2), ("night-grass", 238.0), ("breathing-dark", 243.0))
_renderers = {}


def setup(graph, output):
    global model, settings, film, directory
    directory = Path(output)
    graph = compiler.load_graph(graph)
    root = compiler._reachable_shader_roots(graph)[0]
    film = nw13_film.admit_film(graph, root)[0]
    model, _, _, _, settings, _ = film
    _renderers.clear()


def draw(job):
    from PIL import Image
    name, tick, (w, h) = job
    if (w, h) not in _renderers:
        s = settings["rendering"]
        _renderers[w, h] = nw13_render.Renderer(
            film[3], model, width=w, height=h, production_resources=True,
            **{k: s[k] for k in ("max_steps", "samples", "epsilon", "max_distance",
                                "shadows", "reflection_bounces", "miss_radiance")})
    renderer = _renderers[w, h]
    import film_effects
    spans = film[3].film_lanes[2] if film[3].film_lanes else {}
    gain = {name: (1.0 if film_effects.active(spans.get(name), tick) else 0.0)
            for name in film[3].lights}
    pixels, _ = renderer.render(tick, light_gain=gain)
    pixels = nw13_production._tone_image(settings, pixels, w, h)
    rgb = bytes(int(min(1.0, max(0.0, pixels[i + channel])) * 255 + .5)
                for i in range(0, len(pixels), 4) for channel in range(3))
    Image.frombytes("RGB", (w, h), rgb).save(directory / f"{name}.png")
    renderer.objects_by_tick.clear()
    return {"name": name, "clip_tick": tick, "raster": [w, h],
            "rgb8_sha256": hashlib.sha256(rgb).hexdigest()}


def verified_artifact_hashes(out, records, stills, motion, transitions):
    # Round-trip the saved sheet. The per-shot raw-pixel receipt must describe
    # what the viewer will actually see, not merely an intermediate draw.
    from PIL import Image
    by_name = {r["name"]: r for r in records}
    files = []
    if stills:
        with Image.open(out / "views.png") as sheet:
            w, h = STILL_EXTENT
            if sheet.size != (4*w, 4*(h+SHEET_LABEL)):
                raise ValueError("unexpected proof sheet raster")
            for i, (name, _) in enumerate(stills):
                x, y = (i%4)*w, (i//4)*(h+SHEET_LABEL)
                rgba = sheet.crop((x,y,x+w,y+h)).convert("RGB").tobytes()
                if hashlib.sha256(rgba).hexdigest() != by_name[name]["rgb8_sha256"]:
                    raise ValueError(f"{name}: stored sheet disagrees with renderer")
        files.append("views.png")
    if motion:
        files.append("transitions.gif" if transitions else "five-gaits.gif")
    return {f: hashlib.sha256((out / f).read_bytes()).hexdigest() for f in files}


def generate(args):
    from PIL import Image, ImageDraw
    import nw20_composition
    spec = importlib.util.spec_from_file_location("nw27_sample_exact", HERE / "sample.py")
    sample = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(sample)
    root = args.graph.resolve().parent
    graph = compiler.load_graph(args.graph)
    composition = nw20_composition.read(graph)
    board = json.loads((root / "storyboard.json").read_text(encoding="utf-8"))["chapters"]
    children = list(dict.fromkeys(x["clip"] for x in board))
    if len(children) != len(composition.clips) or hashlib.sha256(composition.score).hexdigest() != sample.SCORE:
        raise ValueError("the editable reel's visual/audio bindings do not match")
    out = args.output.resolve()
    out.mkdir(parents=True, exist_ok=True)
    stills = STILLS if not args.transitions else ()
    arcs = () if args.stills_only else TRANSITIONS if args.transitions else MOTION
    jobs = [(name, round(t * RATE), STILL_EXTENT) for name, t in stills]
    motion = []
    for name, t, frames in arcs:
        for i in range(frames):
            key = f"{name}-{i:03d}"
            motion.append((name, key))
            jobs.append((key, round(t * RATE) + i * 4000, MOTION_EXTENT))
    receipts = []
    hashes = {}
    for child, clip in zip(children, composition.clips, strict=True):
        path = root / child
        own = compiler.load_graph(path)
        doc, _ = compiler.parse_graph_text(clip.graph, source_name=str(path))
        if doc.semantic_digest() != own.semantic_digest():
            raise ValueError(f"{child}: direct source differs from the composed clip")
        hashes[child] = hashlib.sha256(path.read_bytes()).hexdigest()
        local = [(name, t - clip.start + clip.local_start, wh) for name, t, wh in jobs if clip.start <= t < clip.end]
        if not local:
            continue
        with multiprocessing.Pool(args.jobs, initializer=setup, initargs=(path, out)) as pool:
            for record in pool.imap_unordered(draw, local):
                receipts.append(dict(record, clip=child, global_tick=clip.start - clip.local_start + record["clip_tick"]))
    if len(receipts) != len(jobs):
        raise ValueError("a requested frame fell outside the real film")
    if stills:
        w, h = STILL_EXTENT
        bar = SHEET_LABEL
        sheet = Image.new("RGB", (w*4, (h+bar)*4), (23, 24, 23))
        pen = ImageDraw.Draw(sheet)
        for i, (name, t) in enumerate(stills):
            x, y = (i%4)*w, (i//4)*(h+bar)
            with Image.open(out / (name+".png")) as img:
                sheet.paste(img, (x, y))
            pen.text((x+4, y+h+2), f"{i+1:02d} {name} | {t:.2f} s", fill="white")
        sheet.save(out / "views.png")
    if motion:
        sequence = []
        for gait, name in motion:
            w,h = (2 * d for d in MOTION_EXTENT)
            frame = Image.new("RGB", (w, h+22), (23, 24, 23))
            with Image.open(out / (name+".png")) as img:
                frame.paste(img.resize((w, h), Image.Resampling.NEAREST), (0, 0))
            ImageDraw.Draw(frame).text((4, h+4), gait.upper()+" | actual poses, 12 fps", fill="white")
            sequence.append(frame)
        sequence[0].save(out / ("transitions.gif" if args.transitions else "five-gaits.gif"),
                         save_all=True, append_images=sequence[1:], duration=[80 if i%3 else 90 for i in range(len(sequence))],
                         loop=0, disposal=2)
    receipt = {"source":"nw13_render.Renderer + nw13_production._tone_image",
               "frame_timing":"48 kHz score; consecutive moving poses 4,000 ticks apart (12 fps)",
               "master": hashlib.sha256(args.graph.read_bytes()).hexdigest(), "children_sha256": hashes,
               "film_identity": composition.digest, "frames": sorted(receipts, key=lambda x:x["name"]),
               "artifacts_sha256": verified_artifact_hashes(out, receipts, stills, motion, args.transitions)}
    (out / ("transition-receipt.json" if args.transitions else "capture-receipt.json")).write_text(
        json.dumps(receipt, indent=2)+"\n", encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--graph", required=True, type=Path, help="parent .nwgraph in its complete staged editable folder")
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--jobs", default=1, type=int)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--transitions", action="store_true")
    mode.add_argument("--stills-only", action="store_true")
    generate(parser.parse_args())
