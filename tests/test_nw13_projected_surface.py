"""Typed-field and independent coordinate tests; no native qualification."""
import copy
import math
from pathlib import Path
import sys

import pytest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"tools"))
import film_projected_surface as surface


B=((-1.,0.,0.),(0.,1.,0.),(0.,0.,1.))
E=(0.,0.,0.)
P=(.25,.25,2.)
N=(0.,0.,1.)


def row(mode="camera_position",color=None):
    return {"coordinates":mode,"axes":[[1,0,0],[0,1,0]],"phase":[0,0],
            "pattern":"pulse_rect","color":color or [1,0,0],"opacity":1}


def parse(*rows):
    return surface.parse({"version":1,"materials":{"m":{"layers":list(rows)}}},16,["m"])["m"]


def test_signed_projection_and_independent_motion():
    p,n=row(),row("camera_normal",[0,1,0]);n["phase"]=[.5,.5]
    ls=parse(p,n)
    assert surface.weights(ls,E,B,P,N,0)==pytest.approx((.31640625,1.))
    assert surface.weights(ls,(.25,0,0),B,P,N,0)==pytest.approx((0,1.))
    n["phase"]=[.25,.5];ls2=parse(p,n)
    assert surface.weights(ls2,E,B,P,N,0)==pytest.approx((.31640625,.5625))
    assert surface.weights(ls,E,B,P,(0.,0.,0.),0)==pytest.approx((.31640625,0.))
    assert surface.weights(ls,E,B,P,(math.nan,0,0),0)==pytest.approx((.31640625,0.))
    assert surface.weights(ls,E,B,P,(0.,0.,-1.),0)==pytest.approx((.31640625,1.))


def test_unwrapped_phase_and_order():
    p=row();p.pop("phase");p["phase_track"]={"interpolation":"linear","keys":[
        {"tick":2,"value":[-.5,0]},{"tick":10,"value":[.5,0]}]}
    n=row("camera_normal",[0,1,0]);n["phase"]=[.25,.5]
    ls=parse(p,n);assert ls[0].phase_at(0)==(-.5,0)
    assert ls[0].phase_at(6)==(0,0) and ls[0].phase_at(16)==(.5,0)
    v=surface.color_at(ls,(0,0,0),E,B,P,N,6)
    w=surface.color_at(parse(n,p),(0,0,0),E,B,P,N,6)
    assert v!=w and v==surface.color_at(ls,(0,0,0),E,B,P,N,6)
    with pytest.raises(ValueError,match="basis"):
        surface.weights(ls,E,((0,0,0),)*3,P,N,6)


@pytest.mark.parametrize("patch", [{"coordinates":"uv"},{"opacity":True},
    {"phase":[math.nan,0]},{"phase":[2**-130,0]},{"axes":[[1,0,0],[1,0,0]]},
    {"color":[2,0,0]},{"pattern":"texture"},{"extra":1}])
def test_invalid_layer(patch):
    p=copy.deepcopy(row());p.update(patch)
    with pytest.raises(ValueError):
        parse(p)


def test_duplicate_mode_and_unused_material():
    with pytest.raises(ValueError,match="duplicate"):
        parse(row(),row())
    with pytest.raises(ValueError,match="used materials"):
        surface.parse({"version":1,"materials":{"m":{"layers":[row()]}}},16,["other"])


def test_exact_authored_rounding_and_json_rewrite_at_both_midpoints():
    from decimal import Decimal as D, localcontext
    import json
    import struct

    bits=lambda f:struct.unpack("<I",struct.pack("<f",f))[0]
    with localcontext() as ctx:
        ctx.prec=300
        delta=D(2)**-220
        low=D(2)**-126-D(2)**-150
        # The lower f32 is even at the first interior midpoint, odd at the
        # second; a blanket tie-down/tie-up fix would fail one of these.
        even=D(1)+D(2)**-24
        odd=D(1)+3*D(2)**-24
        high=D(2)**128-D(2)**103
        cases=(
            (low-delta,None),(low,0x00800000),(low+delta,0x00800000),
            (even-delta,0x3f800000),(even,0x3f800000),(even+delta,0x3f800001),
            (odd-delta,0x3f800001),(odd,0x3f800002),(odd+delta,0x3f800002),
            (high-D(1),0x7f7fffff),(high,None),(high+D(1),None),
        )
        tokens=[(format(v,"f")+(".0" if v>=high-1 else ""),b) for v,b in cases]
    for token,target in tokens:
        for sign in ("","-"):
            raw='{"projected_surface":{"lane":'+sign+token+'}}'
            if target is None:
                with pytest.raises(ValueError,match="binary32"):
                    surface.strict_production(raw)
                continue
            expect=target | (0x80000000 if sign else 0)
            first=surface.strict_production(raw)
            second=surface.strict_production(json.dumps(first))
            for settings in (first,second):
                assert bits(surface._scalar(settings["projected_surface"]["lane"],"lane"))==expect
    imid=2**64+2**40
    assert [bits(surface._scalar(imid+d,"integer")) for d in (-1,0,1)]==[0x5f800000,0x5f800000,0x5f800001]


def test_projection_only_duplicate_and_huge_exponent_guards(monkeypatch):
    import json

    stock='{"other":17,"other":3,"rendering":{"max_distance":12,"max_distance":1}}'
    unopted=json.loads(stock)
    assert surface.authored_production(stock,unopted) is unopted
    assert surface.strict_production(stock)=={"other":3,"rendering":{"max_distance":1}}
    for raw,duplicate in (
        ('{"other":17,"other":3,"projected_surface":{"lane":0.125}}',"other"),
        ('{"rendering":{"max_distance":12,"max_distance":1},"projected_surface":{}}',"max_distance"),
        ('{"projected_surface":{"lane":0.125},"projected_surface":{}}',"projected_surface"),
        ('{"projected_surface":{"lane":1e-400,"lane":0.125}}',"lane"),
        ('{"projected_surface":{"legit":0,"nested":[{"dup":2,"dup":3}]}}',"dup"),
    ):
        with pytest.raises(ValueError,match=f"duplicate.*{duplicate}"):
            surface.authored_production(raw,json.loads(raw))

    def unexpected_decimal(_):
        pytest.fail("unbounded exponent must not reach decimal conversion")
    monkeypatch.setattr(surface,"Decimal",unexpected_decimal)
    exponent="9"*4096
    for literal in ("1e"+exponent,"-1e-"+exponent):
        with pytest.raises(ValueError,match="binary32"):
            surface.strict_production('{"projected_surface":{"lane":'+literal+'}}')
    for literal,sign in (("0e"+exponent,1.),("-0.000E-"+exponent,-1.)):
        settings=surface.strict_production('{"projected_surface":{"lane":'+literal+'}}')
        value=settings["projected_surface"]["lane"]
        assert value==0. and math.copysign(1.,value)==sign
