"""Reproduce the Global44 room, camera paths and final two RGB layers from the original."""
import argparse
from hashlib import sha256
from pathlib import Path
import re
import struct
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/"sprung-room"))
from check_room import Q, ROOM, encode, field, matrix, mul, node, parameter, parameters, require, source_bytes, tick, transform, words

TEMPLATE = HERE.parent/"zusammenbruch3"/"collapsed-room.nwgraph"


def derive(csl):
    src = source_bytes(csl,"CSL").decode("latin1")
    shot = src.split("  store blau_raum_fx1;",1)[1].split("  store blau_raum_fx5;",1)[0]
    cut = re.search(r"t0=(0x0118\.0000);t1=(0x0158\.0000);[^\n]*\n  \{([^}]+)}",src)
    lo,hi = words(cut[1]+","+cut[2])
    start,stop = tick(lo),tick(hi)
    require((start,stop)==(6108953,7505285) and "load blau_raum_fx5; RenderChain();" in cut[3], "original cut")
    def animated(prop, register, spline, dims, label):
        owner = "blau_raum_fx5_"+prop
        require(f"load blau_raum_fx5; FindLabel({label}); store {owner};" in src and
                f"load Spline_{spline}; {owner}.{register} = {owner}.{register} + SplineCalc{dims}(time);" in cut[3],
                "original label and callback "+owner)
        base = words(re.search(rf"^  {owner}\.{register} = (.*);$",src,re.M)[1])
        return field(src,spline,dims,base)
    common = transform(re.search(r"TransScene\(([^;]+)\);\s*LabelScene\(39\);\s*Viewport",shot)[1])
    inner = transform(re.search(r"TransScene\(([^;]+)\);\s*LabelScene\(3\);\s*store walk_scene_room;",src)[1])
    outer = transform(re.search(r"load walk_scene_room;\s*TransScene\(([^;]+)\);",shot)[1])
    body = animated("schwimm","rotate",89,3,39)
    require([x/Q for x in body["base_q16"]]==common["rotation_turns"],"source parent rotation base")
    view, = parameters("Viewport",shot)
    require(",0,1,#ff000000," in view and "LabelChain(33,2);" in shot, "original fixed Euler basis")
    cam=words(view)
    path=animated("cam","campos",92,3,33)
    require(path["base_q16"]==cam[:3],"spline added to original eye")
    zoom = cam[-1]/Q
    camera=dict(clock=dict(numerator=147,denominator=160,samples_per_beat=20045),
                windows=[dict(local_begin=0,local_end=stop-start,master_begin=start,cut_begin_q16=lo,cut_end_q16=hi)],
                position=path,euler_radians=dict(version=1,keys=[[0,[0,0,0]]],base_q16=cam[3:6],tension_q16=0,continuity_q16=0),
                projection_scale=[zoom,zoom*struct.unpack("<f",struct.pack("<f",1.333))[0]/(cam[6]/Q)],near=.03125,far=64)
    g=TEMPLATE.read_text()
    n={k:node(g,k) for k in ("camera","common","screen","viewport",*ROOM)}
    n["camera"]=parameter(n["camera"],"recipe",encode(camera))
    for k,data in (("room_motion",dict(stages=[inner])),("room_outer",dict(stages=[outer])),
                   ("common",dict(stages=[common],rotation_curve=body))):
        n[k]=parameter(n[k],"transforms",encode(data))
    # Only the second light gets Spline 93, before both acquire the common parent.
    rig=animated("licht","rotate",93,3,41)
    basis=matrix([(a+b)/Q for a,b in zip(body["base_q16"],body["keys"][0][1],strict=True)])
    lamps=[]
    for i,row in enumerate(parameters("LightScene",shot)):
        fields=[words(v) for v in re.findall(r"\[([^\]]+)\]",row)]
        tail=row.split("],")[-1]; kind=int(tail.split(",",1)[0]); gains=words(tail)
        cols=[[int(s[k:k+2],16)/256 for k in (7,5,3)] for s in re.findall(r"#[\da-f]{8}",tail)]
        color,amb,spec=cols
        if i==0:
            require(kind==0,"first light is the fixed local point")
            p=mul([x/Q for x in fields[2]],basis)
            spec_params=dict(diffuse=color,position=[a+b for a,b in zip(p,common["translation"],strict=True)],
                             range=gains[0]/Q,attenuation=[1,0,0])
        else:
            require(i==1 and kind==2 and rig["base_q16"]==fields[1] and "LabelScene(41);" in shot,"second light owner")
            angle=[(a+b)/Q for a,b in zip(rig["base_q16"],rig["keys"][0][1],strict=True)]
            spec_params=dict(color=color,direction=mul(matrix(angle)[2],basis))
        spec_params.update(ambient=amb,amplitude=gains[2]/Q,mask=1,specular=spec)
        k=f"light_{i}"
        n[k]=f'node {k} nw.light.{["point@3","directional@4"][i]}.0.0 frequency=frame residency=cpu\n'+"\n".join(
            f"  param {key} "+(" ".join(map(str,value)) if isinstance(value,list) else str(value)) for key,value in sorted(spec_params.items()))
        lamps.append(k)
    require(len(lamps)==2 and shot.index("LabelScene(41);")<shot.index("load walk_scene_room;"),"light cardinality and parent")
    late=shot.split("FXMerge(",1)[1]
    draws=re.findall(r"load (\w+);\s*Layer2D\(([^;]+)\);\s*LabelChain\((\d+),-1\);",late)
    require([(r[0],r[2]) for r in draws]==[("blend_black","9"),("blender","40")],"late draw owners")
    layers=dict(version=3,layers=[
        dict(blend="add",rect_q16=words(draws[0][1])[:4],color=animated("blend","color",95,4,9)),
        dict(blend="multiply",rect_q16=words(draws[1][1])[:4],color=animated("blend_white","color",94,4,40))])
    viewport=parameter(n["viewport"],"duration_ticks",str(stop-start))
    n["viewport"]=parameter(viewport.split("\n  input light_2",1)[0],"screen_layers",encode(layers))
    order=sorted(n)
    return g.split("node camera ",1)[0]+"\n\n".join(n[k] for k in order)+"\n\n"+"\n".join(
        f"layout {k} {20+(i%4)*280} {80+(i//4)*170}" for i,k in enumerate(order))+"\n"


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("csl",type=Path)
    cli.add_argument("--emit",action="store_true")
    args=cli.parse_args(); expected=derive(args.csl)
    if args.emit:
        print(expected,end="")
    else:
        require((HERE/"room.nwgraph").read_text()==expected,"editable Global44 graph differs")
        print(sha256(expected.encode()).hexdigest())
