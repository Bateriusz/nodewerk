"""Neutral source authority and exact affine-support contracts."""
from fractions import Fraction as Q
from pathlib import Path
import struct
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import film_convex_fields as convex
from nw13_geometry import Budget


def recipe(name, op, parameters=None, *children):
    return dict(id=name, operator="nw.geom."+op, parameters=parameters or {}, children=list(children))


def construct(root, *nodes, budget=None):
    return convex.construct(root["id"], {n["id"]:n for n in (*nodes,root)}, budget or Budget())


@pytest.mark.parametrize("value", [None, [], {}, {"version":1},
    {"version":True,"roots":["box"]}, {"version":1.0,"roots":["box"]},
    {"version":2,"roots":["box"]}, {"version":1,"roots":[]},
    {"version":1,"roots":["box","box"]}, {"version":1,"roots":["unknown"]},
    {"version":1,"roots":["unused"]}, {"version":1,"roots":["box"],"extra":0}])
def test_closed_declaration_rejects_invalid_selection(value):
    with pytest.raises(ValueError, match="convex_fields"):
        convex.parse(value, {"box":{},"unused":{}}, {"box"})


def test_selected_root_order_has_one_canonical_identity():
    assert convex.parse({"version":1,"roots":["z","a"]}, {"a":{},"z":{}}, {"a","z"}) == ("a","z")


def test_exact_binary32_rounding_precedes_signed_output_ftz():
    eta = Q(1,2**126)
    tie = eta*(1-Q(1,2**24))
    assert convex.word(convex.canonical(tie)) == 0x00800000
    assert convex.word(convex.canonical(-tie)) == 0x80800000
    assert convex.word(convex.canonical(tie-Q(1,2**200))) == 0
    assert convex.word(convex.canonical(-Q(1,2**140))) == 0x80000000
    # These ratios become the same binary64 midpoint; their correct binary32
    # words differ. Conversion must inspect the exact ratio, not double-round.
    midpoint = 1+Q(1,2**24)
    assert convex.canonical(midpoint) == 1
    assert convex.word(convex.canonical(midpoint+Q(1,2**200))) == 0x3f800001
    assert convex.word(convex.canonical(midpoint-Q(1,2**200))) == 0x3f800000
    with pytest.raises(ValueError, match="finite"):
        convex.canonical(Q(2**128))


def test_affine_order_has_exact_independent_corner_bounds():
    box = recipe("box", "box", {"half_extents":(1,2,3)})
    scale = recipe("scale", "scale", {"scale":(2,1,.5)}, box)
    rotate = recipe("rotate", "rotate", {"axis":"z","degrees":90}, scale)
    move = recipe("move", "translate", {"offset":(4,5,6)}, rotate)
    field = construct(move, box, scale, rotate)
    # Scale the authored half-extents, rotate x/y by a quarter turn, then
    # translate: independently derived world extents (2,2,1.5).
    assert field.bounds == ((Q(2),Q(3),Q(9,2)), (Q(6),Q(7),Q(15,2)))
    assert len(field.planes) == 6 and not field.empty
    assert field.leaves[0].attenuation == Q(1,2)


def test_plane_residual_is_converted_to_coordinate_support():
    box = recipe("box","box",{"half_extents":(.001,1,1)})
    scale = recipe("scale","scale",{"scale":(100000,1,1)},box)
    field = construct(scale, box)
    normal = Q(convex.canonical(Q(1,100000)))
    offset = Q(convex.canonical(.001))
    support = offset/normal
    assert field.bounds[1][0] == support
    plane_error = abs(normal*100-offset)
    assert abs(support-100) > 100000*plane_error


def test_empty_outer_bound_and_equal_bound_contact_are_distinct():
    from_word = lambda x: struct.unpack("<f",struct.pack("<I",x))[0]
    half, right = map(from_word,(0x358637be,0x358637bf))
    box = recipe("box","box",{"half_extents":(half,1,1)})
    left = recipe("left","translate",{"offset":(-half,0,0)},box)
    separated = recipe("right","translate",{"offset":(right,0,0)},box)
    root = recipe("root","intersection",{},left,separated)
    field = construct(root,box,left,separated)
    assert field.empty and field.bounds[0][0]-field.bounds[1][0] == Q(1,2**43)
    touching = recipe("right","translate",{"offset":(half,0,0)},box)
    field = construct(recipe("root","intersection",{},left,touching),box,left,touching)
    assert not field.empty and field.bounds[0][0] == field.bounds[1][0] == 0


def test_subnormal_final_row_is_rejected_after_canonicalization():
    node = recipe("box","box",{"half_extents":(1,1,1)})
    nodes = []
    for i in range(8):
        nodes.append(node)
        node = recipe(f"scale{i}","scale",{"scale":(100000,1,1)},node)
    with pytest.raises(ValueError,match="signed-FTZ leaf map is singular"):
        construct(node,*nodes)


def test_unsupported_csg_and_dag_explosion_fail_before_materialization(monkeypatch):
    box = recipe("box","box",{"half_extents":(1,1,1)})
    with pytest.raises(ValueError,match="unsupported"):
        construct(recipe("union","union",{},box,box),box)
    nodes = [box]
    for i in range(20):
        nodes.append(recipe(f"and{i}","intersection",{},nodes[-1],nodes[-1]))
    def forbidden(*args):
        raise AssertionError("materialized before counting")
    monkeypatch.setattr(convex,"_canonical_node",forbidden)
    with pytest.raises(ValueError,match="DAG expansion"):
        construct(nodes[-1],*nodes[:-1],budget=Budget(max_evaluation_steps=10000))
    with pytest.raises(ValueError,match="memory/evaluation"):
        construct(box,budget=Budget(max_memory_bytes=1024))


@pytest.mark.parametrize("operation", ["sphere","cylinder","capsule","torus","union","subtract",
                                     "smooth_union","repeat","displace","mirror","section_loft","library"])
def test_nonconvex_and_unimplemented_operators_never_silently_select(operation):
    with pytest.raises(ValueError,match="unsupported"):
        construct(recipe("other",operation))
