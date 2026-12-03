#!/usr/bin/env python3
"""Render exact full-size offline outro frames and composite the exported atlas."""
from argparse import ArgumentParser
from hashlib import sha256
import json
from math import floor
from multiprocessing import get_context
from pathlib import Path
import struct
import sys

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/"tools"))
import nw03_compiler as compiler
import nw13_film as film
import nw20_composition as composition
import nw20_whole_film as whole
import nwp_package as nwp

W,H=composition.CANVAS
PEER=None


def init_oracle(clip):
    global PEER
    graph,issues=compiler.parse_graph_text(clip.graph,source_name=clip.target)
    if issues or graph is None:
        raise ValueError(f"invalid committed outro clip: {issues}")
    root,=compiler._reachable_shader_roots(graph)
    PEER=film.FrameOracle(graph,root)


def render(work):
    tick,rect,rows,atlas=work
    x0,y0,x1,y1=rect
    pixels=PEER.render_crop(tick,rect)
    span=x1-x0
    for row,fade in rows:
        _,_,x,y,w,h,offset,*_=row
        for yy in range(max(y,y0),min(y+h,y1)):
            for xx in range(max(x,x0),min(x+w,x1)):
                a=fade*atlas[4*offset+(yy-y)*w+xx-x]/255
                if a:
                    i=4*((yy-y0)*span+xx-x0)
                    for c in range(i,i+3):
                        source=max(0.,min(1.,pixels[c]))
                        pixels[c]=source+(1-source)*a
    raw=bytes(round(max(0.,min(1.,pixels[i]))*255) for i in range(len(pixels)) if i%4!=3)
    return rect,raw


def active(tick, rows):
    found=[]
    for row in rows:
        begin,end,*_=row
        if begin<=tick<end:
            fi,fo=row[7:9]
            u=(tick-begin)/(end-begin)
            v=u/fi if u<fi else (1-u)/(1-fo) if u>fo else 1.
            q=floor(255*v*v*(3-2*v)+.5)/255
            if q:found.append((row,q))
    return found


def generate(args):
    from PIL import Image

    doc=compiler.load_graph(args.graph)
    joined=composition.read(doc)
    raw=args.package.read_bytes()
    model=nwp.decode_package(raw,allow_dev=args.allow_dev)
    atlas,=(p.value for p in model.parameters if p.type=="film_overlay_v1")
    if atlas!=whole.overlay_atlas(joined) or model.audio_song!=joined.score or joined.end!=joined.score_end:
        raise ValueError("package is not the selected no-coda authored graph")
    blocks=[tuple(a.value for a in op.operands) for op in model.frame if op.opcode=="frame.select_cue"]
    if blocks!=[(c.start,c.end,c.local_start) for c in joined.clips]:
        raise ValueError("package clip clock differs from the graph")
    clip=joined.clips[-1]
    left,right=joined.titles[-2:]
    if right.text is None or (left.start,left.end)!=(right.start,right.end):
        raise ValueError("no paired caption in the authored outro")
    rows=[whole.ATLAS_TITLE.unpack_from(atlas,28+40*i) for i in range(len(joined.titles))]
    tiles=[(x,y,min(W,x+320),min(H,y+180)) for y in range(0,H,180) for x in range(0,W,320)]
    args.output.mkdir(parents=True,exist_ok=False)
    samples={"before":left.start-1,"paired":(left.start+left.end)//2,"last":joined.end-1}
    evidence={"provenance":"authored CPU FrameOracle and exact exported CFA1 masks; not GPU/readback/playback",
              "graph_sha256":sha256(args.graph.read_bytes()).hexdigest(),"graph_semantic_digest":joined.digest,
              "package_sha256":sha256(raw).hexdigest(),"title_atlas_sha256":sha256(atlas).hexdigest(),
              "extent":[W,H],"caption_interval":[left.start,left.end],"final_exclusive":joined.end,
              "added_silent_frames":0,"frames":{}}
    assert all(r not in [row for row,_ in active(samples["before"],rows)] for r in rows[-2:])
    assert active(samples["paired"],rows)[-2:]==[(rows[-2],1.),(rows[-1],1.)]
    assert not active(samples["last"],rows) and not any(a<=joined.end<b for a,b,_ in blocks)
    with get_context("spawn").Pool(args.workers,initializer=init_oracle,initargs=(clip,)) as pool:
        for name,tick in samples.items():
            clock=tick-clip.start+clip.local_start
            frame=Image.new("RGB",(W,H))
            spec=[(clock,rect,active(tick,rows),atlas) for rect in tiles]
            for i,(rect,pixels) in enumerate(pool.imap_unordered(render,spec),1):
                x,y,right,bottom=rect
                frame.paste(Image.frombytes("RGB",(right-x,bottom-y),pixels),(x,y))
                if i%6==0:print(f"{name} clock {tick}: {i}/{len(tiles)} tiles",flush=True)
            path=args.output/(name+".png")
            frame.save(path)
            evidence["frames"][name]={"global_tick":tick,"local_tick":clock,"file":path.name,
                                       "sha256":sha256(path.read_bytes()).hexdigest()}
            (args.output/"manifest.json").write_text(json.dumps(evidence,indent=2)+"\n",encoding="utf-8",newline="\n")
    return 0


if __name__=="__main__":
    p=ArgumentParser(description=__doc__)
    p.add_argument("--graph",type=Path,default=ROOT/composition.GRAPH)
    p.add_argument("--package",type=Path,required=True)
    p.add_argument("--output",type=Path,required=True)
    p.add_argument("--workers",type=int,choices=range(1,9),default=4)
    p.add_argument("--allow-dev",action="store_true",help="admit an honest local development DXC package")
    raise SystemExit(generate(p.parse_args()))
