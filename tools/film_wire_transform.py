"""Portable cached affine transforms for ordinary whole-film NFS1 scene tables.

The runtime reads one packed inverse per static chunk, not its individual
authored TRS lanes. Preserve the authoritative source controls through
rotation and composition; narrow only the composed matrix. The broad phase derives its bounds from
that same packed matrix. The world cache is limited to world-static frames
outside animated chains. The scene writer also uses inverse_local for an
untracked child's local block immediately beneath an animated parent.
"""
from decimal import Context, Decimal, ROUND_HALF_EVEN, localcontext
from fractions import Fraction
from functools import lru_cache
import math
import struct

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


def _isolated_static(objects):
    # A track anywhere up the logical parent chain makes the frame dynamic.
    # Also retain the legacy cache of any static parent an animated frame
    # could read. Mark all such ancestors, even if a cached jump skips some.
    legacy_ancestors=set()
    world_static={}
    for obj in objects.values():
        if not obj.tracks:
            continue
        world_static[obj.id]=False
        parent=obj.parent
        while parent is not None and parent not in legacy_ancestors:
            legacy_ancestors.add(parent)
            parent=objects[parent].parent
    for obj in objects.values():
        stack=[]
        cur=obj
        while cur is not None and cur.id not in world_static:
            stack.append(cur.id)
            cur=objects.get(cur.parent)
        static=cur is None or world_static[cur.id]
        for name in stack:
            world_static[name]=static
    return (name for name in objects if world_static[name] and name not in legacy_ancestors)


def cached(scene):
    """Portable world inverses, never a shader input of an animated frame."""
    records=getattr(scene,"film_portable_transforms",None)
    if records is not None:
        return records
    precise={}
    records={}
    for name in _isolated_static(scene.objects):
        stack=[]
        cur=scene.objects[name]
        while cur is not None and cur.id not in precise:
            stack.append(cur)
            cur=scene.objects.get(cur.parent)
        for obj in reversed(stack):
            matrix=inverse_local(*obj.local_components(0))
            if obj.parent is not None:
                # Author-to-world contraction may read source controls of a
                # shared ancestor; it never consumes or alters its legacy row.
                matrix=compose(matrix,precise[obj.parent])
            precise[obj.id]=matrix
        records[name]=_pack_matrix(precise[name])
    scene.film_portable_transforms=records
    return records


def portable_live_segments(scene):
    """Prepare authoring-only (tracked jump, packed inverse) for static rows.

    This is distinct from the isolated-world membership used by the existing
    material and bounds paths. The caller must only integrate these records
    with bounds certified against their actual packed values.
    """
    objects=scene.objects
    world=cached(scene)
    precise={}
    jumps={}
    for source in objects.values():
        chain=[]
        obj=source
        while obj is not None and not obj.tracks and obj.id not in precise:
            chain.append(obj)
            obj=objects[obj.parent] if obj.parent is not None else None
        for obj in reversed(chain):
            parent=objects[obj.parent] if obj.parent is not None else None
            try:
                local=inverse_local(*obj.local_components(0))
                jump=obj.parent
                if parent is not None and not parent.tracks:
                    local=compose(local,precise[parent.id])
                    jump=jumps[parent.id]
            except (ArithmeticError, ValueError) as error:
                raise ValueError(f"film object {obj.id}: cannot contract portable static segment ({error})") from error
            precise[obj.id]=local
            jumps[obj.id]=jump

    def wire_bytes(rows):
        return struct.pack("<16f",*(value for row in rows for value in row))
    records={}
    for identifier,matrix in precise.items():
        try:
            packed=_pack_matrix(matrix)
            if not all(math.isfinite(value) for row in packed for value in row):
                raise ValueError("nonfinite stored inverse")
        except (ArithmeticError, ValueError) as error:
            raise ValueError(f"film object {identifier}: cannot pack portable static segment ({error})") from error
        if identifier in world and (jumps[identifier] is not None or
                                    wire_bytes(packed)!=wire_bytes(world[identifier])):
            raise ValueError(f"film object {identifier}: isolated and live portable transforms disagree")
        records[identifier]=jumps[identifier],packed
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


def static_bounds(bounds, inverse):
    low, high = (tuple(map(Fraction, v)) for v in bounds)
    rows = _exact_forward(inverse)
    return tuple(tuple(_outward_float(
        r[3] + sum((high[j] if ((r[j] >= 0) == upper) else low[j])*r[j]
                   for j in range(3)), upper=upper)
        for r in rows) for upper in (False, True))
