"""Portable Event 31 camera, bridge placement and source-ray checks."""
if not __debug__:
    raise SystemExit("Event 31 bridge proof requires assertions; disable -O.")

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
from nw13_scene import camera_state, world_matrix
import nw13_audio
import nw20_composition as composition
import nw20_whole_film as whole

PATH=HERE/"bridge-opnv.nwgraph"
PREFIX=runpy.run_path(str(HERE.parent/"check-linked-prefix.py"))
AT,END=(PREFIX["source_tick"](b) for b in (208,224))
DURATION=END-AT

def linked(folder):
    sample=REPO/"samples/debris-village-study"
    clock=json.loads((sample/"silent-clock.song.json").read_bytes())
    assert all(v["gain"]==0 for v in clock["instruments"])
    clock["duration_ticks"]=DURATION
    (folder/"clock.song.json").write_text(json.dumps(clock,sort_keys=True),encoding="utf-8")
    nwas=nw13_audio.compile_to_nwas(clock)
    master=folder/"event31-linked.nwgraph"
    (folder/PATH.name).write_bytes(PATH.read_bytes())
    header=(sample/"debris-village-study.nwgraph").read_text().split("\nnode ",1)[0]
    master.write_text(header+f"""
node begin nw.film.clip_begin@1.0.0 frequency=initialization residency=logical
node clock nw.film.clock@1.0.0 frequency=initialization residency=logical
node shot nw.film.clip@1.0.0 frequency=initialization residency=logical
  param duration {DURATION}
  param local_start 0
  param label "Source Event 31 OPNV bridge"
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
    o=next(o for o in doc["objects"] if o["id"]=="deck_32532_0")
    o["transform"]["position"][0]+=.001
    assert app.set_parameter("film","scene",[json.dumps(doc)]).valid
    saved=s.save(folder/"studio-bridge-opnv.nwgraph")
    assert GraphEditorSession.open(saved).semantic_digest==s.semantic_digest!=digest
    assert app.undo().valid and s.semantic_digest==digest and s.parameter("film","scene")[0]==original


def chart(x,y,z):
    return (-x/32,y/32,z/32)


def geometry(g,f):
    assert (AT,END,DURATION)==(3055421,3290454,235033)
    scene=f.scene
    o=scene.film_camera_optics
    assert o.aspect==(2,1) and o.duration==DURATION and o.rectangle(1920,1080)==(0,60,1920,960)
    assert [l.mode for l in o.layers]==[35,1]
    assert all(l.frequency==l.amplitude==(0.,0.,0.) for l in o.layers)
    prod=json.loads(g.nodes["film"].params["production"][0])
    source_eye=chart(94,12.5,-130)
    pitch=.04999999701976776
    yaw=(-.17999999225139618,-.08999999612569809)
    assert prod["camera_optics"]["phase"]==[0,1,DURATION]
    assert prod["camera_optics"]["keys"]==[
        [0.,list(source_eye),[pitch,yaw[0],0.],1.],
        [1.,list(source_eye),[pitch,yaw[1],0.],1.],
    ]
    assert len(scene.shots)==1
    assert scene.shots[0].near==.125/32 and scene.shots[0].far==4096/32
    assert scene.shots[0].start_tick==0 and scene.shots[0].end_tick==DURATION
    # Compare stock camera against independent reflected source Euler basis,
    # including near-final active pixel time, without assuming that yaw wait
    # or position resets add a new mode.
    for t in (0,58758,117516,176275,DURATION-1):
        a,b=pitch*tau,(yaw[0]+(yaw[1]-yaw[0])*t/DURATION)*tau
        got=camera_state(scene,t)
        expected=(-cos(a)*sin(b),-sin(a),cos(a)*cos(b))
        assert max(abs(p-q) for p,q in zip(got.position,source_eye,strict=True))<2e-6 and abs(got.vertical_tangent-.5)<2e-6
        assert max(abs(p-q) for p,q in zip(got.forward,expected,strict=True))<2e-6
    assert set(scene.objects)=={*(f"deck_32532_{i}" for i in range(3)),"road_sw","road_se","road_nw","road_ne"}
    for i,z in enumerate((-107.03125,-100.,-92.96875)):
        ident=f"deck_32532_{i}"
        m=world_matrix(scene,ident,0)
        assert tuple(v[3] for v in m[:3])==chart(42.28125,21.59375,z)
        assert tuple(m[k][k] for k in range(3))==(1.25,)*3
        assert all(m[a][b]==0 for a,b in ((0,1),(0,2),(1,0),(1,2),(2,0),(2,1)))
        assert world_matrix(scene,ident,DURATION-1)==m
    assert tuple(float(v)*64 for v in g.nodes["plate_32532"].params["half_extents"])==(18.75,1,4.75)
    for name,x,z in (("sw",-128,-128),("se",128,-128),("nw",-128,128),("ne",128,128)):
        m=world_matrix(scene,"road_"+name,0)
        assert tuple(v[3] for v in m[:3])==chart(x,0,z)
    p=scene.film_point_shadow_casters
    assert p.lights==("point_7664",) and set(p.ids)=={"road_sw","road_se","road_nw","road_ne"}
    (point,)=scene.lights.values()
    assert point.position==chart(76,12,-94) and point.color==(1.,232/255,160/255)
    assert point.intensity==.625 and point.range==8 and point.position_track is None
    assert scene.materials["metal_32514"].emission==(32/255,40/255,56/255)


def change(doc,section,edit):
    d=deepcopy(doc)
    n=d.nodes["film"]
    x=json.loads(n.params[section][0])
    edit(x)
    n.params[section]=[json.dumps(x)]
    return FrameOracle(d,n)


def without(sc,predicate):
    sc["objects"]=[o for o in sc["objects"] if not predicate(o)]


def wrong_clone_origin(sc):
    # The independent Direction near-deck translation is (4,2.125,1);
    # keep this fixture's orientation/scale fixed to isolate the wrong origin.
    for o in sc["objects"]:
        if o["id"].startswith("deck"):
            t=o["transform"]
            t["position"]=[x+y for x,y in zip(t["position"],chart(-50,2.25,101),strict=True)]


def wrong_clone_scale(sc):
    # The other shot's 1.5 vs this shot's 1.25 acts around the source
    # origin, before parent translation, on both dimensions and centers.
    for o in sc["objects"]:
        if o["id"].startswith("deck"):
            i=int(o["id"][-1])
            t=o["transform"]
            t["scale"]=[1.5]*3
            t["position"]=list(chart(54-9.375*1.5,-.125+17.375*1.5,-100+5.625*(i-1)*1.5))


def frozen_camera(p):
    c=p["camera_optics"]
    c["keys"]=[c["keys"][0],[1.,*c["keys"][0][1:]]]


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
    omitted=change(g,"scene",lambda s:without(s,lambda o:o["id"].startswith("deck")))
    origin=change(g,"scene",wrong_clone_origin)
    scale=change(g,"scene",wrong_clone_scale)
    hold=change(g,"production",frozen_camera)
    strip=change(g,"scene",lambda s:without(s,lambda o:o["id"]=="deck_32532_1"))
    for t,x,y,i in ((0,951,62,0),(0,1020,62,1),(0,1227,62,2),
                     (58758,882,62,1),(117516,698,62,1),(176275,537,62,1),
                     (DURATION-1,399,62,1),(DURATION-1,445,62,2)):
        a,b,c,d,e=(primary(r,t,x,y) for r in (f,omitted,origin,scale,hold))
        assert a[0]==f"deck_32532_{i}" and 1.6<a[1]<1.7
        assert b==c==d and b[0] is None
        assert max(abs(m-n) for m,n in zip(a[2],b[2],strict=True))>.01
        if t>=117516:
            assert e[0] is None
        elif t==58758:
            assert e[0]=="deck_32532_0"
        print(json.dumps({"local_tick":t,"pixel":[x,y],"owner":a[0],"depth":a[1],
                          "omitted_wrong_origin_wrong_scale":b[0],"frozen_source_camera":e[0]}))
    a,b=(primary(r,DURATION-1,399,62) for r in (f,strip))
    assert a[0]=="deck_32532_1" and b[0]=="deck_32532_2" and b[1]-a[1]>.10
    assert primary(strip,0,951,62)==primary(f,0,951,62)
    for t,x,y in ((0,1000,900),(DURATION-1,1000,900)):
        r,s=(primary(k,t,x,y) for k in (f,omitted))
        assert r==s and r[0]=="road_se"
    assert primary(f,0,951,59)[0] is None and primary(f,DURATION-1,445,59)[0] is None


def main():
    code,out=PREFIX["validate_cli"](PATH)
    assert not code and out["valid"], out
    g=compiler.load_graph(PATH)
    f=FrameOracle(g,g.nodes["film"])
    geometry(g,f)
    witnesses(g,f)
    with TemporaryDirectory(prefix="debris-event31-bridge-") as tmp:
        folder=Path(tmp)
        linked(folder)
        studio(folder)
    print("PASS: Event 31 OPNV source transforms, reciprocal CPU hits, FHD/QHD/UHD linkage and Studio.")


if __name__=="__main__":
    main()
