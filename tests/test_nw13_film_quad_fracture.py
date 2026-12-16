"""Portable controls through the ordinary editable film route."""
from hashlib import sha256
import json
from pathlib import Path
import struct
import sys
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"tools"))
import film_quad_fracture as quad
import film_quad_runtime as runtime
import nw03_compiler as compiler
import nw08_editor as editor
import nw08_studio as studio
import nw13_film as film

FIXTURE = ROOT/"fixtures/nw13/quad-fracture/neutral.nwgraph"
STOCK = ROOT/"fixtures/release-samples/point-shadow/neutral-stock.nwgraph"


def admit(doc, *, portable=False):
    return film.admit_film(doc,doc.nodes["film"],portable_scene=portable)


def unpack(doc, *, portable=False):
    (_, recipes, bounds, scene, settings, _), _, report = admit(doc,portable=portable)
    blob = film.packed_scene(scene,recipes,bounds,settings["rendering"]["epsilon"],portable_scene=portable)
    return scene,blob,report


def edit(doc, change):
    node=doc.nodes["film"]
    raw=json.loads(node.params["production"][0])
    change(raw)
    node.params["production"]=[json.dumps(raw,sort_keys=True,separators=(",",":"))]


def word(data, offset, value):
    out=bytearray(data)
    struct.pack_into("<I",out,offset,value)
    return bytes(out)


def test_lowers_mixed_roles_and_bounds_in_both_scene_modes():
    doc=compiler.load_graph(FIXTURE)
    direct,wire,report=unpack(doc)
    _,portable,_=unpack(doc,portable=True)
    assert film.scene_table.validate(wire)
    assert film.scene_table.validate(portable)
    assert set(direct.film_convex_fields)=={"convex"}
    assert tuple(direct.objects)==("wall","excluded","remaining","cells:0","cells:1")
    assert report["scene_table_bytes"]==len(wire)
    assert report["prepared_scene_bytes"]==film.scene_table.prepared_layout_from_blob(wire,False)[0]
    assert report["ray_bvh_tests"]==9
    for action in (0,100,1200,2399,2400):
        prepared=runtime.prepare(direct.film_quad_fracture,action)
        for (lo,hi),rank in zip(direct.film_quad_fracture.boxes.values(),prepared,strict=True):
            for vertex in rank.vertices:
                assert all(a<=p<=b for a,b,p in zip(lo,hi,vertex.position,strict=True))
    source=film.emit(doc,doc.nodes["film"],entry_point="CSMain")
    for role in ("CSMain","FilmPrepare","FilmRefit"):
        assert f"void {role}(" in source
    assert "#define FRACTURE_FIRST 3u" in source
    assert "fracturePrepare(base,rank,action,branch)" in source
    assert "if(hit.objectId>=FRACTURE_FIRST)return true;" in source


def test_prepared_clocks_shadow_ignored_identity_and_previous_stock_hit():
    doc=compiler.load_graph(FIXTURE)
    scene,_,_=unpack(doc)
    frames=runtime.prepare(scene.film_quad_fracture,0)
    assert all(r.elapsed==0 for r in frames)
    assert all(r.elapsed>0 for r in runtime.prepare(scene.film_quad_fracture,2400))
    oracle=film.FrameOracle(doc,doc.nodes["film"]).renderer
    rank=frames[0]
    a,b,c=(rank.vertices[i].position for i in runtime.TRIANGLES[0])
    p=tuple((a[i]+b[i]+c[i])/3 for i in range(3))
    normal=runtime.face(a,b,c)
    origin=tuple(p[i]+.05*normal[i] for i in range(3))
    direction=tuple(-x for x in normal)
    hit=runtime.intersect(rank,origin,direction,0.,.1)
    assert hit is not None and hit.ordinal==0
    assert runtime.intersect(rank,origin,direction,0.,hit.distance) is None
    mixed=oracle.trace(origin,direction,max_distance=.1)
    assert mixed and mixed.object_id=="cells:0" and mixed.quad_ordinal==0
    assert oracle.trace(origin,direction,max_distance=.1,point_occlusion=True).object_id=="cells:0"
    assert oracle.trace(origin,direction,max_distance=.1,ignore="cells:0",point_occlusion=True) is None
    prior=oracle.trace((0,-.8,4),(0,0,-1))
    assert prior and prior.object_id=="wall" and prior.quad_ordinal is None


def test_exact_budget_and_wire_ownership_rejection():
    doc=compiler.load_graph(FIXTURE)
    scene,wire,report=unpack(doc)
    exact=report["work_units"]
    for budget in (exact,exact-1):
        edit(doc,lambda p:p["rendering"].update(resource_budget={"max_pixel_iterations":budget}))
        if budget==exact:
            assert admit(doc)[2]["work_units"]==exact
        else:
            with pytest.raises(ValueError,match="worst pixel traversal"):
                admit(doc)
    header=film.scene_table.HEADER.unpack_from(wire)
    tail=header[28]+4*header[29]
    rank=tail+quad.HEADER.size+quad.GROUP.size+quad.PLACEMENT.size
    for offset,value in ((4,1),(tail+4,2),(tail+8,2),(tail+12,1),(tail+24,0),
                         (rank+4,1),(rank+32,1),(len(wire)-4,1)):
        assert not film.scene_table.validate(word(wire,offset,value))
    assert not film.scene_table.validate(wire[:-4])
    assert not film.scene_table.validate(wire+bytes(4))
    with pytest.raises(ValueError,match="one ordinary refit state"):
        film.scene_table.prepared_layout_from_blob(wire,True)


def test_studio_budget_preflight_and_old_route(tmp_path):
    stock=compiler.load_graph(STOCK)
    digest=sha256(film.emit(stock,stock.nodes["film"],entry_point="CSMain").encode()).hexdigest()
    assert digest=="b7d0b0ed5b590dabd4c5bf1dde721cf5504cbe0a5192476ccaa10cb30928bcd4"
    assert sha256(unpack(stock)[1]).hexdigest()=="ec2ae4d40e52158b6f86586926041622f341b26cf4680fb8ac060a0f55e8beef"
    doc=compiler.load_graph(FIXTURE)
    session=editor.GraphEditorSession(doc)
    application=studio.StudioApplication(session=session,pipeline=SimpleNamespace(apply_edit=lambda value:value))
    before=session.semantic_digest
    exact=admit(doc)[2]["work_units"]
    with pytest.raises(editor.EditorError,match="worst pixel traversal"):
        application.set_film_budgets("film",{},{"max_pixel_iterations":exact-1})
    assert session.semantic_digest==before
    change=application.set_film_budgets("film",{},{"max_pixel_iterations":exact})
    assert change.valid and change.semantic_digest!=before
    reopened=compiler.load_graph(session.save(tmp_path/"roundtrip.nwgraph"))
    assert unpack(reopened)[1]==unpack(doc)[1]


def test_studio_recipe_edit_invalidates_prepared_source_and_rejects_bad_rank_domain(tmp_path):
    doc=compiler.load_graph(FIXTURE)
    session=editor.GraphEditorSession(doc)
    application=studio.StudioApplication(session=session,pipeline=SimpleNamespace(apply_edit=lambda value:value))
    raw=json.loads(doc.nodes["film"].params["production"][0])
    before=unpack(doc)[1]
    raw[quad.KEY]["groups"][0]["motion"]["seed"]+=1
    change=application.set_parameter("film","production",[json.dumps(raw)])
    assert change.valid and set(change.recomputed_nodes)=={"film","corridor_render","hotel_screen"}
    reopened=compiler.load_graph(session.save(tmp_path/"edited.nwgraph"))
    edited=unpack(reopened)[1]
    assert edited!=before and edited==unpack(session.document)[1]
    digest=session.semantic_digest
    raw[quad.KEY]["groups"][0]["placements"][0]["tessellation"][0]=0
    with pytest.raises(editor.EditorError,match="expected integer"):
        application.set_parameter("film","production",[json.dumps(raw)])
    assert session.semantic_digest==digest and unpack(session.document)[1]==edited


def test_ordered_box_caps_hard_seams_and_strip_visibility():
    doc=compiler.load_graph(FIXTURE)
    def use_box(settings):
        group=settings[quad.KEY]["groups"][0]
        group["placements"]=[dict(kind="box",tessellation=[1,1,1],sides=32,material="solid",
                                  before=[[1,1,1,0,0,0,0,0,1.3]],
                                  uv=[dict(mask=32,srt=[1,1,1,0,0,0,0,.5,0])])]
    edit(doc,use_box)
    scene,_,_=unpack(doc)
    rank,=runtime.prepare(scene.film_quad_fracture,0)
    # Determine probe rays from each facet's independent first triangle plane.
    # An offset smaller than the extrusion keeps the exit on the chosen side.
    for ordinal,ids in enumerate(runtime.TRIANGLES):
        p,q,r=(rank.vertices[i].position for i in ids)
        direction=runtime.face(p,q,r)
        centroid=tuple((a+b+c)/3 for a,b,c in zip(p,q,r,strict=True))
        origin=tuple(p+.005*d for p,d in zip(centroid,direction,strict=True))
        hit=runtime.intersect(rank,origin,tuple(-v for v in direction),0.,.01)
        assert hit is not None and hit.ordinal==ordinal
        assert hit.distance==pytest.approx(.005,abs=2e-6)
    for side in range(4):
        strip=rank.vertices[8+4*side:12+4*side]
        assert len({vertex.normal for vertex in strip})==1
    diagonal=tuple((a+b)*.5 for a,b in zip(rank.vertices[0].position,rank.vertices[2].position,strict=True))
    hit=runtime.intersect(rank,(diagonal[0],diagonal[1],diagonal[2]+.125),(0.,-0.,-1.),0.,.25)
    assert hit is not None and hit.ordinal==0 and hit.distance==.125


def fracture_leaf_offset(blob, object_id):
    header=film.scene_table.HEADER.unpack_from(blob)
    branches=film.scene_table.BRANCH
    return next(header[10]+i*branches.size for i in range(header[5])
                if branches.unpack_from(blob,header[10]+i*branches.size)[-1]==object_id)


def collapse_fracture_leaf(blob, first):
    out=bytearray(blob)
    offset=fracture_leaf_offset(blob,first)
    out[offset+16:offset+28]=blob[offset:offset+12]
    return bytes(out)


def test_stock_extent_uses_certified_immutable_fracture_fallback():
    import math
    from film_convex_runtime import _div, _sub, f32

    doc=compiler.load_graph(FIXTURE)
    root=doc.nodes["film"]
    raw=json.loads(root.params["scene"][0])
    raw["bounds"]["maximum"][0]=400000
    raw["objects"][1]["transform"]["position"][0]=300000
    root.params["scene"]=[json.dumps(raw)]
    scene,wire,_=unpack(doc,portable=True)
    source=film.emit(doc,root,entry_point="CSMain")
    assert "#define REFIT_COORD_LIMIT 0.0\n" in source
    assert "action=min(action,word(lastShot+4u));" in source
    recipe=scene.film_quad_fracture
    assert runtime.prepare(recipe,recipe.duration+100)==runtime.prepare(recipe,recipe.duration)
    rank=runtime.prepare(recipe,0)[0]
    slope=math.tan(math.radians(26))
    ray=((2*21.5/64-1)*slope*4/3,(1-2*18.5/48)*slope,-1.)
    length=math.sqrt(sum(v*v for v in ray))
    direction=tuple(f32(v/length) for v in ray)
    origin=(0.,0.,4.)
    begin,end=f32(.1/-direction[2]),20.
    hit=runtime.intersect(rank,origin,direction,begin,end)
    assert hit is not None and hit.ordinal==0 and hit.distance==pytest.approx(3.19193649,abs=1e-6)

    def swept_candidates(data):
        header=film.scene_table.HEADER.unpack_from(data)
        index=0
        while index<header[5]:
            row=film.scene_table.BRANCH.unpack_from(data,header[10]+32*index)
            lo,hi=begin,end
            for a,b,o,d in zip(row[:3],row[4:7],origin,direction,strict=True):
                x,y=_div(_sub(a,o),d),_div(_sub(b,o),d)
                lo,hi=max(lo,min(x,y)),min(hi,max(x,y))
            if lo>hi:
                index=row[3]
            else:
                if row[-1]!=quad.NONE:
                    yield row[-1]
                index+=1

    assert film.scene_table.validate(wire)
    assert recipe.first_object in set(swept_candidates(wire))
    collapsed=collapse_fracture_leaf(wire,recipe.first_object)
    assert recipe.first_object not in set(swept_candidates(collapsed))
    assert not film.scene_table.validate(collapsed)


def test_uv_composition_boundary_and_studio_rollback(tmp_path):
    doc=compiler.load_graph(FIXTURE)
    session=editor.GraphEditorSession(doc)
    application=studio.StudioApplication(session=session,pipeline=SimpleNamespace(apply_edit=lambda value:value))
    raw=json.loads(doc.nodes["film"].params["production"][0])
    placement=raw[quad.KEY]["groups"][0]["placements"][0]
    placement["uv"]=[[512,512,512,0,0,0,0,0,0],[128,128,128,0,0,0,0,0,0]]
    assert application.set_parameter("film","production",[json.dumps(raw)]).valid
    saved=compiler.load_graph(session.save(tmp_path/"uv-limit.nwgraph"))
    scene,wire,_=unpack(saved)
    assert max(map(abs,scene.film_quad_fracture.placements[0][48:120]))==quad.COEFFICIENT_LIMIT
    assert film.scene_table.validate(wire)
    digest=session.semantic_digest
    for scale in (129,512):
        placement["uv"][1][:3]=[scale]*3
        with pytest.raises(editor.EditorError,match="composed placement coefficient"):
            application.set_parameter("film","production",[json.dumps(raw)])
        edit(saved,lambda p:p.update({quad.KEY:raw[quad.KEY]}))
        with pytest.raises(ValueError,match="composed placement coefficient"):
            admit(saved)
    assert session.semantic_digest==digest and unpack(session.document)[1]==wire


def finite_document(*, fracture=True):
    doc=compiler.load_graph(FIXTURE if fracture else STOCK)
    root=doc.nodes["film"]
    scene=json.loads(root.params["scene"][0])
    scene["cameras"][0]["shots"][0]["projection"]["aspect"]=2
    scene["lights"].append(dict(scene["lights"][0],id="fill"))
    root.params["scene"]=[json.dumps(scene)]
    def configure(production):
        production.pop("convex_fields",None)
        production["finite_receivers"]={"version":1,"objects":[
            {"object":"wall","axis":"z","front":1,"uv_min":[3,0],"uv_max":[99,96]}]}
        production["point_shadow_casters"]={"version":2,"exclude":["wall"],"lights":["lamp"]}
        production["camera_optics"]={"version":1,"mode":"reverse_sine_squared","content_aspect":[2,1],
            "phase":[0,.9,2400],"amplitude":[0,0,.125],"frequency":[0,0,5]}
    edit(doc,configure)
    return doc


def test_finite_receiver_exclusive_segment_uv_and_stock_envelope_controls():
    from film_finite_receivers import intersect

    doc=finite_document()
    root=doc.nodes["film"]
    renderer=film.FrameOracle(doc,root).renderer
    hit=renderer.trace((1.1,0,1),(0,0,-1),max_distance=1.01)
    assert hit.object_id=="wall" and hit.material=="receiver" and hit.distance==1
    assert hit.normal==(0,0,1) and hit.uv==pytest.approx((77.4,48))
    assert renderer.trace((1.1,0,1),(0,0,-1),max_distance=1) is None
    assert renderer.trace((1.1,0,-1),(0,0,1),max_distance=1.01) is None
    assert renderer.trace((2.1,0,.1),(-1,0,0),max_distance=.2) is None
    assert renderer.trace((2.01,0,1),(0,0,-1),max_distance=1.01) is None
    assert renderer.trace((1.1,0,1),(0,0,-1),max_distance=1.01,point_occlusion=True) is None
    row=renderer.scene.film_finite_receivers["wall"]
    assert intersect(row,(.55,0,1),(0,0,-1),1.,1.01)[0]==1
    assert intersect(row,(.55,0,1),(0,0,-1),1.001,1.01) is None

    for portable in (False,True):
        scene,blob,report=unpack(doc,portable=portable)
        assert film.scene_table.validate(blob) and report["peak_shadow_lights"]==1
        source=film.emit(doc,root,entry_point="CSMain",portable_scene=portable)
        assert source.index("if(refitEligible){") < source.index("pointShadowCaster(leaf)") < source.index("if(leaf>=FRACTURE_FIRST)")
        assert "else branch=readBranch(first+32*node);" in source
        assert "if(hit.finiteReceiver!=0u)return true;" in source
    edit(doc,lambda p:p["rendering"].update(resource_budget={"max_pixel_iterations":report["work_units"]}))
    assert admit(doc)[2]["work_units"]==report["work_units"]
    edit(doc,lambda p:p["rendering"]["resource_budget"].update(max_pixel_iterations=report["work_units"]-1))
    with pytest.raises(ValueError,match="point-shadow caster selection"):
        admit(doc)


def test_version_two_shadow_light_and_rank_ownership_are_independent():
    doc=finite_document()
    root=doc.nodes["film"]
    first=film.FrameOracle(doc,root).renderer
    rank=runtime.prepare(first.scene.film_quad_fracture,0)[0]
    a,b,c=(rank.vertices[i].position for i in runtime.TRIANGLES[0])
    normal=runtime.face(a,b,c)
    origin=tuple((a[i]+b[i]+c[i])/3+.05*normal[i] for i in range(3))
    direction=tuple(-x for x in normal)
    primary=first.trace(origin,direction,max_distance=.1)
    assert primary.object_id=="cells:0"
    assert first.trace(origin,direction,max_distance=.1,point_occlusion=True).object_id=="cells:0"
    assert first.trace(origin,direction,ignore="cells:0",max_distance=.1,point_occlusion=True) is None
    edit(doc,lambda p:p["point_shadow_casters"]["exclude"].append("cells:0"))
    excluded=film.FrameOracle(doc,root).renderer
    assert excluded.trace(origin,direction,max_distance=.1)==primary
    assert excluded.trace(origin,direction,max_distance=.1,point_occlusion=True) is None
    for key,value,reason in (("lights",["lamp","lamp"],"unique named"),
                             ("lights",[0],"unique named"),
                             ("lights",["receiver"],"does not exist"),
                             ("exclude",[],"must be excluded")):
        candidate=finite_document()
        edit(candidate,lambda p:p["point_shadow_casters"].update({key:value}))
        with pytest.raises(ValueError,match=reason):
            admit(candidate)

    neutral=finite_document(fracture=False)
    root=neutral.nodes["film"]
    def pixel(lamps):
        edit(neutral,lambda p:(p.pop("camera_optics",None),p.pop("finite_receivers",None),
                             p["point_shadow_casters"].update(lights=lamps)))
        return film.FrameOracle(neutral,root).sample(0,(34,17,35,18))[0]
    selected,all_shadow,no_shadow=pixel(["lamp"]),pixel(["lamp","fill"]),pixel([])
    assert all(a<c for a,c in zip(all_shadow[:3],no_shadow[:3],strict=True))
    assert selected[:3]==pytest.approx([(a+c)*.5 for a,c in zip(all_shadow[:3],no_shadow[:3],strict=True)])


def test_camera_optics_preserves_roll_black_aperture_and_role_ownership(tmp_path):
    from nw13_scene import camera_state

    doc=finite_document()
    root=doc.nodes["film"]
    (_,_,_,scene,_,_),dispatch,report=admit(doc)
    base,active=camera_state(scene,0),camera_state(scene,2300)
    assert active.position==base.position and active.forward==pytest.approx(base.forward)
    assert abs(active.up[0])>.001 and base.up==(0,1,0)
    assert report["camera_content_rectangle"]==(0,8,64,32)
    assert [scene.film_camera_optics.rectangle(*size) for size in ((1920,1080),(2560,1440),(3840,2160))]==[
        (0,60,1920,960),(0,80,2560,1280),(0,120,3840,1920)]
    image,depth,_=film.FrameOracle(doc,root).sample(2300,(0,0,2,2))
    assert image==[0,0,0,1]*4 and all(value==float("inf") for value in depth)
    source=film.emit(doc,root,entry_point="CSMain",point_shadow_primary=False)
    primary=film.specialize_common_role(source,scene,"CSMain",dispatch.extent)
    prepare=film.specialize_common_role(source,scene,"FilmPrepare",dispatch.extent)
    assert film.film_camera_optics.PRIMARY_MARKER in primary and film.film_camera_optics.PREPARE_MARKER not in primary
    assert film.film_camera_optics.PREPARE_MARKER in prepare and film.film_camera_optics.PRIMARY_MARKER not in prepare
    assert film.specialize_common_role(source,scene,"FilmRefit",dispatch.extent)==source
    editable=tmp_path/"camera-optics.nwgraph"
    editable.write_text(compiler.emit_semantic_graph_text(finite_document(fracture=False)),encoding="utf-8")
    session=editor.GraphEditorSession.open(editable)
    application=studio.StudioApplication(session=session,pipeline=SimpleNamespace(apply_edit=lambda value:value))
    prior=session.semantic_digest
    initial=session.parameter("film","scene")[0]
    for field in ("up","far","aspect"):
        malformed=json.loads(initial)
        shot=malformed["cameras"][0]["shots"][0]
        if field=="up":
            shot["up"]=[0,1e100,0]
        else:
            shot["projection"][field]=1e100
        raw=json.dumps(malformed)
        with pytest.raises(editor.EditorError,match="camera_optics: base camera controls exceed the finite binary32 domain"):
            application.set_parameter("film","scene",[raw])
        assert session.parameter("film","scene")[0]==initial
        assert session.semantic_digest==prior and not session.undo_available
        candidate=finite_document(fracture=False)
        candidate.nodes["film"].params["scene"]=[raw]
        with pytest.raises(ValueError,match="camera_optics: base camera controls exceed the finite binary32 domain"):
            admit(candidate)
    initial_production=session.parameter("film","production")[0]
    def reject_edit(change,reason):
        production=json.loads(initial_production)
        change(production)
        with pytest.raises(editor.EditorError,match=reason):
            application.set_parameter("film","production",[json.dumps(production)])
        assert session.parameter("film","production")[0]==initial_production
        assert session.semantic_digest==prior and not session.undo_available
    reject_edit(lambda p:p["camera_optics"].update(phase=[0,.9,2399]),"exact binary32 tick domain")
    reject_edit(lambda p:p["point_shadow_casters"].update(lights=["absent"]),"lights ID does not exist")
    reject_edit(lambda p:p["finite_receivers"]["objects"][0].update(uv_max=[3,0]),"collapsed binary32 UV0 interval")
    valid=json.loads(initial_production)
    valid["camera_optics"]["amplitude"]=[0,0,.0625]
    result=application.set_parameter("film","production",[json.dumps(valid)])
    assert result.valid and session.semantic_digest!=prior
    assert editor.GraphEditorSession.open(session.save(tmp_path/"camera-edited.nwgraph")).semantic_digest==session.semantic_digest
    assert session.undo().valid and session.semantic_digest==prior
    edit(doc,lambda p:p["camera_optics"].update(phase=[0,.9,2399]))
    with pytest.raises(ValueError,match="exact binary32 tick domain"):
        admit(doc)


@pytest.mark.parametrize("profile,side", [
    ({"kind":"bitmap_gradient","extent":512,"colors":[0,255],"distance":1},1),
    ({"kind":"towards","target":[0,0,-1],"distance":.125,"radius":.25},2),
])
def test_source_release_roundtrips_and_rejects_foreign_topology_or_rank(profile,side):
    doc=compiler.load_graph(FIXTURE)
    def use_source(raw):
        recipe=raw[quad.KEY]
        recipe["version"]=2
        group=recipe["groups"][0]
        del group["motion"]["delay"]
        group["motion"]["center"]=[0,0,1]
        group["motion"]["clock"]=[.25,.75,2400]
        group["motion"]["clock_stages"]=[[.75,.05]] if side==1 else [[1.5,0],[2,.25]]
        group["release"]=profile
        group["placements"]=[dict(kind="grid",tessellation=[2,1,2],sides=side,material="solid",
                                  uv_position=1,uv=[[1,1,1,0,0,0,0,0,0]])]
    edit(doc,use_source)

    for portable in (False,True):
        scene,wire,_=unpack(doc,portable=portable)
        assert film.scene_table.validate(wire)
        recipe=scene.film_quad_fracture
        assert len(recipe.releases)==len(recipe.ranks)==4
        assert [release[0] for release in recipe.releases]==[True]*4
        header=film.scene_table.HEADER.unpack_from(wire)
        tail=header[28]+4*header[29]
        group=tail+quad.HEADER.size
        placement=group+quad.GROUP.size
        ranks=placement+quad.PLACEMENT.size
        release=ranks+len(recipe.ranks)*quad.RANK.size
        for offset,value in ((tail+4,1),(group+92,3-side),(placement+40,3-side),
                             (placement+180,0x80000000),(placement+184,0x80000000),
                             (placement+188,0x80000000),
                             (ranks+16,0xffffffff),(release,2),(release+4,0x7fc00000)):
            assert not film.scene_table.validate(word(wire,offset,value))
        assert not film.scene_table.validate(wire[:-quad.RELEASE.size])
        start=runtime.prepare(recipe,0)
        start_time=.23750001192092896 if side==1 else 1.
        assert [rank.elapsed for rank in start]==[max(0.,runtime.add(start_time,offset))
                                                 for _,offset in recipe.releases]
        source=film.emit(doc,doc.nodes["film"],entry_point="CSMain")
        assert "fractureSourceSinCos" in source
        assert "max(0.0,time+asfloat(word(release+4u)))" in source


def test_source_black_release_preserves_the_grid_as_static_geometry():
    doc=compiler.load_graph(FIXTURE)
    def use_source(raw):
        raw[quad.KEY]["version"]=2
        group=raw[quad.KEY]["groups"][0]
        del group["motion"]["delay"]
        group["motion"]["clock"]=[0,1,2400]
        group["release"]=dict(kind="bitmap_gradient",extent=512,colors=[0,0],distance=1)
        for placement in group["placements"]:
            placement.pop("noise")
            placement.update(uv_position=1,uv=[[1,1,1,0,0,0,0,0,0]])
    edit(doc,use_source)
    scene,wire,_=unpack(doc)
    recipe=scene.film_quad_fracture
    assert recipe.releases==((False,0.),)*len(recipe.ranks)
    assert runtime.prepare(recipe,0)==runtime.prepare(recipe,recipe.duration)
    header=film.scene_table.HEADER.unpack_from(wire)
    tail=header[28]+4*header[29]
    release=tail+quad.HEADER.size+quad.GROUP.size+quad.PLACEMENT.size+len(recipe.ranks)*quad.RANK.size
    assert not film.scene_table.validate(word(wire,release+4,0x80000000))
    edit(doc,lambda raw:raw[quad.KEY]["groups"][0]["release"].update(colors=[255,255],distance=0))
    active,active_wire,_=unpack(doc)
    assert active.film_quad_fracture.releases==((True,0.),)*len(recipe.ranks)
    assert active_wire[release:release+8]==struct.pack("<II",1,0)
    assert film.scene_table.validate(active_wire)


def source_point_document():
    from film_source_point_lights import KEY

    doc=compiler.load_graph(STOCK)
    root=doc.nodes["film"]
    scene=json.loads(root.params["scene"][0])
    scene["materials"][0]["specular"]=0
    point=scene["lights"][0]
    point.update(position=[0,0,3],intensity=1,range=4)
    scene["lights"].append(dict(point,id="fill",position=[0,0,2]))
    root.params["scene"]=[json.dumps(scene)]
    edit(doc,lambda raw:raw.update({KEY:{"version":1,"viewport":[.25,.75,2400],"scene_scale":1.5,
        "ambient":[.125,.25,.5],"receivers":{"receiver":["lamp","fill"]},"movement":{
            "lamp":{"rate":[0,0,-1.25],"outer":[0,0,.5],"gain":[64,1.0099999904632568,.25,1]},
            "fill":{"rate":[0,0,-1.25],"outer":[0,0,.5],"gain":[64,.5,.5,1]},
        }}}))
    return doc


def test_source_point_lights_scoped_gain_spatial_transport_and_range_response(monkeypatch):
    import film_source_point_lights as source

    doc=source_point_document()
    root=doc.nodes["film"]
    edit(doc,lambda raw:raw.update(point_shadow_casters={"version":2,"exclude":["excluded"],"lights":["fill"]}))
    (_,_,_,scene,_,_),dispatch,report=admit(doc)
    profile=scene.film_source_point_lights
    time=profile.scene_time(240)
    positions=[]
    for (name,light),want,wrong in zip(scene.lights.items(),("fcc0be3f","21dedc3f"),("d8e2813f","b443463f"),strict=True):
        move=profile.movement[name]
        assert struct.pack("<f",move.intensity(1,time)).hex()==want
        assert struct.pack("<f",move.intensity(1,time/1.5)).hex()==wrong
        positions.append(move.position(light.position,time))
    assert report["source_point_light_prepare_work"]>0 and report["source_point_light_pixel_work"]>0
    for portable in (False,True):
        actual,table,_=unpack(doc,portable=portable)
        assert film.scene_table.validate(table)
        for (low,high),pos in zip(film.scene_table.influence_boxes(actual),positions,strict=True):
            assert all(a<c-4<c+4<b for a,b,c in zip(low,high,pos,strict=True))
    renderer=film.FrameOracle(doc,root).renderer
    renderer.presentation_tick=240
    ray=SimpleNamespace(material="receiver",normal=(0,0,1),position=(0,0,0),object_id="wall")
    seen=[]
    monkeypatch.setattr(renderer,"_shadowed",lambda point,at,owner: seen.append(at) or True)
    color=renderer._direct(ray,(0,0,-1))
    assert seen==[positions[1]]
    distance=positions[0][2]
    weight=profile.movement["lamp"].intensity(1,time)*(1-(distance/4)**2)
    assert color==pytest.approx([channel*(ambient+weight) for channel,ambient in zip(
        (.7,.6,.5),(.125,.25,.5),strict=True)])
    assert source.response(4,2,1,2,4,2)==source.response(4,2,1,2/32,4/32,2)==1
    assert source.response(.25,0,1,2,4,1)==source.response(.25,0,1,2/32,4/32,1)==.1875
    base=film.emit(doc,root,entry_point="CSMain",point_shadow_primary=False)
    primary=film.specialize_common_role(base,scene,"CSMain",dispatch.extent)
    prepare=film.specialize_common_role(base,scene,"FilmPrepare",dispatch.extent)
    assert source.PRIMARY_MARKER in primary and source.PREPARE_MARKER not in primary
    assert source.PREPARE_MARKER in prepare and source.PRIMARY_MARKER not in prepare
    assert "1-saturate(ratio*ratio)" in primary and "sourceTime=viewport*1.5" in prepare
    assert film.specialize_common_role(base,scene,"FilmRefit",dispatch.extent)==base
    edit(doc,lambda p:p["rendering"].update(resource_budget={"max_pixel_iterations":report["work_units"]}))
    assert admit(doc)[2]["work_units"]==report["work_units"]
    edit(doc,lambda p:p["rendering"]["resource_budget"].update(max_pixel_iterations=report["work_units"]-1))
    with pytest.raises(ValueError,match="pixel traversal|point-shadow"):
        admit(doc)


def test_source_point_lights_closed_edit_and_rollback_without_other_opt_in(tmp_path):
    from film_source_point_lights import KEY

    doc=source_point_document()
    editable=tmp_path/"source-point-lights.nwgraph"
    editable.write_text(compiler.emit_semantic_graph_text(doc),encoding="utf-8")
    session=editor.GraphEditorSession.open(editable)
    application=studio.StudioApplication(session=session,pipeline=SimpleNamespace(apply_edit=lambda value:value))
    prior=session.semantic_digest
    old=session.parameter("film","production")[0]
    for change,message in (
            (lambda x:x.update(version=True),"version 1"),
            (lambda x:x.update(viewport=[.25,.75,2399]),"exact normalized child tick domain"),
            (lambda x:x.update(receivers={"absent":["lamp"]}),"receiver material"),
            (lambda x:x.update(receivers={"receiver":["virtual"]}),"existing point owners"),
            (lambda x:x["movement"]["lamp"].update(gain=[64,0,1,0]),"nonnegative"),
            (lambda x:x["movement"]["lamp"].update(rate=[0,0,10**400]),"binary32 scalar")):
        values=json.loads(old)
        change(values[KEY])
        with pytest.raises(editor.EditorError,match=message):
            application.set_parameter("film","production",[json.dumps(values)])
        assert session.parameter("film","production")[0]==old
        assert session.semantic_digest==prior and not session.undo_available
    with pytest.raises(editor.EditorError,match="normal binary32 number or zero"):
        application.set_parameter("film","production",[old.replace('"scene_scale":1.5','"scene_scale":1e-400')])
    production=json.loads(old)
    production[KEY]["movement"]["lamp"]["outer"]=[0,0,.625]
    assert application.set_parameter("film","production",[json.dumps(production)]).valid
    saved=session.save(tmp_path/"source-point-lights-edited.nwgraph")
    assert editor.GraphEditorSession.open(saved).semantic_digest==session.semantic_digest
    assert session.undo().valid and session.semantic_digest==prior


def ribbon_controls():
    marker=[[1,0,0,0],[0,1,0,0],[0,0,1,0]]
    return {"version":1,"material":15936,"markers":[marker,marker],"lines":[
        {"owner":101+i,"enqueue":i,"markers":[0,1],"a":[-1,0,z],"b":[1,0,z],"length":1,"width":.25}
        for i,z in enumerate((0,.5))],"texture":{"flat":[64,64,64],"glows":[
            {"center":[.5,.5],"radius":[.25,.375],"plateau":[.5,.125],"color":[0,0,0],"alpha":0,"power":.5},
            {"center":[.5,.4],"radius":[.25,.125],"plateau":[.5,0],"color":[144,160,144],"alpha":0,"power":1.5},
        ]}}


def test_ordered_ribbon_wire_preparation_depth_and_single_shared_edge():
    import film_ordered_ribbons as ribbons
    import film_ribbon_wire as wire
    from nw13_scene import camera_state

    doc=compiler.load_graph(STOCK)
    def configure(raw):
        raw[ribbons.KEY]=ribbon_controls()
        raw["rendering"]["max_distance"]=32
    edit(doc,configure)
    root=doc.nodes["film"]
    (_,_,_,scene,_,_),dispatch,report=admit(doc)
    profile=scene.film_ordered_ribbons
    assert [line.owner for line in profile.lines]==[102,101]
    assert report["ordered_ribbon_candidate_triangles"]==124 and report["ordered_ribbon_centers"]==64
    extent=(65,49)
    rect=(0,0,*extent)
    camera=camera_state(scene,0)
    for opaque,want in ((3.25,191),(3.5,96),(float("inf"),48),(4,48)):
        image=[191/255]*3+[1.]
        depth=[opaque]
        got=ribbons.apply_crop(profile,image,depth,(32,24,33,25),extent,camera,rect)
        assert got==[want/255]*3+[1.] and depth==[opaque]
    for portable in (False,True):
        _,blob,_=unpack(doc,portable=portable)
        assert film.scene_table.validate(blob)
        assert film.scene_table.prepared_layout_from_blob(blob,False)[0]==report["prepared_scene_bytes"]
        with pytest.raises(ValueError,match="ordinary refit"):
            film.scene_table.prepared_layout_from_blob(blob,True)
        header=film.scene_table.HEADER.unpack_from(blob)
        at=header[28]+4*header[29]
        first,marker,line,texture,count=wire.layout(blob,at)
        assert header[1]==wire.SCENE_VERSION and first==marker and count==2
        for offset,value in ((at+8,2),(at+12,4),(line+wire.LINE.size,102),(line+4,32),(line+8,1),
                             (line+48,0x7fc00000),(texture+64*64*4,0xffffffff)):
            assert not film.scene_table.validate(word(blob,offset,value))
        assert not film.scene_table.validate(blob[:-1])
    base=film.emit(doc,root,entry_point="CSMain",point_shadow_primary=False)
    primary=film.specialize_common_role(base,scene,"CSMain",dispatch.extent)
    prepare=film.specialize_common_role(base,scene,"FilmPrepare",dispatch.extent)
    assert ribbons.PRIMARY_MARKER in primary and ribbons.PREPARE_MARKER in prepare
    assert "ribbonDepth(z,lens)>depth" in primary and "ribbonCamera=c" in prepare
    assert film.specialize_common_role(base,scene,"FilmRefit",dispatch.extent)==base
    edit(doc,lambda p:p["rendering"].update(resource_budget={"max_pixel_iterations":report["work_units"]}))
    assert admit(doc)[2]["work_units"]==report["work_units"]
    edit(doc,lambda p:p["rendering"]["resource_budget"].update(max_pixel_iterations=report["work_units"]-1))
    with pytest.raises(ValueError,match="pixel traversal"):
        admit(doc)


def test_ordered_ribbons_textured_overlap_and_studio_rollback(tmp_path):
    from dataclasses import replace
    import film_ordered_ribbons as ribbons
    from nw13_scene import camera_state

    doc=compiler.load_graph(STOCK)
    profile=ribbon_controls()
    profile["texture"]["flat"]=[224]*3
    profile["texture"]["glows"][0].update(center=[.5,.25],radius=[.25,.05],plateau=[.5,.08],color=[64]*3,alpha=1)
    for line,y in zip(profile["lines"],(.44,.56),strict=True):
        line["a"][1]=line["b"][1]=y
    edit(doc,lambda p:(p.update(ordered_ribbons=profile),p["rendering"].update(max_distance=32)))

    def image(extent,opaque):
        scene,_,_=unpack(doc)
        actual=scene.film_ordered_ribbons
        cam=replace(camera_state(scene,0),position=(0,.5,4),target=(0,.5,0))
        x,y=extent[0]//2,extent[1]//2
        result=ribbons.apply_crop(actual,[191/255]*3+[1.],[opaque],(x,y,x+1,y+1),extent,cam,(0,0,*extent))
        assert ribbons.texture_at(actual,(.25,.25),((0,0),(0,0)))==ribbons.texture_at(actual,(1.25,-.75),((0,0),(0,0)))
        return tuple(round(v*255) for v in result)

    assert image((1025,769),4)==(128,128,128,255)
    assert image((1025,769),3.5)==(255,255,255,255)
    # At this lower raster extent the same source site minifies the dark band.
    assert image((65,49),4)==(255,255,255,255)
    profile["lines"].reverse()
    for index,row in enumerate(profile["lines"]):
        row["enqueue"]=index
    edit(doc,lambda p:p.update(ordered_ribbons=profile))
    assert image((1025,769),4)==(169,169,169,255)

    editable=tmp_path/"ribbons.nwgraph"
    editable.write_text(compiler.emit_semantic_graph_text(doc),encoding="utf-8")
    session=editor.GraphEditorSession.open(editable)
    application=studio.StudioApplication(session=session,pipeline=SimpleNamespace(apply_edit=lambda value:value))
    prior=session.semantic_digest
    token=session.parameter("film","production")[0]
    for change,reason in (
            (lambda p:p["lines"][1].update(owner=p["lines"][0]["owner"]),"must be unique"),
            (lambda p:p["lines"][0].update(markers=[1,0]),"ordered marker references"),
            (lambda p:p["lines"][0].update(width=0),"binary32 number"),
            (lambda p:p["lines"][0].update(a=[0,99,2]),"scene domain"),
            (lambda p:p["texture"]["glows"].pop(),"two ordered circular GlowRect")):
        body=json.loads(token)
        change(body["ordered_ribbons"])
        with pytest.raises(editor.EditorError,match=reason):
            application.set_parameter("film","production",[json.dumps(body)])
        assert session.parameter("film","production")[0]==token
        assert session.semantic_digest==prior and not session.undo_available
    body=json.loads(token)
    body["ordered_ribbons"]["lines"][0]["width"]=.3125
    assert application.set_parameter("film","production",[json.dumps(body)]).valid
    assert editor.GraphEditorSession.open(session.save(tmp_path/"ribbons-edited.nwgraph")).semantic_digest==session.semantic_digest
    assert session.undo().valid and session.semantic_digest==prior


def test_layered_source_camera_uses_pose_aperture_and_closed_order():
    from film_camera_layered import basis
    from nw13_scene import camera_state

    doc=compiler.load_graph(FIXTURE)
    def optics(raw):
        raw["rendering"]["max_distance"]=32
        raw["camera_optics"]={
            "version":2,"mode":"layered_source","content_aspect":[4,3],"phase":[0,1,2400],
            "keys":[[0,[0,0,4],[0,.5,0]],[.5,[.25,0,4],[0,.5,.125]],[1,[0,.25,4],[0,.5,0]]],
            "layers":[{"mode":2,"amplitude":[.125,.125,0],"frequency":[5,7,0]},
                      {"mode":34,"amplitude":[.25,.125,.125],"frequency":[1.5,2.5,3.5]}],
        }
    edit(doc,optics)
    scene,packed,report=unpack(doc)
    assert film.scene_table.validate(packed)
    camera=scene.film_camera_optics
    assert camera.rectangle(64,48)==(0,0,64,48)
    assert report["camera_optics_prepare_work"]==camera.prepare_work>192
    start=camera_state(scene,0)
    moving=camera_state(scene,783)
    eye_track,basis_track=camera.pose(783)
    assert start.position==(0.,0.,4.) and eye_track==moving.position
    assert abs(sum(x*y for x,y in zip(moving.up,moving.forward,strict=True)))<.002
    assert basis_track!=basis((0.,3.141593,.487))
    assert moving.position!=start.position and moving.up!=start.up
    source=film.emit(doc,doc.nodes["film"],entry_point="CSMain")
    assert "NW_CAMERA_APERTURE_V1" in source
    from dataclasses import replace
    reordered=replace(camera,layers=tuple(reversed(camera.layers)))
    assert reordered.pose(783)!=camera.pose(783)
    edit(doc,lambda raw:raw["camera_optics"]["layers"].reverse())
    with pytest.raises(ValueError,match="closed ordered layer modes"):
        admit(doc)


def radial_document():
    """Ordinary editable scene. Two independent releases share one stock field."""
    doc = compiler.load_graph(STOCK)
    doc.nodes["panel"].operator_id = "nw.geom.sphere"
    doc.nodes["panel"].params = {"radius": ["1"]}
    node = doc.nodes["film"]
    scene = json.loads(node.params["scene"][0])
    scene.update(duration_ticks=8192, lights=[],
                 objects=[dict(id="carrier", geometry="panel", material="receiver")],
                 bounds=dict(minimum=[-512]*3, maximum=[512]*3))
    scene["cameras"][0]["shots"][0]["end_tick"] = 8192
    node.params["scene"] = [json.dumps(scene)]

    def group(name, sx, sz, tx, bias):
        return dict(id=name, motion=dict(seed=1, clock=[0, 1, 8192], clock_stages=[[2, bias]],
                                         center=[4, 0, 1.5], rates=[2]*3, random_speed=8,
                                         gravity=96, extrusion=.375, shrink=.125),
                    release=dict(kind="radial", distance=.125, power=.3),
                    placements=[dict(kind="grid", tessellation=[3, 1, 2], material="solid",
                                     before=[[sx, 1, sz, .5, 0, 0, 0, 1.375, 0]],
                                     uv=[[8, 8, 8, 0, 0, 0, 0, 0, 0]],
                                     outer=[[1, 1, 1, 0, 0, 0, tx, 0, 0]])])

    groups = [group("left", 6, 4, -8, .25), group("right", 5, 3, 8, -.875)]
    edit(doc, lambda p: p.update(quad_fracture=dict(version=3, groups=groups)))
    edit(doc, lambda p: p["rendering"].update(max_steps=64, shadows=False))
    return doc


def test_radial_grid_bind_clock_normals_and_primary():
    import math
    import film_quad_radial as radial
    import film_quad_radial_math as numeric

    f = runtime.f32
    radius, tau = f(math.sqrt(.5)), f(math.tau)
    for i, words in enumerate(radial.RING):
        angle = f(tau/8 + f(tau*i)/4)
        pair = struct.pack("<ff", math.sin(angle)*radius, -math.cos(angle)*radius)
        assert struct.unpack("<II", pair) == words

    doc = radial_document()
    scene, wire, report = unpack(doc)
    _, portable, _ = unpack(doc, portable=True)
    recipe = scene.film_quad_fracture
    assert recipe.version == 3 and recipe.size == len(recipe.wire()) == 3344
    assert wire.endswith(recipe.wire()) and portable.endswith(recipe.wire())
    assert film.scene_table.validate(wire) and film.scene_table.validate(portable)
    assert (report["prepared_scene_bytes"], report["work_units"]) == (11408, 56468)
    assert (recipe.work, recipe.visits, recipe.scratch) == (14*1024, 290, 73728)
    assert len(recipe.binds) == 24 and len(recipe.ranks) == 12
    assert recipe.frame_counts()["quad_fracture_rng_draws"] == 84
    assert recipe.frame_counts()["quad_fracture_prepared_vertices"] == 288
    assert list(recipe.boxes) == [f"{name}:{i}" for name in ("left", "right") for i in range(6)]
    assert recipe.ranks[0][:4] == (0, 0, 0, 0)
    assert recipe.ranks[1][:4] == (0, 1, 0, 2)
    for row in recipe.ranks:
        for i, vertex in enumerate(row[4:8]):
            fan = tuple(j for j, r in enumerate(recipe.ranks) if vertex in r[4:8])
            assert row[8+4*i:12+4*i] == fan+(quad.NONE,)*(4-len(fan))
    assert [v[0] for v in recipe.binds[:12]] == sorted({v[0] for v in recipe.binds[:12]})
    # Ring point 2 has independent crease UV and position aliases. Two
    # rotations put it at the negative X/Z corner of the first grid.
    corner = recipe.binds[recipe.ranks[0][5]]
    assert corner[2:5] == pytest.approx((-3., 1.375, -2.), abs=2**-13)
    assert corner[5:7] == (8., 3*2**-22)
    front = [recipe.binds[i][2:5] for i in recipe.ranks[0][4:8]]
    center = tuple(f(f(f(f(a+b)+c)+d)*.25) for a,b,c,d in zip(*front, strict=True))
    assert center == numeric.pivot(front)
    x,y,z = (f(f(a-b)**2) for a,b in zip(center, (4.,0.,1.5), strict=True))
    assert recipe.releases[0] == (1, f(-.125 * math.pow(f(f(x+y)+z), f(.3))))

    for group in recipe.groups:
        rng = quad.Random(1)
        assert group[2] == rng.seed
        for ordinal in range(6):
            expected = tuple(f(rng.uniform()) for _ in range(7))
            assert tuple(runtime.draws(group[2], ordinal)) == expected
    a, b = (g[4:23] for g in recipe.groups)
    assert [runtime.radial_clock(t/8192, b, 0.)[0] for t in (3583, 3584, 3585)] == [-2**-12, 0., 2**-12]
    assert runtime.radial_clock(1., a, 0.)[0] == 2.25
    assert runtime.radial_clock(1., b, 0.)[0] == 1.125
    assert runtime.radial_clock(2.25, b, 0.)[0] == 3.625
    before = math.floor((.875-recipe.releases[6][1])*4096)
    assert 0 < before < 8192
    frames = {t: runtime.prepare(recipe, t) for t in (0,3583,3584,3585,5120,8192,before,before+1)}
    assert frames[before][6].elapsed == 0 < frames[before+1][6].elapsed
    assert frames[5120][0].elapsed > frames[5120][6].elapsed
    assert runtime.prepare(recipe, 0) == frames[0]
    for ranks in frames.values():
        for (lo, hi), rank in zip(recipe.boxes.values(), ranks, strict=True):
            for v in rank.vertices:
                assert all(a <= p <= b for a,b,p in zip(lo,hi,v.position,strict=True))

    # Reconstruct an active corner without using the runtime jump or its
    # position composition. Each wrong stream/rotation/order is observable.
    rng = quad.Random(1)
    u = [f(rng.uniform()) for _ in range(7)]
    elapsed = frames[5120][0].elapsed
    assert elapsed == f(1.5+recipe.releases[0][1])
    speed = [f(f(2*x-1)*8) for x in u[:3]]
    travel = list(f(p+f(v*elapsed)) for p,v in zip(center,speed,strict=True))
    travel[1] = f(travel[1]+f(96*f(elapsed*elapsed)))

    def vertex(draws=(6,5,4), *, inverse=True, reverse=False):
        angles = tuple(f(f(f(2*u[i]-1)*2*tau)*elapsed) for i in draws)
        axes = numeric.euler(angles)
        delta = numeric.vector(axes, tuple(-p for p in center)) if inverse else (0.,0.,0.)
        local = (axes, numeric.plus(delta, travel))
        chart = (numeric.IDENTITY, (-8.,0.,0.))
        first, second = (chart,local) if reverse else (local,chart)
        return numeric.transform(second, numeric.transform(first, front[0]))

    posed = frames[5120][0].vertices[0].position
    assert posed == vertex()
    assert all(posed != wrong for wrong in (
        vertex((5,4,3)), vertex((4,5,6)), vertex(inverse=False), vertex(reverse=True)))
    rank = frames[0][6]
    v = rank.vertices
    assert len(v) == 24 and rank.elapsed == 0
    assert v[0].normal[1] > .99 and v[4].normal[1] < -.99
    assert v[0].position[1]-v[4].position[1] == pytest.approx(.375, abs=2**-13)
    assert [p.uv for p in v[:4]] == [p.uv for p in v[4:8]] == [
        recipe.binds[i][5:7] for i in recipe.ranks[6][4:8]]
    assert [p.uv for p in v[8:12]] == [v[i].uv for i in (0,1,1,0)]
    assert len({p.normal for p in v[8:12]}) == 1 and v[8].normal != v[12].normal
    for tri in ((0,1,2), (6,5,4), (8,9,10)):
        normal = runtime.face(*(v[k].position for k in tri))
        assert runtime.dot(normal, v[tri[0]].normal) > .99
    cross = (0., -.16405993700027466, -.6562464237213135)
    assert numeric.unit(numeric.unit(cross))[1] == -.24253329634666443
    # The legacy one-pass path rounds the length before component division.
    xx, yy, zz = (f(c*c) for c in cross)
    length = f(math.sqrt(f(f(xx+yy)+zz)))
    assert f(cross[1]/length) == runtime.unit(cross, (1.,0.,0.))[1] == -.24253331124782562
    target = tuple(sum(axis)/3 for axis in zip(*(p.position for p in v[:3]), strict=True))
    origin, ray = (target[0], target[1]+.05, target[2]), (0.,-1.,0.)
    hit = runtime.intersect(rank, origin, ray, 0., .1)
    assert hit and hit.ordinal == 0
    assert runtime.intersect(rank, origin, ray, 0., hit.distance) is None
    renderer = film.FrameOracle(doc, doc.nodes["film"]).renderer
    hit = renderer.trace(origin, ray, max_distance=.1)
    assert hit and hit.object_id == "right:0" and hit.quad_ordinal == 0


def radial_ribbon_bank(wire):
    """Isolate the version check with a complete NRB1 bank and intact NQF3 subspan."""
    import film_ribbon_wire as ribbon
    header = film.scene_table.HEADER.unpack_from(wire)
    at = header[28]+4*header[29]
    tail = wire[at:]
    assert header[1] == 5 and tail[:4] == b"NQF3"
    marker = ribbon.MARKER.pack(1,0,0,0, 0,1,0,0, 0,0,1,0)
    line = ribbon.LINE.pack(101,0,0,1, -1,0,0, 1,0,0, 1,.25, -2,-2,-2, 2,2,2)
    bank = (word(wire[:at], 4, 6)+ribbon.HEADER.pack(ribbon.MAGIC,1,1,len(tail),1,2,1,0)
            +tail+marker*2+line+b"\xff"*ribbon.TEXTURE_BYTES)
    assert ribbon.valid_tail(bank, at, film.scene_table.HEADER.unpack_from(bank)[13::2])
    first, end, *_ = ribbon.layout(bank, at)
    assert bank[first:end] == tail
    return bank


def _radial_decimal_controls(tmp_path):
    import nw13_production as production

    doc = radial_document()
    node = doc.nodes["film"]
    raw = node.params["production"][0]
    source, output = tmp_path/"rates.nwgraph", tmp_path/"resized.nwgraph"

    def author(token):
        # Keep the original decimal in the graph until the production parser.
        text = raw.replace('"rates":[2,2,2]', f'"rates":[{token},2,2]', 1)
        assert text != raw
        node.params["production"] = [text]
        source.write_text(editor.emit_graph_text(doc), encoding="utf-8")

    def rewrite():
        production.write_native_variant(tmp_path, {"graph": source.name}, (128,96), output)

    author("1e-400")
    for action in (lambda: admit(doc), rewrite):
        with pytest.raises(ValueError, match=r"motion\.rates\[0\]: expected normal binary32"):
            action()
    assert not output.exists()

    token = "1.00000005960464477539062500001"
    assert struct.pack("<f", float(token)) == struct.pack("<I", 0x3f800000)
    author(token)
    rewrite()
    for graph, extent in ((doc,(64,48)), (compiler.load_graph(output),(128,96))):
        authored, dispatch, _ = admit(graph)
        assert (dispatch.width, dispatch.height) == extent
        rate = authored[3].film_quad_fracture.groups[0][15]
        assert struct.pack("<f", rate) == struct.pack("<I", 0x3f800001)


def test_radial_authority_limits_and_studio_rollback(tmp_path, monkeypatch):
    import film_quad_radial as radial

    _radial_decimal_controls(tmp_path)
    doc = radial_document()
    scene, wire, report = unpack(doc)
    recipe = scene.film_quad_fracture
    assert radial.size(8, 768, 1056) == 118880
    assert radial.size(2, 768, 850) == 108400
    assert not film.scene_table.validate(wire[:-4])
    assert not film.scene_table.validate(wire+bytes(4))
    bank = radial_ribbon_bank(wire)
    assert not film.scene_table.validate(bank)
    with pytest.raises(ValueError, match="requires NQF2"):
        film.scene_table.prepared_layout_from_blob(bank, False)
    with monkeypatch.context() as patch:
        patch.setattr(radial, "_grid", lambda *args: pytest.fail("walked before checking vertex total"))
        at = len(wire)-recipe.size
        assert not film.scene_table.validate(word(wire+bytes(32), at+28, 25))
    edit(doc, lambda p: p["rendering"].update(resource_budget={"max_pixel_iterations": 56468}))
    assert admit(doc)[2]["work_units"] == report["work_units"]
    edit(doc, lambda p: p["rendering"]["resource_budget"].update(max_pixel_iterations=56467))
    with pytest.raises(ValueError, match="worst pixel traversal"):
        admit(doc)
    doc = radial_document()
    node = doc.nodes["film"]
    raw = json.loads(node.params["production"][0])
    source = json.loads(node.params["scene"][0])
    exact = recipe.size+recipe.scratch
    for work, memory in ((recipe.work,exact), (recipe.work-1,exact), (recipe.work,exact-1)):
        budget = SimpleNamespace(max_evaluation_steps=work, max_memory_bytes=memory)
        args = (raw[quad.KEY], source, "panel", budget, exact)
        if work == recipe.work and memory == exact:
            assert quad.lower(*args)[1].wire() == recipe.wire()
        else:
            with pytest.raises(ValueError, match="existing scene/geometry budgets"):
                quad.lower(*args)
    source["bounds"] = dict(minimum=[-100]*3, maximum=[100]*3)
    node.params["scene"] = [json.dumps(source)]
    with pytest.raises(ValueError, match="bounds"):
        admit(doc)

    session = editor.GraphEditorSession(radial_document())
    application = studio.StudioApplication(session=session,pipeline=SimpleNamespace(apply_edit=lambda value:value))
    raw[quad.KEY]["groups"][1]["motion"]["seed"] = 17
    change = application.set_parameter("film","production",[json.dumps(raw)])
    assert change.valid and set(change.recomputed_nodes) == {"film","corridor_render","hotel_screen"}
    reopened = compiler.load_graph(session.save(tmp_path/"edited-radial.nwgraph"))
    edited = unpack(reopened)[1]
    assert edited != wire and edited == unpack(session.document)[1]
    digest = session.semantic_digest
    raw[quad.KEY]["groups"][0]["motion"]["clock_stages"] = [[2, .5]]
    with pytest.raises(editor.EditorError, match="radial clock or motion"):
        application.set_parameter("film","production",[json.dumps(raw)])
    assert session.semantic_digest == digest and unpack(session.document)[1] == edited


def zoom_document(modes=(35, 1), *, far=128):
    import math

    doc = compiler.load_graph(STOCK)
    root = doc.nodes["film"]
    scene = json.loads(root.params["scene"][0])
    scene["cameras"][0]["shots"][0]["projection"].update(
        aspect=2, far=far, fov_degrees=math.degrees(2*math.atan(.5)))
    root.params["scene"] = [json.dumps(scene)]
    def configure(settings):
        settings["rendering"]["max_distance"] = 256
        settings["camera_optics"] = {
            "version": 3, "mode": "layered_zoom", "content_aspect": [2, 1], "phase": [0, 1, 2400],
            "keys": [[p, [0, 0, 4], [0, .5, .0625], z] for p, z in ((0, 1), (.25, 1), (.75, 1), (1, 4))],
            "layers": [
                {"mode": modes[0], "amplitude": [.25, -.1875, .125], "frequency": [12, 24, 36]},
                {"mode": modes[1], "amplitude": [.1875, -.125, .25], "frequency": [323, 7.25, .25]},
            ],
        }
    edit(doc, configure)
    return doc


def test_layered_zoom_camera_certifies_interior_reach_and_order(tmp_path, monkeypatch):
    from dataclasses import replace
    import math
    from film_wire_numeric import fp32
    from nw06_retained_geometry_wire import permutation, GRADIENTS
    from nw13_scene import camera_state

    # Independent row rotation, evaluated with host trigonometry.
    def rotate(row, angles):
        x, y, z = row
        a, b, c = angles
        y, z = y*math.cos(a)-z*math.sin(a), y*math.sin(a)+z*math.cos(a)
        z, x = z*math.cos(b)-x*math.sin(b), z*math.sin(b)+x*math.cos(b)
        return x*math.cos(c)-y*math.sin(c), x*math.sin(c)+y*math.cos(c), z

    def unit(v):
        return tuple(x/math.hypot(*v) for x in v)

    # At t=1/4 the vector interpolation picks the exact lattice (3,6,9).
    perm = permutation()
    grad = GRADIENTS[perm[perm[perm[3]+6]+9] & 15]
    for modes in ((32, 3), (35, 1)):
        doc = zoom_document(modes)
        (_, _, _, scene, _, _), _, report = admit(doc)
        optics = scene.film_camera_optics
        assert report["camera_optics_prepare_work"] == 1152+16*3
        assert report["aperture_pixel_work"] == 16
        phase = .25
        ramp = .75 if modes[0] == 32 else 1.
        parent = tuple(x*a*ramp for x, a in zip(grad, (.25, -.1875, .125), strict=True))
        local, ramp = (.75, .25) if modes[1] == 1 else (.25, 1.)
        outer = tuple(fp32(fp32(fp32(math.sin(fp32(local*f*fp32(math.tau)))*a*ramp)*a)*ramp)
                      for a, f in zip((.1875, -.125, .25), (323, 7.25, .25), strict=True))
        assert optics.layers[0].angles(phase) == parent
        assert optics.layers[1].angles(phase) == outer
        certificate = optics.certificate
        slower = zoom_document(modes)
        def reduce_rate(settings):
            for layer in settings["camera_optics"]["layers"]:
                layer["frequency"] = [0, 0, 0]
        edit(slower, reduce_rate)
        slow = admit(slower)[0][3].film_camera_optics.certificate
        assert len(certificate.channel_spread) == 7
        assert 0 < slow.row_spread < certificate.row_spread < 1
        for index, layer in enumerate(optics.layers):
            assert 0 < slow.layer_spread[index][0] < certificate.layer_spread[index][0]
            for t in (1/323, .25, 1-2**-24):
                other = min(1-2**-24, t+2**-22)
                for x, y, error in zip(layer.angles(t), layer.angles(other),
                                       certificate.layer_spread[index], strict=True):
                    assert abs(x-y) <= error
        orientation = optics.pose(600)[1]
        for j, row in enumerate(((1, 0, 0), (0, 1, 0), (0, 0, 1))):
            expected = rotate(rotate(rotate(row, outer), parent), (0, math.pi, math.pi/8))
            assert orientation[j] == pytest.approx(expected, abs=3e-5)
        assert optics.pose(0)[1] == optics.pose(2400)[1]
        assert optics.pose(0)[2] == 1 and optics.pose(2400)[2] == 4

        # No long graph or tick enumeration. A legal reciprocal at the odd
        # duration rounds its penultimate quotient to one on the shader path.
        odd = 2**24-1
        assert fp32((odd-1)*(2**-24+2**-47)) == 1
        for duration in (1, odd, 2**24):
            long = replace(optics, duration=duration)
            assert long.pose(0) == optics.pose(0) and long.pose(duration) == optics.pose(2400)
            if duration > 1:
                if modes[0] == 35:
                    assert math.dist(long.pose(1)[1][1], long.pose(0)[1][1]) > .05
                else:
                    assert long.layers[1].angles(1-2**-24)[2] == pytest.approx(.0625)
                    assert math.dist(long.pose(duration-1)[1][1], long.pose(duration)[1][1]) > .04

    # Exercise the live host guard rather than accepting a library result
    # merely because it has the correct range.
    import film_camera_layered
    with monkeypatch.context() as patch:
        patch.setattr(film_camera_layered, "sin", lambda x: 0.)
        with pytest.raises(ValueError, match="unresolved host sine"):
            optics.pose(600)

    def planes(near, far, turn=0):
        camera = zoom_document(far=far)
        camera.settings.update(nw05_output_width="60", nw05_output_height="15")
        root = camera.nodes["film"]
        table = json.loads(root.params["scene"][0])
        table["cameras"][0]["shots"][0]["projection"].update(
            near=near, aspect=4, fov_degrees=math.degrees(2*math.atan(.25)))
        root.params["scene"] = [json.dumps(table)]

        def controls(p):
            p["rendering"].update(width=60, height=15)
            p["camera_optics"].update(content_aspect=[4, 1])
            for key in p["camera_optics"]["keys"]:
                key[2], key[3] = [0, 0, turn], 1
        edit(camera, controls)
        return admit(camera)[0][3].film_camera_optics

    # Pixel (52,7) has slope (.75,0). A legal shared reciprocal collapses
    # the two distinct packed distances even with a perfect identity basis.
    x, y = 2*52.5/60-1, 1-2*7.5/15
    projection = fp32(1/math.hypot(1, x, y))
    reciprocal = fp32(1/projection)
    near, far = 1.75+2**-23, 1.75+2*2**-23
    assert (x, y, projection, reciprocal) == (.75, 0, fp32(.8), 1.25)
    assert fp32(near) < fp32(far)
    assert fp32(near*reciprocal) == fp32(far*reciprocal) == 2.1875+2**-22
    with pytest.raises(ValueError, match="separated normal clip distances"):
        planes(near, far)
    with pytest.raises(ValueError, match="normal ordered clip planes"):
        planes(2**-149, far)
    with pytest.raises(ValueError, match="separated normal clip distances"):
        planes(2**-126, far)
    separated = planes(near, near + 2**-19)
    low, high = separated.certificate.projection
    assert 0 < low < projection < 1 < high
    identity = ((1, 0, 0), (0, 1, 0), (0, 0, 1))
    assert separated.pose(0)[1] == identity
    before = planes(near, 2, fp32(1e-6)-2**-43)
    after = planes(near, 2, fp32(1e-6))
    assert before.pose(0)[1] == identity != after.pose(0)[1]
    assert math.dist(before.pose(0)[1][0], after.pose(0)[1][0]) < after.certificate.row_spread

    for tick in (-.5, -math.inf, math.inf, math.nan, True):
        with pytest.raises(ValueError, match="finite integer presentation tick"):
            camera_state(scene, tick)
    authored = doc.nodes["film"].params["production"][0]
    with pytest.raises(ValueError, match="full phase"):
        film.parse_production(authored.replace('"phase":[0,1,2400]', '"phase":[1e-500,1,2400]'))
    # Middle polynomial 1 + 2u²(u−1) has a minimum at u=2/3.
    state = camera_state(scene, 1400)
    assert optics.enclosure[6][0] <= 19/27
    assert state.vertical_tangent == pytest.approx(27/38)
    assert state.fov_degrees == pytest.approx(math.degrees(2*math.atan(27/38)))
    assert 160*math.hypot(1, .5, 1) < 256 < 160*math.hypot(1, 27/38, 27/19)
    with pytest.raises(ValueError, match="continuous zoom far corners"):
        admit(zoom_document(far=160))

    oracle = film.FrameOracle(doc, doc.nodes["film"])
    with pytest.raises(ValueError, match="finite integer presentation tick"):
        oracle.sample(-.5)
    directions = []
    def observe(start, direction, *, max_distance):
        directions.append(direction)
    monkeypatch.setattr(oracle.renderer, "trace", observe)
    # At the unshaken first tick the reflected camera points down -Z.
    # Rotate the content slopes by the known roll before normalizing.
    for x, y in ((32, 24), (0, 8), (63, 8), (0, 39), (63, 39)):
        oracle.sample(0, (x, y, x+1, y+1))
        expected = rotate(((x+.5-32)/32, (24-y-.5)/32, -1), (0, 0, -math.pi/8))
        assert directions[-1] == pytest.approx(unit(expected), abs=3e-5)
    image, depth, _ = oracle.sample(1400, (0, 0, 1, 1))
    assert len(directions) == 5 and image == [0, 0, 0, 1] and depth == [math.inf]
    oracle.sample(1400, (0, 8, 1, 9))
    projection = sum(x*y for x,y in zip(state.forward, directions[-1], strict=True))
    assert projection == pytest.approx(1/math.hypot(1, (31.5/16)*(27/38), (15.5/16)*(27/38)))

    editable = tmp_path/"zoom.nwgraph"
    editable.write_text(compiler.emit_semantic_graph_text(doc), encoding="utf-8")
    session = editor.GraphEditorSession.open(editable)
    app = studio.StudioApplication(session=session, pipeline=SimpleNamespace(apply_edit=lambda value:value))
    prior = session.semantic_digest
    for mutate in (lambda o:o.update(phase=[2**-149, .5, 2400]),
                   lambda o:o.update(phase=[0, 1-2**-26, 2400]),
                   lambda o:o["keys"].append(o["keys"][-1]),
                   lambda o:o["layers"].reverse(),
                   lambda o:o["layers"][1].update(mode=3),
                   lambda o:o["layers"][1].update(frequency=[324, 1, 1])):
        raw = json.loads(session.parameter("film", "production")[0])
        mutate(raw["camera_optics"])
        with pytest.raises(editor.EditorError, match="camera_optics"):
            app.set_parameter("film", "production", [json.dumps(raw)])
        assert session.semantic_digest == prior and not session.undo_available
    for key in ("ordered_ribbons", "ordered_planar_layers"):
        candidate = zoom_document()
        edit(candidate, lambda p:p.update({key: {}}))
        with pytest.raises(ValueError, match="fixed-FOV"):
            admit(candidate)
    valid = json.loads(session.parameter("film", "production")[0])
    valid["camera_optics"]["keys"][3][3] = 3
    assert app.set_parameter("film", "production", [json.dumps(valid)]).valid
    saved = editor.GraphEditorSession.open(session.save(tmp_path/"edited.nwgraph"))
    assert saved.semantic_digest == session.semantic_digest != prior
