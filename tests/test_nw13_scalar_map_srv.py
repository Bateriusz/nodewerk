"""Keep the authored Cube's scalar samples while removing literal DXIL tables."""
from __future__ import annotations

import base64
import json
import math
from pathlib import Path
import struct
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

import film_heightfield as maps
import film_scene_table as tables
import nw03_compiler as compiler
import nw13_film as film


def _scene(cue):
    prefix = ROOT / "productions/nw20" / cue
    geo, scene, spec = [json.loads(prefix.with_suffix("." + k + ".json").read_bytes())
                        for k in ("geometry", "scene", "production")]
    source = film.import_graph(geo, scene, spec, source_name=spec["graph"])
    graph, diagnostics = compiler.parse_graph_text(source, source_name=spec["graph"])
    assert graph is not None and not diagnostics
    root = compiler._reachable_shader_roots(graph)[0]
    _, recipes, bounds, authored, settings, _ = film.read_film(graph, root)
    return (film.packed_scene(authored, recipes, bounds, settings["rendering"]["epsilon"]),
            film.emit(graph, root, entry_point="CSMain"), authored)


def _core_end(blob):
    first, count = struct.unpack_from("<2I", blob, 112)
    return first + 4 * count


def _map(w, h, stride, data):
    return maps.ScalarMap({"size": [w, h], "format": "u8" if stride == 1 else "u15le",
                           "data": base64.b64encode(data).decode("ascii")})


def _model(field, height):
    return {"field": {"texture": {"map": field} if field else None},
            "deformation": {"map": height} if height else None}


def test_cube_maps_keep_exact_source_words_and_shared_srv():
    old, old_hlsl, old_scene = _scene("c_pre_b")
    assert struct.unpack_from("<I", old, 4)[0] == 1 and tables.validate(old)
    assert len(old) == _core_end(old) and not maps.scalar_map_tail_size(old_scene.film_surfaces)
    assert "scalarMapWords(" not in old_hlsl
    blob, hlsl, scene = _scene("c_pre_c")
    core = _core_end(blob)
    field, height = maps.scalar_maps(scene.film_surfaces)
    assert (field.width, field.height, field.stride) == (256, 256, 1)
    assert (height.width, height.height, height.stride) == (256, 256, 2)
    assert struct.unpack_from("<I", blob, 4)[0] == 2 and tables.validate(blob)
    assert len(blob) - core == 28 + 192 * 1024
    start = core + maps.SCALAR_MAP_DIRECTORY.size
    assert blob[start:start + len(field.data)] == field.data
    assert blob[start + len(field.data):] == height.data
    assert "Buffer<uint> sceneWords : register(t0)" in hlsl
    assert "sceneWords[base+i/" in hlsl and "scalarMapWords(0u,uint3(256u,256u,1u))" in hlsl
    assert "scalarMapWords(1u,uint3(256u,256u,2u))" in hlsl
    assert "fieldMapWords[" not in hlsl and "heightMapWords[" not in hlsl


def test_scalar_map_v2_rejects_bad_tail_and_preserves_wrapped_samples():
    legacy, _, _ = _scene("c_pre_b")
    field = _map(3, 1, 1, bytes([0, 128, 255]))
    height = _map(3, 1, 2, struct.pack("<3H", 1, 17777, 32767))
    model = _model(field, height)
    tail = maps.pack_scalar_map_tail(model)
    assert len(tail) == maps.scalar_map_tail_size(model)
    core = len(legacy)
    v2 = legacy[:4] + struct.pack("<I", 2) + legacy[8:] + tail
    assert tables.validate(v2)
    for one, two in ((field, None), (None, height)):
        assert tables.validate(v2[:core] + maps.pack_scalar_map_tail(_model(one, two)))
    assert not tables.validate(legacy + tail)
    for malformed in (v2[:core], v2[:-1], v2 + b"\0", v2[:4] + struct.pack("<I", 3) + v2[8:]):
        assert not tables.validate(malformed)
    first = core + maps.SCALAR_MAP_DIRECTORY.size
    for offset in (core, core + 5, core + 12, first + 3, first + 4 + 1, len(v2) - 1):
        malformed = bytearray(v2)
        malformed[offset] ^= 0x80
        assert not tables.validate(malformed)

    def check_map(texture, offset):
        def texel(x, y):
            idx = (y % texture.height) * texture.width + x % texture.width
            lanes = 4 // texture.stride
            word = struct.unpack_from("<I", v2, offset + 4 * (idx // lanes))[0]
            return ((word >> (idx % lanes * 8 * texture.stride)) & texture.maximum) / texture.maximum
        for u, v in ((0, 0), (1, 1), (-1, -1), (-.25, .75), (1.3, -2.0),
                     (.5 / texture.width, .5), ((texture.width - .5) / texture.width, 1.)):
            x, y = (u % 1) * texture.width - .5, (v % 1) * texture.height - .5
            i, j = math.floor(x), math.floor(y)
            a, b = x - i, y - j
            value = ((1 - b) * ((1 - a) * texel(i, j) + a * texel(i + 1, j))
                     + b * ((1 - a) * texel(i, j + 1) + a * texel(i + 1, j + 1)))
            assert value == pytest.approx(texture.sample(u, v), abs=1e-12)

    check_map(field, first)
    check_map(height, first + maps.padded_bytes(len(field.data)))
