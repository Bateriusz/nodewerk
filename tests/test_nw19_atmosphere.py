"""Normal graph, CPU preview and compiler controls for optional shot optics."""
from copy import deepcopy
from dataclasses import replace
import hashlib
import json
import math
import os
import re
from pathlib import Path
import shutil
import struct
import subprocess
import sys

import pytest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"tools"))
import film_atmosphere as atmosphere
import nw03_compiler as compiler
import nw13_film as film
from nw15.model import World,box,camera


def _controls():
    world=World("Independent optical witness",3)
    mat=world.material("panel",(0,0,0),specular=0,emission=(.16,.27,.39))
    world.add("opaque",mat,box(1,.8,1))
    for i,name in enumerate(("before","selected","after")):
        world.shots.append(camera(name,i,i+1,(0,0,-5),(0,0,0)))
    geometry,scene=world.documents()
    product={"rendering":{"width":49,"height":27,"work_profile":"production-v1",
                         "samples":1,"max_steps":80,"max_distance":16,"shadows":False,
                         "reflection_bounces":0,"epsilon":.002,"miss_radiance":[.125,.25,.375],
                         "environment":{"sky_radiance":[0,0,0],"ambient_floor":0}},
             "effects":{"tonemap":{"operator":"reinhard","exposure":1.5,"gamma":1.5},
                        "bloom":{"threshold":.02,"intensity":.7,"radius":1}}}
    return geometry,scene,product


def _graph(doc):
    txt=film.import_graph(*doc,source_name="atmosphere.nwgraph")
    g,issues=compiler.parse_graph_text(txt,source_name="atmosphere.nwgraph")
    assert g and not issues
    return g,g.nodes["film"]


def _row(shot="selected",**more):
    return {"shot":shot,"transfer":"direct-linear","fog":{
        "near":2.,"span":4.,"density":.5,"color":[.75,.125,.25],"miss":"saturated"},**more}


def _with_optics(doc,*rows):
    out=deepcopy(doc)
    out[2]["effects"][atmosphere.OPTION]=list(rows)
    return out


def _at(oracle,t,where):
    x,y=where
    color,depth,_=oracle.sample(t,(x,y,x+1,y+1))
    return color,depth[0]


def test_shot_atmosphere_preserves_inactive_bytes_and_uses_presentation_clock():
    d=_controls()
    d[2]["transport_script"]={"freeze_at":24000,"resume_at":100000}
    empty=_graph(_with_optics(d))
    original=_graph(d)
    requested=_graph(_with_optics(d,_row()))
    assert film.emit(*original,entry_point="Main")==film.emit(*empty,entry_point="Main")
    base,new=(film.FrameOracle(*x) for x in (original,requested))
    for t in (0,47999,96000,143999,144000):
        assert base.sample(t,(20,12,30,16))==new.sample(t,(20,12,30,16))
    tick=48000
    assert new.timing.at(tick)["action_tick"]==24000
    center=(24,13)
    # A true first opaque surface one unit in front of the box center, so
    # camera-eye distance is nearly 4 although the camera begins at near=.05.
    rgba,depth=_at(new,tick,center)
    raw,center_z=base.renderer.render_region(tick,(24,13,25,14))
    assert 3.99<center_z[0]<4.01 and center_z[0]==depth
    p=(depth-2)/4
    a=(2*p-p*p)*.5
    cfg=_row()["fog"]
    expected=[v*(1-a)+c*a for v,c in zip(raw[:3],cfg["color"],strict=True)]
    assert rgba==pytest.approx([*expected,1])
    assert rgba!=_at(base,tick,center)[0]
    assert rgba==_at(new,96_000-1,center)[0]
    side=(29,13)
    ray,axial=_at(new,tick,side)
    _,values=base.renderer.render_region(tick,(29,13,30,14))
    assert axial==values[0]
    tangent=math.tan(math.radians(49)*.5)
    d_abs=axial*math.hypot(1.,tangent*(16/9)*(2*(side[0]+.5)/49-1))
    p=(d_abs-2)/4
    a=(2*p-p*p)*.5
    assert ray[:3]==pytest.approx([v*(1-a)+c*a for v,c in zip(raw[:3],cfg["color"],strict=True)],abs=.001)
    assert ray!=rgba # discriminates view-Z from actual distance along ray
    rgba,depth=_at(new,tick,(0,0))
    assert math.isinf(depth)
    assert rgba==pytest.approx([.4375,.1875,.3125,1.])
    retain=_row()
    retain["fog"]["miss"]="unfogged"
    legacy_sky=film.FrameOracle(*_graph(_with_optics(d,retain)))
    assert _at(legacy_sky,tick,(0,0))[0]==[.125,.25,.375,1.]
    # The final frame still uses the selected final camera and its optics.
    last=film.FrameOracle(*_graph(_with_optics(d,_row("after"))))
    assert _at(last,144000,center)==_at(last,143999,center)!=_at(base,144000,center)


def test_shot_atmosphere_direct_transfer_does_not_weaken_invalid_pixels(monkeypatch):
    geometry,scene,doc=_controls()
    scene["materials"][0]["surface_mask"]={"sources":[{"center":[0,0,1],"strength":0,"core":.125}],
        "mode":"linear","scale":1,"bias":.5,"window":[0,1],"edge_width":0,"edge_tint":[0,0,0]}
    graph,root=_graph(_with_optics((geometry,scene,doc),_row()))
    code=film.emit(graph,root,entry_point="Main")
    assert "#define FILM_SURFACE_MASKS 1" in code
    assert code.index("color=filmDirectLinear(color)")<code.index("if(incomplete!=0u)")
    assert "asuint(float4(color,-1.0))" in code
    oracle=film.FrameOracle(graph,root)
    original=oracle.renderer.trace
    def unresolved(*args,**kwargs):
        oracle.renderer.unresolved_rays+=1
        return original(*args,**kwargs)
    monkeypatch.setattr(oracle.renderer,"trace",unresolved)
    color,depth,_=oracle.sample(48000,(24,13,25,14))
    assert color[3]==-1 and depth==[-1.]
    # The stricter transfer must not turn malformed finite status into an
    # acceptable pixel by clamping NaN/inf or manufacturing alpha=1.
    raw=atmosphere.direct_transfer([-1,1.25,float("inf"),-1,float("nan"),.2,.3,1])
    assert raw[:4]==[0,1,float("inf"),-1]
    assert math.isnan(raw[4]) and raw[5:]==[.2,.3,1]


def test_shot_atmosphere_reserves_work_and_constants_without_scene_abi_changes():
    base=_graph(_controls())
    doc=_with_optics(_controls(),_row())
    graph,root=_graph(doc)
    (__,recipes,bounds,scene,settings,___),_,report=film.admit_film(graph,root)
    original,_,prior=film.admit_film(*base)
    assert report["work_limit"]==prior["work_limit"]
    assert report["shot_atmosphere_records"]==1 and report["shot_atmosphere_constant_bytes"]==48
    assert report["work_units"]==prior["work_units"]+report["max_shot_atmosphere_work_per_pixel"]
    assert report["max_shot_atmosphere_work_per_pixel"]==96
    assert report["group_shared_bytes"]==prior["group_shared_bytes"]
    assert report["prepared_scene_bytes"]==prior["prepared_scene_bytes"]
    assert film.packed_scene(scene,recipes,bounds,settings["rendering"]["epsilon"])==film.packed_scene(
        original[3],original[1],original[2],original[4]["rendering"]["epsilon"])
    for limit,error in (
        ({"max_pixel_iterations":report["work_units"]-1},"worst pixel traversal"),
        ({"max_scene_bytes":prior["scene_table_bytes"]+47},"immutable scene table and analytic constants"),
    ):
        doc[2]["rendering"]["resource_budget"]=limit
        with pytest.raises(ValueError,match=error):
            film.admit_film(*_graph(doc))
    rows=film.project_inspection_rasters(graph,root,[(49,27)])
    assert rows[0]["unsupported_profile"]=="shot_atmosphere requires production-v1"


def test_shot_atmosphere_rejects_bad_fields_blends_history_and_historical_profile():
    for clause in ([_row("before"),_row("before")],[_row("no-shot")],{"selected":_row()},
                   [_row(transfer="aces")],[_row(fog={"near":0})],[_row(extra="field")],
                   [{"shot":"selected"}]):
        doc=_controls()
        doc[2]["effects"][atmosphere.OPTION]=clause
        with pytest.raises(ValueError,match="shot_atmosphere"):
            film.admit_film(*_graph(doc))
    for key,value in (("span",0),("span",True),("near",-1),("density",1.01),
                      ("color",[2,0,0]),("miss","automatic")):
        r=_row()
        r["fog"][key]=value
        with pytest.raises(ValueError,match="shot_atmosphere"):
            film.admit_film(*_graph(_with_optics(_controls(),r)))
    for index in (1,2):
        doc=_with_optics(_controls(),_row())
        doc[1]["cameras"][0]["shots"][index].update(transition="linear",transition_ticks=800)
        with pytest.raises(ValueError,match="hard cuts"):
            film.admit_film(*_graph(doc))
    doc=_with_optics(_controls(),_row())
    doc[2]["effects"]["temporal_feedback"]={"weight":.3,"depth_tolerance":.04}
    with pytest.raises(ValueError,match="without temporal feedback"):
        film.admit_film(*_graph(doc))
    for legacy in ("inspection-v1","verification-v1"):
        doc=_with_optics(_controls(),_row())
        doc[2]["rendering"]["work_profile"]=legacy
        with pytest.raises(ValueError,match="requires production-v1"):
            film.admit_film(*_graph(doc))


def test_shot_atmosphere_vendor_rejects_before_reconstruction_or_guides():
    import nw17_reconstruction
    doc=_with_optics(_controls(),_row())
    doc[2]["rendering"].update(width=1920,height=1080)
    graph,root=_graph(doc)
    assert nw17_reconstruction.prepare(graph,"native")== (graph,None)
    for lower in (lambda:nw17_reconstruction.prepare(graph,"dlss-quality"),
                  lambda:nw17_reconstruction.prepare(graph,"dlaa"),
                  lambda:film.emit_guides(graph,root),
                  lambda:film.emit_reconstruction(graph,root,entry_point="Main")):
        with pytest.raises(ValueError,match="does not support shot_atmosphere"):
            lower()


def test_shot_atmosphere_compiles_shared_common_and_inline_when_dxc_available(tmp_path):
    doc=_with_optics(_controls(),_row(),_row("after"))
    graph,root=_graph(doc)
    code=film.emit(graph,root,entry_point="Main")
    assert "t>=48000u && t<96000u" in code
    assert "t>=96000u && t<=144000u" in code
    assert code.index("primaryDistance=hit.distance")<code.index("hit=nextHit;color=direct")
    assert "return filmFog(color,primaryDistance,optics);" in code
    assert "FilmOptics optics=filmOptics(t);" in code
    entry=code.index("void Main(")
    assert code.index("FilmOptics optics=filmOptics(t);",entry)<code.index("if (all(pixelCoord>=0)",entry)
    dxc=shutil.which("dxc")
    if dxc:
        shaders,notes=compiler.lower_to_fused_hlsl(graph)
        assert not notes
        target=tmp_path/"common.dxil"
        common=compiler.compile_generated_shader(shaders[0],target,dxc_executable=dxc,
                                                allow_unpinned_dxc=os.name!="nt")
        assert hashlib.sha256(common["blob"]).hexdigest()==hashlib.sha256(target.read_bytes()).hexdigest()
        proof=film.compile_inline_ray_payload(graph,tmp_path/"inline",dxc,allow_unpinned_dxc=os.name!="nt")
        assert proof["bounds_count"]==1
        assert proof["film_workload"]["shot_atmosphere_constant_bytes"]==96
        path=tmp_path/"atmosphere-source.nwgraph"
        path.write_text(film.import_graph(*doc,source_name=str(path)),encoding="utf-8")
        cli=ROOT/"tools/nodewerkc.py"
        packed=tmp_path/"atmosphere.nwp"
        flags=["--allow-unpinned-dxc"] if os.name!="nt" else []
        subprocess.run([sys.executable,str(cli),"compile-package",str(path),str(packed),
                        "--dxc",dxc,*flags],check=True,capture_output=True,timeout=120)
        subprocess.run([sys.executable,str(cli),"inspect",str(packed),"--allow-dev"],
                       check=True,capture_output=True,timeout=30)


def test_shot_atmosphere_fog_and_transfer_are_independent():
    doc=_controls()
    doc[2]["effects"]["bloom"]["intensity"]=0
    base=film.FrameOracle(*_graph(doc))
    direct=film.FrameOracle(*_graph(_with_optics(doc,{"shot":"selected","transfer":"direct-linear"})))
    raw,depth=base.renderer.render_region(48000,(24,13,25,14))
    assert _at(direct,48000,(24,13))[0]==raw
    fog=film.FrameOracle(*_graph(_with_optics(doc,{"shot":"selected","fog":_row()["fog"]})))
    rgba,z=_at(fog,48000,(24,13))
    assert depth==[z]
    p=(z-2)/4
    gain=.5*(2*p-p*p)
    radiance=[v*(1-gain)+c*gain for v,c in zip(raw[:3],_row()["fog"]["color"],strict=True)]
    expected=[(1.5*c/(1+1.5*c))**(1/1.5) for c in radiance]
    assert rgba==pytest.approx([*expected,1])
    assert rgba!=_at(direct,48000,(24,13))[0]



def _far_optics(near,span,distance):
    doc=_controls()
    doc[1]["materials"][0]["emission"]=[0,0,0]
    doc[2]["effects"]["bloom"]["intensity"]=0
    doc[1]["bounds"]["minimum"][2]=-9000
    doc[2]["rendering"]["max_distance"]=9000
    for shot in doc[1]["cameras"][0]["shots"]:
        # The legacy unmasked AABB march starts the center ray 1/5 EPS
        # before the black box face. Choose its measured ray distance
        # independently of the fog settings.
        shot["position"]=[0,0,-(distance+1+doc[2]["rendering"]["epsilon"]/5)]
        shot["projection"]["far"]=9000
    return _with_optics(doc,_row("before",fog={
        "near":near,"span":span,"density":1,"color":[1.,1.,1.]}))


def test_shot_atmosphere_far_hit_uses_representable_binary32_ramp():
    near=8192.
    step=2**-10
    witness=near+2**-13
    base=_far_optics(near,2**-12,witness)
    base[2]["effects"][atmosphere.OPTION]=[]
    rgba,depth=_at(film.FrameOracle(*_graph(base)),15000,(24,13))
    assert rgba==[0.,0.,0.,1.]
    assert abs(depth-witness)<2**-38
    # This admitted A1 witness yielded CPU 0.75, but no GPU-representable
    # distance was strictly between the endpoints.
    with pytest.raises(ValueError,match="two forward binary32 distance steps"):
        film.admit_film(*_graph(_far_optics(near,2**-12,witness)))
    for distance,expected in ((witness,0.),(near+.75*step,.75),
                              (near+step,.75),(near+2*step,1.)):
        g,root=_graph(_far_optics(near,2*step,distance))
        rgba,depth=_at(film.FrameOracle(g,root),15000,(24,13))
        assert abs(depth-distance)<2**-38
        assert rgba==[expected,expected,expected,1.]


def test_shot_atmosphere_ramp_admission_uses_rounded_near_and_forward_spacing():
    # An authored half-way near rounds to 8192; just below it the
    # successor gap is half as large. Adjacent spans are explicit
    # binary32 neighbors, not Python nextafter (which is binary64).
    too_narrow=(
        (2048.,2**-12),
        (4096.-2**-12,2**-12),
        (8192.-2**-12,2**-10),
        (8192.,2**-9-2**-33),
        (2**20,2**-2-2**-26),
    )
    for near,span in too_narrow:
        with pytest.raises(ValueError,match="two forward binary32 distance steps"):
            film.admit_film(*_graph(_far_optics(near,span,8192.)))
    for near,span in (
        (-0.,2**-12),(2**-130,2**-12),
        (2048.-2**-13,2**-12),(2048.,2**-11),
        (4096.-2**-12,2**-11),(8192.-2**-11,2**-10),
        (8192.,2**-9),(2**20,2**-2),
    ):
        graph,root=_graph(_far_optics(near,span,8192.))
        assert film.admit_film(graph,root)[2]["shot_atmosphere_records"]==1


def test_shot_atmosphere_far_ramp_compiles_in_common_and_inline_when_dxc_available(tmp_path):
    near=8192.
    step=2**-10
    graph,root=_graph(_far_optics(near,2*step,near+step))
    _,_,work=film.admit_film(graph,root)
    assert work["max_shot_atmosphere_work_per_pixel"]==96
    dxc=shutil.which("dxc")
    if not dxc:
        return
    for profile in ("cs_6_0","cs_6_5"):
        shaders,notes=compiler.lower_to_fused_hlsl(graph,target=profile)
        assert not notes and len(shaders)==1
        shader=shaders[0]
        if profile=="cs_6_5":
            shader=replace(shader,hlsl="#define INLINE_RAY 1\n"+shader.hlsl)
        target=tmp_path/(profile+".dxil")
        compiler.compile_generated_shader(shader,target,dxc_executable=dxc,
            qualified_shader_model=profile if profile=="cs_6_5" else None,
            allow_unpinned_dxc=os.name!="nt")
        # A separate compile-time entry consumes the exact generated
        # selector/ramp in each source. Inspect folded DXIL bit patterns,
        # not a handwritten HLSL approximation or a GPU execution claim.
        source=tmp_path/(profile+"-proof.hlsl")
        source.write_text(shader.hlsl+"""
RWBuffer<uint4> FogProof : register(u5);
[numthreads(1,1,1)]
void AtmosphereProof() {
    FilmOptics optics=filmOptics(15000u);
    FogProof[0]=asuint(float4(filmFog(0.0,8192.0001220703125,optics),1.0));
    FogProof[1]=asuint(float4(filmFog(0.0,8192.000732421875,optics),1.0));
    FogProof[2]=asuint(float4(filmFog(0.0,8192.001953125,optics),1.0));
}
""",encoding="utf-8",newline="\n")
        proof=tmp_path/(profile+"-proof.dxil")
        subprocess.run([dxc,"-T",profile,"-E","AtmosphereProof","-O2","-Fo",str(proof),str(source)],
                       check=True,capture_output=True,timeout=60)
        ir=subprocess.run([dxc,"-dumpbin",str(proof)],check=True,capture_output=True,
                          text=True,encoding="utf-8",timeout=30).stdout
        # DXC may leave even isfinite(0.0) behind a select. Resolve only
        # that known branch, without interpreting general LLVM IR.
        finite_zero=set(re.findall(
            r"(%\d+) = call i1 @dx\.op\.isSpecialFloat\.f32\(i32 10, float 0\.0+(?:e[+]00)?\)",ir))
        known={reg:yes for reg,cond,yes in re.findall(
            r"(%\d+) = select i1 (%\d+), i32 (\d+), i32 0",ir) if cond in finite_zero}
        stores=[line for line in ir.splitlines() if "call void @dx.op.bufferStore.i32" in line]
        assert len(stores)==3
        for i,(line,value) in enumerate(zip(stores,(0.,.75,1.),strict=True)):
            expected=struct.unpack("<I",struct.pack("<f",value))[0]
            args=re.findall(r"i32 (%?\d+|undef|poison)",line)
            assert args[1]==str(i)
            assert [known.get(v,v) for v in args[-4:]]==[str(expected)]*3+["1065353216"]
