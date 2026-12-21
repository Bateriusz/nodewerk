"""Apply finale source placement, motion and materials to the pinned start003 key-3 donor cage."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
import sys

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[4]
sys.path[:0]=[str(HERE.parent/"sprung-room"),str(HERE.parent/"zusammenbruch2"),str(ROOT/"tools")]
from check_room import Q, encode, field, matrix, mul, node, parameter, parameters, require, source_bytes, transform, words
from check_source import recipe

def pin(path,digest):
    raw=path.read_bytes()
    require(sha256(raw).hexdigest()==digest,f"different received source: {path.name}")
    return raw.decode("latin1" if path.suffix==".cpp" else "utf-8")

def build(csl,native):
    src=source_bytes(csl,"CSL").decode("latin1")
    cpp=pin(native,"6f33d7b23a498f42303f770e160d0eefb020787f8e9ac6921e03e57400f03769")
    require("i = (Anim0 + phase*(Anim1-Anim0))*1024;" in cpp and
            "RecMat.Array[gma->MatrixIndex].Mul4(gma->OMat,mat);" in cpp,"actual fixed-key and transform closure")
    real=src.split("  store bunt;",1)[1].split("  store real_end;",1)[0]
    prior=src.split("  store start004;",1)[1].split("  store start003;",1)[0]
    source_pick='Babe("babe.mesh",3,[3,3],0x0000.0249,0);'
    earlier_pick='Babe("babe.mesh",19,[3,3],0x0000.0000,1);'
    require(source_pick in real and earlier_pick in prior,"fixed key 3 in both scenes")
    actor,remaining=real.split("  store _temp0013;",1)
    require("  AnimLabel(10,0);" in actor and "load blue_room_babe_mat;" in actor
            and parameters("Subdivide",actor)==parameters("Subdivide",prior)==["0x0000.0000,0x0001.0000,2"],
            "actor's original mesh/rotation/pass relationship")
    start,=parameters("Transform",prior)
    end,=parameters("Transform",actor)
    old,new=(transform(t.split(",",1)[1]) for t in (start,end))
    require(old["rotation_turns"]==new["rotation_turns"]==[0,0,0],"only undo the proven earlier affine")
    scale0,scale1=old["scale"][0],new["scale"][0]
    require(old["scale"]==[scale0]*3 and new["scale"]==[scale1]*3,"uniform modifier scales")
    base_spline=words(re.search(r"^  real_end_end_rot\.rotate = (.*);$",src,re.M)[1])
    require("load real_end; FindLabel(10); store real_end_end_rot;" in src and
            "load Spline_88; real_end_end_rot.rotate = real_end_end_rot.rotate + SplineCalc3(time);" in src,
            "original varying rigid rotation")
    fixtures=ROOT/"samples/candytron"
    earlier=pin(fixtures/"start003.nwgraph","edc6e3dfaa58a04ca4769ff00384192d952971d16521b3c853f27d6e3ba243e6")
    same_material=pin(fixtures/"blau_raum_fx8.nwgraph","1405a8653348e0b4850d044a4a7dc80fe5cac6e106b05f6cb049c176eb10a6a8")
    isolated=pin(HERE.parent/"real-end-beam-post"/"beam.nwgraph","aa07ccd034ca1292069c0825a3028cac17631e9e6d91c070755c42fbc92000db")
    old_cage=recipe(node(earlier,"actor_surface"),"recipe")
    raw=re.search(r"^  param recipe (.*)$",node(earlier,"actor_surface"),re.M)[1]
    require(sha256(json.loads(raw).encode()).hexdigest()=="abc58a74ddf8aa47d20080b123824cbf098b84fe2ee1119bd2311ac3a7e82a10",
            "historically received key-3 cage changed")
    template=recipe(node(same_material,"actor_cage"),"recipe")
    require(all(old_cage[k]==template[k] for k in ("faces","twins","creases")),"cannot borrow foreign topology")
    # Retain the donor occurrence's UVs; neither these nor the positions
    # are an original finale dither replay. Fixed uniform mesh
    # scale/translation commute with Catmull–Clark, subject to finite rounding.
    points=[[(x-t0)*scale1/scale0+t1 for x,t0,t1 in zip(p,old["translation"],new["translation"],strict=True)]
            for p in old_cage["positions"]]
    actor_cage=dict(old_cage,version=2,positions=points,source_halfedges=template["source_halfedges"])
    shared=parameters("TransScene",remaining.split("  Viewport(",1)[0])
    attach,common=tuple(map(transform,shared))
    require(actor.index("LightScene(")<actor.index(source_pick) and len(shared)==2 and
            "  AddScene();" in remaining,"source lamp, actor and beam group order")
    scale=common["scale"]
    require(scale==[scale[0]]*3,"the common transform cannot shear a light direction")
    beam_stage=recipe(node(isolated,"beam_pose"),"transforms")["stages"]
    require(beam_stage==[common],"scene and bar need the same common transform")
    # Original REC replay post-multiplies the initial mesh matrix by Label10
    # before refinement. Uniform scale and rigid rotation preserve that shape.
    move=dict(stages=[dict(scale=[1,1,1],rotation_turns=[v/Q for v in base_spline],translation=[0,0,0])],
              rotation_curve=field(src,88,3,base_spline))
    light_words,=parameters("LightScene",actor)
    v=[words(s) for s in re.findall(r"\[([^\]]+)\]",light_words)]
    tail=light_words.split("],")[-1]
    require(v[0]==[Q]*3 and tail.startswith("2,0,0,"),"one authored directional lamp")
    light_axis=mul(matrix([k/Q for k in v[1]])[2],matrix(common["rotation_turns"]))
    col=[int(h[i:i+2],16)/256 for h in re.findall(r"#[\da-f]{8}",tail) for i in (7,5,3)]
    gain=words(tail)[2]/Q
    lamp={"amplitude":gain,"direction":light_axis,"color":col[:3],"ambient":col[3:6],"specular":col[6:],"mask":1}
    def graph_node(name,op,freq,res,body):
        return f"node {name} {op} frequency={freq} residency={res}\n"+body
    def st(name,raw,parent=""):
        return graph_node(name,"nw.scene.affine@7.0.0","initialization","cpu",
                          "  param transforms "+encode(raw)+(f"\n  input parent {parent}.out" if parent else ""))
    nodes={name:node(isolated,name) for name in re.findall(r"^node (\w+) ",isolated,re.M) if name!="required_light_slot"}
    for i in (0,1):
        for suffix in ("","_image","_texture"):
            name=f"actor_pass{i}{suffix}"
            nodes[name]=node(same_material,name)
    nodes.update(actor_cage=graph_node("actor_cage","nw.mesh.indexed_cage@2.0.0","initialization","logical",
                                      "  param recipe "+encode(actor_cage)),
                 actor_mesh=node(same_material,"actor_mesh"), actor_scene=node(same_material,"actor_scene"),
                 actor_motion=st("actor_motion",move,"actor_attach"),actor_attach=st("actor_attach",{"stages":[attach]},"beam_pose"))
    nodes["final_light"]=graph_node("final_light","nw.light.directional@4.0.0","frame","cpu","\n".join(
        f"  param {key} "+(" ".join(map(str,value)) if isinstance(value,list) else str(value)) for key,value in sorted(lamp.items())))
    viewport=parameter(nodes["viewport"],"draw_groups",encode(dict(version=1,prototype_ids=[0,1])))
    viewport=re.sub(r"^  input (mesh|material|scene)_0 ","  input \\1_1 ",viewport,flags=re.M)
    nodes["viewport"]=viewport.replace("  input light_0 required_light_slot.out","\n".join([
        "  input mesh_0 actor_mesh.out","  input material_0 actor_pass1.out","  input scene_0 actor_scene.out",
        "  input light_0 final_light.out"]))
    order=sorted(nodes)
    return isolated.split("node camera ",1)[0]+"\n\n".join(nodes[name] for name in order)+"\n\n"+"\n".join(
        f"layout {name} {20+(i%4)*280} {80+(i//4)*170}" for i,name in enumerate(order))+"\n"


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("csl",type=Path); cli.add_argument("genmesh",type=Path)
    cli.add_argument("--emit",action="store_true")
    args=cli.parse_args(); value=build(args.csl,args.genmesh)
    if args.emit:
        print(value,end="")
    else:
        require((HERE/"scene.nwgraph").read_text()==value,"checked graph differs")
        print(sha256(value.encode()).hexdigest())
