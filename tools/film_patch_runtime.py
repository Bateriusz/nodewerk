"""Finite oriented support on an unnormalized local, world-distance ray.

Stored coefficients and scalar operation order match film_finite_patch.hlsl.
Ordinary scene pose evaluation and Common lighting normalization retain their
existing contracts; this module does not claim CPU/native pose bit identity.
"""
from dataclasses import dataclass
import math

from film_convex_runtime import f32, _add as add, _sub as sub, _mul as mul, _div as div


def dot(a, b):
    return add(add(mul(a[0], b[0]), mul(a[1], b[1])), mul(a[2], b[2]))


def point(matrix, value, position):
    return tuple(add(dot(row, value), row[3]) if position else dot(row, value)
                 for row in matrix[:3])


def normal(matrix, value):
    result = tuple(dot(tuple(row[i] for row in matrix[:3]), value) for i in range(3))
    magnitude = max(map(abs,result))
    if not all(map(math.isfinite,result)) or magnitude == 0:
        return None
    result = tuple(div(x,magnitude) for x in result)
    square = dot(result, result)
    if not math.isfinite(square) or square <= 0:
        return None
    length = f32(math.sqrt(square))
    return tuple(div(x, length) for x in result)


@dataclass(frozen=True)
class Hit:
    distance: float
    point: tuple
    normal: tuple
    face: int
    world_normal: tuple | None = None


def intersect(prototype, origin, direction, begin, end, parity, *, occlusion=False, inverse=None):
    """Nearest support, with exact distance/face order and no solid interior."""
    origin, direction = tuple(map(f32, origin)), tuple(map(f32, direction))
    begin, end = f32(begin), f32(end)
    if (parity not in (-1, 1) or not 0 <= begin < end or
            not all(map(math.isfinite, (*origin, *direction, begin, end)))):
        return None
    best = None
    for ordinal, face in enumerate(prototype.faces):
        denominator = dot(face.normal, direction)
        numerator = dot(face.normal, tuple(sub(x, y) for x, y in zip(face.origin, origin, strict=True)))
        if (not math.isfinite(denominator) or not math.isfinite(numerator) or denominator == 0
                or not occlusion and not face.both and mul(parity, denominator) >= 0):
            continue
        distance = div(numerator, denominator)
        if not begin <= distance < end or best is not None and distance >= best.distance:
            continue
        local = tuple(add(x, mul(distance, d)) for x, d in zip(origin, direction, strict=True))
        if not all(math.isfinite(x) and a <= x <= b
                   for x, a, b in zip(local, prototype.low, prototype.high, strict=True)):
            continue
        delta = tuple(sub(x, y) for x, y in zip(local, face.origin, strict=True))
        u, v = dot(delta, face.dual_u), dot(delta, face.dual_v)
        e1 = add(add(mul(face.edges[0], u), mul(face.edges[1], v)), face.offsets[0])
        e2 = add(add(mul(face.edges[2], u), mul(face.edges[3], v)), face.offsets[1])
        if (not all(map(math.isfinite, (u, v, e1, e2))) or min(u, v, e1) < 0
                or face.corners == 4 and e2 < 0):
            continue
        sign = parity
        if (occlusion or face.both) and mul(sign, denominator) > 0:
            sign = -sign
        local_normal = tuple(mul(sign, x) for x in face.normal)
        world_normal = normal(inverse,local_normal) if inverse is not None else None
        if inverse is not None and world_normal is None:
            continue
        best = Hit(distance, local, local_normal, ordinal,world_normal)
    return best
