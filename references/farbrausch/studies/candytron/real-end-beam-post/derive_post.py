"""Reproduce the silent finale beam's stock RGB branch from pinned original project data."""
import argparse
from decimal import Decimal, localcontext
from hashlib import sha256
import json
from pathlib import Path
import re

HERE = Path(__file__).resolve().parent
BASE = HERE.parent / "real-end-beam" / "beam.nwgraph"
Q = 65536
FILTER = r"(?m)^  param rgb_filter (.*)$"
CSL = "11ef6a83302afd02cd702725558eb5886932f96b79d0deee246ed5b6512b5aeb"


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def q(s):
    return int(s.replace(".", ""), 16)


def rgb(s):
    return [int(s[i:i+2],16) for i in (3,5,7)]


def crash_rects(zoom, count):
    # Positive fixed-point script ops: truncate Pow, every product and division.
    out = []
    with localcontext() as ctx:
        ctx.prec = 48
        for n in range(count,0,-1):
            z1 = int((Decimal(zoom)/Q)**(Decimal(1)/(4**n))*Q)
            z2 = z1*z1//Q
            half = [Q*Q//(2*z) for z in [Q,z1,z2,z2*z1//Q]]
            out.append([[Q//2-h,Q//2-h,Q//2+h,Q//2+h] for h in half])
    return out


def derive(csl):
    data = csl.read_bytes()
    require(sha256(data).hexdigest()==CSL, "expected final 1.01 CSL")
    source = data.decode("latin1")
    body = source.split("  store bunt;",1)[1].split("  store real_end;",1)[0].split("  store _temp0012;",1)[1]
    require(body.count("load _temp0012;")==2 and body.count("FXNop();")==4, "expected shared original input")
    calls = re.findall(r"\b(FXColor|FXBlur8|Crashzoom|FXMerge)\(([^;]+)\);",re.sub(r"\s","",body))
    require([name for name,_ in calls]==["FXColor","FXBlur8","Crashzoom","FXColor","FXMerge"],"source chain order")
    seed,blur,zoom,tint,merge = (args for _,args in calls)
    match = r"(\d+),(#ff[0-9a-f]{6}),3,1,\[0x0001\.0000,0x0001\.0000\],0x0000\.0000,\[0x0000\.8000,0x0000\.8000\],(0x[0-9a-f]{4}\.[0-9a-f]{4})"
    s,t = (re.fullmatch(match,value) for value in (seed,tint))
    require(s and s[1]=="2" and t and t[1]=="3", "source identity transforms and blend/subtract modes")
    require(merge=="4,0x0000.91d7,[0x0001.0000,0x0001.0000],0x0000.0000,[0x0000.8000,0x0000.8000],0,-1",
            "expected original RGB smooth mode to full output")
    bs,bo,ba = blur.split(",")
    steps,z,zs,zo,za = zoom.split(",")
    require(bs==zs=="3" and bo==zo=="1" and steps=="4","single small pool, four Crashzoom stages")
    passes = [dict(kind="quarter",axis=axis,offsets_q2=[-10,-2,6,14],weight_code=weight)
              for axis,weight in zip(("x","y"),(64,q(ba)>>10),strict=True)]
    rects = crash_rects(q(z),int(steps))
    passes += [dict(kind="rects",rects_q16=r,weight_code=(q(za)>>10 if i==len(rects)-1 else 64))
               for i,r in enumerate(rects)]
    code = lambda lighten: min(255,(q(lighten)+Q)>>10)
    recipe = dict(version=6,pool_extent=[128,64],seed_blend=dict(rgb8=rgb(s[2]),alpha8=code(s[3])),
                  passes=passes,subtract_rgb8=rgb(t[2]),tint_gain_code=4*code(t[3]),merge="smooth")
    # Cross-check the Q16 decision against a distinct production case, not this new graph.
    stock = HERE.parents[4]/"samples"/"candytron"/"blau_raum_fx8.nwgraph"
    baked = json.loads(json.loads(re.search(FILTER,stock.read_text())[1]))
    require(crash_rects(0x19d00,4)==[p["rects_q16"] for p in baked["passes"] if p["kind"]=="rects"],
            "Crashzoom Q16 reference")
    graph = BASE.read_text()
    old = re.findall(FILTER,graph)
    require(len(old)==1 and json.loads(json.loads(old[0]))["seed_gain_code"]==0,"standalone isolated baseline")
    encoded = json.dumps(json.dumps(recipe,separators=(",",":")))
    return re.sub(FILTER,lambda _: "  param rgb_filter "+encoded,graph)


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("csl",type=Path)
    cli.add_argument("--emit",action="store_true")
    args=cli.parse_args()
    calculated=derive(args.csl)
    if args.emit:
        print(calculated,end="")
    else:
        require((HERE/"beam.nwgraph").read_text()==calculated,"editable graph differs from its source-bound derive")
        print(sha256(calculated.encode()).hexdigest())
