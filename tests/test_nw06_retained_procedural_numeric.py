"""Engine-neutral controls for the assembly6 forward transform domains."""
import struct

import pytest

import nw06_retained_procedural_numeric as numeric


def value(word):
    return struct.unpack(">f", bytes.fromhex(word))[0]


def word(number):
    return struct.pack(">f", number).hex()


def transform(scales, operation="position_srt", translation=(0, 0, 0)):
    return numeric.transform(numeric.read_srt((*scales, 0, 0, 0, *translation), operation))


def test_small_mesh_scale_and_collapse_are_checked_independently():
    scales = tuple(map(value, ("3a83126f", "3f3851ea", "3a83126f")))
    corner = (0., 1., -.5)
    assert tuple(map(word, numeric.mesh_position(corner, transform(scales)))) == (
        "00000000", "3f3851ea", "ba03126f")
    clamped = transform(tuple(max(scale, .125) for scale in scales))
    assert numeric.mesh_position(corner, transform(scales)) != numeric.mesh_position(corner, clamped)
    small = ((0., 0., 0.), (2 ** -12, 0., 0.), (0., 2 ** -12, 0.))
    assert numeric.checked_normal(*small)[2] > 0
    collapse = transform((2 ** -12, 2 ** -12, 1), translation=(64, 64, 0))
    with pytest.raises(ValueError, match="collapsed triangle"):
        numeric.checked_normal(*(numeric.mesh_position(p, collapse) for p in small))


def test_forward_projection_retains_tiny_scale_and_valid_zero():
    tiny = value("32c00000")
    projection = transform((1, tiny, 1), "cubic_uv", (.5, .5, .5))
    assert word(projection.rows[1][1]) == "32c00000"
    a = (0, 1, -.5)
    assert numeric.cubic_uv(a, projection, 2, -1) == (.5, -.5, 0)
    wrong = transform((1, .125, 1), "cubic_uv", (.5, .5, .5))
    assert numeric.cubic_uv(a, wrong, 2, -1) == (.5, -.625, 0)
    assert numeric.cubic_uv(a, projection, 1, +1) == (.5, 0, 0)
    assert numeric.cubic_chart((1, 1, 1)) == (0, +1)
    assert numeric.cubic_chart((0, -1, 1)) == (1, -1)


@pytest.mark.parametrize("scale", (0., -0., -1., 2 ** -28, float("inf")))
def test_foreign_uv_scale_is_rejected(scale):
    with pytest.raises(ValueError, match="scale"):
        transform((1, scale, 1), "cubic_uv")


def test_forward_position_repeat_order_and_regenerated_normal():
    first = transform((2, 1, 1), translation=(1, 0, 0))
    second = transform((1, 1, 1), translation=(0, 2, 0))
    assert numeric.mesh_position((1, 0, 0), numeric.compose(first, second)) == (3, 2, 0)
    normal = numeric.fan_normal((0., 0., 0.), (((1., 0., 0.), (0., 1., 0.)),))
    assert normal == (0., 0., 1.)
    with pytest.raises(ValueError, match="corner normal"):
        numeric.fan_normal((0., 0., 0.), (((1., 0., 0.), (2., 0., 0.)),))
