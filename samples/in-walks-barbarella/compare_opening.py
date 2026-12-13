"""Reproduce the exact-source opening plate and bounded optical A/B with the stock evaluator."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw
import project

BASE = "ad4a1be72a5859d532b4b36dbf2e7948391604df"
TICKS = (63840, 252000)
WIDTH = 96


def read_original(p):
    data = p.read_bytes()
    if project.SHA(data) != "0c98e54bb53322702569e31c8d9b65c6ab20b0f86013c07f65b96b13db149a87":
        raise ValueError(f"expected original {BASE} astrolabe.nwgraph")
    return data


def prepare(data, bounces, *, width=WIDTH, source_name="astrolabe.nwgraph"):
    import nw03_compiler as compiler
    import nw13_film

    graph, errors = compiler.parse_graph_text(data.decode(), source_name=source_name)
    if graph is None or errors:
        raise ValueError(errors)
    shader, = compiler._reachable_shader_roots(graph)
    settings = json.loads(shader.params["production"][0])
    settings["rendering"].update(width=width, height=width*9//16)
    if bounces is not None:
        settings["rendering"]["reflection_bounces"] = bounces
    shader.params["production"] = [json.dumps(settings, sort_keys=True, separators=(",",":"))]
    graph.settings.update(nw05_output_width=str(width), nw05_output_height=str(width*9//16))
    return nw13_film.FrameOracle(graph, shader)


def sample(oracle, tick):
    rgba = oracle.render(tick)
    rgb = bytes(max(0,min(255,round(value*255))) for i,value in enumerate(rgba) if i%4!=3)
    return Image.frombytes("RGB", (oracle.width,oracle.height), rgb)


def contact(rows, output):
    w, h = rows[0][0].size
    tile_h = h + 18
    plate = Image.new("RGB",(w*len(rows[0]),tile_h*len(rows)), "#202830")
    draw = ImageDraw.Draw(plate)
    for row,(frames,tick) in enumerate(zip(rows,TICKS,strict=True)):
        for col,(frame,caption) in enumerate(zip(frames,("Prior", "Redesign", "Optical bounce only"),strict=True)):
            x,y = col*w,row*tile_h
            plate.paste(frame,(x,y))
            draw.text((x+3,y+h+3),f"{caption}  {tick/48000:.2f}s",fill="#e8e4dc")
    plate.save(output,optimize=True)


def sha_rgb(image):
    return hashlib.sha256(image.tobytes()).hexdigest()


def assemble(baseline, new, rows, output):
    plate = output/"opening-comparison.png"
    contact(rows,plate)
    readings=[]
    for tick,(old,plain,bounce) in zip(TICKS,rows,strict=True):
        changed = ImageChops.difference(plain,bounce)
        count = sum(value!=(0,0,0) for value in changed.getdata())
        readings.append(dict(tick=tick,baseline_rgb_sha256=sha_rgb(old),
            common_rgb_sha256=sha_rgb(plain),one_bounce_rgb_sha256=sha_rgb(bounce),
            changed_rgb_pixels=count,total_pixels=plain.width*plain.height))
    result=dict(baseline_commit=BASE,baseline_graph_sha256=project.SHA(baseline),
        current_graph_sha256=project.SHA(new),width=WIDTH,height=WIDTH*9//16,
        cpu_reference=True,world_space_reflection_bounces=[0,1],gpu_dispatch=False,
        soundtrack_sha256=project.SCORE_SHA,score_end=project.END,
        comparison_sha256=project.SHA(plate.read_bytes()),readings=readings)
    (output/"opening-comparison.json").write_text(json.dumps(result,indent=2)+"\n")
    return result


def compare(original, candidate, output):
    old,new = read_original(original),candidate.read_bytes()
    arms = [prepare(old,None),prepare(new,0),prepare(new,1)]
    rows = [[sample(arm,tick) for arm in arms] for tick in TICKS]
    output.mkdir(parents=True,exist_ok=True)
    return assemble(old,new,rows,output)


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("original",type=Path)
    cli.add_argument("candidate",type=Path)
    cli.add_argument("output",type=Path)
    args=cli.parse_args()
    print(json.dumps(compare(args.original,args.candidate,args.output),indent=2))
