"""V2 material kernel and conditional mixed radiance/effects controls."""
import math
from pathlib import Path
import random
import sys
import struct
import unittest
from dataclasses import replace
from fractions import Fraction
from types import SimpleNamespace

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'tools'))
from film_solid_postlight import Layer, Recipe, factor, factor_error_bound  # noqa: E402
import film_solid_postlight_proof as proof  # noqa: E402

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


def _scene(*, base=1., emission=0., colors=((1.,1.,1.),), intensity=1.):
    def material(value,glow):
        return SimpleNamespace(base_color=(value,)*3+(1.,),emission=(glow,)*3,
                               roughness=.5,metallic=.25,specular=.5)
    lights={str(i):SimpleNamespace(id=str(i),position=(0.,0.,1.),position_track=None,
                                  color=color,intensity=intensity,range=10.)
            for i,color in enumerate(colors)}
    scene=SimpleNamespace(materials={"stock":material(base,emission),"selected":material(0.,0.)},
                          objects={name:SimpleNamespace(material=name) for name in ("stock","selected")},
                          lights=lights)
    assignments={"selected":SimpleNamespace(color=None,postlight=RECIPE)}
    return scene,assignments


def _bound(scene,assignments,consumer):
    lights=tuple((lamp,proof._track_points(lamp,consumer),proof._packed(consumer,lamp.range))
                 for lamp in scene.lights.values())
    return proof._direct_bound(scene,assignments,lights,((Fraction(-2),Fraction(2)),)*3,
                               {"miss_radiance":(0.,)*3},consumer)


def _f32(value):
    try:
        return struct.unpack('<f',struct.pack('<f',value))[0]
    except OverflowError:
        return math.copysign(math.inf,value)


def _common_grey_bloom(values):
    """Independent split-binary32 reduction of one actual mixed neighborhood."""
    result=0.;taps=[]
    for grey in values:
        value=_f32(grey)
        r,g,b=(_f32(value*_f32(w)) for w in (.2126,.7152,.0722))
        luminance=_f32(_f32(r+g)+b)
        tap=_f32(value*max(luminance,0.))
        taps.append(tap)
        result=_f32(result+tap)
    return taps,result


class ConditionalRadianceTest(unittest.TestCase):
    def test_every_stock_lamp_counts_without_signed_cancellation_or_factor_two(self):
        for consumer in ("Common","CPU"):
            single,assignments=_scene(emission=2.,colors=((1.,-2.,3.),))
            pair,_=_scene(emission=2.,colors=((1.,-2.,3.),(-1.,2.,-3.)))
            a,b=(_bound(scene,assignments,consumer) for scene in (single,pair))
            self.assertTrue(all(y>x for x,y in zip(a,b,strict=True)))
            # The stock slot dominates; adding a selected black slot does
            # not double stock light or emission. Removing that unrelated
            # selected object leaves the same materialwise maximum.
            del pair.objects["selected"]
            self.assertEqual(_bound(pair,assignments,consumer),b)
            assignments["stock"]=SimpleNamespace(color=None,postlight=RECIPE)
            doubled=_bound(pair,assignments,consumer)
            self.assertTrue(all(y>=2*x for x,y in zip(b,doubled,strict=True)))
        self.assertLess(float((Fraction(257,256)+128*Fraction(2)**-53)**64),2.)

    def test_pre_attenuation_products_and_zero_intensity_prefix_cannot_overflow(self):
        # A tiny intensity cannot excuse an overflowing unattenuated stock
        # color product. The later attenuation would otherwise hide it.
        for consumer,color in (("Common",1e38),("CPU",1e308)):
            scene,assignments=_scene(colors=((color,)*3,),intensity=1e-20)
            with self.assertRaisesRegex(ValueError,"(light color product|diffuse cosine)"):
                _bound(scene,assignments,consumer)
        scene,assignments=_scene(intensity=0.)
        scene.lights["0"].position=(1e20,0.,0.)
        with self.assertRaisesRegex(ValueError,"Common: cannot certify light distance square"):
            _bound(scene,assignments,"Common")
        # CPU actually skips a zero-intensity lamp before its distance prefix.
        scene.lights["0"].position=(1e200,0.,0.)
        self.assertTrue(all(map(math.isfinite,_bound(scene,assignments,"CPU"))))

    def test_mixed_stock_selected_bloom_sum_overflows_before_zero_gain(self):
        before_taps,before=_common_grey_bloom([1e19,1e19,1e19,4e18])
        after_taps,after=_common_grey_bloom([1e19,1e19,1e19,8e18])
        self.assertTrue(all(map(math.isfinite,before_taps+after_taps)))
        self.assertEqual(before,3.1600000247212184e38)
        self.assertTrue(math.isinf(after))
        # The global envelope is conservative: it also refuses some safe
        # arrangements, including this before image. It never certifies
        # separate stock/selected sums then takes their maximum.
        for gain in (0.,.25):
            with self.assertRaisesRegex(ValueError,"unnormalized bloom sum"):
                proof.prove_effects("Common",(1e19,)*3,samples=1,width=2,height=2,
                                    bloom={"radius":1,"threshold":0.,"intensity":gain})
            positive=proof.prove_effects("Common",(5e18,)*3,samples=1,width=2,height=2,
                                        bloom={"radius":1,"threshold":0.,"intensity":gain})
            self.assertTrue(all(map(math.isfinite,positive["output"])))
            self.assertLess(float(positive["bloom_sum"][0]),1.01e38)
        _,half=_common_grey_bloom([5e18,5e18,5e18,4e18])
        self.assertTrue(math.isfinite(half))

    def test_effect_order_samples_borders_negative_threshold_and_tone(self):
        with self.assertRaisesRegex(ValueError,"unnormalized sample sum"):
            proof.prove_effects("Common",(1e38,)*3,samples=4,width=1,height=1)
        cpu=proof.prove_effects("CPU",(1e308,)*3,samples=4,width=1,height=1)
        self.assertTrue(all(map(math.isfinite,cpu["mean"])))
        zero=proof.prove_effects("CPU",(1e200,)*3,samples=1,width=2,height=2,
                                bloom={"radius":1,"threshold":0.,"intensity":0.})
        self.assertEqual(zero["bloom_taps"],(0,0,0))  # gain is before CPU taps
        for width,height,radius in ((1,1,0),(2,1,1)):
            proof.prove_effects("Common",(1e19,)*3,samples=1,width=width,height=height,
                                bloom={"radius":radius,"threshold":0.,"intensity":0.})
        with self.assertRaisesRegex(ValueError,"unnormalized bloom sum"):
            proof.prove_effects("Common",(1e19,)*3,samples=1,width=5,height=5,
                                bloom={"radius":1,"threshold":0.,"intensity":0.})
        gates=[proof.prove_effects("Common",(-2.,1.,-3.),samples=3,width=2,height=2,
                                  bloom={"radius":1,"threshold":t,"intensity":.5})["bloom_gate"]
               for t in (0.,-4.)]
        self.assertGreater(gates[1],gates[0]+3.)
        with self.assertRaisesRegex(ValueError,"tone exposure"):
            proof.prove_effects("Common",(1e18,)*3,samples=1,width=1,height=1,
                                tone={"exposure":1e21,"gamma":2.2})
        finite=proof.prove_effects("Common",(1e18,)*3,samples=1,width=1,height=1,
                                  tone={"exposure":1.,"gamma":.1})
        self.assertEqual(finite["output"],(2,2,2))


if __name__=='__main__':
    unittest.main()
