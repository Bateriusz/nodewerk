"""Exercise authored analytic surfaces through the normal Nodewerk film graph."""
from __future__ import annotations
import copy
import json
import math
from pathlib import Path
import sys
import pytest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"tools"))
import nw03_compiler
import nw13_film
import nw13_render
import film_surfaces

BASE=ROOT/"productions/nw20/c_pre_ab"


def documents():
    return [json.loads(BASE.with_suffix("."+suffix+".json").read_text(encoding="utf-8"))
            for suffix in ("geometry","scene","production")]


def graph(tmp_path, docs):
    g,s,p=docs
    path=tmp_path/"pilot.nwgraph"
    path.write_text(nw13_film.import_graph(g,s,p,source_name=str(path)),encoding="utf-8")
    return nw03_compiler.load_graph(path)


def test_analytic_pilot_graph_and_exact_visibility(tmp_path):
    doc=graph(tmp_path,documents())
    root=nw03_compiler._reachable_shader_roots(doc)[0]
    oracle=nw13_film.FrameOracle(doc,root)
    assert oracle.scene.film_surfaces is not None
    assert len(oracle.scene.objects)==5
    cfg=oracle.scene.film_surfaces
    assert sum(s["count"] for s in cfg["objects"].values())==108
    # Positive X in Nodewerk is negative X in the original; grid/field symmetric.
    hit=oracle.renderer.trace((0.,0.,0.),(1.,0.,0.))
    assert hit.object_id=="grid-x"
    assert hit.distance==pytest.approx(9.5)
    assert hit.normal==pytest.approx((-1,0,0))
    assert not film_surfaces.coverage(cfg,0,(.5,0,0))[0]
    assert film_surfaces.coverage(cfg,0,(9.5,0,0))[0]
    assert not film_surfaces.coverage(cfg,0,(0,0,0))[0]
    sky=oracle.renderer.trace((0.,0.,0.),(0.,0.,1.),ignore="grid-z")
    assert sky is not None
    # Exercise raw full-HD geometry separately from the expensive CPU post oracle.
    pixels,_=oracle.renderer.render_region(0,(950,530,954,534))
    assert len(pixels)==4*4*4
    assert all(math.isfinite(x) for x in pixels)
    shader=nw13_film.emit(doc,root,entry_point="Pilot")
    assert "surfaceCoverage" in shader and "RaytracingAccelerationStructure" in shader
    assert "precise float distance=(coordinate-localOrigin[axis])/component" in shader
    assert "return saturate(base*response)" in shader


def test_surface_admission_rejects_bad_envelope_and_silent_unsupported_composition(tmp_path):
    for change in ("spacing","solid-effect","missing-object"):
        docs=documents()
        settings=docs[2]
        if change=="spacing":
            settings["analytic_surfaces"]["objects"]["grid-x"]["spacing"]=100
        elif change=="solid-effect":
            settings["rendering"]["shadows"]=True
        else:
            del settings["analytic_surfaces"]["objects"]["grid-x"]
        doc=graph(tmp_path,docs)
        with pytest.raises(ValueError,match="analytic|plane stack"):
            nw13_film.admit_film(doc,nw03_compiler._reachable_shader_roots(doc)[0])


def test_analytic_shell_and_light_contract():
    docs=documents()
    import nw13_scene
    from types import SimpleNamespace
    scene=nw13_scene.compile_scene(docs[1])
    recipes={}
    def walk(node):
        recipes[node["id"]]=node
        for child in node.get("children",[]):walk(child)
    walk(docs[0]["root"])
    cfg=film_surfaces.compile_surfaces(scene,recipes,docs[2],SimpleNamespace(profile="production-v1"),None,None)
    sky=cfg["objects"]["sky-shell"]
    hit=film_surfaces.intersect(cfg,sky,0,(0,0,0),(1,0,0),(0,0,0),(1,0,0),0,1024)
    assert hit==(512.,(512.,0.,0.),(-1.,0.,0.))
    # Inward faces must not be visible from outside looking into the cube
    # until the far-side front face. A grazing/coplanar ray has no crossing.
    assert film_surfaces.intersect(cfg,sky,0,(600,0,0),(-1,0,0),(600,0,0),(-1,0,0),0,100) is None
    lighting=dict(cfg,ambient=(0,0,0),lights=[dict(kind="directional",toward=(1,0,0),
                     front=(.8,0,0),middle=(0,.7,0),back=(0,0,.6))])
    s=cfg["objects"]["outer-shell"]|{"masked":False}
    assert film_surfaces.shade(lighting,s,0,(1,1,1),(1,0,0),(1,0,0))==(.8,0,0)
    assert film_surfaces.shade(lighting,s,0,(1,1,1),(1,0,0),(0,1,0))==(0,.7,0)
    assert film_surfaces.shade(lighting,s,0,(1,1,1),(1,0,0),(-1,0,0))==(0,0,.6)


def test_surface_screen_pipeline(tmp_path):
    import film_surface_screen as screen
    docs=documents()
    docs[2]["rendering"].update(width=64,height=36)
    doc=graph(tmp_path,docs)
    root=nw03_compiler._reachable_shader_roots(doc)[0]
    oracle=nw13_film.FrameOracle(doc,root)
    cfg=oracle.scene.film_surfaces["screen"]
    assert cfg["ssao"]["samples"]==8
    assert cfg["bloom"]["blur_amplitude"]==48
    source=nw13_film.emit(doc,root,entry_point="Pilot")
    for entry in screen.ENTRIES:
        assert "void "+entry+"(" in source
    assert "ANALYTIC_SURFACE_SCREEN" in source
    assert screen.scratch_bytes(1920,1080)==37324800
    image=oracle.render_crop(0,(30,16,34,20))
    assert len(image)==64 and all(0<=v<=1 for v in image)
    assert image[3::4]==[1.]*16
    assert oracle.render_crop(0,(31,17,32,18))==image[20:24]
    with pytest.raises(ValueError,match="guides"):
        nw13_film.emit_reconstruction(doc,root,entry_point="Pilot")


@pytest.mark.parametrize("name,first_hit,rectangles",[
    ("c_intro",13.5,108),("c_pre_aa",1.5,102)
])
def test_nw20_regular_grid_shot(tmp_path,name,first_hit,rectangles):
    base=ROOT/"productions/nw20"/name
    docs=[json.loads(base.with_suffix("."+s+".json").read_text(encoding="utf-8"))
          for s in ("geometry","scene","production")]
    # Use the same graph compiler and screen pass lowering; the small raster
    # is a portable execution check, not a reference frame for the original.
    docs[2]["rendering"].update(width=64,height=36)
    doc=graph(tmp_path,docs)
    root=nw03_compiler._reachable_shader_roots(doc)[0]
    oracle=nw13_film.FrameOracle(doc,root)
    cfg=oracle.scene.film_surfaces
    assert sum(o["count"] for o in cfg["objects"].values())==rectangles
    hit=oracle.renderer.trace((0.,0.,0.),(1.,0.,0.))
    assert hit.object_id=="grid-x" and hit.distance==pytest.approx(first_hit)
    assert not film_surfaces.coverage(cfg,0,(0,0,0))[0]
    assert film_surfaces.coverage(cfg,0,(first_hit,0,0))[0]
    source=nw13_film.emit(doc,root,entry_point="Pilot")
    if name=="c_intro":
        assert not cfg["screen"]["ao_enabled"]
        assert cfg["screen"]["bloom"]["amplitude"]==1.5
        assert film_surfaces.phase_at(cfg["field"],0)==0
        assert film_surfaces.phase_at(cfg["field"],oracle.scene.duration_ticks//2)==pytest.approx(-.053337309127407195,abs=1e-6)
        assert "#define SURFACE_PHASE_KEYS " in source
        assert "#define SURFACE_AO_DISABLED 1" in source
        assert "grid-x" in cfg["objects"] and "sky-shell" in cfg["objects"]
    else:
        assert cfg["screen"]["ao_enabled"]
        assert cfg["field"]["radial_mode"]=="distance"
        assert "#define SURFACE_RADIAL_DISTANCE 1" in source
        assert "sky-shell" not in cfg["objects"]
        assert cfg["field"]["bias"][1]==pytest.approx(1.575099992752075)
        # Different from the reciprocal field at the same world location.
        assert not film_surfaces.coverage(cfg,0,(9.5,0,0))[0]
    image=oracle.render_crop(oracle.scene.duration_ticks//2,(30,16,34,20))
    assert len(image)==64 and all(0<=v<=1 for v in image)
    assert image[3::4]==[1.]*16


def test_surface_phase_track_rejects_bad_endpoints_and_modes(tmp_path):
    for change in ("bad-mode","missing-end","duplicate-tick","nonfinite-offset"):
        docs=documents()
        field=docs[2]["analytic_surfaces"]["field"]
        end=docs[1]["duration_ticks"]
        field["phase_track"]=[{"tick":0,"offset":0},{"tick":end,"offset":.05}]
        if change=="bad-mode": field["radial_mode"]="unknown"
        elif change=="missing-end": field["phase_track"][1]["tick"]=end-1
        elif change=="duplicate-tick": field["phase_track"][1]["tick"]=0
        else: field["phase_track"][0]["offset"]=float("nan")
        with pytest.raises(ValueError):
            doc=graph(tmp_path,docs)
            nw13_film.admit_film(doc,nw03_compiler._reachable_shader_roots(doc)[0])



def moving_documents():
    base=ROOT/"productions/nw20/c_pre_b"
    return [json.loads(base.with_suffix("."+s+".json").read_text(encoding="utf-8"))
            for s in ("geometry","scene","production")]


def test_nw20_moving_grid_source_controls(tmp_path):
    import nw13_scene
    docs=moving_documents()
    docs[2]["rendering"].update(width=64,height=36)
    doc=graph(tmp_path,docs)
    root=nw03_compiler._reachable_shader_roots(doc)[0]
    oracle=nw13_film.FrameOracle(doc,root)
    cfg=oracle.scene.film_surfaces
    report=json.loads((ROOT/"docs/nw20/regular-grid-semantics.json").read_text(encoding="utf-8"))["shots"][2]
    assert report["name"]=="c_pre_b"
    for sample in report["samples"]:
        tick=sample["tick"]
        for q in sample["fieldSamples"]:
            assert film_surfaces.field_value(cfg,tick,q["point"])==pytest.approx(q["value"],abs=1e-9)
            assert film_surfaces.coverage(cfg,tick,q["point"])==(q["visible"],q["tinted"])
        assert nw13_scene.camera_state(oracle.scene,tick).target==pytest.approx(sample["cameraTarget"],abs=1e-9)
        pos,rot,_=oracle.scene.objects["grid-x"].local_components(tick)
        assert pos==pytest.approx(sample["gridTranslation"],abs=1e-9)
        assert rot==pytest.approx(sample["gridRotationDegrees"],abs=1e-8)
    assert not film_surfaces.coverage(cfg,0,(0,0,0))[0]
    fog=cfg["fog"]
    sky=cfg["objects"]["sky-shell"]
    assert film_surfaces.shade(cfg,sky,0,(0,0,0),(0,0,1),(0,0,-1),fog["near"])==(0,0,0)
    halfway=fog["near"]+fog["range"]/2
    assert film_surfaces.shade(cfg,sky,0,(0,0,0),(0,0,1),(0,0,-1),halfway)==pytest.approx(
        [v*.75*fog["density"] for v in fog["color"]])
    assert cfg["screen"]["ssao"]["samples"]==16
    assert cfg["screen"]["bloom"]["composition"]=="add"
    source=nw13_film.emit(doc,root,entry_point="Pilot")
    for marker in ("#define SURFACE_MULTICENTER 1","#define SURFACE_WAVE_SINE 1",
                   "#define SURFACE_BLOOM_ADD 1","surfaceFog"):
        assert marker in source
    image=oracle.render_crop(oracle.scene.duration_ticks//2,(30,16,34,20))
    assert len(image)==64 and all(0<=v<=1 for v in image)
    assert image[3::4]==[1.]*16


def test_surface_multicenter_rejects_invalid_controls(tmp_path):
    for change in ("axis","waveform","time-range","fog","blend","ambiguous"):
        docs=moving_documents()
        cfg=docs[2]["analytic_surfaces"]
        f=cfg["field"]
        if change=="axis": f["centers"][0]["motion"][0]["axis"]=3
        elif change=="waveform": f["waveform"]="unknown"
        elif change=="time-range": f["time_range"]=[1,0]
        elif change=="fog": cfg["fog"]["range"]=0
        elif change=="blend": cfg["screen"]["bloom"]["composition"]="unknown"
        else: f["center"]=[0,0,0]
        doc=graph(tmp_path,docs)
        with pytest.raises(ValueError):
            nw13_film.admit_film(doc,nw03_compiler._reachable_shader_roots(doc)[0])


def test_morph_shot_native_graph_and_deformed_hits(tmp_path):
    base=ROOT/"productions/nw20/c_pre_c"
    docs=[json.loads(base.with_suffix("."+s+".json").read_bytes()) for s in ("geometry","scene","production")]
    docs[2]["rendering"].update(width=64,height=36)
    doc=graph(tmp_path,docs)
    root=nw03_compiler._reachable_shader_roots(doc)[0]
    oracle=nw13_film.FrameOracle(doc,root)
    cfg=oracle.scene.film_surfaces
    assert len(cfg["objects"])==4
    spec=cfg["objects"]["grid-y"]|{"masked":False}
    # Independent vertex witness from the source mesh. Shoot from just above
    # the front face so the neighboring layer cannot win.
    time0,time1=cfg["deformation"]["time_range"]
    tick=round((.5-time0)/(time1-time0)*cfg["duration"])
    origin=(4,-8.4,9.5)
    hit=film_surfaces.intersect(cfg,spec,tick,origin,(0,-1,0),origin,(0,-1,0),0,.1)
    assert hit and hit[1][1]==pytest.approx(-8.445903897626172,abs=.00001)
    assert hit[2]==(0,1,0)
    # Exercise the actual clipped scene with the post chain and the shader emitter.
    rgba=oracle.render_crop(tick,(32,18,33,19))
    assert len(rgba)==4 and all(math.isfinite(x) for x in rgba) and rgba[3]==1
    shader=nw13_film.emit(doc,root,entry_point="Morph")
    assert "traceHeight(pose" in shader and "fieldMapSample(p.xy" in shader


def pre_f_documents():
    base=ROOT/"productions/nw20/c_pre_f"
    return [json.loads(base.with_suffix("."+s+".json").read_bytes()) for s in ("geometry","scene","production")]


def test_nw20_falling_morph_geometry_field_and_ordered_coverage(tmp_path):
    import nw13_scene

    docs=pre_f_documents()
    docs[2]["rendering"].update(width=65,height=37)
    d=graph(tmp_path,docs)
    root=d.nodes["film"]
    o=nw13_film.FrameOracle(d,root)
    cfg=o.scene.film_surfaces
    assert cfg["duration"]==658288
    assert set(cfg["objects"])=={"grid-y","grid-z","sky-shell"}
    assert cfg["deformation"]["size"]==24 and cfg["deformation"]["falling"]
    assert cfg["screen"]["bloom"]["blur_amplitude"]==pytest.approx(16.34200096130371)
    t0,t1=0,cfg["duration"]-1
    mid=cfg["duration"]//2
    for t in (t0,mid,t1):
        # Independent original clip clock, orbit and pose binding.
        us=min(1.,((3949723+t)*152917/(65536*48000)-192)/32)
        yaw=(.5-us)*math.tau
        pitch=.029999999329447746*math.tau
        r=6.-us
        expected=(r*math.cos(pitch)*math.sin(yaw),r*math.sin(pitch),-r*math.cos(pitch)*math.cos(yaw))
        assert nw13_scene.camera_state(o.scene,t).position==pytest.approx(expected,abs=8e-5)
        lo,tint,upper=film_surfaces._window(cfg,t)
        assert lo==pytest.approx(-.16)
        assert upper==pytest.approx(.14+.1*us,abs=2e-7)
        assert tint==pytest.approx(upper-.01,abs=1e-8)
        q=(.5,0,0.)
        # Independently express the source reciprocal potential, center
        # contraction, and separate texture contribution at an ordinary point.
        src=[((1.875,.375,1.75),.6450000405311584),
             ((-1.0700000524520874,1.2200000286102295,-4.5),.6349999904632568),
             ((-10*math.sin(us*1.9*math.pi),-.05000000074505806,-1.1299999952316284),.8349999785423279),
             ((0.,2.375,-.375),.48000001907348633)]
        recip=sum(strength/math.dist(q,tuple(v*(1-us) for v in place)) for place,strength in src)
        tex=cfg["field"]["texture"]["map"].sample(-q[0]*.20000000298023224,q[1]*.20000000298023224)
        raw=.33500000834465027/recip+2.9600000381469727-.5*(1-us)*tex
        assert film_surfaces.field_value(cfg,t,q)==pytest.approx(raw-math.floor(raw),abs=2e-6)
        assert film_surfaces.coverage(cfg,t,q)==(True,False)
        rgba=o.render_crop(t,(31,17,34,20))
        assert len(rgba)==36 and rgba[3::4]==[1.]*9
        assert all(math.isfinite(x) and 0<=x<=1 for x in rgba)

    a=cfg["objects"]["grid-y"]
    for y,dy in ((-8.072643297129645,-1),(-8.022086488495573,1)):
        origin=(3.,y-.02*dy,7.125)
        ray=(0.,dy,0.)
        hit=film_surfaces.intersect(cfg,a|{"masked":False},0,origin,ray,origin,ray,0,.1)
        assert hit[1][1]==pytest.approx(y,abs=4e-6)
        assert hit[2]==(0,-dy,0)
    origin, ray=(3.,29.,7.125),(0.,-1.,0.)
    unmasked=film_surfaces.intersect(cfg,a|{"masked":False},0,origin,ray,origin,ray,.05,60.)
    masked=film_surfaces.intersect(cfg,a,0,origin,ray,origin,ray,.05,60.)
    assert masked[0]-unmasked[0]==pytest.approx(8.)
    assert film_surfaces.coverage(cfg,0,unmasked[1])[0] is False
    assert film_surfaces.coverage(cfg,0,masked[1])[0] is True
    shader=nw13_film.emit(d,root,entry_point="MorphFall")
    assert "center*=lerp(" in shader and "HEIGHT_GAIN*(1.0-time*time)" in shader
    assert "tintLower" in shader and "value<=upper" in shader
    assert "surfaceApertureFlush" in shader and "precise float advance" in shader
    assert "traceHeight(pose" in shader and "fieldMapSample(p.xy" in shader


def test_nw20_falling_morph_admission_and_fixed_window_edges(tmp_path,monkeypatch):
    docs=pre_f_documents()
    d=graph(tmp_path,docs)
    root=d.nodes["film"]
    (prepared,recipes,bounds,scene,settings,emitter),dispatch,usage=nw13_film.admit_film(d,root)
    cfg=scene.film_surfaces
    assert usage["analytic_surface_control_work"]>1_900_000
    assert usage["work_units"]<usage["work_limit"]
    for tick in (0,cfg["duration"]//2,cfg["duration"]-1,cfg["duration"]):
        _,lower,upper=film_surfaces._window(cfg,tick)
        eps=2**-23
        for phase,want in [(lower-eps,(True,False)),(lower,(True,False)),(lower+eps,(True,True)),
                           (upper-eps,(True,True)),(upper,(True,False)),(upper+eps,(False,False))]:
            monkeypatch.setattr(film_surfaces,"field_value",lambda *_:phase)
            assert film_surfaces.coverage(cfg,tick,(1.,2.,3.))==want
    base=pre_f_documents()
    # Full end-to-end admission rejects impossible geometry and invalid controls.
    for variant,match in [("falloff","unknown analytic heightfield falloff"),
                          ("duration","ordered time_range"),("scale","outside finite domain"),
                          ("upper","noncollapsed attached tint band"),("budget","per-pixel iteration budget"),
                          ("shrunken-proxy","height stack exceeds its conservative envelope")]:
        g,s,p=copy.deepcopy(base)
        a=p["analytic_surfaces"]
        if variant=="falloff":
            a["deformation"]["gain_falloff"]="upside-down"
        elif variant=="duration":
            a["deformation"]["time_range"]=[.9,.2]
        elif variant=="scale":
            a["field"]["center_scale"]=[1.,-.01]
        elif variant=="upper":
            a["field"]["upper_end"]=-.159999
        elif variant=="budget":
            p["rendering"]["resource_budget"]={"max_pixel_iterations":usage["work_units"]-1}
        else:
            g["root"]["children"][0]["children"][0]["parameters"]["half_extents"][1]=16
        selected=graph(tmp_path,(g,s,p))
        with pytest.raises(ValueError,match=match):
            nw13_film.admit_film(selected,selected.nodes["film"])
