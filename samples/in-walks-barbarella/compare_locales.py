"""Generate two exact-score-tick, unscaled stock-reference locale comparisons."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from PIL import Image, ImageDraw
import compare_opening as opening
import project

WIDTH = 80
VIEWS = (
    ("orchid_lounge",1944000,"Orchid lounge","8082fb1e1377d89dfb4cf33f1441cd264d9078c95c0efc166e581e3f08183248"),
    ("after_the_threshold",7788000,"Counterlight","e43d0e1448b55cec8de2d297b6b59c1f646b3487774cea80fe3bfc96cb726d10"),
)


def make(original, candidate, output, frames):
    output.mkdir(parents=True,exist_ok=True)
    height = WIDTH*9//16
    plate = Image.new("RGB",(2*WIDTH,len(VIEWS)*(height+17)), "#191e2a")
    draw=ImageDraw.Draw(plate)
    rows=[]
    for j,(stem,tick,label,expected) in enumerate(VIEWS):
        name=stem+".nwgraph"
        old,new=(folder/name for folder in (original,candidate))
        if project.SHA(old.read_bytes())!=expected:
            raise ValueError(f"{name} must be the exact {opening.BASE} baseline")
        left,right=frames(old,new,tick)
        if left.size!=right.size or left.size!=(WIDTH,height):
            raise ValueError("unexpected evidence extent")
        for i,(frame,suffix) in enumerate(((left," prior"),(right," new"))):
            x,y=i*WIDTH,j*(height+17)
            plate.paste(frame,(x,y));draw.text((x+2,y+height+2),label+suffix,fill="white")
        rows.append(dict(chapter=stem,tick=tick,baseline_graph_sha256=expected,
                         candidate_graph_sha256=project.SHA(new.read_bytes()),
                         baseline_rgb_sha256=opening.sha_rgb(left),
                         candidate_rgb_sha256=opening.sha_rgb(right)))
    image=output/"locale-comparison.png"
    plate.save(image,optimize=True)
    result=dict(baseline_commit=opening.BASE,width=WIDTH,height=height,cpu_reference=True,
                comparison_sha256=project.SHA(image.read_bytes()),readings=rows,
                soundtrack_sha256=project.SCORE_SHA,score_end=project.END)
    (output/"locale-comparison.json").write_text(json.dumps(result,indent=2)+"\n")
    return result


def render(old,new,tick):
    def one(path):
        return opening.sample(opening.prepare(path.read_bytes(),None,width=WIDTH,source_name=path.name),tick)
    return one(old),one(new)


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("original",type=Path,help="folder of graphs at the pinned baseline")
    cli.add_argument("candidate",type=Path,help="folder of candidate editable graphs")
    cli.add_argument("output",type=Path)
    args=cli.parse_args()
    print(json.dumps(make(args.original,args.candidate,args.output,render),indent=2))
