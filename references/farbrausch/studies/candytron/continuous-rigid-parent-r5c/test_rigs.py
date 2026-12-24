"""Private Stage C neutral controls, no native or shared implementation."""
from copy import deepcopy
from fractions import Fraction as F
from unittest.mock import patch
import math
import unittest
import numpy as np

from rigid_numeric import (Q,ER,read_curve,evaluate,f32,sincos,matrix,transform,direction,
                           point_toward,direction_toward,pair_lower,squared_lower,
                           direction_certificate,require_direction)
from prove_rigs import (CASES,verify_attachment,verify_camera,raw_camera,parse_graph,
                        preflight,raw_affine,Meter,checked,plus)
from prove_bday import U64
from nw06_source_tcb import read_curve as public_read,evaluate_q16,curve_hlsl
from nw06_raster_motion import curve_hlsl as legacy_hlsl


def raw(keys,base=None,*,t=0,c=0):
    return dict(version=1,keys=keys,base_q16=base or [0,0,0],tension_q16=t,continuity_q16=c)


class Controls(unittest.TestCase):
    def test_exact_curve_non_power_and_signed_tie(self):
        r=raw([[0,[0,0,0]],[2,[1,-1,3]],[Q,[32768,-32768,98304]]],[Q,-Q,2*Q])
        self.assertEqual(evaluate(read_curve(r,128),1),(Q,-Q,2*Q+2))
        r=raw([[0,[0,26624,0]],[35652,[0,49152,0]],[Q,[0,54784,0]]],[0,-166913,0])
        c=read_curve(r,32);p=public_read(r,"source")
        for phase in (0,1,32768,35651,35652,35653,Q-1,Q):self.assertEqual(evaluate(c,phase),evaluate_q16(p,phase))
        self.assertEqual(curve_hlsl(p,"Ordinary"),legacy_hlsl(p,"Ordinary"))
        r=raw([[0,[0,8960,0]],[65448,[7936,-105217,0]]],t=512,c=-5632)
        c=read_curve(r,32);p=public_read(r,"source")
        for phase in (0,1,32768,64000,65447,65448,Q):self.assertEqual(evaluate(c,phase),evaluate_q16(p,phase))

    def test_guard_private_and_failures(self):
        r=raw([[0,[0,0,0]],[Q,[0xdf00,0,-0x11601]]],[0,61570,0])
        r["version"]=2;r["tangent_guard"]=[68608,[0,0,0]]
        c=read_curve(r,128,guard=True)
        self.assertEqual(evaluate(c,32768),(35680,61570,-44481))
        for phase in (True,-1,Q+1,68608):
            with self.assertRaises(ValueError):evaluate(c,phase)
        with self.assertRaises(ValueError):read_curve(r,128)
        with self.assertRaises(ValueError):public_read(r,"public v2")

    def test_trig_model(self):
        for a in (0.,.125,-.125,1.5707963705062866,-3.1415927410125732,63.,-201.):
            a=f32(a);s,c=sincos(a)
            self.assertEqual(s,f32(math.sin(a)));self.assertEqual(c,f32(math.cos(a)))
        for angles in ((0,0,0),(Q//4,Q//3,-Q//7),(0,-657921,0),(28795,-15210,8905)):
            m=np.asarray(matrix(angles))
            self.assertLess(np.linalg.norm(m.T@m-np.eye(3),ord=2),2*float(ER)+float(ER)**2)

    def test_canonical_identity_and_refusals(self):
        path=("leaf","common");owned=("leaf","common","foreign")
        kwargs=dict(graph_id="authentic",attachment_graph_id="authentic")
        self.assertTrue(verify_attachment(path,"common",owned,None,(1,1,1),**kwargs))
        for args,extra in (((path,"common",owned,None,(1,1,1)),{"stationary":True}),
                           ((path,"foreign",owned,None,(1,1,1)),{}),
                           ((path,"common",("leaf",),None,(1,1,1)),{}),
                           ((path,"common",owned,0,(1,1,1)),{}),
                           ((path,"common",owned,None,(1,2,1)),{}),
                           ((("leaf","leaf","common"),"common",owned,None,(1,1,1)),{}),
                           ((path,"common",owned,None,(1,1,1)),{"attachment_graph_id":"other"})):
            with self.assertRaises(ValueError):verify_attachment(*args,**(kwargs|extra))

    def test_relative_point_range_reflection_and_near(self):
        parent=matrix((0,0,Q//4));p=(2.,1.,0.);l=(5.,1.,0.);t=(3.,1.,2.)
        world=transform(p,parent,t);actual,rr=point_toward(world,l,parent,t,16)
        self.assertTrue(np.allclose(actual,(0,.75,0),atol=2e-6));self.assertEqual(rr,4.)
        frozen,_=point_toward(world,l,parent,(0.,0.,0.),16)
        self.assertFalse(np.allclose(actual,frozen))
        self.assertFalse(np.allclose(actual,(0,3.,0))) # quarter only once
        self.assertFalse(np.allclose(actual,(0,-.75,0))) # source order
        lo,d,_,_=pair_lower(3,3,0,6,4)
        self.assertGreater(float(lo),2.99);self.assertGreater(float(squared_lower(d)),float(F(1,2**20)))
        _,d,_,_=pair_lower(F(1,2**25),1,0,1,1)
        with self.assertRaises(ValueError):squared_lower(d)

    def test_direction_order_negation_and_threshold(self):
        base=(Q//8,Q//7,0);offset=(0,Q//9,Q//6);angle=tuple(a+b for a,b in zip(base,offset))
        parent=matrix((Q//10,0,Q//7));actual=direction(angle,parent)
        wrong_base=transform(matrix(base)[2],matrix(angle));wrong_base=transform(wrong_base,parent)
        wrong_order=transform(parent[2],matrix(angle))
        self.assertFalse(np.allclose(actual,wrong_base));self.assertFalse(np.allclose(actual,wrong_order))
        self.assertFalse(np.allclose(actual,transform(matrix(angle)[2],parent,(1.,2.,3.))))
        self.assertTrue(np.allclose(direction_toward(angle,parent),(actual[0],-actual[1],-actual[2])))
        self.assertGreater(float(direction_certificate()[1]),.99999)
        for x in (0,F(1,2**20)):
            with self.assertRaises(ValueError):require_direction(x)
        with self.assertRaises(ValueError):matrix((0,0,33*Q))

    def test_full_camera_and_preflight_no_bake(self):
        case=CASES["Global44"];_,detached=parse_graph(*case[:2]);_,full=parse_graph(*case[2:4])
        camera=raw_camera(full);self.assertEqual(len(verify_camera(camera,"Global44",case)["position"]["keys"]),5)
        frozen=raw_camera(detached)
        with self.assertRaises(ValueError):verify_camera(frozen,"Global44",case)
        frozen["windows"]=deepcopy(camera["windows"])
        with self.assertRaisesRegex(ValueError,"camera"):verify_camera(frozen,"Global44",case)
        r={"parent_rotation":(raw_affine(full,"common")["rotation_curve"],32,False),
           "camera_position":(camera["position"],64,False),"camera_angle":(camera["euler_radians"],64,False),
           "local_direction":(raw([[i,[0,0,0]] for i in (0,6272,14650,24199,55203,Q)]),32,False)}
        with patch("nw06_indexed_cage.bake",side_effect=AssertionError("must not bake before reserve")):
            sig,caps,_=preflight("Global44",detached,full,r,[dict(kind=0),dict(kind=2)])
        self.assertEqual((caps["vertices"],caps["stage_vertex"],caps["bank_vertex"],caps["pair"],caps["keys"]),(4096,8192,4096,4096,14))
        m=Meter(caps);m.charge("pair",caps["pair"])
        with self.assertRaises(ValueError):m.charge("pair")
        with self.assertRaises(ValueError):checked(U64,2)
        with self.assertRaises(ValueError):plus(U64,1)


if __name__=="__main__":unittest.main()
