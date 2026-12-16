"""Neutral CPU-only RGT1 source and exact-format checks; no player or DXC."""
from hashlib import sha256
import struct
import unittest

import nw06_retained_procedural as procedural
import nw06_retained_procedural_shaders as shaders
import nw06_retained_procedural_tables as tables
import nwp_retained_procedural as recipe

OWNER, ORDINAL, RECIPE_ID = 10, 2, 152
SHAPES = (
    ("capped_sphere", dict(sectors=8, stacks=4),
     "519b400c2b8e6a5cdf8f7fb500f2d47cb125b20e26a49cf3090bfd892c2361cc"),
    ("closed_torus", dict(major=6, minor=4, outer=.5, inner=.125, phase=.5),
     "8eaa3825bc8aee0fd4d083e49c4adc7a763abe12863bfc6e09f20907e8f6548f"),
    ("unit_box", dict(flags=11),
     "77d6ff7cf05cc47e04e016b4bf36c7d596aa5d2cb478bb376cf3aa13abe9b2a5"),
    ("capped_cylinder", dict(segments=3, bottom_origin=True),
     "30d7eb1bb25e5ae598d29ceaec7cbc696d1f8edb411fec06b82b6e081856041c"),
    ("capped_cylinder", dict(segments=32, bottom_origin=True),
     "9d2c60604fb6923c555cb58dd30214937e5961a1b31ec47df9d99f276468f90f"),
)


def source(*parts):
    return procedural.read(dict(version=6, material=1, source_pass=0,
                                parts=[dict(kind=k, primitive=p, steps=s) for k, p, s in parts]))


def occurrences(kind, triangle_count, vertices, degree, centers=0, cap=0):
    """Independent finite graph envelope, not a call to the production table builder."""
    incidences = vertices * degree + centers * cap
    edge_pairs = vertices * degree * degree + centers * cap * cap
    assert 0 < triangle_count <= 16384 and incidences <= 3 * triangle_count, kind
    assert edge_pairs <= 40 * triangle_count and cap <= 32 and degree <= 8, kind
    return (kind, triangle_count, incidences, edge_pairs)


def domain_ledger():
    for n in range(8, 33):
        for m in range(4, 25):
            yield occurrences("sphere", 2 * n * (m + 1), n * (m + 1), 4, 2, n)
    for n in range(3, 33):
        yield (occurrences("cylinder3", 8, 6, 3) if n == 3 else
               occurrences("cylinder", 4 * n, 2 * n, 4, 2, n))
    for major in range(3, 65):
        for minor in range(3, 17):
            yield occurrences("torus", 2 * major * minor, major * minor, 4)
    for _flag in range(16):
        yield occurrences("box", 12, 8, 3)


def replace_word(data, at, value):
    out = bytearray(data)
    struct.pack_into("<I", out, 4 * at, value)
    return bytes(out)


def directory(name, part=0):
    return 16 + 32 * part + 6 + 2 * tuple(n for n, _ in tables.SECTIONS).index(name)


class ProceduralTablesTests(unittest.TestCase):
    def test_exact_legacy_hlsl_and_typed_source_roster(self):
        for kind, primitive, legacy in SHAPES:
            with self.subTest(kind=kind, primitive=primitive):
                assembly = source((kind, primitive, []))
                self.assertEqual(sha256(shaders.geometry(assembly).encode()).hexdigest(), legacy)
                typed, packet = shaders.geometry_tables(assembly, OWNER, ORDINAL, RECIPE_ID)
                self.assertEqual(typed.count("Buffer<uint> GeometryTables:register(t1);"), 1)
                self.assertNotIn("static const", typed)
                self.assertIn("void " + shaders.TABLE_ENTRY + "(", typed)
                self.assertIn("uint4 row=Part0Corner(lane);", typed)
                for name, _ in tables.SECTIONS:
                    if tables.collect(assembly)[0].rows(name):
                        self.assertIn(f"GeometryTables[{directory(name)}u]", typed)
                rpg = recipe.payload(assembly, OWNER, ORDINAL)
                self.assertEqual(tables.decode(packet, rpg, owner=OWNER, ordinal=ORDINAL,
                                               recipe_id=RECIPE_ID), tables.collect(assembly))

    def test_cases_cover_count_and_nested_mutations(self):
        assembly = source(("capped_sphere", dict(sectors=27, stacks=20), []),
                          ("capped_cylinder", dict(segments=4, bottom_origin=True), []))
        rpg = recipe.payload(assembly, OWNER, ORDINAL)
        original = tables.payload(assembly, OWNER, ORDINAL, RECIPE_ID)
        def read(i):
            return struct.unpack_from("<I", original, i * 4)[0]

        upper, lower, span, corner, face, edge, vertex = (
            read(directory(n)) for n in ("Upper", "Lower", "Span", "Corner", "Face", "Edge", "Vertex"))
        def validate(blob, authority=rpg, **opts):
            return tables.decode(blob, authority, **(dict(owner=OWNER, ordinal=ORDINAL,
                                                           recipe_id=RECIPE_ID) | opts))
        for at, val in ((2, OWNER+1), (3, ORDINAL+1), (4, RECIPE_ID+1),
                        (5, len(original)//4+1), (7, 31), (8, 0), (19, 1),
                        (directory("Ring"), 1), (directory("Upper")+1, 0xffffffff),
                        (directory("Latitude")+1, 20), (directory("Longitude")+1, 28),
                        (upper, 27*21), (lower, 27*21+1), (span, 0xffffffff),
                        (span+1, 2), (corner+1, 0xffffffff), (corner+2, 0xffffffff),
                        (corner+3, 0), (face, read(directory("Span")+1)),
                        (edge+1, read(edge)), (vertex, 27*21+2)):
            with self.subTest(word=at, replacement=val):
                self.assertNotEqual(read(at), val)
                with self.assertRaises(ValueError):
                    validate(replace_word(original, at, val))
        # Deliberately in-bounds foreign provenance: a ring index or a mask
        # can preserve dimensions and nevertheless disagree with the source.
        with self.assertRaisesRegex(ValueError, "noncanonical source"):
            validate(replace_word(original, upper, (read(upper)+1) % (27*21)))
        with self.assertRaises(ValueError):
            validate(original, replace_word(rpg, 2, OWNER+1))
        with self.assertRaises(ValueError):
            validate(original[:-4])
        with self.assertRaises(ValueError):
            validate(original, recipe_id=153)

    def test_closed_relocation_and_repeat(self):
        assembly = source(("capped_sphere", dict(sectors=8, stacks=4), [
            dict(op="cylindrical_uv", mask=0, srt=[1,1,1,0,0,0,1,0,0]),
            dict(op="repeat_normal_offset", srt=[1,1,1,0,0,0,0,0,0], count=21, offset=.125)]))
        rpg = recipe.payload(assembly, OWNER, ORDINAL)
        text, blob = shaders.geometry_tables(assembly, OWNER, ORDINAL, RECIPE_ID)
        self.assertIn("StoreInstance(i,Accumulate(", text)
        self.assertEqual(tables.collect(assembly)[0].lanes, 3 * assembly.triangles)
        mapped = {OWNER:77, RECIPE_ID:310}
        after = tables.relocate(blob, rpg, mapped, owner=OWNER, ordinal=ORDINAL, recipe_id=RECIPE_ID)
        expected = replace_word(replace_word(blob, 2, 77), 4, 310)
        self.assertEqual(after, expected)
        self.assertEqual(tables.decode(after, recipe.relocate(rpg, mapped), owner=77,
                                       ordinal=ORDINAL, recipe_id=310), tables.collect(assembly))
        with self.assertRaises(ValueError):
            tables.relocate(blob, rpg, {OWNER:77, RECIPE_ID:77},
                            owner=OWNER, ordinal=ORDINAL, recipe_id=RECIPE_ID)

    def test_finite_primitive_domain_and_actual_maximum_assembly(self):
        ledger = tuple(domain_ledger())
        self.assertEqual(len(ledger), 1439)
        self.assertEqual(max(t for _, t, _, _ in ledger), 2048)
        self.assertEqual(tables.MAX_BYTES, 7_348_288)
        def sphere(m):
            return "capped_sphere", dict(sectors=32, stacks=m), []

        torus = ("closed_torus", dict(major=64, minor=16, outer=.5, inner=.125, phase=.5), [])
        maximum = source(*([sphere(24)]*8), sphere(23), torus)
        self.assertEqual(maximum.triangles, 16384)
        parts, blob = tables.prepare(maximum, OWNER, ORDINAL, RECIPE_ID)
        for part in parts:
            self.assertLessEqual(len(part.rows("Edge")), 40 * (part.lanes // 3))
        self.assertEqual(sum(p.lanes for p in parts), 3 * 16384)
        self.assertLessEqual(len(blob), tables.MAX_BYTES)
        self.assertEqual(tables.decode(blob, recipe.payload(maximum, OWNER, ORDINAL), owner=OWNER,
                                       ordinal=ORDINAL, recipe_id=RECIPE_ID), parts)
