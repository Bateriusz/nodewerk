"""Pure controls for the v2 material kernel; no graph/CI integration."""
import math
from pathlib import Path
import random
import sys
import unittest
from dataclasses import replace
from fractions import Fraction

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'tools'))
from film_solid_postlight import Layer, Recipe, factor, factor_error_bound  # noqa: E402

COURSE=Layer(((-.875,0.,0.),(0.,-1.3125,0.)),(.125,.375),
             (.25,.25,.25),(.5,.4,.3))
WASH=Layer(((-.21875,0.,0.),(0.,-.125,0.)),(.1875,.375),
           (.5,.5,.5),(.25,.5,.5))
RECIPE=Recipe((.5,.5,.5),COURSE,WASH,True)


def oracle(recipe, point):
    """Independent double operation tree and floor-cell parity."""
    def sample(layer, stagger):
        u,v=(math.fsum((*[a*b for a,b in zip(axis,point,strict=True)],p))
             for axis,p in zip(layer.axes,layer.phase,strict=True))
        if stagger and math.floor(v)%2:
            u+=.5
        a,b=(x-math.floor(x) for x in (u,v))
        w=16**2*(a*(1-a)*b*(1-b))**2
        return tuple(lo*(1.0-w)+hi*w for lo,hi in zip(layer.low,layer.high,strict=True))
    return tuple(min(2.0,8*g*c*w) for g,c,w in
                 zip(recipe.ground,sample(recipe.course,recipe.stagger),sample(recipe.wash,False),strict=True))


class PostLightTest(unittest.TestCase):
    def test_exact_identity_and_factor_two(self):
        for endpoint, expected in ((.5,1.0),(1.0,2.0),(0.0,0.0)):
            v=(endpoint,)*3
            layer=replace(COURSE,low=v,high=v)
            g=(.5,)*3 if endpoint==.5 else (1.,)*3
            recipe=Recipe(g,layer,layer,True)
            self.assertEqual(factor(recipe,(.25,-.65,7.)),(expected,)*3)

    def test_material_choices_distinguish_same_point(self):
        p=(.25,-.65,.25040000677108765)
        proper=factor(RECIPE,p)
        flipped=replace(COURSE,axes=((.875,0.,0.),COURSE.axes[1]))
        self.assertNotEqual(proper,factor(replace(RECIPE,course=flipped),p))
        self.assertNotEqual(proper,factor(replace(RECIPE,stagger=False),p))
        changed=factor(replace(RECIPE,wash=replace(WASH,phase=(.3125,.375))),p)
        self.assertNotEqual(proper[0],changed[0]);self.assertEqual(proper[1:],changed[1:])

    def test_signed_stagger_seam_and_outward_factor_error(self):
        r=random.Random(133)
        points=[(r.uniform(-8.,8.),r.uniform(-8.,8.),0.) for _ in range(600)]
        points +=[(.25, (.375-seam+eps)/1.3125,0.)
                  for seam in range(-5,6) for eps in (0.,-2.0**-20,2.0**-20)]
        phase_slack=Fraction(1,100000)
        bounds=tuple(map(float,factor_error_bound(RECIPE,(phase_slack,)*2,(phase_slack,)*2)))
        self.assertLess(max(bounds),1/255)
        for point in points:
            stock=oracle(RECIPE,point)
            # Perturb both layer phases to exercise parity uncertainty.
            perturbed=replace(RECIPE,course=replace(COURSE,phase=(.125+.000005,.375-.000005)),
                              wash=replace(WASH,phase=(.1875-.000005,.375+.000005)))
            actual=factor(perturbed,point)
            self.assertTrue(all(abs(x-y)<=err for x,y,err in zip(actual,stock,bounds,strict=True)),
                            (point,stock,actual,bounds))


if __name__=='__main__':
    unittest.main()
