"""Source-demand controls for R3, not production admission tests."""
import math
from pathlib import Path
import struct
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
from film_directional_inputs import canonical_toward, directional_rows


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
