"""Generate or check the source-driven isolated room in Candytron's first collapse."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
import struct
import sys

HERE = Path(__file__).resolve().parent
REFERENCE = HERE.parent / "zusammenbruch2" / "room-and-pillow.nwgraph"
ROOT = HERE.parents[4]
sys.path[:0] = [str(REFERENCE.parent), str(ROOT / "tools")]
from check_source import matrix, mul, node, recipe, tick, words
import nw06_indexed_cage as cage

Q = 65536
ORIGIN = (-12,19,23)
SOURCE_CLIP = (.125, 256)
VIEW_SCALE = .25
GRAPH = HERE / "collapsed-room.nwgraph"
ROOM = ("room_cage","room_mesh","room_motion","room_outer","room_pass0","room_pass0_image","room_pass0_texture",
        "room_pass1","room_pass1_image","room_pass1_texture","room_scene")
ORIGINAL = {
    "CSL": "11ef6a83302afd02cd702725558eb5886932f96b79d0deee246ed5b6512b5aeb",
    "PAC": "9993154e2f07d49efde3d7815d003f6dca05050036d39705446c37283bdc0228",
}


def require(ok, label):
    if not ok:
        raise ValueError(label)


def parameters(name, text):
    return re.findall(r"(?<!\w)"+name+r"\(([^;]+)\);",text)


def source_bytes(path, kind):
    data = path.read_bytes()
    require(sha256(data).hexdigest()==ORIGINAL[kind],f"expected final 1.01 {kind}")
    return data


def packed_calls(data):
    pc, table, im, _, _, _, var = struct.unpack_from("<7I",data)
    calls = {}
    while True:
        off, op = pc, data[pc]; pc += 1
        val = None
        if not op:
            val = struct.unpack_from("<i",data,im)[0]; im += 4
        elif op == 0x20:
            val = struct.unpack_from("<I",data,table+8*data[pc])[0]; pc += 1
        elif op in (0x21,0x22,0x23):
            val = int.from_bytes(data[pc:pc+2],"big"); pc += 2
        elif 0x30 <= op < 0x40:
            val = struct.unpack_from("<H",data,var)[0]; var += 2
        elif 0x40 < op < 0x80:
            val = struct.unpack_from("<I",data,table+4*(op-0x40))[0]; op = 0x20
        calls[off]=(op,val)
        if op == 1: break
    for at, op, val in [(1848,55,36), (17418,32,199), (17467,32,199), (17519,32,199), (17568,32,199),
                         (17572,55,26), (17591,32,194), (17613,32,194), (17629,32,266),
                         (17646,33,259), (17666,32,261), (17681,32,260), (17683,53,36)]:
        require(calls[at]==(op,val),f"packed call at {at}")
    require([calls[k] for k in range(17640,17646)]==[(0,x) for x in (0x48000,Q,3*Q,Q,0x2eb00,0)],
            "packed signed-q16 blur arguments")


def transform(row):
    q16=words(row)
    require(len(q16)==9,"expected three source transform vectors")
    return {f:[x/Q for x in q16[i:i+3]] for f,i in (("scale",0),("rotation_turns",3),("translation",6))}


def closure(csl, pac):
    src=source_bytes(csl,"CSL").decode("latin1")
    packed_calls(source_bytes(pac,"PAC"))
    block=src.split("  store bday;",1)[1].split("  store zusammenbruch;",1)[0].split("  store z1;",1)[1]
    require(block.count("load z1;")==1 and block.count("load walk_scene_room;")==1 and
            block.index("load z1;")<block.index("load walk_scene_room;"),"source first z1, second room")
    cut=re.search(r"t0=(0x00f5\.6000);t1=(0x00f8\.0000);[^\n]+\n  \{([^}]+)}",src)
    require(cut is not None and "load Spline_47; zusammenbruch_babe_walk.parameter" in cut[3] and
            "load Spline_48; zusammenbruch_walk_room_anim.rotate" in cut[3] and
            "load zusammenbruch; RenderChain();" in cut[3],"first collapse source callback")
    lo,hi=words(cut[1]+","+cut[2]); start,stop=tick(lo),tick(hi)
    require(stop*147//160 < ((0x1af*60+15)*44100)//132,"cut precedes the finale host quit condition")
    stage=transform(re.search(r"TransScene\(([^;]+)\);\s*LabelScene\(3\);\s*store walk_scene_room;",src)[1])
    outer=transform(re.search(r"load walk_scene_room;\s*TransScene\(([^;]+)\);",block)[1])
    common=transform(parameters("TransScene",block)[-1])
    require(common["scale"]==[1,1,1],"common original transform rigid")
    parent={**common,"translation":[a-b for a,b in zip(common["translation"],ORIGIN,strict=True)]}
    base=words(re.search(r"^  zusammenbruch_walk_room_anim\.rotate = (.*);$",src,re.M)[1])
    require([v/Q for v in base]==stage["rotation_turns"],"source label 3 rotation base")
    spline=re.search(r"Spline\(3,([^;]*);\s*((?:SplineKey3\([^;]+;\s*)+)store Spline_48;",src)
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
    require("FXColor" not in block.split("FXWideBlur(",1)[0] and not parameters("Layer2D",block),
            "no prefilter and no late screen layer")
    wide=parameters("FXWideBlur",block)[0]
    tint=parameters("FXColor",block)[0]
    merge=parameters("FXMerge",block)[0]
    require(wide.split(",")[2:4]==["3","1"] and wide.endswith(",0"),"small diamond into 128x64")
    radius,minimum,amplify=words(wide)
    offset=radius
    while offset>=minimum: offset//=2
    taps=[]
    while offset<radius:
        divisor=4096 if not taps else 8192
        require(offset%divisor==0,"exact tap grid")
        x=offset//divisor
        tap=dict(weight_code=(amplify//2 if offset*2>=radius else Q)>>10)
        tap["offsets_q4" if not taps else "offsets_q3"]=[[-x,0],[x,0],[0,-x],[0,x]]
        if taps: tap["kind"]="xy_eighth"
        taps.append(tap)
        offset*=2
    require(len(taps)==3 and tint.startswith("3,#") and merge.startswith("0,") and merge.endswith(",0,-1")
            and words(tint)[:-1]==[Q,Q,0,Q//2,Q//2] and words(merge)[1:]==[Q,Q,0,Q//2,Q//2],
            "three real tap stores, subtract then additive presentation")
    col=re.search(r"#[0-9a-f]{8}",tint)[0]
    post=dict(version=7,pool_extent=[128,64],direct_seed=taps[0],passes=taps[1:],
              subtract_rgb8=[int(col[i:i+2],16) for i in (3,5,7)],
              tint_gain_code=4*min(255,max(0,(words(tint)[-1]+Q)>>10)),merge="add")
    return camera,stage,outer,parent,curve,lamps,post


def encode(value):
    return json.dumps(json.dumps(value,separators=(",",":")))


def parameter(block,key,value):
    updated,count=re.subn(r"^  param "+key+r" .*$",lambda _: "  param "+key+" "+value,block,flags=re.M)
    require(count==1,"unique stock parameter "+key)
    return updated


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


def verify(csl,pac,graph):
    output,nodes=expected(csl,pac)
    actual=graph.read_text()
    require(actual.split("node ",1)[0]==output.split("node ",1)[0],"FHD graph profile and timeline settings")
    require(set(re.findall(r"^node (\w+) ",actual,re.M))==set(nodes),"only original declared component owners")
    for n,want in nodes.items():
        require(node(actual,n)==want,n)
    baked=cage.bake(json.dumps(recipe(nodes["room_cage"],"recipe"),separators=(",",":")),version=2)
    require((baked.vertices,baked.index_count)==(1190,6144),"stock cage refinement")
    view=recipe(nodes["viewport"],"rgb_filter")
    cam=recipe(nodes["camera"],"recipe")["windows"][0]
    print(f"first collapse [{cam['master_begin']},{cam['master_begin']+cam['local_end']}), "
          f"{baked.vertices} refined room vertices, 4 source light roles, FX: {view}")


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
