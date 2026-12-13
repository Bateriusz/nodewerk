"""Neutral convex ray geometry and selected finite-normal contracts."""
from fractions import Fraction
import math
from pathlib import Path
import struct
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import film_convex_hlsl as hlsl
import film_convex_runtime as runtime


def _box(center=(0, 0, 0), half=(1, 1, 1), rows=((1, 0, 0), (0, 1, 0), (0, 0, 1))):
    return tuple(tuple(sign*x for x in row) +
                 (half[k] + sign*sum(a*b for a, b in zip(row, center)),)
                 for k, row in enumerate(rows) for sign in (-1, 1))


def _exact_boundary(planes, origin, direction, begin, end):
    """Independent exact half-line oracle in t, without endpoint fractions."""
    q = Fraction
    origin, direction = tuple(map(q, origin)), tuple(map(q, direction))
    begin, end = q(begin), q(end)
    enter, leave = begin, end
    outside, on, exit_defined = False, False, False
    for *normal, offset in planes:
        a = sum(q(n)*o for n, o in zip(normal, origin)) - q(offset)
        b = sum(q(n)*v for n, v in zip(normal, direction))
        at_begin = a + b*begin
        outside |= at_begin > 0
        on |= at_begin == 0
        if b == 0:
            if a > 0:
                return None
        elif b > 0:
            boundary = -a/b
            if boundary <= end:
                exit_defined = True
            leave = min(leave, boundary)
        else:
            enter = max(enter, -a/b)
    if enter > leave:
        return None
    if outside:
        return enter
    if on:
        return begin
    return leave if exit_defined else None


def _intersect(planes, origin, direction, begin=0, end=12, scale=1, ray_end=16, **kw):
    return runtime.intersect(planes, origin, direction, begin, end, scale, ray_end,
                             scale_min=2.0**-40, scale_max=2.0**60, **kw)


@pytest.mark.parametrize("center,half,rows,origin,direction,begin,end", [
    ((0, 0, 0), (1, 1, 1), ((1, 0, 0), (0, 1, 0), (0, 0, 1)), (0, 0, -3), (0, 0, 1), 0, 6),
    ((2, -1, 1), (.5, .75, .25), ((1, 0, 0), (0, 1, 0), (0, 0, 1)), (2, -1, -3), (0, 0, 1), 0, 6),
    ((0, 0, 0), (1, .5, .75), ((1, .25, 0), (-.25, 1, 0), (0, 0, 1)), (-3, .125, 0), (1, 0, 0), 0, 6),
    ((0, 0, 0), (1, 1, 1), ((1, 0, 0), (0, 1, 0), (0, 0, 1)), (0, 0, -3), (0, 0, 1), 2.5, 6),
    ((0, 0, 0), (1, 1, 1), ((1, 0, 0), (0, 1, 0), (0, 0, 1)), (0, 0, -3), (0, 0, 1), 2, 6),
    ((0, 0, 0), (1, 1, 1), ((1, 0, 0), (0, 1, 0), (0, 0, 1)), (0, 0, -3), (0, 0, 1), 2.5, 3.5),
    ((0, 0, 0), (1, 1, 1), ((1, 0, 0), (0, 1, 0), (0, 0, 1)), (2, 0, -3), (0, 0, 1), 0, 6),
    ((0, 0, 0), (1, 1, 1), ((1, 0, 0), (0, 1, 0), (0, 0, 1)), (1, 0, -3), (0, 0, 1), 0, 6),
    ((0, 0, 0), (1, 1, 1), ((1, 0, 0), (0, 1, 0), (0, 0, 1)), (-2, 0, 0), (math.sqrt(.5), math.sqrt(.5), 0), 0, 4),
])
def test_boundary_matches_independent_half_lines(center, half, rows, origin, direction, begin, end):
    planes = _box(center, half, rows)
    expected = _exact_boundary(planes, origin, direction, begin, end)
    result = _intersect(planes, origin, direction, begin, end)
    if expected is None:
        assert result is None
    else:
        assert result == pytest.approx(float(expected), abs=2e-6)
    assert _intersect(tuple(reversed(planes)), origin, direction, begin, end) == result


def test_intersection_preserves_nearest_boundary_and_child_transform():
    first = _box((.25, 0, 0), (1, 1, 1))
    second = _box((0, .125, 0), (.75, .5, 1), ((1, .5, 0), (-.5, 1, 0), (0, 0, 1)))
    planes = first + second
    origin, direction = (-3, 0, .25), (1, 0, 0)
    expected = _exact_boundary(planes, origin, direction, 0, 8)
    assert expected is not None
    assert _intersect(planes, origin, direction, end=8) == pytest.approx(float(expected), abs=2e-6)
    # Dropping the tighter child changes the actual nearest surface.
    assert float(expected) - _intersect(first, origin, direction, end=8) == 1/16


def test_local_t_is_converted_once_and_world_end_is_exclusive_in_caller():
    planes = _box()
    local = _intersect(planes, (0, 0, -3), (0, 0, 1), end=6, scale=2, ray_end=1)
    assert local == 2
    assert runtime.world_distance(local, 2) == 1
    assert not runtime.world_distance(local, 2) < 1
    inside = _intersect(planes, (0, 0, -3), (0, 0, 1), begin=2.5, end=6, scale=2, ray_end=3)
    assert inside == 4
    assert runtime.world_distance(inside, 2) == 2


def test_finite_end_clamp_does_not_invent_an_inside_exit():
    maximum = struct.unpack("<f", struct.pack("<I", 0x7f7fffff))[0]
    assert _intersect(_box(), (0, 0, 0), (0, 0, 1), end=maximum, ray_end=.5) is None
    assert _intersect(_box(), (0, 0, -3), (0, 0, 1), end=maximum, ray_end=3) == pytest.approx(2, abs=1e-6)


@pytest.mark.parametrize("end,hit", [(1-2.0**-24, False), (1, True), (1+2.0**-23, True), (.99, False), (1.01, True)])
def test_inside_end_neighbours_use_an_actual_exit(end, hit):
    result = _intersect(_box(), (0, 0, 0), (0, 0, 1), end=end, ray_end=2)
    assert (result is not None) is hit
    if hit:
        assert result == 1


def test_static_empty_outer_box_skips_ambiguous_near_contact_but_equality_does_not():
    value = lambda word: struct.unpack("<f", struct.pack("<I", word))[0]
    half, right = value(0x358637be), value(0x358637bf)
    planes = _box((-half, 0, 0), (half, 1, 1)) + _box((right, 0, 0), (half, 1, 1))
    assert Fraction(right) - Fraction(half) == Fraction(1, 2**43)
    assert _intersect(planes, (-3, 0, 0), (1, 0, 0), begin=runtime.f32(2.994), end=runtime.f32(3.006)) == 3
    assert _intersect(planes, (-3, 0, 0), (1, 0, 0), begin=runtime.f32(2.994), end=runtime.f32(3.006), empty=True) is None
    contact = _box((-half, 0, 0), (half, 1, 1)) + _box((half, 0, 0), (half, 1, 1))
    assert _intersect(contact, (-3, 0, 0), (1, 0, 0), begin=runtime.f32(2.994), end=runtime.f32(3.006)) == 3


@pytest.mark.parametrize("origin,direction,scale,begin,end,ray_end", [
    ((math.nan, 0, 0), (0, 0, 1), 1, 0, 2, 3),
    ((0, 0, 0), (math.nan, 0, 1), 1, 0, 2, 3),
    ((0, 0, 0), (0, math.inf, 1), 1, 0, 2, 3),
    ((0, 0, 0), (0, 0, 1), 0, 0, 2, 3),
    ((0, 0, 0), (0, 0, 1), 2.0**-50, 0, 2, 3),
    ((0, 0, 0), (0, 0, 1), 1, -1, 2, 3),
    ((0, 0, 0), (0, 0, 1), 1, 0, math.inf, 3),
    ((0, 0, 0), (0, 0, 1), 1, 0, 2, 0),
])
def test_invalid_selected_query_has_no_hit(origin, direction, scale, begin, end, ray_end):
    assert _intersect(_box(), origin, direction, scale=scale, begin=begin, end=end, ray_end=ray_end) is None


def test_rne_precedes_output_ftz_at_the_minimum_normal_boundary():
    word = lambda x: struct.unpack("<I", struct.pack("<f", x))[0]
    midpoint = 2.0**-126 * (1-2.0**-24)
    assert word(runtime.f32(midpoint)) == 0x00800000
    assert word(runtime.f32(-midpoint)) == 0x80800000
    assert word(runtime.f32(math.nextafter(midpoint, 0))) == 0
    assert word(runtime.f32(-2.0**-140)) == 0x80000000


@pytest.mark.parametrize("gradient", [(3, 4, 0), (1e-20, -2e-20, 3e-20), (1e30, -2e30, 3e30), (2.0**-126, 0, 0)])
def test_selected_regular_normal_is_finite_and_retains_direction(gradient):
    result = runtime.normal(gradient)
    length = math.hypot(*gradient)
    expected = tuple(x/length for x in gradient)
    assert all(map(math.isfinite, result))
    assert math.hypot(*result) == pytest.approx(1, abs=32*2.0**-24)
    assert result == pytest.approx(expected, abs=32*2.0**-24)


@pytest.mark.parametrize("gradient", [(0, 0, 0), (2.0**-140, 0, 0), (math.nan, 0, 1), (math.inf, 0, 1), (1e38, 0, 0)])
def test_selected_zero_or_defensive_normal_is_finite(gradient):
    assert runtime.normal(gradient) == (0, 0, 0)


def test_shared_face_keeps_geometry_and_a_defined_zero_normal():
    planes = _box((-1, 0, 0)) + _box((1, 0, 0))
    assert _intersect(planes, (-3, 0, 0), (1, 0, 0), end=6) == 3

    def field(point):
        def distance(center):
            q = tuple(abs(x-c)-1 for x, c in zip(point, center))
            return math.hypot(*(max(x, 0) for x in q)) + min(max(q), 0)
        return max(distance((-1, 0, 0)), distance((1, 0, 0)))

    gradient = []
    for axis in range(3):
        plus, minus = [0, 0, 0], [0, 0, 0]
        plus[axis], minus[axis] = .003, -.003
        gradient.append(field(plus) - field(minus))
    normal = runtime.normal(gradient)
    assert normal == (0, 0, 0)
    ray, toward = (1, 0, 0), (0, 1, 0)
    assert sum(a*b for a, b in zip(normal, toward)) == 0
    assert tuple(ray[i]-2*sum(a*b for a, b in zip(ray, normal))*normal[i] for i in range(3)) == ray


def test_emitter_retains_canonical_words_and_local_t_boundary():
    source = hlsl.clip_function("convexField0", _box(), 1, 2)
    assert "-0x1.0000000000000p+0f" in source
    assert all(f"static const float {name}[6]" in source
               for name in ("planeX","planeY","planeZ","planeOffset"))
    assert "precise float localDistance=begin+span*fraction;" in source
    assert "return localDistance;" in source
    assert "worldDistance" not in source and "localDistance/scale" not in source
    assert source.count("[loop]") == 1
    assert "Texture" not in source and "Buffer" not in source
    assert hlsl.float_literal(-0.0) == "asfloat(0x80000000u)"
    assert hlsl.constant_literal(-0.0) == "-0x0.0p+0f"
    for word in (0x00800000,0x3f800001,0x7f7fffff,0x80800000,0xbf800001,0xff7fffff):
        value=struct.unpack("<f",struct.pack("<I",word))[0]
        assert struct.pack("<f",float.fromhex(hlsl.constant_literal(value)[:-1])) == struct.pack("<I",word)
    empty = hlsl.clip_function("emptyField", _box(), 1, 2, empty=True)
    assert "return -1.0;" in empty and "[loop]" not in empty and "planes[" not in empty
    assert "[noinline]" not in hlsl.normal_function()


@pytest.mark.parametrize("bad", [math.inf, math.nan, 2.0**-140, .1])
def test_emitter_rejects_noncanonical_final_plane_words(bad):
    with pytest.raises(ValueError, match="canonical|finite"):
        hlsl.clip_function("invalidField", ((1, 0, 0, bad),), 1, 2)
