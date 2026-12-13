"""Neutral topology and deterministic wire arithmetic for indexed cages."""

from decimal import Decimal
from fractions import Fraction
import json
from math import sqrt
import struct
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

import pytest

import nw06_indexed_cage as cage


def recipe(faces, positions, *, subdivisions=0, splits=()):
    edges, twins, creases = {}, [], []
    for face in faces:
        for a, b in zip(face, face[1:] + face[:1], strict=True):
            at = len(twins)
            opposite = edges.get((b, a))
            twins.append(opposite)
            if opposite is not None:
                twins[opposite] = at
            edges[a, b] = at
            creases.append(cage.NORMAL_CREASE if frozenset((a, b)) in splits else 0)
    assert all(twin is not None for twin in twins)
    return {"version": 1, "subdivisions": subdivisions, "positions": positions,
            "uv0": [list(p[:2]) for p in positions], "faces": [[[i, i] for i in ring] for ring in faces],
            "twins": twins, "creases": creases}


def neutral(subdivisions=0, *, hard=False):
    # The pyramid and three-face shell share coordinate ID zero, but use separate fans.
    positions = [[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0], [.5, .5, 1],
                 [-1, 0, 0], [-1, -1, 0], [0, -.5, .5]]
    faces = [[0, 3, 2, 1], [0, 1, 4], [1, 2, 4], [2, 3, 4], [3, 0, 4],
             [0, 5, 6], [5, 0, 7, 6], [0, 6, 7]]
    splits = {frozenset((0, 1)), frozenset((0, 4))} if hard else set()
    return recipe(faces, positions, subdivisions=subdivisions, splits=splits)


def baked(raw):
    return cage.bake(json.dumps(raw, separators=(",", ":")))


def test_exact_rounding_and_normal_branches():
    assert [cage.round_ratio(i, 2) for i in range(-5, 6, 2)] == [-2, -2, 0, 0, 2, 2]
    assert cage.fixed(Decimal("-0"), 64) == cage.binary32(0) == 0
    assert cage.binary32(cage.Q + (1 << 16)) == 0x3f800000
    assert cage.binary32(cage.Q + (1 << 16) + 1) == 0x3f800001
    assert cage.binary32(-(cage.Q + (3 << 16))) == 0xbf800002
    origin = (0, 0, 0)
    assert cage._turn(origin, (1, 0, 0), (0, 1, 0)) == origin
    assert cage._turn(origin, (111, 0, 0), (0, 111, 0)) == (0, 0, cage.Q)
    threshold = cage.Q // 1000
    assert cage._normal([(0, threshold, 0)]) == (cage.Q, 0, 0)
    assert cage._normal([(0, threshold + 1, 0)]) == (0, cage.Q, 0)
    assert cage._normal([(0, cage.Q, 0), (0, -cage.Q, 0)]) == (cage.Q, 0, 0)


def test_closed_fans_crease_sector_and_ordered_winding():
    soft, hard = neutral(), neutral(hard=True)
    topology = cage.read(json.dumps(hard)).topology
    fans, membership = topology.fans()
    alias_fans = {membership[h] for h, row in enumerate(topology.corners) if row[0] == 0}
    assert len(alias_fans) == 2
    assert any(len(corners) == 2 and closed for corners, closed in fans)
    assert any(len(corners) == 1 and not closed for corners, closed in topology.fans(cage.NORMAL_CREASE)[0])
    # A bent side with a one-corner normal sector has the sign and direction of its ordered face.
    geometry = baked(hard)
    data = tuple(struct.iter_unpack("<8f", geometry.vertex_bytes))
    warm = [v for v in data if v[:3] == (0, 0, 0) and v[4] < -.8]
    assert len(warm) == 1
    assert warm[0][3:6] == pytest.approx((0, -2 / sqrt(5), 1 / sqrt(5)))
    assert geometry.vertices > baked(soft).vertices
    assert geometry.index_count == baked(soft).index_count
    assert tuple(struct.iter_unpack("<I", geometry.index_bytes))[:6] == ((0,), (1,), (2,), (0,), (2,), (3,))

    # An equal-position incoming/outgoing twin closes a one-corner cycle.
    invalid = {"version": 1, "subdivisions": 0, "positions": [[0, 0, 0], [1, 0, 0]], "uv0": [[0, 0]],
               "faces": [[[0, 0], [1, 0], [0, 0]], [[0, 0], [0, 0], [0, 0]]],
               "twins": [1, 0, 3, 2, 5, 4], "creases": [0] * 6}
    with pytest.raises(ValueError, match="valence 2"):
        baked(invalid)


def test_bounded_subdivision_preserves_explicit_twins_and_rational_face_center():
    raw = neutral(1)
    first = cage.read(json.dumps(raw))
    refined = cage._subdivide(first)
    assert refined.positions[0] == (cage.Q // 2, cage.Q // 2, 0)
    # Side 0,1,4 is triangular. Its exact mean rounds once to Q40.
    assert tuple(Fraction(value, cage.Q) for value in refined.positions[1]) == (
        Fraction(1, 2), Fraction(round(Fraction(cage.Q, 6)), cage.Q), Fraction(round(Fraction(cage.Q, 3)), cage.Q))
    for h, twin in enumerate(refined.topology.twin):
        assert refined.topology.twin[twin] == h
        assert refined.topology.corners[h][0] == refined.topology.corners[refined.topology.next[twin]][0]
    first_count = sum(map(len, raw["faces"]))
    assert baked(raw).index_count == first_count * 6
    raw["subdivisions"] = 2
    assert baked(raw).index_count == first_count * 24
    raw["subdivisions"] = 3
    with pytest.raises(ValueError, match="integer outside"):
        baked(raw)
