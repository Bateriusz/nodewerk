"""Generate/check the editable moving room from babe_sprung_scene_fx1 (not its performer)."""
import argparse
from hashlib import sha256
import re
import struct
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/"zusammenbruch1"))
from check_collapsed_room import (Q, ROOM, encode, matrix, mul, node, parameter,
                                  parameters, require, source_bytes, tick, transform, words)

TEMPLATE = HERE.parent/"zusammenbruch3"/"collapsed-room.nwgraph"


def field(source, spline, dims, base):
    match = re.search(rf"Spline\({dims},([^;]*);\s*((?:SplineKey{dims}\([^;]+;\s*)+)store Spline_{spline};",source)
    keys = [words(row) for row in parameters(f"SplineKey{dims}",match[2])]
    t,c = words(match[1])
    return dict(version=1,keys=[[row[0],row[1:4]] for row in keys],base_q16=base[:3],
                tension_q16=t,continuity_q16=c)


def generate(csl):
    source = source_bytes(csl,"CSL").decode("latin1")
    shot = source.split("  store walk_scene_room;",1)[1].split("  store babe_sprung_scene_fx1;",1)[0]
    cut = re.search(r"t0=(0x0158.0000);t1=(0x019a.0000);[^\n]*\n  \{([^}]+)}",source)
    lo,hi = words(cut[1]+","+cut[2])
    require(all(line in cut[3] for line in
                ("load Spline_100; babe_sprung_scene_fx1_sprung_raum.rotate",
                 "load Spline_103; babe_sprung_scene_fx1_blend.color","load babe_sprung_scene_fx1; RenderChain();")),
            "original callback and property ownership")
    require("load babe_sprung_scene_fx1; FindLabel(22); store babe_sprung_scene_fx1_sprung_raum;" in source,
            "original common parent owner")
    common = transform(re.search(r"TransScene\(([^;]+)\);\s*LabelScene\(22\);\s*Viewport",shot)[1])
    rot_base = words(re.search(r"^  babe_sprung_scene_fx1_sprung_raum.rotate = (.*);$",source,re.M)[1])
    curve = field(source,100,3,rot_base)
    require(common["rotation_turns"] == [x/Q for x in rot_base] and common["translation"] == [0,0,0],
            "common transform has no inherited translation")
    inner = transform(re.search(r"TransScene\(([^;]+)\);\s*LabelScene\(3\);\s*store walk_scene_room;",source)[1])
    outer = transform(re.search(r"load walk_scene_room;\s*TransScene\(([^;]+)\);",shot)[1])
    require(shot.index("load walk_scene_room;") < shot.index('Babe("babe.mesh"'), "original first draw is the room")
    g = TEMPLATE.read_text()
    n = {k:node(g,k) for k in ("camera","common","screen","viewport",*ROOM)}
    for k,data in (("room_motion",dict(stages=[inner])),("room_outer",dict(stages=[outer])),
                   ("common",dict(stages=[common],rotation_curve=curve))):
        n[k] = parameter(n[k],"transforms",encode(data))
    viewport, = parameters("Viewport",shot)
    require(",0,2,#ff000000," in viewport,"original fixed Euler camera")
    cam = words(viewport); start,stop = tick(lo),tick(hi)
    constant = lambda value: dict(version=1,keys=[[0,[0,0,0]]],base_q16=value,tension_q16=0,continuity_q16=0)
    camera = dict(clock=dict(numerator=147,denominator=160,samples_per_beat=20045),
                  windows=[dict(local_begin=0,local_end=stop-start,master_begin=start,cut_begin_q16=lo,cut_end_q16=hi)],
                  position=constant(cam[:3]),euler_radians=constant(cam[3:6]),
                  projection_scale=[cam[6]/Q,cam[6]/Q*struct.unpack("<f",struct.pack("<f",1.333))[0]],near=.03125,far=64)
    n["camera"]=parameter(n["camera"],"recipe",encode(camera))
    # Stable public light ports have no animated parent. Sample the correct
    # composed orientation/position at the first key, not another shot's rig.
    entry_basis=matrix([(a+b)/Q for a,b in zip(rot_base,curve["keys"][0][1],strict=True)])
    lamps=[]
    for i,row in enumerate(parameters("LightScene",shot)):
        fields=[words(v) for v in re.findall(r"\[([^\]]+)\]",row)]
        tail=row.split("],")[-1]; kind=int(tail.split(",",1)[0]); gains=words(tail)
        colors=[[int(s[k:k+2],16)/256 for k in (7,5,3)] for s in re.findall(r"#[\da-f]{8}",tail)]
        color,amb,spec=colors
        if kind==0:
            L=dict(diffuse=color,position=mul([x/Q for x in fields[2]],entry_basis),
                   range=gains[0]/Q,attenuation=[1,0,0])
        else:
            require(kind==2,"supported source directional light")
            L=dict(color=color,direction=mul(matrix([x/Q for x in fields[1]])[2],entry_basis))
        L.update(ambient=amb,amplitude=gains[2]/Q,mask=1,specular=spec)
        names={0:"point@3",2:"directional@4"}; k=f"light_{i}"
        n[k]=f"node {k} nw.light.{names[kind]}.0.0 frequency=frame residency=cpu\n"+"\n".join(
            f"  param {key} "+(" ".join(map(str,value)) if isinstance(value,list) else str(value)) for key,value in sorted(L.items()))
        lamps.append(kind)
    require(lamps==[2,2,0,0],"two directions followed by two points")
    late = shot.split("  store blend_black;",1)[1]
    require("LabelChain(9,-1);" in late and "MatBase(0,13058,2,0,#ffff8080);" in shot, "add after merge")
    rect=words(parameters("Layer2D",late)[0])[:4]
    base=words(re.search(r"^  babe_sprung_scene_fx1_blend.color = (.*);$",source,re.M)[1])
    layers=dict(version=3,layers=[dict(blend="add",rect_q16=rect,color=field(source,103,4,base))])
    view=parameter(n["viewport"],"duration_ticks",str(stop-start))
    n["viewport"]=parameter(view,"screen_layers",encode(layers))
    order=sorted(n)
    return g.split("node camera ",1)[0]+"\n\n".join(n[k] for k in order)+"\n\n"+"\n".join(
        f"layout {k} {20+(i%4)*280} {80+(i//4)*170}" for i,k in enumerate(order))+"\n"


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("csl",type=Path)
    cli.add_argument("--emit",action="store_true")
    args=cli.parse_args()
    expected=generate(args.csl)
    if args.emit:
        print(expected,end="")
    else:
        require((HERE/"room.nwgraph").read_text()==expected,"editable graph differs from original reconstruction")
        print(sha256(expected.encode()).hexdigest())
