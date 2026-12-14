"""Choose nonambiguous stock-rendered RGB sites by inverse projection and ray slabs."""
from dataclasses import replace
from fractions import Fraction
from math import copysign, cos, sin, pi, floor
from struct import pack, unpack
import json
from source_inputs import compiler
import nw06_retained as retained

def f32(value):
    value = unpack("<f",pack("<f",value))[0]
    return copysign(0.,value) if abs(value) < 2**-126 else value


def phase_value(clock, tick, duration):
    tick = min(tick,duration)
    q = min(clock["span"],clock["offset"]+(clock["numerator"]*tick+clock["remainder"])//clock["denominator"])
    return q, f32(q/clock["span"])


def slab_curve(keys, x, *, cubic):
    if x <= keys[0][0]:
        return keys[0][1]
    if x >= keys[-1][0]:
        return keys[-1][1]
    i = next(i for i,(_,upper) in enumerate(zip(keys,keys[1:])) if x < upper[0])
    a,v0 = keys[i]
    b,v1 = keys[i+1]
    span = f32(b-a)
    t = f32(f32(x-a)/span)
    if not cubic:
        return tuple(f32(v+f32(t*f32(w-v))) for v,w in zip(v0,v1,strict=True))
    delta = f32(v1-v0)
    outgoing = f32(f32(span*f32(v1-keys[i-1][1]))/f32(b-keys[i-1][0])) if i else delta
    incoming = (f32(f32(span*f32(keys[i+2][1]-v0))/f32(keys[i+2][0]-a))
                if i+2 < len(keys) else delta)
    a3 = f32(f32(outgoing+incoming)-f32(2*delta))
    a2 = f32(f32(f32(3*delta)-f32(2*outgoing))-incoming)
    return f32(f32(f32(f32(f32(f32(a3*t)+a2)*t)+outgoing)*t)+v0)


def one_stage(model, tick, duration):
    _,u = phase_value(model["clock"],tick,duration)
    stage, = model["stages"]
    channels = {"transform.rotation":list(stage["rotation_turns"]),"transform.position":list(stage["translation"])}
    for term in stage["terms"]:
        source = term["phase"]
        value = f32(f32(u*source["multiply"])+source["add"])
        phase = f32(value-floor(value)) if source["repeat"] else max(0.,min(1.,value))
        target = channels[term["channel"]]
        if term["interpolation"] == "cubic":
            index = "xyz".index(term["axis"])
            delta = slab_curve(term["curve"].keys,phase,cubic=True)
            target[index] = f32(target[index]+f32(delta*term["gain"]))
        else:
            delta = slab_curve(term["keys"],phase,cubic=False)
            target[:] = [f32(x+f32(y*term["gain"])) for x,y in zip(target,delta,strict=True)]
    return stage["scale"], channels["transform.rotation"], channels["transform.position"]


def expected(scene,pixel,tick,*,compensate=True,near_override=None):
    ax,ay,w,h=scene.viewport
    if scene.version==9:
        _,dest_y,_,_=scene.aperture.destination
        y=pixel[1]-dest_y
    else:
        y=pixel[1]-ay
    x=pixel[0]-ax
    if not (0<=x<w and 0<=y<h):return None
    if scene.version==9:
        _,phase=phase_value(scene.model_transform['clock'],tick,scene.duration)
        if scene.scene_translation is not None or scene.camera['time_scale'] != 1 or any(
                value != 0 for lane in (*scene.camera['position'][1:],*scene.camera['rotation_turns']) for _,value in lane.keys):
            raise ValueError("analytic camera must use the one measured positional lane")
        eye=slab_curve(scene.camera['position'][0].keys,phase,cubic=True)
        ox,oy=eye+1/(w*.5),-1/h
        dx=((2*(x+(.0 if compensate else .5))/w)-1)/.5
        dy=1-2*(y+(.0 if compensate else .5))/h
        near,far=.125,1e9
    else:
        ox=oy=0
        dx=(2*(x+.5)/w-1)/.5
        dy=(1-2*(y+.5)/h)
        near,far=.125,32
    if near_override is not None: near=near_override
    ranked=[]
    for ordinal,(assembly,batch) in enumerate(zip(scene.assembly,scene.batches,strict=True)):
        scale,turn,move=one_stage(scene.models[batch.models[0]],tick,scene.duration)
        if scale != (1,1,1) or turn[0] != 0 or turn[2] != 0 or assembly['transform'] != (1,1,1,0,0,0,0,0,0):
            raise ValueError("analytic inverse slabs require a single world Y rotation and translation")
        theta=2*pi*turn[1]
        def undo(px,py,pz):return px*cos(theta)-pz*sin(theta),py,px*sin(theta)+pz*cos(theta)
        o=undo(ox-move[0],oy-move[1],-move[2]);d=undo(dx,dy,1)
        for p in assembly['prototypes']:
            low,high=near,far
            for a,b,sz,center in zip(o,d,p['srt'][:3],p['srt'][6:],strict=True):
                if abs(b)<1e-14:
                    if not center-sz/2<a<center+sz/2:
                        high=-1;break
                    continue
                v0,v1=sorted(((center-sz/2-a)/b,(center+sz/2-a)/b))
                low=max(low,v0);high=min(high,v1)
            if low<high: ranked.append((low,ordinal,p['id']))
    return min(ranked) if ranked else None


def owns(scene,pixel,tick):
    hit=expected(scene,pixel,tick)
    return None if hit is None else hit[1:]


def probe(scene,pixel,tick):
    first=expected(scene,pixel,tick)
    ordinal=None if first is None else first[1]
    color=(0,0,0) if ordinal is None else tuple(floor(x*255+.5) for x in scene.materials[ordinal].base_rgb)
    return dict(pixel=pixel,tick=tick,hit=first,rgb8=color)


def tap_addresses(scene, pixel, margin=0):
    x,y,dw,dh=scene.aperture.destination; aw,ah=scene.viewport[2:]
    local=(pixel[0]-x,pixel[1]-y)
    axis=[Fraction((2*i+1)*a,2*d)-Fraction(1,2) for i,a,d in zip(local,(aw,ah),(dw,dh),strict=True)]
    indices=[tuple(min(a-1,max(0,floor(u)+j)) for j in range(-margin,2+margin)) for u,a in zip(axis,(aw,ah),strict=True)]
    return [(sx, sy) for sx in indices[0] for sy in indices[1]]


def footprint(scene, pixel, tick, margin=0):
    x, y, _, _ = scene.aperture.destination
    return [owns(scene, (sx+x, sy+y), tick) for sx, sy in tap_addresses(scene, pixel, margin)]


def source_observations(paths):
    analytic = retained.read(compiler.load_graph(paths["analytic"]))
    finite = retained.read(compiler.load_graph(paths["finite-far"]))
    child = paths["analytic-linked"].with_name("analytic-child.nwgraph")
    fhd = retained.read(compiler.load_graph(child))
    if replace(analytic, width=1920, height=1080) != fhd:
        raise ValueError("linked analytic operand changes more than present extent")
    points = ((142,54),(65,59),(140,81),(91,63),(74,50),(115,67),(141,67),(138,53),(100,78),(92,90))
    ticks = (41738,41739,166956,187826)
    clocks = [(tick, phase_value(analytic.model_transform['clock'],tick,analytic.duration)[0]) for tick in ticks]
    linked = []
    for master, pixel, owner in ((0,(858,499),(2,1)),(146088,(710,682),(3,1))):
        local = 41738+master
        if footprint(fhd, pixel, local) != [owner]*4 or set(footprint(fhd, pixel, local, 4)) != {owner}:
            raise ValueError("linked observation lacks four-texel interior ownership")
        if master == 0 and footprint(fhd, pixel, master) != [None]*4:
            raise ValueError("zero-start linked donor is indistinguishable")
        linked.append(dict(tick=master, local=local, pixel=pixel, owner=owner, margin=4,
                           taps=tap_addresses(fhd,pixel), rgb8=[floor(v*255+.5) for v in fhd.materials[owner[0]].base_rgb]))
    rows = {
        "analytic": [probe(analytic,p,t) for t in ticks for p in points],
        "finite-far": [probe(finite,p,41739) for p in points],
        "analytic-linked": linked,
        "clocks": clocks,
        "near_unclipped": expected(analytic,points[4],41739,near_override=.001),
        "without_center_compensation": [expected(analytic,p,41739,compensate=False) for p in points[:2]],
    }
    # JSON-normalized fixed values are compared across runner platforms using
    # the exact discrete ownership before assessing captured color.
    return json.loads(json.dumps(rows, allow_nan=False))
