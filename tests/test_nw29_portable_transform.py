"""Portable cached inverse and exact independent whole-film qualification."""
from dataclasses import replace
from decimal import localcontext
import json
from itertools import product
import math
from fractions import Fraction
import hashlib
from pathlib import Path
import struct
import sys
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "tools" / "ci")]
import film_scene_table as table
import film_sweep_affine as affine
import film_sweep_frame as sweep_frame
import film_sweep_numeric as sweep
import film_sweep_ray as sweep_ray
import film_sweep_slab as sweep_slab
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


# Exact time-zero controlled TRS from the two hosted NW-27 tracked rows.
# The alternative cos(Z) values are the neighboring binary64 results that
# independently replay the complete observed Windows/Linux cache matrix.
TRACKED_WITNESSES = (
    ((-.005311, 0., -.007966), 0.9999999903349225, 0.9999999903349226,
     (0.0, 1.6543612251060553e-24)),
    ((-.005311, 0., -.020358), 0.9999999368759355, 0.9999999368759354,
     (-1.3234889800848443e-23, 0.0)),
)
IDENTITY_BYTES = struct.pack("<16f", *(float(i % 5 == 0) for i in range(16)))


def tracked_identity_only(data):
    """Expected writer delta in tests, not used by any native/ZIP reader."""
    expected = bytearray(data)
    h = table.HEADER.unpack_from(data)
    for i in range(h[2]):
        offset = h[7] + i*table.OBJECT.size
        o = table.OBJECT.unpack_from(data,offset)
        if o[13] or o[15] or o[17]:
            expected[offset+76:offset+140] = IDENTITY_BYTES
    return bytes(expected)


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
    top = scene.SceneObject("top","geom","mat",None,position=(.7,.3,.2),
                            rotation=(0,5,46),scale=(.75,1.3,2.4))
    shared = scene.SceneObject("shared","geom","mat","top",position=(1.2,-.1,.4),
                               rotation=(0,33,34),scale=(-1.5,2,.75))
    moving = scene.SceneObject("moving","geom","mat","shared",tracks={"transform.rotation":rx})
    anchor = scene.SceneObject("anchor","geom","mat","moving",position=(.7,.3,.2),
                               rotation=(0,5,46),scale=(.75,1.3,2.4))
    child = scene.SceneObject("child","geom","mat","anchor",position=(1.2,-.1,.4),
                              rotation=(-34,56,89),scale=(-1.5,2,.75))
    peer = scene.SceneObject("peer","geom","mat","shared",position=(.3,.1,-.4),
                             rotation=(0,13,24),scale=(.8,1.1,1.25))
    # Deliberately put the deepest records first; do not rely on file order.
    objects = {o.id:o for o in (child,peer,anchor,moving,shared,top)}
    ids = {n:i for i,n in enumerate(objects)}
    src = SimpleNamespace(objects=objects)
    args = (list(objects.values()),ids,{"mat":0},{"geom":0},src)
    before, old_keys, _ = table._object_records(*args)
    inverted=[]
    def record_legacy(matrix):
        inverted.append(matrix)
        return nw13_render_inverse(matrix)
    monkeypatch.setattr(nw13_render,"invert_matrix",record_legacy)
    rows, curves, _ = table._object_records(*args,portable=True)
    by_id = dict(zip(objects,table.OBJECT.iter_unpack(rows)))
    assert set(wire.cached(src))=={"peer"}
    # Anchor and top have equal source transforms. The static child below
    # moving uses the analytic local inverse; only top is inverted here.
    assert inverted==[top.local_matrix(0),shared.local_matrix(0),child.local_matrix(0)]
    for name in objects:
        i=ids[name]*table.OBJECT.size
        if name=="moving":
            assert rows[i:i+76]==before[i:i+76]
            assert rows[i+76:i+140]==IDENTITY_BYTES
        elif name!="peer":
            assert rows[i:i+table.OBJECT.size]==before[i:i+table.OBJECT.size]
    assert curves==old_keys
    assert by_id["moving"][0]==ids["shared"] and by_id["shared"][18]==table.NONE
    assert by_id["child"][0]==ids["anchor"] and by_id["child"][18]==ids["moving"]
    assert by_id["anchor"][18]==ids["moving"] and by_id["peer"][18]==table.NONE
    assert by_id["moving"][15] == 2 and list(table.KEY.iter_unpack(curves))[1][:4]==(60,9,58,40)
    expected=scene.multiply_matrix(top.local_matrix(0),scene.multiply_matrix(shared.local_matrix(0),peer.local_matrix(0)))
    assert_inverse(expected,decoded_affine(by_id["peer"][19:]))


@pytest.mark.parametrize("rotation,linux,windows,residue", TRACKED_WITNESSES,
                         ids=("dawn", "cloudburst"))
def test_tracked_unused_cache_is_host_independent(monkeypatch,rotation,linux,windows,residue):
    angle = math.radians(rotation[2])
    assert math.nextafter(linux,windows)==windows
    original_cos = math.cos
    curve = scene.TypedTrack("transform.rotation","vec3",(
        scene.TrackKey(0,rotation,"smoothstep"),scene.TrackKey(60,(13.5,0.,32.0),"smoothstep")))
    parent = scene.SceneObject("parent","geom","mat",None,position=(.7,.3,.2),
                               rotation=(0,5,46),scale=(.75,1.3,2.4))
    moving = scene.SceneObject("moving","geom","mat","parent",position=(0.,0.,-0.),
                               scale=(.99,1.,1.),tracks={"transform.rotation":curve})
    child = scene.SceneObject("child","geom","mat","moving",position=(1.2,-.1,.4),
                              rotation=(-34,56,89),scale=(-1.5,2,.75))
    # Force the writer to resolve a static descendant before its tracked parent.
    objects = {o.id:o for o in (child,moving,parent)}
    ids = {n:i for i,n in enumerate(objects)}
    start = table.OBJECT.size*ids["moving"]
    all_wires=[]
    for cos_z, legacy in zip((linux,windows),residue,strict=True):
        monkeypatch.setattr(scene.math,"cos",lambda a:cos_z if a==angle else original_cos(a))
        args = (list(objects.values()),ids,{"mat":0},{"geom":0},SimpleNamespace(objects=objects))
        old,old_keys,_ = table._object_records(*args)
        assert struct.unpack_from("<f",old,start+84)==(legacy,)
        new,new_keys,_ = table._object_records(*args,portable=True)
        assert bytes(new)==bytes(old[:start+76])+IDENTITY_BYTES+bytes(old[start+140:])
        assert new_keys==old_keys
        assert table.OBJECT.unpack_from(new)[18]==ids["moving"]
        assert table.OBJECT.unpack_from(new,start)[0]==ids["parent"]
        assert table.OBJECT.unpack_from(new,start)[15]==2
        all_wires.append((new,new_keys))
    assert all_wires[0]==all_wires[1]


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
    assert header[2]==7
    warm=header[7]+table.OBJECT.size
    cool=warm+table.OBJECT.size
    assert struct.unpack_from("<f",actual,warm+100)==(0.0,)
    assert struct.unpack_from("<f",actual,cool+100)==(0.0,)
    prior,_=_legacy_table(folder/"orb.nwgraph")
    for i in (0,3,4,5,6):
        offset=header[7]+i*table.OBJECT.size
        if i in (0,5,6):
            assert actual[offset:offset+76]==prior[offset:offset+76]
            assert actual[offset+76:offset+140]==IDENTITY_BYTES
        else:
            assert actual[offset:offset+table.OBJECT.size]==prior[offset:offset+table.OBJECT.size]
    # The same Chromatic Transit source consumed on Windows carries genuine animation at
    # both archived time-zero angles, with different logical parent paths.
    for i,(rotation,_,_,_) in zip((5,6),TRACKED_WITNESSES,strict=True):
        row=table.OBJECT.unpack_from(actual,header[7]+i*table.OBJECT.size)
        assert row[0]==(4 if i==5 else 0) and row[15]==2
        tick,*v,mode=table.KEY.unpack_from(actual,header[11]+row[14]*table.KEY.size)
        assert tick==0 and tuple(v)==tuple(map(wire.fp32,rotation)) and mode==2
    # The animated globe reaches the last, world-static anchor; the attached
    # bead jumps to the globe. This is the traversal Windows actually builds.
    assert table.OBJECT.unpack_from(actual,header[7])[0]==4
    assert table.OBJECT.unpack_from(actual,header[7]+3*table.OBJECT.size)[18]==0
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
    low,high=wire.static_bounds(((-1.,-1.,-1.),(1.,1.,1.)),matrix)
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


def _legacy_table(graph_path):
    document=whole.compiler.load_graph(graph_path)
    root=whole.compiler._reachable_shader_roots(document)[0]
    film,_,work=whole.nw13_film.admit_film(document,root)
    _,recipes,bounds,source,settings,_=film
    eps=settings["rendering"]["epsilon"]
    # Reproduce NW-34: portable BVH wire ordering, historical inverse/sweep.
    source.film_tree=whole.nw13_film._bounds_tree(source,bounds,eps,portable=True)
    return whole.nw13_film.packed_scene(source,recipes,bounds,eps),work


def _embedded_scene(path):
    archive=nwp_package.decode_package(path.read_bytes())
    data,=[p.value for p in archive.parameters if p.type=="film_scene_v1"]
    return data


def _prospective_objects(source,packed_objects,child):
    graph=whole.compiler.load_graph(source/"orb.nwgraph")
    film,_,_=whole.nw13_film.admit_film(graph,whole.compiler._reachable_shader_roots(graph)[0])
    src_scene=film[3]
    records=wire.portable_live_segments(src_scene)
    names=list(src_scene.objects)
    assert names.index(child)==1
    prospective=bytearray(packed_objects)
    for name,(jump,matrix) in records.items():
        at=names.index(name)*table.OBJECT.size+72
        struct.pack_into("<I16f",prospective,at,table.NONE if jump is None else names.index(jump),
                         *(v for row in matrix for v in row))
    return bytes(prospective)


def test_affected_leaf_reports_unrepresentable_world_axis(tmp_path,portable_dxc):
    eye_y=wire.fp32(1e32)
    def edit(doc,_):
        doc["bounds"].update(minimum=[-1e36]*3,maximum=[1e36]*3)
        shot=doc["cameras"][0]["shots"][0]
        shot.update(position=[0,eye_y,-2],target=[0,eye_y,0])
        m=doc["objects"][0]["material"]
        doc["objects"]=[dict(id="parent",geometry="sphere",material=m,transform=dict(scale=[1e16,1,1])),
                        dict(id="child",parent="parent",geometry="sphere",material=m,
                             transform=dict(rotation=[0,0,41]))]
    source,target=_edited_scene(tmp_path,edit)
    objects,_,fields,keys=_scene_archive(tmp_path,source,target)
    candidate=_prospective_objects(source,b"".join(table.OBJECT.pack(*v) for v in objects),"child")
    fields=b"".join(table.FIELD.pack(*v) for v in fields)
    keys=b"".join(table.KEY.pack(*v) for v in keys)
    point=sweep.Interval.point
    z=point(0)
    def check(y,t0=0,t1=0):
        return sweep_frame.affected_leaf_span(candidate,keys,fields,1,t0,t1,
                   (z,point(y),point(-2)),(z,z,point(1)),z,16,
                   affine.SweepWork.for_scene(len(objects),len(keys)//table.KEY.size),ray_norm_lower=1)
    assert check(0).object_index==1  # Same bytes and finite direction, smaller origin.
    with pytest.raises(sweep_ray.RayProofIncomplete,match=r"object 1 at action ticks 0\.\.0: axis 0 world slab: outward world endpoint"):
        check(eye_y)
    for t0,t1 in ((False,0),(0,True),(0.,0),(0,0.),(-1,0),(1,0),(0,1<<32)):
        with pytest.raises(ValueError,match="invalid admitted packed leaf span") as error:
            check(0,t0,t1)
        assert type(error.value) is ValueError  # Admission and proof failures stay distinct.
    assert check(0,(1<<32)-1,(1<<32)-1).action_ticks==((1<<32)-1,)*2


@pytest.mark.parametrize("scale", (1.0,3.7), ids=("unit-exact","nonunit-roundoff"))
def test_mixed_animated_ancestry_preserves_legacy_bytes(tmp_path,portable_dxc,scale):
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
            dict(id="overlapping",geometry="sphere",material=m,parent="animated",
                 transform=dict(position=[-33554433/scale,0,.04])),
        ]
    source,target=_edited_scene(tmp_path,edit)
    objects,leaves,fields,keys=_scene_archive(tmp_path,source,target)
    prior,_=_legacy_table(source/"orb.nwgraph")
    assert _embedded_scene(tmp_path/"stock-export/film.nwp")==tracked_identity_only(prior)
    assert keys[0][1] == keys[1][1] == 33554432
    assert objects[1][18]==0 and objects[0][9]==wire.fp32(scale)
    packed_objects=b"".join(table.OBJECT.pack(*row) for row in objects)
    packed_keys=b"".join(table.KEY.pack(*row) for row in keys)
    frame=sweep_frame.packed_frame(packed_objects,packed_keys,1,0,0)
    assert frame.visits == 2
    if scale == 1.:
        assert frame.bias[0] == sweep.Interval.point(0)
    else:
        assert frame.bias[0].low <= 1 <= frame.bias[0].high
    if scale==1.:
        field=fields[objects[1][1]]
        assert -.1<leaves[1][0]<=field[0] and field[3]<=leaves[1][4]<.1


    # Conditional ray witness, not authorization to activate the writer.
    # Build candidate rows from the *same* admitted source and real packed
    # stream, changing only static cached jumps/matrices. The fields and
    # curves stay bound to the existing writer.
    prospective=_prospective_objects(source,packed_objects,"attached")
    packed_fields=b"".join(table.FIELD.pack(*row) for row in fields)
    I=sweep.Interval
    zero,one=I.point(0),I.point(1)
    ledger=affine.SweepWork.for_scene(len(objects),len(keys))
    x=0 if scale==1. else wire.fp32(-3.7)
    def leaf(direction,work=ledger):
        return sweep_frame.affected_leaf_span(prospective,packed_keys,packed_fields,1,0,0,
                        (I.point(x),zero,I.point(-2)),direction,
                        zero,16,work,ray_norm_lower=1)
    witness=leaf((zero,zero,one))
    assert (witness.object_index,witness.field_index,witness.action_ticks)==(1,objects[1][1],(0,0))
    assert ledger.chain_visits==2 and ledger.intervals==1
    assert all(v.low<=lo<=hi<=v.high for v,lo,hi in zip(witness.local_hit,
               fields[witness.field_index][:3],fields[witness.field_index][3:6],strict=True))
    assert witness.world_slab[0][0]<=x<=witness.world_slab[0][1]
    assert witness.reconstructed_position[0].low<=x<=witness.reconstructed_position[0].high
    if scale!=1.:
        assert x<leaves[1][0]  # Candidate support is not the old authored BVH.
    with pytest.raises(sweep_ray.RayProofIncomplete,match=r"object 1 at action ticks 0\.\.0: axis 0 local slab: .*denormal"):
        leaf((I(-1,1),zero,one))
    # Distinguish enclosure pessimism from the actual finite theorem
    # boundary. This finite binary32 direction explicitly has a preserved
    # subnormal component; z=1 supplies the correlated nonzero norm.
    with pytest.raises(sweep_ray.RayProofIncomplete,match=r"object 1 at action ticks 0\.\.0: axis 0 local slab: .*denormal"):
        leaf((I.point(sweep.f32_rational(1)),zero,one))
    with pytest.raises(affine.SweepIncomplete,match="shared work exhausted"):
        leaf((zero,zero,one),affine.SweepWork(1))

    # Exercise complete interval unions for this admitted graph's actual
    # compressed rows and decoded field bytes, but only geometrically:
    # these boxes are not injected into the ordinary archive or ray path.
    I=sweep.Interval
    work=affine.SweepWork.for_scene(len(objects),len(keys))
    certificates=[]
    for index,obj in enumerate(objects):
        f=fields[obj[1]]
        field=tuple(I(lo,hi) for lo,hi in zip(f[:3],f[3:6],strict=True))
        def prove(a,b):
            witness=sweep_frame.packed_frame(packed_objects,packed_keys,index,a,b)
            return affine.certify_preimage(witness.linear,witness.bias,field)
        plan=sweep_frame.packed_frame_sweep_plan(packed_objects,packed_keys,index,12000,work)
        assert plan.chain==((0,) if index==0 else (index,0))
        assert plan.key_ticks==(0,12000) and plan.key_records==2
        certificates.append(affine.swept_preimage(plan.object_index,plan.last,
                              plan.key_ticks,len(plan.chain),work,prove))
    assert work.intervals==9 and work.chain_visits==15
    assert work.remaining==64*(len(objects)+len(keys)+1)-(5+6)-(9+15)
    a,b=certificates[1:]
    assert all(max(x.low,y.low)<min(x.high,y.high) for x,y in zip(a,b,strict=True))
    tree=affine.packed_swept_tree(certificates)
    branches=_assert_packed_tree(tree,certificates)
    assert len(branches)==2*len(objects)-1
    if scale!=1:
        row=next(row for row in branches if row[-1]==1)
        extent=Fraction(fields[objects[1][1]][3])
        actual_scale=Fraction(wire.fp32(1/scale))
        assert Fraction(row[0])<=(-extent-1)/actual_scale
        assert (extent-1)/actual_scale<=Fraction(row[4])
    # The control still goes through the stock writer. Only directly tracked
    # cached identity words differ from the historical output as before.
    assert _embedded_scene(tmp_path/"stock-export/film.nwp")==tracked_identity_only(prior)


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
    prior,_=_legacy_table(source/"orb.nwgraph")
    assert _embedded_scene(tmp_path/"stock-export/film.nwp")==tracked_identity_only(prior)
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


@pytest.mark.parametrize("positions,camera,low_scale,budget,expected", (
    ((-10,10),0,1e-7,40,33),
    ((99900,100000,100100),100000,.001,60,35),
),ids=("astra-near","sol-distant"))
def test_varying_nonunit_scale_preserves_spatial_admission(
        tmp_path,portable_dxc,positions,camera,low_scale,budget,expected):
    def edit(doc,session):
        doc["bounds"].update(minimum=[camera-400,-6,-6],maximum=[camera+400,6,6])
        shot=doc["cameras"][0]["shots"][0]
        shot["position"][0]=camera
        shot["target"][0]=camera
        m=doc["objects"][0]["material"]
        doc["objects"]=[
            dict(id=f"scaled_{i}",geometry="sphere",material=m,transform=dict(position=[x,0,0]),tracks=[
                 dict(channel="transform.scale",keys=[dict(tick=0,value=[low_scale,1,1]),
                                                       dict(tick=12000,value=[1,1,1])])])
            for i,x in enumerate(positions)]
        settings=json.loads(session.node("film").params["production"][0])
        settings["rendering"]["resource_budget"]={"max_pixel_iterations":budget}
        assert session.set_parameter("film","production",[json.dumps(settings)]).valid
    source,target=_edited_scene(tmp_path,edit)
    objects,leaves,fields,keys=_scene_archive(tmp_path,source,target)
    prior,old_work=_legacy_table(source/"orb.nwgraph")
    assert _embedded_scene(tmp_path/"stock-export/film.nwp")==tracked_identity_only(prior)
    assert old_work["work_units"]==expected and old_work["work_limit"]==budget
    if camera:
        assert leaves[1][0]==99999.71875 and leaves[1][4]==100000.28125
    assert all(leaves[i][4]+16<leaves[i+1][0] for i in range(len(objects)-1))
    # Bound actual decoded diagonal transform at narrow, middle and wide
    # poses; the verifier above checks identical entire typed package data.
    for i,rec in enumerate(objects):
        x=rec[3]
        f=fields[rec[1]]
        for k in (0,1,6000,11999,12000):
            lo,hi=keys[rec[16]:rec[16]+2]
            alpha=wire.fp32(k/12000)
            scale=wire.fp32(lo[1]+wire.fp32((hi[1]-lo[1])*alpha))
            inv=wire.fp32(1/scale)
            translation=wire.fp32(inv*x)
            assert all(leaves[i][0] <= (f[j]+translation)/inv <= leaves[i][4] for j in (0,3))


def test_historical_direct_uses_unchanged_legacy_cached_policy(monkeypatch):
    author=nw20_composition.read(whole.compiler.load_graph(ROOT/"fixtures/whole_film/signal.nwgraph"))
    clip=author.clips[0]
    direct=whole.scene_program(clip,0,16,1)[0]
    monkeypatch.setattr(wire,"inverse_local",lambda *a: pytest.fail("historical path selected portable inverse"))
    assert whole.scene_program(clip,0,16,1)[0]==direct


def test_portable_tripod_rods_follow_animated_parent_with_exact_local_inverse(monkeypatch):
    graph = whole.compiler.load_graph(ROOT / "samples/theta/tripod_array.nwgraph")
    film_root = whole.compiler._reachable_shader_roots(graph)[0]
    film, _, _ = whole.nw13_film.admit_film(graph, film_root, portable_scene=True)
    objects = film[3].objects
    ids = {name: i for i, name in enumerate(objects)}
    geometry = {obj.geometry: 0 for obj in objects.values()}
    materials = {obj.material: 0 for obj in objects.values()}
    rods = [f"edge_{group}_{edge}" for group in range(3) for edge in ("01", "02")]

    def rows(y):
        changed = dict(objects)
        for name in rods:
            obj = objects[name]
            x, orig_y, z = obj.rotation
            assert x == 19.01280518072315 and orig_y == 0 and abs(z) == 147.93805631718644
            assert obj.scale == (1, 1, 1) and not obj.tracks
            changed[name] = replace(obj, rotation=(x, y, z))
        data, curves, _ = table._object_records(
            list(changed.values()), ids, materials, geometry, SimpleNamespace(objects=changed), portable=True)
        for name in rods:
            parent = ids[objects[name].parent]
            parent_row = table.OBJECT.unpack_from(data, parent * table.OBJECT.size)
            first, count = parent_row[14:16]
            assert count > 1 and parent_row[18] == table.NONE
            assert struct.pack("<16f", *parent_row[19:]) == IDENTITY_BYTES
            keys = [table.KEY.unpack_from(curves, (first + i) * table.KEY.size) for i in range(count)]
            assert keys[0][0] == 0 and keys[-1][0] > 0 and keys[0][1:4] != keys[-1][1:4]

            child_row = table.OBJECT.unpack_from(data, ids[name] * table.OBJECT.size)
            assert child_row[0] == child_row[18] == parent
            assert not any(child_row[i] for i in (13, 15, 17))
            expected = bytes(4) if y == 0 else struct.pack("<f", -math.sin(math.radians(y)))
            assert struct.pack("<f", child_row[21]) == expected
        return bytes(data), bytes(curves)

    angle = math.radians(147.93805631718644)
    host_cos = math.cos
    def alternate_cos(a):
        return math.nextafter(host_cos(a), math.inf) if abs(a) == angle else host_cos(a)
    for y in (0., 1e-14, -1e-14):
        expected = rows(y)
        with monkeypatch.context() as alternate:
            alternate.setattr(math, "cos", alternate_cos)
            assert rows(y) == expected


def test_live_segments_match_jump_and_only_narrow_after_contraction(monkeypatch):
    rx = scene.TypedTrack("transform.rotation", "vec3", (
        scene.TrackKey(0, (6,17,50)), scene.TrackKey(60, (9,58,40))))
    top = scene.SceneObject("top", "geom", "mat", None, position=(.7,.3,.2),
                            rotation=(0,5,46), scale=(.75,1.3,2.4))
    shared = replace(top,id="shared",parent="top",rotation=(0,33,34),scale=(-1.5,2,.75))
    moving = replace(top,id="moving",parent="shared",tracks={"transform.rotation":rx})
    anchor = replace(top,id="anchor",parent="moving",rotation=(0,33,34))
    child = replace(shared,id="child",parent="anchor")
    second = replace(moving,id="second",parent="child")
    peer = replace(shared,id="peer",parent="shared")
    tiny = scene.SceneObject("tiny","geom","mat","second",rotation=(1e-18,0,0))
    objects = (tiny,second,child,peer,anchor,moving,shared,top)
    local = lambda obj: wire.inverse_local(*obj.local_components(0))
    object_map = lambda items: SimpleNamespace(objects={obj.id:obj for obj in items})
    src = object_map(objects)
    baseline = wire.portable_live_segments(src)
    child_precise = wire.compose(local(child),local(anchor))
    assert baseline["tiny"][0] == "second" and baseline["tiny"][1][1][2] > 0
    assert "moving" not in baseline and "second" not in baseline
    assert baseline["anchor"] == ("moving",wire._pack_matrix(local(anchor)))
    assert baseline["child"] == ("moving",wire._pack_matrix(child_precise))
    premature = tuple(tuple(wire.Decimal.from_float(x) for x in row) for row in baseline["anchor"][1])
    assert wire._pack_matrix(wire.compose(local(child),premature)) != baseline["child"][1]
    assert baseline["shared"] == (None,wire._pack_matrix(wire.compose(local(shared),local(top))))
    assert baseline["top"] == (None,wire._pack_matrix(local(top)))
    assert wire.cached(src) == {"peer":baseline["peer"][1]}
    assert baseline["peer"][0] is None
    math_host = {name:getattr(math,name) for name in ("sin","cos","sqrt","hypot")}
    for direction in (math.inf,-math.inf):
        with monkeypatch.context() as patch:
            for name,original in math_host.items():
                def nudge(*args, original=original):
                    out=original(*args)
                    return math.nextafter(out,direction) if out and math.isfinite(out) else out
                patch.setattr(math,name,nudge)
            assert wire.portable_live_segments(object_map(reversed(objects))) == baseline



@pytest.mark.parametrize(("yaw", "lane02"), (
    (0.0, "00000000"), (2**-50, "35fa8ea3"), (-2**-50, "35fa8e23"),
), ids=("authored-zero", "positive-yaw", "negative-yaw"))
def test_tripod_edges_stop_at_the_tracked_tetrahedron(yaw, lane02):
    # #119 4a15814ba98d67e45b83f4a6fdcb137251272d17
    # samples/theta/tripod_array.nwgraph blob 50abff5958e5b1b177579b48ece271b7f14db822.
    # Only the three rotation-tracked parents and their two implicated edges.
    parents = (
        ("tetra_0", (0, .24, .3), 1.24, (15, 103, 175), "gold"),
        ("tetra_1", (-1.55, .24, 1.25), .75, (49, 137, 209), "edge"),
        ("tetra_2", (1.6, .24, 1.48), .78, (83, 171, 243), "edge"),
    )
    # Independent stock Linux NFS1 (SHA256 7b06d600791ef4b63dc621a3947ff134
    # 9dd86375650fb46c20e2c712c89fa07f), rows 1/8/15 and 2/9/16, bytes
    # 76:140 of each row. Windows differed only at word 21 in these rows.
    edges = (
        ("01", .285, -147.93805631718644,
         "1af458bfdbe407bf00000000a012a33efa7a003f281e4dbf91cca63e116eb2bd"
         "fa1531bea65b8d3ebc08723f2ea129be0000000000000000000000000000803f"),
        ("02", -.285, 147.93805631718644,
         "1af458bfdbe4073f00000000a012a3befa7a00bf281e4dbf91cca63e116eb2bd"
         "fa15313ea65b8d3ebc08723f2ea129be0000000000000000000000000000803f"),
    )
    objects, expected = {}, {}
    for i, (parent, position, scale, angles, material) in enumerate(parents):
        rotation = scene.TypedTrack("transform.rotation", "vec3", (
            scene.TrackKey(0, (-5, angles[0], 0), "smoothstep"),
            scene.TrackKey(333913, (12, angles[1], 8), "smoothstep"),
            scene.TrackKey(667826, (10, angles[2], -3), "smoothstep"),
        ))
        objects[parent] = scene.SceneObject(parent, "tetra_anchor", "gold", None,
            position=position, scale=(scale,)*3, tracks={rotation.channel: rotation})
        for suffix, x, roll, hex_matrix in edges:
            name = f"edge_{i}_{suffix}"
            objects[name] = scene.SceneObject(name, name + "_rod", material, parent,
                position=(x, .145, .185), rotation=(19.01280518072315, yaw, roll))
            # For these unit-scale children inverse[0,2] = -sin(yaw).
            # Both signed controls are smaller than the historical residue.
            stock = bytes.fromhex(hex_matrix)
            expected[name] = parent, stock[:8] + bytes.fromhex(lane02) + stock[12:]

    actual = wire.portable_live_segments(SimpleNamespace(objects=objects))
    assert actual.keys() == expected.keys()  # No directly tracked row is a segment.
    for name, (jump, matrix) in actual.items():
        assert jump == expected[name][0], name
        assert struct.pack("<16f", *(x for row in matrix for x in row)) == expected[name][1], name


def test_sweep_binary32_narrows_rational_without_binary64_midpoint_alias():
    mid = 1+Fraction(1,1<<24)
    above = mid+Fraction(1,1<<80)
    below = mid-Fraction(1,1<<80)
    assert float(above) == float(mid) == float(below)
    assert sweep.f32_bits(mid) == sweep.f32_bits(below) == 0x3f800000
    assert sweep.f32_bits(above) == 0x3f800001
    assert sweep.f32_bits(-above) == 0xbf800001
    assert sweep.f32_bits(-above,"down") == 0xbf800001
    assert sweep.f32_bits(-above,"up") == 0xbf800000
    for bits in (0x00000000,0x00000001,0x007fffff,0x00800000,0x7f7fffff,
                 0x80000001,0x807fffff,0x80800000,0xff7fffff):
        value=sweep.f32_rational(bits)
        assert [sweep.f32_bits(value,mode) for mode in ("nearest","down","up")] == [bits]*3
    tiny=Fraction(1,1<<150)
    assert sweep.f32_bits(tiny) == sweep.f32_bits(-tiny) == 0
    assert sweep.f32_bits(tiny,"up") == 1
    assert sweep.f32_bits(-tiny,"down") == 0x80000001
    with pytest.raises(ValueError,match="nonfinite"):
        sweep.f32_bits(sweep.f32_rational(0x7f7fffff)+1,"up")


def _assert_packed_tree(tree,certificates):
    # Use the actual NFS1 branch representation and check every skip link,
    # leaf enclosure, and subtree hull after packing and independent decode.
    rows=list(table.BRANCH.iter_unpack(b"".join(
        table.BRANCH.pack(*row) for row in table.flatten(tree))))
    assert rows[0][3]==len(rows)
    leaves=set()
    for i,row in enumerate(rows):
        low,end,high,leaf=row[:3],row[3],row[4:7],row[7]
        if leaf!=table.NONE:
            assert leaf not in leaves and end==i+1
            leaves.add(leaf)
            for a,b,v in zip(low,high,certificates[leaf],strict=True):
                assert a<=v.low<=v.high<=b
                assert Fraction(a)==sweep.f32_rational(sweep.f32_bits(v.low,"down"))
                assert Fraction(b)==sweep.f32_rational(sweep.f32_bits(v.high,"up"))
        else:
            left=rows[i+1]
            assert i+1<left[3]<end
            right=rows[left[3]]
            assert right[3]==end
            assert low==tuple(map(min,zip(left[:3],right[:3],strict=True)))
            assert high==tuple(map(max,zip(left[4:7],right[4:7],strict=True)))
    assert leaves==set(range(len(certificates)))
    return rows


@pytest.mark.parametrize("kind,order",[
    ("sum",[2,0,1]),("center-extent",[1,2,0]),("subtract-extent",[1,2,0]),
])
def test_sweep_tree_uses_the_existing_binary64_median_ties(monkeypatch,kind,order):
    I=sweep.Interval
    p=I.point
    z,h,t=p(0),1<<30,Fraction(1,1<<24)
    if kind=="sum":
        leaves=((I(t,h),z,z),(I(0,h),z,z),(p(-1),z,z))
    elif kind=="center-extent":
        leaves=((I(0,h),z,z),(z,I(t,h),z),(z,z,z))
    else:
        leaves=((p(h),p(h),z),(p(-t),z,z),(z,p(-2*t),z))
    # Each fixture changes preorder if exact-real arithmetic replaces one
    # of the ordinary writer's IEEE rounded operations. Verify the complete
    # wire result against the unchanged writer, not a second local clone.
    boxes=tuple((tuple(float(i.low) for i in v),tuple(float(i.high) for i in v))
                for v in leaves)
    monkeypatch.setattr(whole.nw13_film,"_swept_candidate_bounds",lambda *_: iter(boxes))
    baseline=whole.nw13_film._bounds_tree(None,None,0,portable=True)
    with monkeypatch.context() as m:
        def no_host(*_):
            pytest.fail("median proof consulted host libm")
        for name in ("sin","cos","sqrt","hypot","nextafter"):
            m.setattr(math,name,no_host)
        tree=affine.packed_swept_tree(leaves)
    rows=_assert_packed_tree(tree,leaves)
    assert [row[-1] for row in rows if row[-1]!=table.NONE]==order
    raw=lambda values:b"".join(table.BRANCH.pack(*row) for row in values)
    assert raw(rows)==raw(table.flatten(baseline))


def test_sweep_tree_rounds_outward_once_and_refuses_unproved_boxes():
    I=sweep.Interval
    tiny=Fraction(1,1<<150)
    half=1+Fraction(1,1<<24)
    leaves=((I(half,half),I(-tiny,tiny),I.point(-0.)),
            (I(-half,-half),I(0,tiny),I.point(0)))
    rows=_assert_packed_tree(affine.packed_swept_tree(leaves),leaves)
    assert rows[0][0]==-wire.fp32(1+2**-23) and rows[0][4]==wire.fp32(1+2**-23)
    assert rows[0][1]==-2**-149 and rows[0][5]==2**-149
    for row in rows:
        assert struct.pack("<ff",row[2],row[6])==bytes(8)
    with pytest.raises(affine.SweepIncomplete,match="object 1: missing certified sweep box"):
        affine.packed_swept_tree((leaves[0],None))
    with pytest.raises(ValueError,match="nonfinite portable binary32"):
        affine.packed_swept_tree(((I.point(2**128),I.point(0),I.point(0)),))


def test_sweep_binary64_rounds_signed_ties_and_underflow_without_host_cast():
    r=sweep.rn_binary64
    step=Fraction(1,1<<52)
    below=1+step/2-Fraction(1,1<<112)
    above=1+step/2+Fraction(1,1<<112)
    assert r(below)==r(1+step/2)==1
    assert r(above)==1+step
    assert r(-above)==-(1+step)
    assert r(1+3*step/2)==1+2*step
    tiny=Fraction(1,1<<1074)
    assert r(tiny/2)==0 and r(3*tiny/2)==2*tiny
    with pytest.raises(ValueError,match="nonfinite portable binary64"):
        r(2**1024)


def test_sweep_intervals_enclose_wide_domains_and_preserve_exact_cancellation(monkeypatch):
    I=sweep.Interval
    with monkeypatch.context() as patch:
        def no_host(*args):
            pytest.fail("authoring proof used host libm")
        for name in ("sin","cos","sqrt","hypot"):
            patch.setattr(math,name,no_host)
        positive=I.point(Fraction(1,3))
        negative=I.point(Fraction(-1,3))
        root=I.point(2).sqrt()
        assert root.low**2 < 2 < root.high**2
        assert root.high-root.low == Fraction(1,1<<127)
        assert I.point(4).sqrt() == I.point(2)
        assert I.point(0).sqrt() == I.point(0)
        assert I.point(33554432)+I.point(-33554432) == I.point(0)
        assert I(-2,3)*I(-5,7) == I(-15,21)
        assert I(-3,6)/I(1,2) == I(-3,6)
        for bound,expected in ((positive,Fraction(1,3)),(negative,Fraction(-1,3))):
            assert bound.low < expected < bound.high
            assert bound.low.denominator.bit_count() == bound.high.denominator.bit_count() == 1
            lo=sweep.f32_rational(sweep.f32_bits(bound.low,"down"))
            hi=sweep.f32_rational(sweep.f32_bits(bound.high,"up"))
            assert lo < expected < hi
    with pytest.raises(ValueError,match="divisor includes zero"):
        I.point(1)/I(-1,0)
    with pytest.raises(ValueError,match="includes negatives"):
        I(-1,4).sqrt()


def test_sweep_affine_certifies_rotated_corners_and_exact_control():
    I=sweep.Interval
    # A packed nonuniform inverse has an offset that does not round-trip to
    # the authored object's world position. Use the actual serialized wire.
    a=sweep.f32_rational(0x3e8a60dd)
    assert a == Fraction(struct.unpack("<f",struct.pack("<I",0x3e8a60dd))[0])
    z=I.point(0)
    one=I.point(1)
    mat=((I.point(a),z,z),(z,one,z),(z,z,one))
    local=(I(Fraction(-1,8),Fraction(1,8)),)*3
    proof=affine.certify_preimage(mat,(one,z,z),local)
    assert proof is not None
    assert set(proof.methods) == {"residual","determinant"}
    assert proof.bounds[0].low <= (Fraction(-1,8)-1)/a
    assert proof.bounds[0].high >= (Fraction(1,8)-1)/a
    lo,hi=proof.wire_bounds()
    assert lo[0] <= proof.bounds[0].low <= proof.bounds[0].high <= hi[0] < -3
    assert proof.bounds[1:] == local[1:]
    exact=affine.certify_preimage(((one,z,z),(z,one,z),(z,z,one)),(z,z,z),local)
    assert exact.bounds == local
    assert exact.wire_bounds() == ((-.125,)*3,(.125,)*3)

    a,b,c=Fraction(-2),Fraction(3,8),Fraction(-5,4)
    d,e,f=Fraction(1,8),Fraction(3,2),Fraction(5,4)
    g,h,i=Fraction(1,4),Fraction(2),Fraction(-3)
    transform=((a,b,c),(d,e,f),(g,h,i))
    packed_transform=tuple(tuple(I.point(v) for v in row) for row in transform)
    support=(I(-3,4),I(-1,1),I(-2,3))
    offset=(Fraction(-3,4),Fraction(1,8),Fraction(7))
    proof=affine.certify_preimage(packed_transform,tuple(map(I.point,offset)),support)
    assert proof is not None
    rows=wire._inverse3(transform)
    common=product(*[(v.low,v.high) for v in support])
    for corner in common:
        expected=[sum(k*(v-off) for k,v,off in zip(row,corner,offset,strict=True)) for row in rows]
        assert all(bound.low <= value <= bound.high for bound,value in zip(proof.bounds,expected,strict=True))


@pytest.mark.parametrize("step",[-1,0,1])
def test_sweep_affine_near_rho_determinant_fallback_retains_both_extrema(step):
    I=sweep.Interval
    z=I.point(0)
    one=I.point(1)
    width=1+Fraction(step,1<<53)
    proof=affine.certify_preimage(((one,I(-width,width),z),(z,one,z),(z,z,one)),
                                 (z,z,z),(I(-1,1),)*3)
    assert proof is not None and proof.residual_norm == width and proof.determinant == one
    assert proof.methods == (("residual","determinant") if step<0 else ("determinant",))
    assert proof.bounds == (I(-(1+width),1+width),I(-1,1),I(-1,1))


def test_sweep_affine_fail_closed_and_norm_certificate_threshold():
    I=sweep.Interval
    one=I.point(1)
    z=I.point(0)
    # This interval matrix deliberately drops the correlation along a valid
    # sampled family: no interval-only residual or determinant may certify it.
    diagonal=I(0,2)
    mat=((diagonal,z,z),(z,diagonal,z),(z,z,one))
    local=(I(-1,1),)*3
    assert affine.certify_preimage(mat,(z,z,z),local) is None
    assert affine.certify_preimage(mat,(z,z,z),local,exact_inverse_norm=2,rounded_error_norm=Fraction(1,2)) is None
    # A genuine independently proved norm for a tighter underlying family
    # can certify despite dependency loss in the coarser interval matrix.
    # The exact base is identity and the admitted rounding/error witness
    # bounds each sampled diagonal perturbation by 1/4.
    def valid_source(k):
        return ((k,0,0),(0,2-k,0),(0,0,1))
    proof=affine.certify_preimage(mat,(z,z,z),local,exact_inverse_norm=1,rounded_error_norm=Fraction(1,4))
    assert proof.methods == ("inverse_norm",)
    assert proof.bounds == (I(Fraction(-4,3),Fraction(4,3)),)*3
    for k in (Fraction(3,4),Fraction(5,4)):
        rows=wire._inverse3(valid_source(k))
        for corner in product((-1,1),repeat=3):
            assert all(bound.low <= sum(row[j]*corner[j] for j in range(3)) <= bound.high
                       for bound,row in zip(proof.bounds,rows,strict=True))
    with pytest.raises(ValueError,match="lacks rounding error"):
        affine.certify_preimage(mat,(z,z,z),local,exact_inverse_norm=1)


def test_live_segments_isolated_overlap_requires_exact_signed_bytes():
    obj=scene.SceneObject("root","geom","mat",None)
    src=SimpleNamespace(objects={obj.id:obj})
    proof=wire.portable_live_segments(src)
    rows=list(proof[obj.id][1])
    rows[0]=(rows[0][0],-0.,*rows[0][2:])
    src.film_portable_transforms={obj.id:tuple(rows)}
    # Tuple float equality would falsely describe these two rows as identical.
    assert proof[obj.id][1]==tuple(rows)
    with pytest.raises(ValueError,match="isolated and live portable transforms disagree"):
        wire.portable_live_segments(src)


def test_sweep_proof_work_is_key_sized_and_checks_each_boundary():
    I=sweep.Interval
    z=I.point(0)
    one=I.point(1)
    mat=((one,z,z),(z,one,z),(z,z,one))
    visited=[]
    def candidate(a,b):
        visited.append((a,b))
        if (a,b)==(2,7):
            return None
        return affine.certify_preimage(mat,(z,z,z),(I(a,b),I(-1,1),I(0,0)))
    end=(1<<32)-1
    work=affine.SweepWork.for_scene(3,5)
    result=affine.swept_preimage("edge",end,[1,1,8,end],3,work,candidate)
    assert result==(I(0,end),I(-1,1),I(0,0))
    assert visited==[(0,0),(1,1),(2,7),(2,4),(5,7),(8,8),(9,end-1),(end,end)]
    assert work.intervals==8 and work.chain_visits==24
    assert work.remaining==64*(3+5+1)-32


def test_packed_frame_partition_follows_cached_jumps_and_shares_record_budget():
    none=table.NONE
    identity=struct.unpack("<16f",IDENTITY_BYTES)
    def row(parent=none,jump=none,tracks=(0,0,0,0,0,0)):
        return table.OBJECT.pack(parent,0,0,0.,0.,0.,0.,0.,0.,1.,1.,1.,
                                 *tracks,jump,*identity)
    root=row(tracks=(0,4,0,0,0,0))
    unrelated=row(tracks=(6,1,0,0,0,0))
    tracked=row(parent=0,jump=1,tracks=(2,4,1,3,0,0))
    cached=row(parent=1,jump=2)
    objects=root+unrelated+tracked+cached
    key_list=((0,0,0,0,0),(1,1,0,0,1),(1,2,0,0,2),
              (7,3,0,0,0),(9,4,0,0,0),(11,5,0,0,0),(333,6,0,0,0))
    keys=b"".join(table.KEY.pack(*entry) for entry in key_list)
    work=affine.SweepWork(64)
    plan=sweep_frame.packed_frame_sweep_plan(objects,keys,3,8,work)
    assert (plan.object_index,plan.last,plan.chain,plan.key_ticks,plan.key_records)==(
        3,8,(3,2,0),(0,1,7),6)
    assert (work.remaining,work.intervals,work.chain_visits)==(55,0,0)
    # The independent track interpreter in the packed frame accepts every
    # resulting span. At an interior STEP cut, tick itself keeps the old
    # root offset, while the next tick uses the later duplicate.
    calls=[]
    def certify(a,b):
        calls.append((a,b))
        packed=sweep_frame.packed_frame(objects,keys,3,a,b)
        assert packed.visits==3
        return affine.certify_preimage(packed.linear,packed.bias,(sweep_ray.ZERO,)*3)
    result=affine.swept_preimage(plan.object_index,plan.last,plan.key_ticks,
                                len(plan.chain),work,certify)
    assert result is not None
    assert calls==[(0,0),(1,1),(2,6),(7,7),(8,8)]
    assert (work.remaining,work.intervals,work.chain_visits)==(35,5,15)
    assert sweep_frame.packed_frame(objects,keys,0,1,1).bias[0]==sweep_ray.ZERO
    assert sweep_frame.packed_frame(objects,keys,0,2,2).bias[0].high<-1
    with pytest.raises(sweep_ray.RayProofIncomplete,match="track boundary"):
        sweep_frame.packed_frame(objects,keys,3,1,2)
    large=affine.SweepWork(9)
    wide=sweep_frame.packed_frame_sweep_plan(objects,keys,3,(1<<32)-1,large)
    assert wide.key_ticks==(0,1,7,9,11) and large.remaining==0
    with pytest.raises(affine.SweepIncomplete,match="incomplete packed partition"):
        sweep_frame.packed_frame_sweep_plan(objects,keys,3,8,affine.SweepWork(8))
    with pytest.raises(ValueError,match="invalid admitted packed frame chain"):
        sweep_frame.packed_frame_sweep_plan(objects[:-table.OBJECT.size]+row(jump=3),keys,3,8,
                                           affine.SweepWork(64))
    with pytest.raises(ValueError,match="packed frame key range"):
        sweep_frame.packed_frame_sweep_plan(objects,keys[:5*table.KEY.size],3,8,affine.SweepWork(64))


def test_sweep_proof_stops_at_bound_or_unproved_singleton():
    tried=[]
    def incomplete(a,b):
        tried.append((a,b))
        return None
    work=affine.SweepWork(7)
    with pytest.raises(affine.SweepIncomplete,match=r"prop at ticks 0\.\.7.*work exhausted"):
        affine.swept_preimage("prop",15,[],3,work,incomplete)
    assert tried==[(0,15)]
    with pytest.raises(affine.SweepIncomplete,match=r"prop at ticks 0\.\.0.*no enclosing certificate"):
        affine.swept_preimage("prop",0,[],1,affine.SweepWork.for_scene(1,0),incomplete)


def test_admitted_rotated_ray_cancellation_needs_rounded_enclosure(tmp_path,portable_dxc):
    # Supplemental #134 witness: exercise real graph admission and NFS bytes,
    # then compare explicit, permitted f32 arms. It is not a GPU execution
    # claim and does not say the existing padded stock leaf misses this ray.
    y=8388608
    origin=(.25,y,-1.)
    direction=(0.,0.,1.)
    def edit(doc,session):
        doc["bounds"].update(minimum=[-6,-6,-6],maximum=[6,y+4,6])
        shot=doc["cameras"][0]["shots"][0]
        shot.update(position=list(origin),target=[.25,y,0.])
        material=doc["objects"][0]["material"]
        doc["objects"]=[
            dict(id="tracked",geometry="sphere",material=material,tracks=[
                dict(channel="transform.position",keys=[dict(tick=0,value=[0,0,0]),
                                                        dict(tick=12000,value=[0,0,0])])]),
            dict(id="rotated",geometry="sphere",material=material,parent="tracked",
                 transform=dict(position=[0,y,0],rotation=[0,0,45])),
        ]
        config=json.loads(session.node("film").params["production"][0])
        config["rendering"].update(epsilon=.0001)
        assert session.set_parameter("film","production",[json.dumps(config)]).valid
        assert session.set_parameter("sphere","radius",["0.125"]).valid
    src,target=_edited_scene(tmp_path,edit)
    objects,leaves,fields,_=_scene_archive(tmp_path,src,target)
    assert objects[1][18]==0 and leaves[1][0]<=origin[0]<=leaves[1][4]
    inv=decoded_affine(objects[1][19:])
    c=wire.fp32(.7071067690849304)
    assert inv[:3]==((c,c,0.,-5931641.5),(-c,c,0.,-5931641.5),(0.,0.,1.,0.))
    field=fields[objects[1][1]]
    assert field[3]==.12540000677108765
    I=sweep.Interval
    rows=tuple(tuple(map(I.point,row[:3])) for row in inv[:3])
    offsets=tuple(I.point(row[3]) for row in inv[:3])
    packed=tuple(I(a,b) for a,b in zip(field[:3],field[3:6],strict=True))
    geometric=affine.certify_preimage(rows,offsets,packed)
    assert geometric.wire_bounds()[1][0]<origin[0]

    fp32=wire.fp32
    def split(row,point):
        terms=[fp32(a*b) for a,b in zip(row,point,strict=True)]
        return fp32(fp32(fp32(terms[0]+terms[1])+terms[2])+terms[3])
    def fused(row,point):
        exact=sum(Fraction(a)*Fraction(b) for a,b in zip(row,point,strict=True))
        return sweep.stored_f32(exact,"nearest")
    local=tuple(split(row,(*origin,1.)) for row in inv[:3])
    assert local==(0.,0.,-1.)                          # Split dot permits the hit.
    fused_local=tuple(fused(row,(*origin,1.)) for row in inv[:3])
    assert fused_local[0]!=0. and fused_local[1]!=0.      # Some fused evaluations don't.
    assert tuple(split(row,(*direction,0.)) for row in inv[:3])==direction
    t=fp32(field[2]-local[2])
    d=abs(fp32(abs(fp32(local[2]+t))-.125))
    t=fp32(t+fp32(d*field[6]))
    p_z=fp32(local[2]+t)
    assert t==.8749799728393555 and abs(p_z+.125)<=fp32(.0001)

    ray=sweep_ray.roundoff_for_candidate(rows,offsets,tuple(map(I.point,origin)),
                                        tuple(map(I.point,direction)),I.point(1),16,I.point(.1))
    image=tuple(I(a-e,b+e) for a,b,e in zip(field[:3],field[3:6],ray.local_sample_error,strict=True))
    proof=affine.certify_preimage(rows,offsets,image)
    x=(Fraction(.25),Fraction(y),Fraction(p_z))
    lo,hi=proof.wire_bounds()
    assert all(a<=v<=b for a,v,b in zip(lo,x,hi,strict=True))
    assert 0<ray.local_sample_error[0]<10 and 0<ray.local_sample_error[1]<10
    assert ray.local_sample_error[2]<Fraction(1,1000)
    for i,local_arm in enumerate(zip(local,fused_local,strict=True)):
        ideal=sum(Fraction(a)*Fraction(v) for a,v in zip(inv[i],(*origin,1.),strict=True))
        doc=sweep_ray.enclosed_dot(rows[i],tuple(map(I.point,origin)),offsets[i])
        for result in local_arm:
            assert doc.actual.low<=result<=doc.actual.high and abs(Fraction(result)-ideal)<=doc.error


def test_sweep_roundoff_models_start_shortfall_and_tiny_zero_axis():
    I=sweep.Interval
    a=wire.fp32(1/3.7)
    norms=I.point(a)
    direction=(I.point(1),I.point(0),I.point(0))
    mat=((norms,I.point(0),I.point(0)),(I.point(0),I.point(1),I.point(0)),(I.point(0),I.point(0),I.point(1)))
    offset=(I.point(1),I.point(0),I.point(0))
    origin=(I.point(-4),I.point(0),I.point(0))
    start=next(wire.fp32(n/1000) for n in range(1,1000)
               if wire.fp32(wire.fp32(wire.fp32(n/1000)*a)/a)<wire.fp32(n/1000))
    local_t=wire.fp32(start*a)
    observed_s=wire.fp32(local_t/a)
    proof=sweep_ray.roundoff_for_candidate(mat,offset,origin,direction,norms,16,I.point(start))
    assert 0<Fraction(start)-Fraction(observed_s)<=proof.begin_shortfall
    exact_sample=Fraction(a)*(Fraction(-4)+Fraction(observed_s))+1
    split_sample=wire.fp32(wire.fp32(wire.fp32(a*-4)+1)+local_t)
    fused_sample=sweep.stored_f32(Fraction(a)*Fraction(-4)+1+Fraction(local_t),"nearest")
    for result in (split_sample,fused_sample):
        assert abs(Fraction(result)-exact_sample)<=proof.local_sample_error[0]
    dot=sweep_ray.enclosed_dot((I.point(1),I.point(0),I.point(0)),origin)
    assert dot.actual==I.point(-4) and dot.error==0
    not_exact=sweep_ray.enclosed_dot((I.point(1),),(I.point(1),),
                                     I.point(sweep.f32_rational(1)))
    assert not_exact.error>0 and not_exact.actual.low<=1<=not_exact.actual.high
    tiny=sweep.f32_rational(1)
    assert sweep_ray.zero_axis_margin(I.point(.25),I.point(tiny),16)==16*tiny
    assert sweep_ray.zero_axis_margin(I.point(tiny),I.point(tiny),16)==17*tiny
    assert sweep_ray.zero_axis_margin(I.point(1),I.point(1),16)==0
    assert sweep_ray.enclosed_dot((I.point(1),),(I.point(tiny),)).actual.low<=0
    with pytest.raises(sweep_ray.RayProofIncomplete,match="scale and finite reciprocal"):
        sweep_ray.roundoff_for_candidate(mat,offset,origin,direction,I.point(tiny),16,I.point(start))


@pytest.mark.parametrize("factor",(4,6),ids=("shadow","reflection"))
def test_sweep_roundoff_uses_reconstructed_origins_for_secondary_rays(factor):
    I=sweep.Interval
    point=(-.12502002716064453,8388608.,.25)
    r=(wire.fp32(.1),-1.,wire.fp32(.33))
    epsilon=wire.fp32(.0001)
    origins=sweep_ray.secondary_origins(tuple(map(I.point,point)),tuple(map(I.point,r)),I.point(epsilon),factor)
    f=wire.fp32
    for p,d,out in zip(point,r,origins,strict=True):
        values=(f(p+f(f(factor*epsilon)*d)),f(p+f(f(factor*d)*epsilon)),
                f(p+f(f(epsilon*d)*factor)),f(p+factor*epsilon*d))
        assert all(out.low<=x<=out.high for x in values)


def test_packed_frame_encloses_animated_shader_and_respects_packed_key_boundaries(tmp_path,portable_dxc,monkeypatch):
    def edit(doc,session):
        mat=doc["objects"][0]["material"]
        doc["objects"]=[
            dict(id="animated",geometry="sphere",material=mat,tracks=[
                dict(channel="transform.position",keys=[dict(tick=0,value=[0,0,0]),
                       dict(tick=6000,value=[1,-.25,0],interpolation="step"),
                       dict(tick=12000,value=[0,.5,0])]),
                dict(channel="transform.rotation",keys=[dict(tick=0,value=[3,0,-12]),
                       dict(tick=12000,value=[9,7,48],interpolation="smoothstep")]),
                dict(channel="transform.scale",keys=[dict(tick=0,value=[2,1.5,1]),
                       dict(tick=12000,value=[1.25,1.1,1])]),
            ]),
            dict(id="live_child",geometry="sphere",material=mat,parent="animated",
                 transform=dict(position=[.6,-.5,.1],scale=[-1.25,1,1],rotation=[0,11,0])),
        ]
    source,target=_edited_scene(tmp_path,edit)
    rows,_,_,keys=_scene_archive(tmp_path,source,target)
    objects=b"".join(table.OBJECT.pack(*r) for r in rows)
    packed_keys=b"".join(table.KEY.pack(*r) for r in keys)
    fp=wire.fp32
    I=sweep.Interval
    with pytest.raises(sweep_ray.RayProofIncomplete,match="track boundary"):
        sweep_frame.packed_frame(objects,packed_keys,1,5999,6001)
    actual_static=decoded_affine(rows[1][19:])

    def track(channel,tick):
        i=12+channel*2
        a,count=rows[0][i:i+2]
        clip=keys[a:a+count]
        if tick<=clip[0][0]:return clip[0][1:4]
        if tick>=clip[-1][0]:return clip[-1][1:4]
        j=next(j for j,k in enumerate(clip) if k[0]>=tick)
        l,r=clip[j-1:j+1]
        if r[4]==1:return l[1:4]
        u=fp(fp(tick-l[0])/fp(r[0]-l[0]))
        if r[4]==2:u=fp(fp(u*u)*fp(3-fp(2*u)))
        return tuple(fp(x+fp(fp(y-x)*u)) for x,y in zip(l[1:4],r[1:4],strict=True))

    def local(tick):
        p,angles,k=(track(ch,tick) for ch in range(3))
        phase=[fp(-v*fp(math.pi/180)) for v in angles]
        cos=[fp(math.cos(t)) for t in phase]
        sin=[fp(math.sin(t)) for t in phase]
        cols=[]
        for i in range(3):
            v=[float(i==j) for j in range(3)]
            for a in (2,1,0):
                j,j2=(a+1)%3,(a+2)%3
                v[j],v[j2]=(fp(fp(cos[a]*v[j])-fp(sin[a]*v[j2])),
                            fp(fp(sin[a]*v[j])+fp(cos[a]*v[j2])))
            cols.append(tuple(fp(v[j]/k[j]) for j in range(3)))
        return tuple((*r,-dot(r,p)) for r in zip(*cols,strict=True))+((0.,0.,0.,1.),)

    def dot(v,w):
        out=0.
        for x,y in zip(v,w,strict=True):
            out=fp(out+fp(x*y))
        return out

    check=[]
    groups=[(0,0),(1,5999),(6000,6000),(6001,11999),(12000,12000)]
    for a,b in groups:
        for tick in sorted({a,(a+b)//2,b}):
            kernel=local(tick)
            composed=[tuple(dot(r,c) for c in zip(*kernel)) for r in actual_static[:3]]
            vector=(.3,.4,fp(math.sqrt(.75)))
            raw=[dot(r[:3],vector) for r in composed]
            scale=fp(math.sqrt(dot(raw,raw)))
            check.append((a,b,composed,tuple(map(I.point,vector)),scale))
    assert track(0,6000)==(0.,0.,0.)
    assert track(0,6001)[0]>.999
    def forbidden(*args):
        pytest.fail("packed certificate used host libm")
    with monkeypatch.context() as patch:
        for name in ("sin","cos","sqrt","hypot"):
            patch.setattr(math,name,forbidden)
        for a,b,composed,vector,scale in check:
            frame=sweep_frame.packed_frame(objects,packed_keys,1,a,b)
            assert frame.visits==2
            assert all(i.low<=value<=i.high for r,c in zip(frame.rows,composed,strict=True)
                       for i,value in zip(r,c,strict=True))
            norm=sweep_frame.positive_raw_length(frame,vector)
            assert norm.low<=scale<=norm.high


def test_packed_scale_lower_proof_requires_ray_reach_when_component_box_includes_zero():
    I=sweep.Interval
    z=I.point(0)
    one=I.point(1)
    f=sweep_frame.FrameEnclosure(((one,z,z,z),(z,one,z,z),(z,z,one,z)),1)
    cube=(I(-1,1),)*3
    with pytest.raises(sweep_ray.RayProofIncomplete,match="positive raw length"):
        sweep_frame.positive_raw_length(f,cube)
    length=sweep_frame.positive_raw_length(f,cube,ray_length_lower=1)
    assert Fraction(1,2)<length.low<=1<=length.high<2


def _reciprocal_arms(d):
    # Independent finite IEEE witnesses: direct division, and a rounded
    # reciprocal or either binary32 neighbor followed by a multiply.
    bits=struct.unpack("<I",struct.pack("<f",1/d))[0]
    return (None,*[struct.unpack("<f",struct.pack("<I",b))[0] for b in (bits-1,bits,bits+1)])


@pytest.mark.parametrize("direction",(1.,-.5,.13,-.13,2.**-100,-2.**-100))
def test_signed_outer_slab_prunes_with_shared_rounded_start(direction):
    I=sweep.Interval
    d=wire.fp32(direction)
    o=wire.fp32(.17)
    near=Fraction(149,100)
    begin=Fraction(3,2) # The actual local-to-world result may undershoot this.
    end=4
    exact=Fraction(o)+Fraction(d)*near
    low,high=sweep_slab.certify_world_axis(I.point(exact),I.point(o),I.point(d),end,begin-near)
    f=wire.fp32
    for reciprocal in _reciprocal_arms(d):
        a,b=[f(f(v-o)/d) if reciprocal is None else f(f(v-o)*reciprocal) for v in (low,high)]
        assert min(a,b)<=begin<=max(a,b)


@pytest.mark.parametrize("direction",(.13,-.13,1.,-1.,2.**-100,-2.**-100))
def test_signed_local_slab_support_contains_split_and_fused_boundary_samples(direction):
    I=sweep.Interval
    d=wire.fp32(direction)
    o=wire.fp32(.05)
    field=I(wire.fp32(-.1254),wire.fp32(.1254))
    limit=2*10**29
    support=sweep_slab.local_slab_support(field,I.point(o),I.point(d),limit)
    f=wire.fp32
    for reciprocal in _reciprocal_arms(d):
        a,b=[f(f(float(v)-o)/d) if reciprocal is None else f(f(float(v)-o)*reciprocal)
             for v in (field.low,field.high)]
        near,far=max(0,min(a,b)),min(limit,max(a,b))
        if far<near:
            continue
        for t in (near,far):
            split=f(o+f(d*t))
            fused=sweep.stored_f32(Fraction(o)+Fraction(d)*Fraction(t),"nearest")
            assert all(support.low<=x<=support.high for x in (split,fused))


def test_slab_certificate_does_not_conflate_ftz_and_preserved_tiny_axes():
    I=sweep.Interval
    tiny=sweep.f32_rational(1)
    origin=I.point(tiny)
    direction=I.point(tiny)
    field=I(-1,1)
    with pytest.raises(sweep_ray.RayProofIncomplete,match="preserved slab-divide"):
        sweep_slab.local_slab_support(field,origin,direction,16)
    with pytest.raises(sweep_ray.RayProofIncomplete,match="preserved slab-divide"):
        sweep_slab.certify_world_axis(I.point(17*tiny),origin,direction,16,0)
    support=sweep_slab.local_slab_support(field,origin,direction,16,tiny_ftz=True)
    lo,hi=sweep_slab.certify_world_axis(I.point(17*tiny),origin,direction,16,0,tiny_ftz=True)
    assert support.low<=-1 and support.high>=1
    assert lo<=0<=hi                     # Compared origin flushes to zero.
    assert lo<=tiny<=hi                  # Conservative if only direction flushes.
    assert sweep_slab.local_slab_support(field,I.point(0),I.point(0),16)==field
    with pytest.raises(sweep_ray.RayProofIncomplete,match="finite binary32"):
        sweep_slab.local_slab_support(I.point(sweep_ray.MAXIMUM),
                                      I.point(-sweep_ray.MAXIMUM),I.point(1),16)


def test_packed_camera_eye_encloses_tracks_and_active_blend(tmp_path,portable_dxc):
    def edit(doc,_):
        a=doc["cameras"][0]["shots"][0]
        a.update(end_tick=4000,position_track=dict(keys=[dict(tick=0,value=[0,0,-4]),
                 dict(tick=6000,value=[.5,0,-4])]))
        b=dict(a,id="second",start_tick=4000,end_tick=12000,
               transition="smoothstep",transition_ticks=2000,
               position_track=dict(keys=[dict(tick=0,value=[-1,0,-4]),
                                        dict(tick=12000,value=[-2,0,-4])]))
        doc["cameras"][0]["shots"]=[a,b]
    source,target=_edited_scene(tmp_path,edit)
    _scene_archive(tmp_path,source,target)
    data=_embedded_scene(tmp_path/"stock-export/film.nwp")
    h=table.HEADER.unpack_from(data)
    shots=data[h[20]:h[20]+h[21]*table.SHOT.size]
    keys=data[h[11]:h[12]]
    with pytest.raises(sweep_ray.RayProofIncomplete,match="shot boundary"):
        sweep_frame.packed_primary_origin(shots,keys,3999,4000)
    with pytest.raises(sweep_ray.RayProofIncomplete,match="blend boundary"):
        sweep_frame.packed_primary_origin(shots,keys,5999,6000)
    f=wire.fp32
    for a,b in ((1,3999),(4000,5999),(6000,11999),(12000,12000)):
        eye=sweep_frame.packed_primary_origin(shots,keys,a,b)
        assert eye[1].low<=0<=eye[1].high
        assert eye[2].low<=-4<=eye[2].high
        for t in (a,(a+b)//2,b):
            old=f(.5*f(f(t)/6000)) if t<=6000 else .5
            new=f(-1+f(-f(f(t)/12000)))
            if t<4000:
                x=old
            elif t<6000:
                w=f(f(t-4000)/2000)
                eased=f(f(w*w)*f(3-f(2*w)))
                x=f(old+f(f(new-old)*eased))
            else:
                x=new
            assert eye[0].low<=x<=eye[0].high

def test_packed_camera_basis_uses_current_up_and_prior_key_during_blend(tmp_path,portable_dxc):
    def edit(doc,_):
        a=doc["cameras"][0]["shots"][0]
        a.update(end_tick=4000,position_track=dict(keys=[dict(tick=0,value=[0,0,-4]),
                 dict(tick=6000,value=[.5,0,-4])]),
                 target_track=dict(keys=[dict(tick=0,value=[0,0,0]),
                    dict(tick=5200,value=[.125,0,0],interpolation="step"),
                    dict(tick=12000,value=[.125,0,0])]))
        b=dict(a,id="second",start_tick=4000,end_tick=12000,up=[0,1,.125],
             transition="smoothstep",transition_ticks=2000,
             position_track=dict(keys=[dict(tick=0,value=[-1,0,-4]),
                                       dict(tick=12000,value=[-2,0,-4])]),
             target_track=dict(keys=[dict(tick=0,value=[-.25,0,0]),
                 dict(tick=4600,value=[.5,0,0],interpolation="step"),
                 dict(tick=12000,value=[.5,0,0])]))
        doc["cameras"][0]["shots"]=[a,b]
    source,target=_edited_scene(tmp_path,edit)
    _scene_archive(tmp_path,source,target)
    data=_embedded_scene(tmp_path/"stock-export/film.nwp")
    h=table.HEADER.unpack_from(data)
    shots=data[h[20]:h[20]+h[21]*table.SHOT.size]
    keys=data[h[11]:h[12]]
    spans=sweep_frame.packed_camera_spans(shots,keys,1,12000)
    assert spans==((1,3999),(4000,4599),(4600,4600),(4601,5199),
                   (5200,5200),(5201,5999),(6000,11999),(12000,12000))
    with pytest.raises(sweep_ray.RayProofIncomplete,match="camera key boundary"):
        sweep_frame.packed_primary_basis(shots,keys,5199,5201)

    # Representative permitted split binary32 arithmetic. Test both sides
    # of real packed key/blend boundaries instead of just interval centers.
    f=wire.fp32
    I=sweep.Interval
    def dot(a,b):
        x,y,z=(f(u*v) for u,v in zip(a,b,strict=True))
        return f(f(x+y)+z)
    def cross(a,b):
        return tuple(f(f(a[j]*b[k])-f(a[k]*b[j])) for j,k in ((1,2),(2,0),(0,1)))
    def normalize(v):
        r=f(1/math.sqrt(dot(v,v)))
        return tuple(f(x*r) for x in v)
    def rational_dot(a,b):
        return sum(Fraction(x)*Fraction(y) for x,y in zip(a,b,strict=True))
    for a,b in spans:
        out=sweep_frame.packed_primary_basis(shots,keys,a,b)
        assert out.eye==sweep_frame.packed_primary_origin(shots,keys,a,b)
        up=(0,1,0) if a<4000 else (0,1,.125)
        assert out.authored_up==tuple(map(I.point,up))
        for t in (a,(a+b)//2,b):
            old=f(.5*f(f(t)/6000)) if t<=6000 else .5
            new=f(-1+f(-f(f(t)/12000)))
            old_target=0 if t<=5200 else .125
            new_target=-.25 if t<=4600 else .5
            if t<4000:
                x,y=old,old_target
            elif t<6000:
                w=f(f(t-4000)/2000)
                eased=f(f(w*w)*f(3-f(2*w)))
                x=f(old+f(f(new-old)*eased))
                y=f(old_target+f(f(new_target-old_target)*eased))
            else:
                x,y=new,new_target
            assert out.eye[0].low<=x<=out.eye[0].high
            assert out.target[0].low<=y<=out.target[0].high
            forward=normalize((f(y-x),0,4))
            right=normalize(cross(forward,up))
            vertical=normalize(cross(right,forward))
            for arm,actual in zip((out.forward,out.right,out.up),(forward,right,vertical),strict=True):
                assert all(i.low<=x<=i.high for i,x in zip(arm.components,actual,strict=True))
                assert arm.length.low**2 <= rational_dot(actual,actual) <= arm.length.high**2
                assert Fraction(99,100)<arm.length.low<=arm.length.high<Fraction(101,100)
            assert abs(rational_dot(forward,right))<=out.forward_right_dot
            assert abs(rational_dot(forward,vertical))<=out.forward_up_dot


def test_packed_camera_basis_work_is_record_sized_and_not_a_lens_claim():
    last=(1<<32)-1
    def shot(fov):
        return table.SHOT.pack(0,last,0,0,0,0,0,0,0,1,0,1,0,fov,1,.05,12,0,0,0,0)
    # This function deliberately does not consume packed FOV. A finite,
    # nonzero basis does not first prove a bounded tangent or a valid ray.
    a=shot(45.)
    b=shot(wire.fp32(179.99999))
    assert sweep_frame.packed_camera_spans(a,b"",0,last)==((0,last),)
    assert sweep_frame.packed_primary_basis(a,b"",0,last)==sweep_frame.packed_primary_basis(b,b"",0,last)


@pytest.mark.parametrize("target,up",[
    ((0,0,0),(0,1,0)),           # Coincident eye/target.
    ((0,0,1),(0,0,1)),           # Parallel authored up.
    ((0,0,2**-65),(0,1,0)),     # Nonzero, but the square can flush.
    ((0,0,2**64),(0,1,0)),      # The squared norm is not finite binary32.
])
def test_packed_camera_basis_refuses_unproved_norms(target,up):
    # Synthetic proof negatives, not newly admitted source configurations.
    shot=table.SHOT.pack(0,12000,0,0,0,0,0,*target,*up,45,1,.05,12,0,0,0,0)
    with pytest.raises(sweep_ray.RayProofIncomplete,match="positive normal squared length|finite binary32"):
        sweep_frame.packed_primary_basis(shot,b"",0,12000)


def test_stock_primary_projection_is_conditional_on_the_exact_bound(tmp_path,portable_dxc):
    def edit(doc,_):
        a=doc["cameras"][0]["shots"][0]
        a.update(position=[0,0,-1],target=[0,0,0],up=[0,1,0],end_tick=4000,
                 projection=dict(a["projection"],near=.25,far=12))
        # A narrow valid clip range. For a varying denominator the independent
        # whole near/far intervals overlap, even though each ray is ordered.
        b=dict(a,id="projection-second",start_tick=4000,end_tick=12000,
               projection=dict(a["projection"],near=1,far=1.0625))
        doc["cameras"][0]["shots"]=[a,b]

    directory,target=_edited_scene(tmp_path,edit)
    _scene_archive(tmp_path,directory,target)
    raw=(tmp_path/"stock-export/film.nwp").read_bytes()
    package=nwp_package.decode_package(raw)
    data,=[p.value for p in package.parameters if p.type=="film_scene_v1"]
    I=sweep.Interval
    # The fixture has actual packed NFS1 plus the portable synthetic DXIL
    # container. Hypothetical T values below are arithmetic controls, not
    # observed device tangent or a bound on the stock instruction.
    source=sweep_frame.StockPrimaryProjectionSource(raw,0,(1920,1080),1,Fraction(16))
    qualified=sweep_frame.PreparedCameraQualification(source.identity)
    def project(s,b,*args,proof=qualified,**kwargs):
        return sweep_frame.packed_primary_projection(s,b,*args,prepared=proof,**kwargs)
    stored=table.SHOT.unpack_from(source.shots)
    assert stored[4:13]==(0,0,-1,0,0,0,0,1,0)
    assert stored[15:17]==(.25,12)
    tangent=sweep_frame.PrimaryTangentBound(source.identity,(0,3999),I(Fraction(-1,2),Fraction(1,2)))
    whole=project(source,tangent,0,3999)
    assert whole.origin==tuple(map(I.point,(0,0,-1)))
    assert Fraction(99,100)<whole.ray.length.low<=1<=whole.ray.length.high<Fraction(101,100)
    assert whole.projection.low>0 and whole.clip_gap_lower>0
    assert whole.end.high==16
    f=wire.fp32
    # On this aligned camera F=(0,0,1), R=(-1,0,0), U=(0,1,0).
    # Independent analytical split binary32 corner/center-neighbor oracle.
    for x,y in ((0,0),(1919,0),(0,1079),(1919,1079),(959,539),(960,540)):
        point=project(source,tangent,0,3999,pixels=(x,y,x,y))
        for t in (-.5,0,.5):
            qx=f(f(f(f(f(x+.5)/1920)*2)-1)*t)
            qx=f(qx*stored[14])
            qy=-f(f(f(f(f(y+.5)/1080)*2)-1)*t)
            s=f(f(f(qx*qx)+f(qy*qy))+1)
            nz=f(1/math.sqrt(s))
            direction=(f(-qx*nz),f(qy*nz),nz)
            clip=(f(.25/nz),min(f(12/nz),16))
            for got in (whole,point):
                assert all(i.low<=v<=i.high for i,v in zip(got.ray.components,direction,strict=True))
                assert got.projection.low<=nz<=got.projection.high
                assert got.begin.low<=clip[0]<=got.begin.high
                assert got.end.low<=clip[1]<=got.end.high
    close=replace(tangent,presentation_ticks=(4000,11999))
    result=project(source,close,4000,11999)
    assert result.end.low<result.begin.high and result.clip_gap_lower>0
    at_cut=replace(tangent,presentation_ticks=(3999,4000))
    with pytest.raises(sweep_ray.RayProofIncomplete,match="shot boundary"):
        project(source,at_cut,3999,4000)

    # Rebinding bytes, sample/extent constants, or span does not carry the
    # first input's tangent assumption into another production/schedule.
    assert source.identity.scene_sha256==hashlib.sha256(data).hexdigest()
    for changed in (
        replace(source,package=_with_other_synthetic_shader(package,1)),
        replace(source,trace_limit=32),
    ):
        with pytest.raises(sweep_ray.RayProofIncomplete,match="mismatched exact-source"):
            project(changed,tangent,0,3999)
    with pytest.raises(sweep_ray.RayProofIncomplete,match="declared exact render extent"):
        replace(source,extent=(2560,1440))
    for wrong in (None,replace(tangent,presentation_ticks=(0,4000)),
                  replace(tangent,actual=float("nan")),replace(tangent,actual=float("inf"))):
        with pytest.raises(sweep_ray.RayProofIncomplete,match="mismatched exact-source"):
            project(source,wrong,0,3999)
    # Finite endpoint type by itself is insufficient if later operations may
    # overflow; conversely a range over an exact zero is not excluded.
    large=replace(tangent,actual=I(-sweep_ray.MAXIMUM,sweep_ray.MAXIMUM))
    with pytest.raises(sweep_ray.RayProofIncomplete,match="finite binary32"):
        project(source,large,0,3999)
    with pytest.raises(sweep_ray.RayProofIncomplete,match="outside exact extent"):
        project(source,tangent,0,3999,pixels=(0,0,1920,1079))
    short=replace(source,trace_limit=Fraction(1,8))
    with pytest.raises(sweep_ray.RayProofIncomplete,match="nonempty trace segment"):
        project(short,replace(tangent,source=short.identity),0,3999,proof=sweep_frame.PreparedCameraQualification(short.identity))
    for changes in (dict(extent=None),dict(extent=(1920,False)),dict(extent=(0,1080)),
                    dict(ray_samples=2),dict(trace_limit=float("inf")),
                    dict(trace_limit=Fraction(1,3)),dict(package=b"unknown"),dict(occurrence=True),
                    dict(occurrence=1)):
        with pytest.raises(sweep_ray.RayProofIncomplete):
            replace(source,**changes)
    with pytest.raises(sweep_ray.RayProofIncomplete,match="NWP prepared-camera handoff"):
        replace(source,package=raw[:-16])
    # This synthetic exact-source operand can have very small components.
    # Projection containment must not unlock an unrelated preserved slab.
    tiny=replace(tangent,actual=I(-sweep_ray.SUBNORMAL,sweep_ray.SUBNORMAL))
    valid=project(source,tiny,0,3999)
    assert valid.projection.low>0 and all(i.low<=0<=i.high for i in valid.ray.components[:2])
    with pytest.raises(sweep_ray.RayProofIncomplete,match="preserved slab-divide"):
        sweep_slab.world_slab_margin(valid.origin[0],valid.ray.components[0],16,0)


def _with_other_synthetic_shader(package,shader_id):
    # Produce another ordinary fixture container with the same model/shape;
    # neither its synthetic signature nor these tests assert native semantics.
    original=next(s for s in package.shaders if s.shader_id==shader_id)
    blob=bytearray(original.blob)
    count=struct.unpack_from("<I",blob,28)[0]
    chunk=struct.unpack_from("<I",blob,32)[0]
    assert chunk==32+count*4
    blob[-1]^=1
    blob[4:20]=hashlib.blake2s(b"dxc-retail-sig:"+blob[chunk:],digest_size=16).digest()
    changed=[replace(s,blob=bytes(blob)) if s.shader_id==shader_id else s for s in package.shaders]
    return nwp_package.encode_package(replace(package,shaders=changed))


def test_prepared_camera_proof_binds_actual_producer_resource_and_cue_clock(tmp_path,portable_dxc):
    import shutil
    project=tmp_path/"source"
    shutil.copytree(ROOT/"fixtures/whole_film",project)
    graph=project/"signal.nwgraph"
    text=graph.read_text(encoding="utf-8")
    graph.write_text(text.replace("param local_start 4800","param local_start 800"),encoding="utf-8",newline="\n")
    output=tmp_path/"out/film.nwp"
    assert nodewerkc.main(["export",str(graph),str(output),"--allow-unpinned-dxc"])==0
    raw=output.read_bytes()
    package=nwp_package.decode_package(raw)
    source=sweep_frame.StockPrimaryProjectionSource(raw,1,(1920,1080),1,Fraction(16))
    route=source.identity.prepared
    assert (route.occurrence,route.presentation_begin,route.presentation_stop,route.local_start)==(1,4800,9600,800)
    assert (route.timeline_parameter_id,route.scene_resource_id,route.prepared_resource_id,
            route.prepared_table_index,route.state_base,route.camera_record_bytes)==(1,17,7,3,0,64)
    assert route.local_ticks(4800,4899)==(800,899)
    assert route.prepare_dispatch<route.refit_dispatch<route.primary_dispatch
    p_id=package.frame[route.prepare_dispatch].operands[3].value
    p_blob=next(s.blob for s in package.shaders if s.shader_id==p_id)
    assert route.prepare_dxil_sha256==hashlib.sha256(p_blob).hexdigest()
    q=sweep_frame.PreparedCameraQualification(source.identity)
    t=sweep_frame.PrimaryTangentBound(source.identity,(4800,4899),sweep.Interval(-1,1))
    proof=sweep_frame.packed_primary_projection(source,t,4800,4899,prepared=q)
    assert proof.origin==sweep_frame.packed_primary_basis(source.shots,source.keys,800,899).eye

    # Authenticated model admission by itself does not attest shader semantics.
    with pytest.raises(sweep_ray.RayProofIncomplete,match="independent prepared-camera qualification"):
        sweep_frame.packed_primary_projection(source,t,4800,4899)
    # Same CSMain, scene and external T, but actual scheduled Prepare changed.
    foreign=replace(source,package=_with_other_synthetic_shader(package,p_id))
    assert foreign.identity.scene_sha256==source.identity.scene_sha256
    assert foreign.identity.primary_dxil_sha256==source.identity.primary_dxil_sha256
    assert foreign.identity.prepared.prepare_dxil_sha256!=route.prepare_dxil_sha256
    with pytest.raises(sweep_ray.RayProofIncomplete,match="mismatched exact-source"):
        sweep_frame.packed_primary_projection(foreign,t,4800,4899,prepared=q)
    with pytest.raises(sweep_ray.RayProofIncomplete,match="independent prepared-camera qualification"):
        sweep_frame.packed_primary_projection(foreign,replace(t,source=foreign.identity),4800,4899,prepared=q)

    # The same scene bytes/program occur twice with different exact clocks.
    first=replace(source,occurrence=0)
    assert first.identity.scene_sha256==source.identity.scene_sha256
    assert first.identity.primary_dxil_sha256==source.identity.primary_dxil_sha256
    for span in ((800,899),(9599,9600)):
        with pytest.raises(sweep_ray.RayProofIncomplete,match="outside the selected prepared-camera occurrence"):
            sweep_frame.packed_primary_projection(source,replace(t,presentation_ticks=span),*span,prepared=q)
    with pytest.raises(sweep_ray.RayProofIncomplete,match="mismatched exact-source"):
        sweep_frame.packed_primary_projection(first,t,4800,4899,prepared=q)
    cue_op=next(i for i,op in enumerate(package.frame) if op.opcode=="frame.select_cue"
                and op.operands[0].value==4800)
    frame=list(package.frame)
    selected=frame[cue_op]
    frame[cue_op]=replace(selected,operands=(*selected.operands[:2],replace(selected.operands[2],value=801)))
    shifted=replace(source,package=nwp_package.encode_package(replace(package,frame=frame)))
    assert shifted.identity.scene_sha256==source.identity.scene_sha256
    assert shifted.identity.primary_dxil_sha256==source.identity.primary_dxil_sha256
    assert shifted.identity.prepared.prepare_dxil_sha256==route.prepare_dxil_sha256
    assert shifted.identity.prepared.local_ticks(4800,4899)==(801,900)
    with pytest.raises(sweep_ray.RayProofIncomplete,match="mismatched exact-source"):
        sweep_frame.packed_primary_projection(shifted,t,4800,4899,prepared=q)

    # Swap the two immutable *same-byte* scene resources in the admitted
    # package. The actual producer/consumer schedule is otherwise unchanged.
    frame=[]
    for op in package.frame:
        if (op.opcode=="frame.set_descriptor_table" and op.operands[0].value==2
                and op.operands[2].value in (16,17)):
            op=replace(op,operands=(*op.operands[:2],replace(op.operands[2],value=33-op.operands[2].value)))
        frame.append(op)
    rebound=replace(source,package=nwp_package.encode_package(replace(package,frame=frame)))
    assert rebound.identity.scene_sha256==source.identity.scene_sha256
    assert rebound.identity.primary_dxil_sha256==source.identity.primary_dxil_sha256
    assert rebound.identity.prepared.prepare_dxil_sha256==route.prepare_dxil_sha256
    assert rebound.identity.prepared.scene_resource_id==16
    with pytest.raises(sweep_ray.RayProofIncomplete,match="mismatched exact-source"):
        sweep_frame.packed_primary_projection(rebound,t,4800,4899,prepared=q)
    for changed in (replace(route,prepared_resource_id=2),replace(route,state_base=64),
                    replace(route,local_start=0)):
        with pytest.raises(sweep_ray.RayProofIncomplete,match="independent prepared-camera qualification"):
            sweep_frame.packed_primary_projection(source,t,4800,4899,
                prepared=replace(q,source=replace(source.identity,prepared=changed)))
