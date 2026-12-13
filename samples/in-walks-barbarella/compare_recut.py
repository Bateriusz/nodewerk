"""Reproduce the exact camera-only source audit, matched stills and uncut crest strip."""
from __future__ import annotations

import argparse
from hashlib import sha256
import json
from pathlib import Path
import re

from PIL import Image, ImageDraw

import compare_opening as opening
import project

BASE = "b66ec2c7fa1370a036f634617d0afc04c0951fd3"
WIDTH = 80
VIEWS = (
    ("immersion",451200,"Arrival"),
    ("the_gilt_leaf",1047360,"Hatch"),
    ("orchid_lounge",1488000,"Booths"),
    ("still_life",4776000,"Held"),
    ("the_violet_arcade",6739680,"Crossing"),
    ("after_the_threshold",7788000,"Reversal"),
    ("the_register",10560000,"Folio"),
)
CREST_TICKS = tuple(range(6691680,6787681,9600))
PINNED = {
    "immersion": "3bee5827c400ee9f25f88be7ee099ea869c2178b843c2a8b8a787f56441f1480",
    "the_gilt_leaf": "394d3f228a515573a13b041a12cb311b0986db5fb886a14d66cfd08ca6fa38cb",
    "orchid_lounge": "f46c1e7bf758904b4c97635b07fffb97b6afd0b46fdb972293e0781a2562d0cf",
    "mercury_exchange": "c759c57a9f186883f735d872d1748b06c925e4bacfba52ed0e1fd7eadbeb6f79",
    "still_life": "5dc0e28146757c9ce34fd9782eaaf12e48758c99d4ae8b1e945c0e3425dc4101",
    "the_violet_arcade": "c11bc60dda498e9125518c62994f95ca01c6f5d9c141bd9e2348375c2367792c",
    "after_the_threshold": "b5a6417e36e893f5498ba89ce89fc7dbd021e83b13c09b0d094e61924cd0a346",
    "last_guest": "d32606d1acf4a24645c95cfed5d59766f7b6ff4122ff6ba2aae6127bf8e070b6",
    "the_register": "ebad1fe858cba045fb424102ac64be62a0dec018315d0ca9464634b931c62e85"
}


def decode(raw):
    a = re.search(rb"^  param scene .*$", raw, re.MULTILINE)
    if a is None:
        raise ValueError("unrecognized editable film scene")
    sets = json.loads(json.loads(a.group().removeprefix(b"  param scene ")))
    return sets, raw[:a.start()] + raw[a.end():]


def unchanged_except_camera(before, after):
    left,left_closed = decode(before)
    right,right_closed = decode(after)
    if left_closed != right_closed:
        raise ValueError("graph topology or production settings changed in camera-only recut")
    before_fixed = {k:v for k,v in left.items() if k not in ("cameras","cuts")}
    after_fixed = {k:v for k,v in right.items() if k not in ("cameras","cuts")}
    if before_fixed != after_fixed:
        raise ValueError("non-camera scene recipe changed in camera-only recut")
    old_cuts, new_cuts = left["cuts"], right["cuts"]
    old_shots = left["cameras"][0]["shots"]
    new_shots = right["cameras"][0]["shots"]
    if len(old_shots) != 2 or len(new_shots) != 2 or {a["id"] for a in old_shots} & {b["id"] for b in new_shots}:
        raise ValueError("two genuinely new camera setups per scene required")
    if len(old_cuts)!=1 or len(new_cuts)!=1 or new_cuts[0]!=new_shots[0]["end_tick"] or new_cuts[0]!=new_shots[1]["start_tick"]:
        raise ValueError("camera cut and adjacent half-open windows disagree")
    return dict(baseline_cut=old_cuts[0], candidate_cut=new_cuts[0],
                shots=[x["id"] for x in new_shots], preserved_objects=len(before_fixed["objects"]))


def render(raw, name, tick):
    return opening.sample(opening.prepare(raw,None,width=WIDTH,source_name=name),tick)


def make(original,candidate,output,sample=None):
    """Build the evidence from the inputs; the optional cache callback is development-only."""
    output.mkdir(parents=True,exist_ok=True)
    by_scene = {}
    scenes = {}
    for stem,pin in PINNED.items():
        name=stem+".nwgraph"
        left,right=[(folder/name).read_bytes() for folder in (original,candidate)]
        if sha256(left).hexdigest()!=pin:
            raise ValueError("unrecognized historical graph: "+name)
        scenes[stem]=dict(baseline_graph_sha256=pin,candidate_graph_sha256=sha256(right).hexdigest(),
                          **unchanged_except_camera(left,right))
        by_scene[stem]=(left,right)

    w,h=WIDTH,WIDTH*9//16
    plate=Image.new("RGB",(w*4,(h+17)*((len(VIEWS)+1)//2)), "#191e2a")
    draw=ImageDraw.Draw(plate)
    def frame(stem,tick,arm):
        im = (sample(stem,tick,arm) if sample is not None
              else render(by_scene[stem][arm],stem+".nwgraph",tick))
        if im.size!=(w,h):
            raise ValueError("unrecognized stock evidence extent")
        return im

    rows=[]
    for j,(stem,tick,label) in enumerate(VIEWS):
        a,b=[frame(stem,tick,arm) for arm in (0,1)]
        for col,(im,suffix) in enumerate(((a,"old"),(b,"new"))):
            x,y=(j%2*2+col)*w,j//2*(h+17)
            plate.paste(im,(x,y))
            draw.text((x+3,y+h+3),f"{label} {suffix}",fill="white")
        rows.append(dict(stem=stem,tick=tick,baseline_rgb_sha256=opening.sha_rgb(a),candidate_rgb_sha256=opening.sha_rgb(b)))
    sheet=output/"recut-comparison.png"
    plate.save(sheet,optimize=True)

    sequence=[frame("the_violet_arcade",t,1) for t in CREST_TICKS]
    motion=output/"recut-crest.webp"
    sequence[0].save(motion,format="WEBP",lossless=True,save_all=True,append_images=sequence[1:],duration=200,loop=0)
    record=dict(baseline_commit=BASE,stock_cpu=True,extent=[w,h],score_end=project.END,
                soundtrack_sha256=project.SCORE_SHA,scenes=scenes,stills=rows,
                comparison_sha256=sha256(sheet.read_bytes()).hexdigest(),
                crest_motion=dict(frame_ticks=list(CREST_TICKS),cadence=5,crest_cue=project.CUES["independent_exit"],
                                  rgb_sha256=[opening.sha_rgb(im) for im in sequence],
                                  sha256=sha256(motion.read_bytes()).hexdigest()))
    (output/"recut-comparison.json").write_text(json.dumps(record,indent=2)+"\n")
    return record


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("original",type=Path,help="folder of graphs from the pinned base")
    cli.add_argument("candidate",type=Path,help="folder of candidate editable graphs")
    cli.add_argument("output",type=Path)
    p=cli.parse_args()
    print(json.dumps(make(p.original,p.candidate,p.output),indent=2))
