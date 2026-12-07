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
