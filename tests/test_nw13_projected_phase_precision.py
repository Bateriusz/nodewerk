"""Independent exact-key and interior phase arithmetic witnesses."""
from fractions import Fraction as Q
from pathlib import Path
import struct
import sys

import pytest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"tools"))
from film_projected_phase_precision import phase_spans


def f32(x,ftz=False):
    v=struct.unpack('<f',struct.pack('<f',x))[0]
    return 0.0 if ftz and abs(v)<2.0**-126 else v


def evaluated(a,b,n,d,ftz):
    # Explicit split operations, independently implemented from the bound.
    alpha=max(0.,min(1.,f32(f32(n)/f32(d),ftz)))
    return f32(a+f32(alpha*f32(b-a,ftz),ftz),ftz)


@pytest.mark.parametrize("ftz",[False,True])
@pytest.mark.parametrize("duration",[17,0xfffffffe])
def test_linear_encloses_exact_rational_oracle_and_cpu(ftz,duration):
    a=(f32(-.125),f32(1.0)); b=(f32(2.75),f32(-3.125))
    spans=list(phase_spans((0,duration),(a,b),"linear",duration))
    assert [(s.begin,s.end) for s in spans]==[(0,0),(1,duration-1),(duration,duration)]
    sample=range(1,duration) if duration<100 else (1,2,65535,65536,2**24-1,2**24,2**24+1,duration//2,duration-2,duration-1)
    for tick in sample:
        for axis,(x,y) in enumerate(zip(a,b,strict=True)):
            exact=Q(x)+(Q(y)-Q(x))*Q(tick,duration)
            actual=Q(evaluated(x,y,tick,duration,ftz))
            cpu=Q(x+(y-x)*(tick/duration))
            assert abs(exact)<=spans[1].magnitude[axis]
            assert abs(actual-exact)<=spans[1].error[axis]
            assert abs(cpu-exact)<=spans[1].error[axis]


def test_held_step_and_adjacent_keys_are_exact_without_interpolation():
    a=(f32(-3e38),f32(.5)); b=(f32(3e38),f32(-.5))
    for mode,ticks in (("step",(3,10)),("linear",(3,4))):
        spans=list(phase_spans(ticks,(a,b),mode,12))
        assert [(s.begin,s.end) for s in spans]==[(0,2),(3,ticks[1]-1),(ticks[1],12)]
        assert all(s.error==(0,0) for s in spans)
    with pytest.raises(ValueError,match="phase ticks 3..10"):
        list(phase_spans((3,10),(a,b),"linear",12))


def test_equal_and_subnormal_difference_and_large_constant():
    a=(2.0**-126,2.0**24); b=(2.0**-126+2.0**-149,2.0**24)
    middle=list(phase_spans((0,8),(a,b),"linear",8))[1]
    assert middle.error[1]==0
    assert middle.magnitude[1]==2**24  # not yet an admitted projected UV
    for ftz in (False,True):
        for tick in range(1,8):
            exact=Q(a[0])+(Q(b[0])-Q(a[0]))*Q(tick,8)
            assert abs(Q(evaluated(a[0],b[0],tick,8,ftz))-exact)<=middle.error[0]


@pytest.mark.parametrize("ticks,mode",[((0,0),"linear"),((0,9),"linear"),((0,2),"smoothstep")])
def test_reject_invalid_phase_track(ticks,mode):
    with pytest.raises(ValueError,match="invalid typed phase track"):
        list(phase_spans(ticks,((0.,0.),(1.,1.)),mode,8))
