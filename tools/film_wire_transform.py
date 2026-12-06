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
    linear = _inverse3(((a,b,c),(d,e,f),(g,h,i)))
    if linear is None:
        raise ValueError("portable cached affine block is singular on the binary32 wire")
    return tuple((*row, -sum(a*b for a,b in zip(row,(x,y,z)))) for row in linear)


def _inverse3(matrix):
    (a,b,c), (d,e,f), (g,h,i) = matrix
    adj = ((e*i-f*h, c*h-b*i, b*f-c*e),
           (f*g-d*i, a*i-c*g, c*d-a*f),
           (d*h-e*g, b*g-a*h, a*e-b*d))
    det = a*adj[0][0] + b*adj[1][0] + c*adj[2][0]
    return tuple(tuple(v/det for v in row) for row in adj) if det else None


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


def _upper(value):
    return math.nextafter(value,math.inf) if value else 0.


def _sum(terms):
    # All callers combine nonnegative bounds. Round each operation up without
    # poisoning structural zero cells or depending on host libm reductions.
    total=0.
    for term in terms:
        if term:
            total=_upper(total+term)
    return total


def _product(a,b):
    return math.nextafter(a*b,math.inf) if a and b else 0.


def _abs_matrix(m):
    return tuple(tuple(math.nextafter(float(abs(v)),math.inf) if v else 0. for v in r[:3]) for r in m[:3])


def _maximum(intervals):
    return tuple(max(abs(a),abs(b)) for a,b in intervals)


def _matrix_product(a,b):
    return tuple(tuple(_sum(_product(x,y) for x,y in zip(r,c)) for c in zip(*b)) for r in a)


def _matrix_sum(a,b):
    return tuple(tuple(_sum((x,y)) for x,y in zip(r,q)) for r,q in zip(a,b))


def _matvec(a,b):
    return tuple(_sum(_product(x,y) for x,y in zip(r,b)) for r in a)


def _roundoff(magnitude):
    # At most four terms with fused or separate multiply/add, including
    # intermediate result FTZ. A structural zero remains an exact zero.
    return _sum((_product(_GAMMA,magnitude),16*min(magnitude,_FTZ)))


def _flushed(row):
    return tuple(min(_FTZ,v) for v in row)


def _dot_errors(a,b,wide):
    under_a=tuple(_flushed(r) for r in a)
    under_b=tuple(_flushed(r) for r in b)
    dot=tuple(tuple(_roundoff(v) for v in r) for r in wide)
    return _matrix_sum(dot,_matrix_sum(_matrix_product(under_a,b),_matrix_product(a,under_b)))


def _positive_resolvent(h):
    # A nonnegative inverse of I-H certifies a positive, finite bound for
    # d <= H d + rhs. Use exact arithmetic on the outward binary64 endpoints.
    if any(not math.isfinite(v) for r in h for v in r):
        return None
    matrix=tuple(tuple(Fraction(i==j)-Fraction(v) for j,v in enumerate(r)) for i,r in enumerate(h))
    result=_inverse3(matrix)
    if result is not None and all(v>=0 for r in result for v in r):
        return _abs_matrix(result)
    return None


def _widen(bounds,margin):
    return (tuple(math.nextafter(v-d,-math.inf) if d else v for v,d in zip(bounds[0],margin)),
            tuple(math.nextafter(v+d,math.inf) if d else v for v,d in zip(bounds[1],margin)))


@lru_cache(maxsize=4096)
def _rotation_model(rotation):
    # Inverse shader uses -Z, -Y, -X in that order. Propagate structural
    # support per row: rotating in the XY plane cannot contaminate the Z row.
    # An orthogonal transform's coefficients have abs <= 1 over any interval.
    # DXIL sincos permits 0.0008 absolute error in [-100*pi,+100*pi]; binary32
    # radians and subsequent GPU matrix arithmetic add the allowances below.
    support=[[i==j for j in range(3)] for i in range(3)]
    affected=[[False]*3 for _ in range(3)]
    error=0.
    angles=_maximum(rotation)
    for axis in (2,1,0):
        if not angles[axis]:
            continue
        phase=abs(fp32(angles[axis]*fp32(math.pi/180)))
        if phase>100*math.pi:
            raise ValueError("portable animated rotation outside guaranteed DXIL sincos domain")
        delta=_sum((.0008,_product(4*_U,phase)))
        step=_sum((_product(1.4142135623730952,delta),16*_U))
        error=_sum((error,step,_product(error,step),16*_FTZ))
        i,j=(axis+1)%3,(axis+2)%3
        both=[a or b for a,b in zip(support[i],support[j])]
        support[i]=support[j]=both
        affected[i]=affected[j]=both
    fixed=all(a==b for a,b in rotation)
    with localcontext(_CONTEXT):
        forward=_rotation(a for a,_ in rotation) if fixed else None
    rotation_abs=tuple(zip(*_abs_matrix(forward))) if fixed else tuple(tuple(map(float,r)) for r in support)
    phase_error=tuple(tuple(error if used else 0. for used in r) for r in affected)
    return forward,rotation_abs,phase_error


def _radius(values):
    with localcontext(_CONTEXT):
        x=sum(Decimal.from_float(v)**2 for v in values).sqrt()
        return _upper(float(x))


def _nominal_rotation(scaled,forward,rotation_abs):
    if forward is not None:
        with localcontext(_CONTEXT):
            return tuple(tuple(_outward_float(Fraction(sum(
                (max if upper else min)(r[j]*Decimal.from_float(scaled[j][0]),
                                       r[j]*Decimal.from_float(scaled[j][1])) for j in range(3))),
                upper=upper) for r in forward) for upper in (False,True))
    # A varying rotation can redistribute norm only among its reachable
    # axes. A structurally untouched axis retains its signed interval.
    magnitudes=_maximum(scaled)
    result=[]
    for i,r in enumerate(zip(*rotation_abs)):
        cols=[j for j,v in enumerate(r) if v]
        if cols==[i]:
            result.append(scaled[i])
        else:
            radius=_radius(magnitudes[j] for j in cols)
            result.append((-radius,radius))
    return tuple(zip(*result))


def _dynamic_envelope(bounds,pos,rotation,scale):
    if any(a<=0<=b for a,b in scale):
        raise ValueError("portable animated scale cannot guarantee an invertible wire interval")
    scales=_maximum(scale)
    small=tuple(min(abs(a),abs(b)) for a,b in scale)
    # Q = diag(scale) * A, with A the shader inverse's actual linear part.
    # Comparing Q to R^T before undoing row scale avoids mistaking ordinary
    # anisotropy for an unstable rotation.
    forward,nominal,spin=_rotation_model(rotation)
    error=tuple(tuple(_sum((e,_product(4*_U,_sum((v,e))),
                            _product(sc,min(_FTZ,_upper(_sum((v,e))/mn)))))
                      for v,e in zip(r,q)) for r,q,sc,mn in zip(nominal,spin,scales,small))
    local_abs=tuple(tuple(_upper(_sum((v,e))/mn) for v,e in zip(r,q))
                    for r,q,mn in zip(nominal,error,small))
    r_abs=tuple(zip(*nominal))
    concern=_matrix_product(r_abs,error)
    stabilizer=_positive_resolvent(concern)
    if stabilizer is None:  # Existing shader rotation error is bounded well below one.
        raise ValueError("portable local shader rotation enclosure is not invertible")
    inverse_rotation=_matrix_product(stabilizer,r_abs)
    inverse_abs=tuple(tuple(_product(v,s) for v,s in zip(r,scales)) for r in inverse_rotation)
    # Offset = -A*p + delta. Use the same A, even with arbitrary permitted
    # sincos error, on both sides: p is not shifted by uncertainty in rotation.
    position=_maximum(pos)
    offset=_matvec(local_abs,position)
    offset_round=tuple(_sum((_roundoff(v),a,b)) for v,a,b in
                       zip(offset,_matvec(tuple(_flushed(r) for r in local_abs),position),
                           _matvec(local_abs,_flushed(position))))
    offset_upper=tuple(_sum((x,d)) for x,d in zip(offset,offset_round))
    scaled=[]
    for j in range(3):
        products=[Fraction(v)*Fraction(s) for v in (bounds[0][j],bounds[1][j]) for s in scale[j]]
        scaled.append((_outward_float(min(products),upper=False),_outward_float(max(products),upper=True)))
    rotated=_nominal_rotation(scaled,forward,nominal)
    rotation_margin=_matvec(stabilizer,_matvec(concern,_maximum(zip(*rotated))))
    local_margin=tuple(_sum((x,d)) for x,d in zip(rotation_margin,_matvec(inverse_abs,offset_round)))
    translated=tuple(tuple(_outward_float(Fraction(v)+Fraction(pos[i][int(high)]),upper=high)
                           for i,v in enumerate(row)) for high,row in zip((False,True),rotated))
    return _widen(translated,local_margin),(local_abs,offset_upper,inverse_abs)


def _static_model(inverse):
    return _abs_matrix(inverse), _maximum(tuple((r[3],r[3]) for r in inverse[:3])), _abs_matrix(_exact_forward(inverse))


def _compose_error(models,bounds):
    if len(models)==1:
        return bounds
    linear,shift,backward=models[0]
    error=((0.,)*3,)*3
    shift_error=(0.,)*3
    for local,offset,undo in models[1:]:
        previous=_matrix_sum(linear,error)
        wide=_matrix_product(previous,local)
        offset_dot=_matvec(previous,offset)
        rounded_off=_matvec(tuple(_flushed(r) for r in previous),offset)
        rounded_in=_matvec(previous,_flushed(offset))
        shift_error=tuple(_sum((delta,a,_roundoff(_sum((old,delta,value))),
                                b,c,min(_FTZ,_sum((old,delta)))))
                          for old,delta,value,a,b,c in zip(shift,shift_error,offset_dot,
                          _matvec(error,offset),rounded_off,rounded_in))
        shift=tuple(_sum((prior,value)) for prior,value in zip(shift,_matvec(linear,offset)))
        error=_matrix_sum(_matrix_product(error,local),_dot_errors(previous,local,wide))
        linear=_matrix_product(linear,local)
        backward=_matrix_product(undo,backward)
    # x = x_nominal - A_nominal^-1 * (dA*x + db). Bound the residual
    # componentwise; a false assumption of uniform conditioning here can make
    # every anisotropic field overlap all other fields in the BVH.
    magnitude=_maximum(zip(*bounds))
    residual=tuple(_sum((a,b)) for a,b in zip(_matvec(error,magnitude),shift_error))
    coupling=_matrix_product(backward,error)
    stable=_positive_resolvent(coupling)
    if stable is not None:
        return _widen(bounds,_matvec(stable,_matvec(backward,residual)))
    # If independent time intervals lose too much correlation, the existing
    # affine safety gate bounds the inverse of the actual rounded product.
    # Its disconnected structural blocks remain disconnected in the shader.
    groups=[{i} for i in range(3)]
    for i,r in enumerate(coupling):
        for j,v in enumerate(r):
            if v:
                merged=groups[i]|groups[j]
                for k in merged:
                    groups[k]=merged
    rhs=_matvec(backward,residual)
    margin=[0.]*3
    for group in {tuple(sorted(g)) for g in groups}:
        restricted=tuple(tuple(v if i in group and j in group else 0. for j,v in enumerate(r))
                         for i,r in enumerate(coupling))
        stable=_positive_resolvent(restricted)
        if stable is not None:
            for i in group:
                margin[i]=_sum(_product(stable[i][k],rhs[k]) for k in group)
        else:
            local_cols=(j for j in range(3) if any(backward[i][j] for i in group))
            safe=_product(MAX_LINEAR_NORM,_sum(residual[j] for j in local_cols))
            for i in group:
                margin[i]=safe
    return _widen(bounds,margin)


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
            unit_ok=all(a==b==0. for a,b in rotation) and all(a==b and abs(a)==1. for a,b in scale)
            if unit_ok:
                sign=tuple(a for a,_ in scale)
                units.append((sign,tuple((a,b) if s<0 else (-b,-a) for s,(a,b) in zip(sign,pos))))
            else:
                units.append(None)
            bounds,model=_dynamic_envelope(bounds,pos,rotation,scale)
            models.append(model)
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
