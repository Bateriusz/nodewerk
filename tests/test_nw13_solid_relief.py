"""Independent analytic and ordinary source controls for Common v4 relief."""
from dataclasses import replace
from fractions import Fraction as Q
import copy
import math
from pathlib import Path
import re
import struct

import pytest

from test_nw13_solid_rounded_rect import ROOT, rounded
from test_nw13_solid_postlight_graph import child, controls, mixed, packed
from film_solid_postlight import RoundedRectArray, factor
from film_wire_numeric import fp32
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
    assert {row["normal_chord_scope"] for row in report["solid_surface_relief_bounds"]} == {
        "same-input-resolved-pixel-bases-positive-depth"}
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


def _shared_layout(tmp_path):
    template, scene, _, settings, _ = _documents(tmp_path)
    rows = settings["solid_surface"]["materials"]
    for i, name in enumerate(("zero", "reverse", "vertical", "horizontal"), start=3):
        scene["materials"].append(dict(scene["materials"][-1], id=name))
        scene["objects"].append(dict(id=name, geometry="panel", material=name,
                                     transform=dict(position=[i, 1, 0])))
        rows[name] = copy.deepcopy(rows["layered"])
    rows["zero"]["rounded_relief"]["height"] = 0
    rows["reverse"]["rounded_relief"].update(
        height=-.375, flat_half=[.0625,.03125], inverse_edge=[7,8], phase_offset=[.125,-.125])
    rows["reverse"]["postlight"]["course"].update(
        axes=[[.5,.25,0],[-.125,1,0]], phase=[-.375,.625])
    rows["vertical"]["postlight"]["course"]["row_step"] = [0,.5]
    rows["horizontal"]["postlight"]["course"]["column_step"] = [.25,0]
    scene["objects"].append(dict(id="second", geometry="panel", material="reverse",
                                 transform=dict(position=[1, 1, 0], scale=[2,1,1])))
    return template, scene, settings


def _constant_layers(row, ground=(.25,)*3, course=(1.,)*3, wash=(1.,)*3):
    values = row["postlight"]
    values["ground"] = list(ground)
    for name, rgb in (("course", course), ("wash", wash)):
        values[name].update(low=list(rgb), high=list(rgb))


def test_constant_postlight_shares_only_the_selected_layout_and_colors(tmp_path, monkeypatch):
    template, scene, settings = _shared_layout(tmp_path)
    rows = settings["solid_surface"]["materials"]
    for name in ("layered", "zero", "reverse", "horizontal"):
        _constant_layers(rows[name])
    for name in ("tinted", "tinted-peer"):
        scene["materials"].append(dict(scene["materials"][2], id=name))
        scene["objects"].append(dict(id=name, geometry="panel", material=name,
                                    transform=dict(position=[-2, 1, 0])))
        rows[name] = copy.deepcopy(rows["layered"])
        _constant_layers(rows[name], (.125,.25,1.), (.25,.5,1.), (.5,1.,.75))
    scene["materials"].append(scene["materials"].pop(3))
    doc = child(tmp_path, "constant-colors", template, scene, settings)
    root = doc.nodes["film"]
    (_,_,_,model,_,_),_,report = film.admit_film(doc, root)
    groups = surface._constant_postlight_groups(model)
    material_ids = tuple(model.materials)
    assert tuple(tuple(material_ids[i] for i, _ in group) for group in groups) == (
        ("layered", "reverse", "zero"), ("tinted", "tinted-peer"))
    assert model.film_portable_transforms["second"] != model.film_portable_transforms["reverse"]

    for group, expected in zip(groups, ((2.,2.,2.), (.125,1.,2.)), strict=True):
        for _, row in group:
            for position in ((0.,0.,0.), (.25,.125,0.), (-31.,31.,1.)):
                assert struct.pack("<3f", *factor(row.postlight, position)) == struct.pack("<3f", *expected)

    stock_post = surface._postlight_shader(model)
    chosen_post = surface._postlight_shader(model, constant_groups=groups)
    dynamic_slots = tuple(str(material_ids.index(name)) for name in ("vertical", "horizontal"))
    assert re.findall(r"\[noinline\] void postlight(\d+)\(.*?\n}", chosen_post, re.S) == list(dynamic_slots)
    for slot in dynamic_slots:
        helper = re.search(rf"\[noinline\] void postlight{slot}\(.*?\n}}", stock_post, re.S).group()
        assert helper in chosen_post
    for group in groups:
        labels = "\n".join(f"case {i}u:" for i, _ in group)
        assert labels + " {\n    precise float3 product=(4.0*" in chosen_post
    assert chosen_post.count("f=2.0*saturate(product);break;") == 2
    assert report["solid_surface_code_bytes"] == len(surface._shader_source(model) + chosen_post + "\n" +
        relief.shader_source(relief.layout_groups(model), expand_arrays=True))
    optimized = film.emit(doc, root, entry_point="CSMain")
    with monkeypatch.context() as stock:
        stock.setattr(surface, "_constant_postlight_groups", lambda scene: ())
        baseline = film.emit(doc, root, entry_point="CSMain")
        stock_report = film.admit_film(doc, root)[2]
    assert baseline.count(stock_post) == 1
    assert optimized == baseline.replace(stock_post, chosen_post)
    assert report == dict(stock_report, solid_surface_code_bytes=report["solid_surface_code_bytes"])


def test_constant_postlight_rejects_nonexact_inputs_and_insufficient_live_slots():
    from types import SimpleNamespace
    from film_solid_postlight import Layer, Recipe
    course = _course()
    wash = Layer(course.axes, course.phase, (1.,)*3, (1.,)*3)
    recipe = Recipe((.25,)*3, course, wash, False)
    exact_boundary = replace(recipe, ground=(2**-126,)*3,
                             course=replace(course, low=(.25,)*3, high=(.25,)*3))
    admitted = surface.Surface(None, None, recipe, _profile())
    def groups(a, b):
        scene = SimpleNamespace(materials=("a", "b"), film_solid_surfaces={"a":a, "b":b})
        return surface._constant_postlight_groups(scene)
    assert groups(admitted, admitted)
    boundary = replace(admitted, postlight=exact_boundary)
    assert groups(boundary, boundary)
    for fallback in (
        replace(recipe, course=replace(course, high=(1.,1.,1.-2**-24))),
        replace(recipe, wash=replace(wash, high=(1.,1.,1.-2**-24))),
        replace(recipe, ground=(0.,.25,.25)),
        replace(recipe, ground=(-0.,.25,.25)),
        replace(recipe, course=replace(course, low=(0.,)*3, high=(0.,)*3)),
        replace(exact_boundary, wash=replace(wash, low=(.5,)*3, high=(.5,)*3)),
        replace(recipe, ground=(fp32(.3),)*3, wash=replace(wash, low=(fp32(.7),)*3, high=(fp32(.7),)*3)),
    ):
        row = replace(admitted, postlight=fallback)
        assert not groups(row, row)
    zero = replace(admitted, relief=_profile(height=0))
    legacy = replace(admitted, relief=None)
    assert not groups(admitted, zero)
    assert not groups(zero, zero)
    assert not groups(legacy, legacy)


def test_constant_postlight_keeps_original_pre_expansion_limits(tmp_path, monkeypatch):
    import film_solid_postlight
    import nwp_package

    template, scene, settings = _shared_layout(tmp_path)
    rows = settings["solid_surface"]["materials"]
    for name in ("layered", "reverse", "zero"):
        _constant_layers(rows[name])
    doc = child(tmp_path, "constant-capacity", template, scene, settings)
    root = doc.nodes["film"]
    with monkeypatch.context() as stock:
        stock.setattr(surface, "_constant_postlight_groups", lambda scene: ())
        old_material = film.admit_film(doc, root)[2]["solid_surface_code_bytes"]
        old_full = len(film.emit(doc, root, entry_point="CSMain"))
    actual_material = film.admit_film(doc, root)[2]["solid_surface_code_bytes"]
    actual = film.emit(doc, root, entry_point="CSMain")
    assert actual_material < old_material < old_full and len(actual) < old_full
    with monkeypatch.context() as cap:
        cap.setattr(nwp_package, "MAX_BLOB_BYTES", old_full)
        assert film.emit(doc, root, entry_point="CSMain") == actual
        cap.setattr(film_solid_postlight, "canonical_offset", lambda *a: pytest.fail("unadmitted expansion"))
        cap.setattr(nwp_package, "MAX_BLOB_BYTES", old_full-1)
        with pytest.raises(ValueError, match="complete shader source bytes"):
            film.emit(doc, root, entry_point="CSMain")
        cap.setattr(nwp_package, "MAX_BLOB_BYTES", old_material)
        assert film.admit_film(doc, root)[2]["solid_surface_code_bytes"] == actual_material
        cap.setattr(nwp_package, "MAX_BLOB_BYTES", old_material-1)
        with pytest.raises(ValueError, match="generated shader source bytes"):
            film.admit_film(doc, root)
    for name in ("layered", "reverse", "zero"):
        rows[name]["postlight"]["course"].update(rows=10**30, columns=10**30)
    huge = child(tmp_path, "constant-huge", template, scene, settings)
    monkeypatch.setattr(film_solid_postlight, "canonical_offset", lambda *a: pytest.fail("unadmitted expansion"))
    with pytest.raises(ValueError, match="generated shader source bytes"):
        film.admit_film(huge, huge.nodes["film"])


def test_shared_layout_exact_slot_bits_and_independent_object_inverse(tmp_path):
    template, scene, settings = _shared_layout(tmp_path)
    doc = child(tmp_path, "shared", template, scene, settings)
    root = doc.nodes["film"]
    (_,_,_,model,_,_),_,report = film.admit_film(doc, root)
    assert model.film_portable_transforms["second"] != model.film_portable_transforms["reverse"]
    assert report["solid_surface_relief_work_per_hit"] == 672 + 72
    hlsl = film.emit(doc, root, entry_point="CSMain")
    assert re.findall(r"\[noinline\] void solidReliefNormal(\d+)\(", hlsl) == ["2","5","6"]
    dispatch = hlsl.split("bool solidRelief(Hit ",1)[1].split("default:return false;",1)[0]
    assert re.findall(r"case (\d+)u:",dispatch) == ["2","4","5","6"]
    assert "case 2u:\n    case 4u:solidReliefNormal2(" in dispatch
    assert dispatch.count("normal.x,normal.y,normal.z);return true;") == 3
    body = hlsl.split("[noinline] void solidReliefNormal2(",1)[1].split("\n}\n",1)[0]
    assert body.split(") {",1)[0].count("uint ") == 25
    assert "readPreparedFrame(stateBase,objectId).inverse" in body
    assert body.index("nx=geometric.x;ny=geometric.y;nz=geometric.z;") < body.index("switch(")
    labels = re.findall(r"case (\d+)u:(.*?)break;",body,re.S)
    assert [slot for slot,_ in labels] == ["2","4"]
    for slot, block in labels:
        row = settings["solid_surface"]["materials"][scene["materials"][int(slot)]["id"]]
        course, profile = row["postlight"]["course"], row["rounded_relief"]
        values = [*course["axes"][0],course["phase"][0],*course["axes"][1],course["phase"][1],
                  *profile["flat_half"],*profile["inverse_edge"],*profile["phase_offset"],profile["height"]]
        assert [int(bits,16) for bits in re.findall(r"0x([0-9a-f]{8})u",block)] == [
            struct.unpack("<I",struct.pack("<f",x))[0] for x in values]
    assert re.findall(r"tap(\d)=solidReliefGradient2\(phase\+\((.*?)\),flatHalf,inverseEdge\);", body) == [
        ("0","-dx-dy"),("1","-dx+dy"),("2","dx-dy"),("3","dx+dy")]
    assert "float2(solidAffine(rowU,local),solidAffine(rowV,local))" in body
    assert "solidBumpNormalOut(asuint(hit.normal.x)" in hlsl


def test_shared_layout_admission_counts_each_expansion_and_maximum_reachable_cost(tmp_path,monkeypatch):
    import film_solid_postlight
    import nwp_package
    template, scene, settings = _shared_layout(tmp_path)
    rows = settings["solid_surface"]["materials"]
    rows["vertical"]["postlight"]["course"].update(rows=3,columns=2)
    settings["rendering"].update(samples=2)
    scene["lights"] = scene["lights"][:1]
    doc = child(tmp_path,"mixed-cost",template,scene,settings)
    root = doc.nodes["film"]
    (_,_,_,model,_,_),_,report = film.admit_film(doc,root)
    # The larger layout is a singleton. The repeated group's selector
    # cannot execute together with the larger layout on the same hit.
    assert report["solid_surface_relief_work_per_hit"] == 1976
    assert report["solid_surface_relief_dispatch_work"] == (
        1976*2*report["scene_samples_per_pass"]*report["max_scene_passes"])
    groups = relief.layout_groups(model)
    assert all("row_offsets" not in course.__dict__ for group in groups for _,course,_ in group)
    material = surface._shader_source(model) + surface._postlight_shader(model) + "\n"
    assert report["solid_surface_code_bytes"] == len(
        material + relief.shader_source(groups,expand_arrays=True))
    settings["rendering"]["resource_budget"] = {"max_pixel_iterations":report["work_units"]}
    exact = child(tmp_path,"exact",template,scene,settings)
    full = film.emit(exact,exact.nodes["film"],entry_point="CSMain")
    with monkeypatch.context() as cap:
        cap.setattr(nwp_package,"MAX_BLOB_BYTES",len(full))
        assert film.emit(exact,exact.nodes["film"],entry_point="CSMain") == full
        cap.setattr(film_solid_postlight,"canonical_offset",lambda *a: pytest.fail("unadmitted expansion"))
        cap.setattr(nwp_package,"MAX_BLOB_BYTES",len(full)-1)
        with pytest.raises(ValueError,match="complete shader source bytes"):
            film.emit(exact,exact.nodes["film"],entry_point="CSMain")
        settings["rendering"]["resource_budget"]["max_pixel_iterations"] -= 1
        low = child(tmp_path,"short",template,scene,settings)
        with pytest.raises(ValueError,match="worst pixel iterations"):
            film.admit_film(low,low.nodes["film"])
        for name in ("layered","reverse"):
            rows[name]["postlight"]["course"].update(rows=10**30,columns=10**30)
        huge = child(tmp_path,"huge",template,scene,settings)
        with pytest.raises(ValueError,match="generated shader source bytes"):
            film.admit_film(huge,huge.nodes["film"])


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



@pytest.mark.parametrize("portable", (False, True), ids=("native-sources", "portable-sources"))
def test_finite_effects_without_solid_surface_do_not_certify_relief(monkeypatch, portable):
    """Finite effects still use conditional radiance admission without relief."""
    from finite_patch_cases import material_effects_document
    import film_solid_relief_precision as relief_proof

    def unexpected_relief(*_args, **_kwargs):
        pytest.fail("a graph without solid surfaces must not certify rounded relief")

    monkeypatch.setattr(relief_proof, "certify", unexpected_relief)
    doc = material_effects_document(material=False)
    (_, _, _, scene, settings, _), _, workload = film.admit_film(
        doc, doc.nodes["film"], portable_scene=portable)
    assert scene.film_finite_patches is not None
    assert settings["effects"]
    assert scene.film_solid_surfaces is None
    assert "solid_surface_relief_bounds" not in workload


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
