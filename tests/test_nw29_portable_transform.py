"""Portable cached inverse and exact independent whole-film qualification."""
from dataclasses import replace
from decimal import localcontext
import json
from itertools import product
import math
from fractions import Fraction
from pathlib import Path
import struct
import sys
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "tools" / "ci")]
import film_scene_table as table
import film_wire_transform as wire
import nodewerkc
import nw13_render
import nw08_editor
import nw13_scene as scene
import nw20_composition
import nw20_whole_film as whole
import nwp_package
import release_sample_delivery as delivery
import release_samples as rs
from test_nw20_cube_delivery import pe
from test_nw29_whole_film import portable_dxc


# Archived NW-27 exact Linux/Windows literals in cached [row=1,column=2].
WITNESSES = (
    ((-.80071, -.8, 49.33741), (0, 5, 46), (15.21977, 6.05308, 11.60092),
     (-1.1329733617870904e-18, 2.2659467235741807e-18)),
    ((354.97577, -.8, -52.17068), (0, 33, 34), (14.25748, 5.13074, 9.71455),
     (0.0, -6.194883406814264e-18)),
)


def encoded(matrix):
    return struct.pack("<16f", *(v for row in wire._pack_matrix(matrix) for v in row))


def decoded_affine(values):
    return tuple(tuple(values[r*4:r*4+4]) for r in range(4))


def assert_inverse(forward, inverse):
    for a, b in ((forward, inverse), (inverse, forward)):
        m = scene.multiply_matrix(a,b)
        # Float32 storage error scales with the operands, especially when
        # a long translation cancels. This checks inverse algebra only; the
        # separate archive comparison is still exact and rejects 1e-18 drift.
        for r in range(4):
            for c in range(4):
                magnitude = sum(abs(a[r][k]*b[k][c]) for k in range(4))
                assert abs(m[r][c] - (r == c)) <= 8*2.0**-24*magnitude + 1e-14


@pytest.mark.parametrize("position,rotation,scale,legacy", WITNESSES, ids=("south", "north"))
def test_archived_zero_roll_is_structural(position, rotation, scale, legacy):
    assert struct.pack("<f", legacy[0]) != struct.pack("<f", legacy[1])
    inverse = wire.inverse_local(position, rotation, scale)
    assert inverse[1][2] == 0
    assert encoded(inverse)[24:28] == bytes(4)
    assert_inverse(scene.transform_matrix(position, rotation, scale),
                   decoded_affine(struct.unpack("<16f", encoded(inverse))))


def test_portable_affine_reflection_phase_and_not_snapped():
    p, r, s = ((-.42, 4.23, .79), (-63.7, 404.3, 92.4), (-1.2, 1.7, .33))
    packed = encoded(wire.inverse_local(p,r,s))
    assert_inverse(scene.transform_matrix(p,r,s),decoded_affine(struct.unpack("<16f", packed)))
    with localcontext() as ctx:
        ctx.prec = 12  # Caller precision cannot change a package.
        assert encoded(wire.inverse_local(p,r,s)) == packed
    assert encoded(wire.inverse_local(p,(-270,540,720),s)) == encoded(wire.inverse_local(p,(90,180,0),s))
    assert struct.unpack_from("<f",encoded(wire.inverse_local(p,(1e-18,0,0),s)),24)[0] > 0
    with pytest.raises(ValueError,match="singular"):
        wire.inverse_local(p,r,(1.0,0.,1.0))


def test_cache_contracts_static_ancestors_but_stops_at_animation(monkeypatch):
    rx = scene.TypedTrack("transform.rotation","vec3",(
        scene.TrackKey(0,(6,17,50)), scene.TrackKey(60,(9,58,40))))
    moving = scene.SceneObject("moving","geom","mat",None,tracks={"transform.rotation":rx})
    anchor = scene.SceneObject("anchor","geom","mat","moving",position=(.7,.3,.2),
                               rotation=(0,5,46),scale=(.75,1.3,2.4))
    child = scene.SceneObject("child","geom","mat","anchor",position=(1.2,-.1,.4),
                              rotation=(-34,56,89),scale=(-1.5,2,.75))
    objects = {o.id:o for o in (child,anchor,moving)}
    ids = {n:i for i,n in enumerate(objects)}
    local = SimpleNamespace(objects=objects)
    args = (list(objects.values()),ids,{"mat":0},{"geom":0},local)
    before, _, _ = table._object_records(*args)
    assert table.OBJECT.unpack_from(before)[18]==ids["moving"]
    monkeypatch.setattr(nw13_render,"invert_matrix",lambda *a: pytest.fail("portable packing used host elimination"))
    rows, curves, _ = table._object_records(*args,portable=True)
    by_id = dict(zip(objects,table.OBJECT.iter_unpack(rows)))
    assert by_id["child"][0]==ids["anchor"] and by_id["child"][18]==ids["moving"]
    assert by_id["anchor"][18]==ids["moving"] and by_id["moving"][18]==table.NONE
    assert by_id["moving"][15] == 2 and list(table.KEY.iter_unpack(curves))[1][:4]==(60,9,58,40)
    expected=scene.multiply_matrix(anchor.local_matrix(0), child.local_matrix(0))
    assert_inverse(expected,decoded_affine(by_id["child"][19:]))
    for tick in (0,30,60):
        moving_pose=moving.local_matrix(tick)
        actual=scene.multiply_matrix(decoded_affine(by_id["child"][19:]),nw13_render_inverse(moving_pose))
        assert_inverse(scene.multiply_matrix(moving_pose,expected),actual)


# Stable reference for dynamic parent tests, deliberately not the portable encoder.
nw13_render_inverse = nw13_render.invert_matrix


def test_native_fixture_verifier_rejects_archive_static_residue(tmp_path,portable_dxc):
    target=rs.catalog(ROOT)[rs.FIXTURE]
    folder=tmp_path/"source"
    delivery.stage_sources(ROOT,target,folder)
    author=delivery.composition(folder,rs.FIXTURE,target)
    out=tmp_path/"producer"
    assert nodewerkc.main(["export",str(folder/(rs.FIXTURE+".nwgraph")),str(out),"--allow-unpinned-dxc"])==0
    report=json.loads((out/"composition.json").read_bytes())
    raw=(out/"film.nwp").read_bytes()
    model=nwp_package.decode_package(raw)
    actual,=[p.value for p in model.parameters if p.type=="film_scene_v1"]
    header=table.HEADER.unpack_from(actual)
    assert header[2]==4
    warm=header[7]+table.OBJECT.size
    cool=warm+table.OBJECT.size
    assert struct.unpack_from("<f",actual,warm+100)==(0.0,)
    assert struct.unpack_from("<f",actual,cool+100)==(0.0,)
    image=pe(raw)
    report.update(executable_sha256=rs.sha(image),executable_bytes=len(image),
                  delivery_state="whole-film-executable",native_assets_verified=True)
    assert delivery.describe(rs.FIXTURE,target,author,image,report)["package_sha256"]==rs.sha(raw)

    # Recreate an actual recorded residue in the same lane. The NFS1 shape is
    # still valid and the payload is otherwise canonical; exact re-lowering
    # must reject it even with regenerated EXE and package digests.
    wrong=bytearray(actual)
    struct.pack_into("<f",wrong,warm+100,WITNESSES[0][3][0])
    assert table.validate(wrong)
    model.parameters[:]=[replace(p,value=bytes(wrong)) if p.type=="film_scene_v1" else p for p in model.parameters]
    other=nwp_package.encode_package(model)
    forged=pe(other)
    report.update(package_bytes=len(other),package_sha256=rs.sha(other),
                  executable_bytes=len(forged),executable_sha256=rs.sha(forged))
    with pytest.raises(ValueError,match="embedded scene differs"):
        delivery.describe(rs.FIXTURE,target,author,forged,report)


@pytest.mark.parametrize("turn,phase", ((2147483712,192),(360*2**25+90,90)), ids=("sol", "astra"))
def test_admitted_large_turn_and_parent_cancellation_match_swept_leaves(
        tmp_path, portable_dxc, turn, phase):
    source=tmp_path/"source"
    target=rs.catalog(ROOT)[rs.FIXTURE]
    delivery.stage_sources(ROOT,target,source)
    child=source/"orb.nwgraph"
    edit=nw08_editor.GraphEditorSession.open(child)
    doc=json.loads(edit.node("film").params["scene"][0])
    doc["bounds"]["minimum"]=[-40000000,-6,-6]
    doc["bounds"]["maximum"]=[40000000,6,6]
    material=doc["objects"][0]["material"]
    def object_record(name, **kwargs):
        return dict(id=name,geometry="sphere",material=material,**kwargs)
    doc["objects"]=[
        object_record("long",transform=dict(rotation=[0,0,turn],scale=[20,.2,.2])),
        object_record("far_parent",transform=dict(position=[33554432,0,0])),
        object_record("near_child",parent="far_parent",transform=dict(position=[-33554431,0,0])),
    ]
    assert edit.set_parameter("film","scene",[json.dumps(doc)]).valid
    edit.save(child)
    author=delivery.composition(source,rs.FIXTURE,target)
    out=tmp_path/"stock-export"
    assert nodewerkc.main(["export",str(source/(rs.FIXTURE+".nwgraph")),str(out),"--allow-unpinned-dxc"])==0
    data=(out/"film.nwp").read_bytes()
    model=nwp_package.decode_package(data)
    scene_data,=[p.value for p in model.parameters if p.type=="film_scene_v1"]
    h=table.HEADER.unpack_from(scene_data)
    objects=[table.OBJECT.unpack_from(scene_data,h[7]+i*table.OBJECT.size) for i in range(3)]
    branches=list(table.BRANCH.iter_unpack(scene_data[h[10]:h[11]]))
    assert h[2]==3 and len(branches)==5
    leaves={row[-1]:row for row in branches if row[-1]!=table.NONE}
    assert objects[2][0]==1 and objects[2][18]==table.NONE
    assert objects[2][22]==-1.0  # Packed local inverse applies x-1, not x.
    assert struct.pack("<16f",*objects[0][19:])==encoded(
        wire.inverse_local((0,0,0),(0,0,phase),(20,.2,.2)))
    assert turn%360==phase and wire.fp32(turn)%360!=phase
    for i in (0,1,2):
        matrix=decoded_affine(objects[i][19:])
        forward=nw13_render_inverse(matrix)
        branch=leaves[i]
        # Check all associated field corners, not a single midpoint. Field
        # records are the actual expanded SRV support clipped by the shader.
        field=table.FIELD.unpack_from(scene_data,h[8]+objects[i][1]*table.FIELD.size)
        import itertools
        for corner in itertools.product(*zip(field[:3],field[3:6])):
            point=scene.transform_point(forward,corner)
            assert all(branch[j]<=v<=branch[j+4] for j,v in enumerate(point))
    assert leaves[2][0] > .8 and leaves[2][4] < 1.2
    # The independent consumer sees the very same strict bytes.
    report=json.loads((out/"composition.json").read_bytes())
    image=pe(data)
    report.update(executable_sha256=rs.sha(image),executable_bytes=len(image),
                  delivery_state="whole-film-executable",native_assets_verified=True)
    assert delivery.describe(rs.FIXTURE,target,author,image,report)["package_sha256"]==rs.sha(data)


def test_packed_affine_envelope_rounds_outward():
    matrix=((3.0,.5,0.0,1.0),(0.0,2.0,0.0,-.5),
            (0.0,0.0,3.0,0.0),(0.0,0.0,0.0,1.0))
    low,high=wire._static_bounds(((-1.,-1.,-1.),(1.,1.,1.)),matrix)
    assert Fraction(low[0]) <= Fraction(-19,24) and Fraction(high[0]) >= Fraction(1,24)
    assert Fraction(low[2]) <= Fraction(-1,3) and Fraction(high[2]) >= Fraction(1,3)


def _edited_scene(tmp_path, change):
    source=tmp_path/"source"
    target=rs.catalog(ROOT)[rs.FIXTURE]
    delivery.stage_sources(ROOT,target,source)
    child=source/"orb.nwgraph"
    edit=nw08_editor.GraphEditorSession.open(child)
    doc=json.loads(edit.node("film").params["scene"][0])
    change(doc,edit)
    assert edit.set_parameter("film","scene",[json.dumps(doc)]).valid
    edit.save(child)
    return source, target


def _scene_archive(tmp_path, source, target):
    author=delivery.composition(source,rs.FIXTURE,target)
    out=tmp_path/"stock-export"
    assert nodewerkc.main(["export",str(source/(rs.FIXTURE+".nwgraph")),str(out),"--allow-unpinned-dxc"])==0
    data=(out/"film.nwp").read_bytes()
    model=nwp_package.decode_package(data)
    scene_data,=[p.value for p in model.parameters if p.type=="film_scene_v1"]
    h=table.HEADER.unpack_from(scene_data)
    objects=[table.OBJECT.unpack_from(scene_data,h[7]+i*table.OBJECT.size) for i in range(h[2])]
    branches=list(table.BRANCH.iter_unpack(scene_data[h[10]:h[11]]))
    leaves={row[-1]:row for row in branches if row[-1]!=table.NONE}
    fields=[r for r in table.FIELD.iter_unpack(scene_data[h[8]:h[9]])]
    keys=list(table.KEY.iter_unpack(scene_data[h[11]:h[12]]))
    report=json.loads((out/"composition.json").read_bytes())
    image=pe(data)
    report.update(executable_sha256=rs.sha(image),executable_bytes=len(image),
                  delivery_state="whole-film-executable",native_assets_verified=True)
    assert delivery.describe(rs.FIXTURE,target,author,image,report)["package_sha256"]==rs.sha(data)
    return objects,leaves,fields,keys


@pytest.mark.parametrize("scale", (1.0,3.7), ids=("unit-exact","nonunit-roundoff"))
def test_mixed_animated_parent_uses_wire_controls_and_composed_bounds(tmp_path, portable_dxc, scale):
    def edit(doc,_):
        doc["bounds"]["minimum"]=[-40000000,-6,-6]
        doc["bounds"]["maximum"]=[40000000,6,6]
        m=doc["objects"][0]["material"]
        doc["objects"]=[
            dict(id="animated",geometry="sphere",material=m,transform=dict(scale=[scale,1,1]),tracks=[
                dict(channel="transform.position",keys=[dict(tick=0,value=[33554433,0,0]),
                                                        dict(tick=12000,value=[33554433,1,0])])]),
            dict(id="attached",geometry="sphere",material=m,parent="animated",
                 transform=dict(position=[-33554433/scale,0,0])),
        ]
    source,target=_edited_scene(tmp_path,edit)
    objects,leaves,fields,keys=_scene_archive(tmp_path,source,target)
    a,c=objects
    assert keys[0][1] == keys[1][1] == 33554432
    assert c[18]==0 and c[19]==1.0
    assert a[9]==wire.fp32(scale)
    field=fields[c[1]]
    sx=wire.fp32(1.0/a[9])
    # Decoded shader path: inverse of the moving, zero-angle parent, then
    # compose the child's packed inverse exactly as frameAt does.
    residual=wire.fp32(c[22]+wire.fp32(-keys[0][1]*sx))
    x0=(field[0]-residual)/sx; x1=(field[3]-residual)/sx
    leaf=leaves[1]
    assert leaf[0]<=x0<=x1<=leaf[4] and leaf[1]<=field[1] and leaf[5]>=field[4]+1.
    if scale==1.:
        assert residual==0.
        assert -.1<leaf[0]<0.<leaf[4]<.1
    else:
        assert residual != 0.


@pytest.mark.parametrize("scale,edge,valid", ((25.,3.125,True),(10.,1.24999999,False)),
                         ids=("closed-author-boundary","outside-author-boundary"))
def test_author_scene_declaration_is_not_wire_bvh_admission(tmp_path, portable_dxc, scale, edge, valid):
    def edit(doc,session):
        doc["bounds"]["minimum"]=[-edge,-6,-6]
        doc["bounds"]["maximum"]=[edge,6,6]
        m=doc["objects"][0]["material"]
        doc["objects"]=[dict(id="globe",geometry="sphere",material=m,transform=dict(scale=[scale,1,1]))]
        assert session.set_parameter("sphere","radius",["0.125"]).valid
    source,target=_edited_scene(tmp_path,edit)
    if not valid:
        # The original authored sphere reaches 1.25, even though its rounded
        # wire inverse would yield an envelope slightly narrower than that.
        assert .125/wire.fp32(1/scale)<edge
        with pytest.raises(ValueError,match="world-space extents exceed scene bounds"):
            whole.nw13_film.admit_film(
                (g:=whole.compiler.load_graph(source/"orb.nwgraph")),whole.compiler._reachable_shader_roots(g)[0],
                portable_scene=True)
        assert nodewerkc.main(["export",str(source/(rs.FIXTURE+".nwgraph")),
                               str(tmp_path/"must-not-publish"),"--allow-unpinned-dxc"]) != 0
        assert not (tmp_path/"must-not-publish").exists()
        return
    objects,leaves,fields,_=_scene_archive(tmp_path,source,target)
    assert abs(.125/objects[0][19]) > edge
    assert leaves[0][4] >= fields[0][3]/objects[0][19]
    assert leaves[0][0] <= fields[0][0]/objects[0][19]


@pytest.mark.parametrize("scale,roll,count,gap,base,budget,shadows,max_units", (
    ((1e4,1,1),0,2,(0,20,0),(0,0,0),40,False,40),
    ((1e8,1,1),0,5,(0,100,0),(0,0,0),None,False,100),
    ((2,.02,1),45,3,(100,0,0),(-100,0,0),60,True,60),
    ((1e7,1,1),0,1,(0,0,0),(1e28,0,0),None,False,40),
),ids=("disjoint-diagonal","extreme-diagonal","disjoint-rotated","finite-distant"))
def test_animated_wire_envelope_preserves_spatial_admission(
        tmp_path,portable_dxc,scale,roll,count,gap,base,budget,shadows,max_units):
    def edit(doc,session):
        x=max(400,abs(base[0])*2,scale[0])
        y=max(6,count*gap[1]+2)
        doc["bounds"].update(minimum=[-x,-y,-6],maximum=[x,y,6])
        m=doc["objects"][0]["material"]
        def obj(i):
            p=[a+i*b for a,b in zip(base,gap)]
            return dict(id=f"moving_{i}",geometry="sphere",material=m,
                        transform=dict(scale=scale,rotation=[0,0,roll]),tracks=[
                            dict(channel="transform.position",keys=[dict(tick=0,value=p),
                            dict(tick=12000,value=[p[0],p[1]+1,p[2]])])])
        doc["objects"]=[obj(i) for i in range(count)]
        settings=json.loads(session.node("film").params["production"][0])
        settings["rendering"]["shadows"]=shadows
        if budget is not None:
            settings["rendering"]["resource_budget"]={"max_pixel_iterations":budget}
        assert session.set_parameter("film","production",[json.dumps(settings)]).valid
    source,target=_edited_scene(tmp_path,edit)
    objects,leaves,fields,keys=_scene_archive(tmp_path,source,target)
    document=whole.compiler.load_graph(source/"orb.nwgraph")
    film_root=whole.compiler._reachable_shader_roots(document)[0]
    _,_,work=whole.nw13_film.admit_film(document,film_root,portable_scene=True)
    assert work["work_units"]<=max_units
    if budget is not None:
        assert work["work_limit"]==budget
    assert len(leaves)==count and all(math.isfinite(v) for row in leaves.values() for v in row)
    field=fields[objects[0][1]]
    # Decode packed positions, rotations and scales and check the inverse
    # law on the actual field corners, including perturbed sincos outputs
    # permitted by the shader contract (an arithmetic test, not GPU pixels).
    for i,rec in enumerate(objects):
        position=keys[rec[12]][1:4]
        leaf=leaves[i]
        for ds,dc in (product((-.0008,.0008),repeat=2) if roll else [(0.,0.)]):
            theta=wire.fp32(-wire.fp32(math.radians(1.0))*rec[8])
            sn=wire.fp32(math.sin(theta)+ds)
            cs=wire.fp32(math.cos(theta)+dc)
            rows=tuple(tuple(wire.fp32(v/rec[9+j]) for v in r)
                       for j,r in enumerate(((cs,-sn,0),(sn,cs,0),(0,0,1))))
            for t in (0.,.5,1.):
                p=(position[0],position[1]+t,position[2])
                matrix=tuple((*r,-wire.fp32(sum(wire.fp32(v*b) for v,b in zip(r,p)))) for r in rows)
                inverse=nw13_render_inverse((*matrix,(0.,0.,0.,1.)))
                for corner in product(*zip(field[:3],field[3:6])):
                    world=scene.transform_point(inverse,corner)
                    assert all(leaf[j]<=v<=leaf[j+4] for j,v in enumerate(world))
    if count>1:
        axis=0 if roll else 1
        assert all(leaves[i][axis+4]+16 < leaves[i+1][axis] for i in range(count-1))
        assert all(abs(leaf[2])<20 and abs(leaf[6])<20 for leaf in leaves.values())


def test_historical_direct_uses_unchanged_legacy_cached_policy(monkeypatch):
    author=nw20_composition.read(whole.compiler.load_graph(ROOT/"fixtures/whole_film/signal.nwgraph"))
    clip=author.clips[0]
    direct=whole.scene_program(clip,0,16,1)[0]
    monkeypatch.setattr(wire,"inverse_local",lambda *a: pytest.fail("historical path selected portable inverse"))
    assert whole.scene_program(clip,0,16,1)[0]==direct
