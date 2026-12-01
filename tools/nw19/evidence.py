#!/usr/bin/env python3
"""CPU control crops and clock facts for the actual authored Cube raster."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import struct
import sys

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/"tools"))
import audio_song
import nw03_compiler
import nw13_film
import nw13_production
from nw19.author import BASE


def regions_for(width,height):
    """Independent exact-coordinate controls, including actual letters."""
    def box(x,y):
        a,b=width*x//10000,height*y//10000
        return a,b,a+16,b+8
    return {"carrier-centre":(width//2-8,height//2-4,width//2+8,height//2+4),
            "title-left":box(355,8590),"credit-left":box(370,4900)}


def sample(repo, output):
    """Evidence only: never replace hosted proof or lower the package raster."""
    doc=nw13_production.load_production(repo,BASE+".production.json")
    graph=nw03_compiler.load_graph(repo/doc["graph"])
    oracle=nw13_film.FrameOracle(graph,graph.nodes["film"])
    w,h=oracle.width,oracle.height
    ledger=json.loads((repo/(BASE+".cues.json")).read_text(encoding="utf-8"))
    # Sample actual Full HD centers in constant-size boxes on the carrier and
    # in the visible left display strip. No resize or new film admission.
    regions=regions_for(w,h)
    ticks=nw13_film.native_proof_ticks(ledger["fixed_evidence_ticks"],oracle.timing,oracle.onsets)
    output.mkdir(parents=True,exist_ok=False)
    capture=[]
    for t in ticks:
        row={"tick":t,"shot":oracle.sample(t,(0,0,1,1))[2].shot_id,
             "action_tick":oracle.timing.at(t)["action_tick"],"regions":{}}
        for name, rect in regions.items():
            rgba=oracle.render_crop(t,rect)
            pixel_bytes=struct.pack(f"<{len(rgba)}f",*rgba)
            file=f"{t:08d}-{name}.rgba32f"
            (output/file).write_bytes(pixel_bytes)
            row["regions"][name]={"file":file,"rect":rect,"sha256":hashlib.sha256(pixel_bytes).hexdigest(),
                                  "peak":round(max(v for i,v in enumerate(rgba) if i%4!=3),7)}
        capture.append(row)
    nwas=nw13_production.playback_song(repo,doc,graph=graph)
    score=audio_song.decode_song(nwas)
    report={"format":"nw19.cpu-cue-evidence","version":1,"scope":"local CPU crops; not native output",
            "graph_sha256":hashlib.sha256((repo/doc["graph"]).read_bytes()).hexdigest(),
            "nwas_sha256":hashlib.sha256(nwas).hexdigest(),"raster":[w,h],"duration_ticks":score["duration_ticks"],
            "notes":len(score["notes"]),"peak_voices":audio_song.peak_voices(score),"samples":capture}
    (output/"cpu-cue-proof.json").write_text(json.dumps(report,indent=2,allow_nan=False)+"\n",encoding="utf-8",newline="\n")
    return report


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("output",type=Path)
    p.add_argument("--repo",type=Path,default=ROOT)
    args=p.parse_args()
    r=sample(args.repo.resolve(),args.output.resolve())
    print(json.dumps({"raster":r["raster"],"samples":len(r["samples"]),"duration_ticks":r["duration_ticks"],
                      "notes":r["notes"],"peak_voices":r["peak_voices"],"nwas_sha256":r["nwas_sha256"]}))


if __name__=="__main__":
    main()
