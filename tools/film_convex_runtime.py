"""Selected convex-field arithmetic on the ordinary local-ray boundary.

Plane words and the finite query domain are certified at film admission. This
module evaluates the selected policy, not its certificate and not an additional
field-march fallback. The return value is local distance; the caller owns the
single world conversion and exclusive-end comparison.
"""
from __future__ import annotations

import math
import struct


NORMAL_MIN = 2.0**-126
RECIPROCAL_SAFE_MAX = 2.0**120
_FLOAT = struct.Struct("<f")
_WORD = struct.Struct("<I")
_DOUBLE = struct.Struct("<d")
_DOUBLE_WORD = struct.Struct("<Q")


def f32(value):
    """Nominal binary32 RNE followed by signed output FTZ.

    In particular, the exact midpoint immediately below NORMAL_MIN rounds to
    that even normal word before the output flush decision. Calling this for
    an operand also supplies the required input flush.
    """
    value = float(value)
    if abs(value) < NORMAL_MIN:
        # A native float32 cast can flush *before* rounding when the host
        # enables FTZ. Only the exact midpoint immediately below minimum
        # normal, or a larger magnitude, survives our RNE-then-FTZ policy.
        # Compare binary64 integer words, never materializing a float32
        # subnormal that a host DAZ conversion could then consume as zero.
        raw = _DOUBLE_WORD.unpack(_DOUBLE.pack(value))[0]
        sign = (raw >> 32) & 0x80000000
        magnitude = raw & 0x7fffffffffffffff
        bits = 0x00800000 if magnitude >= 0x380fffffe0000000 else 0
        return _FLOAT.unpack(_WORD.pack(sign | bits))[0]
    try:
        value = _FLOAT.unpack(_FLOAT.pack(value))[0]
    except OverflowError:
        value = math.copysign(math.inf, value)
    return math.copysign(0.0, value) if 0 < abs(value) < NORMAL_MIN else value


def _add(a, b):
    return f32(f32(a) + f32(b))


def _sub(a, b):
    return f32(f32(a) - f32(b))


def _mul(a, b):
    return f32(f32(a) * f32(b))


def _div(a, b):
    a, b = f32(a), f32(b)
    if b == 0:
        if a == 0 or math.isnan(a):
            return math.nan
        return math.copysign(math.inf, math.copysign(1.0, a) * math.copysign(1.0, b))
    return f32(a / b)


def world_distance(local, scale):
    """The existing caller's one precise local-to-world division."""
    return _div(local, scale)


def _signed(plane, point):
    nx, ny, nz, offset = plane
    return _sub(_add(_add(_mul(nx, point[0]), _mul(ny, point[1])),
                     _mul(nz, point[2])), offset)


def intersect(planes, origin, direction, begin, end, scale, ray_end, *,
              scale_min, scale_max, empty=False):
    """Return local binary32 boundary distance or None for a selected miss.

    ``planes`` holds canonical (nx, ny, nz, offset) tuples. ``empty`` is the
    admission-time exact outer-box result; equality of box limits is not empty.
    No world-end predicate is applied here: it belongs to the existing caller.
    """
    if empty:
        return None
    origin = tuple(map(f32, origin))
    direction = tuple(map(f32, direction))
    begin, end, scale, ray_end = map(f32, (begin, end, scale, ray_end))
    if not all(map(math.isfinite, (*origin, *direction, begin, end, scale, ray_end))):
        return None
    if not (scale_min <= scale <= scale_max and begin >= 0 and ray_end > 0):
        return None

    # Admission bounds this product by 2^120. Max-finite is permitted only as
    # the caller's initial end accumulator, never as an evaluated endpoint.
    finite_product = _mul(ray_end, scale)
    upper_word = _WORD.unpack(_FLOAT.pack(finite_product))[0] + 1
    upper_end = f32(_FLOAT.unpack(_WORD.pack(upper_word))[0])
    end = min(end, upper_end)
    if begin > end:
        return None
    first = tuple(_add(o, _mul(v, begin)) for o, v in zip(origin, direction))
    last = tuple(_add(o, _mul(v, end)) for o, v in zip(origin, direction))
    enter, leave = 0.0, 1.0
    outside = on = exit_defined = False
    for plane in planes:
        a, b = _signed(plane, first), _signed(plane, last)
        outside = outside or a > 0
        on = on or a == 0
        if a > 0 and b > 0:
            return None
        if a > 0 and b <= 0:
            crossing = 1.0 if b == 0 else min(1.0, max(0.0, _div(a, _sub(a, b))))
            enter = max(enter, crossing)
        elif a <= 0 and b > 0:
            crossing = 0.0 if a == 0 else min(1.0, max(0.0, _div(a, _sub(a, b))))
            leave = min(leave, crossing)
            exit_defined = True
        elif a < 0 and b == 0:
            exit_defined = True
    if enter > leave:
        return None
    if outside:
        fraction = enter
    elif on:
        fraction = 0.0
    elif exit_defined:
        fraction = leave
    else:
        return None
    return _add(begin, _mul(_sub(end, begin), fraction))


def normal(gradient):
    """Normalize the selected transformed six-sample gradient safely.

    Exact zero and an all-subnormal gradient have the defined zero response.
    Nonfinite/out-of-range zero results are defensive; admission and regular
    source acceptance must exclude those paths instead of calling them valid
    shading. No field or plane is evaluated by this normalization.
    """
    gradient = tuple(map(f32, gradient))
    if not all(map(math.isfinite, gradient)):
        return (0.0, 0.0, 0.0)
    magnitude = max(map(abs, gradient))
    if magnitude < NORMAL_MIN or magnitude > RECIPROCAL_SAFE_MAX:
        return (0.0, 0.0, 0.0)
    x, y, z = (_div(component, magnitude) for component in gradient)
    square = _add(_add(_mul(x, x), _mul(y, y)), _mul(z, z))
    length = f32(math.sqrt(square))
    return (_div(x, length), _div(y, length), _div(z, length))
