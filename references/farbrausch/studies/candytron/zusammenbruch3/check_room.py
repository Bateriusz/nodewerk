"""Generate or check the source-driven isolated room in Candytron's third collapse."""
import argparse
import json
from pathlib import Path
import re
import struct
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "zusammenbruch1"))
from check_collapsed_room import (
    Q, ORIGIN, SOURCE_CLIP, VIEW_SCALE, REFERENCE, ROOM, encode, matrix,
    mul, node, parameter, parameters, recipe, require, source_bytes,
    tick, transform, words,
)
import nw03_compiler as compiler
import nw06_indexed_cage as cage

GRAPH = HERE / "collapsed-room.nwgraph"


def closure(csl, pac):
    src=source_bytes(csl,"CSL").decode("latin1")
    source_bytes(pac,"PAC")
    block=src.split("  store zusammenbruch2;",1)[1].split("  store zusammenbruch3;",1)[0].split("  FXResetAlloc();",1)[1]
    require(block.count("load z1;")==1 and block.count("load walk_scene_room;")==1 and
            block.index("load z1;")<block.index("load walk_scene_room;"),"source first z1, second room")
    cut=re.search(r"t0=(0x00fe\.0000);t1=(0x0108\.d000);[^\n]+\n  \{([^}]+)}",src)
    require(cut is not None and "load Spline_97; zusammenbruch3_walk_room_anim.rotate" in cut[3] and
            "load zusammenbruch3; RenderChain();" in cut[3],"third collapse source callback")
    lo,hi=words(cut[1]+","+cut[2]); start,stop=tick(lo),tick(hi)
    require(stop*147//160 < ((0x1af*60+15)*44100)//132,"cut precedes the finale host quit condition")
    stage=transform(re.search(r"TransScene\(([^;]+)\);\s*LabelScene\(3\);\s*store walk_scene_room;",src)[1])
    outer=transform(re.search(r"load walk_scene_room;\s*TransScene\(([^;]+)\);",block)[1])
    common=transform(parameters("TransScene",block)[-1])
    require(common["scale"]==[1,1,1],"common original transform rigid")
    parent={**common,"translation":[a-b for a,b in zip(common["translation"],ORIGIN,strict=True)]}
    base=words(re.search(r"^  zusammenbruch3_walk_room_anim\.rotate = (.*);$",src,re.M)[1])
    require([v/Q for v in base]==stage["rotation_turns"],"source label 3 rotation base")
    spline=re.search(r"Spline\(3,([^;]*);\s*((?:SplineKey3\([^;]+;\s*)+)store Spline_97;",src)
    k=[words(v) for v in parameters("SplineKey3",spline[2])]
    t,c=words(spline[1])
    curve=dict(version=1,keys=[[v[0],v[1:]] for v in k],base_q16=base,tension_q16=t,continuity_q16=c)
    viewport=parameters("Viewport",block)
    require(len(viewport)==1 and ",0,2,#ff000000," in viewport[0],"source Euler camera")
    cam=words(viewport[0]); zoom=cam[-1]/Q
    def constant(base_q16):
        return dict(version=1,keys=[[0,[0,0,0]]],base_q16=base_q16,tension_q16=0,continuity_q16=0)
    camera=dict(clock=dict(numerator=147,denominator=160,samples_per_beat=20045),
                windows=[dict(local_begin=0,local_end=stop-start,master_begin=start,cut_begin_q16=lo,cut_end_q16=hi)],
                position=constant([v-o*Q for v,o in zip(cam[:3],ORIGIN,strict=True)]),
                euler_radians=constant(cam[3:6]),
                projection_scale=[zoom,zoom*struct.unpack("<f",struct.pack("<f",1.333))[0]],
                near=SOURCE_CLIP[0]*VIEW_SCALE,far=int(SOURCE_CLIP[1]*VIEW_SCALE))
    lamps = []
    for row in parameters("LightScene",block):
        assert len(row.split("],")) == 4
        fields = [words(v) for v in re.findall(r"\[([^\]]+)\]",row)]
        tail=row.split("],")[-1]
        type_code=int(tail.split(",",1)[0])
        color,amb,spec=([int(s[k:k+2],16)/256 for k in (7,5,3)]
                        for s in re.findall(r"#[\da-f]{8}",tail))
        gain=words(tail)
        L=dict(ambient=amb,amplitude=gain[2]/Q,mask=1,specular=spec)
        if type_code==0:
            shifted=mul([x/Q for x in fields[2]],matrix(common["rotation_turns"]))
            L.update(position=[v+t for v,t in zip(shifted,parent["translation"],strict=True)],
                     range=gain[0]/Q,diffuse=color,attenuation=[1,0,0])
        else:
            require(type_code==2,"ordinary directional source class")
            rd=matrix([x/Q for x in fields[1]])[2]
            L.update(direction=mul(rd,matrix(common["rotation_turns"])),color=color)
        lamps.append((type_code,L))
    require([kind for kind,_ in lamps]==[0,2,2,0],"source light order point/directional/directional/point")
    require([round(L["amplitude"] * Q) for _, L in lamps] == [60260,147968,52436,178176],
            "third collapse original lamp amplitudes")
    require((start,stop)==(5541693,5777597) and camera["position"]["base_q16"] == [638463,-1398529,-1369088]
            and camera["euler_radians"]["base_q16"]==[-5778,219648,0] and zoom==1.62890625,
            "third collapse original viewport and cut")
    require(curve["keys"]==[[0,[0,0,0]],[65536,[-768,0,0]]],"third collapse X-only curve")
    # Required stock secondary RGB transport with zero tint and neutral gain;
    # neither the original blur nor the original late blending is modeled.
    post=dict(version=4,pool_extent=[128,64],seed_gain_code=256,
              passes=[dict(kind="quarter",axis="x",weight_code=64,offsets_q2=[0,0,0,0])],
              subtract_rgb8=[0,0,0],tint_gain_code=0,merge="add")
    return camera,stage,outer,parent,curve,lamps,post


def expected(csl,pac):
    camera,stage,outer,parent,curve,lamps,post=closure(csl,pac)
    template=REFERENCE.read_text()
    nodes={n:node(template,n) for n in ("camera","common","screen","viewport",*ROOM)}
    nodes["camera"]=parameter(nodes["camera"],"recipe",encode(camera))
    for n,r in [("room_motion",dict(stages=[stage],rotation_curve=curve)),("room_outer",dict(stages=[outer])),
                ("common",dict(stages=[parent]))]:
        nodes[n]=parameter(nodes[n],"transforms",encode(r))
    for i,(kind,params) in enumerate(lamps):
        name=f"light_{i}"
        version="point@3" if kind==0 else "directional@4"
        nodes[name]=f"node {name} nw.light.{version}.0.0 frequency=frame residency=cpu\n"+"\n".join(
            f"  param {key} "+(" ".join(map(str,value)) if isinstance(value,list) else str(value))
            for key,value in sorted(params.items()))
    view=nodes["viewport"].split("  input ",1)[0].rstrip()
    for key,value in [("draw_groups",encode(dict(version=1,prototype_ids=[0]))),
                      ("duration_ticks",str(camera["windows"][0]["local_end"])),("rgb_filter",encode(post)),
                      ("screen_layers",encode(dict(version=3,layers=[])))]:
        view=parameter(view,key,value)
    nodes["viewport"]=view+"\n  input camera camera.out\n  input mesh_0 room_mesh.out\n  input material_0 room_pass1.out\n  input scene_0 room_scene.out"+"".join(
        f"\n  input light_{i} light_{i}.out" for i in range(len(lamps)))
    order=sorted(nodes)
    output=template.split("node camera ",1)[0]+"\n\n".join(nodes[n] for n in order)+"\n\n"+"\n".join(
        f"layout {n} {20+(i%4)*280} {80+(i//4)*170}" for i,n in enumerate(order))+"\n"
    return output,nodes


def check_graph(actual, output, nodes):
    require(actual.split("node ",1)[0]==output.split("node ",1)[0],"FHD graph profile and timeline settings")
    parsed,diagnostics=compiler.parse_graph_text(actual,source_name="global39.nwgraph")
    require(parsed is not None and not diagnostics,"stock graph syntax and unique owners")
    require(set(parsed.nodes)==set(nodes),"only original declared component owners")
    for n,want in nodes.items():
        require(node(actual,n)==want,n)


def verify(csl,pac,graph):
    output,nodes=expected(csl,pac)
    actual=graph.read_text()
    check_graph(actual,output,nodes)
    cam=recipe(nodes["camera"],"recipe")
    win=cam["windows"][0]
    def phase(local):
        master=win["master_begin"]+local
        beat=(master*147//160)*Q//20045
        return (beat-win["cut_begin_q16"])*Q//(win["cut_end_q16"]-win["cut_begin_q16"])
    end=win["local_end"]
    require([phase(t) for t in (-1,0,end//2,end-1,end)]==[-1,0,32767,65535,65536],
            "third collapse original boundary clock")
    negatives=0
    for name,key,mutate in (
        ("camera","recipe",lambda r: r["euler_radians"]["base_q16"].__setitem__(2,0x5000)),
        ("camera","recipe",lambda r: r["windows"][0].__setitem__("master_begin",5410787)),
        ("room_motion","transforms",lambda r: r["rotation_curve"]["keys"][-1][1].__setitem__(1,-768)),
        ("viewport","rgb_filter",lambda r: r.__setitem__("tint_gain_code",256)),
    ):
        old=nodes[name]
        r=recipe(old,key)
        mutate(r)
        try:
            check_graph(actual.replace(old,parameter(old,key,encode(r)),1),output,nodes)
        except ValueError:
            negatives+=1
        else:
            raise ValueError(f"{name}.{key}: wrong-neighbor control accepted")
    duplicate = actual.replace(nodes["light_0"], nodes["light_0"] + "\n\n" + nodes["light_0"], 1)
    try:
        check_graph(duplicate,output,nodes)
    except ValueError as exc:
        require(str(exc)=="stock graph syntax and unique owners","duplicate rejected at stock parse")
        negatives += 1
    else:
        raise ValueError("duplicate light owner control accepted")
    require(negatives==5,"all wrong-neighbor and duplicate controls executed")
    baked=cage.bake(json.dumps(recipe(nodes["room_cage"],"recipe"),separators=(",",":")),version=2)
    require((baked.vertices,baked.index_count)==(1190,6144),"stock cage refinement")
    view=recipe(nodes["viewport"],"rgb_filter")
    cam=recipe(nodes["camera"],"recipe")["windows"][0]
    print(f"third collapse [{cam['master_begin']},{cam['master_begin']+cam['local_end']}), "
          f"{baked.vertices} refined room vertices, 4 source light roles, 5 rejected controls, neutral transport: {view}")


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("csl",type=Path); parser.add_argument("pac",type=Path)
    parser.add_argument("--graph",type=Path,default=GRAPH)
    parser.add_argument("--emit",action="store_true",help="emit the expected graph to stdout")
    opt=parser.parse_args()
    if opt.emit:
        print(expected(opt.csl,opt.pac)[0],end="")
    else:
        verify(opt.csl,opt.pac,opt.graph)
