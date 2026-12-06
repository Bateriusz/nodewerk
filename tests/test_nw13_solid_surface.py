"""Portable #117 evidence through actual editable children and renderer."""
import hashlib
import json
import math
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
    with pytest.raises(ValueError,match="tile.*color Common bounce 0 U.*period precision"):
        film.FrameOracle(d,r)
    cfg["color"]["axes"][0][0]=8.0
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
    # Independent ordered binary32 projection of the canonical world hit.
    from film_wire_numeric import fp32
    phase=fp32(fp32(8*canonical[0])+fp32(.23))%1
    expect=.25+(.85-.25)*16*phase**2*(1-phase)**2
    assert fixed==pytest.approx(expect,abs=1e-7) and abs(fixed-old)>1e-4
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


def _phase_clip(eye,target,distance,axes,*,offset=0,kind="color",reflector=None,near=.1):
    d,r=load("wall")
    src=json.loads(r.params["scene"][0])
    src["objects"]=src["objects"][:1]
    src["objects"][0]["transform"]={"position":[offset,0,0]}
    src["bounds"]["minimum"][0]=min(-16,eye[0]-16,offset-16)
    src["bounds"]["maximum"][0]=max(16,eye[0]+16,offset+16)
    src["bounds"]["maximum"][2]=max(16,eye[2]+16)
    shot=src["cameras"][0]["shots"][0]
    shot.update(position=eye,target=target)
    shot["projection"].update(near=near,far=max(distance,12.))
    settings=json.loads(r.params["production"][0])
    settings["rendering"].update(max_distance=distance,epsilon=max(.002,distance*2**-24*1.01),
                                 reflection_bounces=int(reflector is not None),shadows=False)
    if reflector is not None:
        src["objects"][0]["material"]="trim"
        src["materials"][1]["metallic"]=reflector
        src["objects"].append({"id":"ceiling","geometry":"panel","material":"plaster",
                               "transform":{"position":[0,0,5]}})
    field={"axes":axes,"phase":[.23,.5]}
    field.update({"low":[.25]*3,"high":[.85]*3} if kind=="color" else {"height":.001})
    settings[surface.KEY]["materials"]={"plaster":{kind:field}}
    r.params["scene"]=[json.dumps(src)]
    r.params["production"]=[json.dumps(settings)]
    return d,r


def test_world_hit_rounding_rejects_lattice_and_accepts_rebased_or_orthogonal_fields():
    for x,rate,kind in ((65540.,128.,"color"),(63999.6,512.,"bump")):
        eye=[x+.25,0,3]
        floor=[x+.25,0,0]
        axes=[[rate,0,0],[0,1,0]]
        with pytest.raises(ValueError,match=f"tile.*{kind} Common bounce 0 U.*period precision"):
            film.FrameOracle(*_phase_clip(eye,floor,20,axes,offset=x,kind=kind))
        for axes,o,e,t in (([[rate,0,0],[0,1,0]],0,[.25,0,3],[.25,0,0]),
                           ([[.03125,0,0],[0,1,0]],x,eye,floor),
                           ([[0,128,0],[0,0,1]],x,eye,floor)):
            d,r=_phase_clip(e,t,20,axes,offset=o,kind=kind)
            if kind=="bump":
                # Keep the R3a phase control while also meeting the newly
                # certified response at the high rebased field frequency.
                data=json.loads(r.params["production"][0])
                data[surface.KEY]["materials"]["plaster"]["bump"]["height"]=.00003
                r.params["production"]=[json.dumps(data)]
            oracle=film.FrameOracle(d,r)
            assert oracle.renderer.trace(e,(0.,0.,-1.)).object_id=="tile"
            shaders,errors=compiler.lower_to_fused_hlsl(d,portable_scene=True)
            assert len(shaders)==1 and not errors and surface.MARKER in shaders[0].hlsl


    # A reflected nonuniform static parent rotates the vulnerable world X
    # axis into material-local Y. The compiler must not guard world axes by
    # names, and a rebased parent with the same packed linear part still fits.
    for offset in (0.,65540.):
        d,r=load("tread")
        src=json.loads(r.params["scene"][0])
        stand=next(obj for obj in src["objects"] if obj["id"]=="stand")
        stand["transform"].update(position=[offset,0,-1.5],rotation=[0,0,90],
                                  scale=[-1.5,1,1])
        tile=next(obj for obj in src["objects"] if obj["id"]=="tile")
        tile["transform"]["scale"][1]=1.
        clip=src["cameras"][0]["shots"][0]
        clip.update(position=[offset+.25,0,3],target=[offset+.25,0,0])
        src["bounds"]["maximum"][0]=max(src["bounds"]["maximum"][0],offset+8)
        settings=json.loads(r.params["production"][0])
        cfg=settings[surface.KEY]["materials"]["plaster"]
        cfg.pop("bump")
        cfg["color"]["axes"]=[[0,128,0],[1,0,0]]
        r.params["scene"]=[json.dumps(src)]
        r.params["production"]=[json.dumps(settings)]
        if offset:
            with pytest.raises(ValueError,match="tile.*color Common bounce 0 U.*period precision"):
                film.FrameOracle(d,r)
        else:
            assert film.FrameOracle(d,r).scene.film_solid_surfaces


def test_long_oblique_cancellation_fails_compiler_after_studio_roundtrip(tmp_path):
    cases=[([2048,0,2048],[.25,0,.25],4096,512,[[1.,0,0],[0,1,0]]),
           ([65000,0,48750],[.25,0,.25],100000,128,[[.03125,0,0],[0,.03125,0]]),
           ([-65000,0,48750],[-.25,0,.25],100000,128,[[.03125,0,0],[0,.03125,0]])]
    path=tmp_path/"wall.nwgraph"
    path.write_bytes((FIX/"wall.nwgraph").read_bytes())
    for eye,target,limit,rate,low in cases:
        for axes,expected in (([[rate,0,0],[0,1,0]],False),(low,True)):
            _,root=_phase_clip(eye,target,limit,axes)
            session=studio.GraphEditorSession.open(path)
            assert session.set_parameter("film","scene",root.params["scene"]).valid
            result=session.set_parameter("film","production",root.params["production"])
            assert result.valid
            session.save(path)
            assert studio.GraphEditorSession.open(path).semantic_digest==result.semantic_digest
            doc=compiler.load_graph(path)
            shaders,errors=compiler.lower_to_fused_hlsl(doc,portable_scene=True)
            if expected:
                assert len(shaders)==1 and not errors and surface.MARKER in shaders[0].hlsl
            else:
                assert not shaders and "Common bounce 0 U" in str(errors)
    d,r=_phase_clip([3,0,3],[.25,0,.25],5,[[800,0,0],[0,1,0]])
    assert film.FrameOracle(d,r).renderer.trace((3,0,3),(-1,0,-1)).object_id=="tile"


def test_cpu_near_clip_and_unpatterned_reflector_use_actual_consumer_paths(monkeypatch):
    from film_wire_numeric import fp32
    near_results=[]
    for near in (.4,2.4,3.4,5.1):
        for metal,index in ((.2,0),(.200000001,1),(.20000002,2)):
            d,r=_phase_clip([.25,0,3],[.25,0,0],5,[[1,0,0],[0,1,0]],reflector=metal,near=near)
            renderer=film.FrameOracle(d,r).renderer
            calls=[]
            trace=renderer.trace
            def record(origin,direction,**kw):
                h=trace(origin,direction,**kw)
                calls.append((origin,kw,h))
                return h
            monkeypatch.setattr(renderer,"trace",record)
            _,depth=renderer.render_region(0,(960,540,961,541))
            origin,options,primary=calls[0]
            assert options["max_distance"]+math.dist((.25,0,3),origin)==pytest.approx(5.)
            assert (fp32(metal)>fp32(.2))==(index==2)
            if near<3.4:
                assert primary.object_id=="tile"
                assert len(calls)==(2 if index else 1)
                if index:assert calls[1][2].object_id=="ceiling"
                near_results.append(depth[0])
            else:
                assert primary is None and math.isinf(depth[0])
    assert len(set(near_results))==1

    # Only the unpatterned primary can initiate the reflection. The native
    # cutoff still equals packed .2, but the CPU-reachable secondary has a
    # wider phase certificate than the two primary rays.
    args=([.25,0,3],[.25,0,0],5,[[3200,0,0],[0,1,0]])
    film.FrameOracle(*_phase_clip(*args,reflector=.2))
    with pytest.raises(ValueError,match="ceiling.*CPU secondary bounce 1 U.*period precision"):
        film.FrameOracle(*_phase_clip(*args,reflector=.200000001))


def test_disabled_bump_bypasses_phase_guard_without_enabling_a_shader():
    d,r=_phase_clip([.25,0,3],[.25,0,0],20,[[1,0,0],[0,1,0]],kind="bump")
    p=json.loads(r.params["production"][0])
    p[surface.KEY]["materials"]["plaster"]["bump"].update(height=0.,phase=[1e12,-1e12])
    r.params["production"]=[json.dumps(p)]
    hlsl=film.emit(d,r,entry_point="CSMain")
    assert surface.MARKER not in hlsl
    p.pop(surface.KEY)
    r.params["production"]=[json.dumps(p)]
    assert hlsl==film.emit(d,r,entry_point="CSMain")


def test_phase_budget_encloses_exact_split_hits_and_circular_wrap():
    from fractions import Fraction as Q
    from film_solid_precision import _segment,phase_error
    from film_wire_numeric import fp32
    identity=((1,0,0,0),(0,1,0,0),(0,0,1,0))
    cases=[(2048.,-.7071067690849304,2895.95458984375,512),
           (65000.,-.800000011920929,81249.5703125,128),
           (-65000.,.800000011920929,81249.5703125,128)]
    for o,r,t,rate in cases:
        exact=Q(o)+Q(r)*Q(t)
        split=fp32(o+fp32(r*t))
        _,box,e=_segment((Q(o),Q(o)),Q(5,4),Q(t),native=True,near_seed=False)
        assert box[0]<=Q(split)<=box[1]
        assert abs(exact-Q(split))<=e
        u=next(phase_error(identity,((rate,0,0),(0,1,0)),(.23,.5),
                           (box,(Q(0),Q(0)),(Q(0),Q(0))),(e,0,0)))
        real=abs((exact*rate+Q(fp32(.23)))%1-(Q(fp32(fp32(split*rate)+fp32(.23)))%1))
        assert Q(1,256)<min(real,1-real)<=u
    # Neighbors on opposite sides of a wrap are close on the phase circle.
    assert surface._pulse(-2**-27)[0]==pytest.approx(surface._pulse(2**-27)[0],abs=1e-13)


def _roundtrip_clip(tmp_path,root):
    path=tmp_path/"wall.nwgraph"
    path.write_bytes((FIX/"wall.nwgraph").read_bytes())
    session=studio.GraphEditorSession.open(path)
    assert session.set_parameter("film","scene",root.params["scene"]).valid
    update=session.set_parameter("film","production",root.params["production"])
    assert update.valid
    session.save(path)
    assert studio.GraphEditorSession.open(path).semantic_digest==update.semantic_digest
    d=compiler.load_graph(path)
    return d,d.nodes["film"]


def _bump_edit(root,*,height,phase):
    settings=json.loads(root.params["production"][0])
    settings[surface.KEY]["materials"]["plaster"]["bump"].update(height=height,phase=phase)
    root.params["production"]=[json.dumps(settings)]


def test_reopened_bump_phase_amplification_rejects_without_hiding_steep_signed_controls(tmp_path):
    from film_solid_precision import bump_error
    x=100.0000037
    d,r=_phase_clip([x,0,3],[x,0,0],20,[[256,0,0],[0,1.5,0]],offset=100.,kind="bump")
    _bump_edit(r,height=.5,phase=[.5,.5])
    d,r=_roundtrip_clip(tmp_path,r)
    shaders,errors=compiler.lower_to_fused_hlsl(d,portable_scene=True)
    assert not shaders and "normalized bump numerical error cannot be certified" in str(errors)
    with pytest.raises(ValueError,match=r"plaster.*tile.*bump Common.*unit normal chord bound"):
        film.FrameOracle(d,r)

    # Reproduce the original wrong normal independently against the same
    # supported hit with only phase-conditioned shading changed.
    u=.5+256*(x-100.)
    ideal_slope=32*u*(1-u)*(1-2*u)
    desired_angle=math.degrees(math.atan(abs(128*ideal_slope)))
    assert desired_angle==pytest.approx(62.7288276)
    d,r=_phase_clip([x,0,3],[x,0,0],20,[[1.5,0,0],[0,1.5,0]],offset=100.,kind="bump")
    _bump_edit(r,height=-.12,phase=[.5,.5])
    d,r=_roundtrip_clip(tmp_path,r)
    o=film.FrameOracle(d,r)
    assert o.renderer.trace((x,0,3),(0,0,-1)).distance==pytest.approx(2.7496)
    shaders,errors=compiler.lower_to_fused_hlsl(d,portable_scene=True)
    assert shaders and not errors

    normals=[]
    both=[]
    for height in (-1.,1.):
        d,r=_phase_clip([0,0,3],[0,0,0],5,[[1,0,0],[0,1,0]],kind="bump")
        _bump_edit(r,height=height,phase=[.25,.5])
        d,r=_roundtrip_clip(tmp_path,r)
        o=film.FrameOracle(d,r)
        rr=o.renderer; ray=(0,0,-1)
        hit=rr.trace((0,0,3),ray)
        assert hit.normal==(0.,0.,1.) and hit.distance==pytest.approx(2.7496)
        inv=o.scene.film_portable_transforms[hit.object_id]
        cfg=o.scene.film_solid_surfaces[hit.material]
        _,ns=surface.response(cfg,inv,surface.material_point(inv,hit.position),hit.normal,(.5,)*3)
        assert math.degrees(math.acos(ns[2]))==pytest.approx(71.56505118)
        assert ns[0]*height<0. and math.hypot(*ns)==pytest.approx(1.)
        assert float(bump_error(inv,cfg.bump[0].axes,cfg.bump[1],(0,0)))<1/256
        normals.append(ns)
        # Actual opposite key response with the same signed perturbation.
        side=[]
        for tick in (599,1799):
            rr.light_gain=o.light_gains(tick)
            side.append(rr.shade(hit,ray)[0])
        assert side[0]!=pytest.approx(side[1])
        both.append(side)
    assert normals[0][0]==-normals[1][0]
    assert (both[0][0]-both[0][1])*(both[1][0]-both[1][1])<0


def test_reopened_bump_rejects_preheight_overflow_but_admits_finite_neighbor(tmp_path):
    for axis in (2e38,2e36):
        d,r=_phase_clip([0,0,1e-31],[0,0,-1],1e-31,[[axis,0,0],[0,1,0]],kind="bump",near=1.2e-38)
        scene=json.loads(r.params["scene"][0])
        scene["objects"][0]["transform"]={"position":[0,0,-.25],"scale":[2e11,2e11,1.]}
        scene["bounds"]={"minimum":[-3e11,-3e11,-4],"maximum":[3e11,3e11,4]}
        scene["cameras"][0]["shots"][0]["projection"]["far"]=1e-31
        r.params["scene"]=[json.dumps(scene)]
        _bump_edit(r,height=1.2e-38,phase=[.25,.5])
        d,r=_roundtrip_clip(tmp_path,r)
        shaders,errors=compiler.lower_to_fused_hlsl(d,portable_scene=True)
        if axis>1e38:
            assert not shaders and "pre-inverse local bump derivative is not finite" in str(errors)
        else:
            assert shaders and not errors
            hlsl=shaders[0].hlsl
            assert hlsl.index("precise float3 du=")<hlsl.index("precise float3 worldGradient=")<hlsl.index(
                "precise float3 gradient=")
            assert "precise float inverseLength=rsqrt(d)" in hlsl
            rr=film.FrameOracle(d,r).renderer
            rgb,depth=rr.render_region(0,(960,540,961,541))
            assert all(map(math.isfinite,rgb)) and depth==pytest.approx([1.2e-38],rel=1e-6,abs=0)


def test_unit_certificate_bounds_positive_raw_denominator_and_signed_ftz_neighbors():
    from fractions import Fraction as Q
    from film_solid_precision import _dot_stage,_input_unit_error,_unit_error,_symmetric
    from film_wire_numeric import FLOAT32_NORMAL_MIN
    tiny=Q(FLOAT32_NORMAL_MIN)
    for sign in (-1,1):
        v=((Q(1),Q(1)),(sign*tiny/2,sign*tiny/2),(-tiny,tiny))
        _,err=_dot_stage(v,v)
        assert err>=0 and 0<_unit_error(v,Q(1))<Q(1,256)
    assert 0<_input_unit_error()<Q(1,256)
    with pytest.raises(ValueError,match="not provably nonzero"):
        _unit_error((_symmetric(tiny),)*3,Q(0))
    with pytest.raises(ValueError,match="squared length is not provably normal and positive"):
        _unit_error((_symmetric(tiny),)*3,tiny)


def test_bump_precision_isolated_from_stock_geometric_grazing_gate(tmp_path):
    from film_wire_numeric import fp32
    eye=(64998.6640625,0.,48750.)
    target=(998.6640625,0.,750.)
    light=(-4.0252571,0.,-2.3668339)
    _,r=_phase_clip(eye,target,100000.,[[.03125,0,0],[0,.03125,0]],kind="bump")
    _bump_edit(r,height=1.,phase=[.25,.5])
    scene=json.loads(r.params["scene"][0])
    scene["lights"][0]["position"]=light
    r.params["scene"]=[json.dumps(scene)]
    d,r=_roundtrip_clip(tmp_path,r)
    shaders,errors=compiler.lower_to_fused_hlsl(d,portable_scene=True)
    assert len(shaders)==1 and not errors
    _,_,work=film.admit_film(d,r,portable_scene=True)
    assert work["solid_surface_shading_work"]==139
    hlsl=shaders[0].hlsl
    assert hlsl.count("[noinline] void solidBumpNormalOut(")==1
    assert hlsl.count("solidBumpNormalOut(asuint(hit.normal.x),asuint(hit.normal.y),asuint(hit.normal.z),")==1
    assert "out float nx,out float ny,out float nz" in hlsl
    assert "float3 p=localOrigin+dir*t;" in hlsl
    assert hlsl.index("float cosine=dot(hit.normal,toward);")<hlsl.index("cosine=dot(shadingNormal,toward);")
    assert "precise float inverseLength=rsqrt(d);" in hlsl
    assert "precise float3 raw=n-tangent;" in hlsl

    # Operand replay of the actual accepted long box/grazing light. This
    # tests the discriminator, not which arithmetic a GPU driver chooses.
    t=81249.578125
    ray=(fp32(-.8),0.,fp32(-.6))
    contracted=tuple(fp32(o+a*t) for o,a in zip(eye,ray,strict=True))
    split=tuple(fp32(o+fp32(a*t)) for o,a in zip(eye,ray,strict=True))
    def sdf(at):
        s=[abs(a)-b for a,b in zip(at,(1.,1.,.25),strict=True)]
        return math.hypot(*[max(x,0.) for x in s])+min(max(s),0.)
    def unit(v):
        return tuple(x/math.hypot(*v) for x in v)
    def normal(at):
        dif=[]
        for i in range(3):
            plus,minus=list(at),list(at)
            plus[i]=fp32(plus[i]+fp32(.012))
            minus[i]=fp32(minus[i]-fp32(.012))
            dif.append(sdf(plus)-sdf(minus))
        return unit(dif)
    toward=unit(tuple(a-b for a,b in zip(light,split,strict=True)))
    assert rend._dot(normal(contracted),toward)==pytest.approx(-.07219714,abs=1e-6)
    assert rend._dot(normal(split),toward)==pytest.approx(+.07219846,abs=1e-6)


def test_reflected_signed_recipes_share_one_bump_helper_and_leave_occlusion_geometric(monkeypatch):
    d,r=_phase_clip([.25,0,3],[.25,0,0],8.,[[1,0,0],[0,1,0]],kind="bump",
                    reflector=.7)
    settings=json.loads(r.params["production"][0])
    settings["rendering"]["shadows"]=True
    fields=settings[surface.KEY]["materials"]
    fields["plaster"]["bump"].update(height=-.12,phase=[.25,.5])
    fields["trim"]={"bump":{"axes":[[1,0,0],[0,1,0]],"height":.12,"phase":[.25,.5]}}
    r.params["production"]=[json.dumps(settings)]
    shaders,errors=compiler.lower_to_fused_hlsl(d,portable_scene=True)
    assert len(shaders)==1 and not errors
    hlsl=shaders[0].hlsl
    assert hlsl.count("[noinline] void solidBumpNormalOut(")==1
    assert hlsl.count("solidBumpNormalOut(asuint(hit.normal.x),asuint(hit.normal.y),asuint(hit.normal.z),")==2
    assert "ray=reflect(ray,hit.normal);" in hlsl
    assert "trace(FILM_OBJECT_ARG hit.position+toward*4*EPS" in hlsl
    assert "float cosine=dot(hit.normal,toward);" in hlsl
    assert "cosine=dot(shadingNormal,toward);" in hlsl
    data,_,work=film.admit_film(d,r,portable_scene=True)
    assert work["solid_surface_shading_work"]==280

    renderer=film.FrameOracle(d,r).renderer
    calls=[]
    response=surface.response
    def track(cfg,*rest):
        calls.append(cfg.bump[1])
        return response(cfg,*rest)
    monkeypatch.setattr(surface,"response",track)
    rgb,depth=renderer.render_region(0,(960,540,961,541))
    assert all(map(math.isfinite,rgb)) and math.isfinite(depth[0])
    assert len(calls)==2 and calls[0]>0>calls[1]
    settings.pop(surface.KEY)
    r.params["production"]=[json.dumps(settings)]
    plain=film.FrameOracle(d,r).renderer.render_region(0,(960,540,961,541))
    assert plain[1]==depth
