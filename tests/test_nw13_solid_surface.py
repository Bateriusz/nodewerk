"""Portable #117 evidence through actual editable children and renderer."""
import hashlib
import json
from pathlib import Path
import struct
import sys

import pytest

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/"tools"),str(ROOT/"tools/ci")]
import film_solid_surface as surface
import nw03_compiler as compiler
import nw08_editor as studio
import nw13_film as film
import nw13_render as rend
import nw17_reconstruction as reconstruction
import nw20_composition as composition
import nw20_whole_film as whole
import nw23_dxr as dxr
from types import SimpleNamespace

FIX=ROOT/"fixtures/release-samples/solid-surface"


def load(name):
    d=compiler.load_graph(FIX/(name+".nwgraph"))
    return d,d.nodes["film"]


def changed(name, key, edit):
    d,root=load(name)
    data=json.loads(root.params[key][0])
    edit(data)
    root.params[key]=[json.dumps(data,sort_keys=True,separators=(",",":"))]
    return d,root


def test_color_bump_stock_clips_have_identical_geometry_and_schedules():
    d=compiler.load_graph(FIX/"solid-surface.nwgraph")
    f=composition.read(d)
    lowered=whole.lower_program(d,f,whole.overlay_atlas(f,(1920,1080)),(1920,1080))
    _,params,_,frame,_,generated,_=lowered
    scenes=[p.value for p in params if p.type=="film_scene_v1"]
    assert len(scenes)==5 and scenes[:4]==[scenes[0]]*4 and scenes[4]!=scenes[0]
    p=[g for g in generated if g.entry_point=="CSMain"]
    assert [surface.MARKER in g.hlsl for g in p]==[True,True,True,False,True]
    assert len({g.hlsl_sha256 for g in p})==5
    assert len([op for op in frame if op.opcode=="frame.select_cue"])==5
    assert f.score_end==f.end==12000
    assert hashlib.sha256(f.score).hexdigest()=="bf44bd3a2c13f93e7068c71c48b1ac47c88cd4cc27169f689421a7c12b834c9e"


@pytest.mark.parametrize("name",["tread","wall"])
def test_surface_field_changes_color_not_depth_and_has_two_light_response(name):
    def oracle(d,r):
        return film.FrameOracle(d,r)
    d,root=load(name)
    actual=oracle(d,root)
    unchanged=oracle(*changed(name,"production",lambda p:p.pop(surface.KEY)))
    only_color=oracle(*changed(name,"production",lambda p:p[surface.KEY]["materials"]["plaster"].pop("bump")))
    only_bump=oracle(*changed(name,"production",lambda p:p[surface.KEY]["materials"]["plaster"].pop("color")))
    for tick in (599,1199,1200,1799):
        region=(985,435,1001,451)
        images=[]
        for o in (actual,unchanged,only_color,only_bump):
            pix,z,_=o.sample(tick,region)
            images.append(struct.pack("<%df"%len(pix),*pix))
            if o is actual:
                depth=struct.pack("<%df"%len(z),*z)
            else:
                assert depth==struct.pack("<%df"%len(z),*z)
        assert len(set(images))==4
    signs=[]
    rr=only_bump.renderer
    ray=(0.,0.,-1.)
    for tick in (600,1800):
        for o in (only_bump,unchanged):
            o.renderer.presentation_tick=tick;o.renderer.action_tick=tick
            o.renderer.light_gain=o.light_gains(tick)
        point=(.25,.35 if name=="wall" else 0.,3.)
        hit=rr.trace(point,ray)
        hit_no=unchanged.renderer.trace(point,ray)
        assert hit==hit_no and hit.object_id=="tile"
        signs.append(rr.shade(hit,ray)[0]-unchanged.renderer.shade(hit_no,ray)[0])
    assert signs[0]*signs[1]<0.


def test_stationary_occluder_and_world_static_mirror_are_retained():
    wall=film.FrameOracle(*load("wall"))
    before=film.FrameOracle(*changed("wall","production",lambda p:p.pop(surface.KEY)))
    h=wall.renderer.trace((.25,-.2,3.),(0.,0.,-1.))
    assert h==before.renderer.trace((.25,-.2,3.),(0.,0.,-1.))
    at=wall.scene.lights["right"].position
    assert wall.renderer._shadowed(h.position,at,h.object_id)
    assert before.renderer._shadowed(h.position,at,h.object_id)
    tread=film.FrameOracle(*load("tread"))
    m=tread.scene.film_portable_transforms["tile"]
    assert m[0][0]<0 and abs(m[0][0])!=m[1][1]
    h=tread.renderer.trace((.25,0.,3.),(0.,0.,-1.))
    cfg=tread.scene.film_solid_surfaces[h.material]
    p=surface.material_point(m,h.position)
    _,ns=surface.response(cfg,m,p,h.normal,(.5,.5,.5))
    assert ns!=h.normal and rend._dot(ns,h.normal)>0
    # Finite difference of the mathematical smooth field, not a difference
    # across unrelated f32 rounding steps in its canonical input representation.
    field,amp=cfg.bump
    eps=1e-5
    def height(point):
        import math
        u,v=(sum(a*x for a,x in zip(row,point,strict=True))+phase
             for row,phase in zip(field.axes,field.phase,strict=True))
        u,v=u-math.floor(u),v-math.floor(v)
        return amp*16*u*u*(1-u)**2*16*v*v*(1-v)**2
    dx=tuple(row[0]*eps for row in m[:3])
    fd=(height(tuple(a+b for a,b in zip(p,dx,strict=True)))-
        height(tuple(a-b for a,b in zip(p,dx,strict=True))))/(2*eps)
    assert -ns[0]/ns[2]==pytest.approx(fd,abs=2e-6)


def test_partial_authoring_edit_is_saved_reopened_and_unsupported_paths_fail(tmp_path):
    p=tmp_path/"wall.nwgraph";p.write_bytes((FIX/"wall.nwgraph").read_bytes())
    session=studio.GraphEditorSession.open(p)
    raw=json.loads(session.node("film").params["production"][0])
    raw[surface.KEY]["materials"]["plaster"]["bump"]["height"]=.2
    report=session.set_parameter("film","production",[json.dumps(raw)])
    assert report.valid
    session.save(p)
    assert studio.GraphEditorSession.open(p).semantic_digest==report.semantic_digest
    with pytest.raises(ValueError,match="not DLSS/DLAA"):
        reconstruction.prepare(compiler.load_graph(p),"dlaa")
    d=compiler.load_graph(FIX/"solid-surface.nwgraph")
    f=composition.read(d)
    r,p,i,fr,root,generated,_=whole.lower_program(d,f,whole.overlay_atlas(f,(1920,1080)),(1920,1080))
    import nwp_package
    shader_model=[nwp_package.ShaderRecord(j,s.entry_point,s.target,b"",1,s.family,*s.thread_group)
                  for j,s in enumerate(generated,1)]
    with pytest.raises(ValueError,match="not inline DXR"):
        dxr.ordinary_sources(d,f,SimpleNamespace(audio_song=f.score,parameters=p,frame=fr,shaders=shader_model),(1920,1080),generic=True)


def test_bad_projections_and_tracked_ancestor_reject():
    def track(data):
        stand=next(obj for obj in data["objects"] if obj["id"]=="stand")
        stand["tracks"]=[{"channel":"transform.position","keys":[{"tick":0,"value":[0,0,-1.5]},
                                                         {"tick":1200,"value":[0,0,-1.25]}]}]
    d,r=changed("tread","scene",track)
    with pytest.raises(ValueError,match="requires an isolated world-static instance"):
        film.admit_film(d,r,portable_scene=True)
    d,r=changed("tread","production",lambda p:p[surface.KEY]["materials"]["plaster"]["bump"].update(phase=[1e6,0.]))
    with pytest.raises(ValueError,match="phase would lose"):
        film.admit_film(d,r)
    d,r=changed("tread","production",lambda p:p[surface.KEY]["materials"].update(unknown={}))
    with pytest.raises(ValueError,match="unknown solid material"):
        film.admit_film(d,r)


def test_shader_and_reference_share_the_large_translated_material_coordinate():
    d,r=changed("wall","scene",lambda s:(
        s["objects"][0].update(transform={"position":[3999.6,0,0]}),
        s["objects"].pop(),
        s["cameras"][0]["shots"][0].update(position=[4000.25,0,3],target=[4000.25,0,0]),
        s["bounds"].update(maximum=[4016.,16.,16.])))
    production=json.loads(r.params["production"][0])
    cfg=production[surface.KEY]["materials"]["plaster"]
    cfg.pop("bump")
    cfg["color"].update(axes=[[800,0,0],[0,1,0]],phase=[.23,.5],low=[.25]*3,high=[.85]*3)
    r.params["production"]=[json.dumps(production)]
    ref=film.FrameOracle(d,r)
    hit=ref.renderer.trace((4000.25,0.,3.),(0.,0.,-1.))
    assert hit.object_id=="tile" and hit.local_point[0]==pytest.approx(.65)
    packed=ref.scene.film_portable_transforms["tile"]
    canonical=surface.material_point(packed,hit.position)
    assert canonical[0]==0.64990234375
    recipe=ref.scene.film_solid_surfaces["plaster"]
    fixed=surface.response(recipe,packed,canonical,hit.normal,(.5,)*3)[0][0]
    old=surface.response(recipe,packed,hit.local_point,hit.normal,(.5,)*3)[0][0]
    # For these endpoints q=520.15185546875 with all canonical
    # product/add rounding. Compute the pulse independently in host math.
    phase=.15185546875
    expect=.25+(.85-.25)*16*phase**2*(1-phase)**2
    assert fixed==pytest.approx(expect,abs=1e-7) and abs(fixed-old)>.09
    # No key light: the CPU renderer exposes the actual material base via
    # its existing constant fill, independently of BRDF tolerances.
    ref.renderer.light_gain=dict.fromkeys(ref.scene.lights,0.)
    assert ref.renderer.shade(hit,(0.,0.,-1.))[0]==pytest.approx(.025+fixed*.04)
    emitted=film.emit(d,r,entry_point="CSMain",portable_scene=True)
    assert "float3 world=hit.position;" in emitted
    assert "precise float result=abc+row.w;" in emitted
    assert "solidAffine(inverse[0],world)" in emitted and "dot(hit.localHit," not in emitted


def test_legacy_inline_ray_export_rejects_before_compiler_or_output(tmp_path):
    d,r=load("tread")
    out=tmp_path/"must-not-be-created"
    with pytest.raises(ValueError,match="not inline DXR"):
        film.compile_inline_ray_payload(d,out,tmp_path/"nonexistent.dxc")
    assert not out.exists()
    generated,diagnostics=compiler.lower_to_fused_hlsl(d,target="cs_6_5")
    assert not generated and "Common cs_6_0" in str(diagnostics)
    generated,diagnostics=compiler.lower_to_fused_hlsl(load("tread-neutral")[0],target="cs_6_5")
    assert len(generated)==1 and not diagnostics and surface.MARKER not in generated[0].hlsl
