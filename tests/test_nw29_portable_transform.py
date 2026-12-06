"""Portable cached inverse and exact independent whole-film qualification."""
from dataclasses import replace
from decimal import localcontext
import json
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
    return struct.pack("<16f", *wire.wire_values(matrix))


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
    authored = tuple(tuple(wire.fp32(x) for x in v) for v in (position, rotation, scale))
    assert_inverse(scene.transform_matrix(*authored), decoded_affine(struct.unpack("<16f", encoded(inverse))))


def test_portable_affine_reflection_phase_and_not_snapped():
    p, r, s = ((-.42, 4.23, .79), (-63.7, 404.3, 92.4), (-1.2, 1.7, .33))
    authored = tuple(tuple(wire.fp32(x) for x in v) for v in (p, r, s))
    packed = encoded(wire.inverse_local(p,r,s))
    assert_inverse(scene.transform_matrix(*authored),decoded_affine(struct.unpack("<16f", packed)))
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


def test_historical_direct_uses_unchanged_legacy_cached_policy(monkeypatch):
    author=nw20_composition.read(whole.compiler.load_graph(ROOT/"fixtures/whole_film/signal.nwgraph"))
    clip=author.clips[0]
    direct=whole.scene_program(clip,0,16,1)[0]
    monkeypatch.setattr(wire,"inverse_local",lambda *a: pytest.fail("historical path selected portable inverse"))
    assert whole.scene_program(clip,0,16,1)[0]==direct
