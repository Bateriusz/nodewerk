"""Neutral finite exterior, packed orientation and ordinary consumer contracts."""
from copy import deepcopy
from dataclasses import replace
from hashlib import sha256
import json
from pathlib import Path
import sys
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT/"tools"),str(ROOT/"tools/ci")]
import film_finite_patches as patches
import film_patch_runtime as fp
import film_patch_orientation as orientation
import nw03_compiler as compiler
import nw08_editor as editor
import nw08_studio as studio
import nw13_film as film
from finite_patch_cases import document,edit,cube_faces,skew_face,source_control,material_effects_document


def admit(doc):
    return film.admit_film(doc,doc.nodes["film"])


def prototype(faces):
    return patches.Prototype("neutral",tuple(patches.face(f,(-4,)*3,(4,)*3) for f in faces),(-4,)*3,(4,)*3)


def test_finite_support_gram_edges_endpoints_ties_and_two_stage_rounding():
    surface = prototype([skew_face()])
    assert surface.faces[0].dual_u != (.5,0,0)
    assert fp.intersect(surface,(1.375,.9,2),(0,0,-1),0,3,1)
    assert fp.intersect(surface,(-1,-1,2),(0,0,-1),2,3,1).distance == 2
    assert fp.intersect(surface,(-1,-1,2),(0,0,-1),0,2,1) is None
    assert fp.intersect(surface,(-1.01,-1,2),(0,0,-1),0,3,1) is None
    assert fp.intersect(surface,(0,0,2),(1,0,0),0,3,1) is None
    assert fp.intersect(surface,(0,0,2),(0,0,-2**-120),0,3,1) is None
    triangle = skew_face();triangle.pop("corner2");triangle["corners"]=3
    assert fp.intersect(prototype([triangle]),(1.375,.9,2),(0,0,-1),0,3,1) is None
    tie = prototype([skew_face(),dict(skew_face(),sides="both")])
    assert fp.intersect(tie,(0,0,2),(0,0,-1),0,3,1).face == 0
    # Independent boundary: binary64 3*stored(1/3)>1, but the specified
    # binary32 projection stores exactly1 before the next edge subtraction.
    thirds = dict(origin=[0,0,0],u=[3,0,0],v=[0,1,0],corners=4,corner2=[1,1],sides="front")
    face = prototype([thirds])
    assert 3*face.faces[0].dual_u[0] > 1
    assert fp.dot((3,0,0),face.faces[0].dual_u) == 1
    assert fp.intersect(face,(3,.5,2),(0,0,-1),0,3,1).distance == 2


def test_finite_closed_exterior_inside_origin_casters_and_mirrored_winding():
    box = prototype(cube_faces())
    assert fp.intersect(box,(0,0,3),(0,0,-1),0,5,1).distance == 2
    assert fp.intersect(box,(0,0,0),(0,0,1),0,5,1) is None
    assert fp.intersect(box,(0,0,0),(0,0,1),0,5,1,occlusion=True).distance == 1
    plane = prototype([skew_face()])
    assert fp.intersect(plane,(0,0,2),(0,0,-1),0,3,-1) is None
    back = fp.intersect(plane,(0,0,-2),(0,0,1),0,3,-1)
    assert back is not None and back.normal[2] < 0
    assert fp.intersect(plane,(0,0,2),(0,0,-1),0,3,-1,occlusion=True).normal[2] > 0
    both = prototype([dict(skew_face(),sides="both")])
    assert fp.intersect(both,(0,0,2),(0,0,-1),0,3,-1).normal[2] > 0
    # These are finite boundaries, so there is no internal touching-cell plane.
    assert fp.intersect(box,(0,0,0),(1,0,0),0,5,1,occlusion=True).distance == 1
    matrices = (
        (((1,0,0,0),(0,1,0,0),(0,0,1,0)),1),
        (((-1,0,0,0),(0,1,0,0),(0,0,1,0)),-1),
        (((-1,0,0,0),(0,-1,0,0),(0,0,1,0)),1),
        (((-2,.5,0,0),(0,3,.25,0),(0,0,4,0)),-1))
    for matrix,sign in matrices:
        assert orientation.determinant_sign(matrix)==sign
    # Positive scaling before length avoids squaring a finite tiny normal
    # into FTZ, and leaves the inverse-transpose direction unchanged.
    assert fp.normal(((2**-64,0,0,0),(0,1,0,0),(0,0,1,0)),(.25,0,0))==(1,0,0)
    assert fp.normal(((2**64,0,0,0),(0,1,0,0),(0,0,1,0)),(.25,0,0))==(1,0,0)
    doc = document()
    edit(doc,"production",lambda p:p.update(point_shadow_casters=dict(version=2,exclude=["selected"],lights=["lamp"])))
    oracle = film.FrameOracle(doc,doc.nodes["film"])
    assert oracle.renderer.trace((0,0,3),(0,0,-1)).object_id=="selected"
    assert oracle.renderer.trace((0,0,0),(0,0,1),point_occlusion=True) is None
    edit(doc,"production",lambda p:p["point_shadow_casters"].update(exclude=[]))
    oracle = film.FrameOracle(doc,doc.nodes["film"])
    assert oracle.renderer.trace((0,0,0),(0,0,1),point_occlusion=True).distance==1


@pytest.mark.parametrize("material,effects",[(True,False),(False,True),(True,True)])
def test_finite_material_effects_require_explicit_shadow_policy_and_use_actual_shadow_path(material,effects):
    doc=material_effects_document(material=material,effects=effects,policy=False)
    with pytest.raises(ValueError,match="require explicit point_shadow_casters"):
        admit(doc)
    edit(doc,"production",lambda p:p.update(point_shadow_casters=dict(version=2,exclude=[],lights=["lamp"])))
    renderer=film.FrameOracle(doc,doc.nodes["film"]).renderer
    # From the back side a primary ray misses, but the actual point-shadow
    # call tests both sides. Ignoring the ordinary owner ignores every face.
    assert renderer.trace((0,0,-1),(0,0,1)) is None
    assert renderer._shadowed((0,0,-1),(0,0,1),"peer")
    assert not renderer._shadowed((0,0,-1),(0,0,1),"selected")
    source=film.emit(doc,doc.nodes["film"],entry_point="CSMain")
    assert patches.MARKER in source and "NW_POINT_SHADOW_CASTERS_V2" in source
    assert "stateBase,true,occluder" in source
    edit(doc,"production",lambda p:p["point_shadow_casters"].update(exclude=["selected"]))
    renderer=film.FrameOracle(doc,doc.nodes["film"]).renderer
    assert not renderer._shadowed((0,0,-1),(0,0,1),"peer")
    assert renderer.trace((0,0,1),(0,0,-1)).object_id=="selected"
    edit(doc,"production",lambda p:(p.pop("point_shadow_casters"),p["rendering"].update(shadows=False)))
    renderer=film.FrameOracle(doc,doc.nodes["film"]).renderer
    assert not renderer._shadowed((0,0,-1),(0,0,1),"peer")
    assert renderer.trace((0,0,1),(0,0,-1)).object_id=="selected"


def test_finite_stationary_color_bump_v3_peer_postlight_and_nearest_hit():
    import film_solid_surface as surface
    doc=material_effects_document(postlight=True)
    oracle=film.FrameOracle(doc,doc.nodes["film"])
    hit=oracle.renderer.trace((0,0,2),(0,0,-1))
    assert hit.object_id=="selected" and hit.normal==(0,0,1)
    inverse=oracle.scene.film_portable_transforms[hit.object_id]
    field=oracle.scene.film_solid_surfaces[hit.material]
    base,normal=surface.response(field,inverse,surface.material_point(inverse,hit.position),hit.normal,(.2,.3,.4))
    assert base!=(.2,.3,.4) and normal!=hit.normal
    plain=deepcopy(doc);edit(plain,"production",lambda p:p.pop("solid_surface"))
    assert film.FrameOracle(plain,plain.nodes["film"]).renderer.trace((0,0,2),(0,0,-1))==hit
    source=film.emit(doc,doc.nodes["film"],entry_point="CSMain")
    assert patches.MARKER in source and "solidSurface(hit,stateBase,m.base,shadingNormal);" in source
    assert "postlightFactor" in source and "hit.finitePatch!=0u" in source
    for z,expected in ((1,"peer"),(-1,"selected")):
        moved=deepcopy(doc)
        edit(moved,"scene",lambda s:s["objects"][1]["transform"].update(position=[0,0,z]))
        winner=film.FrameOracle(moved,moved.nodes["film"]).renderer.trace((0,0,2),(0,0,-1))
        assert winner.object_id==expected
    wrong=deepcopy(doc)
    edit(wrong,"production",lambda p:p["solid_surface"]["materials"]["solid"].update(
        postlight=deepcopy(p["solid_surface"]["materials"]["receiver"]["postlight"])))
    with pytest.raises(ValueError,match="selected finite objects cannot use postlight"):
        admit(wrong)
    tracked=deepcopy(doc)
    edit(tracked,"scene",lambda s:s["objects"][0].update(tracks=[dict(channel="transform.position",value_type="vec3",
        keys=[dict(tick=0,value=[0,0,0]),dict(tick=2400,value=[.25,0,0])])]))
    with pytest.raises(ValueError,match="world-static"):
        admit(tracked)


@pytest.mark.parametrize("material,postlight",[(False,False),(True,False),(True,True)])
def test_finite_effects_reuse_one_complete_conditional_radiance_proof(monkeypatch,material,postlight):
    import film_solid_postlight_proof as proof
    calls=[];consumers=[]
    certify=proof.certify;effects=proof.prove_effects
    def receive(*args,**kwargs):
        calls.append(args[0])
        return certify(*args,**kwargs)
    def complete(consumer,*args,**kwargs):
        consumers.append(consumer)
        return effects(consumer,*args,**kwargs)
    monkeypatch.setattr(proof,"certify",receive)
    monkeypatch.setattr(proof,"prove_effects",complete)
    admit(material_effects_document(material=material,postlight=postlight))
    assert len(calls)==1 and consumers==["Common","CPU"]


def test_finite_effects_keep_static_receiver_and_overflow_proof_boundaries():
    doc=material_effects_document(material=False)
    hot=deepcopy(doc)
    edit(hot,"scene",lambda s:s["materials"][0].update(emission=[1e20]*3))
    with pytest.raises(ValueError,match="finite_patches effects:.*bloom"):
        admit(hot)
    animated=deepcopy(doc)
    edit(animated,"scene",lambda s:s["objects"][0].update(tracks=[dict(channel="transform.position",value_type="vec3",
        keys=[dict(tick=0,value=[0,0,0]),dict(tick=2400,value=[.25,0,0])])]))
    with pytest.raises(ValueError,match="finite_patches effects:.*animated stock receiver"):
        admit(animated)
    unsupported=deepcopy(doc)
    edit(unsupported,"production",lambda p:p["effects"].update(unknown={}))
    with pytest.raises(ValueError):
        admit(unsupported)


def test_finite_legacy_no_policy_empty_effects_preserve_source_and_shadow_behavior(monkeypatch):
    import film_solid_postlight_proof as proof
    def unused(*args,**kwargs):
        raise AssertionError("legacy finite-only route must not select the radiance proof")
    monkeypatch.setattr(proof,"certify",unused)
    doc=document(closed=False)
    renderer=film.FrameOracle(doc,doc.nodes["film"]).renderer
    assert renderer.scene.film_point_shadow_casters is None
    assert not renderer._shadowed((0,0,-1),(0,0,1),"peer")
    original=film.emit(doc,doc.nodes["film"],entry_point="CSMain")
    edit(doc,"production",lambda p:p.update(effects={}))
    assert film.emit(doc,doc.nodes["film"],entry_point="CSMain")==original


def test_finite_packed_reflected_parent_positive_animation_and_refused_scale():
    doc = document(closed=False,peer=True)
    def hierarchy(s):
        parent=s["objects"][1];parent["transform"]={"scale":[-1,1,1]}
        child=s["objects"][0];child["parent"]="peer";child["transform"]={"position":[2,0,0]}
        child["tracks"]=[dict(channel="transform.rotation",value_type="vec3",keys=[
            dict(tick=0,value=[0,0,0]),dict(tick=2400,value=[0,30,0])]),
            dict(channel="transform.scale",value_type="vec3",keys=[
                dict(tick=0,value=[1,1,1]),dict(tick=2400,value=[.5,.75,1.25])])]
    edit(doc,"scene",hierarchy)
    (_,recipes,bounds,scene,settings,_),_,_=admit(doc)
    assert scene.film_finite_patches.parity == (-1,-1)
    assert scene.film_finite_patches.certificate["packed_objects"] == 2
    assert film.scene_table.validate(film.packed_scene(scene,recipes,bounds,settings["rendering"]["epsilon"]))
    for value in ([-1,1,1],[-1,-1,1]):
        wrong=deepcopy(doc)
        edit(wrong,"scene",lambda s:s["objects"][0]["tracks"][1]["keys"][1].update(value=value,interpolation="step"))
        with pytest.raises(ValueError,match="scale"):
            admit(wrong)
    # The reflected cached parent is used even though the child owns positive
    # animated scale; multiplying only the child signs would give+1.
    plain=deepcopy(doc)
    edit(plain,"scene",lambda s:s["objects"][1]["transform"].update(scale=[-1,-1,1]))
    assert admit(plain)[0][3].film_finite_patches.parity == (1,1)


def test_finite_closed_json_costs_disjoint_convex_and_omission_identity():
    original=document(peer=True)
    mutations=(
        lambda p:p[patches.KEY].update(version=True),
        lambda p:p[patches.KEY].update(extra=1),
        lambda p:p[patches.KEY].update(prototypes=[]),
        lambda p:p[patches.KEY]["prototypes"].append(deepcopy(p[patches.KEY]["prototypes"][0])),
        lambda p:p[patches.KEY]["prototypes"][0].update(geometry="missing"),
        lambda p:p[patches.KEY]["prototypes"][0]["faces"][0].update(corners=True),
        lambda p:p[patches.KEY]["prototypes"][0]["faces"][0].update(corners=3),
        lambda p:p[patches.KEY]["prototypes"][0]["faces"][0].update(sides="back"),
        lambda p:p[patches.KEY]["prototypes"][0]["faces"][0].update(u=[0,0,0]),
        lambda p:p[patches.KEY]["prototypes"][0]["faces"][0].update(corner2=[.5,.5]),
        lambda p:p[patches.KEY]["prototypes"][0]["faces"][0].update(origin=[512,0,0]),
        lambda p:p[patches.KEY]["prototypes"][0]["faces"][0].update(u=[True,0,0]),
        lambda p:p.update(convex_fields=dict(version=1,roots=["envelope"])),
        lambda p:p["rendering"].update(reflection_bounces=1),
        lambda p:p["geometry_budget"].update(max_memory_bytes=1024),
    )
    for change in mutations:
        bad=deepcopy(original);edit(bad,"production",change)
        with pytest.raises(ValueError):
            admit(bad)
    token=original.nodes["film"].params["production"][0]
    for raw in (token.replace('"finite_patches":','"finite_patches":{},"finite_patches":'),
                token.replace('"origin":[1,-1,-1]','"origin":[1e-400,-1,-1]')):
        assert raw!=token
        with pytest.raises(ValueError):film.parse_production(raw)
    edit(original,"production",lambda p:p.update(convex_fields=dict(version=1,roots=["peer"])))
    (_,recipes,bounds,scene,settings,_),dispatch,report=admit(original)
    assert scene.film_convex_fields and report["finite_patch_faces"]==6
    assert report["finite_patch_candidate_tests"]==6
    at_limit=deepcopy(original)
    edit(at_limit,"production",lambda p:p["rendering"].update(resource_budget={"max_pixel_iterations":report["work_units"]}))
    assert admit(at_limit)[2]["work_units"]==report["work_units"]
    edit(at_limit,"production",lambda p:p["rendering"]["resource_budget"].update(max_pixel_iterations=report["work_units"]-1))
    with pytest.raises(ValueError,match="worst pixel traversal"):
        admit(at_limit)
    small=deepcopy(original)
    edit(small,"production",lambda p:p.pop("convex_fields"))
    edit(small,"production",lambda p:p["geometry_budget"].update(max_memory_bytes=scene.film_finite_patches.construction_bytes-1))
    with pytest.raises(ValueError,match="prospective patch construction"):
        admit(small)
    base=film.emit(original,original.nodes["film"],entry_point="CSMain",point_shadow_primary=False)
    primary=film.specialize_common_role(base,scene,"CSMain",dispatch.extent)
    assert primary.count(patches.MARKER)==1 and "traceFinitePatchObject" in primary
    assert "convexFieldSelected" in primary
    for role in ("FilmPrepare","FilmRefit"):
        assert film.specialize_common_role(base,scene,role,dispatch.extent)==base
    wire=film.packed_scene(scene,recipes,bounds,settings["rendering"]["epsilon"])
    edit(original,"production",lambda p:p.pop(patches.KEY))
    (_,recipes,bounds,plain,settings,_),_,_=admit(original)
    assert film.packed_scene(plain,recipes,bounds,settings["rendering"]["epsilon"])==wire
    assert film.emit(original,original.nodes["film"],entry_point="CSMain")==base
    assert film.specialize_common_role(base,plain,"CSMain",dispatch.extent)==base
    # The old static receiver has separate object tags and keeps its own UV.
    receiver=document(peer=True)
    edit(receiver,"production",lambda p:p.update(
        point_shadow_casters=dict(version=2,exclude=["peer"],lights=["lamp"]),
        finite_receivers=dict(version=1,objects=[dict(object="peer",axis="z",front=1,uv_min=[0,0],uv_max=[1,1])])))
    receiver_scene=admit(receiver)[0][3]
    source=film.emit(receiver,receiver.nodes["film"],entry_point="CSMain")
    assert "hit.finiteReceiver=1u;hit.finitePatch=0u;" in source
    assert "hit.finitePatch=1u;hit.finiteReceiver=0u;" in source
    edit(receiver,"production",lambda p:p[patches.KEY]["prototypes"][0].update(geometry="peer"))
    with pytest.raises(ValueError,match="disjoint ordinary box"):
        admit(receiver)


def test_finite_combined_roles_ownership_source_demand_and_studio(tmp_path):
    import point_shadow_shader_verify as replay
    import film_role_demand as demand
    doc,scene,roles,blob,report=source_control()
    assert film.scene_table.validate(blob) and scene.film_quad_fracture and scene.film_ordered_ribbons
    assert roles["CSMain"].count(patches.MARKER)==1
    assert "hit.finitePatch=0u;" in roles["CSMain"] and "hit.finitePatch!=0u" in roles["CSMain"]
    for role in ("FilmPrepare","FilmRefit"):
        assert patches.MARKER not in roles[role] and "finitePatchWords[" not in roles[role]
    text=compiler.emit_semantic_graph_text(doc)
    clip=SimpleNamespace(graph=text,target="neutral.nwgraph",sources={"neutral":sha256(text.encode()).hexdigest()},
                         start=0,end=2400,local_start=0)
    cue,=demand.authored_cues(SimpleNamespace(clips=[clip]))
    selected=[f for f in cue.features if f.name==patches.KEY]
    assert len(selected)==1 and selected[0].marker_entries==("CSMain",)
    assert patches.MARKER in demand.known_material_markers() and patches.MARKER in replay.SELECTED_MARKERS
    import nw20_whole_film as whole
    shaders=[SimpleNamespace(entry_point=entry,target="cs_6_0",thread_group=(8,8,1),hlsl=roles.get(entry,""))
             for entry in ("FilmPrepare","FilmRefit","CSMain","FilmCompose")]
    commands=[whole.ins("frame.select_cue",("u32",0),("u32",2400),("u32",0)),
              whole.ins("frame.set_descriptor_table",("u32",2),("string","cbv_srv_uav"),("resource_ref",16)),
              *(whole.ins("frame.dispatch",("u32",8),("u32",6),("u32",1),("shader_ref",slot)) for slot in range(1,5))]
    assert len(demand.resolve(commands,shaders,(cue,),known_markers=demand.known_material_markers()))==3
    for slot in (1,2):
        damaged=deepcopy(shaders)
        damaged[slot].hlsl=(damaged[slot].hlsl+"\n"+patches.MARKER if slot==1 else
                            damaged[slot].hlsl.replace(patches.MARKER,""))
        with pytest.raises(ValueError,match="feature markers"):
            demand.resolve(commands,damaged,(cue,),known_markers=demand.known_material_markers())
    path=tmp_path/"finite.nwgraph";path.write_text(text,encoding="utf-8")
    session=editor.GraphEditorSession.open(path)
    app=studio.StudioApplication(session=session,pipeline=SimpleNamespace(apply_edit=lambda value:value))
    before=session.semantic_digest;original=session.parameter("film","production")[0]
    invalid=json.loads(original);invalid[patches.KEY]["prototypes"][0]["faces"][0]["corner2"]=[.5,.5]
    with pytest.raises(editor.EditorError):app.set_parameter("film","production",[json.dumps(invalid)])
    assert session.semantic_digest==before and not session.undo_available
    valid=json.loads(original);valid[patches.KEY]["prototypes"][0]["faces"][0]["sides"]="both"
    assert app.set_parameter("film","production",[json.dumps(valid)]).valid
    saved=session.save(tmp_path/"finite-edited.nwgraph")
    assert editor.GraphEditorSession.open(saved).semantic_digest==session.semantic_digest
    assert session.undo().valid and session.semantic_digest==before


def test_finite_only_linked_primary_and_fail_closed_source_demand(tmp_path):
    import film_role_demand as demand
    import nw20_whole_film as whole

    doc = document(closed=False)
    edit(doc,"production",lambda p:p["rendering"].update(width=1920,height=1080))
    doc.settings.update(nw05_output_width="1920",nw05_output_height="1080")
    options=json.loads(doc.nodes["film"].params["production"][0])
    assert set(options)=={"geometry_budget","rendering",patches.KEY}
    text=compiler.emit_semantic_graph_text(doc)
    clip=SimpleNamespace(graph=text,target="finite-only.nwgraph",label="Finite only",
                         sources={"finite-only":sha256(text.encode()).hexdigest()},
                         start=0,end=2400,local_start=0)
    blob,_,shaders,frame=whole.scene_program(clip,0,16,1)
    assert film.scene_table.validate(blob)
    primary=next(shader for shader in shaders if shader.entry_point=="CSMain")
    assert primary.hlsl.count(patches.MARKER)==1
    assert "traceFinitePatchObject" in primary.hlsl and "hit.finitePatch=1u;" in primary.hlsl
    for shader in shaders:
        if shader.entry_point!="CSMain":
            assert patches.MARKER not in shader.hlsl and "finitePatchWords[" not in shader.hlsl
    for shader in shaders:
        (tmp_path/(shader.entry_point+".hlsl")).write_text(shader.hlsl,encoding="utf-8")
    cue,=demand.authored_cues(SimpleNamespace(clips=[clip]))
    assert tuple(feature.name for feature in cue.features)==(patches.KEY,)
    shaders=[*shaders,SimpleNamespace(entry_point="FilmCompose",target="cs_6_0",thread_group=(8,8,1),hlsl="")]
    frame=[*frame,whole.ins("frame.dispatch",("u32",240),("u32",135),("u32",1),("shader_ref",4))]
    assert len(demand.resolve(frame,shaders,(cue,),known_markers=demand.known_material_markers()))==3
    # Missing primary specialization and an orphan non-primary marker both
    # fail even though this graph selects no other Common feature.
    for slot in (0,1):
        damaged=list(shaders)
        source=(damaged[slot].hlsl.replace(patches.MARKER,"") if slot==0 else
                damaged[slot].hlsl+"\n"+patches.MARKER)
        damaged[slot]=replace(damaged[slot],hlsl=source)
        with pytest.raises(ValueError,match="feature markers"):
            demand.resolve(frame,damaged,(cue,),known_markers=demand.known_material_markers())


def test_finite_shared_scale_span_reuses_admission_and_respects_construction_budget():
    doc=document(closed=False)
    def instances(s):
        original=s["objects"][0]
        original["tracks"]=[dict(channel="transform.scale",value_type="vec3",keys=[
            dict(tick=i*300,value=[1+i/64,1,1]) for i in range(9)])]
        s["objects"]=[dict(deepcopy(original),id=f"part{i}") for i in range(4)]
    edit(doc,"scene",instances)
    (_,_,_,scene,_,_),_,report=admit(doc)
    objects=list(scene.objects.values())
    rows,keys,_=film.scene_table._object_records(objects,{o.id:i for i,o in enumerate(objects)},
        {o.material:0 for o in objects},{o.geometry:0 for o in objects},scene)
    assert len(keys)==9*film.scene_table.KEY.size
    reads=[]
    def object_at(i):
        reads.append(i)
        row=film.scene_table.OBJECT.unpack_from(rows,i*film.scene_table.OBJECT.size)
        assert row[16:18]==(0,9)
        return row
    # There is deliberately no key reader: ordinary positive-scale admission
    # and the completed packed affine certificate own this shared span.
    assert orientation.after_affine_certificate(len(objects),object_at)==(1,)*4
    assert reads==list(range(4))
    assert scene.film_finite_patches.certificate["orientation_key_visits"]==0
    work=report["finite_patch_construction_work"]
    edit(doc,"production",lambda p:p["geometry_budget"].update(max_evaluation_steps=work-1))
    with pytest.raises(ValueError,match="prospective patch construction"):
        admit(doc)
