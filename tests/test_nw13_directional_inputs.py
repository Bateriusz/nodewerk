"""Source-demand controls for R3, not production admission tests."""
import math
from pathlib import Path
import struct
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
from film_directional_inputs import _round_unit_axis, canonical_toward, directional_rows


def light(**changes):
    return dict(id='sun', type='directional', toward=[3, 0, -4], color=[1, .5, -0.0], intensity=2) | changes


def test_exact_bits_and_sign():
    row, = directional_rows([light()])
    assert row.toward_bits == (0x3f19999a, 0, 0xbf4ccccd)
    assert row.toward_hlsl == 'asfloat(uint3(0x3f19999au,0x00000000u,0xbf4ccccdu))'
    reversed_row, = directional_rows([light(toward=[-3, -0.0, 4])])
    assert reversed_row.toward_bits == (0xbf19999a, 0, 0x3f4ccccd)
    assert struct.pack('<f', row.color[2]) == b'\0' * 4


def test_scale_before_normalization():
    expected = canonical_toward([1, 1, -1])
    assert canonical_toward([1e308, 1e308, -1e308]) == expected
    assert canonical_toward([5e-324, 5e-324, -5e-324]) == expected
    assert abs(math.hypot(*expected) - 1) < 2**-23


def test_row_indices_not_filtered_ordinals_or_sorted_ids():
    legacy = dict(id='legacy', type='directional', position=[1, 2, 3], range=8)
    point = dict(id='point', type='point')
    first, second = directional_rows([legacy, light(id='z'), point, light(id='a')])
    assert [(first.index, first.id), (second.index, second.id)] == [(1, 'z'), (3, 'a')]
    assert directional_rows([legacy, point]) == ()
    assert legacy == dict(id='legacy', type='directional', position=[1, 2, 3], range=8)


@pytest.mark.parametrize('vector', [[0, -0.0, 0], [1, 2], [1, 2, 3, 4], [True, 0, 1],
                                    [float('inf'), 0, 1], [float('nan'), 0, 1], [10**400, 0, 1], '123'])
def test_bad_vectors_reject(vector):
    with pytest.raises(ValueError):
        canonical_toward(vector)


@pytest.mark.parametrize('changes', [dict(type='point'), dict(position=[0, 0, 0]), dict(range=10),
                                     dict(direction_track=[]), dict(position_track=[]), dict(id=''),
                                     dict(color=[1, 1, 1e100]), dict(intensity=1e100),
                                     dict(intensity=-1e-100), dict(intensity=True)])
def test_invalid_opted_row_rejects(changes):
    with pytest.raises(ValueError):
        directional_rows([light(**changes)])


@pytest.mark.parametrize('key', ['id', 'type', 'color', 'intensity'])
def test_missing_required_fields_reject(key):
    row = light()
    del row[key]
    with pytest.raises(ValueError):
        directional_rows([row])


@pytest.mark.parametrize(("component", "known_bits"), [
    (1.7320506699178533, 0x3f000001),
    (0.0002441406304569684, 0x3f7fffff),
])
def test_literal_component_rounds_to_exact_side_of_binary32_midpoint(component, known_bits):
    row, = directional_rows([light(toward=[1, component, 0])])
    reverse, = directional_rows([light(toward=[-1, component, -0.0])])
    assert row.toward_bits[0] == known_bits
    assert reverse.toward_bits[0] == known_bits | 0x80000000
    assert row.toward_bits[2] == reverse.toward_bits[2] == 0



@pytest.mark.parametrize(("numerator", "denominator", "lower", "upper", "even"), [
    (1, 2**150, 0, 1, 0),  # zero/subnormal
    (3, 2**150, 1, 2, 2),  # two subnormals
    (2**24-1, 2**150, 0x007fffff, 0x00800000, 0x00800000),  # subnormal/normal
    (2**24+1, 2**25, 0x3f000000, 0x3f000001, 0x3f000000),  # just above 1/2
    (2**25-1, 2**25, 0x3f7fffff, 0x3f800000, 0x3f800000),  # just below 1
])
def test_exact_rounding_helper_midpoint_and_both_sides(numerator, denominator, lower, upper, even):
    # These are actual rational midpoints of adjacent output encodings,
    # supplied directly to the helper; no vector tie is assumed.
    square, length_square = numerator**2, denominator**2
    assert _round_unit_axis(square-1, length_square) == lower
    assert _round_unit_axis(square, length_square) == even
    assert _round_unit_axis(square+1, length_square) == upper


def test_signed_subnormal_boundary_and_canonical_zero():
    halfway = math.ldexp(1.0, -150)
    above = math.nextafter(halfway, math.inf)
    below = math.nextafter(halfway, 0.0)
    row, = directional_rows([light(toward=[1, above, -above])])
    assert row.toward_bits == (0x3f800000, 1, 0x80000001)
    row, = directional_rows([light(toward=[1, below, -halfway])])
    assert row.toward_bits == (0x3f800000, 0, 0)
    tiny = math.ldexp(1.0, -1074)
    row, = directional_rows([light(toward=[sys.float_info.max, -tiny, tiny])])
    assert row.toward_bits == (0x3f800000, 0, 0)


def test_exact_power_of_two_rescaling_across_binary64_input_range():
    vector = (3, -4, 12)
    expected = canonical_toward(vector)
    for exponent in (-1074, -1022, -149, 1018):
        assert canonical_toward(tuple(math.ldexp(axis, exponent) for axis in vector)) == expected
