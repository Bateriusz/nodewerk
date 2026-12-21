"""Generate the actual source Bday post chain on its inherited entry-pose room."""
import argparse
from hashlib import sha256
from pathlib import Path
import re
import struct
import sys

HERE=Path(__file__).resolve().parent
sys.path[:0]=[str(HERE.parent/"sprung-room"),str(HERE.parent/"real-end-beam-post")]
from check_room import Q, ROOM, encode, field, matrix, mul, node, parameter, parameters, require, source_bytes, tick, transform, words
from derive_post import crash_rects

ORIGIN = (-1,-3,30)

def derive(csl):
    src=source_bytes(csl,"CSL").decode("latin1")
    shot=src.split("  store blau_raum_fx8_2;",1)[1].split("  store bday;",1)[0]
    cut=re.search(r"t0=(0x00e8\.0000);t1=(0x00f5\.6000);[^\n]*\n  \{([^}]+)}",src)
    lo,hi=words(cut[1]+","+cut[2]); start,stop=tick(lo),tick(hi)
    require((start,stop)==(5061704,5353516) and
            "load Spline_39; bday_walk_room_anim.scale = bday_walk_room_anim.scale + SplineCalc3(time);" in cut[3] and
            "load Spline_41; bday_blend.color = bday_blend.color + SplineCalc4(time);" in cut[3] and
            "load bday; RenderChain();" in cut[3],"actual Bday callbacks")
    inner=transform(re.search(r"TransScene\(([^;]+)\);\s*LabelScene\(3\);\s*store walk_scene_room;",src)[1])
    entry=words(re.search(r"^  bday_walk_room_anim.scale = (.*);$",src,re.M)[1])
    scale=field(src,39,3,entry)
    require(inner["scale"]==[x/Q for x in entry] and scale["keys"][0]==[0,[0,0,0]]
            and scale["keys"][-1][1]==[0,0x45500,0],"the room uses the real Spline39 entry shape only")
    outer=transform(re.search(r"load walk_scene_room;\s*TransScene\(([^;]+)\);",shot)[1])
    common=transform(parameters("TransScene",shot)[-1])
    require(common["scale"]==[1,1,1],"common source transform is rigid")
    common["translation"]=[value-shift for value,shift in zip(common["translation"],ORIGIN,strict=True)]
    original=Path(HERE.parent/"sprung-room"/"room.nwgraph").read_bytes()
    require(sha256(original).hexdigest()=="47ee5d83db2799baf3c5dda601eaf860706c7eadae5314968450ffde43db0218",
            "different reusable geometry/ordered material source")
    g=original.decode()
    n={k:node(g,k) for k in ("camera","common","screen","viewport",*ROOM)}
    for k,data in (("room_motion",inner),("room_outer",outer),("common",common)):
        n[k]=parameter(n[k],"transforms",encode(dict(stages=[data])))
    viewport,=parameters("Viewport",shot)
    require(",0,2,#ff000000," in viewport,"original fixed Euler view")
    cam=words(viewport); aspect=cam[6]/Q; zoom=cam[-1]/Q
    def constant(value):
        return dict(version=1,keys=[[0,[0,0,0]]],base_q16=value,tension_q16=0,continuity_q16=0)
    camera=dict(clock=dict(numerator=147,denominator=160,samples_per_beat=20045),
                windows=[dict(local_begin=0,local_end=stop-start,master_begin=start,cut_begin_q16=lo,cut_end_q16=hi)],
                position=constant([k-Q*shift for k,shift in zip(cam[:3],ORIGIN,strict=True)]),
                euler_radians=constant(cam[3:6]),
                projection_scale=[zoom,zoom*struct.unpack("<f",struct.pack("<f",1.333))[0]/aspect],near=.03125,far=64)
    n["camera"]=parameter(n["camera"],"recipe",encode(camera))
    basis=matrix(common["rotation_turns"])
    kinds=[]
    for i,row in enumerate(parameters("LightScene",shot)):
        fields=[words(v) for v in re.findall(r"\[([^\]]+)\]",row)]
        tail=row.split("],")[-1]; kind=int(tail.split(",",1)[0]); gain=words(tail)
        color,amb,spec=([int(s[k:k+2],16)/256 for k in (7,5,3)] for s in re.findall(r"#[\da-f]{8}",tail))
        if kind==0:
            pos=mul([x/Q for x in fields[2]],basis)
            spec_params=dict(diffuse=color,position=[a+b for a,b in zip(pos,common["translation"],strict=True)],
                             range=gain[0]/Q,attenuation=[1,0,0])
        else:
            require(kind==2,"source light is directional")
            spec_params=dict(color=color,direction=mul(matrix([k/Q for k in fields[1]])[2],basis))
        spec_params.update(ambient=amb,amplitude=gain[2]/Q,mask=1,specular=spec)
        k=f"light_{i}"
        n[k]=f'node {k} nw.light.{["point@3","directional@4"][kind==2]}.0.0 frequency=frame residency=cpu\n'+"\n".join(
            f"  param {key} "+(" ".join(map(str,value)) if isinstance(value,list) else str(value)) for key,value in sorted(spec_params.items()))
        kinds.append(kind)
    require(kinds==[2,0,0],"source light order is D,P,P")
    # Same pool for every source filter operation. The independent stock
    # recipe imposes its actual Q8 paired stores, not an HDR substitute.
    packed="".join(shot.split())
    src_match=(r"FXColor\(0,#ff000000,2,1,\[0x0001\.0000,0x0001\.0000\],0x0000\.0000,"
               r"\[0x0000\.8000,0x0000\.8000\],0x0000\.0000\);"
               r"FXBlur8\(2,1,([^;]+)\);Crashzoom\(4,([^,]+),2,1,([^;]+)\);"
               r"FXColor\(3,(#[\da-f]{8}),2,1,\[0x0001\.0000,0x0001\.0000\],0x0000\.0000,"
               r"\[0x0000\.8000,0x0000\.8000\],([^;]+)\);FXMerge\(0,0x0000\.b5cd,"
               r"\[0x0001\.0000,0x0001\.0000\],0x0000\.0000,\[0x0000\.8000,0x0000\.8000\],0,-1\);")
    m=re.search(src_match,packed)
    require(m,"source keeps identity transforms, size2 passes, alpha-only merge parameter")
    blur,zoom,amp=words(",".join(m.group(i) for i in (1,2,3)))
    tint=words(m[5])[0]
    passes=[dict(kind="quarter",axis=axis,offsets_q2=[-10,-2,6,14],weight_code=weight)
            for axis,weight in zip(("x","y"),(64,blur>>10),strict=True)]
    passes.extend(dict(kind="rects",rects_q16=r,weight_code=(amp>>10 if i==3 else 64))
                  for i,r in enumerate(crash_rects(zoom,4)))
    post=dict(version=4,pool_extent=[256,256],seed_gain_code=256,passes=passes,
              subtract_rgb8=[int(m[4][i:i+2],16) for i in (3,5,7)],
              tint_gain_code=4*min(255,(tint+Q)>>10),merge="add")
    late=shot.split("FXMerge(",1)[1]
    require("load blender_white;" in late and "load blender;" not in late and "LabelChain(9,-1);" in late and
            "load bday; FindLabel(9); store bday_blend;" in src,"source additive owner")
    def layer_material(name, expected):
        body=src.split(f"  store {name};",1)[0].rsplit("  NewMaterial();",1)[1]
        flags=parameters("MatBase",body)
        require(flags==[f"0,{expected},2,0,#ffff8080"] and parameters("Flat",body)==["#00ffffff"]
                and parameters("MatTexture",body)==["0,0,7"]
                and parameters("MatFinalizer",body)==["0,1,0x0001.0000,0x0000.028f,0x0000.0000"],
                f"material custody: {name}")
        return int(flags[0].split(",")[1])
    # sMBM_TEX modulates constant white RGB by Spline41 diffuse RGB.
    # Layer2D's clear=2 only clears depth. ONE/ONE ignores the zero texture
    # alpha, so there is no RGB alpha gate before or after framebuffer ADD.
    require(layer_material("blender_white",8962)&0x7000==0x2000 and
            layer_material("blender",12290)&0x7000==0x3000,"actual ADD versus nearby MUL material")
    layer,=parameters("Layer2D",late)
    require(layer.startswith("#ff000000,") and re.sub(r"\s","",layer).endswith(
            "2,-1,[0x0001.0000,0x0001.0000],0x0000.0000,[0x0000.8000,0x0000.8000]"),
            "source layer clear and unrotated coverage")
    base=words(re.search(r"^  bday_blend.color = (.*);$",src,re.M)[1])
    layers=dict(version=3,layers=[dict(blend="add",rect_q16=words(layer)[:4],color=field(src,41,4,base))])
    view=parameter(n["viewport"],"duration_ticks",str(stop-start))
    view=parameter(view,"screen_layers",encode(layers))
    view=parameter(view,"rgb_filter",encode(post)).replace("\n  input light_3 light_3.out","")
    n["viewport"]=view
    order=sorted(n)
    return g.split("node camera ",1)[0]+"\n\n".join(n[k] for k in order)+"\n\n"+"\n".join(
        f"layout {k} {20+(i%4)*280} {80+(i//4)*170}" for i,k in enumerate(order))+"\n"

if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__); cli.add_argument("csl",type=Path)
    cli.add_argument("--emit",action="store_true")
    args=cli.parse_args(); value=derive(args.csl)
    if args.emit:
        print(value,end="")
    else:
        require((HERE/"room.nwgraph").read_text()==value,"stock graph differs from its source replay")
        print(sha256(value.encode()).hexdigest())
