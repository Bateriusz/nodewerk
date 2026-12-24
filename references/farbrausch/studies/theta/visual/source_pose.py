"""Map authored direct Theta camera splines to ordinary 48 kHz look-at tracks."""
from functools import lru_cache
import math
from pathlib import Path
import struct
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[5] / 'tools'))
import nw06_retained_scalar_curve as curve

# The compact cubic reader is a stock author-time helper; no retained renderer is selected.
SPANS = ((255424,255900,'campos9c',3), (254964,255424,'camrot9c',2))
POSITION_LIMIT = 1/1024  # 1/64 of a one-source-unit city detail, after the 1/16 conversion
ANGLE_LIMIT = math.radians(.022)  # less than 1/4 FHD pixel at center at the selected focal scale


def load(raw, spans=SPANS, *, source_limit=128):
    controls = []
    for start, end, name, tag in spans:
        kind, dims, interp, zero, n = struct.unpack_from('<5I',raw,start)
        if (kind,dims,interp,zero,raw[start+20:start+20+n]) != (tag,3,0,0,name.encode()):
            raise ValueError('unexpected direct-view cubic spline')
        at = start+20+((n+3)&~3)
        for axis in 'xyz':
            count, zero = struct.unpack_from('<2I',raw,at)
            if zero or not 2 <= count <= 32:
                raise ValueError('unexpected source spline key count')
            at += 8
            keys = [list(pair) for pair in struct.iter_unpack('<2f',raw[at:at+count*8])]
            controls.append(curve.read(keys,-source_limit,source_limit,name+'.'+axis))
            at += count*8
        if at != end:
            raise ValueError('unexpected source spline extent')
    if any(v != 0 for t,v in controls[5].keys) or max(abs(v) for v in controls[3].bounds) >= .25:
        raise ValueError('world up cannot express this source roll/pitch')
    return controls


def phase(tick, start, window=(320,32)):
    first, beats = window
    beat_q = (start+tick)*5888//1875
    return max(0., min(1., (beat_q-first*65536)/(beats*65536)))


def exact(controls, t):
    # z rotation is identically zero; pitch's entire cubic hull stays within ±1/4 turn.
    x,y,z,pitch,yaw = (curve.evaluate(c,t) for c in controls[:5])
    a,b = math.tau*pitch,math.tau*yaw
    return ((-x/16,y/16,z/16), (-math.cos(a)*math.sin(b),-math.sin(a),math.cos(a)*math.cos(b)))


def landmarks(controls, start, end, window=(320,32)):
    """Keep every source knot and each interior stationary point of its cubic."""
    first, beats = window
    phases = {p for c in controls for p,_ in c.keys}
    for c in controls:
        for ((p,_),(q,_)),(a,b,d,_) in zip(zip(c.keys,c.keys[1:]), c.coefficients, strict=True):
            delta = b*b-3*a*d
            roots = () if delta < 0 else ((-b+math.sqrt(delta))/(3*a),(-b-math.sqrt(delta))/(3*a)) if a else (-d/(2*b),) if b else ()
            phases.update(p+(q-p)*u for u in roots if 0 < u < 1)
    return {max(0,min(end,((math.ceil(p*beats*65536)+first*65536)*1875+5887)//5888-start)) for p in phases}


def mix(a,b,f):
    return tuple(x+(y-x)*f for x,y in zip(a,b,strict=True))


def angle(a,b):
    na,nb = math.hypot(*a),math.hypot(*b)
    chord = math.sqrt(sum((x/na-y/nb)**2 for x,y in zip(a,b,strict=True)))
    return 2*math.asin(min(1.,chord/2))


def tracks(controls, times, start, end, lift, *, window=(320,32), angle_limit=ANGLE_LIMIT):
    times |= landmarks(controls,start,end,window)
    @lru_cache(None)
    def at(t):
        pos, direction = exact(controls,phase(t,start,window))
        eye = (pos[0],pos[1]+lift(t),pos[2])
        return eye, direction
    def refine(a,b):
        if b-a < 3:
            return
        x,dx = at(a); y,dy = at(b)
        for m in {a+(b-a)*i//4 for i in (1,2,3)} - {a,b}:
            pos,direction = at(m)
            u = (m-a)/(b-a)
            if (math.dist(mix(x,y,u),pos) > POSITION_LIMIT*.8
                    or angle(mix(dx,dy,u),direction) > angle_limit*.8):
                k = (a+b)//2
                times.add(k); refine(a,k); refine(k,b)
                return
    initial = sorted(times)
    for a,b in zip(initial,initial[1:]):
        refine(a,b)
    eye, target = [], []
    for t in sorted(times):
        p,d = at(t)
        for rows, value in ((eye,p),(target,tuple(x+y for x,y in zip(p,d,strict=True)))):
            rows.append(dict(tick=t,value=[round(n,9) for n in value],interpolation='linear'))
    return dict(keys=eye), dict(keys=target)
