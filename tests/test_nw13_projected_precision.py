"""Independent signed UV/mask/base same-hit arithmetic checks, not dispatch."""
from fractions import Fraction as Q
import json
import math
from pathlib import Path
import random
import struct
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"tools"))
from film_projected_phase_precision import phase_spans
from film_projected_precision import (
    Bound, base_after_layer, camera_basis, layer_error, point,
    primary_hit_delta, projected_coordinates,
)
from film_projected_surface import Layer


def fp32(x):
    return struct.unpack("<f", struct.pack("<f", x))[0]


def eval_scene(eye, target, authored_up, hit, normal, layers, base, tick, *, native, flush):
    def r(value):
        if not native:
            return value
        y = fp32(value)
        return 0. if flush and abs(y)<2.**-126 else y

    def dot(a, b):
        p = [r(x*y) for x,y in zip(a,b,strict=True)]
        return r(r(p[0]+p[1])+p[2])

    def cross(a, b):
        return tuple(r(r(a[i]*b[j])-r(a[j]*b[i])) for i,j in ((1,2),(2,0),(0,1)))

    def norm(a):
        if not native:
            div = math.hypot(*a)
            return tuple(v/div for v in a)
        factor = r(1/math.sqrt(dot(a, a)))
        return tuple(r(x*factor) for x in a)

    def smooth(x):
        k = r(x*r(1-x))
        return r(r(16*k)*k)

    f = norm(tuple(r(t-e) for t,e in zip(target,eye,strict=True)))
    right = norm(cross(f, authored_up))
    basis = (right, norm(cross(right, f)), f)
    cues=[]
    for layer in layers:
        if layer.coordinates == "camera_position":
            v = tuple(r(p-e) for p,e in zip(hit,eye,strict=True))
        else:
            d=max(map(abs,normal))
            v=norm(tuple(r(x/d) for x in normal))
        coord = tuple(dot(v,axis) for axis in basis)
        a,b = layer.phases
        phase = tuple(r(x+r(r(r(tick)/r(17))*r(y-x))) for x,y in zip(a,b,strict=True))
        uv = tuple(r(dot(a,coord)+b) for a,b in zip(layer.axes,phase,strict=True))
        wrap = tuple(r(v-math.floor(v)) for v in uv)
        mask = min(1.,max(0.,r(r(layer.opacity*smooth(wrap[0]))*smooth(wrap[1]))))
        base = tuple(r(a+r((r(b-a))*mask)) for a,b in zip(base,layer.color,strict=True))
        cues.append((wrap,mask,base))
    return cues


def layer(mode, first=(1, 0, 0), second=(0, 1, 0), phases=((-1.25, .75), (.5, -.125))):
    return Layer(mode, (first,second), (1.,.125,.75), .875, "linear", (0,17), phases)


def proof(layers, eye, target, up, travel, tick, base):
    eye, target, up = (tuple(map(point, a)) for a in (eye, target, up))
    basis = camera_basis(eye,target,up)
    assert basis[0][0].hi < 0  # F~+Z, authored up=+Y means R~-X.
    delta = primary_hit_delta(eye, tuple(map(point,travel)))
    checked=[]
    for spec in layers:
        phase = next(s for s in phase_spans(spec.ticks,spec.phases,spec.interpolation,17)
                     if s.begin<=tick<=s.end)
        c = projected_coordinates(basis, position_delta=delta if spec.coordinates=="camera_position" else None)
        uv,mask=layer_error(spec,phase,c)
        base=base_after_layer(base,spec,mask)
        checked.append((uv,mask,base))
    return checked


@pytest.mark.parametrize("flush",[False,True])
def test_same_hit_uv_mask_and_two_layer_base_enclose_split_binary32(flush):
    rng = random.Random(127)
    # Fully independent selected points as inputs, not claims about ray hits.
    for i in range(24):
        sample = lambda: rng.randint(-20,20)/8
        eye = (8+sample(),sample(),sample())
        target = (eye[0]+.25,eye[1]+.125,eye[2]+4)
        up = (0.,1.,0.)
        direction = tuple(sample()/4 for _ in range(3))
        distance = fp32(1.01)
        travel = tuple(x*distance for x in direction)
        ref_hit = tuple(e+t for e,t in zip(eye,travel,strict=True))
        actual_hit = tuple(fp32(e+fp32(t)) for e,t in zip(eye,travel,strict=True))
        normal = (-1.,sample()/4,2.**-130)  # signed, passing the real normal guard
        a = layer("camera_position", (.5,0,.25),(0,-.25,0))
        b = layer("camera_normal", (.25,0,1.),(0,1.,-.125))
        layers = (a,b) if i%2 else (b,a)
        tick=1+i%16
        rgb=(.25,.875,1.25)
        basis = camera_basis(*(tuple(map(point,v)) for v in (eye,target,up)))
        # Cover the stock multiply as well as the correlated eye roundtrip.
        delta = primary_hit_delta(tuple(map(point,eye)), tuple(
            Bound(Q(v), Q(v), abs(Q(fp32(v))-Q(v))) for v in travel))
        base=tuple(map(point,rgb))
        ideal=eval_scene(eye,target,up,ref_hit,normal,layers,rgb,tick,native=False,flush=False)
        actual=eval_scene(eye,target,up,actual_hit,normal,layers,rgb,tick,native=True,flush=flush)
        for spec, a, b in zip(layers, ideal, actual, strict=True):
            phase=next(s for s in phase_spans(spec.ticks,spec.phases,spec.interpolation,17)
                       if s.begin<=tick<=s.end)
            coord=projected_coordinates(basis,position_delta=delta if spec.coordinates=="camera_position" else None)
            uv,mask=layer_error(spec,phase,coord)
            base=base_after_layer(base,spec,mask)
            for x,y,tolerance in zip(a[0],b[0],uv,strict=True):
                d=abs(Q(x)-Q(y))
                assert min(d,1-d)<=tolerance
            assert abs(Q(a[1])-Q(b[1])) <= mask
            for x,y,enclosure in zip(a[2],b[2],base,strict=True):
                assert abs(Q(x)-Q(y)) <= enclosure.e


def test_wrap_adjacent_split_camera_and_correlated_world_hit():
    a = layer("camera_position", phases=((-.00000001,.5),(.00000001,.5)))
    # An eye box can span a scene or override range; hit shares the same eye.
    # Its difference bound must not expand by an independent eye excursion.
    views = (Bound(32,40),point(0),point(0))
    travel = (Bound(-1,1,Q(1,2**24)),point(0),point(1))
    out=primary_hit_delta(views,travel)
    assert (-1,1)==(out[0].lo,out[0].hi)
    assert out[0].e < Q(1,2**16)
    case=proof((a,), (0,0,0),(0,0,1),(0,1,0),(0,0,2),8,(point(0),)*3)
    assert max(case[0][0])<Q(1,1024)


def test_refuse_degenerate_basis_huge_phase_and_imprecise_base():
    eye=(point(0),)*3
    target=(point(0),point(0),point(1))
    with pytest.raises(ValueError,match="normalization margin"):
        camera_basis(eye,target,target)
    bad = layer("camera_position", phases=((2.**24,.75),(2.**24,.75)))
    with pytest.raises(ValueError,match="circular UV error"):
        proof((bad,),(0,0,0),(0,0,1),(0,1,0),(.25,0,2),1,(point(0),)*3)
    with pytest.raises(ValueError,match="base error"):
        base_after_layer((point(1e8),)*3,layer("camera_normal"),Q(1,2**18))
    with pytest.raises(ValueError,match="finite binary32"):
        primary_hit_delta((point(3e38),)*3,(point(3e38),)*3)


def test_actual_camera_tracks_and_transition_cover_fractional_override_poses():
    import film_projected_camera_precision as stock_proof
    import nw03_compiler as compiler
    import nw13_film as film
    import nw13_scene

    fixture = Path(__file__).resolve().parents[1]/"fixtures/release-samples/solid-surface/tread.nwgraph"
    graph = compiler.load_graph(fixture)
    root = graph.nodes["film"]
    options = json.loads(root.params["production"][0])
    del options["solid_surface"]
    options["rendering"]["max_distance"]=12
    root.params["production"]=[json.dumps(options)]
    scene_doc=json.loads(root.params["scene"][0])
    shot=scene_doc["cameras"][0]["shots"][0]
    shot["end_tick"]=1200
    test_track=lambda rows: {"keys":[{"tick":t,"value":p,"interpolation":mode} for t,p,mode in rows]}
    shot["position_track"]=test_track([
        (0,[0,0,3],"linear"),(600,[0,0,3.25],"smoothstep"),
        (1200,[0,0,3.125],"linear")])
    intro= dict(shot, id="blend", position=[0,0,3.125], start_tick=1200, end_tick=2400,
                transition="smoothstep", transition_ticks=360)
    intro["position_track"]=test_track([
        (1200,[0,0,3.125],"linear"),(1800,[0,0,3.75],"step"),(2400,[0,0,3.5],"linear")])
    scene_doc["cameras"][0]["shots"].append(intro)
    root.params["scene"]=[json.dumps(scene_doc)]
    scene=film.FrameOracle(graph,root).scene  # ordinary graph admission and pose validation
    p=layer("camera_position",(.125,0,0),(0,.125,0))
    n=layer("camera_normal",(.125,0,0),(0,.125,0))
    spans=list(stock_proof._control_spans(scene))
    assert [(a,b) for _,_,_,a,b in spans]==[
        (0,0),(0,600),(600,600),(600,1200),(1200,1200),(1200,1560),
        (1560,1560),(1560,1800),(1800,1800),(1800,2400),(2400,2400)]
    for shot,prev,finish,a,b in spans:
        q,basis=stock_proof._camera_domain(shot,prev,finish,a,b)
        assert basis[0][0].lo>=0  # F=-Z, authored up=+Y means R=+X.
        for t in (a,) if a==b else (a+Q(1,2), (a+b)/2, b-Q(1,2)):
            pose=nw13_scene.camera_state(scene,float(t))
            assert all(x.actual[0] <= Q(y) <= x.actual[1] for x,y in zip(q,pose.position,strict=True))
    assert 10<stock_proof.certify(scene,{"plaster":(p,n)},native_limit=12,cpu_limit=12,visit_budget=50)<30
    with pytest.raises(ValueError,match="proof exhausted"):
        stock_proof.certify(scene,{"plaster":(p,n)},native_limit=12,cpu_limit=12,visit_budget=1)
    bad=layer("camera_normal", phases=((2.**24,.75),(2.**24,.75)))
    with pytest.raises(ValueError,match="material 'plaster'.*circular UV"):
        stock_proof.certify(scene,{"plaster":(bad,)},native_limit=12,cpu_limit=12,visit_budget=50)
