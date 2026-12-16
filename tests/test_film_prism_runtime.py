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
        import nw03_compiler as compiler
        import nw13_film as film

        graph = _neutral_sphere_graph()
        got = sphere._parse_neutral_graph(graph)
        self.assertEqual(got, sphere._SphereControls("neutral_sphere", "solid", (0, -.5, 0), (2, 1, 2), .5))
        document, issues = compiler.parse_graph_text(graph)
        self.assertFalse(issues)
        for portable in (False, True):
            with self.subTest(portable=portable), self.assertRaisesRegex(ValueError, r"expected integer in \[1, 3\]"):
                film.admit_film(document, document.nodes["film"], portable_scene=portable)
        stock, issues = compiler.parse_graph_text(_neutral_sphere_graph(omit=True))
        self.assertFalse(issues)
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
            with self.assertRaisesRegex(ValueError, r"expected integer in \[1, 3\]"):
                composition._linked_graph(lambda *args: graph.encode(), "neutral.nwgraph", 64, 48)
            for portable in (False, True):
                with self.subTest(portable=portable), self.assertRaisesRegex(ValueError, r"expected integer in \[1, 3\]"):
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
            with self.assertRaisesRegex(editor.EditorError, r"expected integer in \[1, 3\]"):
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
        self.assertTrue(any("expected integer in [1, 3]" in row["message"] for row in diagnostics))


class FilteredSphereGeometryNegativeTests(unittest.TestCase):
    def test_owned_caps_and_sides_use_shared_hits_and_winding(self):
        import film_filtered_sphere_source as sphere

        result = sphere.prepare_neutral_graph(_neutral_sphere_graph(), 4)
        for rank_index in (0, 10):  # on each arity, every cap and every side triangle
            prepared = result.prepared[rank_index]
            for ordinal, indices in enumerate(rt.prism_triangles(prepared)):
                a, b, c = (prepared.vertices[i] for i in indices)
                normal = rt.face(a.position, b.position, c.position)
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
