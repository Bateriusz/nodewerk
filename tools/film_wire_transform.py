"""Portable cached affine transforms for ordinary whole-film NFS1 scene tables.

The runtime reads one packed inverse per static chunk, not its individual
authored TRS lanes. Preserve the authoritative source controls through
rotation and composition; narrow only the composed matrix. The broad phase
derives its bounds from that same packed matrix. No epsilon snapping: a
genuinely tiny authored angle still moves.
"""
from decimal import Context, Decimal, ROUND_HALF_EVEN, localcontext
from fractions import Fraction
from functools import lru_cache
import math

from film_wire_numeric import (
    FLOAT32_NORMAL_MIN, MAX_LINEAR_NORM, fp32, shader_alpha_bounds,
    shader_lerp_values, usable_scale,
)


# Keep a substantial margin before the final binary32 rounding. Degree
# reduction itself uses the exact integer ratio, including huge finite turns.
_CONTEXT = Context(prec=90, rounding=ROUND_HALF_EVEN)
_PI = Decimal("3.141592653589793238462643383279502884197169399375105820974944592307816406286208998628034825342117")
_ZERO, _ONE = Decimal(0), Decimal(1)
_BOTTOM = (_ZERO, _ZERO, _ZERO, _ONE)


@lru_cache(maxsize=4096)
def _sincos_degrees(degrees):
    # All callers hold _CONTEXT. Reduce entirely in degrees first, so exact
    # axis-aligned turns stay exact and math.radians/libm do not enter the wire.
    numerator, denominator = degrees.as_integer_ratio()
    numerator %= 360 * denominator
    quadrant = (numerator + 45 * denominator) // (90 * denominator)
    residual = numerator - 90 * quadrant * denominator
    if residual == 0:
        sin, cos = _ZERO, _ONE
    else:
        x = Decimal(residual) * _PI / (180 * denominator)
        squared = -(x * x)
        sin = s = x
        cos = c = _ONE
        # The reduced argument is within [-pi/4,+pi/4]. The omitted terms
        # are below 1e-110; fixed evaluation and rounding are host independent.
        for n in range(1, 37):
            s = (s * squared) / ((2*n) * (2*n+1))
            c = (c * squared) / ((2*n-1) * (2*n))
            sin += s
            cos += c
    return ((sin, cos), (cos, -sin), (-sin, -cos), (-cos, sin))[quadrant % 4]


def _rotation(rotation):
    (sx,cx), (sy,cy), (sz,cz) = map(_sincos_degrees,map(float,rotation))
    return ((cy*cz, cz*sx*sy-cx*sz, cx*cz*sy+sx*sz),
            (cy*sz, cx*cz+sx*sy*sz, -cz*sx+cx*sy*sz),
            (-sy, cy*sx, cx*cy))


def inverse_local(position, rotation, scale):
    """Inverse of T · RzRyRx · S, kept high precision for static contraction."""
    if not all(usable_scale(fp32(v)) for v in scale):
        raise ValueError("portable static TRS scale is singular or outside the supported affine range")
    with localcontext(_CONTEXT):
        r = _rotation(rotation)
        # R is orthogonal. Transpose it, scale each row, and invert T.
        scale = tuple(Decimal.from_float(float(v)) for v in scale)
        p = tuple(Decimal.from_float(float(v)) for v in position)
        linear = tuple(tuple(r[j][i]/scale[i] for j in range(3)) for i in range(3))
        return tuple((*row, -sum(a*b for a, b in zip(row, p))) for row in linear) + (_BOTTOM,)


def compose(a, b):
    """Compose the cached child inverse with the cached parent inverse."""
    with localcontext(_CONTEXT):
        return tuple(
            tuple(sum(a[i][k] * b[k][j] for k in range(3)) for j in range(3))
            + (sum(a[i][k] * b[k][3] for k in range(3)) + a[i][3],)
            for i in range(3)
        ) + (_BOTTOM,)


def _pack_matrix(matrix):
    # Discard Decimal's sign on an exact zero only. The actual binary32
    # numbers are shared by emitted bytes and swept bounds.
    return tuple(tuple(fp32(float(v)) if v != 0 else 0.0 for v in row) for row in matrix)


def cached(scene):
    """The inverse and shader parent jump for each object in an admitted scene."""
    records = getattr(scene, "film_portable_transforms", None)
    if records is not None:
        return records
    chunks = {}
    for obj in scene.objects.values():
        stack, current = [], obj
        while current is not None and current.id not in chunks:
            stack.append(current)
            current = scene.objects.get(current.parent)
        for current in reversed(stack):
            jump = current.parent
            local = inverse_local(*current.local_components(0))
            if not current.tracks and jump is not None and not scene.objects[jump].tracks:
                jump, prior = chunks[jump]
                local = compose(local, prior)
            chunks[current.id] = jump, local
    records = {name:(jump, _pack_matrix(matrix)) for name,(jump,matrix) in chunks.items()}
    scene.film_portable_transforms = records
    return records


@lru_cache(maxsize=4096)
def _exact_forward(inverse):
    # An entire static hierarchy is a single cached affine block at runtime.
    # Invert the *stored* block, rather than approximating the corners of
    # each source transform or silently assuming its rounded R is orthogonal.
    (a,b,c,x), (d,e,f,y), (g,h,i,z) = tuple(tuple(map(Fraction,row)) for row in inverse[:3])
    adj = ((e*i-f*h, c*h-b*i, b*f-c*e),
           (f*g-d*i, a*i-c*g, c*d-a*f),
           (d*h-e*g, b*g-a*h, a*e-b*d))
    det = a*adj[0][0] + b*adj[1][0] + c*adj[2][0]
    if det == 0:
        raise ValueError("portable cached affine block is singular on the binary32 wire")
    linear = tuple(tuple(v/det for v in r) for r in adj)
    return tuple((*row, -sum(a*b for a,b in zip(row,(x,y,z)))) for row in linear)


def _outward_float(value, *, upper):
    candidate = float(value)
    if not math.isfinite(candidate):
        raise ValueError("portable cached affine bound is not finite")
    if (upper and Fraction(candidate) < value) or (not upper and Fraction(candidate) > value):
        candidate = math.nextafter(candidate, math.inf if upper else -math.inf)
    return candidate


def _static_bounds(bounds, inverse):
    low, high = (tuple(map(Fraction, v)) for v in bounds)
    rows = _exact_forward(inverse)
    return tuple(tuple(_outward_float(
        r[3] + sum((high[j] if ((r[j] >= 0) == upper) else low[j])*r[j]
                   for j in range(3)), upper=upper)
        for r in rows) for upper in (False, True))


_U = 2.0**-24
_GAMMA = 16*_U
_FTZ = FLOAT32_NORMAL_MIN


def _f32_interval(value):
    # DXIL permits device-selectable flush-to-zero in arithmetic.
    return (min(0.,value),max(0.,value)) if 0 < abs(value) < _FTZ else (value,value)


@lru_cache(maxsize=4096)
def _track_range(base, keys):
    if not keys:
        return tuple(_f32_interval(fp32(v)) for v in base)
    controls=[(k.tick,tuple(map(fp32,k.value)),k.interpolation) for k in keys]
    out=[_f32_interval(v) for v in controls[0][1]]
    for i, ((first,left,_), (last,right,mode)) in enumerate(zip(controls,controls[1:]),start=1):
        active=last-first
        if mode!="step" and active:
            # Final key is fetched directly at its tick; inner keys can be
            # reached through the preceding segment's rounded lerp.
            end=last-int(i==len(controls)-1)
            weight=shader_alpha_bounds(first,last,end,end,mode=="smoothstep")[1]
        else:
            weight=0.
        for j,(a,b) in enumerate(zip(left,right)):
            values=shader_lerp_values(a,b,(0.,weight)) if weight and a!=b else ()
            out[j]=(min(out[j][0],*_f32_interval(b),*values),
                    max(out[j][1],*_f32_interval(b),*values))
    return tuple(out)


def _track(obj, channel):
    keys=obj.tracks.get("transform."+channel)
    return _track_range(getattr(obj,channel),keys.keys if keys else ())


def _extent(bounds):
    return math.hypot(*(max(abs(a),abs(b)) for a,b in bounds))


def _norm(rows):
    # sqrt(||A||_1 ||A||_infinity) is submultiplicative and bounds the
    # spectral norm, including the entrywise-absolute matrix in dot errors.
    return math.sqrt(max(sum(map(abs,r)) for r in rows)*max(sum(map(abs,c)) for c in zip(*rows)))


def _static_model(inverse):
    upper=_norm(tuple(r[:3] for r in inverse[:3]))
    lower=_norm(tuple(r[:3] for r in _exact_forward(inverse)))
    offset=math.hypot(*(r[3] for r in inverse[:3]))
    # Loaded bit patterns are exact; a device can flush subnormal operands
    # when forming the product or evaluating the ray.
    ftz=_norm(tuple(tuple(abs(v) if abs(v)<_FTZ else 0. for v in r[:3]) for r in inverse[:3]))
    shift=math.hypot(*(abs(r[3]) if abs(r[3])<_FTZ else 0. for r in inverse[:3]))
    return upper,offset,ftz,shift,lower


def _dynamic_model(pos, rotation, scale):
    magnitudes=[(min(abs(a),abs(b)),max(abs(a),abs(b))) for a,b in scale]
    if any(a<=0<=b for a,b in scale):
        raise ValueError("portable animated scale cannot guarantee an invertible wire interval")
    min_scale=min(a for a,_ in magnitudes)
    max_scale=max(b for _,b in magnitudes)
    aligned=all(a==b==0. for a,b in rotation)
    unit=all(a==b and abs(a)==1. for a,b in scale)
    if aligned and unit:
        return 1.,_extent(pos),0.,0.,1.
    # Same scope of the DXIL sincos guarantee as the NFS1 affine validator:
    # three Z/Y/X rotations, 0.0008 absolute intrinsic error within ±100*pi,
    # then rounded reciprocals and divisions. Unit normals have ||R||_2=1.
    turn=1.
    for a,b in rotation:
        angle=max(abs(a),abs(b))
        if angle:
            phase=abs(fp32(angle*fp32(math.pi/180)))
            if phase>100*math.pi:
                raise ValueError("portable animated rotation outside guaranteed DXIL sincos domain")
            turn*=1.+math.sqrt(2.)*(.0008+4*_U*phase)+16*_U
    # Convert spectral bounds to the mixed 1/infinity norm bound used for
    # absolute products. Axis-aligned exact zeros need no sqrt(3) factor.
    factor=1. if aligned else math.sqrt(3.)
    upper=factor/min_scale
    error=upper*(turn-1.+4*_U*turn)+8*_FTZ
    position=_extent(pos)
    offset=upper*position
    shift=error*position+_GAMMA*(upper+error)*position+16*_FTZ
    return upper,offset,error,shift,factor*max_scale


def _nominal_dynamic_bounds(bounds, pos, rotation, scale):
    lo,hi=bounds
    scaled=[[v*s for v in (lo[j],hi[j]) for s in scale[j]] for j in range(3)]
    scaled_lo=tuple(map(min,scaled));scaled_hi=tuple(map(max,scaled))
    if all(a==b for a,b in rotation):
        with localcontext(_CONTEXT):
            matrix=_rotation(a for a,_ in rotation)
            projected=tuple(tuple(
                _outward_float(Fraction(sum(min(r[j]*Decimal.from_float(scaled_lo[j]),
                                                  r[j]*Decimal.from_float(scaled_hi[j]))
                                            if not upper else
                                            max(r[j]*Decimal.from_float(scaled_lo[j]),
                                                r[j]*Decimal.from_float(scaled_hi[j]))
                                            for j in range(3)))+Fraction(pos[i][int(upper)]),
                               upper=upper)
                for i,r in enumerate(matrix)) for upper in (False,True))
        return projected
    radius=math.nextafter(_extent(zip(scaled_lo,scaled_hi)),math.inf)
    return (tuple(math.nextafter(a-radius,-math.inf) for a,_ in pos),
            tuple(math.nextafter(b+radius,math.inf) for _,b in pos))


def _compose_error(models, bounds):
    a,b,da,db,forward = models[0]
    for na,nb,ea,eb,nf in models[1:]:
        wide=(a+da)*(na+ea)
        shifted=(a+da)*(nb+eb)+b+db
        da_new=da*(na+ea)+a*ea+_GAMMA*wide+16*_FTZ
        db_new=db+da*(nb+eb)+a*eb+_GAMMA*shifted+16*_FTZ
        a,b,da,db,forward=a*na,a*nb+b,da_new,db_new,forward*nf
    # For well-conditioned products use a perturbation bound around the
    # nominal inverse. The existing NFS1 affine admission guarantees the
    # fallback cap for valid shader inverses, including exceptional tracks
    # which the cheaper independent-times envelope cannot prove tightly.
    perturbation=forward*da
    inverse_high=(forward/(1-perturbation) if perturbation<.5 else MAX_LINEAR_NORM)
    margin=math.nextafter(inverse_high*(da*_extent(zip(*bounds))+db)*(1+_GAMMA),math.inf)
    if not math.isfinite(margin):
        raise ValueError("portable mixed affine bounds exceed finite shader range")
    return (tuple(math.nextafter(a-margin,-math.inf) for a in bounds[0]),
            tuple(math.nextafter(b+margin,math.inf) for b in bounds[1]))


def _unit_transform(inverse):
    if not all(abs(inverse[i][i])==1. for i in range(3)):
        return None
    if any(inverse[i][j]!=0. for i in range(3) for j in range(3) if i!=j):
        return None
    return tuple(r[i] for i,r in enumerate(inverse[:3])),tuple(_f32_interval(r[3]) for r in inverse[:3])


def _unit_chain_bounds(units, bounds):
    # With a diagonal ±1 kernel the actual shader product has a single
    # rounded signed add per offset lane. Bound that addition after
    # cancellation, not by padding each operand's original magnitude.
    signs,shift=units[0]
    for next_signs,next_shift in units[1:]:
        places=[]
        for i,s in enumerate(signs):
            vals=[q for a in shift[i] for b in next_shift[i]
                  for q in _f32_interval(fp32(a+s*b))]
            places.append((min(vals),max(vals)))
        shift=tuple(places)
        signs=tuple(a*b for a,b in zip(signs,next_signs))
    out=[[] for _ in range(2)]
    for i,s in enumerate(signs):
        values=[s*(Fraction(v)-Fraction(b)) for b in shift[i]
                for v in (bounds[0][i],bounds[1][i])]
        out[0].append(_outward_float(min(values),upper=False))
        out[1].append(_outward_float(max(values),upper=True))
    return tuple(map(tuple,out))


def swept_bounds(scene, obj, bounds):
    """Enclose the shader's packed static chunks and animated wire ancestry."""
    records=cached(scene)
    current=obj
    original=bounds
    models,units=[],[]
    animated=False
    while current is not None:
        if current.tracks:
            animated=True
            pos,rotation,scale=(_track(current,c) for c in ("position","rotation","scale"))
            models.append(_dynamic_model(pos,rotation,scale))
            unit_ok=all(a==b==0. for a,b in rotation) and all(a==b and abs(a)==1. for a,b in scale)
            if unit_ok:
                sign=tuple(a for a,_ in scale)
                units.append((sign,tuple((a,b) if s<0 else (-b,-a) for s,(a,b) in zip(sign,pos))))
            else:
                units.append(None)
            bounds=_nominal_dynamic_bounds(bounds,pos,rotation,scale)
            current=scene.objects.get(current.parent)
        else:
            jump,inverse=records[current.id]
            models.append(_static_model(inverse))
            units.append(_unit_transform(inverse))
            bounds=_static_bounds(bounds,inverse)
            current=scene.objects.get(jump)
    if not animated:
        return bounds
    if all(u is not None for u in units):
        return _unit_chain_bounds(units,original)
    return _compose_error(models,bounds)
