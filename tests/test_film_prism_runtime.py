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
