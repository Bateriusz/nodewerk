"""Portable cached affine transforms for ordinary whole-film NFS1 scene tables.

Use the actual binary32 TRS controls written to the object record. A general
matrix elimination can manufacture a nonzero inverse coefficient by cancelling
terms even when this transform makes the coefficient structurally zero. Compute
the TRS inverse algebraically, with a fixed arithmetic context and no host
trigonometry. No epsilon snapping: a genuinely tiny authored angle still moves.
"""
from decimal import Context, Decimal, ROUND_HALF_EVEN, localcontext
from functools import lru_cache

from film_wire_numeric import fp32, usable_scale


# 90 decimal digits cover exact reduction of finite binary32 angles (up to 39
# integer digits) and give a substantial margin before the final wire rounding.
_CONTEXT = Context(prec=90, rounding=ROUND_HALF_EVEN)
_PI = Decimal("3.141592653589793238462643383279502884197169399375105820974944592307816406286208998628034825342117")
_ZERO, _ONE = Decimal(0), Decimal(1)
_BOTTOM = (_ZERO, _ZERO, _ZERO, _ONE)


@lru_cache(maxsize=4096)
def _sincos_degrees(degrees):
    # All callers hold _CONTEXT. Reduce entirely in degrees first, so exact
    # axis-aligned turns stay exact and math.radians/libm do not enter the wire.
    angle = degrees % 360
    if angle < 0:
        angle += 360
    quadrant = int((angle + 45) // 90)
    residual = angle - 90 * quadrant
    if residual == 0:
        sin, cos = _ZERO, _ONE
    else:
        x = residual * _PI / 180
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
    scale = tuple(map(fp32, scale))
    if not all(map(usable_scale, scale)):
        raise ValueError("portable static TRS scale is singular or outside the supported affine range")
    with localcontext(_CONTEXT):
        x, y, z = (Decimal.from_float(fp32(v)) for v in rotation)
        (sx, cx), (sy, cy), (sz, cz) = map(_sincos_degrees, (x, y, z))
        r = ((cy*cz, cz*sx*sy-cx*sz, cx*cz*sy+sx*sz),
             (cy*sz, cx*cz+sx*sy*sz, -cz*sx+cx*sy*sz),
             (-sy, cy*sx, cx*cy))
        # R is orthogonal. Transpose it, scale each row, and invert T.
        scale = tuple(map(Decimal.from_float, scale))
        p = tuple(Decimal.from_float(fp32(v)) for v in position)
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


def wire_values(matrix):
    # Packing owns the binary32 representation. Discard Decimal's sign on an
    # exact zero only; nonzero values are not compared to any tolerance.
    return (float(value) if value != 0 else 0.0 for row in matrix for value in row)
