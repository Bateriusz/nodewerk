"""Neutral, detached source contract; no package admission or physical evidence."""
import json
import math
from pathlib import Path
import struct
import sys

import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import film_static_directional_lights as lights


ZERO = (0., 0., 0.)
Z = (0., 0., 1.)
SEED = struct.unpack("<f", bytes.fromhex("cdcccc3c"))[0]


def bits(x):
    return struct.unpack("<I", struct.pack("<f", x))[0]


def lamp(name="sun", before=None):
    return dict(id=name, before_point=before, ray_direction=[0, 0, -1],
                diffuse=[0, 0, .5], ambient=[.25, 0, 0], specular=[0, 1, 0],
                amplitude=.5, mask=1)


def receiver():
    return dict(material="wall", mask=1, diffuse=[1, 1, 1], ambient=[.5, 0, 0],
                specular=[0, .25, 0], specular_enabled=True, specular_power=8)


def recipe(rows=None, recv=None):
    return dict(version=1, lights=[lamp()] if rows is None else rows,
                receivers=[receiver()] if recv is None else recv)


def parse(doc, points=(), mats=("wall", "floor")):
    return lights.parse(doc if isinstance(doc, str) else json.dumps(doc),
                        point_ids=points, used_materials=mats)


def run(r, *, mat="wall", points=(), n=Z, v=Z, base=ZERO, emission=None):
    return lights.shade(r, mat, base=base, normal=n, view=v, visited_points=points,
                        emission=(-SEED,) * 3 if emission is None else emission)


def weak(name, gap):
    row = lamp(name, gap)
    row.update(diffuse=[1, 0, 0], ambient=[0, 0, 0], specular=[0, 0, 0],
               amplitude=2.0**-21)
    return row


def weak_receiver():
    recv = receiver()
    recv.update(diffuse=[.125, 0, 0], specular_enabled=False)
    return recv


def point(*, base=.125, intensity=2.0**-18, shine=0., specular=0., metallic=0.):
    return lights.point_term((base, 0, 0), (1, 0, 0), distance=1, radius=2,
                             intensity=intensity, cosine=1, shine=shine,
                             specular=specular, metallic=metallic)


class TestSourceRecipe(unittest.TestCase):
    def test_closed_source_and_uint_domains(self):
        for section, key, value in [
            ("lights", "unexpected", 0), ("receivers", "unused_field", False),
            ("lights", "mask", True), ("lights", "mask", 1.0), ("receivers", "mask", -1),
            ("receivers", "mask", 2**32), ("receivers", "specular_enabled", 1),
            ("lights", "id", 1), ("lights", "before_point", True),
            ("lights", "diffuse", [1, 1]), ("lights", "ambient", [0, -1, 0]),
            ("receivers", "specular", [0, 0, True]), ("lights", "amplitude", 5),
            ("receivers", "specular_power", 0), ("receivers", "specular_power", 129),
            ("lights", "ray_direction", [0, 0, 0]), ("lights", "ray_direction", [0, 0, 1e99]),
        ]:
            doc = recipe()
            doc[section][0][key] = value
            with self.assertRaises(ValueError):
                parse(doc)
        for name in ("lights", "receivers"):
            doc = recipe()
            doc[name] = []
            with self.assertRaises(ValueError):
                parse(doc)
        raw = json.dumps(recipe())
        for bad in (raw.replace('"version": 1', '"version": 1, "version": 1'),
                    raw.replace('"amplitude": 0.5', '"amplitude": NaN'),
                    raw.replace('"amplitude": 0.5', '"amplitude": 4.00000000000000000001'),
                    raw.replace('"specular_power": 8', '"specular_power": 1e-100'),
                    raw.replace('"version": 1', '"version": true')):
            with self.assertRaises(ValueError):
                parse(bad)

    def test_rosters_and_stable_gaps_are_bound(self):
        a, b = lamp("a", "p"), lamp("b", "p")
        r = parse(recipe([a, b]), ("p",))
        swapped = parse(recipe([b, a]), ("p",))
        assert [l.id for l in r.lights] == ["a", "b"]
        assert r.digest() != swapped.digest()
        assert r.digest() != parse(recipe([a, b]), ("p", "q")).digest()
        assert r.digest() == parse(json.dumps(recipe([a, b]), sort_keys=True), ("p",)).digest()
        for doc, points, mats in [
            (recipe([a, a]), ("p",), ("wall",)),
            (recipe([lamp("p")]), ("p",), ("wall",)),
            (recipe([a]), ("q",), ("wall",)),
            (recipe([lamp(), a]), ("p",), ("wall",)),
            (recipe(), ("p", "p"), ("wall",)),
            (recipe(), (), ("unused",)),
            (recipe(recv=[receiver(), receiver()]), (), ("wall",)),
        ]:
            with self.assertRaises(ValueError):
                parse(doc, points, mats)

    def test_exact_decimal_rounding_and_canonical_normalization(self):
        doc = recipe()
        doc["lights"][0].update(ray_direction=[1, 1, 6], mask=0xffffffff)
        raw = json.dumps(doc)
        # Exact midpoint of .5 and its next binary32 value, with two inputs whose
        # binary64 approximations are identical but correctly rounded words differ.
        mid = ".5000000298023223876953125"
        for decimal, expected in [(mid, 0x3f000000), (mid + "0000000001", 0x3f000001)]:
            r = parse(raw.replace('"amplitude": 0.5', '"amplitude": 0' + decimal))
            assert bits(r.lights[0].amplitude) == expected
            assert tuple(map(bits, r.lights[0].ray)) == (0x3e261d5f, 0x3e261d5f, 0x3f792c0f)
        assert parse(raw.replace('"amplitude": 0.5', '"amplitude": -0.0')).digest() == (
            parse(raw.replace('"amplitude": 0.5', '"amplitude": 0')).digest())

    def test_independent_lobes_mask_half_and_backface(self):
        r = parse(recipe())
        assert run(r) == (.0625, .125, .25)
        assert run(r, mat="floor") == ZERO
        assert run(r, n=(math.sqrt(.75), 0, -.5), v=(1, 0, 0)) == (.0625, 0., 0.)
        assert run(r, v=(0, 0, -1)) == (.0625, 0., .25)
        assert run(r, v=(2.0**-42, 0, -1)) == (.0625, 0., .25)
        for change, expected in [({"mask": 2}, ZERO), ({"specular_enabled": False}, (.0625, 0., .25))]:
            recv = receiver()
            recv.update(change)
            assert run(parse(recipe(recv=[recv]))) == expected

    def test_seed_before_points_and_directional(self):
        r = parse(recipe([weak("a", "p")], [weak_receiver()]), ("p",))
        q = point()
        assert q == (2.0**-24, 0., 0.)
        res = run(r, base=(.125, 0, 0), emission=(.97, 0, 0), points=[(0, q)])
        assert bits(res[0]) == 0x3f800000  # Delayed E gives 0x3f800001.

    def test_one_point_update_for_combined_diffuse_and_specular(self):
        row = weak("a", "p")
        row["mask"] = 0
        r = parse(recipe([row], [weak_receiver()]), ("p",))
        grouped = point(shine=1., specular=.25, metallic=.25)
        assert grouped == (2.0**-23, 0., 0.)
        res = run(r, base=(.125, 0, 0), emission=(.97, 0, 0), points=[(0, grouped)])
        assert bits(res[0]) == 0x3f800001  # Split D/S updates each round to 1.

    def test_gaps_across_culled_and_continued_points(self):
        points = ("p0", "p1", "p2", "p3")
        big = point(base=0., intensity=32., shine=1., specular=1.)
        assert big == (1., 0., 0.)
        a = weak("a", "p0")
        for gap, expected in [("p0", 0x3f800001), ("p1", 0x3f800001),
                              ("p2", 0x3f800001), ("p3", 0x3f800000), (None, 0x3f800000)]:
            r = parse(recipe([a, weak("b", gap)], [weak_receiver()]), points)
            assert bits(run(r, points=[(1, None), (2, big)])[0]) == expected
            assert run(r, points=())[0] == 2.0**-23
        r = parse(recipe([weak("a", None)], [weak_receiver()]))
        assert run(r)[0] == 2.0**-24

    def test_bad_traversal_and_arithmetic_fail_closed(self):
        r = parse(recipe(), ("p", "q"))
        for visited in [[(2, None)], [(-1, None)], [(1, None), (0, None)],
                        [(0, None), (0, None)], [(True, None)], [(0, (0, float("inf"), 0))]]:
            with self.assertRaises(ValueError):
                run(r, points=visited)
        with self.assertRaises(ValueError):
            run(r, n=ZERO)
        with self.assertRaises(ValueError):
            point(intensity=float("nan"))

    def test_ray_rounds_source_lanes_before_f64_normalization(self):
        raw = json.dumps(recipe())
        def ray(vector):
            r = parse(raw.replace("[0, 0, -1]", vector))
            return tuple(map(bits, r.lights[0].ray))
        # Source tie rounds to 1; directly normalizing decimal/binary64
        # input would instead emit 0x3f3504f4 for the first component.
        self.assertEqual(ray("[1.000000059604644775390625,1,0]"),
                         (0x3f3504f3, 0x3f3504f3, 0))
        self.assertEqual(ray("[1e-38,1.17549434e-38,0]"), (0, 0x3f800000, 0))
        with self.assertRaises(ValueError):
            ray("[1e-38,0,0]")

    def test_bounded_lambert_and_rounded_reciprocal(self):
        self.assertEqual(run(parse(recipe()), n=(0, 0, 1 + 2.0**-22)), (.0625, .125, .25))
        row, recv = lamp(), receiver()
        row["amplitude"] = 1
        recv.update(specular=[0, 1, 0], specular_power=1)
        v = (0.017452405765652657, 0., 0.9998477101325989)
        result = run(parse(recipe([row], [recv])), v=v)
        # sqrt, reciprocal, multiplication; component / length gives 0x3f7ffd81.
        self.assertEqual(bits(result[1]), 0x3f7ffd82)

    def test_point_norm_of_valid_two_and_three_axis_deltas(self):
        def f32(x):
            return struct.unpack("<f", struct.pack("<f", x))[0]

        def length(delta):
            a, b, c = (f32(x * x) for x in delta)
            return f32(math.sqrt(f32(f32(a + b) + c)))

        axis = 2.0**60
        for delta, radius, length_word, attenuation_word in [
            ((axis, axis, 0.), 2.0**61, 0x5db504f3, 0x012fb0cf),
            ((axis, axis, axis), 2.0**62, 0x5dddb3d7, 0x01db75c1),
        ]:
            d = length(delta)
            self.assertEqual(bits(d), length_word)
            attenuation = lights.point_term((1, 0, 0), (1, 1, 1), distance=d,
                                            radius=radius, intensity=1, cosine=1,
                                            shine=0, specular=0, metallic=0)
            self.assertEqual(tuple(map(bits, attenuation)), (attenuation_word, 0, 0))

    def test_point_cosine_packed_overshoot_is_preserved(self):
        def f32(x):
            return struct.unpack("<f", struct.pack("<f", x))[0]

        d = f32(math.sqrt(18))
        toward = tuple(f32(x / d) for x in (1, 1, 4))
        a, b, c = (f32(x * x) for x in toward)
        cosine = f32(f32(a + b) + c)
        self.assertEqual(bits(cosine), 0x3f800001)
        result = lights.point_term((1, 0, 0), (1, 1, 1), distance=d, radius=8,
                                   intensity=1, cosine=cosine, shine=0, specular=0, metallic=0)
        self.assertEqual(tuple(map(bits, result)), (0x3c3e37d8, 0, 0))

    def test_point_excess_and_overflow_rejected(self):
        def positive_word(w):
            return struct.unpack("<f", struct.pack("<I", w))[0]

        valid = dict(distance=1, radius=2, intensity=1, cosine=1,
                     shine=0, specular=0, metallic=0)
        for override in [
            {"distance": positive_word(0x5dddb3d8), "radius": 2.0**62},
            {"distance": 1e100, "radius": 2.0**62},
            {"distance": 0}, {"radius": 0}, {"radius": -1},
            {"cosine": 0}, {"cosine": positive_word(0x41800001)},
            {"cosine": float("inf")}, {"shine": positive_word(0x3f800001)},
        ]:
            with self.assertRaises(ValueError):
                lights.point_term((1, 0, 0), (1, 1, 1), **(valid | override))
        with self.assertRaisesRegex(ValueError, "binary32 overflow"):
            lights.point_term((positive_word(0x7f7fffff), 0, 0), (1, 1, 1),
                              **(valid | {"cosine": 2}))
