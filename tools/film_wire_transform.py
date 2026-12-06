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

from film_wire_numeric import fp32, usable_scale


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


def inverse_local(position, rotation, scale):
    """Inverse of T · RzRyRx · S, kept high precision for static contraction."""
    if not all(usable_scale(fp32(v)) for v in scale):
        raise ValueError("portable static TRS scale is singular or outside the supported affine range")
    with localcontext(_CONTEXT):
        (sx, cx), (sy, cy), (sz, cz) = map(_sincos_degrees, map(float, rotation))
        r = ((cy*cz, cz*sx*sy-cx*sz, cx*cz*sy+sx*sz),
             (cy*sz, cx*cz+sx*sy*sz, -cz*sx+cx*sy*sz),
             (-sy, cy*sx, cx*cy))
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


def swept_bounds(scene, obj, bounds):
    """Enclose the rendered static chunks; retain the existing dynamic envelope."""
    import nw13_scene
    records = cached(scene)
    current = obj
    while current is not None:
        if current.tracks:
            bounds = nw13_scene._transform_bounds(bounds, current)
            current = scene.objects.get(current.parent)
        else:
            jump, inverse = records[current.id]
            bounds = _static_bounds(bounds, inverse)
            current = scene.objects.get(jump)
    return bounds
