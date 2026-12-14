"""Independent analytic and ordinary source controls for Common v4 relief."""
from dataclasses import replace
from fractions import Fraction as Q
import copy
import math
from pathlib import Path
import struct

import pytest

from test_nw13_solid_rounded_rect import ROOT, rounded
from test_nw13_solid_postlight_graph import child, controls, mixed, packed
from film_solid_postlight import RoundedRectArray
import film_solid_relief as relief
import film_solid_surface as surface
import nw03_compiler as compiler
import nw08_editor as editor
import nw13_film as film
import nw20_composition as composition
import nw20_whole_film as whole
from film_role_demand import authored_cues, known_material_markers, resolve


def _course(axes=((1,0,0),(0,1,0)), phase=(.56,.5), columns=1, rows=1):
    return RoundedRectArray(axes,phase,(1,)*3,(1,)*3,(.1,.1),(8.,8.),
                            columns,rows,(.5,0),(-.125,-.375))


def _profile(**edits):
    return replace(relief.Profile(.45,(0.,0.),(4.,6.),(0.,0.)),**edits)


_INVERSE = ((1,0,0,0),(0,1,0,0),(0,0,1,0),(0,0,0,1))
_EYE = (0,0,4)
_FORWARD = (0,0,-1)
_RAY = (0,0,-1)
_NG = (-0.,0.,1.)


def _normal(course, profile, bx=(0.,0.,0.), by=(0.,0.,0.), inverse=_INVERSE, ray=_RAY):
    return relief.response(course,profile,inverse,(0,0,0),(0,0,0),_NG,ray,(_EYE,_FORWARD,bx,by))


def _height_at(point, offsets, flat, edges):
    value = 0
    for offset in offsets:
        uv = tuple((x + d) % 1 - Q(1,2) for x,d in zip(point,offset,strict=True))
        terms = [max(0, (abs(x) - f) * c) for x,f,c in zip(uv,flat,edges,strict=True)]
        value += max(0, 1 - sum(x*x for x in terms))**2
    return value


def test_relief_periodic_gradient_matches_independent_height_and_signed_axes():
    course = _course(columns=2,rows=3)
    profile = _profile(flat_half=(1/32,1/32))
    offsets = [(Q(x,2)-Q(y,8),-Q(3*y,8)) for y in range(3) for x in range(2)]
    eps = Q(1,2**24)
    for point in ((Q(1,3),Q(3,7)),(0,Q(1,9)),(Q(-7,9),Q(19,13)),(Q(1,2),Q(7,8))):
        partial = []
        for axis in range(2):
            a,b = ([x+(e if i==axis else 0) for i,x in enumerate(point)] for e in (-eps,eps))
            partial.append(((_height_at(b,offsets,profile.flat_half,profile.inverse_edge)
                            - _height_at(a,offsets,profile.flat_half,profile.inverse_edge))/(2*eps)))
        assert relief.gradient(course,profile,point)==pytest.approx(partial,abs=1e-5)
        assert relief.gradient(course,profile,(point[0]-2,point[1]+1))==pytest.approx(partial,abs=1e-5)
    for phase, axis in (((.56,.5),0),((.44,.5),0),((.5,.56),1),((.5,.44),1)):
        got = _normal(_course(phase=phase),_profile())
        assert got[axis]*(phase[axis]-.5) > .02
        assert got[1-axis]==pytest.approx(0)
        reversed_normal = _normal(_course(phase=phase),_profile(height=-.45))
        assert reversed_normal==pytest.approx((-got[0],-got[1],got[2]))
    assert _normal(_course(phase=(-.44,.5)),_profile()) == _normal(_course(),_profile())


def test_relief_bounds_skew_footprint_keeps_exact_identity_at_zero_plateau_and_cutoff():
    pack = lambda n:struct.pack("<3f",*n)
    normal = _normal(_course(),_profile())
    assert normal[0]>.8 and normal[2]<.6
    assert _normal(_course(),_profile(phase_offset=(1/16,0)))!=normal
    expected = (4,1.2,0),(.8,1.8,0)
    course = _course(axes=expected)
    point = _normal(course,_profile())
    skewed = _normal(course,_profile(),(.009,0,0),(0,-.009,0))
    assert math.dist(skewed,point)>.10
    assert math.dist(skewed,_NG)>.25
    for actual in (_normal(_course(),_profile(height=0)),
                   _normal(_course(),_profile(flat_half=(.08,.08))),
                   _normal(course,_profile(),(.015,0,0),(0,-.015,0)),
                   _normal(course,_profile(),ray=(1.,0.,0.))):
        assert pack(actual)==pack(_NG)
    skew_inverse = ((1,1/8,0,0),(1/4,1,0,0),(0,0,1,0),(0,0,0,1))
    assert _normal(_course(),_profile(),inverse=skew_inverse)[1]>0


def _documents(tmp_path):
    template,scene,settings = controls(mirror=False)
    settings = rounded(settings)
    settings["solid_surface"]["materials"]["layered"]["bump"]["height"]=0
    settings["solid_surface"]["materials"]["layered"]["postlight"]["course"].update(
        axes=[[1,0,0],[0,1,0]],phase=[.56,.5],columns=1,rows=1)
    enabled = copy.deepcopy(settings)
    enabled["solid_surface"]["version"]=4
    enabled["solid_surface"]["materials"]["layered"]["rounded_relief"] = dict(
        height=.45,flat_half=[0,0],inverse_edge=[4,6],phase_offset=[0,0])
    return template, scene, settings, enabled, child(tmp_path,"legacy",template,scene,settings)


def test_relief_actual_graph_role_and_ordinary_renderer_keep_legacy_and_peers(tmp_path):
    template,scene,settings,enabled,before = _documents(tmp_path)
    after = child(tmp_path,"enabled",template,scene,enabled)
    assert packed(before)==packed(after)
    zero = copy.deepcopy(enabled)
    zero["solid_surface"]["materials"]["layered"]["rounded_relief"]["height"]=0
    off = child(tmp_path,"zero",template,scene,zero)
    views = [film.FrameOracle(d,d.nodes["film"]) for d in (before,after,off)]
    x,y = views[0].width//2,views[0].height//2
    crop = (x-2,y-2,x+3,y+3)
    baseline,active,disabled = (o.sample(0,crop)[:2] for o in views)
    assert baseline==disabled and active[1]==baseline[1] and active[0]!=baseline[0]
    report = film.admit_film(after,after.nodes["film"])[2]
    assert report["solid_surface_relief_work_per_hit"]==672
    assert all(row["normalized_length_upper"]<257/256 for row in report["solid_surface_relief_bounds"])
    shader = film.emit(after,after.nodes["film"],entry_point="CSMain")
    assert relief.MARKER in shader and "if (reliefSelected && cosine<=0)" in shader
    assert not any(m in shader for m in (surface.MARKER,surface.POSTLIGHT_MARKER,surface.ROUNDED_RECT_MARKER))
    assert "solidReliefNormal" not in film.emit(off,off.nodes["film"],entry_point="CSMain")
    with pytest.raises(ValueError,match="require Common"):
        film.emit_reconstruction(after,after.nodes["film"],entry_point="CSMain")
    saved = tmp_path/"enabled.nwgraph"
    opened = editor.GraphEditorSession.open(saved)
    opened.save(saved)
    assert editor.GraphEditorSession.open(saved).semantic_digest==opened.semantic_digest
    master = mixed(tmp_path)
    child(tmp_path,"v2",template,scene,enabled)
    document=compiler.load_graph(master)
    program=composition.read(document)
    extent=(1920,1080)
    lower=whole.lower_program(document,program,whole.overlay_atlas(program,extent),extent)
    cues=tuple(authored_cues(program))
    roles=resolve(lower[3],lower[5],cues,known_markers=known_material_markers())
    demanded=[r for r in roles if r.authored.features[0].version==4]
    assert {r.entry for r in demanded}=={"CSMain","FilmPrepare","FilmRefit"}
    shaders=list(lower[5])
    slot=demanded[0].slot-1
    shaders[slot]=replace(shaders[slot],hlsl=shaders[slot].hlsl.replace(relief.MARKER,surface.ROUNDED_RECT_MARKER))
    with pytest.raises(ValueError,match="wrong feature markers"):
        resolve(lower[3],shaders,cues,known_markers=known_material_markers())


def test_relief_rejects_ambiguous_inputs_and_reserves_work_before_expanding(tmp_path):
    template,scene,settings,enabled,_ = _documents(tmp_path)
    for field,value,error in (
        ("flat_half",[.4,0],"support"),("inverse_edge",[0,6],"support"),
        ("phase_offset",[.5,0],"phase_offset"),("height",True,"binary32"),
        ("ignored",1,"expected exactly")):
        mutated=copy.deepcopy(enabled)
        mutated["solid_surface"]["materials"]["layered"]["rounded_relief"][field]=value
        doc=child(tmp_path,"invalid",template,scene,mutated)
        with pytest.raises(ValueError,match=error):
            film.admit_film(doc,doc.nodes["film"])
    for mode,error in (("bump","live quartic"),("array","shader source bytes"),
                       ("reflection","requires ordinary Common"),("legacy","expected color")):
        mutated=copy.deepcopy(enabled)
        slot=mutated["solid_surface"]["materials"]["layered"]
        if mode=="bump":
            slot["bump"]["height"]=.04
        elif mode=="array":
            slot["postlight"]["course"]["columns"]=10**25
        elif mode=="reflection":
            mutated["rendering"]["reflection_bounces"]=1
        else:
            mutated["solid_surface"]["version"]=3
        doc=child(tmp_path,"invalid",template,scene,mutated)
        with pytest.raises(ValueError,match=error):
            film.admit_film(doc,doc.nodes["film"])

    # Opposite, non-collinear axes can subtract equal positive bounds while
    # adding the actual opposite signed U and V slopes. Exercise the actual
    # admitted source: rejecting on the product envelope cannot rely on
    # cancellation between these independently signed channels.
    mutated=copy.deepcopy(enabled)
    slot=mutated["solid_surface"]["materials"]["layered"]
    slot["postlight"]["course"].update(axes=[[1,0,0],[-1,1/1024,0]],phase=[.56,.44])
    slot["rounded_relief"].update(inverse_edge=[4,4],height=1_000_000)
    q=Q(1)-2*(Q(6,100)*4)**2
    slope=4*q*(Q(6,100)*4)*4
    assert 2*slope*slot["rounded_relief"]["height"]>6_000_000
    doc=child(tmp_path,"opposed-axes-overflow",template,scene,mutated)
    with pytest.raises(ValueError,match="tangent projection cannot certify"):
        film.admit_film(doc,doc.nodes["film"])
    slot["rounded_relief"]["height"]=32
    doc=child(tmp_path,"opposed-axes-valid",template,scene,mutated)
    assert film.admit_film(doc,doc.nodes["film"])[2]["solid_surface_relief_bounds"]


def test_relief_negative_shading_cosine_still_queries_the_geometric_caster(tmp_path, monkeypatch):
    template,scene,settings,enabled,_ = _documents(tmp_path)
    # The light has positive Ng cosine and negative cosine against live Ns.
    scene["lights"]=[dict(scene["lights"][0],position=[-1.6,0,1.45],range=10,intensity=2)]
    scene["objects"].append(dict(id="caster",geometry="panel",material="trim",
                                 transform=dict(position=[-.8,0,.85],scale=[.08]*3)))
    for p in (settings,enabled):
        p["rendering"]["shadows"]=True
    enabled["solid_surface"]["materials"]["layered"]["rounded_relief"]["height"]=3
    xyz = ((0,0,4),_FORWARD,(.001,0,0),(0,-.001,0))
    for exclusions in (None,["caster"]):
        witnesses=[]
        for label,options in (("off",settings),("live",enabled)):
            options=copy.deepcopy(options)
            if exclusions:
                options["point_shadow_casters"]=dict(version=1,exclude=exclusions)
            doc=child(tmp_path,label,template,scene,options)
            renderer=film.FrameOracle(doc,doc.nodes["film"]).renderer
            hit=renderer.trace((0,0,3),_RAY)
            assert hit.object_id=="selected"
            actual=renderer._shadowed
            calls=[]
            def log(p,light,ignore):
                answer=actual(p,light,ignore)
                calls.append((p,light,ignore,answer))
                return answer
            with monkeypatch.context() as patch:
                patch.setattr(renderer,"_shadowed",log)
                rgb=renderer._direct(hit,_RAY,relief_camera=xyz)
            witnesses.append((hit,calls,rgb))
        assert witnesses[0][:2]==witnesses[1][:2]
        query,=witnesses[1][1]
        assert query[2:]==("selected",not bool(exclusions))
        if exclusions:
            assert witnesses[1][2]!=witnesses[0][2]
