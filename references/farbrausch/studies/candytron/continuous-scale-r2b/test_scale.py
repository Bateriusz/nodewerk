"""Portable controls for the private exact-scale study; no GPU or package."""
from copy import deepcopy
from fractions import Fraction
from pathlib import Path
import struct
import unittest
import numpy as np

from scale_curve import Q, read_private, trace, emit_private
from prove_bday import (reserve, Meter, checked, plus, U64, finite_interval,
                        finite_material, position_normal, preflight_roster, BASE)
from nw06_source_tcb import read_curve, curve_hlsl
from nw06_raster_motion import curve_hlsl as legacy_hlsl


def raw(keys=None,base=None):
    return dict(version=1,tension_q16=0,continuity_q16=0,
                base_q16=base or [325376,661504,711168],
                keys=keys or [[0,[0,0,0]],[Q,[0,283904,0]]])


def f32(x):return struct.unpack("<f",struct.pack("<f",x))[0]


def model(curve,phase):
    s=next(x for x in curve.segments if x.begin<phase<x.end)
    t=f32((phase-s.begin)/(s.end-s.begin));rows=[];out=[]
    for (a,b,c,d),base in zip(s.axes,curve.base_q16):
        h0=f32(d*t);h1=f32(h0+c);h2=f32(h1*t);h3=f32(h2+b);h4=f32(h3*t);h5=f32(h4+a)
        rows.append((h0,h1,h2,h3,h4,h5));out.append(round(h5*Q)+base)
    return t,tuple(rows),tuple(out)


class Controls(unittest.TestCase):
    def test_actual_and_legacy(self):
        c=read_private(raw())
        self.assertEqual(trace(c,0)[2],(325376,661504,711168))
        self.assertEqual(trace(c,32768)[2],(325376,803456,711168))
        self.assertEqual(trace(c,Q-1)[2],(325376,945404,711168))
        self.assertEqual(trace(c,Q)[2],(325376,945408,711168))
        for p in (1,32768,Q-1):self.assertEqual(trace(c,p),model(c,p))
        legacy=read_curve(raw(),"legacy")
        self.assertEqual(curve_hlsl(legacy,"Ordinary"),legacy_hlsl(legacy,"Ordinary"))
        self.assertIn("precise float t=float(phase-",curve_hlsl(legacy,"Ordinary"))
        text=emit_private(c,"Scale")
        for token in ("ScalePhaseRatio","precise float3 h5","int3 offset","phase>65536u"):
            self.assertIn(token,text)

    def test_non_power_and_signed_half(self):
        c=read_private(raw([[0,[0,0,0]],[13,[1,-3,9]],[32782,[3278,-3282,9998]],[Q,[6553,-6553,20000]]],
                           [Q*2,Q*3,Q*4]))
        for s in c.segments:
            for n in {1,(s.end-s.begin)//2,s.end-s.begin-1}:
                self.assertEqual(trace(c,s.begin+n),model(c,s.begin+n))
        c=read_private(raw([[0,[0,0,0]],[2,[1,-1,3]],[Q,[32768,-32768,98304]]],[Q*2,Q*3,Q*4]))
        _,hs,values=trace(c,1)
        self.assertEqual([x[-1]*Q for x in hs],[.5,-.5,1.5])
        self.assertEqual(values,(2*Q,3*Q,4*Q+2))

    def test_clamped_constant_and_refusals(self):
        c=read_private(raw([[123,[0,0,0]]],[Q,Q,Q]))
        self.assertEqual(trace(c,0)[2],trace(c,Q)[2])
        for p in (-1,Q+1,True):
            with self.assertRaises(ValueError):trace(c,p)
        for key,value in (("version",True),("version",2),("tension_q16",1),("continuity_q16",1),
                          ("keys",[[0,[0,0,0]],[0,[1,1,1]]]),("base_q16",[0,0,0]),
                          ("base_q16",[-Q,Q,Q]),("base_q16",[64*Q+1,Q,Q]),("tangent_guard",[Q+1,[0,0,0]])):
            r=raw();r[key]=value
            with self.assertRaises(ValueError):read_private(r)
        # Positive endpoints, interior nonuniform tangent overshoot; a
        # key-only check would accept both curves.
        for ks in ([[0,[0,0,0]],[Q//2,[0,0,0]],[Q,[32*Q,0,0]]],
                   [[0,[0,0,0]],[Q//2,[0,0,0]],[Q,[-32*Q,0,0]]]):
            base=[Q,Q,Q] if ks[-1][1][0]>0 else [63*Q,Q,Q]
            with self.assertRaisesRegex(ValueError,"interior"):read_private(raw(ks,base))

    def test_reservation_and_fail_closed(self):
        b=reserve(256,2,64,1,3,2)
        self.assertEqual((b["vertices"],b["world"],b["line"],b["matrix"]),(4096,262144,524288,512))
        m=Meter(b);m.charge("line",b["line"])
        with self.assertRaises(ValueError):m.charge("line")
        for call in ((checked,(U64,2)),(plus,(U64,1)),(reserve,(256,2,64,1,3,5))):
            with self.assertRaises(ValueError):call[0](*call[1])
        self.assertEqual(reserve(256,2,128,2,3,3)["line"],3145728)

    def test_mask_and_bank_preflight(self):
        import nw03_compiler as compiler
        doc,issues=compiler.parse_graph_text((BASE/"room.nwgraph").read_text(),_defer_source_admission=True)
        self.assertFalse(issues)
        self.assertEqual(preflight_roster(doc),(3,("light_1","light_2")))
        doc.nodes["light_1"].params["mask"]=["65536"]
        self.assertEqual(preflight_roster(doc),(3,("light_2",)))
        doc.nodes["light_2"].params["amplitude"]=["0"]
        self.assertEqual(preflight_roster(doc),(3,()))
        doc.nodes["room_motion"].inputs["bank"]=("fake","out")
        with self.assertRaisesRegex(ValueError,"bankless"):preflight_roster(doc)

    def test_interval_world_point_camera_material(self):
        zero=np.zeros((1,3));pos=np.array([[1.,2.,3.]])
        world,nearest=finite_interval((pos,pos),(zero,zero),(zero,zero),Fraction(1,128),0.,[(0.,0.,0.)])
        self.assertGreater(world,3.7);self.assertGreater(nearest,3.7)
        with self.assertRaisesRegex(ValueError,"point"):finite_interval((pos,pos),(zero,zero),(zero,zero),Fraction(1,128),0.,[(1.,2.,3.)])
        big=np.array([[129.,0.,0.]])
        with self.assertRaisesRegex(ValueError,"world"):finite_interval((big,big),(zero,zero),(zero,zero),Fraction(1,128),0.,[])
        with self.assertRaisesRegex(ValueError,"camera"):finite_material(128,1,1,100,[])
        mat=dict(normal_mode="source",coordinates="camera_reflection",uv_scale=(4,4,4),uv_translation=(0,0,0))
        with self.assertRaisesRegex(ValueError,"material"):finite_material(10,128,1,1,[mat])

    def test_order_and_inverse_normal(self):
        from types import SimpleNamespace as N
        def stage(scale,turn,move):return dict(scale=scale,rotation_turns=turn,translation=move)
        path=[N(source_id="room_motion",transform=N(stages=[stage((1,1,1),(0,0,.25),(1,0,0))])),
              N(source_id="parent",transform=N(stages=[stage((1,1,1),(0,.25,0),(0,1,0))]))]
        p,n=position_normal(path,(1,1,0),(1,1,0),(2*Q,3*Q,Q))
        self.assertTrue(np.allclose(p,(0,3,2),atol=1e-6))
        self.assertTrue(np.allclose(n,(0,.5,1/3),atol=1e-6))
        self.assertFalse(np.allclose(n,position_normal(path,(1,1,0),(1,1,0),(2*Q,3*Q,Q),wrong_normal=True)[1]))
        self.assertFalse(np.allclose(p,position_normal(path,(1,1,0),(1,1,0),(2*Q,3*Q,Q),wrong_order=True)[0]))


if __name__=="__main__":unittest.main()
