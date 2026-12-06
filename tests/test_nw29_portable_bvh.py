"""Portable BVH topology and exact whole-film producer/consumer agreement."""
from copy import deepcopy
import json
import math
from pathlib import Path
import struct
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "tools" / "ci")]
import film_scene_table as table
import nodewerkc
import nw08_editor
import nw13_film as film
import nw20_whole_film as whole
import nwp_package
import release_sample_delivery as delivery
import release_samples as rs
from test_nw20_cube_delivery import pe
from test_nw29_whole_film import portable_dxc


def near_tie(*, variant=False):
    """Bounds at the observed divergent split, minus unrelated surrounding solids.

    Model a host rounding difference of one binary64 ULP. Both hosts' composed
    bounds serialize identically to binary32, even when their median keys differ.
    """
    left = (float.fromhex("0x1.4f82b3ce5b5c3p-3"), float.fromhex("0x1.960fa98634948p+0"))
    lo, hi = float.fromhex("0x1.c91a5b27fa54cp-2"), float.fromhex("0x1.4db96936016adp+0")
    right = (lo, math.nextafter(hi, -math.inf) if variant else hi)
    return [((-.2, a, -.2), (.2, b, .2)) for a,b in (left,right)]


def payload(tree):
    return b"".join(table.BRANCH.pack(*row) for row in table.flatten(tree))


def leaf_order(tree):
    return [row[-1] for row in table.flatten(tree) if row[-1] != table.NONE]


def test_wire_leaf_order_ignores_host_tail_at_observed_median(monkeypatch):
    matched, legacy = [], []
    for mode in (False, True):
        inputs = near_tie(variant=mode)
        monkeypatch.setattr(film, "_swept_candidate_bounds", lambda *args: inputs)
        legacy.append(film._bounds_tree(None, None, .001))
        matched.append(film._bounds_tree(None, None, .001, portable=True))
        for lo, hi, leaf in matched[-1][2]:
            # Same numeric outward-padded bounds already shipped on the wire;
            # only the ordering/skip topology may change.
            assert struct.pack("<6f", *lo, *hi) == struct.pack(
                "<6f", *inputs[leaf][0], *inputs[leaf][1])
            assert all(matched[-1][0][i] <= lo[i] <= hi[i] <= matched[-1][1][i]
                       for i in range(3))
    assert [leaf_order(tree) for tree in legacy] == [[0, 1], [1, 0]]
    assert list(map(leaf_order, matched)) == [[0, 1], [0, 1]]
    assert payload(matched[0]) == payload(matched[1])


def test_wire_axis_ignores_near_equal_host_spread(monkeypatch):
    legacy, canon = [], []
    for y in (2., math.nextafter(2., math.inf)):
        # Equal X/Y spreads choose X; positive double noise in Y flips the
        # old split axis and reverses the order. The wire spreads remain equal.
        points = ((0., y, 0.), (2., 0., 0.))
        monkeypatch.setattr(film, "_swept_candidate_bounds", lambda *args: [(p, p) for p in points])
        legacy.append(film._bounds_tree(None, None, .001))
        canon.append(film._bounds_tree(None, None, .001, portable=True))
    assert list(map(leaf_order, legacy)) == [[0, 1], [1, 0]]
    assert list(map(leaf_order, canon)) == [[0, 1], [0, 1]]
    assert payload(canon[0]) == payload(canon[1])


def test_wire_ties_stabilize_axis_ids_degenerate_and_negative_zero(monkeypatch):
    # All axes with useful separation tie. X, the first axis, wins over Y;
    # X is also tied for each pair, so logical authored ID is final.
    points = ((0., 0., -0.), (-1., 1., -0.), (0., -0., 0.), (1., -1., 0.))
    monkeypatch.setattr(film, "_swept_candidate_bounds", lambda *args: [(p, p) for p in points])
    result = film._bounds_tree(None, None, .001, portable=True)
    assert leaf_order(result) == [1, 0, 2, 3]
    assert all(math.copysign(1, v) == 1 for row in table.flatten(result)
               for v in (*row[:3], *row[4:7]) if v == 0)
    monkeypatch.setattr(film, "_swept_candidate_bounds", lambda *args: [((-0.,)*3, (0.,)*3)]*8)
    result = film._bounds_tree(None, None, .001, portable=True)
    assert leaf_order(result) == list(range(8))
    assert len(table.flatten(result)) == 15
    assert all(row[3] <= 15 for row in table.flatten(result))


def test_exact_producer_and_reader_use_same_topology_without_relaxing_bytes(
        tmp_path, portable_dxc, monkeypatch):
    target = rs.catalog(ROOT)[rs.FIXTURE]
    source = tmp_path / "source"
    delivery.stage_sources(ROOT, target, source)
    child = source / "orb.nwgraph"
    session = nw08_editor.GraphEditorSession.open(child)
    scene = json.loads(session.node("film").params["scene"][0])
    original = next(o for o in scene["objects"] if o["id"] == "globe")
    original.pop("parent", None)  # This reduced tie fixture drops the motion anchor.
    peer = deepcopy(original)
    peer["id"] = "another_orb"
    scene["objects"] = [original, peer]
    assert session.set_parameter("film","scene",[json.dumps(scene)]).valid
    session.save(child)
    owner = source / (rs.FIXTURE + ".nwgraph")
    authored = delivery.composition(source,rs.FIXTURE,target)
    variant = False
    monkeypatch.setattr(film, "_swept_candidate_bounds", lambda *args: near_tie(variant=variant))
    out = tmp_path / "producer"
    assert nodewerkc.main(["export",str(owner),str(out),"--allow-unpinned-dxc"]) == 0
    report = json.loads((out/"composition.json").read_bytes())
    raw = (out/"film.nwp").read_bytes()
    model = nwp_package.decode_package(raw)
    actual, = [v.value for v in model.parameters if v.type == "film_scene_v1"]
    # Model independent platform lowering after producer has left.
    variant = True
    image = pe(raw)
    report.update(executable_sha256=rs.sha(image),executable_bytes=len(image),
                  delivery_state="whole-film-executable",native_assets_verified=True)
    assert delivery.describe(rs.FIXTURE,target,authored,image,report)["package_sha256"] == rs.sha(raw)

    # Legacy direct scene lowering still has its former topology. It is a valid
    # table with identical geometry/original score, but not the canonical bytes
    # that the generic release producer promises to embed.
    old, *_ = whole.scene_program(authored.clips[0],0,16,1,delivery.EXTENT,
                                   near_first=False,height_cache=False,pre_height_cache=False)
    assert old != actual and table.validate(old)
    from dataclasses import replace
    model.parameters[:] = [replace(p,value=old) if p.type=="film_scene_v1" else p for p in model.parameters]
    other = nwp_package.encode_package(model)
    forged = pe(other)
    report.update(package_bytes=len(other),package_sha256=rs.sha(other),
                  executable_bytes=len(forged),executable_sha256=rs.sha(forged))
    with pytest.raises(ValueError,match="embedded scene differs"):
        delivery.describe(rs.FIXTURE,target,authored,forged,report)
