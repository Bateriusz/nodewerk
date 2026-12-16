"""Source-shaped material arithmetic and ordinary v3 compiler controls."""
from dataclasses import replace
from fractions import Fraction as Q
from hashlib import sha256
import copy
import json
from pathlib import Path
import random
import subprocess
import sys

import pytest

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/"tools"),str(ROOT/"tools/ci")]
import film_solid_postlight as post
import film_solid_surface as surface
import nw03_compiler as compiler
import nw08_editor as editor
import nw13_film as film
import nw20_composition as composition
import nw20_whole_film as whole
from film_role_demand import authored_cues,known_material_markers,resolve
from test_nw13_solid_postlight_graph import controls,enable,child,admit,packed,rgba,mixed


SHAPE=dict(pattern="rounded_rect_array",flat_half=[.22499997913837433,.14300000667572021],
           inverse_edge=[40.00001525878906]*2,columns=2,rows=3,column_step=[.5,0],
           row_step=[-.3374999761581421,-.33399999141693115])


def rounded(options):
    options=enable(options)
    options["solid_surface"]["version"]=3
    recipe=options["solid_surface"]["materials"]["layered"]["postlight"]
    recipe["ground"]=[.25]*3
    recipe["course"].pop("stagger")
    recipe["course"].update(copy.deepcopy(SHAPE),phase=[0,0],low=[.12]*3,high=[1]*3)
    recipe["wash"].update(low=[1]*3,high=[1]*3)
    return options


def typed(options):
    binding=surface.strict_production(json.dumps(options))["solid_surface"]
    return surface.postlight_bindings(binding,("plaster","layered"),{"plaster","layered"})["layered"]


def test_v3_exact_offsets_preserve_integer_indices_and_endpoint_rounding():
    _,_,p=controls()
    course=typed(rounded(p)).course
    assert course.column_offsets==((0.,0.),(.5,0.))
    assert course.row_offsets==((0.,0.),(.6625000238418579,.6660000085830688),
                               (.3250000476837158,.3320000171661377))
    assert post.canonical_offset(.5,2**100+1)==.5
    assert post.canonical_offset(-.25,2**200+3)==.25
    assert post.canonical_offset(2**-25,16777217)==.5  # halfway, even lower
    assert post.canonical_offset(2**-25,16777219)==.5+2**-23  # even upper
    assert post.canonical_offset(2**-25,33554431)==0.  # rounded upper seam
    assert post.canonical_offset(2**-149,1)==0.  # FTZ after the one rounding
    assert post.canonical_offset(2**-126,1)==2**-126


def _ideal(course,u,v):
    # Independent rational continuous field. Offsets below are decoded,
    # frozen binary32 source constants, not calls to the implementation.
    columns=((0,0),(Q(1,2),0))
    rows=((0,0),(Q(11114906,16777216),Q(11173626,16777216)),
          (Q(5452596,16777216),Q(5570036,16777216)))
    total=Q(0)
    for r in rows:
        value=Q(0)
        for c in columns:
            xy=[]
            for x,offset,other,s,k in zip((u,v),r,c,course.flat_half,course.inverse_edge,strict=True):
                t=(Q(x)+offset+other)%1
                xy.append(min(Q(1),max(Q(0),(abs(t-Q(1,2))-Q(s))*Q(k))))
            value=min(Q(1),value+max(Q(0),1-xy[0]**2-xy[1]**2))
        total=min(Q(1),total+value)
    return 2*(Q(course.low[0])+(Q(course.high[0])-Q(course.low[0]))*total)


def test_v3_rational_planes_edges_corners_wrap_and_outward_perturbations():
    _,_,p=controls()
    recipe=typed(rounded(p))
    recipe=replace(recipe,course=replace(recipe.course,axes=((1.,0.,0.),(0.,1.,0.))))
    rng=random.Random(114)
    points=[(Q(u,1000),Q(v,1000)) for u in (-1000,-750,0,240,249,250,251,260,275,500,750,1000)
            for v in (-1000,0,166,168,250,332,334,340,357,500,666,668,750,834,1000)]
    points += [(Q(rng.randrange(-2000000,2000001),1000000),
                Q(rng.randrange(-2000000,2000001),1000000)) for _ in range(80)]
    error=Q(2)**-19
    bound=post.factor_error_bound(recipe,(error,error),(0,0))[0]
    assert Q(1,255)<bound<1
    for u,v in points:
        ideal=_ideal(recipe.course,u,v)
        for du,dv in ((0,0),(error,error),(-error,error),(error,-error)):
            pu,pv=post._f32(float(u+du)),post._f32(float(v+dv))
            # Include conversion displacement in the explicitly supplied phase bound.
            actual_error=max(abs(Q(pu)-u),abs(Q(pv)-v))
            actual_bound=post.factor_error_bound(recipe,(actual_error,actual_error),(0,0))[0]
            actual=post.factor(recipe,(pu,pv,0.))[0]
            assert 0<=actual<=2 and abs(Q(actual)-ideal)<=actual_bound
    for u,v in ((0,0),(.5,.5),(.25,.5),(-.25,.5)):
        a=post.rounded_rect_weight(recipe.course,(u,v))
        assert a==post.rounded_rect_weight(recipe.course,(u+1,v-1))


def test_v3_strict_shape_schema_and_original_integer_counts(tmp_path):
    t,s,p=controls();p3=rounded(p)
    raw=json.dumps(p3,separators=(",",":"))
    for token in ("2.0","2e0","true","false","0","-1","null","[2]",'"2"'):
        bad=raw.replace('"columns":2',f'"columns":{token}')
        with pytest.raises(ValueError,match="integer|counts"):
            typed(json.loads(bad))
        # Preserve numeric spellings through the actual ordinary JSON reader.
        with pytest.raises(ValueError,match="integer|counts"):
            parsed=film.parse_production(bad)
            surface.postlight_bindings(parsed["solid_surface"],("layered","plaster"),{"layered","plaster"})
    def reject(edit):
        candidate=copy.deepcopy(p3)
        edit(candidate["solid_surface"]["materials"]["layered"]["postlight"]["course"])
        with pytest.raises(ValueError):
            admit(child(tmp_path,"bad-shape",t,s,candidate))
    for edit in (
        lambda c:c.update(stagger=True),lambda c:c.update(pattern="unknown"),
        lambda c:c.update(flat_half=[.5,.1]),lambda c:c.update(flat_half=[-.1,.1]),
        lambda c:c.update(inverse_edge=[0,40]),lambda c:c.update(inverse_edge=[2,40]),
        lambda c:c.update(inverse_edge=[1e-500,40]),lambda c:c.update(inverse_edge=[float("inf"),40]),
        lambda c:c.update(column_step=[1.0001,0]),lambda c:c.update(row_step=[0]),
        lambda c:c.update(columns=1.5),lambda c:c.update(rows=True),
        lambda c:c.update(axes=[[1,0,0],[2,0,0]]),lambda c:c.update(extra=1),
    ):
        reject(edit)
    with pytest.raises(ValueError,match="duplicate"):
        film.parse_production(raw.replace('"columns":2','"columns":2,"columns":2'))
    with pytest.raises(ValueError,match="finite|normal|underflow"):
        film.parse_production(raw.replace('"column_step":[0.5,0]','"column_step":[1e-500,0]'))
    legacy=enable(p);legacy["solid_surface"]["version"]=3
    with pytest.raises(ValueError,match="reachable rounded_rect_array"):
        admit(child(tmp_path,"empty-v3",t,s,legacy))
    wrong_version=copy.deepcopy(p3);wrong_version["solid_surface"]["version"]=2
    with pytest.raises(ValueError,match="expected exactly"):
        admit(child(tmp_path,"v2-shape",t,s,wrong_version))


def test_v3_pre_enumeration_byte_and_work_admission_and_halo_accounting(tmp_path,monkeypatch):
    import nwp_package
    t,s,p=controls();p3=rounded(p)
    base=admit(child(tmp_path,"legacy",t,s,enable(p)))[2]
    doc=child(tmp_path,"rounded",t,s,p3)
    (_,_,_,scene,opts,_),_,report=admit(doc)
    course=scene.film_solid_surfaces["layered"].postlight.course
    assert "column_offsets" not in course.__dict__ and "row_offsets" not in course.__dict__
    assert report["solid_surface_rounded_rect_work_per_hit"]==212
    assert report["solid_surface_shading_work"]==base["solid_surface_shading_work"]+212
    assert report["solid_surface_rounded_rect_dispatch_work"]==212*report["scene_samples_per_pass"]*report["max_scene_passes"]
    assert len(surface._rounded_rect_shader(course))==surface.rounded_rect_source_bytes(course)
    assert report["solid_surface_code_bytes"]==len(surface._shader_source(scene)+surface._postlight_shader(scene))

    with monkeypatch.context() as m:
        m.setattr(post,"canonical_offset",lambda *args:pytest.fail("enumerated before refusing budget"))
        huge=copy.deepcopy(p3)
        huge["solid_surface"]["materials"]["layered"]["postlight"]["course"].update(columns=10**100,rows=10**100)
        huge["rendering"]["resource_budget"]={"max_pixel_iterations":2**63-1}
        with pytest.raises(ValueError,match="generated shader source bytes"):
            admit(child(tmp_path,"huge-count",t,s,huge))
        low=copy.deepcopy(p3)
        low["rendering"]["resource_budget"]={"max_pixel_iterations":base["work_units"]+211}
        with pytest.raises(ValueError,match="worst pixel iterations with solid-surface"):
            admit(child(tmp_path,"work-refusal",t,s,low))
    full=film.emit(doc,doc.nodes["film"],entry_point="CSMain",portable_scene=True)
    with monkeypatch.context() as m:
        m.setattr(post,"canonical_offset",lambda *args:pytest.fail("expanded before complete source refusal"))
        m.setattr(nwp_package,"MAX_BLOB_BYTES",len(full)-1)
        with pytest.raises(ValueError,match="complete shader source bytes"):
            film.emit(doc,doc.nodes["film"],entry_point="CSMain",portable_scene=True)
    multi=copy.deepcopy(p3);multi["rendering"]["samples"]=3
    multi["effects"]["bloom"]["radius"]=2
    out=admit(child(tmp_path,"halo",t,s,multi))[2]
    assert out["solid_surface_rounded_rect_dispatch_work"]==212*3*out["scene_samples_per_pass"]*out["max_scene_passes"]
    assert out["scene_samples_per_pass"]>multi["rendering"]["width"]*multi["rendering"]["height"]


def test_v3_actual_bounds_keep_legacy_cutoff_and_preserve_scope(tmp_path):
    t,s,p=controls();p3=rounded(p)
    doc=child(tmp_path,"rounded",t,s,p3)
    _,_,report=admit(doc)
    bounds=report["solid_surface_rounded_rect_bounds"]
    assert {row["consumer"] for row in bounds}=={"Common","CPU"}
    for row in bounds:
        assert row["receiver"]=="selected" and row["material"]=="layered"
        assert all(Q(f)<Q(1,256) for f in row["course_phase_fraction"])
        assert all(Q(v)>=Q(f) for v,f in zip(row["factor_upper"],row["factor_fraction"],strict=True))
        assert max(row["factor_upper"])>1/255
    # A legacy row in the same v3 document retains its own old threshold.
    invalid=copy.deepcopy(p3)
    legacy=copy.deepcopy(enable(p)["solid_surface"]["materials"]["layered"]["postlight"])
    legacy["ground"]=[1]*3
    legacy["course"].update(axes=[[64,0,0],[0,64,0]],low=[0]*3,high=[1]*3)
    legacy["wash"].update(axes=[[64,0,0],[0,64,0]],low=[0]*3,high=[1]*3)
    invalid["solid_surface"]["materials"]["plaster"]["postlight"]=legacy
    with pytest.raises(ValueError,match="postlight phase/factor cannot be certified.*unchanged_shared"):
        admit(child(tmp_path,"legacy-cutoff",t,s,invalid))
    fine=copy.deepcopy(p3)
    fine["solid_surface"]["materials"]["layered"]["postlight"]["course"]["axes"]=[[1000,0,0],[0,1000,0]]
    with pytest.raises(ValueError,match="postlight phase/factor cannot be certified"):
        admit(child(tmp_path,"phase-refusal",t,s,fine))
    for field in ("reflection_bounces",):
        changed=copy.deepcopy(p3);changed["rendering"][field]=1
        with pytest.raises(ValueError,match="requires ordinary Common"):
            admit(child(tmp_path,"reflection",t,s,changed))
    for entry in ("CSMain","FilmPrepare","FilmRefit"):
        shaders,errors=compiler.lower_to_fused_hlsl(doc,target="cs_6_5",entry_point=entry,portable_scene=True)
        assert not shaders and "Common cs_6_0 film target" in str(errors)
    with pytest.raises(ValueError,match="not DLSS/DLAA"):
        film.emit_reconstruction(doc,doc.nodes["film"],entry_point="CSMain",portable_scene=True)
    with pytest.raises(ValueError,match="not inline DXR"):
        film.compile_inline_ray_payload(doc,tmp_path/"unused",tmp_path/"absent-dxc")


def test_v3_studio_scene_peers_role_identity_and_real_source_edits(tmp_path):
    t,s,p=controls();p3=rounded(p)
    baseline=child(tmp_path,"legacy",t,s,enable(p))
    doc=child(tmp_path,"rounded",t,s,p3)
    path=tmp_path/"rounded.nwgraph"
    session=editor.GraphEditorSession.open(path)
    digest=session.semantic_digest
    session.save(path)
    assert editor.GraphEditorSession.open(path).semantic_digest==digest
    assert packed(doc)==packed(baseline)
    before,after=rgba(baseline),rgba(doc)
    assert [x[0] for x in before]==[x[0] for x in after]
    assert before[0]==after[0] and before[2]==after[2] and before[1][1]!=after[1][1]
    master=mixed(tmp_path)
    # Replace the actual v2 child of an ordinary composition, keeping cue,
    # scene, descriptor and material identities independently derived.
    child(tmp_path,"v2",t,s,p3)
    d=compiler.load_graph(master);f=composition.read(d);extent=(1920,1080)
    *_,frame,_,shaders,_=whole.lower_program(d,f,whole.overlay_atlas(f,extent),extent)
    cues=tuple(authored_cues(f));known=known_material_markers()
    roles=resolve(frame,shaders,cues,known_markers=known)
    v3=[r for r in roles if r.authored.features[0].version==3]
    assert {r.entry for r in v3}=={"CSMain","FilmPrepare","FilmRefit"}
    assert all(r.authored.features[0].marker==surface.ROUNDED_RECT_MARKER for r in v3)
    expected=film.emit(doc,doc.nodes["film"],entry_point="CSMain",portable_scene=True)
    assert "postlightWrap" in expected and "precise float2 edge=saturate(scaled)" in expected
    assert "asfloat(0x3f29999au)" in expected
    for key,value in (("row_step",[0,0]),("column_step",[0,.5]),("flat_half",[.2,.1])):
        changed=copy.deepcopy(p3)
        changed["solid_surface"]["materials"]["layered"]["postlight"]["course"][key]=value
        mutated=child(tmp_path,"edit-"+key,t,s,changed)
        assert film.emit(mutated,mutated.nodes["film"],entry_point="CSMain",portable_scene=True)!=expected
    # A structurally valid quartic donor is a different source demand, even
    # though its NFS1 scene bytes and all descriptors are otherwise identical.
    old_binding=cues[1].features[0].binding_digest
    child(tmp_path,"v2",t,s,enable(p))
    legacy_cues=tuple(authored_cues(composition.read(compiler.load_graph(master))))
    assert legacy_cues[1].features[0].binding_digest!=old_binding
    changed=list(shaders)
    r=v3[0];old=changed[r.slot-1]
    changed[r.slot-1]=replace(old,hlsl=old.hlsl.replace(surface.ROUNDED_RECT_MARKER,surface.POSTLIGHT_MARKER))
    with pytest.raises(ValueError,match="wrong feature markers"):
        resolve(frame,changed,cues,known_markers=known)


def test_v3_keeps_observed_legacy_source_hlsl_scene_and_report_bytes():
    # Captured with the unmodified pre-v3 author head 5e4d9787. These protect
    # actual old compiler products, rather than a second copy of new logic.
    manifest=json.loads((ROOT/"fixtures/nw13/rounded-rect/legacy-identity.json").read_text())
    for rel,expected in manifest.items():
        source=ROOT/rel
        doc=compiler.load_graph(source);root=doc.nodes["film"]
        (_,recipes,bounds,scene,opts,_),_,report=film.admit_film(doc,root,portable_scene=True)
        assert sha256(source.read_bytes()).hexdigest()==expected["source"]
        assert sha256(json.dumps(report,sort_keys=True,separators=(",",":")).encode()).hexdigest()==expected["report"]
        assert sha256(film.packed_scene(scene,recipes,bounds,opts["rendering"]["epsilon"],portable_scene=True)).hexdigest()==expected["scene"]
        for entry,digest in expected["hlsl"].items():
            assert sha256(film.emit(doc,root,entry_point=entry,portable_scene=True).encode()).hexdigest()==digest


def test_v3_actual_north_wall_is_exact_r10_child_except_selected_recipe(tmp_path):
    rel="samples/nw45-stairwell/end-gallery.nwgraph"
    historical=subprocess.check_output(
        ["git","show",f"f34a48da10bf7c118a6ff5a118e65a49961279cf:{rel}"],cwd=ROOT)
    assert sha256(historical).hexdigest()=="c9903a77c8a3fd202ab125d5ec7a15e90c2fc773e35cfb3ba5036b8c6dcb05d5"
    path=tmp_path/"r11.nwgraph"
    path.write_bytes(historical)
    source=compiler.load_graph(path)
    scene,production=(json.loads(source.nodes["film"].params[k][0]) for k in ("scene","production"))
    assert len(scene["objects"])==200 and len(scene["lights"])==6
    assert production["rendering"]["width"]==1920 and production["rendering"]["height"]==1080
    assert production["solid_surface"]["version"]==3
    bindings=production["solid_surface"]["materials"]
    selected=bindings["brick_terminal_north"]
    assert selected["bump"]["height"]==0
    assert selected["color"]["low"]==selected["color"]["high"]==[.3,.1865,.1255]
    assert selected["postlight"]["ground"]==[.25]*3
    assert {k:selected["postlight"]["course"][k] for k in SHAPE}==SHAPE
    assert [o["id"] for o in scene["objects"] if o["material"]=="brick_terminal_north"]==["north_terminal_masonry"]
    assert len([o for o in scene["objects"] if o["material"]=="brick"])==7
    previous=copy.deepcopy(production)
    previous["solid_surface"]["version"]=2
    postlight=previous["solid_surface"]["materials"]["brick_terminal_north"]["postlight"]
    postlight["ground"]=[1.,1.,1.]
    for key in SHAPE:
        postlight["course"].pop(key)
    postlight["course"]["stagger"]=True
    old=child(tmp_path,"r10",path.read_text(),scene,previous)
    assert sha256((tmp_path/"r10.nwgraph").read_bytes()).hexdigest()=="a0b5652fae8e28f19311bdf10e8cef44ed950b5ac1fb48757480f336db90a43f"
    assert packed(old)==packed(source)
    report=admit(source)[2]
    assert report["solid_surface_rounded_rect_work_per_hit"]==212
    values={row["consumer"]:row for row in report["solid_surface_rounded_rect_bounds"]}
    assert values["Common"]["factor_upper"][0]==pytest.approx(.02168166712055986)
    assert values["CPU"]["factor_upper"][0]==pytest.approx(.015107442651878557)
