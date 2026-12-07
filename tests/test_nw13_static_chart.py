"""Portable canonical chart controls. No graph activation or native claims."""
from fractions import Fraction
from hashlib import sha256
import json
from pathlib import Path
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

from film_static_chart import ChartRecipe, PROCEDURE, _round_even, generate, parse_recipe
from nw06_procedural import Noise2DParameters, noise2d_rgba8_bytes


def oracle_pixel(x, y, width, height, seed):
    """Independent Fraction evaluation with explicit modulo hash arithmetic."""
    modulus = 2**32

    def lattice(column, row, octave_seed):
        z = (column * 0x9E3779B9 % modulus) ^ (row * 0x85EBCA6B % modulus) ^ octave_seed
        z = (z ^ (z >> 16)) * 0x7FEB352D % modulus
        z = (z ^ (z >> 15)) * 0x846CA68B % modulus
        return Fraction(z ^ (z >> 16), modulus)

    def smooth(t):
        return 6 * t**5 - 15 * t**4 + 10 * t**3

    value = Fraction(0)
    for i, weight in enumerate((8, 4, 2, 1)):
        f = 8 * 2**i
        u = Fraction(f * (2 * x + 1), 2 * width)
        v = Fraction(f * (2 * y + 1), 2 * height)
        s, t = u.__floor__(), v.__floor__()
        tx, ty = smooth(u - s), smooth(v - t)
        octave_seed = (seed + i * 0x9E3779B9) % modulus
        corners = {(a, b): lattice(s+a, t+b, octave_seed)
                   for a in range(2) for b in range(2)}
        # Sum the four tensor factors independently; no production common
        # denominator or implementation interpolation helper is used.
        value += weight * sum(corners[a, b] * fu * fv
                              for a, fu in enumerate((1-tx, tx))
                              for b, fv in enumerate((1-ty, ty)))
    return round(Fraction(255, 15) * value)


@pytest.mark.parametrize(("seed", "digest"), [
    (1297036693, "4df584b6db1baef7793a996caa246b1dc5f7ed4234980afa242a87471108e10c"),
    (1297036694, "80ca3999df71a6b66140119e952e054eb6a5f76a9cc94d6fb011dd7283d91db8"),
    (1, "65cad0439d5e74cec6b17cd6bb87975f7375c47cef1ff0017310c589e7960236"),
])
def test_reviewed_tiny_charts_match_every_independent_texel(seed, digest):
    recipe = parse_recipe(json.dumps({"procedure": PROCEDURE, "width": 8, "height": 4, "seed": seed}))
    result = generate(recipe)
    assert type(result) is bytes and len(result) == recipe.byte_count == 32
    assert sha256(result).hexdigest() == digest
    assert result == bytes(oracle_pixel(x, y, 8, 4, seed) for y in range(4) for x in range(8))


def test_reviewed_512_chart_hash_work_counts_and_independent_texels():
    recipe = ChartRecipe(512, 512, 1297036693)
    result = generate(recipe)
    assert recipe.byte_count == len(result) == 262144
    assert recipe.octave_evaluations == 1048576
    assert recipe.corner_references == 4194304
    assert sha256(result).hexdigest() == "ab816ac2a2b3f20c21abfbd946f0a7c5352ec3a1169bb4965b97dd9577f9897f"
    assert result == generate(recipe)
    samples = ((0,0), (511,0), (0,511), (511,511), (63,64), (64,63),
               (129,193), (193,129), (255,256), (256,255), (479,73), (73,479), (510,1))
    for x, y in samples:
        assert result[y * recipe.width + x] == oracle_pixel(x, y, recipe.width, recipe.height, recipe.seed)


@pytest.mark.parametrize(("width", "height", "seed"), [(2,512,0), (512,2,2**32-1), (64,16,2**32-2)])
def test_nonsquare_edges_and_uint32_wrap(width, height, seed):
    result = generate(ChartRecipe(width, height, seed))
    assert result == bytes(oracle_pixel(x, y, width, height, seed)
                           for y in range(height) for x in range(width))


def test_quantize_once_round_ties_even_and_true_zero():
    assert [_round_even(n, 100) for n in (249,250,251,349,350,351)] == [2,2,3,3,4,4]
    assert generate(ChartRecipe(2, 2, 321891219)) == bytes((0,117,48,152))


@pytest.mark.parametrize("bad", [
    {"procedure": "value-noise-u8/v2"}, {"width": 0}, {"width": 3}, {"width": 1024},
    {"height": 8192}, {"height": 2**32}, {"height": True}, {"height": "4"},
    {"seed": -1}, {"seed": 2**32}, {"seed": False}, {"seed": {}}, {"seed": []},
    {"scale": 1e308}, {"octaves": 4}, {"normalize": False}, {"format": "rgba32f"},
    {"path": "chart.png"}, {"offset": 0}, {"data": []},
])
def test_invalid_or_inert_member_is_rejected_before_hash_work(monkeypatch, bad):
    import film_static_chart as chart

    def no_tap(*_):
        pytest.fail("invalid source reached the chart lattice")
    monkeypatch.setattr(chart, "hash_coord_u32", no_tap)
    recipe = {"procedure": PROCEDURE, "width": 8, "height": 4, "seed": 1, **bad}
    with pytest.raises(ValueError):
        generate(parse_recipe(json.dumps(recipe)))


@pytest.mark.parametrize("text", [
    '{"procedure":"value-noise-u8/v1","width":8,"height":4,"seed":1.0}',
    '{"procedure":"value-noise-u8/v1","width":8,"height":4,"seed":1e0}',
    '{"procedure":"value-noise-u8/v1","width":8,"height":4,"seed":-0}',
    '{"procedure":"value-noise-u8/v1","width":8,"height":4,"seed":NaN}',
    '{"procedure":"value-noise-u8/v1","width":8,"height":4,"seed":4294967296000000000000}',
    '{"procedure":"value-noise-u8/v1","width":8,"height":4,"seed":1,"seed":1}',
    r'{"procedure":"value-noise-u8/v1","width":8,"height":4,"seed":1,"s\u0065ed":1}',
    '{"procedure":"value-noise-u8/v1","width":8,"height":4}',
    '{"width":8,"height":4,"seed":1}',
    '[]',
])
def test_malformed_or_nonlexical_recipe_does_not_get_defaults(text):
    with pytest.raises(ValueError):
        parse_recipe(text)


def test_source_key_order_normalized_in_recipe_value_only_and_legacy_unaffected():
    a = parse_recipe('{"procedure":"value-noise-u8/v1","width":8,"height":4,"seed":1297036693}')
    b = parse_recipe('{ "seed":1297036693, "height":4, "procedure":"value-noise-u8/v1", "width":8 }')
    assert a == b and len({a,b}) == 1
    assert generate(a) == generate(b)
    with pytest.raises(ValueError, match="validated"):
        generate({"width":8,"height":4,"seed":1297036693})
    legacy = noise2d_rgba8_bytes(Noise2DParameters(width=8, height=4, seed=a.seed))
    assert len(legacy) == 128
    assert sha256(legacy).hexdigest() == "8b2cfa6a40267cb6c364672c8ce5b183ebdfdcc3b83bc42c6106642814ad8fdf"
