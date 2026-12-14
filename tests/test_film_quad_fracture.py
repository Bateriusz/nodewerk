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
