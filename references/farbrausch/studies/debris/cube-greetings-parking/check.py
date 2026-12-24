"""Portable Event 37 placement, camera-cut and pixel ownership check."""
if not __debug__:
    raise SystemExit("Event 37 parking proof requires assertions; disable -O.")

from copy import deepcopy
from hashlib import sha256
import json
from math import cos, isfinite, sin, tau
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

PATH=HERE/"cube-greetings-parking.nwgraph"
PREFIX=runpy.run_path(str(HERE.parent/"check-linked-prefix.py"))
AT,END=(PREFIX["source_tick"](b) for b in (176,192))
DURATION=END-AT

def linked(folder):
    sample=REPO/"samples/debris-village-study"
    clock=json.loads((sample/"silent-clock.song.json").read_bytes())
    assert all(v["gain"]==0 for v in clock["instruments"])
    clock["duration_ticks"]=DURATION
    (folder/"clock.song.json").write_text(json.dumps(clock,sort_keys=True),encoding="utf-8")
    nwas=nw13_audio.compile_to_nwas(clock)
    master=folder/"event37-linked.nwgraph"
    (folder/PATH.name).write_bytes(PATH.read_bytes())
    header=(sample/"debris-village-study.nwgraph").read_text().split("\nnode ",1)[0]
    master.write_text(header+f"""
node begin nw.film.clip_begin@1.0.0 frequency=initialization residency=logical
node clock nw.film.clock@1.0.0 frequency=initialization residency=logical
node shot nw.film.clip@1.0.0 frequency=initialization residency=logical
  param duration {DURATION}
  param local_start 0
  param label "Source Event 37 parking"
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
    o=next(o for o in doc["objects"] if o["id"]=="parking_29438_0_6")
    o["transform"]["position"][0]+=.001
    assert app.set_parameter("film","scene",[json.dumps(doc)]).valid
    saved=s.save(folder/"studio-cube-greetings-parking.nwgraph")
    assert GraphEditorSession.open(saved).semantic_digest==s.semantic_digest!=digest
    assert app.undo().valid and s.semantic_digest==digest and s.parameter("film","scene")[0]==original


def chart(x,y,z):
    return (-x/32,y/32,z/32)


def geometry(g,f):
    assert (AT,END,DURATION)==(2585357,2820389,235032)
    sc=f.scene
    o=sc.film_camera_optics
    assert o.aspect==(2,1) and o.duration==DURATION and o.rectangle(1920,1080)==(0,60,1920,960)
    assert [l.mode for l in o.layers]==[35,1]
    assert o.layers[0].frequency==(9.125,10.75,0)
    assert o.layers[0].amplitude==(.010999999940395355,.007000000681728125,0)
    prod=json.loads(g.nodes["film"].params["production"][0])
    exact_eye=chart(-85,1.625,-17)
    assert prod["camera_optics"]["phase"]==[0,1,DURATION]
    assert prod["camera_optics"]["keys"]==[
        [0.,list(exact_eye),[-.009999999776482582,.21599999070167542,0.],1.5],
        [.10000000149011612,list(exact_eye),[-.009999999776482582,.21599999070167542,0.],1.5],
        [.20000000298023224,list(exact_eye),[-.019999999552965164,.21599999070167542,0.],1.],
        [1.,list(exact_eye),[-.029999999329447746,.21599999070167542,0.],1.],
    ]
    assert sc.shots[0].near==.125/32 and sc.shots[0].far==4096/32
    assert sc.shots[0].start_tick==0 and sc.shots[0].end_tick==DURATION
    assert o.pose(0)[0]==exact_eye and o.pose(0)[2]==1.5
    assert abs(o.pose(round(.2*DURATION))[2]-1.)<2e-6 and abs(o.pose(DURATION-1)[2]-1.)<2e-6
    m=world_matrix(sc,"parking_29482_0_0",0)
    assert tuple(row[3] for row in m[:3])==chart(25,3,-14)
    assert [m[k][k] for k in range(3)]==[-1.,1.,-1.]
    for gkey,dim in (("shape_29482",(47.,6.,43.625)),("shape_29438",(.5,23.5,.75))):
        assert tuple(64*float(v) for v in g.nodes[gkey].params["half_extents"])==dim
    count=0
    for row in (0,1):
        for i in range(8):
            ident=f"parking_29438_{row}_{i}"
            m=world_matrix(sc,ident,0)
            # Original X repeat starts zero, emits 0..38.5 and uses one
            # combined X Center before house translation and group turn.
            at=chart(44.25-5.5*i,11.75,(-21,-7)[row])
            assert tuple(v[3] for v in m[:3])==at
            assert [m[k][k] for k in range(3)]==[(-1.,1.)[row],1.,(-1.,1.)[row]]
            assert world_matrix(sc,ident,DURATION-1)==m
            count+=1
    assert count==16 and len(sc.objects)==21
    p=sc.film_point_shadow_casters
    assert p.lights==("point_8381","point_8566") and set(p.ids)=={"road_sw","road_se","road_nw","road_ne"}
    assert tuple(sc.lights)==tuple("point_"+n for n in ("8381","8566","8544","8545"))
    assert sc.lights["point_8381"].position==chart(-44,64,-92)
    for i,coords,intensity,distance in (
       ("8566",(0,16,8),2,42),
       ("8544",(-12,6.875,-6),1,24),("8545",(4,28,-6),.75,23.875),
    ):
        x,y,z=coords
        a=.2199999988079071*tau
        l=sc.lights["point_"+i]
        assert l.position_track is None and (l.intensity,l.range)==(intensity,distance/32)
        assert max(abs(u-v) for u,v in zip(l.position,chart(-56+x*cos(a)+z*sin(a),y,-12-x*sin(a)+z*cos(a)),strict=True))<2e-15
    assert sc.materials["brick_37354"].emission==(32/255,48/255,56/255)


def change(doc,section,edit):
    d=deepcopy(doc)
    n=d.nodes["film"]
    x=json.loads(n.params[section][0])
    edit(x)
    n.params[section]=[json.dumps(x)]
    return FrameOracle(d,n)


def without(sc,predicate):
    sc["objects"]=[o for o in sc["objects"] if not predicate(o)]


def wrong_half_turn(sc):
    for o in sc["objects"]:
        if o["id"].startswith("parking"):
            p=o["transform"]
            p["position"][0]*=-1
            p["position"][2]*=-1
            p["rotation"][1]+=180.


def fixed_camera(pr):
    c=pr["camera_optics"]
    c["keys"]=[c["keys"][0],[1.,*c["keys"][0][1:]]]
    c["layers"][0]["amplitude"]=[0.,0.,0.]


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


def witnesses(g,f):
    absent=change(g,"scene",lambda s:without(s,lambda o:o["id"].startswith("parking")))
    pier=change(g,"scene",lambda s:without(s,lambda o:o["id"]=="parking_29438_0_7"))
    slab=change(g,"scene",lambda s:without(s,lambda o:o["id"]=="parking_29482_0_0"))
    wrong=change(g,"scene",wrong_half_turn)
    freeze=change(g,"production",fixed_camera)
    # Pin lit channels rather than demand the contrast introduced by disabled ambient 8616.
    expected_rgb = {
        (0,1336,306):(.232821,.289092,.308512),(0,1116,342):(.221749,.279713,.302260),
        (0,1116,558):(.215018,.274012,.298459),(23503,1094,306):(.220740,.278858,.301690),
        (23503,1314,306):(.233917,.290020,.309131),(23503,1248,540):(.235436,.291307,.309989),
        (47006,984,630):(.211332,.270890,.296377),(47006,1204,450):(.232715,.289002,.308452),
        (DURATION-1,1116,684):(.217754,.276330,.300004),
    }
    for t,x,y,name in ((0,1336,306,"parking_29438_0_7"),(0,1116,342,"parking_29438_1_6"),
                       (0,1116,558,"parking_29482_0_0"),(23503,1094,306,"parking_29438_1_7"),
                       (23503,1314,306,"parking_29438_0_5"),(23503,1248,540,"parking_29482_0_0"),
                       (47006,984,630,"parking_29482_0_0"),(47006,1204,450,"parking_29438_0_7"),
                       (DURATION-1,1116,684,"parking_29482_0_0")):
        hit,no,wrong_hit=(primary(r,t,x,y) for r in (f,absent,wrong))
        assert hit[0]==name and 2.6<hit[1]<3.8
        assert no[0] is None and hit[2]!=no[2]
        assert max(abs(p-q) for p,q in zip(hit[2],expected_rgb[t,x,y],strict=True))<0.000002
        assert wrong_hit[0]!=name or abs(wrong_hit[1]-hit[1])>.8
        print(json.dumps({"local_tick":t,"pixel":[x,y],"owner":name,"depth":hit[1],
                          "omitted_assembly":"clear","wrong_half_turn_owner":wrong_hit[0],
                          "wrong_half_turn_depth":wrong_hit[1] if isfinite(wrong_hit[1]) else None}))
    first,second=(primary(r,47006,1204,450) for r in (f,pier))
    assert first[0]=="parking_29438_0_7" and second[0]=="parking_29438_0_6" and second[1]-first[1]>.16
    assert primary(slab,0,1116,558)[0]=="parking_29438_1_7"
    assert primary(slab,0,1116,342)==primary(f,0,1116,342)
    assert primary(pier,0,1116,558)==primary(f,0,1116,558)
    assert primary(freeze,23503,1248,540)[0] is None
    assert primary(freeze,DURATION-1,1116,684)[0]=="road_sw"
    for t in (0,DURATION-1):
        a,b=(primary(r,t,1000,900) for r in (f,absent))
        assert a==b and a[0]=="road_sw"


def main():
    code,out=PREFIX["validate_cli"](PATH)
    assert not code and out["valid"], out
    g=compiler.load_graph(PATH)
    f=FrameOracle(g,g.nodes["film"])
    geometry(g,f)
    witnesses(g,f)
    with TemporaryDirectory(prefix="debris-event37-parking-") as tmp:
        folder=Path(tmp)
        linked(folder)
        studio(folder)
    print("PASS: Event 37 source parking slab/16 piers, reciprocal CPU hits, FHD/QHD/UHD linkage and Studio.")


if __name__=="__main__":
    main()
