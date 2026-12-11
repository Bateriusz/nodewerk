"""Source-derived RGR1 geometry and unchanged historical HLSL."""

from dataclasses import replace
from hashlib import sha256
from pathlib import Path
import struct
from types import SimpleNamespace

import nw03_compiler as compiler
import nw06_retained as retained
import nw06_retained_geometry_recipe as recipe
import nw06_retained_mesh as mesh
import nw06_retained_shaders as shaders

ROOT = Path(__file__).resolve().parents[1]
DEBRIS = ROOT / "samples/debris-village-study/retained-facades.nwgraph"
NEUTRAL = ROOT / "fixtures/nw06/retained-clothing/dual-receiver-fhd.nwgraph"


def rows(payload, ordinal, width):
    start, count = struct.unpack_from("<2I", payload, 32+8*ordinal)
    return list(struct.iter_unpack(f"<{width}I", payload[start:start+4*width*count]))


def test_source_recipe_shares_producer_kernel_while_preserving_literal_hlsl():
    scene = retained.read(compiler.load_graph(DEBRIS))
    a, b = [shaders.recipe_producer(bank, index) for index, bank in enumerate(scene.producers)]
    assert a[0] == b[0]
    assert a[1] != b[1]
    assert "ByteAddressBuffer Recipe:register(t0)" in a[0]
    assert "uint k=fi.z+" in a[0]
    for i, (_, payload) in enumerate((a, b)):
        assert struct.unpack_from("<8I", payload) == (0x31524752, 1, 1, i, 10, len(payload), 13, 0)
        assert len(rows(payload, 10, 2)) == len(scene.producers[i].triangles)
        assert rows(payload, 11, 3) == [corners for _, _, corners in scene.producers[i].triangles]
    rx, receiver = shaders.recipe_receiver(scene)
    assert struct.unpack_from("<8I", receiver) == (0x31524752, 1, 2, 0, 10, len(receiver), 21, 0)
    assert rows(receiver, 13, 1) == [(0,), (632,)]
    assert [word[0] for word in rows(receiver, 18, 46)] == [7, 7, 4, 4, 15]
    assert len(rows(receiver, 12, 1)) == 17_948
    assert "local_face=fid-LoadReceiverFirst(receiver)" in rx
    assert "static const uint2 FragmentFace" not in rx
    assert [sha256(shaders.producer(p).encode()).hexdigest() for p in scene.producers] == [
        "8b3a2186c43b0e12213b5b32ceb5e710b45a3ab131c7346e245a7524a21aeb41",
        "af9f5ad947f766790f4c168a30d6189f6504355d264ef22f8404a6a7f4efd3cd",
    ]
    assert sha256(shaders.receiver_v2(scene).encode()).hexdigest() == \
        "df9460ba2a436eec6eb70c43b1e986aab1fb30c2dcf96bf47c77b4058b7ebfa5"


def test_compaction_uses_original_cylinder_face_and_srt_bits_even_if_first_use_is_dead():
    negative_zero = (1, 1, 1, 0, 0, 0, -0.0, 0, 0)
    identity = (1, 1, 1, 0, 0, 0, 0.0, 0, 0)
    geometry = SimpleNamespace(assembly={
        "prototypes": (
            dict(id=1, kind="box", tessellation=(32, 32, 32), flags=0, srt=negative_zero),
            dict(id=2, kind="cylinder8", tessellation=(8, 1, 1), flags=0, srt=identity),
        ),
        "placements": (dict(prototype=1, steps=(dict(op="drop_faces", mask=63),)),
                       dict(prototype=2, steps=())),
        "transform": identity,
    }, triangles=((1, 7, (0, 1, 2)), (1, 7, (0, 2, 3))))
    tables = recipe.producer_tables(geometry)
    assert tables["Primitive"] == [(2, 0, 0, 0)]
    assert tables["FaceIndex"] == [(0, 4, 7)]
    assert tables["Translation"] == [(0x80000000, 0, 0)]
    assert tables["Placement"] == [(0, 0, 0)]
    assert tables["Step"] == [(3, 0, 0, 0)]
    assert tables["TriangleFace"] == [(0, 0), (0, 0)]


def test_receiver_keeps_an_explicit_empty_source_branch_without_neighbors():
    scene = retained.read(compiler.load_graph(NEUTRAL))
    first, second = scene.receivers
    old = first.recipe["branches"][0]
    empty = dict(old, id=old["id"]+1, steps=(*old["steps"], {"op": "drop_faces", "mask": 3}))
    raw = dict(first.recipe, branches=(empty, old))
    first = replace(first, recipe=raw, faces=mesh.receiver_faces(raw))
    tables = recipe.receiver_tables(replace(scene, receivers=(first, second)))
    assert [p[0] for p in tables["Placement"]] == [0, 1, 2]
    assert [p[1] for p in tables["Primitive"]] == [0, 0, 1]
    assert tables["FragmentFace"] == [(1, 0), (2, 1)]
    assert tables["NormalStart"] == [(i,) for i in range(9)]
    assert tables["NormalFace"] == [(0,)]*4 + [(1,)]*4
