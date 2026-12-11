"""Independent topology, UV and finite-source controls for section INIT."""
from collections import Counter
from copy import deepcopy
from pathlib import Path
import json
import math
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import nw06_section_surface as section


def spindle(axis=1):
    return {"version": 1, "pre_transform": [1, 1, 1, 0, 0, 0, 0, 0, 0],
            "uv_projection": [[0.1, 0, 0, 0], [0, 0.1, 0, 0]],
            "parts": [{"name": "spindle", "axis": axis, "sections": [[-1, 0, 0, 0.25, 0.5], [1, 0.15, 0.1, 0.5, 0.25]],
                       "cap_lengths": [0.25, 0.5], "radial": 8, "subdivisions": 2,
                       "canonical_centers": [[0, 0, 0], [0, 2, 0]], "canonical_a": [1, 0, 0], "canonical_b": [0, 0, -1]}]}


def signed_volume(points, faces):
    return sum(sum(points[a][i] * (points[b][j]*points[c][k] - points[b][k]*points[c][j])
                   for i, j, k in ((0, 1, 2), (1, 2, 0), (2, 0, 1))) / 6 for a, b, c in faces)


@pytest.mark.parametrize("axis", [0, 1, 2])
def test_coherent_caps_and_winding_on_each_axis(axis):
    surface = section.read(spindle(axis))
    part, = surface.parts
    points, normals, uv, faces = section.evaluate(surface, part)
    assert len(points) == 58 and len(faces) == 112 and part.index_count == 336
    assert points[0][axis] == -1.25 and points[-1][axis] == 1.5
    assert normals[0][axis] < -.75 and normals[-1][axis] > .75
    assert all(abs(math.hypot(*row) - 1) < 1e-6 for row in normals)
    counts = Counter(tuple(sorted(pair)) for a, b, c in faces for pair in ((a, b), (b, c), (c, a)))
    assert set(counts.values()) == {2}
    assert len(points) - len(counts) + len(faces) == 2
    assert signed_volume(points, faces) > 0 and signed_volume(points, [(a, c, b) for a, b, c in faces]) < 0
    assert uv[0] == pytest.approx((0, -.025)) and uv[-1] == pytest.approx((0, .25))


def test_pretransform_leaves_canonical_uv_and_index_order_fixed():
    raw = spindle()
    edited = deepcopy(raw)
    edited["pre_transform"] = [2, .5, 1, .125, 0, 0, 4, 8, 1]
    a, b = section.read(raw), section.read(edited)
    before, after = section.evaluate(a, a.parts[0]), section.evaluate(b, b.parts[0])
    assert before[0] != after[0] and before[1] != after[1]
    assert before[2:] == after[2:]


@pytest.mark.parametrize("edit,pattern", [
    (lambda p: p["sections"][1].__setitem__(0, -0.99999999999), "knots"),
    (lambda p: p["cap_lengths"].__setitem__(0, 2**-40), "cap length"),
    (lambda p: p["sections"][1].__setitem__(3, 0), "radius"),
    (lambda p: p["canonical_centers"].__setitem__(1, p["canonical_centers"][0]), "direction"),
    (lambda p: p["sections"][0].__setitem__(slice(3, 5), [2**-18, 2**-18]), "degenerate"),
], ids=["repeated-knot", "collapsed-cap", "zero-radius", "singular-canonical-axis", "degenerate-triangle"])
def test_source_rejects_nonexecuting_surface_arithmetic(edit, pattern):
    raw = spindle()
    edit(raw["parts"][0])
    with pytest.raises(ValueError, match=pattern):
        section.read(raw)


def test_authored_actor_counts_include_the_existing_room_bank():
    raw = json.loads((ROOT / "fixtures/nw06/section-surface/actor-recipe.json").read_bytes())
    actor = section.read(raw, 258, 1536)
    assert (len(actor.parts), sum(len(p.sections) for p in actor.parts)) == (22, 83)
    assert (actor.vertices, actor.index_count) == (2880, 17016)
    assert (actor.vertices+258, actor.index_count+1536) == (3138, 18552)
    with pytest.raises(ValueError, match="combined surface"):
        section.read(raw, 1219, 1536)
