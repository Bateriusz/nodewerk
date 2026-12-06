"""Analytic, authored, admission and native decoder evidence for film media."""
from dataclasses import replace
from hashlib import sha256
import json
import math
from pathlib import Path
import struct
import sys

import pytest

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/"tools"),str(ROOT/"tools/ci")]

import film_media as media
import film_scene_table as table
import nw03_compiler as compiler
import nw08_editor
import nw13_film as film
import nw20_composition
import nw20_whole_film
import nodewerkc
import nwp_package
import release_sample_delivery as delivery
import release_samples as samples
from test_nw13_film_numeric import native_reader
from test_nw20_cube_delivery import pe
from test_nw29_whole_film import portable_dxc

FIXTURE=ROOT/"fixtures/release-samples/chromatic-transit"


def read_source(*, width=None, height=None):
    g=compiler.load_graph(FIXTURE/"orb.nwgraph")
    f=g.nodes["film"]
    p=json.loads(f.params["production"][0])
    if width:
        p["rendering"].update(width=width,height=height)
        f.params["production"]=[json.dumps(p)]
        g.settings.update(nw05_output_width=str(width),nw05_output_height=str(height))
    return g,f,p


def compiled(g,f):
    data,_,report=film.admit_film(g,f,portable_bvh=True)
    _, recipes,bounds,scene,settings,_=data
    image=film.packed_scene(scene,recipes,bounds,settings["rendering"]["epsilon"])
    return scene.film_media,image,report


def volume(**changes):
    v=media.Volume((0.,0.,0.),(0.,1.,0.),1.,3.,1.,1.,.2,(.5,.1,0.),0.,0.,(0.,0.,0.),5)
    return replace(v,**changes)


def stack(*volumes, step=.13):
    return media.Media(step,volumes,512,16.,12000)


def test_annular_intervals_skip_hole_outside_and_opaque_then_integrate_exact_slab(monkeypatch):
    v=volume()
    origin, ray=(0.,0.,-6.),(0.,0.,1.)
    assert media.intervals(v,origin,ray,0,16)==((3.,5.),(7.,9.))
    assert media.intervals(v,(0.,2.,-6.),ray,0,16)==()
    assert media.intervals(v,(3.,0.,-6.),ray,0,16)==()  # outer tangent has no length
    assert media.intervals(v,(0.,-4.,0.),(0.,1.,0.),0,16)==()  # through the empty hole
    assert media.intervals(v,(2.,-4.,0.),(0.,1.,0.),1,9)==((3.,5.),)
    monkeypatch.setattr(media,"density_at",lambda v,p,t:1.)
    kwargs=(stack(v),origin,ray,0)
    background=(.2,.4,.7)
    for end,length in [(2.999,0),(4.,1),(6.5,2),(16.,4)]:
        work=media.Work()
        a=media.composite(*kwargs,end,0,background,work)
        t=math.exp(-v.absorption*length)
        assert a==pytest.approx(tuple(v.emission[i]/v.absorption*(1-t)+t*background[i] for i in range(3)),abs=1e-13)
        assert work.interval_tests==1
        assert work.steps==work.density_samples
        assert work.intersecting_rays==(length>0)
        if length==0:
            assert work.steps==0 and a is background
    work=media.Work()
    assert media.composite(stack(v),(0.,5.,-6.),ray,0,16,0,background,work) is background
    assert work.rays==1 and work.interval_tests==1 and work.steps==0


def test_overlapping_emission_and_absorption_are_summed_front_to_back(monkeypatch):
    origin,ray=(0.,0.,-6.),(0.,0.,1.)
    a,b=volume(),volume(absorption=.63,emission=(0.,.3,.5))
    monkeypatch.setattr(media,"density_at",lambda v,p,t:1.)
    result=media.composite(stack(a,b),origin,ray,0,8,0,(.1,.2,.3))
    sigma=a.absorption+b.absorption
    # Finite occluder at z=+2: 2m front, 2m hole, 1m back.
    t=math.exp(-3*sigma)
    expected=tuple((a.emission[i]+b.emission[i])/sigma*(1-t)+t*x for i,x in enumerate((.1,.2,.3)))
    assert result==pytest.approx(expected,abs=1e-12)
    weak=stack(volume(absorption=0.))
    assert media.composite(weak,origin,ray,0,8,0,(0.,0.,0.))==pytest.approx((1.5,.3,0.),abs=1e-13)


def test_taper_noise_and_action_time_are_deterministic_and_spatial():
    v=volume(frequency=1.5,strength=.75,advection=(1.25,0.,0.))
    assert media.density_at(v,(0.,0.,0.),0)==0
    assert media.density_at(v,(2.,1.,0.),0)==0
    assert media.density_at(v,(3.,0.,0.),0)==0
    assert media.density_at(v,(2.,0.,0.),0)>.25
    assert media.density_at(v,(2.,0.,0.),0)!=media.density_at(v,(2.,0.,0.),.25)
    assert media.density_at(v,(2.,0.,0.),.25)==media.density_at(v,(2.,0.,0.),.25)
    g,f,p=read_source(width=80,height=45)
    p["transport_script"]={"freeze_at":2000,"resume_at":10000}
    f.params["production"]=[json.dumps(p)]
    oracle=film.FrameOracle(g,f)
    assert oracle.timing.at(2100)["action_tick"]==oracle.timing.at(9000)["action_tick"]==2000
    # Camera remains in presentation time even while density's clock is frozen.
    assert oracle.sample(2100,(34,24,35,25))[0]!=oracle.sample(9000,(34,24,35,25))[0]


def test_opt_out_preserves_shader_typed_bytes_and_budget():
    g,f,p=read_source(width=96,height=54)
    a,amber,report=compiled(g,f)
    assert a and table.HEADER.unpack_from(amber)[1]==4 and "media_density_tests" in report
    del p["media"]
    f.params["production"]=[json.dumps(p)]
    _,before,r0=compiled(g,f)
    h0=film.emit(g,f,entry_point="CSMain")
    for doc in ({"step_m":.2,"volumes":[]},{"step_m":.2,"volumes":[
        {**read_source()[2]["media"]["volumes"][0],"density":0.0}]}):
        p["media"]=doc
        f.params["production"]=[json.dumps(p)]
        assert compiled(g,f)==(None,before,r0)
        assert film.emit(g,f,entry_point="CSMain")==h0
    assert "mediaComposite" not in h0 and "media_density_tests" not in r0


def test_color_and_original_occlusion_are_per_jittered_primary_before_bloom(monkeypatch):
    # At a reflective silhouette, ray directions and distances are per jittered
    # sample, not the reflected ray or nearest projected depth shared by both.
    g,f,p=read_source(width=96,height=54)
    expected=film.FrameOracle(g,f)
    intercepted=[]
    actual_composite=media.composite
    def spy(m,o,d,lo,hi,sec,color,work=None):
        intercepted.append((o,d,lo,hi))
        return actual_composite(m,o,d,lo,hi,sec,color,work)
    monkeypatch.setattr(media,"composite",spy)
    witness=None
    for y in range(17,37):
        for x in (37,38,39,40,41,42,53,54,55,56,57,58,59):
            intercepted.clear()
            expected.renderer.render_region(0,(x,y,x+1,y+1))
            assert len(intercepted)==2
            a,b=intercepted
            if (a[3]<expected.renderer.max_distance)!=(b[3]<expected.renderer.max_distance):
                witness=(x,a,b)
                break
        if witness:
            break
    assert witness, "time-zero horizontal silhouette should intersect one sample, not both"
    _,a,b=witness
    assert a[0]==b[0] and a[1]!=b[1] and a[2]!=b[2]
    near=a if a[3]<b[3] else b
    eye,d,begin,end=near
    hit=expected.renderer.trace(tuple(x+y*begin for x,y in zip(eye,d)),d,max_distance=16.-begin)
    assert end==pytest.approx(hit.distance+begin)
    assert 0<begin<end<16.
    source=film.emit(g,f,entry_point="CSMain")
    assert source.index("mediaEnd=min(mediaEnd,hit.distance);")<source.index("ray=reflect(ray,hit.normal);")
    assert source.index("return mediaComposite(cam.eye,mediaRay,mediaBegin,mediaEnd,actionAt(t),color);")<source.index("float3 bloom=0;")


def test_media_work_and_native_independent_wire_admission(tmp_path,native_reader):
    g,f,p=read_source(width=96,height=54)
    a,raw,report=compiled(g,f)
    assert report["scene_table_bytes"]==len(raw)==table.HEADER.unpack_from(raw)[28]+4*table.HEADER.unpack_from(raw)[29]+a.size
    assert report["media_rays"]==2*report["scene_samples_per_pass"]>2*96*54
    assert report["media_density_tests"]==2*report["media_cell_steps"]
    oracle=film.FrameOracle(g,f);work=media.Work()
    oracle.sample(3000,(30,16,40,25),media_work=work)
    assert work.rays==2*12*11 and work.rays>=work.intersecting_rays>0
    assert work.density_samples>=work.steps>work.occupied_segments>0
    path=tmp_path/"table.nfs1"
    assert table.validate(raw)
    native_reader(path,raw,True)
    h=table.HEADER.unpack_from(raw);start=h[28]+4*h[29]
    for offset,data in [(4,struct.pack("<I",3)),(start+4,struct.pack("<I",0xffffffff)),
                        (start+8,struct.pack("<f",0.)),(start+20,struct.pack("<I",1)),
                        (start+24+24+4,struct.pack("<f",.1)),(start+24+40,struct.pack("<f",float("nan")))]:
        mutated=bytearray(raw);mutated[offset:offset+4]=data
        assert not table.validate(mutated)
        native_reader(path,mutated,False)
    p["rendering"]["resource_budget"]={"max_pixel_iterations":32}
    f.params["production"]=[json.dumps(p)]
    with pytest.raises(ValueError,match="worst pixel traversal iterations"):
        compiled(g,f)


def test_studio_media_edit_and_independent_delivery_rejects_another_valid_volume(tmp_path,portable_dxc):
    t=samples.catalog(ROOT)[samples.FIXTURE]
    src=tmp_path/"source"
    delivery.stage_sources(ROOT,t,src)
    path=src/"orb.nwgraph"
    original=nw08_editor.GraphEditorSession.open(path)
    provision,json_scene=(json.loads(original.node("film").params[name][0]) for name in ("production","scene"))
    old=delivery.composition(src,samples.FIXTURE,t)
    initial,_,_,_=nw20_whole_film.scene_program(old.clips[0],0,16,1,portable_bvh=True)
    assert table.validate(initial)
    provision["media"]["volumes"][0]["density"]*=.25
    edited=original.set_parameter("film","production",[json.dumps(provision)])
    assert edited.valid
    original.save(path)
    assert nw08_editor.GraphEditorSession.open(path).semantic_digest==edited.semantic_digest
    assert json.loads(nw08_editor.GraphEditorSession.open(path).node("film").params["scene"][0])==json_scene
    new=delivery.composition(src,samples.FIXTURE,t)
    out=tmp_path/"film.nwp"
    assert nodewerkc.main(["export",str(src/(samples.FIXTURE+".nwgraph")),str(out),"--allow-unpinned-dxc"])==0
    package=nwp_package.decode_package(out.read_bytes())
    changed,=[x.value for x in package.parameters if x.type=="film_scene_v1"]
    assert table.validate(changed) and changed!=initial
    h=table.HEADER.unpack_from(initial);cut=h[28]+h[29]*4
    assert changed[:cut]==initial[:cut]
    image=pe(out.read_bytes())
    report=json.loads((out.with_suffix(".export")/"composition.json").read_bytes())
    report.update(executable_sha256=sha256(image).hexdigest(),executable_bytes=len(image),
                  delivery_state="whole-film-executable",native_assets_verified=True)
    assert delivery.describe(samples.FIXTURE,t,new,image,report)["score_end"]==12000
    with pytest.raises(ValueError,match="embedded scene differs from the editable visual graph"):
        delivery.describe(samples.FIXTURE,t,old,image,report)


def test_authoring_schema_and_unsupported_combinations_fail_closed():
    import schema_validator
    g,f,p=read_source()
    schema=json.loads((ROOT/"schemas/nw13-media.v1.json").read_bytes())
    original=json.loads(f.params["production"][0])
    schema_validator.validate_instance(original["media"],schema)
    cases=(
        ("shape",lambda p:p["media"]["volumes"][0].update(kind="unknown")),
        ("axis",lambda p:p["media"]["volumes"][0].update(axis=[0,0,0])),
        ("radii",lambda p:p["media"]["volumes"][0].update(outer_radius=.1)),
        ("distinct",lambda p:p["media"]["volumes"][0].update(id=p["media"]["volumes"][1]["id"])),
        ("resolution",lambda p:p["media"].update(step_m=1e-8)),
        ("lattice",lambda p:p["media"]["volumes"][0]["noise"].update(frequency=1e18)),
        ("ordinary production-v1",lambda p:p.update(analytic_surfaces={})),
    )
    for why,change in cases:
        p=json.loads(json.dumps(original));change(p)
        f.params["production"]=[json.dumps(p)]
        with pytest.raises(ValueError,match=why if why!="shape" else "volume kind"):
            film.admit_film(g,f)


def test_visual_fixture_motion_occlusion_and_actual_interval_skip():
    import film_media_proof as proof
    rows=proof.compare_cpu(proof.source())
    assert len(rows)==len(proof.TICKS)
    assert all(r["work"]["steps"] < r["work"]["rays"]*32 for _,_,r in rows)
    # Both geometry and changing footage are measured, not just timestamps.
    assert len({tuple(r["probes"]["center"]["media_rgb"]) for _,_,r in rows})==3
    assert len({round(r["probes"]["off-axis"]["opaque_first_depth"],2) for _,_,r in rows})==3
