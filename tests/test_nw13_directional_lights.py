"""Numerical controls for the isolated optional light component."""
import math
import struct
import sys
import unittest
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"tools"))
from film_directional_lights import TAU, regularized_half_vector


def adjacent(value,adjust):
    raw=struct.unpack("<I",struct.pack("<f",value))[0]
    return struct.unpack("<f",struct.pack("<I",raw+adjust))[0]


class HalfVectorTests(unittest.TestCase):
    def test_exact_zero_and_ftz(self):
        self.assertEqual(regularized_half_vector((0.,-0.,1.),(-0.,0.,1.)),(0.,0.,0.))
        self.assertEqual(regularized_half_vector((2.0**-130,0.,1.),(0.,0.,1.)),(0.,0.,0.))

    def test_calm_through_old_cutoff(self):
        empty=(0.,0.,1.)
        old=2.0**-20
        inputs=[adjacent(old,-1),old,adjacent(old,1)]
        values=[regularized_half_vector((x,0.,1.),empty)[0] for x in inputs]
        self.assertTrue(all(0.0009<v<0.0011 for v in values))
        self.assertLess(max(values)-min(values),1e-8)

    def test_calm_and_continuous_at_new_join(self):
        empty=(0.,0.,1.)
        values=[regularized_half_vector((v,0.,1.),empty)[0]
                for v in (adjacent(TAU,-1),TAU,adjacent(TAU,1))]
        self.assertLess(max(values)-min(values),1e-6)
        self.assertEqual(values[1:],[1.,1.])

    def test_regularizes_both_ray_operands(self):
        direction=(0.00092687138,0.00092592515,0.99999917)
        cpu=(0.0009259251528419554,0.0009259251528419554,0.9999991655349731)
        gpu_model=(0.0009259110665880144,0.0009258977952413261,0.9999991655349731)
        def spec(view):
            v=regularized_half_vector(direction,view)
            return max(0., .8*v[0]+.6*v[2])**2*.25
        self.assertLess(abs(spec(cpu)-spec(gpu_model)),5e-9)
        self.assertGreater(min(spec(cpu),spec(gpu_model)),0.)

    def test_far_half_is_unit_direction_and_bad_input_fails(self):
        h=regularized_half_vector((0.,1.,0.),(0.,0.,-1.))
        self.assertAlmostEqual(math.hypot(*h),1.,places=6)
        for t in ((math.inf,0.,1.),(math.nan,0.,1.),(3.,0.,1.),
                  (0.,1.),(False,0.,1.),(10**400,0.,1.)):
            with self.assertRaises(ValueError):
                regularized_half_vector(t,(0.,0.,1.))
