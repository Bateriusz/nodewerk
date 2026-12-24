"""Private source-only numeric controls: no compiler, driver, runtime or package."""
from copy import deepcopy
from fractions import Fraction
import re
import struct
import unittest

from guarded_curve import Q, read_private, trace, emit_private
import nw06_source_tcb as public_tcb
import nw06_raster_motion as legacy


def actual():
    return dict(version=2,tension_q16=0,continuity_q16=0,base_q16=[0,61570,0],
                keys=[[0,[0,0,0]],[Q,[0xdf00,0,-0x11601]]],
                tangent_guard=[68608,[0,0,0]])


def f32(x):
    return struct.unpack("<f",struct.pack("<f",x))[0]


def bits(x):
    return struct.unpack("<I",struct.pack("<f",x))[0]


def integer_ratio(n,d):
    """Independent model of the emitted uint normalization/split quotient."""
    if n==0:
        return 0
    shift=0
    while n<d:
        n <<= 1
        shift += 1
    remainder=n-d
    limb=remainder<<16
    high,remainder=divmod(limb,d)
    limb=remainder<<7
    low,remainder=divmod(limb,d)
    mantissa=(1<<23)+(high<<7)+low
    twice=2*remainder
    if twice>d or twice==d and mantissa&1:
        mantissa+=1
    if mantissa==1<<24:
        mantissa>>=1
        shift-=1
    return ((127-shift)<<23)|(mantissa&0x7fffff)


def model(c,phase):
    """Binary64 operations on binary32 inputs then explicit round to f32."""
    seg=next(s for s in c.segments if s.begin < phase < s.end)
    t=f32((phase-seg.begin)/(seg.end-seg.begin))
    rows=[]; out=[]
    for (a,b,cc,d),base in zip(seg.axes,c.base_q16):
        h0=f32(d*t); h1=f32(h0+cc); h2=f32(h1*t); h3=f32(h2+b); h4=f32(h3*t); h5=f32(h4+a)
        rows.append((h0,h1,h2,h3,h4,h5))
        out.append(round(h5*Q)+base)
    return t,tuple(rows),tuple(out)


class Controls(unittest.TestCase):
    def test_source_guard(self):
        c=read_private(actual())
        self.assertEqual([x[0] for x in c.keys],[0,Q])
        self.assertEqual([(x.begin,x.end) for x in c.segments],[(0,Q)])
        self.assertEqual(trace(c,0)[2],(0,61570,0))
        self.assertEqual(trace(c,32768)[2],(35680,61570,-44481))
        dropped=actual();dropped["version"]=1;del dropped["tangent_guard"]
        self.assertEqual(public_tcb.evaluate_q16(public_tcb.read_curve(dropped,"guard dropped"),32768),
                         (28544,61570,-35584))
        self.assertEqual(trace(c,65535)[2],(57088,61570,-71169))
        self.assertEqual(trace(c,Q)[2],(57088,61570,-71169))
        raw=actual()
        raw["tangent_guard"]=[68608,[0xdf00*2,0,-0x11601*2]]
        # An admissible different guard changes the preceding segment;
        # immutable endpoints do not depend on that guard.
        changed=read_private(raw)
        self.assertNotEqual(trace(c,32768)[2],trace(changed,32768)[2])
        self.assertEqual(trace(c,Q)[2],trace(changed,Q)[2])
        for p in (1,32768,65535):
            self.assertEqual(trace(c,p),model(c,p))

    def test_non_power_of_two_and_ratio_rounding(self):
        raw=actual()
        raw["keys"]=[[0,[0,0,0]],[13,[1,-3,9]],[32782,[3278,-3282,9998]],[Q,[6553,-6553,20000]]]
        raw["tangent_guard"]=[68608,[6860,-6860,21000]]
        c=read_private(raw)
        for seg in c.segments:
            for n in {1,(seg.end-seg.begin)//2,seg.end-seg.begin-1}:
                p=seg.begin+n
                independent=model(c,p); observed=trace(c,p)
                self.assertEqual(observed,independent)
                self.assertEqual(integer_ratio(n,seg.end-seg.begin),bits(independent[0]))
        # Search many near midpoint mantissa thresholds on bounded, non-power-of-two ratios.
        for d in (3,13,257,32769,65535,65536):
            for n in {1,d//2,d-1,*range(1,d,max(1,d//257))}:
                self.assertEqual(integer_ratio(n,d),bits(f32(n/d)))

    def test_actual_signed_half_q16_and_integer_base(self):
        raw=dict(version=2,tension_q16=0,continuity_q16=0,base_q16=[1,-1,3],
                 keys=[[0,[0,0,0]],[2,[1,-1,3]],[Q,[32768,-32768,98304]]],
                 tangent_guard=[68608,[34304,-34304,102912]])
        c=read_private(raw)
        t,rows,result=trace(c,1)
        self.assertEqual([r[-1]*Q for r in rows],[0.5,-0.5,1.5])
        self.assertEqual(result,(1,-1,5))
        self.assertEqual((t,rows,result),model(c,1))

    def test_closed_and_v1(self):
        mutants=[]
        for key,value in (("version",True),("version",1),("tension_q16",1),("base_q16",[0,0]),
                          ("tangent_guard",[Q,[0,0,0]]),("tangent_guard",[2*Q+1,[0,0,0]]),
                          ("tangent_guard",[68608,[64*Q+1,0,0]]),
                          ("keys",[[0,[0,0,0]],[Q-1,[1,0,0]]]),
                          ("keys",[[Q,[0,0,0]],[Q,[0,0,0]]]),
                          ("keys",[[i,[0,0,0]] for i in range(7)]+[[Q,[0,0,0]]]),
                          ("extra",0)):
            r=actual();r[key]=value;mutants.append(r)
        r=actual();del r["tangent_guard"];mutants.append(r)
        for raw in mutants:
            with self.assertRaises(ValueError):
                read_private(raw)
        c=read_private(actual())
        for p in (-1,Q+1,68608,True):
            with self.assertRaises(ValueError):
                trace(c,p)
        with self.assertRaises(ValueError):
            emit_private(c,"invalid;name")
        with self.assertRaises(ValueError):
            public_tcb.read_curve(actual(),"must reject v2")
        v1=actual();v1["version"]=1;del v1["tangent_guard"]
        p=public_tcb.read_curve(v1,"ordinary")
        q=legacy.read_source_curve([[k,[x/Q for x in a]] for k,a in v1["keys"]],
                                   [x/Q for x in v1["base_q16"]],"legacy")
        self.assertEqual(public_tcb.curve_hlsl(p,"Ordinary"),legacy.curve_hlsl(q,"Ordinary"))
        self.assertIn("precise float t=float(phase-",public_tcb.curve_hlsl(p,"Ordinary"))

    def test_emitter_explicit_ratio_and_refusal(self):
        h=emit_private(read_private(actual()),"Guarded")
        self.assertIn("bool Guarded(uint phase,out float3 value)",h)
        self.assertIn("if(phase>65536u){value=0.0;return false;}",h)
        self.assertIn("GuardedPhaseRatio(phase-0u,65536u)",h)
        self.assertIn("if(phase==65536u)",h)
        self.assertNotRegex(h,r"phase[<=>]+68608u")
        self.assertNotRegex(h,r"float\(phase-")
        for i in range(6):
            self.assertIn(f"precise float3 h{i}=",h)
        self.assertIn("int3 offset=int3(round(h5*65536.0))",h)
        self.assertIn("value=float3(offset+int3(0,61570,0))",h)


if __name__=="__main__":
    unittest.main()
