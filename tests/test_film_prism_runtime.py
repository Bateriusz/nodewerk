"""Portable, synthetic prism layout and legacy radial motion controls."""
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import film_quad_runtime as rt


def prism(n):
    front = ((0, 0, 0), (0, 0, 1), (1, 0, 1), (1, 0, 0))[:n]
    back = tuple((x, -1, z) for x, _, z in front)
    points = [*front, *back]
    triangles = [(0, 1, 2), (5, 4, 3)] if n == 3 else [
        (0, 1, 2), (0, 2, 3), (6, 5, 4), (7, 6, 4)]
    for i in range(n):
        j = (i + 1) % n
        k = len(points)
        points.extend((back[i], back[j], front[j], front[i]))
        triangles.extend(((k, k+1, k+2), (k, k+2, k+3)))
    vertices = tuple(rt.Vertex(p, (0, 1, 0), (p[0], p[2])) for p in points)
    return rt.PreparedRank(False, vertices, 0.), tuple(triangles)


class PrismRuntimeTests(unittest.TestCase):
    def test_all_primary_and_occlusion_ordinals(self):
        for n in (3, 4):
            rank, expected = prism(n)
            self.assertEqual(len(rank.vertices), 6*n)
            self.assertEqual(rt.prism_triangles(rank), expected)
            for ordinal, ids in enumerate(expected):
                with self.subTest(arity=n, ordinal=ordinal):
                    a, b, c = (rank.vertices[i].position for i in ids)
                    center = rt.scale(rt.vadd(rt.vadd(a, b), c), 1/3)
                    normal = rt.face(a, b, c)
                    origin = rt.vadd(center, rt.scale(normal, .125))
                    ray = rt.scale(normal, -1)
                    for occlusion in (False, True):
                        hit = rt.intersect(rank, origin, ray, 0, .25, occlusion=occlusion)
                        self.assertIsNotNone(hit)
                        self.assertEqual(hit.ordinal, ordinal)
                        self.assertAlmostEqual(hit.distance, .125, places=5)

    def test_invalid_lengths(self):
        rank, _ = prism(4)
        for size in (0, 17, 19, 23, 25):
            bad = rt.PreparedRank(False, (rank.vertices[0],)*size, 0.)
            with self.assertRaisesRegex(ValueError, "invalid prepared prism layout"):
                rt.intersect(bad, (0, 1, 0), (0, -1, 0), 0, 2)

    def test_legacy_radial_velocity_and_gravity(self):
        motion = (0, 0, .0625, 0, 0, 0, 0, 1, 0, .125, 1, .5, .5, .5, .25, 0, 0, 0, -.125)
        identity = (1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0)
        recipe = SimpleNamespace(
            ranks=[(0, 3, 0, 0, 0, 1, 2, 3)], groups=[(0, 0, 712, 0, *motion)],
            placements=[(0,)*120 + identity], releases=[(0, -.125)],
            binds=[(0, 0, x, 0, z, x, z, 1) for x, z in ((0, 0), (0, 1), (1, 1), (1, 0))])
        rank, = rt._prepare_radial(recipe, .75)
        self.assertEqual(rank.elapsed, .625)
        self.assertIs(rt.prism_triangles(rank), rt.TRIANGLES)
        # Exact binary32 front, back and side positions from 0af13080 before extraction.
        self.assertEqual(rank.vertices[0].position,
                         (1.0037202835083008, .10403276234865189, .012694507837295532))
        self.assertEqual(rank.vertices[6].position,
                         (.07149136066436768, -.38067466020584106, .9613329172134399))
        self.assertEqual(rank.vertices[23].position,
                         (1.0503612756729126, -.16723018884658813, .9740688800811768))



def _neutral_sphere_graph(change=None, raw=None, *, omit=False):
    """Reuse the ordinary neutral stock graph's entry point and materials."""
    import json
    from pathlib import Path

    stock = Path(__file__).resolve().parents[1] / "fixtures/release-samples/point-shadow/neutral-stock.nwgraph"
    record = {
        "version": 4,
        "groups": [{
            "id": "neutral_sphere",
            "motion": {"seed": 1, "clock": [0, 1, 4], "clock_stages": [[1, 0]],
                       "center": [0, 0, 0], "extrusion": .0625, "shrink": 0,
                       "random_speed": 0, "gravity": 0, "rates": [0, 0, .25]},
            "release": {"kind": "radial", "distance": .125, "power": 1},
            "placements": [{"kind": "filtered_sphere", "tessellation": [5, 3], "material": "solid",
                            "center": [0, -.5, 0], "width": [2, 1, 2], "pre_scale": 2,
                            "bind_translation": [0, .5, 0],
                            "uv": [[1, 1, 1, 0, 0, 0, 0, 0, 0]],
                            "outer": [[1, 1, 1, 0, 0, 0, 0, 0, 0]]}],
        }],
    }
    if change:
        change(record)
    lines = []
    for line in stock.read_text(encoding="utf-8").splitlines():
        for key in ("production", "scene"):
            prefix = f"  param {key} "
            if not line.startswith(prefix):
                continue
            doc = json.loads(json.loads(line[len(prefix):]))
            if key == "scene":
                doc["duration_ticks"] = 4
                doc["cameras"][0]["shots"][0]["end_tick"] = 4
            else:
                doc["rendering"]["shadows"] = False
                if not omit:
                    doc["quad_fracture"] = record
            token = json.dumps(doc, separators=(",", ":"))
            line = prefix + json.dumps(raw(token) if key == "production" and raw else token)
        lines.append(line)
    return "\n".join(lines) + "\n"


class FilteredSphereAdmissionTests(unittest.TestCase):
    def test_isolated_type_and_default_film_refusal(self):
        import film_filtered_sphere_source as sphere
        import film_point_shadow_casters as casters
        import nw03_compiler as compiler
        import nw13_film as film

        graph = _neutral_sphere_graph()
        got = sphere._parse_neutral_graph(graph)
        self.assertEqual(got, sphere._SphereControls("neutral_sphere", "solid", (0, -.5, 0), (2, 1, 2), .5))
        document, issues = compiler.parse_graph_text(graph)
        self.assertFalse(issues)
        for portable in (False, True):
            with self.subTest(portable=portable), self.assertRaisesRegex(ValueError, "quad_fracture: version 4"):
                film.admit_film(document, document.nodes["film"], portable_scene=portable)
        stock, issues = compiler.parse_graph_text(_neutral_sphere_graph(omit=True))
        self.assertFalse(issues)
        casters.export_options(stock, profile_id=stock.profile_id, requirements_digest=stock.requirements_digest)
        admitted, _, _ = film.admit_film(stock, stock.nodes["film"])
        self.assertIsNone(admitted[3].film_quad_fracture)

    def test_raw_rejections_and_material_ownership(self):
        import film_filtered_sphere_source as sphere

        for change, error in (
                (lambda row: row.update(version=5), "unsupported filtered sphere version"),
                (lambda row: row["groups"][0]["placements"][0].update(material="other"), "material owner"),
                (lambda row: row["groups"][0]["placements"][0].update(kind="grid"), "neutral profile"),
                (lambda row: row["groups"][0]["placements"][0].update(width=[2, -1, 2]), "finite scalar")):
            with self.subTest(error=error), self.assertRaisesRegex(ValueError, error):
                sphere._parse_neutral_graph(_neutral_sphere_graph(change))
        for raw, error in (
                (lambda s: s.replace('"version":4', '"version":4,"version":4'), "duplicate"),
                (lambda s: s.replace('"width":[2,1,2]', '"width":[2,1e-500,2]'), "normal binary32")):
            with self.subTest(error=error), self.assertRaisesRegex(ValueError, error):
                sphere._parse_neutral_graph(_neutral_sphere_graph(raw=raw))



class FilteredSpherePreparationTests(unittest.TestCase):
    @staticmethod
    def _bits(values):
        from struct import pack, unpack
        return tuple(unpack("<I", pack("<f", v))[0] for v in values)

    def test_exact_f2_rows_and_pre_pose_shift(self):
        import film_filtered_sphere_source as sphere

        result = sphere.prepare_neutral_graph(_neutral_sphere_graph(), 4)
        self.assertIsInstance(result, sphere.FilteredSphereNeutralF2)
        self.assertEqual(len(result.corner_rows), 26)
        self.assertEqual(tuple(r.source_header for r in result.rank_rows), (*range(5, 15), *range(20, 25)))
        self.assertEqual(sum(len(p.vertices) for p in result.prepared), 330)
        self.assertEqual(sum(len(rt.prism_triangles(p)) for p in result.prepared), 160)
        left, right = (result.corner_rows[k] for k in (6, 11))
        self.assertEqual(left.position_alias, right.position_alias)
        self.assertEqual(self._bits(left.position), (0, 0xBE43EF15, 0xBEEC835E))
        self.assertEqual(left.position, right.position)
        self.assertEqual(self._bits(left.fan), (0, 0xBECD2D46, 0xBF6A8BA9))
        self.assertEqual(left.fan, right.fan)
        self.assertEqual(self._bits(left.uv), (0, 0x3F2AAAAA))
        self.assertEqual(self._bits(right.uv), (0x3F800000, 0x3F2AAAAA))
        shifted = _neutral_sphere_graph(lambda row: row["groups"][0]["placements"][0].update(
            bind_translation=[0, 0, 0]))
        unshifted = sphere.prepare_neutral_graph(shifted, 4)
        for i, ids, pivot, release, position, normal_index, normal_pair in (
                (0, (6, 12, 13, 7), (0x3EE0EFF8, 0, 0xBF1ACCC5), 0xBD8F0436,
                 (0x3DD1C51B, 0xBE9C5D88, 0xBF6C8352), 0, (0xBF4F1BBC, 0xBF4F1BBD)),
                (10, (25, 19, 18), (0x3DF8757F, 0x3F6C835E, 0xBE2AFCBB), 0xBDE56A52,
                 (0xBCDB0DDC, 0x3FB553EC, 0xB4C80000), 3, (0xBC3ED0C8, 0xBC3ED016))):
            a, b = result.rank_rows[i], unshifted.rank_rows[i]
            self.assertEqual(a, b)
            self.assertEqual((a.ordinal, a.corners, self._bits(a.pivot), self._bits((a.release,))),
                             (i, ids, pivot, (release,)))
            u, v = unshifted.prepared[i].vertices[0], result.prepared[i].vertices[0]
            self.assertEqual(self._bits(v.position), position)
            self.assertEqual(u.uv, v.uv)
            self.assertNotEqual(rt.vadd(u.position, (0, .5, 0)), v.position)
            self.assertEqual(self._bits((unshifted.shifted_normals[i][normal_index][2],
                                         result.shifted_normals[i][normal_index][2])), normal_pair)

    def test_full_face_inclusive_tie_and_all_deleted(self):
        import film_filtered_sphere_source as sphere

        for width, ids in (
                (.3826833963394165, tuple(range(25))),
                (.3826834261417389, (*range(5), *range(10, 25))),
                (.3826834559440613, (*range(5), *range(10, 25))),
                (2., ())):
            with self.subTest(width=width):
                graph = _neutral_sphere_graph(lambda row: row["groups"][0]["placements"][0].update(
                    center=[0, 0, 0], width=[2, width, 2]))
                result = sphere.prepare_neutral_graph(graph, 0)
                self.assertEqual(tuple(r.source_header for r in result.rank_rows), ids)
                self.assertEqual(len(result.prepared), len(ids))



class FilteredSphereDefaultRouteTests(unittest.TestCase):
    def test_unqualified_v4_export_preserves_source_artifact_and_reports(self):
        from tempfile import TemporaryDirectory
        from unittest.mock import patch
        import nw05_export as export
        import nw13_film as film

        graph = _neutral_sphere_graph().encode("utf-8")
        for internal in (True, False):
            with self.subTest(internal=internal), TemporaryDirectory() as directory:
                root = Path(directory)
                source = root / "neutral.nwgraph"
                output = root / "published"
                output.mkdir()
                package = output / (export._profile_file_stem(export.COMMON_PROFILE_ID) + ".nwp")
                report = (output if internal else root) / "report.json"
                prior = {source: graph, package: b"prior package", report: b'{"prior":true}'}
                for path, data in prior.items():
                    path.write_bytes(data)

                with (patch.object(export.tempfile, "mkdtemp", wraps=export.tempfile.mkdtemp) as staging,
                      patch.object(film, "packed_scene", side_effect=AssertionError("packed unsupported input")),
                      patch.object(export.nw03, "lower_to_fused_hlsl", side_effect=AssertionError("lowered unsupported input")),
                      patch.object(export.nw03, "compile_package", side_effect=AssertionError("compiled unsupported input")),
                      self.assertRaisesRegex(export.ExportError, "quad_fracture: version 4")):
                    export.export_graph(source, output, report_path=report)
                staging.assert_not_called()
                self.assertEqual(set(root.rglob("*")), {output, *prior})
                for path, data in prior.items():
                    self.assertEqual(path.read_bytes(), data, path)

    def test_unqualified_v4_rejects_before_linked_shader_or_pack(self):
        from unittest.mock import patch
        import nw03_compiler as compiler
        import nw13_film as film
        import nw20_composition as composition
        import nw20_whole_film as whole

        graph = _neutral_sphere_graph()
        clip = SimpleNamespace(graph=graph, label="neutral-v4", target="neutral-v4")
        with patch.object(film, "packed_scene", side_effect=AssertionError("packed unsupported input")), \
                patch.object(compiler, "lower_to_fused_hlsl", side_effect=AssertionError("lowered unsupported input")):
            with self.assertRaisesRegex(ValueError, "quad_fracture: version 4"):
                composition._linked_graph(lambda *args: graph.encode(), "neutral.nwgraph", 64, 48)
            for portable in (False, True):
                with self.subTest(portable=portable), self.assertRaisesRegex(ValueError, "quad_fracture: version 4"):
                    whole.scene_program(clip, 0, 100, 1, (64, 48), portable_scene=portable)
        stock = _neutral_sphere_graph(omit=True)
        self.assertEqual(composition._linked_graph(lambda *args: stock.encode(), "neutral.nwgraph", 64, 48)[2], 4)
        doc, _ = compiler.parse_graph_text(stock)
        (_, recipes, bounds, scene, settings, _), _, _ = film.admit_film(doc, doc.nodes["film"], portable_scene=True)
        packed = film.packed_scene(scene, recipes, bounds, settings["rendering"]["epsilon"], portable_scene=True)
        self.assertGreater(len(packed), 120)

    def test_unqualified_v4_studio_rejects_without_a_mutation(self):
        from unittest.mock import Mock
        import json
        import nw03_compiler as compiler
        import nw08_editor as editor
        import nw08_studio as studio

        candidate, _ = compiler.parse_graph_text(_neutral_sphere_graph())
        stock = _neutral_sphere_graph(omit=True)
        from unittest.mock import patch
        # The real editor uses its documented authoring fingerprint when the
        # native digest helper is unavailable; this is a CPU-only policy test.
        with patch.object(compiler, "_native_nw02_digest", return_value=None):
            session = editor.GraphEditorSession.from_text(stock)
            base = session.source_text
            pipeline = SimpleNamespace(apply_edit=Mock(side_effect=lambda result: result))
            app = studio.StudioApplication(session=session, pipeline=pipeline)
            original = json.loads(session.parameter("film", "production")[0])
            original["rendering"]["max_distance"] = 19
            self.assertTrue(app.set_parameter("film", "production", [json.dumps(original)]).valid)
            original["rendering"]["max_distance"] = 18
            self.assertTrue(app.set_parameter("film", "production", [json.dumps(original)]).valid)
            session.undo()
            session.select("film")
            self.assertNotEqual(base, session.source_text)
            before = (session.source_text, session.semantic_digest, session.selection,
                      session.snapshot_generation, session.can_undo, session.can_redo,
                      session.source_text != base, pipeline.apply_edit.call_count)
            with self.assertRaisesRegex(editor.EditorError, "quad_fracture: version 4"):
                app.set_parameter("film", "production", candidate.nodes["film"].params["production"])
            self.assertEqual(before, (session.source_text, session.semantic_digest, session.selection,
                                      session.snapshot_generation, session.can_undo, session.can_redo,
                                      session.source_text != base, pipeline.apply_edit.call_count))
            reopened = editor.GraphEditorSession.from_text(session.source_text)
            self.assertEqual(reopened.semantic_digest, session.semantic_digest)
            session.undo()
            self.assertEqual(session.source_text, base)

    def test_unqualified_v4_standalone_lowering_does_not_emit(self):
        from unittest.mock import patch
        import nw03_compiler as compiler
        import nw13_film as film

        doc, issues = compiler.parse_graph_text(_neutral_sphere_graph())
        self.assertFalse(issues)
        with patch.object(film, "packed_scene", side_effect=AssertionError("packed unsupported input")), \
                patch.object(film.film_quad_fracture, "specialize",
                             side_effect=AssertionError("specialized unsupported input")):
            generated, diagnostics = compiler.lower_to_fused_hlsl(doc)
        self.assertFalse(generated)
        self.assertTrue(any("quad_fracture: version 4" in row["message"] for row in diagnostics))


class FilteredSphereGeometryNegativeTests(unittest.TestCase):
    def test_owned_caps_and_sides_use_shared_hits_and_winding(self):
        import film_filtered_sphere_source as sphere

        result = sphere.prepare_neutral_graph(_neutral_sphere_graph(), 4)
        # Explicit expected indices independent of prism_triangles. Use the
        # six/eight cap vertices as an interior orientation witness, not the
        # candidate triangle's own normal to decide what counts as outward.
        layouts = (
            ((0,1,2),(0,2,3),(6,5,4),(7,6,4),(8,9,10),(8,10,11),
             (12,13,14),(12,14,15),(16,17,18),(16,18,19),(20,21,22),(20,22,23)),
            ((0,1,2),(5,4,3),(6,7,8),(6,8,9),(10,11,12),(10,12,13),(14,15,16),(14,16,17)),
        )

        def cross(x,y):
            return tuple(x[j]*y[k]-x[k]*y[j] for j,k in ((1,2),(2,0),(0,1)))

        from fractions import Fraction
        for rank_index, expected, boundary in zip((0,10), layouts, (8,6), strict=True):
            prepared = result.prepared[rank_index]
            self.assertEqual(rt.prism_triangles(prepared), expected)
            positions = [tuple(map(Fraction,v.position)) for v in prepared.vertices]
            interior = tuple(sum(axis)/boundary for axis in zip(*positions[:boundary],strict=True))
            for ordinal, indices in enumerate(expected):
                a, b, c = (prepared.vertices[i] for i in indices)
                xa, xb, xc = (positions[i] for i in indices)
                ref = cross(tuple(t-v for t,v in zip(xb,xa,strict=True)),
                            tuple(t-v for t,v in zip(xc,xa,strict=True)))
                outside = tuple((u+v+w)/3-i for u,v,w,i in zip(xa,xb,xc,interior,strict=True))
                self.assertGreater(sum(u*v for u,v in zip(ref,outside,strict=True)),0,(rank_index,ordinal))
                normal = rt.unit(tuple(map(float,ref)),(0,0,0))
                point = rt.scale(rt.vadd(rt.vadd(a.position, b.position), c.position), 1/3)
                for occlusion in (False, True):
                    with self.subTest(rank=rank_index, ordinal=ordinal, occlusion=occlusion):
                        origin = rt.vadd(point, rt.scale(normal, .001))
                        hit = rt.intersect(prepared, origin, rt.scale(normal, -1), 0, .002, occlusion=occlusion)
                        self.assertIsNotNone(hit)
                        self.assertEqual(hit.ordinal, ordinal)
                        self.assertAlmostEqual(hit.distance, .001, places=5)
                        self.assertTrue(all(abs(v-(u+x+y)/3) < 1e-4
                                            for v, u, x, y in zip(hit.uv, a.uv, b.uv, c.uv, strict=True)))
                        self.assertIsNone(rt.intersect(prepared, origin, normal, 0, .002, occlusion=occlusion))

    def test_precharge_and_invalid_source_ownership(self):
        from unittest.mock import patch
        import film_filtered_sphere_source as sphere

        def budget(token):
            return token.replace('"geometry_budget":{}', '"geometry_budget":{"max_evaluation_steps":30000}')

        def bounds(line):
            return line.replace('[16,16,16]', '[15,16,16]', 1)

        with patch.object(sphere, "_topology", side_effect=AssertionError("allocated rejected topology")):
            for key, expected, alias in (("samples", 1, "true"), ("samples", 1, "1.0"),
                                         ("reflection_bounces", 0, "false"), ("reflection_bounces", 0, "0.0")):
                token = f'"{key}":'
                source = _neutral_sphere_graph(raw=lambda s: s.replace(token + str(expected), token + alias))
                with self.subTest(key=key, alias=alias), self.assertRaisesRegex(ValueError, "stateless Common primary"):
                    sphere.prepare_neutral_graph(source, 0)
            with self.assertRaisesRegex(ValueError, "isolated current scene budget"):
                sphere.prepare_neutral_graph(_neutral_sphere_graph(raw=budget), 0)
            with self.assertRaisesRegex(ValueError, "declared scene or ray domain"):
                sphere.prepare_neutral_graph(bounds(_neutral_sphere_graph()), 0)
        for caller in (
                lambda row: row["groups"][0].update(id="wall"),
                lambda row: row["groups"][0]["placements"][0].update(indices=[0, 1, 2, 3]),
                lambda row: row["groups"][0]["placements"][0].update(arity=5)):
            with self.assertRaises(ValueError):
                sphere.prepare_neutral_graph(_neutral_sphere_graph(caller), 0)
        with self.assertRaisesRegex(ValueError, "degenerate filtered sphere normal"):
            sphere._unit((1e-9, 0., 0.))



# This oracle deliberately imports no filtered-sphere math or radial helpers.
# Decode binary32 words to exact rationals, and locate nearest representable
# words by integer search and exact midpoints rather than a host float cast.
def _oracle_decode(word):
    from fractions import Fraction

    sign = -1 if word >> 31 else 1
    exponent = word >> 23 & 255
    mantissa = word & 0x7fffff
    if not exponent:
        return sign*Fraction(mantissa, 2**149)
    return sign*Fraction(0x800000+mantissa)*Fraction(2)**(exponent-150)


def _oracle_word(value):
    if not value:
        return 0
    sign, mag = (0x80000000 if value < 0 else 0), abs(value)
    lo, hi = 0, 0x7f7fffff
    while hi-lo > 1:
        probe = (lo+hi)//2
        if _oracle_decode(probe) <= mag:
            lo = probe
        else:
            hi = probe
    midpoint = (_oracle_decode(lo)+_oracle_decode(hi))/2
    return sign | (hi if mag > midpoint or mag == midpoint and lo & 1 else lo)


def _oracle_round(value):
    return _oracle_decode(_oracle_word(value))


def _oracle_lcg(count):
    from fractions import Fraction

    initial = 1+17+121+121//17
    state = initial

    def draw():
        nonlocal state
        first = (0x343FD*state+0x269EC3) % 2**32
        state = (0x343FD*first+0x269EC3) % 2**32
        word = ((first & 0x00fffc00) << 6) | ((state >> 10) & 0xffff)
        return _oracle_round(Fraction(word, 2**30))

    for _ in range(3):
        draw()
        state ^= initial
    draw()
    return tuple(tuple(draw() for _ in range(7)) for _ in range(count))


def _oracle_trig_cells():
    from fractions import Fraction
    from math import isqrt

    scale = 2**160

    def sqrt(bounds):
        lo, hi = bounds
        return isqrt(lo*scale), isqrt(hi*scale)+1

    def exact(n):
        return (n*scale, n*scale)

    def combine(n, v, k):
        a,b = (k*v[0], k*v[1]) if k > 0 else (k*v[1], k*v[0])
        return n*scale+a, n*scale+b

    root2, root5 = sqrt(exact(2)), sqrt(exact(5))
    pairs = ((sqrt(combine(2, root2, -1)), 2),
             (sqrt(combine(2, root2, 1)), 2),
             (sqrt(combine(10, root5, -2)), 4),
             (sqrt(combine(10, root5, 2)), 4),
             (combine(1, root5, 1), 4), (combine(-1, root5, 1), 4))
    words = (0x3ec3ef15, 0x3f6c835e, 0x3f167918, 0x3f737871, 0x3f4f1bbd, 0x3e9e377a)
    for (limits, divisor), word in zip(pairs, words, strict=True):
        low, high = (Fraction(v, scale*divisor) for v in limits)
        w = _oracle_decode(word)
        assert (_oracle_decode(word-1)+w)/2 < low <= high < (w+_oracle_decode(word+1))/2
    return tuple(map(_oracle_decode, words))


def _oracle_front(indices, rz):
    from fractions import Fraction as Q

    r = _oracle_round

    def add(a,b):
        return r(a+b)

    def mul(a,b):
        return r(a*b)

    def dot(a,b):
        u,v,w = (mul(x,y) for x,y in zip(a,b,strict=True))
        return add(add(u,v),w)

    s1,s3,s36,s72,c36,c72 = _oracle_trig_cells()
    latitude = ((s1,-s3),(s3,-s1),(s3,s1),(s1,s3))
    longitude = ((0,1),(-s72,c72),(-s36,-c36),(s36,-c36),(s72,c72))

    def position(i):
        if i >= 24:
            return 0,latitude[(i-24)*3][1],0
        y,x = divmod(i,6)
        sp,cp = latitude[y]
        sq,cq = longitude[x%5]
        return -mul(sp,sq),cp,-mul(sp,cq)

    front = tuple(map(position, indices))
    pivot = tuple(mul(_left_sum(v, add), r(Q(1,len(indices)))) for v in zip(*front,strict=True))
    release = mul(-Q(1,8), dot(pivot,pivot))
    elapsed = max(0, add(1, release))
    pi,tau = _oracle_decode(0x40490FDB),_oracle_decode(0x40C90FDB)
    angle = mul(mul(mul(add(mul(2,rz),-1),Q(1,4)),tau),elapsed)

    def sincos(theta):
        turns = int(mul(theta,r(1/tau)))-(1 if theta<0 else 0)
        axis = add(pi,-add(theta,-mul(turns,tau)))
        reduced = min(abs(axis),add(pi,-abs(axis)))

        def poly(x, flip):
            sq = mul(x,x)
            p = add(mul(r(Q("-1.854219680e-4")),sq),r(Q("8.314273770e-3")))
            p = add(mul(p,sq),r(Q("-1.666585317e-1")))
            return mul(add(mul(p,sq),1),-x if flip else x)

        return poly(reduced,axis<0),poly(add(pi/2,-reduced),abs(axis)<pi/2)

    (sa,ca),(sb,cb),(sc,cc) = map(sincos,(0,0,angle))
    basis = ((mul(cb,cc),mul(cb,sc),-sb),
             (add(-mul(ca,sc),mul(mul(sa,sb),cc)),add(mul(ca,cc),mul(mul(sa,sb),sc)),mul(sa,cb)),
             (add(mul(sa,sc),mul(mul(ca,sb),cc)),add(-mul(sa,cc),mul(mul(ca,sb),sc)),mul(ca,cb)))
    columns = tuple(zip(*basis,strict=True))
    bias = tuple(add(dot(col,tuple(-v for v in pivot)),c) for col,c in zip(columns,pivot,strict=True))
    positions = tuple(tuple(add(dot(col,(p[0],add(p[1],Q(1,2)),p[2])), t)
                            for col,t in zip(columns,bias,strict=True)) for p in front)
    return pivot, release, positions


def _left_sum(items, add):
    result = 0
    for value in items:
        result = add(result,value)
    return result


class FilteredSphereIndependentControls(unittest.TestCase):
    def test_exact_oracle_and_each_draw(self):
        from unittest.mock import patch
        import film_filtered_sphere_source as sphere

        trig = _oracle_trig_cells()
        self.assertEqual(trig, (sphere._S1, sphere._S3, sphere._S36, sphere._S72, sphere._C36, sphere._C72))
        draws = _oracle_lcg(15)
        stock = rt.draws
        observed = []

        def observe(state, ordinal):
            values = []
            observed.append((ordinal, values))
            for value in stock(state, ordinal):
                values.append(value)
                yield value

        with patch.object(rt, "draws", observe):
            result = sphere.prepare_neutral_graph(_neutral_sphere_graph(), 4)
        self.assertEqual(observed, [(ordinal, list(values)) for ordinal, values in enumerate(draws)])
        for rank, expected_ids in ((0,(6,12,13,7)), (10,(25,19,18))):
            row = result.rank_rows[rank]
            self.assertEqual(row.corners, expected_ids)
            pivot, release, positions = _oracle_front(expected_ids,draws[rank][4])
            expected_words = [tuple(map(_oracle_word, p)) for p in positions]
            actual_words = [FilteredSpherePreparationTests._bits(v.position)
                            for v in result.prepared[rank].vertices[:len(expected_ids)]]
            self.assertEqual(actual_words, expected_words)
            self.assertEqual(tuple(map(_oracle_word,pivot)), FilteredSpherePreparationTests._bits(row.pivot))
            self.assertEqual(_oracle_word(release), FilteredSpherePreparationTests._bits((row.release,))[0])

        with patch.object(rt, "draws", side_effect=AssertionError("drew a deleted rank")), \
                patch.object(sphere, "_prepared", side_effect=AssertionError("prepared a deleted rank")):
            deleted = _neutral_sphere_graph(lambda r: r["groups"][0]["placements"][0].update(
                center=[0,0,0], width=[2,2,2]))
            self.assertEqual(sphere.prepare_neutral_graph(deleted,4).prepared,())

    def test_rank_seal_rejects_foreign_or_reordered_before_draws(self):
        from dataclasses import replace
        from unittest.mock import patch
        import film_filtered_sphere_source as sphere

        controls = sphere._parse_neutral_graph(_neutral_sphere_graph())
        rows, ranks, prepare = sphere._topology(controls)
        other_rows, other_ranks, _ = sphere._topology(controls)
        self.assertEqual((rows,ranks),(other_rows,other_ranks))
        self.assertIsNot(ranks[0],other_ranks[0])
        with patch.object(rt, "draws", side_effect=AssertionError("accepted forged rank before RNG")):
            for forged in (other_ranks[0],replace(ranks[0],source_header=6),
                           replace(ranks[0],ordinal=1),replace(ranks[0],corners=ranks[0].corners[::-1])):
                with self.assertRaisesRegex(ValueError,"foreign or changed filtered sphere rank"):
                    prepare(forged,4)
            # The sealed consumer does not take caller-selected corner rows.
            with self.assertRaises(TypeError):
                prepare(ranks[0],4,other_rows)
            used = rows[ranks[0].corners[0]]
            object.__setattr__(used,"position_alias",used.position_alias+1)
            with self.assertRaisesRegex(ValueError,"foreign or changed filtered sphere corner row"):
                prepare(ranks[0],4)

    def test_reflection_and_invalid_ray_reach_are_rejected(self):
        from unittest.mock import patch
        import film_filtered_sphere_source as sphere

        with patch.object(sphere,"_topology",side_effect=AssertionError("allocated invalid ray reach")):
            for value in ("0","-1","1e-500","1e500","true",'"20"',"257"):
                source = _neutral_sphere_graph(raw=lambda s: s.replace('"max_distance":20','"max_distance":'+value))
                with self.subTest(value=value), self.assertRaisesRegex(ValueError,"finite positive numeric ray reach"):
                    sphere.prepare_neutral_graph(source,4)

        stock = rt.radial_pose
        def reflection(*args):
            elapsed,axes,bone = stock(*args)
            basis,bias = bone
            return elapsed,axes,((tuple(-x for x in basis[0]),*basis[1:]),bias)
        with patch.object(rt,"radial_pose",reflection):
            with self.assertRaisesRegex(ValueError,"nonpositive filtered sphere pose determinant"):
                sphere.prepare_neutral_graph(_neutral_sphere_graph(),4)
