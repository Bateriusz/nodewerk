"""Neutral CPU-only RGT1 source and exact-format checks; no player or DXC."""
from hashlib import sha256
from pathlib import Path
import struct
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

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
        for minor in range(3, 342):
            if major * minor > 1024:
                break
            yield occurrences("torus", 2 * major * minor, major * minor, 4)
    for _flag in range(16):
        yield occurrences("box", 12, 8, 3)


def replace_word(data, at, value):
    out = bytearray(data)
    struct.pack_into("<I", out, 4 * at, value)
    return bytes(out)


def directory(name, part=0):
    return 16 + 32 * part + 6 + 2 * tuple(n for n, _ in tables.SECTIONS).index(name)


def _cycle(seed, successor):
    order = []
    at = seed
    while not order or at != seed:
        if len(order) == len(successor):
            raise AssertionError("half-edge successor did not close at its start")
        order.append(at)
        at = successor[at]
    return tuple(order)


def observe_sphere(n, m):
    """Observe actual stock UV split topology; derive fan multiplicity independently."""
    from nw06_retained_prototype import _HalfEdges

    half = _HalfEdges(n)
    for _ in range(m):
        half.extrude(1)
    caps = half.fan_cap(0), half.fan_cap(1)
    welded = n * (m + 1) + 2
    assert len(half.parent) == welded
    original = tuple(half.v)
    successor = tuple(p ^ 1 for p in half.prev)
    assert sorted(successor) == list(range(len(original)))
    start_for = {}
    cycles = {}
    for h, owner in enumerate(original):
        start_for.setdefault(owner, h)
    for owner, start in start_for.items():
        ring = _cycle(start, successor)
        assert all(original[h] == owner for h in ring)
        destinations = {original[half.n[h]] for h in ring}
        assert len(destinations) == len(ring) and owner not in destinations
        if owner < welded - 2:
            assert len(ring) <= 8
            assert all(abs(owner // n - other // n) <= 1 or other >= welded - 2 for other in destinations)
        else:
            assert len(ring) == n
            assert destinations == set(caps[owner - (welded - 2)])
        cycles[owner] = len(ring)
    assert len(cycles) == welded and sum(cycles.values()) == len(original)

    half.crease_uv({0, *(n * j + n - 1 for j in range(1, m + 1)), welded - 2, welded - 1})
    assert successor == tuple(p ^ 1 for p in half.prev)
    last = {alias: h for h, alias in enumerate(half.v)}
    assert set(last) == set(range(len(half.parent)))
    assert all(half.parent[alias] == original[h] for h, alias in enumerate(half.v))
    alias_counts = {}
    row_count = 0
    rotations = set()
    for alias, start in last.items():
        owner = half.parent[alias]
        ring = _cycle(start, successor)
        ends = tuple(half.parent[half.v[half.n[h]]] for h in ring)
        assert len(ends) == cycles[owner] and len(ends) > 0
        assert all(0 <= v < welded for v in ends)
        alias_counts[owner] = alias_counts.get(owner, 0) + 1
        row_count += len(ends)
        rotations.add((owner, ends))
    assert all(0 < alias_counts[owner] <= degree for owner, degree in cycles.items())
    bounds = sum(degree * degree for degree in cycles.values())
    assert len(rotations) <= len(last) and row_count <= bounds <= 40 * (2 * n * (m + 1))
    return (len(original), len(last), len(rotations), row_count,
            max(alias_counts.values()), max(cycles[v] for v in range(welded - 2)))


def observed_corner_bounds(part):
    """Build the fan polygon incidence from source faces, not emitted tables."""
    seed = procedural.seed(part)
    degrees = [0] * len(seed.points)
    for face in seed.faces:
        # Keep each original polygon as one face except the explicit center fan.
        if face.fan is None:
            polygons = (face.corners,)
        else:
            edges = zip(face.corners, face.corners[1:] + face.corners[:1], strict=True)
            polygons = tuple((face.fan, a, b) for a, b in edges)
        for polygon in polygons:
            for v in polygon:
                degrees[v] += 1
    return tuple(degrees)


def observe_emitted_fan(part):
    degrees = observed_corner_bounds(part)
    table = tables.part_tables(part)
    edges = table.rows("Edge")
    assert len(edges) <= sum(d*d for d in degrees)
    for vertex, _, start, count in table.rows("Corner"):
        assert 0 < count <= degrees[vertex] and start + count <= len(edges)
        assert all(a != b and a != vertex and b != vertex and
                   0 <= a < len(degrees) and 0 <= b < len(degrees) for a,b in edges[start:start+count])
    return len(edges)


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
        self.assertIn("Part0Placement(i);\n    if(i>=DrawTable[row+4u])return;", text)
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

    def test_torus_table_boundaries_and_authority(self):
        def torus(major, minor):
            return source(("closed_torus", dict(major=major, minor=minor,
                                                outer=.5, inner=.125, phase=.5), []))

        # Invalid ownership must be refused before building any topology.
        from unittest.mock import patch
        a, b = torus(24, 37), torus(37, 24)
        with patch.object(tables, "collect", side_effect=AssertionError("built unowned topology")):
            for owner, recipe_id in ((0, RECIPE_ID), (OWNER, OWNER), (OWNER, 0x100000000)):
                with self.subTest(owner=owner, recipe_id=recipe_id), self.assertRaisesRegex(
                        ValueError, "distinct nonzero owner/recipe IDs"):
                    tables.prepare(a, owner, ORDINAL, recipe_id)

        # Equal dispatch and byte sizes do not make a foreign assembly valid.
        rpgs = tuple(recipe.payload(assembly, OWNER, ORDINAL) for assembly in (a, b))
        pairs = tuple(tables.prepare(assembly, OWNER, ORDINAL, RECIPE_ID) for assembly in (a, b))
        self.assertEqual(pairs[0][0][0].lanes, pairs[1][0][0].lanes)
        self.assertEqual(len(pairs[0][1]), len(pairs[1][1]))
        self.assertNotEqual(pairs[0][1], pairs[1][1])
        new_owner, new_recipe = 77, 310
        ids = {OWNER: new_owner, RECIPE_ID: new_recipe}
        for i, (parts, blob) in enumerate(pairs):
            relocated = tables.relocate(blob, rpgs[i], ids, owner=OWNER,
                                        ordinal=ORDINAL, recipe_id=RECIPE_ID)
            right = recipe.relocate(rpgs[i], ids)
            wrong = recipe.relocate(rpgs[1 - i], ids)
            self.assertEqual(tables.decode(relocated, right, owner=new_owner,
                                           ordinal=ORDINAL, recipe_id=new_recipe), parts)
            with self.assertRaisesRegex(ValueError, "owner, ordinal or recipe digest"):
                tables.decode(relocated, wrong, owner=new_owner,
                              ordinal=ORDINAL, recipe_id=new_recipe)

        for major, minor in ((3, 342), (64, 17), (65, 3)):
            with self.subTest(major=major, minor=minor), self.assertRaises(ValueError):
                torus(major, minor)
        for major, minor in ((3, 341), (32, 32), (64, 16)):
            with self.subTest(major=major, minor=minor):
                assembly = torus(major, minor)
                parts, blob = tables.prepare(assembly, OWNER, ORDINAL, RECIPE_ID)
                rpg = recipe.payload(assembly, OWNER, ORDINAL)
                self.assertEqual(parts[0].lanes, 6 * major * minor)
                self.assertEqual(blob[32:64], sha256(replace_word(rpg, 2, 0)).digest())
                def decode(data):
                    return tables.decode(data, rpg, owner=OWNER, ordinal=ORDINAL,
                                         recipe_id=RECIPE_ID)
                self.assertEqual(decode(blob), parts)
                for offset in (8, 12, 16, 32):
                    changed = bytearray(blob)
                    changed[offset] ^= 1
                    with self.assertRaises(ValueError):
                        decode(bytes(changed))

    def test_finite_primitive_domain_and_actual_maximum_assembly(self):
        ledger = tuple(domain_ledger())
        self.assertEqual(len(ledger), 3740)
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

    def test_observed_topology_alias_rotations_and_worst_creases(self):
        observations = [observe_sphere(n, m) for n in range(8, 33) for m in range(4, 25)]
        self.assertEqual(len(observations), 525)
        # Existence control: duplicated walks around a welded vertex really
        # occur, so disjoint-cycle-only counting cannot justify the cap.
        self.assertTrue(all(aliases > 0 and rotations > 0 and expanded > original
                            for original, aliases, rotations, expanded, _, _ in observations))
        self.assertEqual(max(observations, key=lambda row: row[3]), (3264, 827, 827, 3364, 2, 4))
        shapes = (("capped_sphere", dict(sectors=32, stacks=24)),
                  ("capped_cylinder", dict(segments=32, bottom_origin=True)),
                  ("capped_cylinder", dict(segments=3, bottom_origin=False)),
                  ("closed_torus", dict(major=64, minor=16, outer=.5, inner=.125, phase=.5)),
                  ("unit_box", dict(flags=15)))
        for kind, primitive in shapes:
            for steps in ([], [dict(op="crease_angle", angle=0.)]):
                with self.subTest(kind=kind, primitive=primitive, steps=steps):
                    part, = source((kind, primitive, steps)).parts
                    self.assertGreater(observe_emitted_fan(part), 0)

    def test_typed_placement_owner_is_independent_of_vertex_guard(self):
        from dataclasses import replace
        from itertools import permutations

        import nw06_retained_composition_v12_layout as layout
        from nw06_retained_aperture import Aperture

        old = {
            1: "05f474d855e96e2736bea51c688213523a93af0ce4d79f84c8eb92dc9f93a720",
            24: "4c46c8c1590d360ddbdbba35ac7b577470beb8b60081e03ecb61463153f920d2",
            25: "f8c1a85c51259044435b29cab50c33233f67c9c54b041afd8a1bfe3b318b5c34",
            32: "c3c7f92f6175055cbe87cc5771249e069fd851f4d54eb2c38c32a6e95eca427c",
        }
        def factored(count):
            return source(("capped_cylinder", dict(segments=3, bottom_origin=True), [
                dict(op="repeat_normal_offset", srt=[1,1,1,0,0,0,0,0,0], count=count, offset=.125),
                dict(op="position_srt", srt=[1,1,1,0,0,0,.25,0,0], mask=0)]))

        call = "Part0Placement(i);"
        vi_guard = "if(i>=DrawTable[row+4u])return;"
        for count, legacy in old.items():
            with self.subTest(count=count):
                assembly = factored(count)
                self.assertEqual(sha256(shaders.geometry(assembly).encode()).hexdigest(), legacy)
                typed, _ = shaders.geometry_tables(assembly, OWNER, ORDINAL, RECIPE_ID)
                entry = typed.split("void " + shaders.TABLE_ENTRY, 1)[1]
                guarded = f"if(i<{count}u)StoreInstance(i,"
                if count > 1:
                    self.assertLess(entry.index(call), entry.index(vi_guard))
                    self.assertEqual(typed.count(guarded), 1)
                    self.assertEqual(typed.count("StoreInstance("), 2)  # helper plus sole write
                    self.assertNotIn("StoreInstance(", typed.split("void Part0Emit", 1)[1]
                                     .split("void Part0Placement", 1)[0])
                else:
                    self.assertNotIn("Part0Placement", typed)
                    self.assertEqual(typed.count("StoreInstance("), 1)  # unused helper declaration
                vertices = 3 * assembly.triangles
                ids = range(((vertices + 63) // 64) * 64)
                self.assertEqual([i for i in ids if i < vertices], list(range(24)))
                expected = list(range(count)) if count > 1 else []
                observed = [i for i in ids if guarded in typed and i < count]
                self.assertEqual(observed, expected)
                if count > 24:
                    self.assertEqual(observed[24:], list(range(24, count)))

        # Source-only bank model: a count-one identity producer and an
        # additive static owner are different geometry recipes sharing u2.
        # Neither relative scheduling order can overwrite the owner's row 0.
        mats = (layout.Material(1,layout.LIT,0,1,0,(0,0,0),(1,1,1)),
                layout.Material(2,layout.ADDITIVE,0,1,0,(0,0,0),(1,1,1)),
                layout.Material(3,layout.UNLIT,0,2,0,(0,0,0),(1,1,1)))
        for order in permutations((1,32)):
            assemblies = [replace(factored(n), material=1 if n == 1 else 2) for n in order]
            geometries = tuple(layout.Geometry(a.triangles,a.material,a.source_pass,1,a.placements,
                                               layout.PROCEDURAL) for a in assemblies)
            def palette(n):
                return (((layout.IDENTITY,0),) if n == 1 else
                        tuple((layout.STATIC_INSTANCE,i) for i in range(n)))

            appended = layout.Geometry(48,3,0,1,1,layout.SHELL)
            batches = tuple(layout.Batch(i,0 if n == 1 else 1,palette(n),n == 1)
                            for i,n in enumerate(order)) + (layout.Batch(2,2,palette(1),False),)
            plan = layout.plan(geometries+(appended,), ((8,8,layout.DOTS),), mats,
                               batches,1,1,1,Aperture((32,16),(64,32),(2,1)))
            static = [b[1] for b in plan.batches
                      if plan.instances[2*b[3]] == layout.STATIC_INSTANCE]
            self.assertEqual(static, [order.index(32)])
            owners = {}
            for ordinal,a in enumerate(assemblies):
                typed, _ = shaders.geometry_tables(a, OWNER, ordinal, 150+ordinal)
                if call in typed:
                    for lane in range(a.placements):
                        self.assertNotIn(lane, owners)
                        owners[lane] = ordinal
            self.assertEqual(owners, {i: order.index(32) for i in range(32)})

        # The typed nonfactored multi-part case shares the same generic
        # helper declarations but cannot write Attributes.
        many = source(("unit_box",dict(flags=0),[]),
                      ("capped_cylinder",dict(segments=3,bottom_origin=True),[]))
        typed, _ = shaders.geometry_tables(many, OWNER, ORDINAL, RECIPE_ID)
        self.assertIn("Part1Emit(", typed)
        self.assertNotIn("Part0Placement", typed)
        self.assertEqual(typed.count("StoreInstance("), 1)

def test_neutral_linked_typed_replay(tmp_path):
    """Pinned CPU source/actual join; no DXC, player, or device."""
    import subprocess

    root=Path(__file__).resolve().parents[1]
    fixture=root/"fixtures"/"nwp-retained-v12-geometry-tables"
    for script,args in (
        ("package_control.py",("--linked-only",str(tmp_path))),
        ("replay_control.py",(str(tmp_path),)),
    ):
        result=subprocess.run([sys.executable,"-I","-B",str(fixture/script),*args],
                              capture_output=True,text=True,timeout=60)
        assert not result.returncode, result.stdout+result.stderr

    # Reopen the same linked package using only the actual film-local handoff.
    import film_local
    import shutil
    sandbox = tmp_path / "handoff"
    sandbox.mkdir()
    for name in film_local.HELPERS:
        dest = sandbox / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(root / "tools" / name, dest)
    code = """
import pathlib, sys
sys.path.insert(0, str(pathlib.Path.cwd()))
import nwp_package
raw = pathlib.Path(sys.argv[1]).read_bytes()
assert nwp_package.encode_package(nwp_package.decode_package(raw, allow_dev=True)) == raw
"""
    subprocess.run([sys.executable, "-I", "-S", "-B", "-c", code, str(tmp_path / "linked-typed.nwp")],
                   cwd=sandbox, check=True, timeout=15)
