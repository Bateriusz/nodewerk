"""Outward interval certificates for unresolved masked displaced boxes.

A certificate can only prove that an entire unresolved interval contains
no covered mathematical zero. It does not create hits, change the legacy
march tolerance/budget, or decide a ray without a complete interval cover.
"""
from __future__ import annotations

from functools import lru_cache
import itertools
import math
import struct

import film_surface_mask as mask_math

VISIT_LIMIT = 95
STACK_LIMIT = 31
CELL_LIMIT = 248
MIN_NORMAL = 2**-126
UNBOUNDED = (-math.inf, math.inf)


def _out(value, upper):
    f = mask_math._f32(value)
    if not math.isfinite(f):
        return math.inf if upper else -math.inf
    if not f:
        return MIN_NORMAL if upper else -MIN_NORMAL
    bits, = struct.unpack("<I", struct.pack("<f", f))
    v, = struct.unpack("<f", struct.pack("<I", bits + (1 if (f > 0) == upper else -1)))
    # Do not let FTZ flush a bound toward the interior.
    if abs(v) < MIN_NORMAL:
        return MIN_NORMAL if upper else -MIN_NORMAL
    return v


def _box(a,b=None):
    if b is None:
        b = a
    return _out(min(a,b),False), _out(max(a,b),True)


def _add(a,b):
    return _out(a[0]+b[0],False), _out(a[1]+b[1],True)


def _sub(a,b):
    return _out(a[0]-b[1],False), _out(a[1]-b[0],True)


def _mul(a,b):
    products = tuple(x*y for x,y in itertools.product(a,b))
    if any(math.isnan(x) for x in products):
        return UNBOUNDED
    return _out(min(products),False), _out(max(products),True)


def _positive_divide(a,b):
    if b[0] <= 0:
        return UNBOUNDED
    return _mul(a,(_out(1/b[1],False),_out(1/b[0],True)))


def _abs(a):
    return (0. if a[0]<=0<=a[1] else min(map(abs,a)),max(map(abs,a)))


def _sum(values):
    result = (0.,0.)
    for value in values:
        result = _add(result,value)
    return result


def _length(coords):
    q = _sum(_mul(x,x) for x in map(_abs,coords))
    # sqrt is permitted one ULP on GPU. Round out twice.
    return (_out(_out(math.sqrt(max(0.,q[0])),False),False),
            _out(_out(math.sqrt(max(0.,q[1])),True),True))


def _ray_box(origin,ray,start,end):
    parameter = _box(start,end)
    return tuple(_add(_box(o),_mul(_box(d),parameter)) for o,d in zip(origin,ray,strict=True))


def _moving_center(source,tick):
    return tuple(_box(x) for x in mask_math.source_center(source,tick))


def mask_rejects_box(mask, points, tick):
    """Prove every quantized material sample in a world segment is rejected."""
    if mask.mode not in ("linear","repeat"):
        return False
    potential=(0.,0.)
    for source in mask.sources:
        if source.strength == 0:
            continue
        center = _moving_center(source,tick)
        dist = _length(_sub(x,c) for x,c in zip(points,center,strict=True))
        core = _box(source.core)
        attenuation = _positive_divide(core,(max(core[0],dist[0]),max(core[1],dist[1])))
        potential = _add(potential,_mul(_box(source.strength),attenuation))
    a,b = _add(_mul(potential,_box(mask.scale)),_box(mask.bias))
    if not all(map(math.isfinite,(a,b))):
        return False
    lo,hi = (_out(mask.window[0],False),_out(mask.window[1],True))
    if mask.mode=="linear":
        return b<lo or a>hi
    # The wrapped range is a union over all possible integer periods,
    # including intervals on either side of a seam (and binary32 wrapping).
    return math.ceil(_out(a-hi,False))>math.floor(_out(b-lo,True))


def mask_rejects_segment(mask,origin,ray,scale,tick,start,end):
    if not (0<scale<math.inf):
        return False
    t=_positive_divide(_box(start,end),_box(scale))
    return mask_rejects_box(mask,_ray_box(origin,ray,*t),tick)


def _preimage(leaf,points):
    for op,arg in leaf.transforms:
        if op=="translate":
            points=tuple(_sub(v,_box(x)) for v,x in zip(points,arg,strict=True))
        elif op=="scale":
            points=tuple(_positive_divide(v,_box(x)) for v,x in zip(points,arg,strict=True))
        else:
            axis,angle=arg
            if not angle:
                continue
            a,b=((1,2),(2,0),(0,1))[axis]
            s,c=_box(math.sin(angle)),_box(math.cos(angle))
            result=list(points)
            result[a]=_sub(_mul(c,points[a]),_mul(s,points[b]))
            result[b]=_add(_mul(s,points[a]),_mul(c,points[b]))
            points=tuple(result)
    return points


@lru_cache(maxsize=1024)
def _corners(cell,seed):
    from nw13_geometry import _hash_coord
    x,y,z=cell
    return tuple(_hash_coord(x+(i&1),y+((i>>1)&1),z+(i>>2),seed)*2**-32 for i in range(8))


def _noise_interval(points, frequency, seed, allowance):
    q=tuple(_mul(_box(frequency),p) for p in points)
    if any(not all(math.isfinite(v) and abs(v)<2**22 for v in p) for p in q):
        return UNBOUNDED
    cells=tuple(tuple(map(math.floor,p)) for p in q)
    count=math.prod(b-a+1 for a,b in cells)
    if any(b-a>1 for a,b in cells) or count>allowance[0]:
        return (-1.-2**-14,1.+2**-14)
    allowance[0]-=count
    from nw13_geometry import _fade, _lerp
    # A segment around a cell face includes BOTH neighboring cells. As the
    # quintic is monotone on [0,1] and the interpolation is multi-affine,
    # extrema occur at box corners after clipping to the current cell.
    # Include 2^-14 absolute error for binary32 subtraction, 7 polynomial
    # arithmetic operations, 7 lerps and corner conversions (magnitudes <16).
    low,high=1.,0.
    for cell in itertools.product(*(range(a,b+1) for a,b in cells)):
        ranges=tuple((_fade(max(0.,a-c)),_fade(min(1.,b-c))) for (a,b),c in zip(q,cell,strict=True))
        v=_corners(cell,seed)
        for x,y,z in itertools.product(*ranges):
            a,b,c,d=(_lerp(v[i],v[i+1],x) for i in range(0,8,2))
            value=_lerp(_lerp(a,b,y),_lerp(c,d,y),z)
            low,high=min(value,low),max(value,high)
    return _box(2*low-1-2**-14,2*high-1+2**-14)


def displaced_box_outside(env, origin, ray, start, end, radius, allowance):
    if not eligible(env):
        return False
    points=_preimage(env.leaf, _ray_box(origin,ray,start,end))
    deltas=tuple(_sub(_abs(p),_box(h)) for p,h in zip(points,env.leaf.dimensions,strict=True))
    outside=_length(tuple(max(0.,x) for x in pair) for pair in deltas)
    inside=min(0.,max(x[0] for x in deltas)),min(0.,max(x[1] for x in deltas))
    sdf=_add(outside,inside)
    field=_add(sdf,_mul(_box(env.amplitude),_noise_interval(points,env.frequency,env.seed,allowance)))
    limit=_out(radius,True) if radius else 0.
    return field[0]>limit or field[1]<-limit


def proves_interval_disjoint(env, geometry_origin, geometry_ray, start, end, radius, reject_material):
    """Bounded depth-first complete cover, never a handful of point samples."""
    if not (eligible(env) and all(map(math.isfinite,(start,end))) and start<=end):
        return False
    pending=[(start,end)]
    allowance=[CELL_LIMIT]
    for _ in range(VISIT_LIMIT):
        if not pending:
            return True
        a,b=pending.pop()
        if reject_material(a,b) or displaced_box_outside(env,geometry_origin,geometry_ray,a,b,radius,allowance):
            continue
        m=a+(b-a)*.5
        if not a<m<b or len(pending)+2>STACK_LIMIT:
            return False
        pending.extend(((m,b),(a,m)))
    return not pending


def proves_no_covered_contour(env, geometry_origin, geometry_ray, start, end, reject_material):
    """Only for a previously unresolved ray: prove there is no real surface."""
    return proves_interval_disjoint(env,geometry_origin,geometry_ray,start,end,0.,reject_material)


def eligible(env):
    return env.leaf.shape=="displace" and env.amplitude>0 and not any(op=="scale" for op,_ in env.leaf.transforms)


def emit(scene,fields,literal):
    """Generate data-driven bounds for the same admitted fields and sources."""
    masks=[(index,material.surface_mask) for index,material in enumerate(scene.materials.values())
           if material.surface_mask and material.surface_mask.mode in ("linear","repeat")]
    rows=["bool proofMaskRejects(uint material,uint tick,float2 px,float2 py,float2 pz){switch(material){"]
    for index,mask in masks:
        rows.append(f"case {index}u:{{float2 accum=float2(0.0,0.0);")
        for i,source in enumerate(mask.sources):
            if not source.strength:
                continue
            if source.motion:
                expression=mask_math.motion_expression(source,"tick",literal)
                rows.append(f"precise float3 center{i}={expression};")
                center=[f"proofPoint(center{i}.{axis})" for axis in "xyz"]
            else:
                center=[f"proofPoint({literal(c)})" for c in source.center]
            rows.append(f"accum=proofAdd(accum,proofPotential(px,py,pz,{','.join(center)},"
                        f"{literal(source.core)},{literal(source.strength)}));")
        rows.append(f"float2 range=proofAdd(proofMul(accum,proofPoint({literal(mask.scale)})),"
                    f"proofPoint({literal(mask.bias)}));")
        lo,hi=map(literal,mask.window)
        rows.append("if(!all(isfinite(range)))return false;")
        rows.append(f"float2 window=proofRange({lo},{hi});")
        if mask.mode=="linear":
            rows.append("return range.y<window.x || range.x>window.y;}")
        else:
            rows.append("precise float lo=range.x-window.y,hi=range.y-window.x;"
                        "return ceil(proofOut(lo,false))>floor(proofOut(hi,true));}")
    rows.append("default:return false;}}")
    rows.append("bool proofFieldOutsideContour(uint field,float2 px,float2 py,float2 pz,inout uint allowance){switch(field){")
    for key,env in sorted(scene.film_mask_envelopes.items()):
        if not eligible(env):
            continue
        rows.append(f"case {fields[key]}u:{{")
        for i,(op,arg) in enumerate(env.leaf.transforms):
            if op=="translate":
                rows.extend(f"p{axis}=proofSub(p{axis},proofPoint({literal(x)}));" for axis,x in zip("xyz",arg))
            else:
                axis,angle=arg
                if not angle:
                    continue
                a,b=("yz","zx","xy")[axis]
                rows.append(f"float2 s{i}=proofPoint({literal(math.sin(angle))}),c{i}=proofPoint({literal(math.cos(angle))});")
                rows.append(f"float2 mixA{i}=proofSub(proofMul(c{i},p{a}),proofMul(s{i},p{b})),"
                            f"mixB{i}=proofAdd(proofMul(s{i},p{a}),proofMul(c{i},p{b}));p{a}=mixA{i};p{b}=mixB{i};")
        rows.append(f"float2 bounds=proofDisplaced(px,py,pz,{literal(env.leaf.dimensions)},"
                    f"{literal(env.amplitude)},{literal(env.frequency)},{env.seed}u,allowance);"
                    "return bounds.x>0.0 || bounds.y<0.0;}")
    rows.append("default:return false;}}")
    rows.append("bool proofCanCertify(uint field,uint material){switch(field){")
    for key,env in sorted(scene.film_mask_envelopes.items()):
        if eligible(env):
            rows.append(f"case {fields[key]}u:")
    if any(map(eligible,scene.film_mask_envelopes.values())):
        rows.append("switch(material){")
        rows.extend(f"case {index}u:" for index,_ in masks)
        if masks:
            rows.append("return true;")
        rows.append("default:return false;}")
    rows.append("default:return false;}}")
    rows.append(f"""
[noinline] bool proofMaskedNoContour(uint field,uint material,uint tick,float wx,float wy,float wz,float vx,float vy,float vz,
                                float ox,float oy,float oz,float dx,float dy,float dz,float scale,float begin,float end) {{
    if(!proofCanCertify(field,material) || !isfinite(begin) || !isfinite(end) || !(end>=begin))return false;
    float lows[{STACK_LIMIT}],highs[{STACK_LIMIT}];
    lows[0]=begin;highs[0]=end;uint n=1,allowance={CELL_LIMIT}u;
    [loop] for(uint i=0;i<{VISIT_LIMIT}u && n>0u;++i){{
        --n;float a=lows[n],b=highs[n];float2 local=proofRange(a,b);
        float2 t=proofPositiveDivide(local,proofPoint(scale));
        if(proofMaskRejects(material,tick,proofRayAxis(wx,vx,t),proofRayAxis(wy,vy,t),proofRayAxis(wz,vz,t))
           || proofFieldOutsideContour(field,proofRayAxis(ox,dx,local),proofRayAxis(oy,dy,local),proofRayAxis(oz,dz,local),allowance))continue;
        precise float mid=a+(b-a)*.5;
        if(!(mid>a && mid<b) || n+1u>={STACK_LIMIT}u)return false;
        lows[n]=mid;highs[n]=b;lows[n+1u]=a;highs[n+1u]=mid;n+=2u;
    }}
    return n==0u;
}}""")
    return "\n".join(rows)
