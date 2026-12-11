"""Matched representation checks, including actual admitted source when available."""
from copy import deepcopy
import hashlib
from pathlib import Path
import struct
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tools/ci"),str(ROOT / "tools")]
import retained_pso_variants as variants


def _fixture():
    # Distinct bits/integers make swapped tables and wrong offsets observable.
    tables, declarations, body = {}, [], []
    for i,(name, kind, width) in enumerate(variants.TABLES):
        rows = [tuple((0x3f000000 if kind.startswith("float") else 0)+i*100+j*10+k
                      for k in range(width)) for j in range(2)]
        tables[name] = rows
        def row(words):
            if kind=="float3":
                return "asfloat(uint3("+",".join(f"0x{x:08x}u" for x in words)+"))"
            if kind=="float3x3":
                return "float3x3("+",".join(f"asfloat(0x{x:08x}u)" for x in words)+")"
            return kind+"("+",".join(f"{x}u" for x in words)+")"
        declarations.append(f"static const {kind} {name}[2]={{"+",".join(map(row,rows))+"};\n")
        body.append(f"{kind} x{i}={name}[id.x+1u];\n")
    return "".join(declarations)+"void F(uint3 id){\n"+"".join(body)+"}\n",tables


def test_retained_representation_preserves_all_words_and_reads():
    static, expected = _fixture()
    srv, raw, layout = variants.rewrite(static,expected)
    assert variants.emitted_tables(static)==expected
    variants.verify_buffer(raw,layout,expected)
    assert len(layout)==12
    assert "static const" not in srv
    assert "ByteAddressBuffer Recipe : register(t0);" in srv
    for (name,kind,width),entry in zip(variants.TABLES,layout,strict=True):
        assert f"Load{name}(id.x+1u)" in srv
        assert entry["stride"]==4*width
        assert entry["count"]==2
        assert struct.unpack_from(f"<{width}I",raw,entry["offset"])==expected[name][0]
    assert "float3x3(asfloat(Recipe.Load(a+0u))" in srv
    assert "asfloat(Recipe.Load(a+32u))" in srv
    assert "ReadRecipeCS" in variants.table_read_shader(len(raw)//4)


def test_retained_representation_rejects_bad_declarations_and_source():
    static, expected = _fixture()
    for wrong in (static.replace("Scale[2]", "Scale[3]", 1),
                  static.replace("0x3f000000u", "0x3f000001u", 1),
                  static.replace("uint4 Primitive", "uint3 Primitive", 1),
                  static.replace("Step[id.x+1u]", "Step[id.x[0]]"),
                  static.replace("Scale[id.x+1u]", "float3(0,0,0)")):
        with pytest.raises(ValueError):
            variants.rewrite(wrong,expected)
    changed=deepcopy(expected)
    changed["Rotation"][0]=(0,)*9
    with pytest.raises(ValueError,match="independent source"):
        variants.rewrite(static,changed)


def test_retained_representation_rejects_layout_and_word_mutations():
    static, expected = _fixture()
    _,raw,layout=variants.rewrite(static,expected)
    wrong=deepcopy(layout)
    wrong[1]["offset"],wrong[2]["offset"]=wrong[2]["offset"],wrong[1]["offset"]
    with pytest.raises(ValueError,match="layout differs"):
        variants.verify_buffer(raw,wrong,expected)
    wrong=bytearray(raw)
    a,b=layout[1]["offset"],layout[2]["offset"]
    wrong[a:a+4],wrong[b:b+4]=wrong[b:b+4],wrong[a:a+4]
    with pytest.raises(ValueError,match="words differ"):
        variants.verify_buffer(bytes(wrong),layout,expected)
    for invalid in (raw[:-4],raw+b"\0"*4):
        with pytest.raises(ValueError):
            variants.verify_buffer(invalid,layout,expected)


def test_retained_neutral_uses_frozen_source_and_stock_generator():
    recipe=variants.neutral_recipe()
    scene=variants.admit(recipe,[1])
    assert len(scene.triangles)==58
    static,srv,raw,layout=variants.generate(scene)
    expected=variants.expected_tables(scene)
    variants.verify_buffer(raw,layout,expected)
    assert len(expected["FaceIndex"])==38
    assert len(expected["Corner"])==152
    assert len(expected["Step"])==11
    assert "if(i>=174u)return;" in static and "if(i>=174u)return;" in srv
    assert "Indices[i]=i;" in srv
    assert "RWByteAddressBuffer Vertices:register(u0);" in srv
    assert "RWBuffer<uint> Indices:register(u1);" in srv
