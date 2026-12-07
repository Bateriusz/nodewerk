"""Bounded component contract, not full graph or native qualification."""
import copy
from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"tools"))
import film_screen_layers as layers


def row(blend="multiply", base=None):
    return {"blend":blend,"rect_q16":[0,0,65536,65536],
            "base_rgb_q16":base or [65536]*3,"offset_q16":[0]*3}


def parse(*rows):
    return layers.parse({"version":1,"layers":list(rows)},16)


def test_order_and_coverage():
    m,a = row(base=[16384,32768,65536]),row("add",[32768,16384,0])
    m["rect_q16"] = a["rect_q16"] = [24576,0,57344,65536]
    ma,am = parse(m,a),parse(a,m)
    rgb=(.2,.6,.8)
    assert layers.apply_pixel(ma,rgb,1,0,4,1,0) == pytest.approx((704/1275,704/1275,4/5))
    assert layers.apply_pixel(am,rgb,2,0,4,1,0) == pytest.approx((11456/65025,27776/65025,4/5))
    for x in (0,3):
        assert layers.apply_pixel(ma,(2,-1,.5),x,0,4,1,0)==(2,-1,.5)
    assert layers.apply_pixel(parse(row()),(2,-1,.5),0,0,1,1,0)==(1,0,.5)
    assert layers.apply_pixel(parse(row()),rgb,0,0,1,1,0)==rgb


def test_signed_track_exact_keys_hold_and_step():
    m=row();m.pop("offset_q16")
    m["offset_track"]={"interpolation":"linear","keys":[
        {"tick":2,"value_q16":[-131072,-65536,-32768]},
        {"tick":6,"value_q16":[0,0,0]}]}
    linear,=parse(m)
    assert linear.codes(0)==linear.codes(2)==(0,0,128)
    assert linear.codes(4)==(0,128,192)
    assert linear.codes(6)==linear.codes(16)==(255,255,255)
    m["offset_track"]["interpolation"]="step"
    step,=parse(m)
    assert step.codes(5)==(0,0,128) and step.codes(6)==(255,255,255)
    m["offset_track"]["keys"][0]["value_q16"][0]=-2**31
    m["offset_track"]["keys"][1]["value_q16"][0]=2**31-1
    m["offset_track"]["interpolation"]="linear"
    with pytest.raises(ValueError,match="unproved linear factor"):
        parse(m)


def test_rectangle_integer_bounds_match_exact_centers():
    for width in (1,3,4,17,1919):
        for left,right in ((0,65536),(24576,57344),(32768,32769),(1,2)):
            m=row();m["rect_q16"]=[left,0,right,65536]
            layer,=parse(m);l,_,r,_=layer.bounds(width,1)
            assert all((l<=x<r)==(2*width*left<=(2*x+1)*65536<2*width*right)
                       for x in range(width))


@pytest.mark.parametrize("patch", [{"blend":"alpha"},{"base_rgb_q16":[True,0,0]},
    {"rect_q16":[0,0,0,1]},{"offset_q16":[0,0,2**31]}, {"extra":0},
    {"offset_track":{"interpolation":"step","keys":[]}}])
def test_invalid_layer(patch):
    m=copy.deepcopy(row());m.update(patch)
    with pytest.raises(ValueError):
        parse(m)
