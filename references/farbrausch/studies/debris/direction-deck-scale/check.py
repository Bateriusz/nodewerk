"""Portable Event 86 geometric transform and visible distinction proof."""
if not __debug__:
    raise SystemExit("Event 86 deck proof requires assertions; disable -O.")

from collections import Counter
from copy import deepcopy
from hashlib import sha256
import json
from math import isfinite, pi, sin
from pathlib import Path
import runpy
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

HERE=Path(__file__).resolve().parent
REPO=HERE.parents[4]
sys.path.insert(0,str(REPO/"tools"))
import nw03_compiler as compiler
from nw08_editor import GraphEditorSession
from nw08_studio import StudioApplication
from nw13_film import FrameOracle
from nw13_scene import world_matrix
import nw13_audio
import nw20_composition as composition
import nw20_whole_film as whole

PATH=HERE/"direction-deck-scale.nwgraph"
BASE=HERE.parent/"direction-bridges/direction-bridges.nwgraph"
BASE_SHA="fd09d045b55d622293665d7b97bd1085a9c208af8ce12ca897053d35743ae6ce"
PREFIX=runpy.run_path(str(HERE.parent/"check-linked-prefix.py"))
AT,MID,END=(PREFIX["source_tick"](b) for b in (128,144,160))
DURATION=END-AT


def geometry(initial,graph,run):
    assert (AT,MID,END,DURATION)==(1880260,2115292,2350324,470064)
    assert sha256(BASE.read_bytes()).hexdigest()==BASE_SHA
    assert graph.settings==initial.settings and graph.nodes.keys()==initial.nodes.keys()
    for name in initial.nodes:
        a,b=initial.nodes[name],graph.nodes[name]
        assert a.operator_key==b.operator_key and a.inputs==b.inputs
        if name!="film":
            assert a.params==b.params
    old,now=(d.nodes["film"] for d in (initial,graph))
    assert old.params["production"]==now.params["production"]
    a,b=(json.loads(n.params["scene"][0]) for n in (old,now))
    assert b["duration_ticks"]==DURATION and all(b[k]==a[k] for k in a if k!="objects")
    assert [l["id"] for l in b["lights"]]==["light_1037","light_1064"]
    optics=run.scene.film_camera_optics
    assert optics.duration==DURATION and optics.pose(0)[2]==1.5
    assert 1.87499<optics.pose(DURATION-1)[2]<1.875
    for id,dims in ((32532,(18.75,1,4.75)),(32344,(13,1,4.75))):
        assert tuple(float(v)*64 for v in graph.nodes[f"plate_{id}"].params["half_extents"])==dims
    count=Counter()
    for old_ob,o in zip(a["objects"],b["objects"],strict=True):
        name=o["id"]
        assert name==old_ob["id"]
        if not name.startswith("bridge_"):
            assert o==old_ob
            continue
        _,owner,leaf,index,piece,lane=name.split("_")
        owner,leaf,index,piece,lane=map(int,(owner,leaf,index,piece,lane))
        count[owner]+=1
        assert o["transform"]["scale"]==[1.5]*3 and o["parent"]=="road_sw"
        assert set(o)==set(old_ob) and all(o[k]==old_ob[k] for k in o if k!="transform")
        # Repeat 928/930 and Center precede scale 942/944. Check explicit
        # source axes; a correct size with wrong item centers fails here.
        cx=57.75*index + (-9.375 if leaf==32532 else -6.5 + 13*(piece+1))
        cy=17.375
        cz=5.625*(lane-1)
        source=(4+1.5*cz,2.125+1.5*cy,1-1.5*cx) if owner==967 else (
                -55+1.5*cx,-12+1.5*cy,-47+1.5*cz)
        for t in (0,32641,235032,DURATION-1):
            u=t/DURATION
            j=.004999999888241291*sin(2*pi*48*u)
            k=.010000020265579224*sin(2*pi*31*u)
            w=world_matrix(run.scene,name,t)
            reported=(-32*w[0][3]-j,32*w[1][3]-j-k,32*w[2][3]-j)
            assert max(abs(p-q) for p,q in zip(source,reported,strict=True))<.000116
            if owner==967:
                assert abs(w[2][0]-1.5)<1e-10 and abs(w[0][2]+1.5)<1e-10
            else:
                assert all(abs(w[i][i]-1.5)<1e-10 for i in range(3))
    assert count=={965:48,967:24}


def primary(oracle,t,x,y):
    ids=[]
    shade=oracle.renderer.shade
    def watch(hit,*a,**kw):
        ids.append(hit.object_id)
        return shade(hit,*a,**kw)
    with patch.object(oracle.renderer,"shade",watch):
        rgb,depth,_=oracle.sample(t,(x,y,x+1,y+1))
    assert len(ids)==int(isfinite(depth[0]))
    return ids[0] if ids else None,depth[0],tuple(rgb[:3])


def witnesses(initial,graph,run):
    baseline=FrameOracle(initial,initial.nodes["film"])
    variant=deepcopy(initial)
    root=variant.nodes["film"]
    scene=json.loads(root.params["scene"][0])
    for ob in scene["objects"]:
        if ob["id"].startswith("bridge_"):
            ob["transform"]["scale"]=[1.5]*3
    root.params["scene"]=[json.dumps(scene)]
    size_only=FrameOracle(variant,root)
    for t,x,y,correct,prior in (
       (0,480,250,"bridge_967_32344_0_2_2",None),
       (0,345,386,"road_sw","bridge_967_32344_1_2_0"),
       (0,450,780,"bridge_965_32532_1_0_1","road_se"),
       (0,1517,255,"bridge_967_32344_0_1_2","park_16913_12269"),
       (235032,1280,819,"road_sw","bridge_965_32344_0_2_1"),
       (235032,124,900,"bridge_965_32532_1_0_1","r15220_o61_p10"),
       (470063,1308,264,"bridge_967_32344_0_1_2","cube_1196"),
       (470063,1280,819,"bridge_965_32344_0_2_2","bridge_967_32344_0_2_2"),
    ):
        a,b,c=(primary(r,t,x,y) for r in (run,baseline,size_only))
        assert (a[0],b[0])==(correct,prior) and a[0]!=c[0]
        assert abs(a[1]-b[1])>.35 and abs(a[1]-c[1])>.35
        if prior is None:
            assert b[1]==c[1]==float("inf")
        print(json.dumps({"local_tick":t,"pixel":[x,y],"owner":a[0],"depth":a[1],
                          "omitted_source_scale":b[0],"prior_depth":b[1] if isfinite(b[1]) else None,
                          "wrong_size_only":c[0]}))
    # A non-occluded selected witness for each unchanged actor.
    for x,y,id in ((1453,153,"cube_1196"),(293,412,"car_00_33677")):
        a,b=(primary(r,235032,x,y) for r in (run,baseline))
        assert a==b and a[0]==id


def linked(folder):
    sample=REPO/"samples/debris-village-study"
    clock=json.loads((sample/"silent-clock.song.json").read_bytes())
    assert all(v["gain"]==0 for v in clock["instruments"])
    clock["duration_ticks"]=DURATION
    (folder/"clock.song.json").write_text(json.dumps(clock,sort_keys=True),encoding="utf-8")
    nwas=nw13_audio.compile_to_nwas(clock)
    master=folder/"event86-linked.nwgraph"
    (folder/PATH.name).write_bytes(PATH.read_bytes())
    header=(sample/"debris-village-study.nwgraph").read_text().split("\nnode ",1)[0]
    master.write_text(header+f"""
node begin nw.film.clip_begin@1.0.0 frequency=initialization residency=logical
node clock nw.film.clock@1.0.0 frequency=initialization residency=logical
node shot nw.film.clip@1.0.0 frequency=initialization residency=logical
  param duration {DURATION}
  param local_start 0
  param label "Source Event 86 direction"
  param production {PATH.name}
  input previous begin.out
node score nw.film.score@1.0.0 frequency=initialization residency=logical
  param sha256 {sha256(nwas).hexdigest()}
  param source clock.song.json
node sequence nw.film.compose@1.0.0 frequency=initialization residency=logical
  input clips shot.out
  input clock clock.out
  input score score.out
  input titles titles.out
node titles nw.film.title_begin@1.0.0 frequency=initialization residency=logical
""",encoding="utf-8")
    doc=compiler.load_graph(master)
    film=composition.read(doc)
    assert film.end==film.score_end==DURATION and film.score==nwas
    clip,=film.clips
    assert (clip.start,clip.end,clip.local_start)==(0,DURATION,0)
    assert clip.sources=={"graph":sha256(PATH.read_bytes()).hexdigest()}
    for extent in PREFIX["PROFILES"]:
        atlas=whole.overlay_atlas(film,extent)
        _,params,_,frame,_,shaders,scratch=whole.lower_program(doc,film,atlas,extent)
        block,=PREFIX["cue_blocks"](frame)
        assert PREFIX["operands"](block[0])==(0,DURATION,0)
        assert len(shaders)==4 and scratch
        PREFIX["verify_dispatches"](block,shaders,0,16)
        table,=(p for p in params if p.parameter_id==16 and p.type=="film_scene_v1")
        print(json.dumps({"extent":extent,"linked_range":[0,DURATION,0],"roles":len(shaders),
                          "table_sha256":sha256(table.value).hexdigest(),"prepared_bytes":scratch}))


def studio(folder):
    s=GraphEditorSession.open(PATH)
    app=StudioApplication(session=s,pipeline=SimpleNamespace(apply_edit=lambda value:value))
    original=s.parameter("film","scene")[0]
    digest=s.semantic_digest
    doc=json.loads(original)
    o=next(o for o in doc["objects"] if o["id"]=="bridge_965_32532_1_0_1")
    o["transform"]["scale"]=[1.45,1.45,1.45]
    assert app.set_parameter("film","scene",[json.dumps(doc)]).valid
    saved=s.save(folder/"studio-direction-deck-scale.nwgraph")
    assert GraphEditorSession.open(saved).semantic_digest==s.semantic_digest!=digest
    assert app.undo().valid and s.semantic_digest==digest and s.parameter("film","scene")[0]==original


def main():
    code,out=PREFIX["validate_cli"](PATH)
    assert not code and out["valid"],out
    b,g=map(compiler.load_graph,(BASE,PATH))
    run=FrameOracle(g,g.nodes["film"])
    geometry(b,g,run)
    witnesses(b,g,run)
    with TemporaryDirectory(prefix="debris-event86-scale-") as tmp:
        folder=Path(tmp)
        linked(folder)
        studio(folder)
    print("PASS: Event 86 source-scale and reciprocal visibility controls, FHD/QHD/UHD linkage and Studio.")


if __name__=="__main__":
    main()
