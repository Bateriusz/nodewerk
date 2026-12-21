"""Verify the authored Event 57 street and Southcentral slice; no CI/device."""
if not __debug__:
    raise SystemExit("Event 57 proof requires assertions; disable -O and PYTHONOPTIMIZE.")

from copy import deepcopy
from hashlib import sha256
import json
from math import cos, isfinite, isinf, sin, tau
from pathlib import Path
import runpy
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[4]
sys.path.insert(0, str(REPO / "tools"))

from film_camera_layered import vector_perlin
import nw03_compiler as compiler
from nw08_editor import GraphEditorSession
from nw08_studio import StudioApplication
import nw13_audio
from nw13_film import FrameOracle
import nw20_composition as composition
import nw20_whole_film as whole

PATH = HERE / "sound-07.nwgraph"
VISUALS = HERE.parent / "visuals-02/visuals-02.nwgraph"
PREFIX = runpy.run_path(str(HERE.parent / "check-linked-prefix.py"))
START, STOP, FULL_END = (PREFIX["source_tick"](b) for b in (96,112,128))
DURATION, SPAN = FULL_END-START, STOP-START

# Four brick wall and two concrete roof primitives, from the pinned source.
# The constructor is one cell and flag 4 adds half the original source height.
SOLIDS = {
    19853: ((18,.25,38),(-14,28,-39),15,"roof_31512"),
    19860: ((8,.25,12),(-11,30.375,-28),11,"roof_31512"),
    19856: ((18,30,.25),(-14,0,-58),15,"brick_11921"),
    19859: ((18,30,.25),(-14,0,-20),15,"brick_11921"),
    19857: ((.25,30,38),(-23,0,-39),15,"brick_11921"),
    19858: ((.25,30,38),(-5,0,-39),15,"brick_11921"),
}
# Blob 1109 mode 0, not fixed-target. Two keys and zero T/C give a
# single mathematically linear Hermite segment; actual packed work is tested.
FIRST = (-23.87415885925293,32.83708572387695,9.025644302368164,
         .054999999701976776,.09452491253614426,0.,1.)
LAST = (-23.382558822631836,32.44991683959961,9.753676414489746,
        .04999999701976776,.09452491253614426,0.,1.125)
AMP = .01599999889731407


def matrix(x,y,z):
    a,b,c = sin(x),sin(y),sin(z)
    p,q,r = cos(x),cos(y),cos(z)
    return ((q*r,q*c,-b),
            (-p*c+a*b*r,p*r+a*b*c,a*q),
            (a*c+p*b*r,-a*r+p*b*c,p*q))


def source_geometry(graph,run):
    doc,opts = [json.loads(graph.nodes["film"].params[k][0]) for k in ("scene","production")]
    assert (START,STOP,FULL_END,DURATION,SPAN)==(1410195,1645227,1880260,470065,235032)
    assert doc["duration_ticks"]==DURATION and doc["cuts"]==[0]
    assert doc["cameras"][0]["id"]=="camera_1156"
    assert opts["camera_optics"]=={
        "version":3,"mode":"layered_zoom","content_aspect":[2,1],"phase":[0,1,DURATION],
        "keys":[[i,[-p[0]/32,p[1]/32,p[2]/32],list(p[3:6]),p[6]]
                for i,p in enumerate((FIRST,LAST))],
        "layers":[dict(mode=35,frequency=[3.125,3.125,0],amplitude=[AMP,AMP,0]),
                  dict(mode=1,frequency=[0,0,0],amplitude=[0,0,0])],
    }
    objects = {o["id"]:o for o in doc["objects"]}
    assert len(objects)==10 and all("tracks" not in o and "parent" not in o for o in objects.values())
    for i,(size,at,flag,owner) in SOLIDS.items():
        name = f"central_{i}"
        x,y,z = objects[name]["transform"]["position"]
        expected = (7+at[0],.125+at[1]+(size[1]/2 if flag&4 else 0),75+at[2])
        assert (-x*32,y*32,z*32)==expected and objects[name]["material"]==owner
        geom = graph.nodes[objects[name]["geometry"]]
        assert geom.operator_id=="nw.geom.box" and tuple(float(v)*64 for v in geom.params["half_extents"])==size
    roads = [o for o in doc["objects"] if o["id"].startswith("road_")]
    assert {tuple(o["transform"]["position"]) for o in roads}=={(x,0,z) for x in (-4,4) for z in (-4,4)}
    assert opts["point_shadow_casters"]==dict(version=2,lights=["point_948"],exclude=[o["id"] for o in roads])
    face, = opts["finite_patches"]["prototypes"]
    assert face=={"geometry":"shape_13465","faces":[dict(origin=[-4,0,4],u=[8,0,0],
                                                   v=[0,0,-8],corners=4,corner2=[1,1],sides="front")]}
    assert [(l["id"],l["position"],l["intensity"],l["range"]) for l in doc["lights"]]==[
        ("point_948",[1.25,1.50390625,-2.5],2.25,5.),
        ("point_950",[-.1640625,1.27734375,2.],1.,2.)]
    optics = run.scene.film_camera_optics
    assert optics.rectangle(1920,1080)==(0,60,1920,960)
    for t in (0,1,58000,117516,177999,SPAN-1,SPAN,DURATION):
        u=t/DURATION
        a=[x+(y-x)*u for x,y in zip(FIRST,LAST,strict=True)]
        reference=matrix(*(x*tau for x in a[3:6]))
        if 0<t<DURATION:
            # The existing Perlin table is shared. Recompute the sampled
            # source basis, local composition and lens independently.
            nx,ny,_=vector_perlin((3.125*u,3.125*u,0))
            shade=matrix(nx*AMP,ny*AMP,0)
            reference=tuple(tuple(sum(q*r for q,r in zip(row,col,strict=True))
                                  for col in zip(*reference,strict=True)) for row in shade)
        eye,rows,zoom=optics.pose(t)
        assert max(abs(p-q) for p,q in zip(eye,(-a[0]/32,a[1]/32,a[2]/32),strict=True))<6e-7
        assert max(abs(p-q) for row,val in zip(rows,reference,strict=True)
                   for p,q in zip(row,val,strict=True))<6e-6
        assert abs(zoom-a[6])<6e-7
    # Audited phase conversion, not a claim about a sample-identical legacy engine.
    phase_bound=max(abs(t/DURATION - max(0.,(((START+t)*44100//48000)*65536//1687//8-96*65536)/(32*65536)))
                    for t in range(SPAN))
    assert phase_bound<1.8e-6
    print(json.dumps({"active_ticks":SPAN,"max_integer_clock_phase_delta":phase_bound,
                      "last_phase":(SPAN-1)/DURATION}))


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


def visibility(graph,run):
    def alternate(mode):
        g=deepcopy(graph)
        n=g.nodes["film"]
        s,p=[json.loads(n.params[k][0]) for k in ("scene","production")]
        if mode=="onlyroad":
            s["objects"]=[o for o in s["objects"] if o["id"].startswith("road_")]
        elif mode=="without72":
            for o in s["objects"]:
                if o["id"].startswith("central_"):
                    o["transform"]["position"][2]-=72/32
        elif mode=="no_shaker":
            p["camera_optics"]["layers"][0]["amplitude"]=[0,0,0]
        elif mode=="wrong_stretch":
            s["duration_ticks"]=s["cameras"][0]["shots"][0]["end_tick"]=p["camera_optics"]["phase"][2]=SPAN
        else:
            assert False, mode
        n.params["scene"],n.params["production"]=[json.dumps(s)],[json.dumps(p)]
        return FrameOracle(g,n)
    omit,wrong,still,stretch=(alternate(x) for x in ("onlyroad","without72","no_shaker","wrong_stretch"))
    for t,xy,i,behind in (
        (0,(1648,346),19856,"road_13497_ne"),
        (0,(712,314),19853,None),
        (58000,(820,250),19860,None),
        (117516,(496,250),19857,None),
        (SPAN-1,(712,250),19860,None),
        (SPAN-1,(856,282),19859,None),
    ):
        owner,depth,rgb=primary(run,t,*xy)
        absent,far,prior=primary(omit,t,*xy)
        assert owner==f"central_{i}" and .5<depth<1.7 and absent==behind and far>depth+4 and prior!=rgb
        assert primary(wrong,t,*xy)==(absent,far,prior)
        print(json.dumps({"tick":t,"pixel":xy,"front":owner,"depth":depth,"without_southcentral":absent}))
    assert primary(still,0,712,314)==primary(run,0,712,314)
    assert primary(run,117516,496,250)[0]=="central_19857"
    assert primary(still,117516,496,250)[:2]==(None,float("inf"))
    late=primary(run,SPAN-1,712,250)
    wrong_late=primary(stretch,SPAN-1,712,250)
    assert late[0]=="central_19860" and wrong_late[0]=="central_19859" and wrong_late[1]-late[1]>.11
    assert primary(run,117516,960,1020)==(None,float("inf"),(0.,0.,0.))
    assert isfinite(primary(run,117516,960,1019)[1])


def linked(folder):
    master,text,join,credits_end,credits_phase,score_hash=PREFIX["make_prefix"](folder)
    assert (join,credits_end,credits_phase)==(705098,940130,235033)
    for src in (VISUALS,PATH):
        (folder/src.name).write_bytes(src.read_bytes())
    clock_path=folder/"test-clock.song.json"
    score=json.loads(clock_path.read_bytes())
    score["duration_ticks"]=STOP
    clock_path.write_text(json.dumps(score,sort_keys=True),encoding="utf-8")
    nwas=nw13_audio.compile_to_nwas(score)
    text=text.replace(score_hash,sha256(nwas).hexdigest()).replace("input clips event55.out","input clips event57.out")
    text+=f"""
node event52 nw.film.clip@1.0.0 frequency=initialization residency=logical
  param duration {START-credits_end}
  param local_start 0
  param label "Source visuals 64-96"
  param production {VISUALS.name}
  input previous event55.out
node event57 nw.film.clip@1.0.0 frequency=initialization residency=logical
  param duration {SPAN}
  param local_start 0
  param label "Sound 07 study slice 96-112"
  param production {PATH.name}
  input previous event52.out
"""
    master.write_text(text,encoding="utf-8")
    g=compiler.load_graph(master)
    film=composition.read(g)
    expected=((0,join,0),(join,credits_end,credits_phase),(credits_end,START,0),(START,STOP,0))
    assert film.score==nwas and film.score_end==film.end==STOP
    assert tuple((c.start,c.end,c.local_start) for c in film.clips)==expected
    assert film.clips[-1].sources=={"graph":sha256(PATH.read_bytes()).hexdigest()}
    def active(t):
        return [(i,t-c.start+c.local_start) for i,c in enumerate(film.clips) if c.start<=t<c.end]
    assert active(START-1)==[(2,470064)] and active(START)==[(3,0)]
    assert active(STOP-1)==[(3,SPAN-1)] and active(STOP)==[]
    for extent in PREFIX["PROFILES"]:
        atlas=whole.overlay_atlas(film,extent)
        _,params,_,frame,_,shaders,scratch=whole.lower_program(g,film,atlas,extent)
        blocks=PREFIX["cue_blocks"](frame)
        assert tuple(PREFIX["operands"](b[0]) for b in blocks)==expected
        assert len(shaders)==13 and scratch
        for ordinal,block in enumerate(blocks):
            PREFIX["verify_dispatches"](block,shaders,ordinal,16+ordinal)
        table,=(p for p in params if p.parameter_id==19 and p.type=="film_scene_v1")
        print(json.dumps({"extent":extent,"roles":len(shaders),"ranges":expected,
                          "event57_table_sha256":sha256(table.value).hexdigest()}))


def studio(folder):
    session=GraphEditorSession.open(PATH)
    app=StudioApplication(session=session,pipeline=SimpleNamespace(apply_edit=lambda value:value))
    original=session.parameter("film","scene")[0]
    digest=session.semantic_digest
    scene=json.loads(original)
    scene["lights"][0]["intensity"]=2.125
    assert app.set_parameter("film","scene",[json.dumps(scene)]).valid
    saved=session.save(folder/"studio-sound-07.nwgraph")
    assert GraphEditorSession.open(saved).semantic_digest==session.semantic_digest!=digest
    assert app.undo().valid and session.semantic_digest==digest and session.parameter("film","scene")[0]==original


def main():
    code,out=PREFIX["validate_cli"](PATH)
    assert not code and out["valid"], out
    graph=compiler.load_graph(PATH)
    run=FrameOracle(graph,graph.nodes["film"])
    source_geometry(graph,run)
    visibility(graph,run)
    with TemporaryDirectory(prefix="debris-event57-") as tmp:
        folder=Path(tmp)
        linked(folder)
        studio(folder)
    print("PASS: Event 57 exact cut, sparse source controls, four linked cues across FHD/QHD/UHD and Studio.")


if __name__=="__main__":
    main()
