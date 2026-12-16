"""Finite source mesh-construction arithmetic for retained composition.

These controls do not enter model inverse or inverse-transpose arithmetic.
The same operand order is used by the source-free reader and INIT kernel.
"""
from dataclasses import dataclass
import math
import struct

from nw06_retained_scalar_curve import control, stage

POSITION_LIMIT = 128
UV_LIMIT = 4096
AFFINE_LIMIT = 2 ** 16
MIN_MESH_SCALE = 2 ** -12
MIN_CUBIC_UV_SCALE = 2 ** -27
MIN_SQUARED_NORMAL = 2 ** -64

IDENTITY_MATRIX = ((1., 0., 0.), (0., 1., 0.), (0., 0., 1.))
ZERO = (0., 0., 0.)


@dataclass(frozen=True)
class Affine:
    rows: tuple
    translation: tuple


IDENTITY = Affine(IDENTITY_MATRIX, ZERO)


def bounded_vector(raw, count, low, high, label):
    if type(raw) not in (tuple, list) or len(raw) != count:
        raise ValueError(f"{label}: expected {count} binary32 controls")
    return tuple(control(value, low, high, label) for value in raw)


def affine_stage(value):
    try:
        rounded = stage(value)
    except (OverflowError, struct.error):
        raise ValueError("assembly6: overflowing affine intermediate") from None
    if not -AFFINE_LIMIT <= rounded <= AFFINE_LIMIT:
        raise ValueError("assembly6: affine intermediate outside finite bound")
    return rounded


def _word_float(word):
    return struct.unpack("<f", struct.pack("<I", word))[0]


def _polynomial(x, words):
    val = _word_float(words[0])
    for word in words[1:]:
        val = stage(_word_float(word) + stage(x * val))
    return val


def sincos(turns):
    """The already-bounded Rdl7SinCos reduction, without a host libm sine."""
    absolute = abs(turns)
    quadrant = math.floor(stage(absolute * 4))
    residual = stage(absolute - stage(quadrant * .25))
    if residual > .125:
        residual = stage(residual - .25)
        quadrant += 1
    angle = stage(residual * _word_float(0x40c90fdb))
    z = stage(angle * angle)
    s = stage(angle * _polynomial(z, (
        0xb2d7322b, 0x3638ef1d, 0xb9500d01, 0x3c088889, 0xbe2aaaab, 0x3f800000,
    )))
    c = _polynomial(z, (
        0x310f76c7, 0xb493f27e, 0x37d00d01, 0xbab60b61, 0x3d2aaaab,
        0xbf000000, 0x3f800000,
    ))
    sine, cosine = ((s, c), (c, -s), (-s, -c), (-c, s))[quadrant & 3]
    if math.copysign(1., turns) < 0:
        sine = -sine
    return sine, cosine


def rotation(turns):
    if max(map(abs, turns)) < 1e-6:
        return IDENTITY_MATRIX
    (sx, cx), (sy, cy), (sz, cz) = map(sincos, turns)
    return (
        (stage(cy * cz), stage(cy * sz), -sy),
        (stage(stage(-cx * sz) + stage(stage(sx * sy) * cz)),
         stage(stage(cx * cz) + stage(stage(sx * sy) * sz)), stage(sx * cy)),
        (stage(stage(sx * sz) + stage(stage(cx * sy) * cz)),
         stage(stage(-sx * cz) + stage(stage(cx * sy) * sz)), stage(cx * cy)),
    )


def dot3(a, b, round_to=stage):
    x, y, z = (round_to(x * y) for x, y in zip(a, b, strict=True))
    return round_to(round_to(x + y) + z)


def cross3(a, b):
    return tuple(stage(stage(a[i] * b[j]) - stage(a[j] * b[i]))
                 for i, j in ((1, 2), (2, 0), (0, 1)))


def sub3(a, b):
    return tuple(stage(x - y) for x, y in zip(a, b, strict=True))


def read_srt(raw, operation):
    if type(raw) not in (list, tuple) or len(raw) != 9:
        raise ValueError(f"{operation}: expected nine source SRT controls")
    minimum = MIN_CUBIC_UV_SCALE if operation == "cubic_uv" else MIN_MESH_SCALE
    scales = bounded_vector(raw[:3], 3, minimum, 64, operation + ".scale")
    turns = bounded_vector(raw[3:6], 3, -16, 16, operation + ".turns")
    move = bounded_vector(raw[6:], 3, -POSITION_LIMIT, POSITION_LIMIT, operation + ".translation")
    return scales + turns + move


def transform(srt):
    directions = rotation(srt[3:6])
    rows = tuple(tuple(affine_stage(s * x) for x in direction)
                 for s, direction in zip(srt[:3], directions, strict=True))
    return Affine(rows, srt[6:])


def apply(point, affine):
    return tuple(affine_stage(dot3(point, axis, affine_stage) + t)
                 for axis, t in zip(zip(*affine.rows, strict=True), affine.translation, strict=True))


def mesh_position(point, affine):
    result = apply(point, affine)
    if max(map(abs, result)) > POSITION_LIMIT:
        raise ValueError("assembly6: transformed position outside finite bound")
    return result


def compose(left, right):
    after = tuple(zip(*right.rows, strict=True))
    rows = tuple(tuple(dot3(row, axis, affine_stage) for axis in after) for row in left.rows)
    offset = mesh_position(left.translation, right)
    if any(abs(x) > POSITION_LIMIT for row in rows for x in row):
        raise ValueError("assembly6: repeat prefix coefficients exceed finite bound")
    return Affine(rows, offset)


def checked_normal(a, b, c):
    cross = cross3(sub3(b, a), sub3(c, a))
    if dot3(cross, cross) < MIN_SQUARED_NORMAL:
        raise ValueError("assembly6: collapsed triangle")
    return cross


def cubic_chart(normal):
    axis = max(range(3), key=lambda k: abs(normal[k]))
    if normal[axis] == 0:
        raise ValueError("assembly6: collapsed cubic projection face")
    return axis, 1 if normal[axis] > 0 else -1


def cubic_uv(point, affine, axis, side):
    # The signed unit chart is composed before the vertex dot, just as
    # CubicProjection's MulA(mat,chart) precedes its TransVert.
    selection = (((2, side), (1, -1)), ((0, 1), (2, -side)), ((0, -side), (1, -1)))[axis]
    result = tuple(affine_stage(dot3(point, tuple(sign * row[k] for row in affine.rows), affine_stage) +
                               sign * affine.translation[k]) for k, sign in selection)
    if max(map(abs, result)) > UV_LIMIT:
        raise ValueError("assembly6: projected UV outside finite address bound")
    return (*result, 0.)


def fan_normal(corner, edges):
    summed = ZERO
    for a, b in edges:
        first, second = sub3(a, corner), sub3(b, corner)
        denominator = stage(dot3(first, first) * dot3(second, second))
        if denominator <= stage(1e-20):
            continue
        inverse = stage(1. / denominator)
        term = tuple(stage(x * inverse) for x in cross3(first, second))
        if max(map(abs, term)) > 2 ** 36:
            raise ValueError("assembly6: normal fan contribution outside finite bound")
        summed = tuple(stage(a + b) for a, b in zip(summed, term, strict=True))
        if max(map(abs, summed)) > 2 ** 51:
            raise ValueError("assembly6: normal fan accumulator outside finite bound")
    square = dot3(summed, summed)
    if not MIN_SQUARED_NORMAL <= square <= 2 ** 104:
        raise ValueError("assembly6: collapsed or nonfinite corner normal")
    length = stage(math.sqrt(square))
    return tuple(stage(x / length) for x in summed)


def cylindrical_u(x, z):
    """The retained prototype's bounded Atan reduction for cylindrical U."""
    ax, az = abs(x), abs(z)
    if stage(stage(ax * ax) + stage(az * az)) <= 2 ** -36:
        raise ValueError("assembly6: cylindrical projection on its axis")
    t = stage(min(ax, az) / max(ax, az))
    transformed = t > .5
    r = stage(stage(t - 1.) / stage(t + 1.)) if transformed else t
    p = _polynomial(stage(r * r), (
        0xbd579436, 0x3d70f0f1, 0xbd888889, 0x3d9d89d9, 0xbdba2e8c,
        0x3de38e39, 0xbe124925, 0x3e4ccccd, 0xbeaaaaab, 0x3f800000,
    ))
    angle = stage(r * p)
    if transformed:
        angle = stage(_word_float(0x3f490fdb) + angle)
    unit = stage(angle / _word_float(0x40c90fdb))
    if ax > az:
        unit = stage(.25 - unit)
    left = math.copysign(1., x) < 0
    if math.copysign(1., z) < 0:
        return stage(1. - unit) if left else unit
    return stage(.5 + unit) if left else stage(.5 - unit)
