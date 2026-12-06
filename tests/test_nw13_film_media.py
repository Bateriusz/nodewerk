"""Analytic, authored, admission and native decoder evidence for film media."""
from dataclasses import replace
from hashlib import sha256
import json
import math
from pathlib import Path
import struct
import itertools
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

FIXTURE=ROOT/"fixtures/release-samples/chromatic-media"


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
    data,_,report=film.admit_film(g,f,portable_scene=True)
    _, recipes,bounds,scene,settings,_=data
    image=film.packed_scene(scene,recipes,bounds,settings["rendering"]["epsilon"],portable_scene=True)
    return scene.film_media,image,report


def volume(**changes):
    v=media.Volume((0.,0.,0.),(0.,1.,0.),1.,3.,1.,1.,.2,(.5,.1,0.),0.,0.,(0.,0.,0.),5)
    return replace(v,**changes)


def stack(*volumes, step=.13):
    return media.Media(step,volumes,512,16.,12000)


def ray_rgb(*args):
    return media.mean_radiance(media.composite(*args),1)


def test_annular_intervals_skip_hole_outside_and_opaque_then_integrate_exact_slab(monkeypatch):
    v=volume()
    origin, ray=(0.,0.,-6.),(0.,0.,1.)
    assert media.intervals(v,origin,ray,0,16)==((3.,5.),(7.,9.))
    assert media.intervals(v,(0.,2.,-6.),ray,0,16)==()
    assert media.intervals(v,(3.,0.,-6.),ray,0,16)==()  # outer tangent has no length
    assert media.intervals(v,(0.,-4.,0.),(0.,1.,0.),0,16)==()  # through the empty hole
    assert media.intervals(v,(2.,-4.,0.),(0.,1.,0.),1,9)==((3.,5.),)
    monkeypatch.setattr(media,"density_shape_at",lambda v,p,t:1.)
    kwargs=(stack(v),origin,ray,0)
    background=(.2,.4,.7)
    # The independent exact homogeneous solution is now compared with
    # the intentionally rounded binary32 transport, within a few ULP.
    for end,length in [(2.999,0),(4.,1),(6.5,2),(16.,4)]:
        work=media.Work()
        a=ray_rgb(*kwargs,end,0,background,work)
        t=math.exp(-v.absorption*length)
        assert a==pytest.approx(tuple(v.emission[i]/v.absorption*(1-t)+t*background[i] for i in range(3)),rel=5e-7,abs=1e-8)
        assert work.interval_tests==1
        assert work.steps==work.density_samples
        assert work.intersecting_rays==(length>0)
        if length==0:
            assert work.steps==0 and a==tuple(map(media.fp32,background))
    work=media.Work()
    assert ray_rgb(stack(v),(0.,5.,-6.),ray,0,16,0,background,work) ==tuple(map(media.fp32,background))
    assert work.rays==1 and work.interval_tests==1 and work.steps==0


def test_overlapping_emission_and_absorption_are_summed_front_to_back(monkeypatch):
    origin,ray=(0.,0.,-6.),(0.,0.,1.)
    a,b=volume(),volume(absorption=.63,emission=(0.,.3,.5))
    monkeypatch.setattr(media,"density_shape_at",lambda v,p,t:1.)
    result=ray_rgb(stack(a,b),origin,ray,0,8,0,(.1,.2,.3))
    sigma=a.absorption+b.absorption
    # Finite occluder at z=+2: 2m front, 2m hole, 1m back.
    t=math.exp(-3*sigma)
    expected=tuple((a.emission[i]+b.emission[i])/sigma*(1-t)+t*x for i,x in enumerate((.1,.2,.3)))
    assert result==pytest.approx(expected,rel=5e-7,abs=1e-8)
    weak=stack(volume(absorption=0.))
    assert ray_rgb(weak,origin,ray,0,8,0,(0.,0.,0.))==pytest.approx((1.5,.3,0.),rel=5e-7,abs=1e-8)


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
    t=samples.catalog(ROOT)[samples.MEDIA_FIXTURE]
    src=tmp_path/"source"
    delivery.stage_sources(ROOT,t,src)
    path=src/"orb.nwgraph"
    original=nw08_editor.GraphEditorSession.open(path)
    provision,json_scene=(json.loads(original.node("film").params[name][0]) for name in ("production","scene"))
    old=delivery.composition(src,samples.MEDIA_FIXTURE,t)
    initial,_,_,_=nw20_whole_film.scene_program(old.clips[0],0,16,1,portable_scene=True)
    assert table.validate(initial)
    provision["media"]["volumes"][0]["density"]*=.25
    edited=original.set_parameter("film","production",[json.dumps(provision)])
    assert edited.valid
    original.save(path)
    assert nw08_editor.GraphEditorSession.open(path).semantic_digest==edited.semantic_digest
    assert json.loads(nw08_editor.GraphEditorSession.open(path).node("film").params["scene"][0])==json_scene
    new=delivery.composition(src,samples.MEDIA_FIXTURE,t)
    out=tmp_path/"film.nwp"
    assert nodewerkc.main(["export",str(src/(samples.MEDIA_FIXTURE+".nwgraph")),str(out),"--allow-unpinned-dxc"])==0
    package=nwp_package.decode_package(out.read_bytes())
    changed,=[x.value for x in package.parameters if x.type=="film_scene_v1"]
    assert table.validate(changed) and changed!=initial
    h=table.HEADER.unpack_from(initial);cut=h[28]+h[29]*4
    assert changed[:cut]==initial[:cut]
    image=pe(out.read_bytes())
    report=json.loads((out.with_suffix(".export")/"composition.json").read_bytes())
    report.update(executable_sha256=sha256(image).hexdigest(),executable_bytes=len(image),
                  delivery_state="whole-film-executable",native_assets_verified=True)
    assert delivery.describe(samples.MEDIA_FIXTURE,t,new,image,report)["score_end"]==12000
    with pytest.raises(ValueError,match="embedded scene differs from the editable visual graph"):
        delivery.describe(samples.MEDIA_FIXTURE,t,old,image,report)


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
    assert len({tuple(r["probes"]["center"]["media_rgba"]) for _,_,r in rows})==3
    assert len({round(r["probes"]["off-axis"]["opaque_first_depth"],2) for _,_,r in rows})==3


def test_exact_binary32_trace_limit_reaches_package_shader_and_cpu():
    g,f,p=read_source(width=96,height=54)
    assert p["rendering"]["max_distance"]==16.00000286
    a,table_bytes,_=compiled(g,f)
    hdr=table.HEADER.unpack_from(table_bytes)
    tail=hdr[28]+4*hdr[29]
    # The former 9-digit formatter rounded this in the opposite direction
    # (0x41800002). The canonical shader uses binary32 0x41800001 now.
    assert struct.unpack_from("<I",table_bytes,tail+12)==(0x41800001,)
    assert "#define TRACE_LIMIT asfloat(0x41800001u)\n" in film.emit(g,f,entry_point="CSMain")
    cpu=film.FrameOracle(g,f)
    assert cpu.renderer.max_distance==a.distance!=p["rendering"]["max_distance"]
    rgb=cpu.sample(0,(34,33,35,34))[0]
    assert rgb[0]>.7  # much brighter than the .035 no-media sky red


def test_bloom_rejects_nonrepresentable_stock_intermediate_and_preserves_high_finite_range():
    g,f,p=read_source(width=96,height=54)
    p["media"]["volumes"][0]["emission"]=[1e21,0,0]
    p["effects"]["tonemap"]=dict(operator="reinhard",exposure=1,gamma=2.2)
    f.params["production"]=[json.dumps(p)]
    with pytest.raises(ValueError,match="unnormalised bloom neighborhood"):
        compiled(g,f)
    # The exact same high setting is a valid optical signal if the offending
    # effect is disabled. This is not a fixed arbitrary input emission cap.
    p["effects"]["bloom"]["intensity"]=0
    f.params["production"]=[json.dumps(p)]
    assert compiled(g,f)[0]
    rgb=film.FrameOracle(g,f).sample(0,(34,33,35,34))[0]
    assert rgb[0]>.999 and all(map(math.isfinite,rgb))

    import film_media_proof as proof
    s=proof.stress_source()
    image,_,probe=proof.compare_cpu(s,ticks=(0,),points=proof.STRESS_PROBES)[0]
    assert all(map(math.isfinite,image))
    assert probe["probes"]["finite-reinhard"]["media_rgba"][0]>.999
    thin=probe["probes"]["resolved-thin"]
    assert thin["media_rgba"][2]-thin["plain_rgba"][2]>.2
    assert abs(probe["probes"]["sky"]["media_rgba"][0]-probe["probes"]["sky"]["plain_rgba"][0])<1e-6


def test_unresolved_thin_binary32_support_rejected_in_both_wire_readers(tmp_path,native_reader):
    g,f,p=read_source(width=96,height=54)
    d=json.loads(f.params["scene"][0])
    shot=d["cameras"][0]["shots"][0]
    shot["position"]=[0,0,-4]
    del shot["position_track"]
    f.params["scene"]=[json.dumps(d)]
    x=dict(id="precise",kind="tapered_annulus",center=[0,0,-2],axis=[0,0,1],
           inner_radius=0,outer_radius=1.5,half_height=1e-8,density=1,
           absorption=0,emission=[1e8,1e8,1e8])
    p["media"]["volumes"]=[x]
    f.params["production"]=[json.dumps(p)]
    with pytest.raises(ValueError,match="binary32 ray interval resolution"):
        compiled(g,f)
    # The old shader collapsed an optically significant 2e-8m-wide interval
    # to one float value. The next valid fixture is small in actual scene
    # units, and preserves a broad, luminous slab away from tangency.
    x.update(half_height=.0002,emission=[5000]*3)
    f.params["production"]=[json.dumps(p)]
    m,raw,_=compiled(g,f)
    v=m.volumes[0]
    assert table.validate(raw)
    native_reader(tmp_path/"table.nfs1",raw,True)
    h=table.HEADER.unpack_from(raw)
    bad=bytearray(raw)
    struct.pack_into("<f",bad,h[28]+4*h[29]+media.HEADER.size+32,1e-8)
    assert not table.validate(bad)
    native_reader(tmp_path/"table.nfs1",bad,False)
    origin=(0,0,-4)
    for direction in ((0,0,1),(.4,0,math.sqrt(.84))):
        ((a,b),)=media.intervals(v,origin,direction,0,16)
        af,bf=map(media.fp32,(a,b))
        assert bf>af and (bf-af)==pytest.approx(b-a,rel=.002)
    # A glancing ray which starts inside the thin slab still intersects
    # a finite bounded cylindrical segment rather than dividing by zero.
    assert media.intervals(v,(-2,0,-2),(1,0,0),0,16)==((.5,3.5),)


def test_unpack_nw36_package_with_only_frozen_shipping_helpers(tmp_path,portable_dxc):
    import subprocess
    import zipfile
    import nw13_physical_film as handoff
    src=tmp_path/"frozen.zip"
    graph=FIXTURE/"chromatic-media.nwgraph"
    out=tmp_path/"qualified.nwp"
    assert nodewerkc.main(["export",str(graph),str(out),"--allow-unpinned-dxc"])==0
    with zipfile.ZipFile(src,"w",compression=zipfile.ZIP_STORED) as archive:
        for name in handoff.HELPERS:
            archive.write(ROOT/"tools"/name,"tools/"+name)
        archive.write(out,"qualified.nwp")
    extracted=tmp_path/"extracted"
    with zipfile.ZipFile(src) as archive:
        archive.extractall(extracted)
    completed=subprocess.run([sys.executable,"-I","-B","-S","-c","""import importlib.util
import pathlib, struct, sys
sys.path.insert(0,str(pathlib.Path.cwd()/'tools'))
assert importlib.util.find_spec('film_media') is None
import nwp_package
from film_scene_table import HEADER
from film_media_wire import valid_tail
package=nwp_package.decode_package(pathlib.Path('qualified.nwp').read_bytes(),allow_dev=True)
scene,=[p.value for p in package.parameters if p.type=='film_scene_v1']
h=HEADER.unpack_from(scene)
assert h[1]==4 and valid_tail(scene,h[28]+4*h[29])
"""],cwd=extracted,capture_output=True,text=True)
    assert completed.returncode==0,completed.stderr


def test_opted_in_effect_controls_have_one_binary32_shader_cpu_and_proof_identity():
    import film_media_proof as proof

    graph = proof.zero_gain_source()
    root = graph.nodes["film"]
    authored = json.loads(root.params["production"][0])
    assert authored["effects"]["bloom"]["intensity"] == 1e-40
    assert authored["media"]["volumes"][0]["emission"] == [1e21,0,0]
    canonical,raw,_ = compiled(graph,root)
    shader = film.emit(graph,root,entry_point="CSMain")
    cpu = film.FrameOracle(graph,root)
    pixel = cpu.sample(0,(74,27,75,28))[0]
    assert canonical.effects.bloom_gain == cpu.scene.film_media.effects.bloom_gain == 0.
    assert "#define BLOOM_GAIN asfloat(0x00000000u)\n" in shader
    assert "#define GAMMA asfloat(0x400ccccdu)\n" in shader
    assert pixel[0] == pytest.approx(1) and all(map(math.isfinite,pixel))

    def set_controls(*,gain,threshold=.7,exposure=1,emission=1e21):
        p=json.loads(json.dumps(authored))
        p["effects"]["bloom"].update(intensity=gain,threshold=threshold)
        p["effects"]["tonemap"]["exposure"]=exposure
        p["media"]["volumes"][0]["emission"]=[emission,0,0]
        root.params["production"]=[json.dumps(p)]
        return film.FrameOracle(graph,root),film.emit(graph,root,entry_point="CSMain")

    z,z_shader=set_controls(gain=0.)
    assert (z.sample(0,(74,27,75,28))[0],z_shader)==(pixel,shader)
    assert compiled(graph,root)[1]==raw
    low,low_source=set_controls(gain=0.,threshold=-1e-40,exposure=-1e-40)
    zero,zero_source=set_controls(gain=0.,threshold=0.,exposure=0.)
    assert low_source==zero_source
    assert low.scene.film_media.effects==zero.scene.film_media.effects
    assert low.sample(0,(74,27,75,28))[0]==zero.sample(0,(74,27,75,28))[0]==[0,0,0,1]
    assert "#define EXPOSURE asfloat(0x00000000u)\n" in low_source
    assert "#define BLOOM_THRESHOLD asfloat(0x00000000u)\n" in low_source
    with pytest.raises(ValueError,match="unnormalised bloom neighborhood"):
        set_controls(gain=.18)
    with pytest.raises(ValueError,match="nonnegative"):
        set_controls(gain=0.,exposure=-1e-20)

    normal,n_source=set_controls(gain=.18,emission=3e17)
    assert normal.scene.film_media.effects.bloom_gain==media.fp32(.18)
    assert "#define BLOOM_GAIN asfloat(0x3e3851ecu)\n" in n_source
    assert normal.sample(0,(74,27,75,28))[0][0]>.999


def test_opted_in_bloom_postprocess_preserves_signed_raw_rgb_and_opaque_alpha():
    # Only the red tap exceeds threshold. The valid neighborhood contains
    # two pixels, not nine; both use the same normalized bloom correction.
    raw=[4.,0.,0.,1.,0.,0.,1.,1.]
    controls=media.OutputEffects(1,.2,.18,False,1.,2.2)
    positive=controls.apply_reference(raw,2,1)
    assert positive==pytest.approx([4.234144,0.,0.,1.,.234144,0.,1.,1.],abs=3e-7)
    signed=replace(controls,bloom_gain=-4.)
    assert signed.apply_reference(raw,2,1)==pytest.approx([-1.2032,0.,0.,1.,-5.2032,0.,1.,1.],abs=8e-7)
    enabled=replace(signed,tone_enabled=True)
    assert enabled.apply_reference(raw,2,1)==pytest.approx([0.,0.,0.,1.,0.,0.,.5**(1/2.2),1.],abs=8e-8)
    assert raw==[4.,0.,0.,1.,0.,0.,1.,1.]


def test_media_proof_uses_real_cpu_rgba_for_both_bloom_signs_and_rejects_mismatch():
    import film_media_proof as proof

    normal=proof.source()
    oracle=film.FrameOracle(normal,normal.nodes["film"])
    assert oracle.scene.film_media.effects.bloom_gain>0 and not oracle.scene.film_media.effects.tone_enabled
    image,_,data=proof.compare_cpu(normal,ticks=(0,))[0]
    assert set(image[3::4])=={1.}
    for name in ("sky","foreground"):
        row=data["probes"][name]
        x,y=row["xy"]
        rgba=proof._pixel(image,x,y)
        assert row["media_rgba"]==rgba and rgba[3]==1.
        assert proof._compare_rgba(rgba,tuple(rgba),name)==0
        with pytest.raises(ValueError,match=name):  # Historical CPU alpha 2 cannot be masked.
            proof._compare_rgba([*rgba[:3],2.],tuple(rgba),name)

    signed=proof.signed_bloom_source()
    oracle=film.FrameOracle(signed,signed.nodes["film"])
    assert oracle.scene.film_media.effects.bloom_gain==-1 and not oracle.scene.film_media.effects.tone_enabled
    signed_image,_,data=proof.compare_cpu(signed,ticks=(0,),points=proof.SIGNED_BLOOM_PROBES)[0]
    row=data["probes"]["signed-linear-bloom"]
    rgba=proof._pixel(signed_image,*row["xy"])
    assert row["media_rgba"]==rgba and rgba[0]<-.5 and rgba[3]==1.
    with pytest.raises(ValueError,match="unclamped"):
        proof._compare_rgba(rgba,(0.,*rgba[1:]),"unclamped")


def test_opted_in_bloom_preserves_very_small_normal_gain():
    import film_media_proof as proof

    graph=proof.minimum_normal_gain_source()
    root=graph.nodes["film"]
    optics=film.FrameOracle(graph,root).scene.film_media.effects
    # Pixel (88,34) is interior: its full 5×5 neighborhood made the old
    # normal-gain/count intermediate subnormal before the large RGB sum.
    assert optics.bloom_radius==2
    assert optics.bloom_gain>=media.FLOAT32_NORMAL_MIN
    assert 0<media.fp32(optics.bloom_gain/25)<media.FLOAT32_NORMAL_MIN
    shader=film.emit(graph,root,entry_point="CSMain")
    assert "precise float product=mediaOpticalValue(input*gain);" in shader
    assert "return mediaWideMean(mediaWideFromFloat(product),count);" in shader
    assert "uint count=max(neighbors,1u);" in shader
    assert "bloom=mediaAddBloom(bloom,value);" in shader
    assert "BLOOM_GAIN/max(neighbors,1u)" not in shader

    probe=(88,34,89,35)
    halo=film.FrameOracle(graph,root).sample(0,probe)[0]
    assert halo==pytest.approx([.18226764,.18226764,.18226764,1.],abs=1e-7)
    zero=proof.minimum_normal_gain_source(gain=0.)
    assert film.FrameOracle(zero,zero.nodes["film"]).sample(0,probe)[0]==[0.,0.,0.,1.]


def test_opted_in_bloom_keeps_both_signed_controls_at_tgsm_limit_and_clipped_corner():
    from film_media_proof import minimum_normal_gain_source
    from film_resources import TGSM

    # Derive the largest regular 8×8/16-byte production tile, not a new
    # authoring limit. In the actual graph only radius+1 exceeds TGSM.
    radius=(math.isqrt(TGSM//16)-8)//2
    w=2*radius+1
    graph=minimum_normal_gain_source()
    root=graph.nodes["film"]
    p=json.loads(root.params["production"][0])
    p["media"]["volumes"][0]["emission"]=[1e17]*3
    del p["effects"]["tonemap"]
    p["effects"]["bloom"]["radius"]=radius
    root.params["production"]=[json.dumps(p)]
    _common,_dispatch,work=film.admit_film(graph,root)
    assert work["group_shared_bytes"]<=TGSM
    optics=film.FrameOracle(graph,root).scene.film_media.effects
    # A single bright optical tap belongs to both an interior full extent
    # and the clipped corner, where the mean must use only valid pixels.
    raw=[0.,0.,0.,1.]*(w*w)
    tap=4*((radius-1)*w+(radius-1))
    peak=1e17
    raw[tap:tap+3]=[peak]*3
    full=(radius*w+radius)*4
    for sign in (-1,1):
        controls=replace(optics,bloom_gain=sign*optics.bloom_gain)
        assert abs(controls.bloom_gain)>=media.FLOAT32_NORMAL_MIN
        assert abs(media.fp32(controls.bloom_gain/w**2))<media.FLOAT32_NORMAL_MIN
        result=controls.apply_reference(raw,w,w)
        assert result[full:full+4]==pytest.approx([peak**2/w**2*controls.bloom_gain]*3+[1.],abs=1e-12)
        assert result[:4]==pytest.approx([peak**2/(radius+1)**2*controls.bloom_gain]*3+[1.],abs=1e-12)
    p["effects"]["bloom"]["radius"]=radius+1
    root.params["production"]=[json.dumps(p)]
    with pytest.raises(ValueError,match="group shared bytes"):
        film.admit_film(graph,root)


def test_opted_in_bloom_preserves_tiny_mean_and_canonicalizes_unrepresentable_taps():
    import film_media_proof as proof

    raw_graph=proof.minimum_normal_mean_source(gain=0.)
    raw=film.FrameOracle(raw_graph,raw_graph.nodes["film"])
    active=proof.minimum_normal_mean_source()
    root=active.nodes["film"]
    optics=film.FrameOracle(active,root).scene.film_media.effects
    minimum=media.FLOAT32_NORMAL_MIN
    x,y=proof.SMALL_MEAN_PROBES["off-volume-halo"]
    width=2*optics.bloom_radius+1
    count=width*width
    taps=[media.fp32(r*r) for r in raw.sample(0,(x-2,y-2,x+3,y+3))[0][::4]]
    total=math.fsum(t for t in taps if t>=minimum)
    assert total>=minimum and 0<media.fp32(total/count)<minimum
    assert minimum<=media.fp32(total*optics.bloom_gain)<media.FLOAT32_MAX
    fixed=media.signed_bloom_correction(total,count,optics.bloom_gain)
    assert fixed==pytest.approx(.09759397,abs=1e-7)
    assert media.signed_bloom_correction(total,count,-optics.bloom_gain)==-fixed

    # Active, finite tap products that are themselves subnormal are
    # consistently zero on native FTZ and preserve devices, and in CPU.
    x,y=proof.SMALL_MEAN_PROBES["subnormal-taps"]
    all_tiny=[media.fp32(r*r) for r in raw.sample(0,(x-2,y-2,x+3,y+3))[0][::4]]
    assert 0<max(all_tiny)<minimum
    assert math.fsum(all_tiny)*optics.bloom_gain/count > .006
    image,_,data=proof.compare_cpu(active,ticks=(0,),points=proof.SMALL_MEAN_PROBES)[0]
    assert data["probes"]["off-volume-halo"]["media_rgba"]==pytest.approx([fixed]*3+[1.],abs=1e-7)
    assert data["probes"]["subnormal-taps"]["media_rgba"]==[0.,0.,0.,1.]
    assert set(image[3::4])=={1.}
    shader=film.emit(active,root,entry_point="CSMain")
    assert "clamp(sum,-cutoff,cutoff)" in shader
    assert "return mediaWideMean(mediaWideFromFloat(product),count);" in shader
    assert "mediaOpticalValue3(value*weight)" in shader and "mediaOpticalValue3(sum+tap)" in shader
    assert "mediaBloomCorrection" not in film.emit(raw_graph,raw_graph.nodes["film"],entry_point="CSMain")


def test_optical_scalar_luma_and_tap_classification_repeat_across_float32_boundary():
    import film_media_proof as proof

    def float_at(bits):
        return struct.unpack("<f",struct.pack("<I",bits))[0]
    def bits(value):
        return struct.unpack("<I",struct.pack("<f",value))[0]
    red=float_at(0x22871fc0)
    # Repeat around the exact published input, including changing the sign
    # of the other products independently. Expected steps use individual
    # IEEE binary32 casts and an integer exponent test, not the oracle.
    def f32(value):
        rounded=media.fp32(value)
        return rounded if bits(rounded)&0x7f800000 else 0.
    weights=tuple(float_at(b) for b in (0x3e59b3d0,0x3f371759,0x3d93dd98))
    assert tuple(map(bits,media._LUMA32))==tuple(map(bits,weights))
    for delta,g,b in itertools.product(range(-4,5),(0.,-float_at(0x01a00000),float_at(0x01a00000)),
                                                   (0.,-float_at(0x02800000),float_at(0x02800000))):
        threshold=float_at(0x2164df25+delta)
        rgb=(red,g,b)
        products=tuple(f32(c*w) for c,w in zip(rgb,weights,strict=True))
        luma=f32(f32(products[0]+products[1])+products[2])
        weight=max(0.,f32(luma-threshold))
        assert media._bloom_tap(rgb,threshold)==tuple(f32(c*weight) for c in rgb)
    assert media._bloom_tap((-1e37,0.,0.),media.FLOAT32_MAX)==(0.,0.,0.)
    assert media._bloom_tap((red,0.,0.),float_at(0x2164df25))==(0.,0.,0.)
    assert bits(media._bloom_tap((red,0.,0.),float_at(0x2164df24))[0])==0x0080001a
    for normal in (False,True):
        graph=proof.tap_boundary_source(immediately_normal=normal)
        root=graph.nodes["film"]
        oracle=film.FrameOracle(graph,root)
        actual=oracle.sample(0,(10,45,11,46))[0]
        if normal:
            assert actual==pytest.approx([.1175498292,0.,0.,1.],abs=1e-8)
        else:
            assert actual==[red,0.,0.,1.]
        shader=film.emit(graph,root,entry_point="CSMain")
        assert "#define MEDIA_LUMA_R asfloat(0x3e59b3d0u)" in shader
        assert "#define MISS_RADIANCE float3(asfloat(0x22871fc0u)," in shader
        assert "precise float rg=mediaOpticalValue(r+g);" in shader and "dot(value,float3" not in shader


def test_optical_bloom_combine_exposure_and_gamma_share_one_binary32_ftz_contract():
    import film_media_proof as proof

    graph=proof.signed_cancellation_source()
    root=graph.nodes["film"]
    oracle=film.FrameOracle(graph,root)
    optics=oracle.scene.film_media.effects
    assert optics.tone_enabled and optics.tone_exposure==media.fp32(5e37)
    assert oracle.sample(0,(88,34,89,35))[0]==[0.,0.,0.,1.]
    assert oracle.sample(0,(90,32,91,33))[0]==pytest.approx([.6638042927]*3+[1.],abs=1e-7)
    exposure=optics.tone_exposure
    inverse_gamma=media.fp32(1/optics.tone_gamma)
    # Both terms are normal. A subnormal sum is not resurrected by enormous
    # exposure; an adjacent normal sum remains luminous. With no bloom,
    # exposure and gamma still apply the very same canonical boundaries.
    base=media.fp32(2.6e-38)
    correction=media.fp32(-1.9518794e-38)
    assert abs(correction)>=media.FLOAT32_NORMAL_MIN and 0<base+correction<media.FLOAT32_NORMAL_MIN
    assert media._bloom_combine(base,-correction,1,-1.)==0.
    assert media._reference_tone(base+correction,exposure,inverse_gamma)==0.
    assert media._reference_tone(media.FLOAT32_NORMAL_MIN,exposure,inverse_gamma)>.6
    assert media._reference_tone(media.FLOAT32_NORMAL_MIN,.5,inverse_gamma)==0.
    assert media._reference_tone(1.,0.,inverse_gamma)==0.
    assert media._reference_tone(media.FLOAT32_NORMAL_MIN,1.,10.)==0.
    assert media._reference_tone(1e36,1.,inverse_gamma)==1.
    unsafe=proof.stress_source()
    bad=unsafe.nodes["film"]
    p=json.loads(bad.params["production"][0])
    p["effects"]["bloom"]["intensity"]=0
    p["effects"]["tonemap"]["exposure"]=5e37
    bad.params["production"]=[json.dumps(p)]
    with pytest.raises(ValueError,match="Reinhard input and denominator"):
        film.admit_film(unsafe,bad)
    shader=film.emit(graph,root,entry_point="CSMain")
    assert "(asuint(value)&0x7f800000u)" in shader
    assert "mediaOpticalValue(mediaOpticalValue(base)+correction)" in shader
    for operation in ("positive*EXPOSURE","1.0+exposed","exposed/denominator",
                      "log2(max(mapped","logarithm*inverseGamma","exp2(power)"):
        assert operation in shader


def test_volume_transport_retains_small_cell_integrals_and_hdr_transmission(monkeypatch):
    minimum=media.FLOAT32_NORMAL_MIN
    # Ties to even at the binary32 normal boundary must not be discarded
    # merely because their normalized exponent is one below the minimum.
    for sign in (-1,1):
        assert media._wide_narrow((sign*(2-2**-23),-127))==sign*minimum
        assert media._wide_narrow((sign*(2-2**-22),-127))==0.
    # An opposite sign aligned at -25 can still cross a power-of-two ULP.
    assert media._wide_narrow(media._wide_add((1.,0),(-1.5,-25)))==1-2**-24
    monkeypatch.setattr(media,"density_shape_at",lambda v,p,t:1.)
    origin,ray=(0.,0.,-6.),(0.,0.,1.)
    dim=volume(density=.77,absorption=0.,emission=(1e-37,1e20,0.))
    assert dim.density*dim.emission[0]*.02<minimum
    radiance=ray_rgb(stack(dim,step=.02),origin,ray,0,16,0,(0,0,0))
    assert radiance==pytest.approx((4*dim.density*dim.emission[0],4*dim.density*dim.emission[1],0.),rel=7e-6,abs=0.)
    assert radiance[0]>=minimum

    opaque=volume(absorption=22.,emission=(0.,0.,0.))
    huge=(1e37,-1e37,5e36)
    assert 0<math.exp(-88)<minimum
    assert ray_rgb(stack(opaque,step=.2),origin,ray,0,16,0,huge)==pytest.approx(
        tuple(math.exp(-88)*v for v in huge),rel=4e-5,abs=0.)
    past_numeric_tail=replace(opaque,absorption=300.)
    assert ray_rgb(stack(past_numeric_tail,step=.2),origin,ray,0,16,0,huge)==(0.,0.,0.)

    # The local density itself is below normal, yet large absorption must
    # still attenuate the background. Wide individual rates retain both.
    monkeypatch.setattr(media,"density_shape_at",lambda v,p,t:.25)
    faint=volume(density=minimum,absorption=9e37,emission=(0.,0.,0.))
    assert faint.density*.25<minimum
    expected=math.exp(-4*faint.density*.25*faint.absorption)
    assert ray_rgb(stack(faint,step=.2),origin,ray,0,16,0,(1,1,1))==pytest.approx(
        (expected,)*3,rel=4e-6,abs=0.)


def test_native_transport_witnesses_keep_reported_dim_energy_normal_neighbor_and_attenuated_hdr():
    import film_media_proof as proof

    for source, expected in ((proof.small_cell_transport_source(),.7825076),
                              (proof.small_cell_transport_source(emission=1e-35),.9968)):
        oracle=film.FrameOracle(source,source.nodes["film"])
        rgba=oracle.sample(0,(81,29,82,30))[0]
        assert rgba==pytest.approx((expected,expected,expected,1.),abs=.002)
    empty=proof.small_cell_transport_source(emission=0.)
    assert film.FrameOracle(empty,empty.nodes["film"]).sample(0,(81,29,82,30))[0]==[0.,0.,0.,1.]
    out=proof.high_background_transport_source()
    root=out.nodes["film"]
    actual=film.FrameOracle(out,root).sample(0,(81,29,82,30))[0]
    assert actual==pytest.approx([.090117,0.,0.,1.],abs=.0002)
    assert 0<actual[0]/1e37<media.FLOAT32_NORMAL_MIN
    shader=film.emit(out,root,entry_point="CSMain")
    assert "MediaWide cellDepth=mediaWideProduct(extinction,length);" in shader
    assert "mediaWideProduct(mediaWideFromFloat(background[channel]),transmission)" in shader
    assert "MediaWide transport=mediaWideProduct(path,mediaTransmission(tau));" in shader
    assert "uint(clamp(w.e+127,1,254))<<23" in shader
    assert "return mediaMeanRGB(color,uint(RAY_SAMPLES));" in shader


def test_admitted_jitter_retains_normal_combination_of_normal_and_subnormal_rays(monkeypatch):
    import film_media_proof as proof

    original=media.composite
    rays=[]
    def record(m,o,d,lo,hi,sec,color,work=None):
        wide=original(m,o,d,lo,hi,sec,color,work)
        rays.append([math.ldexp(*x) for x in wide])
        return wide
    monkeypatch.setattr(media,"composite",record)
    region=(81,29,82,30)
    for energy,expected in ((3.2e-37,.655931353569),(1.6e-37,0.)):
        graph=proof.two_jitter_transport_source(emission=energy)
        root=graph.nodes["film"]
        oracle=film.FrameOracle(graph,root)
        rays.clear()
        pixels,_=oracle.renderer.render_region(0,region)
        assert [x[0] for x in rays]==pytest.approx(
            [6.85491405e-39*energy/3.2e-37,1.93096914e-38*energy/3.2e-37],rel=6e-7,abs=0.)
        # The independent midpoint reference at these actual camera rays
        # gives the preceding two constants. Neither ray rounds to this mean.
        normal=media.FLOAT32_NORMAL_MIN
        assert 0<rays[0][0]<normal and rays[1][0]/2<normal
        if expected:
            assert rays[1][0]>=normal and sum(x[0] for x in rays)/2>=normal
            assert pixels==pytest.approx([1.30823027e-38]*3+[1.],rel=2e-7,abs=0.)
        else:
            assert rays[1][0]<normal and pixels==[0.,0.,0.,1.]
        assert oracle.sample(0,region)[0]==pytest.approx([expected]*3+[1.],abs=1e-7)
        source=film.emit(graph,root,entry_point="CSMain")
        assert "MediaWideRGB sceneSample(" in source
        assert "color=mediaWideSumRGB(color,value);" in source
        assert "precise float quotient=w.m/float(count);" in source
        assert "return mediaMeanRGB(color,uint(RAY_SAMPLES));" in source
        assert "return radiance;" in source and "return mediaWideRGB(background);" in source
        assert "mediaTransportRGB" not in source


def test_seven_jitter_rays_keep_signed_hdr_chroma_and_unchanged_common_only_admission(monkeypatch):
    import film_media_proof as proof

    original=media.composite
    rays=[]
    def record(m,o,d,lo,hi,sec,color,work=None):
        wide=original(m,o,d,lo,hi,sec,color,work)
        rays.append(tuple(math.ldexp(*x) for x in wide))
        return wide
    monkeypatch.setattr(media,"composite",record)
    graph=proof.signed_jitter_transport_source()
    root=graph.nodes["film"]
    oracle=film.FrameOracle(graph,root)
    rgba,_=oracle.renderer.render_region(0,(81,29,82,30))
    assert len(rays)==7
    assert min(x[0] for x in rays)<-.02 and max(x[0] for x in rays)>.03
    assert min(x[1] for x in rays)<-.08 and max(x[1] for x in rays)>.01
    assert rgba==pytest.approx([math.fsum(values)/7 for values in zip(*rays,strict=True)]+[1.],abs=5e-8)
    assert rgba==pytest.approx([.02245327272,-.02943341620,.38891646266,1.],abs=5e-8)
    # Normal significand division covers the admitted uint sample interval.
    count=0xfffffffe
    assert media.mean_radiance(media.wide_rgb((2.**-94,-2.**-94,2.**120)),count)==(
        media.FLOAT32_NORMAL_MIN,-media.FLOAT32_NORMAL_MIN,2.**88)
    tiny=media.wide_rgb((2.**-100,2.**-102,0.))
    assert media.mean_radiance(tiny,count)==(0.,0.,0.)
    with pytest.raises(ValueError,match="only qualified for Common"):
        film.emit_reconstruction(graph,root,entry_point="CSMain")
    with pytest.raises(ValueError,match="only qualified for Common"):
        film.emit_guides(graph,root)
    p=json.loads(root.params["production"][0])
    del p["media"]
    root.params["production"]=[json.dumps(p)]
    assert "nw17Jitter(t)" in film.emit_reconstruction(graph,root,entry_point="CSMain")
    assert "void FilmGuides(" in film.emit_guides(graph,root)


def test_admitted_three_jitter_mean_does_not_double_round_below_minimum(monkeypatch):
    from functools import reduce
    import film_media_proof as proof

    original=media.composite
    rays=[]
    def record(*args,**kwargs):
        value=original(*args,**kwargs)
        rays.append(value)
        return value
    monkeypatch.setattr(media,"composite",record)
    region=(81,29,82,30)
    graph=proof.three_jitter_boundary_source()
    root=graph.nodes["film"]
    oracle=film.FrameOracle(graph,root)
    rgba,_=oracle.renderer.render_region(0,region)
    assert len(rays)==3
    total=reduce(media.add_radiance,rays)
    assert total==((1.4999998807907104,-125),)*3
    assert proof.exact_mean_band(proof.exact_mean(0xbfffff,-125,3))==0
    # Show the specific double rounding of the old normal quotient, not
    # the easier all-subnormal case that an earlier regression already uses.
    q,e=media._wide_float(total[0][0]/3)
    assert media._wide_narrow((q,e-125))==media.FLOAT32_NORMAL_MIN
    assert rgba==oracle.sample(0,region)[0]==[0.,0.,0.,1.]
    control=proof.three_jitter_boundary_source(separated=True)
    pixels=film.FrameOracle(control,control.nodes["film"]).sample(0,region)[0]
    assert pixels[0]==pixels[2]==0. and .65<pixels[1]<.75 and pixels[3]==1.


def test_mean_cutoff_matches_rational_midpoints_for_signed_and_large_counts(monkeypatch):
    import film_media_proof as proof

    minimum=media.FLOAT32_NORMAL_MIN
    cases={(m,e,n) for _,m,e,n in proof.MEAN_BOUNDARY_CASES}
    # Sweep around both rational midpoints, including shifts where the
    # native two-word representation carries, borrows or changes word.
    for n in (1,2,3,7,256,2**16-7,2**24-1,2**24+1,2**31,2**32-2):
        for shift in range(34):
            center=n*2**24//(2**shift)
            cases.update((m,shift-127,n) for m in range(center-4,center+5)
                         if 0x800000<=m<=0xffffff)
    assert len(cases)>70
    for m,e,n in cases:
        exact=proof.exact_mean(m,e,n)
        band=proof.exact_mean_band(exact)
        significand=math.ldexp(m,-23)
        rgb=((significand,e),(-significand,e),(0.,e))
        assert media._mean_class(significand,e,n)==band
        positive,negative,blue=media.mean_radiance(rgb,n)
        if band<2:
            assert positive==band*minimum and negative==-band*minimum
        else:
            assert positive>=minimum and negative==-positive
        assert struct.pack("<f",blue)==bytes(4)
    # Force opposite quotient perturbations on valid seeds near the cutoff.
    # This emulates approximation, not an observed driver behavior.
    def forbidden(*args):
        raise AssertionError("an exact boundary decision must not run the quotient")
    with monkeypatch.context() as m:
        m.setattr(media,"_wide_float",forbidden)
        assert media.mean_radiance(((1.4999998807907104,-125),)*3,3)==(0.,)*3
        assert media.mean_radiance(((2-2**-23,-126),)*3,2)==(minimum,)*3
    # Above the upper exact band, even an approximation just below the
    # normal boundary cannot change the normal branch into zero.
    w=(1.5000001192092896,-125)
    assert media._mean_class(*w,3)==2
    monkeypatch.setattr(media,"_wide_float",lambda q:(math.copysign(2-2**-22,q),-2))
    assert media.mean_radiance((w,(-w[0],w[1]),w),3)==(minimum,-minimum,minimum)
    g=proof.bloom_mean_boundary_source()
    hlsl=film.emit(g,g.nodes["film"],entry_point="CSMain")
    inst=proof.mean_boundary_source(hlsl)
    assert "uint midLo=count<<24,midHi=count>>8;" in inst
    assert "mediaWordsLess(scaled,lower)" in inst
    assert "rgb=mediaMeanRGB(total,seed.z);" in inst
    assert "void CSMain(" in inst
    for expression in ("count<<24", "count>>8", "midLo-count", "midLo+count"):
        assert expression in inst


def test_admitted_49_tap_bloom_mean_cannot_resurrect_subnormal_halo():
    import film_media_proof as proof

    def bits(x):
        return struct.unpack("<I",struct.pack("<f",x))[0]
    def fp(x):
        return struct.unpack("<f",struct.pack("<I",x))[0]

    x,y=proof.BLOOM_MEAN_PROBES["dark-halo-mean"]
    for above,expected_sum,expected in ((False,0x0343ffff,0.),(True,0x03440002,.595602810382843)):
        g=proof.bloom_mean_boundary_source(immediately_normal=above)
        oracle=film.FrameOracle(g,g.nodes["film"])
        raw,_=oracle.renderer.render_region(0,(x-3,y-3,x+4,y+4))
        assert raw[4*24:4*25]==[0.,0.,0.,1.] and len(raw)==49*4
        totals=[0.]*3
        for offset in range(0,len(raw),4):
            tap=media._bloom_tap(raw[offset:offset+3],0.)
            totals=[media._optical_f32(a+b) for a,b in zip(totals,tap,strict=True)]
        assert list(map(bits,totals))==[expected_sum]*3
        # The old quotient could enter the live range with a permitted
        # reciprocal approximation. The new class never runs that quotient.
        if not above:
            assert media.fp32(totals[0]/49)<media.FLOAT32_NORMAL_MIN
            assert bits(media.fp32(totals[0]*fp(0x3ca72f06)))==0x00800000
        assert oracle.sample(0,(x,y,x+1,y+1))[0]==pytest.approx([expected]*3+[1.],abs=1e-8)
    g=proof.bloom_mean_boundary_source(separated=True)
    actual=film.FrameOracle(g,g.nodes["film"]).sample(0,(x,y,x+1,y+1))[0]
    assert actual==pytest.approx([0.,.6805511713027954,0.,1.],abs=1e-8)


def test_bloom_shared_exact_integer_cutoff_preserves_both_gain_orders_and_signs():
    import film_media_proof as proof
    from fractions import Fraction

    def fp(x): return struct.unpack("<f",struct.pack("<I",x))[0]
    def bits(x): return struct.unpack("<I",struct.pack("<f",x))[0]
    minimum=media.FLOAT32_NORMAL_MIN
    for name,value,n,gain,want in proof.BLOOM_BOUNDARY_CASES:
        for value_sign,gain_sign in itertools.product((-1,1),repeat=2):
            expected=want|0x80000000 if want and value_sign!=gain_sign else want
            actual=media.signed_bloom_correction(value_sign*fp(value),n,gain_sign*fp(gain))
            assert bits(actual)==expected,name

    # Sweep real clipped/full neighborhood divisors rather than relying
    # only on 49. Independently round the declared first product, then
    # compare the exact rational correction with binary32 midpoints.
    for n,gain in itertools.product((1,4,9,16,25,36,49,64,289,1369),(.5,1.,2.)):
        center=bits(media.fp32(n*minimum/gain))
        for delta in range(-4,5):
            if center+delta<=0:
                continue
            value=fp(center+delta)
            if value<minimum or (gain>1. and value>=n*minimum):
                continue
            product=media.fp32(value*gain)
            expected=proof.exact_mean_band(Fraction(product if product>=minimum else 0.)/n)
            correction=media.signed_bloom_correction(value,n,gain)
            if expected<2:
                assert correction==expected*minimum
            else:
                assert correction>=minimum
    g=proof.bloom_mean_boundary_source()
    source=film.emit(g,g.nodes["film"],entry_point="CSMain")
    assert "uint count=max(neighbors,1u);" in source
    assert "return mediaWideMean(mediaWideFromFloat(product),count);" in source
    assert "precise float mean=mediaWideMean(mediaWideFromFloat(sum),count);" in source
    assert "mediaOpticalValue(sum/count)" not in source
    assert "mediaBloomCorrection(sum,seed.y,-gain)" in proof.mean_boundary_source(source)


def test_media_and_transform_fixtures_share_one_exact_delivery_payload(tmp_path,portable_dxc,monkeypatch):
    """Two distinct complete ZIPs are sealed and consumed as one immutable artifact."""
    import shutil
    import zipfile
    import payload
    from product_plan import digest

    root=tmp_path/"exact"
    root.mkdir()
    for slug in samples.FIXTURE,samples.MEDIA_FIXTURE:
        prefix=samples.folder(slug)
        shutil.copytree(ROOT/prefix,root/prefix)
    for pin in samples.PINNED_SETUP_INPUTS:
        target=root/pin
        target.parent.mkdir(parents=True,exist_ok=True)
        shutil.copyfile(ROOT/pin,target)
    import subprocess
    def git(*args):
        return subprocess.check_output(["git","-C",str(root),*args],text=True).strip()
    git("init","-q");git("add",".")
    git("-c","user.name=Test","-c","user.email=test@invalid","commit","-qm","exact fixtures")
    source,tree=git("rev-parse","HEAD"),git("rev-parse","HEAD^{tree}")
    catalog=samples.catalog(root)
    assert set(catalog)=={samples.FIXTURE,samples.MEDIA_FIXTURE}
    selected=samples.select(catalog,["tools/film_media.py"])
    assert selected==catalog
    assert set(samples.select(catalog,[samples.folder(samples.MEDIA_FIXTURE)+"orb.nwgraph"]))=={samples.MEDIA_FIXTURE}
    monkeypatch.delenv("GITHUB_ACTIONS",raising=False)
    for k,v in dict(EVENT="push",EXPECTED_SHA=source,BASE_SHA="",PR_HEAD_SHA="",PROFILE="none",
                    GITHUB_RUN_ID="710",GITHUB_RUN_ATTEMPT="2").items():
        monkeypatch.setenv(k,v)
    plan=dict(revision=source,tree=tree,id="1"*64,jobs={samples.JOB:True},release_samples=selected)
    ident=delivery.identity(plan,root)
    cfg=delivery.toolchain(root,source)
    monkeypatch.setattr(delivery,"windows_imports",lambda path:["KERNEL32.dll"])
    output=tmp_path/"combined";output.mkdir()
    packages={}
    for slug,target in sorted(selected.items()):
        staged=tmp_path/(slug+"-source")
        delivery.stage_sources(root,target,staged)
        delivery.preflight_sources(staged,slug,target)
        film_model=delivery.composition(staged,slug,target)
        built=tmp_path/(slug+"-export")
        assert nodewerkc.main(["export",str(staged/(slug+".nwgraph")),str(built),"--allow-unpinned-dxc"])==0
        data=(built/"film.nwp").read_bytes()
        package=nwp_package.decode_package(data)
        scene,=[row.value for row in package.parameters if row.type=="film_scene_v1"]
        assert table.HEADER.unpack_from(scene)[1]==(4 if slug==samples.MEDIA_FIXTURE else 1)
        image=pe(data)
        rep=json.loads((built/"composition.json").read_bytes())
        rep.update(executable_sha256=samples.sha(image),executable_bytes=len(image),
                   delivery_state="whole-film-executable",native_assets_verified=True)
        facts=delivery.describe(slug,target,film_model,image,rep)
        packages[slug]=facts["package_sha256"]
        evidence=delivery.receipt(slug,target,ident,facts,cfg,["KERNEL32.dll"])
        with zipfile.ZipFile(output/(slug+"-fhd.zip"),"w",compression=zipfile.ZIP_STORED) as z:
            z.writestr(slug+".exe",image)
            z.writestr("OPEN.md",delivery.GUIDE.format(slug))
            z.writestr("composition.json",json.dumps(rep))
            z.writestr("receipt.json",json.dumps(evidence))
            for file in target["inputs"].values():
                z.writestr("editable/"+file["name"],delivery.gitbytes(root,file))
    sealed=payload.bind(output,plan,samples.ROLE)
    assert len(set(packages.values()))==2 and len(set(sealed["files"].values()))==2
    assert set(sealed["files"])=={slug+"-fhd.zip" for slug in selected}
    (output/payload.FILE).write_text(json.dumps(sealed))
    delivery.run("verify",plan,root,output)
    # A data producer cannot claim the same artifact if one program is
    # swapped or omitted. Even a re-sealed object cannot pass independently
    # using the other element under the media identity.
    orig=output/(samples.FIXTURE+"-fhd.zip")
    wrong=output/(samples.MEDIA_FIXTURE+"-fhd.zip")
    wrong.write_bytes(orig.read_bytes())
    assert digest(payload.bind(output,plan,samples.ROLE))!=digest(sealed)
    with pytest.raises(ValueError,match="archive member"):
        delivery.run("verify",plan,root,output)
    wrong.unlink()
    with pytest.raises(ValueError,match="wrong selected sample artifact inventory"):
        delivery.run("verify",plan,root,output)
