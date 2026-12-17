"""Neutral fixed-row and signed transfer controls; no source demo inputs."""
from dataclasses import replace
from pathlib import Path
import sys
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from nw06_perlin15 import (ADD15, FIELDS, MAX_PERLIN_WORDS, PERLIN15, f32, octave_weights,
                           packed_tables, quintic, read, reference_texel, saturated_add,
                           signed_scale)


def perlin_node(**overrides):
    values = {"width": 16, "height": 8, "frequency": 1, "octaves": 2, "seed": 7,
              "fadeoff": ".625", "amplitude": ".75", "gamma": ".75",
              **dict(zip(("low_r", "low_g", "low_b", "low_a"), (200, 64, 4, 192), strict=True)),
              **dict(zip(("high_r", "high_g", "high_b", "high_a"), (28, 16, 240, 64), strict=True))}
    values.update(overrides)
    return SimpleNamespace(operator_id=PERLIN15, version="1.0.0", frequency="initialization",
                           residency="logical", inputs={}, history=None,
                           params={k: (str(v),) for k,v in values.items()})


def test_packed_neutral_vectors_and_join_before_quantization():
    recipe = read(perlin_node())
    assert octave_weights(recipe) == (16384,10240)
    assert reference_texel(recipe,1,1) == ((15522,5382,14476,17096),11652,(-14586,-17036))
    assert reference_texel(recipe,15,7) == ((10516,3986,21342,13372),19860,(14586,6327))
    right, index, rows = reference_texel(recipe,5,7)
    assert (right,index,rows) == ((14306,5042,16144,16192),13544,(-20086,7910))
    left = (12976,28140,21844,21972)
    joined = saturated_add(left,right)
    assert joined == (27282,32767,32767,32767)
    assert tuple(lane>>7 for lane in joined) == (213,255,255,255)
    assert tuple(min(255,(a>>7)+(b>>7)) for a,b in zip(left,right,strict=True)) == (212,255,255,255)


@pytest.mark.parametrize("value,amp", [
    (-376000,16384),(-65537,16383),(-65536,1),(-1,1),(0,1),(65535,16384),
    (376000,16384),(-375999,16384),(-17,0),
])
def test_signed_floor_split(value,amp):
    assert signed_scale(value,amp) == value*amp//65536


def test_maximum_finite_table_shape_and_grid_bound():
    recipe = read(perlin_node(width=1024,height=1024,frequency=0,octaves=4,fadeoff=1))
    perm,pairs,poly,gamma = packed_tables(recipe)
    assert tuple(map(len,(perm,pairs,poly,gamma))) == (128,256,512,513)
    assert sum(map(len,(perm,pairs,poly,gamma))) == MAX_PERLIN_WORDS
    assert tuple((perm[0]>>(8*i))&255 for i in range(4)) == (114,190,240,252)
    assert tuple((pairs[0]>>n)&65535 for n in (0,16)) == ((-11910)&65535,26806)
    assert gamma[0]&65535 == 0 and gamma[-1] == 65534
    rows = (i/1024 for i in range(1025))
    for t in rows:
        q = quintic(t)
        assert 0 <= q <= 1
        assert f32(t*f32(1-q)) + abs(f32(f32(t-1)*q)) <= .5
    with pytest.raises(ValueError,match="outside its lattice"):
        reference_texel(recipe,1024,0)


@pytest.mark.parametrize("field,value", [
    ("width", 15),("height", 4096),("width","1e1"),("frequency",8),("octaves",5),("seed",256),
    ("amplitude","1e-500"),("amplitude","1e-41"),("gamma","0,75"),("fadeoff","inf"),
    ("fadeoff", "0x1"),("low_a",256),("high_r",True),
])
def test_rejects_malformed_and_unsupported_perlin_fields(field,value):
    with pytest.raises(ValueError,match="perlin15"):
        read(perlin_node(**{field:value}))


def test_typed_parameters_are_closed():
    node = perlin_node()
    assert set(node.params) == set(FIELDS)
    for name,value in (("operator_id",ADD15),("version","2.0.0"),("inputs",{"noise": ("source","out")}),
                       ("frequency","frame"),("residency","gpu"),("history",0)):
        node = perlin_node()
        setattr(node,name,value)
        with pytest.raises(ValueError,match="input-free"):
            read(node)
    for params in ({"mode": ("0",)},{"amplitude": (".5",".7")}):
        node=perlin_node()
        node.params.update(params)
        with pytest.raises(ValueError,match="perlin15"):
            read(node)
    node=perlin_node()
    del node.params["seed"]
    with pytest.raises(ValueError,match="exactly"):
        read(node)
