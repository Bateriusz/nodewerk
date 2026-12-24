"""Portable opaque geometry and continued cue-phase proof for Event 57."""
if not __debug__:
    raise SystemExit("Event 57 tail proof requires assertions; disable -O.")

from copy import deepcopy
from hashlib import sha256
import json
from math import isfinite, isinf
from pathlib import Path
import runpy
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[4]
sys.path.insert(0,str(REPO/"tools"))
import nw03_compiler as compiler
from nw08_editor import GraphEditorSession
from nw08_studio import StudioApplication
import nw13_audio
from nw13_film import FrameOracle
import nw20_composition as composition
import nw20_whole_film as whole

PATH = HERE/"sound-07-tail.nwgraph"
PARENT = HERE.parent/"sound-07/sound-07.nwgraph"
BASE_SHA = "62c8652a05990e35c515cafbebbb970ee509a1e8b44b90674a29a6f246a46ce8"
PREFIX = runpy.run_path(str(HERE.parent/"check-linked-prefix.py"))
AT, JOIN, END = (PREFIX["source_tick"](b) for b in (96,112,128))
CUT, DURATION = JOIN-AT,END-AT
SOLIDS = {
    19945: ((16,.25,38),(6,34,-39),"roof_31512"),
    19935: ((16,36,.25),(6,0,-20),"brick_12050"),
    19937: ((16,36,.25),(6,0,-58),"brick_12050"),
    19936: ((.25,36,38),(-2,0,-39),"brick_12050"),
    19934: ((.25,36,38),(14,0,-39),"brick_12050"),
}


def source_geometry(base,g):
    assert (AT,JOIN,END,CUT,DURATION)==(1410195,1645227,1880260,235032,470065)
    assert sha256(PARENT.read_bytes()).hexdigest()==BASE_SHA
    assert g.settings==base.settings
    for name in set(base.nodes)-{"film"}:
        a,b=base.nodes[name],g.nodes[name]
        assert (a.operator_key,a.params,a.inputs)==(b.operator_key,b.params,b.inputs)
    assert len(set(g.nodes)-set(base.nodes))==10
    current,initial=(k.nodes["film"] for k in (g,base))
    assert current.params["production"]==initial.params["production"]
    a,b=(json.loads(k.params["scene"][0]) for k in (initial,current))
    assert b["duration_ticks"]==DURATION and all(b[k]==a[k] for k in a if k not in ("objects","materials"))
    assert b["objects"][:len(a["objects"])]==a["objects"] and len(a["objects"])==10
    assert b["materials"][:-1]==a["materials"]
    assert b["materials"][-1]==dict(next(m for m in a["materials"] if m["id"]=="brick_11921"),id="brick_12050")
    new={o["id"]:o for o in b["objects"][len(a["objects"]):]}
    assert set(new)=={f"second_{i}" for i in SOLIDS}
    for i,(size,at,owner) in SOLIDS.items():
        name=f"second_{i}"
        x,y,z=new[name]["transform"]["position"]
        # Three source placements, not the previous subhouse's 19214:
        # (0,0,72)+(12,.125,0)+(-7,0,0).
        assert (-x*32,y*32,z*32)==(5+at[0],.125+at[1]+size[1]/2,72+at[2])
        assert new[name]["material"]==owner and "tracks" not in new[name] and "parent" not in new[name]
        geom=g.nodes[new[name]["geometry"]]
        assert geom.operator_id=="nw.geom.box" and tuple(float(v)*64 for v in geom.params["half_extents"])==size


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


def witnesses(base,g):
    old,now=(FrameOracle(doc,doc.nodes["film"]) for doc in (base,g))
    # Moving this house to the previous subhouse's origin is a plausible
    # wrong source interpretation: same donors, lens, light and materials.
    alt=deepcopy(g)
    n=alt.nodes["film"]
    scene=json.loads(n.params["scene"][0])
    for ob in scene["objects"]:
        if ob["id"].startswith("second_"):
            ob["transform"]["position"][0]-=2/32
            ob["transform"]["position"][2]+=3/32
    n.params["scene"]=[json.dumps(scene)]
    wrong=FrameOracle(alt,n)
    for t,x,y,name,behind in (
        (235032,1243,80,"second_19936",None),
        (235032,1894,808,"second_19937","road_13497_ne"),
        (352548,1305,239,"second_19936",None),
        (352548,1894,808,"second_19936","road_13497_ne"),
        (470064,1054,80,"second_19936",None),
        (470064,1894,808,"second_19936","road_13497_ne"),
    ):
        hit,near,rgb=primary(now,t,x,y)
        prev,far,before=primary(old,t,x,y)
        moved,wrong_depth,_=primary(wrong,t,x,y)
        assert hit==name and .65<near<1.3 and prev==behind and far-near>1 and rgb!=before
        assert moved!=hit or abs(wrong_depth-near)>.05
        print(json.dumps({"local_tick":t,"pixel":[x,y],"owner":hit,"depth":near,
                          "without_neighbor":prev,"without_depth":far if isfinite(far) else None,
                          "wrong_house_pose":moved}))
    for t in (CUT-1,CUT,CUT+1,352548,DURATION-1):
        a=old.scene.film_camera_optics.pose(t)
        b=now.scene.film_camera_optics.pose(t)
        assert a==b
    lens=now.scene.film_camera_optics
    assert 1.06249<lens.pose(CUT)[2]<1.06251 and lens.pose(0)[2]==1
    assert 1.12499<lens.pose(DURATION-1)[2]<1.125
    assert primary(now,CUT,712,250)[:2]==primary(old,CUT,712,250)[:2]
    assert isinf(primary(now,CUT,960,1020)[1])


def linked(folder):
    for p in (PARENT,PATH):
        (folder/p.name).write_bytes(p.read_bytes())
    sample=REPO/"samples/debris-village-study"
    clock=json.loads((sample/"silent-clock.song.json").read_bytes())
    assert all(v["gain"]==0 for v in clock["instruments"])
    clock["duration_ticks"]=DURATION
    (folder/"clock.song.json").write_text(json.dumps(clock,sort_keys=True),encoding="utf-8")
    nwas=nw13_audio.compile_to_nwas(clock)
    master=folder/"two-source-halves.nwgraph"
    header=(sample/"debris-village-study.nwgraph").read_text().split("\nnode ",1)[0]
    master.write_text(header+f"""
node begin nw.film.clip_begin@1.0.0 frequency=initialization residency=logical
node clock nw.film.clock@1.0.0 frequency=initialization residency=logical
node a nw.film.clip@1.0.0 frequency=initialization residency=logical
  param duration {CUT}
  param local_start 0
  param label "Sound 07 first half"
  param production {PARENT.name}
  input previous begin.out
node b nw.film.clip@1.0.0 frequency=initialization residency=logical
  param duration {DURATION-CUT}
  param local_start {CUT}
  param label "Sound 07 second half"
  param production {PATH.name}
  input previous a.out
node score nw.film.score@1.0.0 frequency=initialization residency=logical
  param sha256 {sha256(nwas).hexdigest()}
  param source clock.song.json
node sequence nw.film.compose@1.0.0 frequency=initialization residency=logical
  input clips b.out
  input clock clock.out
  input score score.out
  input titles titles.out
node titles nw.film.title_begin@1.0.0 frequency=initialization residency=logical
""",encoding="utf-8")
    doc=compiler.load_graph(master)
    film=composition.read(doc)
    expected=((0,CUT,0),(CUT,DURATION,CUT))
    assert film.end==film.score_end==DURATION and film.score==nwas
    assert tuple((c.start,c.end,c.local_start) for c in film.clips)==expected
    assert film.clips[0].sources=={"graph":BASE_SHA}
    assert film.clips[1].sources=={"graph":sha256(PATH.read_bytes()).hexdigest()}
    def active(t):
        return [(i,t-c.start+c.local_start) for i,c in enumerate(film.clips) if c.start<=t<c.end]
    assert active(CUT-1)==[(0,CUT-1)] and active(CUT)==[(1,CUT)]
    assert active(DURATION-1)==[(1,DURATION-1)] and not active(DURATION)
    for extent in PREFIX["PROFILES"]:
        atlas=whole.overlay_atlas(film,extent)
        _,params,_,frame,_,shaders,scratch=whole.lower_program(doc,film,atlas,extent)
        blocks=PREFIX["cue_blocks"](frame)
        assert tuple(PREFIX["operands"](b[0]) for b in blocks)==expected
        assert len(shaders)==7 and scratch
        for ordinal,block in enumerate(blocks):
            PREFIX["verify_dispatches"](block,shaders,ordinal,16+ordinal)
        table,=(p for p in params if p.parameter_id==17 and p.type=="film_scene_v1")
        print(json.dumps({"extent":extent,"ranges":expected,"roles":len(shaders),
                          "tail_table_sha256":sha256(table.value).hexdigest()}))


def studio(folder):
    s=GraphEditorSession.open(PATH)
    app=StudioApplication(session=s,pipeline=SimpleNamespace(apply_edit=lambda value:value))
    original=s.parameter("film","scene")[0]
    digest=s.semantic_digest
    doc=json.loads(original)
    new=next(o for o in doc["objects"] if o["id"]=="second_19936")
    new["transform"]["position"][2]+=.01
    assert app.set_parameter("film","scene",[json.dumps(doc)]).valid
    saved=s.save(folder/"studio-sound-07-tail.nwgraph")
    assert GraphEditorSession.open(saved).semantic_digest==s.semantic_digest!=digest
    assert app.undo().valid and s.semantic_digest==digest and s.parameter("film","scene")[0]==original


def main():
    code,out=PREFIX["validate_cli"](PATH)
    assert not code and out["valid"],out
    b,g=map(compiler.load_graph,(PARENT,PATH))
    source_geometry(b,g)
    witnesses(b,g)
    with TemporaryDirectory(prefix="debris-event57-tail-") as tmp:
        folder=Path(tmp)
        linked(folder)
        studio(folder)
    print("PASS: stock two-half source continuity across FHD/QHD/UHD, late opaque witnesses and Studio.")


if __name__=="__main__":
    main()
