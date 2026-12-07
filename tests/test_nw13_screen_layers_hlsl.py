"""Source and numeric component tests. Actual DXIL is a separate gate."""
from fractions import Fraction
from pathlib import Path
import random
import struct
import sys

import pytest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"tools"))
import film_screen_layers as sl
import film_screen_layers_hlsl as hlsl


def layer(keys, mode="linear", blend="multiply", base=None):
    return sl.parse({"version":1,"layers":[{"blend":blend,
        "rect_q16":[24576,0,57344,65536],"base_rgb_q16":base or [65536]*3,
        "offset_track":{"interpolation":mode,"keys":[
            {"tick":t,"value_q16":v} for t,v in keys]}}]},0xfffffffe)[0]


def test_source_balanced_intervals_and_saturation():
    a=layer([(2,[-2**31,-65536,-32768]),(6,[-2**31,-32768,0]),
             (7,[2**31-1,0,0]),(16,[2**31-1,1,1])])
    s=hlsl.shader_source((a,),4,1)
    assert "if(t<7u)" in s and "if(t<6u)" in s
    assert "if(t<=2u)return uint3(0u,0u,128u)" in s
    assert "float(t-2u)/float(4u)" in s
    assert "return uint3(0u,nwSLCode(-65536,-32768,65536u,alpha)," in s
    assert "pixel.x>=1u && pixel.x<3u" in s
    assert "color=saturate(color)*factor;" in s
    assert "register(" not in s and "outputImage" not in s
    assert "float(t-6u)" not in s # adjacent keys, no interior tick


def test_exact_primary_hook_and_order():
    a=layer([(0,[0,0,0])]);b=layer([(0,[0,0,0])],blend="add")
    stock="[numthreads(GROUP_X,GROUP_Y,1)]\nvoid CSMain(uint3 pixel:SV_DispatchThreadID){\n    uint t=0;\n    float3 color=0;\n"+hlsl._STORE+"\n#endif\n}"
    assert hlsl.specialize(stock,(),4,1)==stock
    s=hlsl.specialize(stock,(a,b),4,1)
    assert s.count(hlsl.MARKER)==1
    assert s.index(hlsl.MARKER)<s.index("[numthreads(GROUP_X,GROUP_Y,1)]\nvoid CSMain(")
    assert s.index("color=saturate(color)*factor;")<s.index("color=saturate(saturate(color)+factor);")
    assert s.index("color=nwSLApply")<s.index(hlsl._STORE)
    for wrong in (s,stock.replace("CSMain","Other"),stock+stock):
        with pytest.raises(ValueError,match="unrecognized"):
            hlsl.specialize(wrong,(a,),4,1)


def test_binary32_model_vs_exact_reference():
    def f(x): return struct.unpack('<f',struct.pack('<f',x))[0]
    rng=random.Random(128)
    for _ in range(1200):
        d=rng.choice((16,16777217,0xfffffffe))
        a,b=[rng.randrange(-2**24,2**24) for _ in range(2)]
        c=rng.randrange(65537)
        x=layer([(0,[a]*3),(d,[b]*3)],base=[c]*3)
        n=rng.randrange(1,d)
        if max(c+a,c+b)<=0: code=0
        elif min(c+a,c+b)>=65536: code=255
        else:
            alpha=min(1.,max(0.,f(f(n)/f(d))))
            aa,bb=f(a/65536),f(b/65536)
            q=f(f(aa+f(alpha*f(bb-aa)))+c/65536)
            code=min(255,int(max(0.,min(1.,q))*256))
        exact=Fraction(c+a,256)+Fraction((b-a)*n,256*d)
        want=max(0,min(255,exact.numerator//exact.denominator))
        assert x.codes(n)==(want,)*3 and abs(code-want)<=1
