"""Finite panel admission, CPU ray semantics and real film lowering controls."""
from fractions import Fraction
import json
import math
from pathlib import Path
import random
import shutil
import sys

import pytest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"tools"))

import film_front_panel as panel
import film_surface_mask as masks
import nw03_compiler as compiler
import nw08_editor as editor
import nw13_film as film
import nw13_render as render
import nw13_scene
from nw15.model import World,box,camera,repeated

PROFILE="production-v1"
MASK={"sources":[{"center":[0.,0.,0.],"core":1.,"strength":0.}],
      "mode":"repeat","scale":1.,"bias":.125,"window":[0.,.25],
      "edge_width":0.,"edge_tint":[0.,0.,0.]}


def fixture(*,enabled=True,case=None,limits=None):
    world=World("Static analytic rectangle contract",2)
    m=world.material("mask",(.75,.2,.1),metallic=0,specular=0,emission=(.4,.1,.05))
    if case!="unmasked":
        world.materials[0]["surface_mask"]={**MASK}
    if case=="sine":
        world.materials[0]["surface_mask"]["mode"]="sine"
    if case=="rejected":
        world.materials[0]["surface_mask"]["bias"]=.5
    if case=="threshold":
        world.materials[0]["surface_mask"]["bias"]=.25
    if case=="alpha":
        world.materials[0]["base_color"][3]=.5
    solid=box(1.,1.,.001)
    world.add("panel_a",m,repeated(solid,(1,1,2),(1.,1.,.3)) if case=="repeat" else solid,
              parent="ordinary" if case=="parent" else None,
              rotation=(0.,0.,.1) if case=="rotate" else (0.,0.,0.),
              size=(-1.,1.,1.) if case=="mirror" else (1.,1.,1.),
              motion=[(0,(0,0,0),"linear"),(2,(1,0,0),"linear")] if case=="move" else None)
    if enabled:
        world.objects[-1]["analytic_panel"]={"axis":"w" if case=="axis" else "z",
                                            "sign":True if case=="sign" else 1}
    if case=="tie":
        world.add("panel_b",m,"panel_a")
        world.objects[-1]["analytic_panel"]={"axis":"z","sign":1}
    else:
        world.add("panel_b",m,"panel_a",(-3.,0.,1.),size=(3.,2.,1.))
        if enabled and case!="repeat":
            world.objects[-1]["analytic_panel"]={"axis":"x","sign":-1}
    ordinary=world.material("ordinary",(.2,.3,.5),specular=0.)
    if case in ("block-near","block-far"):
        pos=(.25,0.,.75) if case=="block-near" else (1.6,0.,-.6)
    else:
        pos=(7.,0.,-1.)
    world.add("ordinary",ordinary,box(.05,.05,.05),pos)
    direction=(1.,0.,0.) if case in ("grazing","block-near","block-far") else (0.,0.,0.)
    first=(0.,0.,1.) if direction[0] else (0.,0.,4.)
    a=camera("front",0,1,first,direction)
    if case=="near":
        a["projection"].update(near=4.,far=40.)
    if case=="far":
        a["projection"].update(near=.05,far=4.)
    world.shots.extend((a,camera("back",1,2,(0.,0.,-4.),(0.,0.,0.))))
    g,s=world.documents()
    production={"rendering":{"width":47,"height":27,"work_profile":"verification-v1" if case=="old" else PROFILE,
                            "samples":1,"max_steps":112,"max_distance":50,"epsilon":.002,
                            "miss_radiance":[0.,0.,0.],"shadows":False,"reflection_bounces":0}}
    if limits:
        production["rendering"]["resource_budget"]=limits
    text=film.import_graph(g,s,production,source_name="front-panel.nwgraph")
    d,issues=compiler.parse_graph_text(text,source_name="front-panel.nwgraph")
    assert d and not issues
    return d,text


def oracle(**kwargs):
    d,_=fixture(**kwargs)
    return film.FrameOracle(d,d.nodes["film"])


def test_front_panel_absolute_primary_and_backface_rays():
    base=oracle()
    c=base.renderer
    hit=c.trace((0.,0.,4.),(0.,0.,-1.))
    assert hit.object_id=="panel_a" and hit.distance==4.
    assert hit.position==(0.,0.,0.) and hit.normal==(0.,0.,1.)
    assert c.trace((0.,0.,-4.),(0.,0.,1.)) is None
    assert c.trace((1.,1.,4.),(0.,0.,-1.)).object_id=="panel_a"
    assert c.trace((1.+2**-23,1.,4.),(0.,0.,-1.)) is None
    front=base.sample(0,(23,13,24,14))
    back=base.sample(48000,(23,13,24,14))
    assert front[0][3]==back[0][3]==1. and front[0][0]>back[0][0]
    assert front[1]==[4.] and math.isinf(back[1][0])
    # Ordinary FrameOracle really passes eye+world near, not a padded
    # shifted box ray that can expose the proxy's back or change the gate.
    near=oracle(case="near").sample(0,(23,13,24,14))
    far=oracle(case="far").sample(0,(23,13,24,14))
    assert near[1]==[4.] and near[0]==front[0]
    assert math.isinf(far[1][0]) and far[0]==back[0]
    origin=(-8.,0.,1.)
    west=c.trace(origin,(1.,0.,0.))
    assert west.object_id=="panel_b" and west.normal==(-1.,0.,0.) and west.position==(-3.,0.,1.)
    assert c.trace((-2.,0.,1.),(-1.,0.,0.)) is None


def test_front_panel_uncertainty_keeps_existing_closest_and_shadow_contract():
    for name in ("grazing","block-near","block-far","threshold","rejected","tie"):
        o=oracle(case=name);r=o.renderer
        args=((0.,0.,1.),(1.,0.,-1.)) if name in ("grazing","block-near","block-far") else ((0.,0.,4.),(0.,0.,-1.))
        hit=r.trace(*args)
        a=o.render_crop(0,(23,13,24,14))[3]
        if name in ("grazing","threshold"):
            assert hit is None and a==-1
        elif name=="rejected":
            assert hit is None and a==1
        elif name=="tie":
            assert hit.object_id=="panel_a" and a==1
        else:
            assert hit.object_id=="ordinary"
            # An uncertain panel behind a nearer surface cannot taint the
            # pixel. The same possible earlier panel does taint a farther win.
            assert a==(1 if name=="block-near" else -1)
            before=r.unresolved_rays
            assert r.trace(*args,occlusion=True).object_id=="ordinary"
            assert r.unresolved_rays==before


@pytest.mark.parametrize(("case","message"),[
    ("axis","axis x/y/z"),("sign","integer sign"),("rotate","independent static"),
    ("mirror","independent static"),("move","independent static"),("parent","independent static"),
    ("repeat","direct opaque box"),("alpha","direct opaque box"),("unmasked","linear or repeat"),
    ("sine","linear or repeat"),("old","production-v1")])
def test_front_panel_rejects_unrepresentable_inputs(case,message):
    with pytest.raises(ValueError,match=message):
        d,_=fixture(case=case)
        film.admit_film(d,d.nodes["film"])


def test_front_panel_admission_budget_and_lossless_studio(tmp_path):
    d,text=fixture()
    root=d.nodes["film"]
    (prepared,recipes,bounds,scene,settings,_),dispatch,work=film.admit_film(d,root)
    assert list(scene.film_front_panels)==["panel_a","panel_b"]
    assert work["analytic_panel_records"]==2
    assert work["analytic_panel_constant_bytes"]==2*panel.CONSTANT_BYTES
    off,_=fixture(enabled=False)
    (_,off_recipes,off_bounds,off_scene,_,_),_,without=film.admit_film(off,off.nodes["film"])
    assert "analytic_panel_records" not in without
    assert work["work_units"]==without["work_units"]+work["analytic_panel_work_per_pixel"]
    assert film.packed_scene(scene,recipes,bounds,.002)==film.packed_scene(off_scene,off_recipes,off_bounds,.002)
    assert film.project_inspection_rasters(d,root,[(47,27)])[0]["unsupported_profile"].startswith("analytic_panel")
    with pytest.raises(ValueError,match="worst pixel"):
        limited,_=fixture(limits={"max_pixel_iterations":work["work_units"]-1})
        film.admit_film(limited,limited.nodes["film"])
    cfg={"max_scene_bytes":work["scene_table_bytes"]+work.get("analytic_constant_bytes",0)+
                           work["analytic_panel_constant_bytes"]-1}
    with pytest.raises(ValueError,match="immutable scene"):
        limited,_=fixture(limits=cfg)
        film.admit_film(limited,limited.nodes["film"])
    # Other consumers of typed scene data must not render its proxy instead.
    typed=nw13_scene.compile_scene(json.loads(root.params["scene"][0]))
    with pytest.raises(render.RenderError,match="validated production film"):
        render.Renderer(typed,prepared)
    with pytest.raises(ValueError,match="masked film ray diagnostics"):
        film.emit_reconstruction(d,root,entry_point="NoVendor")
    path=tmp_path/"front-panel.nwgraph"
    path.write_text(text,encoding="utf-8",newline="\n")
    session=editor.GraphEditorSession.open(path)
    session.save(path)
    reread=compiler.load_graph(path)
    assert json.loads(reread.nodes["film"].params["scene"][0])==json.loads(root.params["scene"][0])
    assert film.FrameOracle(reread,reread.nodes["film"]).renderer.front_panels==scene.film_front_panels


def test_front_panel_closed_edges_against_exact_rational_oracle():
    face=panel.panel(2,1,(0,0,0),(1,1,1),(1,1,.01))
    exact_case=lambda o,d,n=0,f=50:panel.classify(face,o,d,n,f)
    assert exact_case((1,1,1),(0,0,-1),1,2)==(panel.HIT,1.,1.)
    assert exact_case((1,1,1),(0,0,-1),0,1)[0]==panel.MISS
    assert exact_case((0,0,1),(.5,0,-.5))==(panel.HIT,2.,2.)
    assert exact_case((0,0,1),(.75,0,-.75))[0]==panel.UNKNOWN
    assert exact_case((1,1,0),(1,0,0))[0]==panel.MISS  # Coplanar, no directed event.
    assert exact_case((0,0,1),(0,0,0))[0]==panel.UNKNOWN
    assert exact_case((0,0,1),(0,0,-1),math.nan,5)==(panel.UNKNOWN,0.,0.)
    with pytest.raises(ValueError,match="collapses"):
        panel.panel(2,1,(65536,0,0),(1,1,1),(.0001,1,.01))
    rnd=random.Random(0x4e573139)
    for i in range(512):
        axis=i%3
        p=panel.panel(axis,1,[rnd.uniform(-40,40) for _ in range(3)],(1.,2.,3.),(.5,4,2))
        d=[rnd.uniform(-1,1) for _ in range(3)]; d[axis]=-rnd.uniform(.001,1.)
        target=[rnd.uniform(lo,hi) for lo,hi in zip(p.low,p.high,strict=True)];target[axis]=p.plane
        if i%3==0:
            j=(axis+1)%3;target[j]=p.low[j]+rnd.uniform(-.00001,.00001)
        time=rnd.uniform(0.,70.)
        o=[a-b*time for a,b in zip(target,d,strict=True)]
        status,low,high=panel.classify(p,o,d,0.,50.)
        exact=lambda value:Fraction(masks._f32(value))
        oo,dd=list(map(exact,o)),list(map(exact,d))
        at=(exact(p.plane)-oo[axis])/dd[axis]
        crosses=0<=at<50 and all(exact(p.low[j])<=oo[j]+dd[j]*at<=exact(p.high[j])
                                 for j in range(3) if j!=axis)
        if status==panel.HIT:
            assert crosses and low<=at<=high
        elif status==panel.MISS:
            assert not crosses
        elif crosses:
            assert low<=at


def test_front_panel_generated_common_inline_and_default_source(tmp_path):
    d,_=fixture()
    root=d.nodes["film"]
    off,_=fixture(enabled=False)
    source=film.emit(d,root,entry_point="CSMain")
    original=film.emit(off,off.nodes["film"],entry_point="CSMain")
    assert "bool readFrontPanel(" not in original
    assert source.count("bool readFrontPanel(")==1
    assert "proofMaskDisposition(maskMaterial,action,xx,yy,zz)" in source
    assert "if(readFrontPanel(swept.leaf" in source
    assert source.count("&& occlusion)return true;")==2
    assert "hit.rootUpper" in source
    # Historic exact fixture, not a mutable authoring worktree.
    legacy=compiler.load_graph(ROOT/"fixtures/nw13/hotel_corridor.nwgraph")
    assert "bool readFrontPanel(" not in film.emit(legacy,legacy.nodes["film"],entry_point="CSMain")
    if not (dxc:=shutil.which("dxc")):
        return
    generated,issues=compiler.lower_to_fused_hlsl(d,target="cs_6_0")
    assert len(generated)==1 and not issues
    kwargs={"dxc_executable":dxc,"allow_unpinned_dxc":True}
    outcome=compiler.compile_generated_shader(generated[0],tmp_path/"panel.dxil",**kwargs)
    assert outcome["validation"]["valid"] and not outcome["validation"]["requires_ray_tracing"]
    exact=film.compile_inline_ray_payload(d,tmp_path/"inline",Path(dxc),allow_unpinned_dxc=True)
    assert exact["bounds_count"]==3 and exact["inline_shader_bytes"]>0


TRANSLATED_EDGES=(
    (65536., .01, .55, 65536.0078125),
    (727427.5, .6621752977371216, 1.5426783561706543, 727428.5),
)


def translated_edge_fixture(spec):
    world_x,scale_x,half_x,edge=spec
    world=World("Closed world edge after a translated proxy",1)
    m=world.material("carrier",(.75,.2,.1),metallic=0,specular=0,emission=(.4,.1,.05))
    world.materials[0]["surface_mask"]={**MASK}
    world.add("facade",m,box(half_x,1.,.001),(world_x,0.,0.),size=(scale_x,1.,1.))
    world.objects[-1]["analytic_panel"]={"axis":"z","sign":1}
    world.shots.append(camera("edge",0,1,(edge,0.,4.),(edge,0.,0.)))
    geometry,scene=world.documents()
    scene["bounds"]={"minimum":[world_x-8.,-8.,-8.],"maximum":[world_x+8.,8.,8.]}
    production={"rendering":{"width":47,"height":27,"work_profile":PROFILE,
                            "samples":1,"max_steps":112,"max_distance":50,"epsilon":.002,
                            "miss_radiance":[0.,0.,0.],"shadows":False,"reflection_bounces":0}}
    source=film.import_graph(geometry,scene,production,source_name="closed-edge.nwgraph")
    d,issues=compiler.parse_graph_text(source,source_name="closed-edge.nwgraph")
    assert d and not issues
    return d


@pytest.mark.parametrize("spec",TRANSLATED_EDGES,ids=["65536","727427.5"])
def test_translated_closed_panel_edge_precedes_local_inverse_proxy(spec):
    import struct
    _,_,_,edge=spec
    d=translated_edge_fixture(spec);root=d.nodes["film"]
    (_,recipes,bounds,scene,_,_),_,_=film.admit_film(d,root)
    packed=film.packed_scene(scene,recipes,bounds,.002)
    # Use the same immutable field bound and cached inverse that frameAt
    # reads. Both separately rounded and fused FP32 reject this valid
    # parallel-axis ray if the legacy local slab runs first.
    object_table,field_table=struct.unpack_from("<2I",packed,28)
    inverse=struct.unpack_from("<4f",packed,object_table+76)
    local_high_x=struct.unpack_from("<f",packed,field_table+12)[0]
    combined=masks._f32(inverse[0]*edge+inverse[3])
    separate=masks._f32(masks._f32(inverse[0]*edge)+inverse[3])
    assert min(combined,separate)>local_high_x
    low,high=next(film._swept_candidate_bounds(scene,bounds,.002))
    assert low[0]<edge<high[0]
    o=film.FrameOracle(d,root)
    image,depth,_=o.sample(0,(23,13,24,14))
    assert image[3]==1. and image[0]>.4 and depth==[4.]
    assert o.renderer.trace((edge,0.,-4.),(0.,0.,1.)) is None

    source=film.emit(d,root,entry_point="CSMain")
    a=source.index("bool traceObject(")
    b=source.index("\nbool trace(",a)
    trace=source[a:b]
    # Both production traversal providers must use this very body.
    assert source[b:].count("traceObject(FILM_OBJECT(")==2
    resolve=trace.index("if(finitePanel){")
    panel_query=trace.index("float3 v=panelTrace(",resolve)
    ordinary=trace.index("}else{",panel_query)
    local=trace.index("float3 localOrigin=mul(pose.inverse",ordinary)
    parallel_reject=trace.index("if (localOrigin[iAxis]<pose.low[iAxis]",local)
    commit=trace.index("if(!(candidate<rayEnd))return false;",parallel_reject)
    assert resolve<panel_query<ordinary<local<parallel_reject<commit
    assert trace.count("hit.distance=candidate;")==1
