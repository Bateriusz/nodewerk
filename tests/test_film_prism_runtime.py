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
