"""NQF3 ordered scalar arithmetic and interval certificates. No authoring dependencies."""
import math
import struct
from functools import lru_cache

from film_wire_numeric import fp32 as F, FLOAT32_NORMAL_MIN
from film_quad_wire import affine_interval, DOMAIN, fail


PI = F(math.pi)
TAU = F(math.tau)
ZERO = (0., 0., 0.)
IDENTITY = ((1., 0., 0.), (0., 1., 0.), (0., 0., 1.))
MIN_SQUARE = 2**-32


def add(a, b): return F(a + b)
def sub(a, b): return F(a - b)
def mul(a, b): return F(a * b)
def plus(a, b): return tuple(map(add, a, b))
def minus(a, b): return tuple(map(sub, a, b))
def scale(a, k): return tuple(mul(x, k) for x in a)


def dot(a, b):
    x, y, z = map(mul, a, b)
    return add(add(x, y), z)


def cross(a, b):
    return tuple(sub(mul(a[i], b[j]), mul(a[j], b[i])) for i, j in ((1, 2), (2, 0), (0, 1)))


def unit(v):
    square = dot(v, v)
    if not square >= MIN_SQUARE:
        fail("degenerate radial normal")
    # GenMinVector::UnitSafe keeps the reciprocal in binary64.
    return scale(v, 1. / math.sqrt(square))


def pivot(front):
    total = ZERO
    for p in front:
        total = plus(total, p)
    return scale(total, .25)


def sincos(angle):
    turns = math.trunc(mul(angle, F(1 / TAU))) - (angle < 0.)
    axis = sub(PI, sub(angle, mul(turns, TAU)))
    reduced = min(abs(axis), sub(PI, abs(axis)))

    def polynomial(x, flip):
        xx = mul(x, x)
        p = add(mul(F(-1.854219680e-4), xx), F(8.314273770e-3))
        p = add(mul(p, xx), F(-1.666585317e-1))
        # The source toggles the sign bit, including at a reduction seam.
        return mul(add(mul(p, xx), 1.), -x if flip else x)

    return (polynomial(reduced, math.copysign(1., axis) < 0.),
            polynomial(sub(PI * .5, reduced), abs(axis) < PI * .5))


def euler(angles):
    (sa, ca), (sb, cb), (sc, cc) = map(sincos, angles)
    return ((mul(cb, cc), mul(cb, sc), -sb),
            (add(-mul(ca, sc), mul(mul(sa, sb), cc)),
             add(mul(ca, cc), mul(mul(sa, sb), sc)), mul(sa, cb)),
            (add(mul(sa, sc), mul(mul(ca, sb), cc)),
             add(-mul(sa, cc), mul(mul(ca, sb), sc)), mul(ca, cb)))


def srt(row):
    axes = IDENTITY if max(map(abs, row[3:6])) < F(1e-6) else euler(scale(row[3:6], TAU))
    return tuple(map(scale, axes, row[:3])), row[6:9]


def vector(axes, point):
    return tuple(dot(column, point) for column in zip(*axes, strict=True))


def transform(pose, point):
    return plus(vector(pose[0], point), pose[1])


def compose(inner, outer):
    return tuple(vector(outer[0], axis) for axis in inner[0]), transform(outer, inner[1])


def down(a): return math.nextafter(a, -math.inf)
def up(a): return math.nextafter(a, math.inf)


class Interval:
    """Outward binary64, or a rounded binary32 operation with optional FTZ."""
    __slots__ = ("lo", "hi")

    def __init__(self, lo, hi=None):
        self.lo, self.hi = lo, lo if hi is None else hi

    @classmethod
    def rounded(cls, a, b):
        return cls(down(a), up(b))

    def __add__(self, other):
        return self.rounded(self.lo + other.lo, self.hi + other.hi)

    def __sub__(self, other):
        return self.rounded(self.lo - other.hi, self.hi - other.lo)

    def __mul__(self, other):
        products = (self.lo*other.lo, self.lo*other.hi, self.hi*other.lo, self.hi*other.hi)
        return self.rounded(min(products), max(products))

    def over(self, n):
        if not n.lo > 0:
            fail("unresolved radial denominator")
        return self * Interval(down(1./n.hi), up(1./n.lo))

    def square(self):
        a = 0. if self.lo <= 0 <= self.hi else min(abs(self.lo), abs(self.hi))
        b = max(abs(self.lo), abs(self.hi))
        return self.rounded(a*a, b*b)


def _log(x):
    square, term, total = x.square(), x, Interval(0.)
    for k in range(1, 32, 2):
        total = total + term.over(Interval(k))
        term = term * square
    # 2*(1/3)^33 / (33*(1-1/9)) < 2^-56.
    return total * Interval(2.) + Interval(-2**-56, 2**-56)


_LN2 = _log(Interval(1.).over(Interval(3.)))


def release(center, motion, *, author=False):
    separation = minus(center, motion[4:7])
    q = dot(separation, separation)
    if not 2**-12 <= q <= 2**16:
        fail("radial distance outside the certified power domain")
    distance, power = motion[9:11]
    mantissa, exponent = math.frexp(q)
    m = Interval(2*mantissa)
    ratio = (m - Interval(1.)).over(m + Interval(1.))
    arg = (_log(ratio) + _LN2*Interval(exponent - 1)) * Interval(power) * Interval(1./16.)
    if max(abs(arg.lo), abs(arg.hi)) >= .7:
        fail("radial exponential range reduction")
    term = total = Interval(1.)
    for k in range(1, 19):
        term = (term * arg).over(Interval(k))
        total = total + term
    # 3*(7/10)^19 / 19! < 2^-64.
    total = total + Interval(-2**-64, 2**-64)
    for _ in range(4):
        total = total.square()
    result = total * Interval(-distance)
    offset = F(result.lo)
    if not -8. <= offset < 0. or F(result.hi) != offset:
        fail("radial release needs a unique binary32 cell within [-8,0]")
    # Strictly interior on both sides, including at a power-of-two boundary.
    word, = struct.unpack("<I", struct.pack("<f", offset))
    below, above = (struct.unpack("<f", struct.pack("<I", w))[0] for w in (word + 1, word - 1))
    if not (below + offset < 2*result.lo and 2*result.hi < offset + above):
        fail("radial release touches a rounding midpoint")
    if author and F(-distance * math.pow(q, power)) != offset:
        fail("radial author power differs from its certified offset")
    return offset


class GPU(Interval):
    __slots__ = ()

    @classmethod
    def rounded(cls, a, b):
        lo, hi = F(down(a)), F(up(b))
        if not math.isfinite(lo) or not math.isfinite(hi):
            fail("nonfinite radial shader interval")
        return cls(0. if 0 < lo < FLOAT32_NORMAL_MIN else lo,
                   0. if -FLOAT32_NORMAL_MIN < hi < 0 else hi)


def _gpu_unit(v):
    x, y, z = v
    square = (x.square() + y.square()) + z.square()
    if not square.lo >= MIN_SQUARE:
        fail("uncertified radial normal branch")
    # D3D functional spec 22.10.19, reciprocal square root relative error.
    inverse = GPU.rounded((1. - 2**-21) / up(math.sqrt(square.hi)),
                          (1. + 2**-21) / down(math.sqrt(square.lo)))
    return tuple(a * inverse for a in v)


def back_points(front, normals, center, motion):
    return tuple(plus(plus(scale(minus(p, center), sub(1., motion[3])), center),
                      scale(n, -motion[2])) for p, n in zip(front, normals, strict=True))


def _gpu_back(front, fan, motion):
    points = tuple(tuple(map(GPU, p)) for p in front)
    center = tuple((((x+y)+z)+w)*GPU(.25) for x, y, z, w in zip(*points, strict=True))
    shrink = GPU(1.) - GPU(motion[3])
    return points, tuple(tuple(((x-c)*shrink+c) + GPU(-motion[2])*GPU(n)
                               for x, c, n in zip(p, center, normal, strict=True))
                         for p, normal in zip(points, fan, strict=True))


# Caps are triangles. Each hard side is one polygon with four private vertices.
CAPS = ((0, 1, 2), (6, 5, 4), (0, 2, 3), (7, 6, 4))
SIDES = tuple((4+i, 4+(i+1)%4, (i+1)%4, i) for i in range(4))


def _polygon_normal(points, ids, gpu):
    a, b, c = (points[i] for i in ids[:3])
    if not gpu:
        return unit(cross(minus(b, a), minus(c, a)))
    x = tuple(p-q for p, q in zip(b, a, strict=True))
    y = tuple(p-q for p, q in zip(c, a, strict=True))
    n = tuple(x[i]*y[j] - x[j]*y[i] for i, j in ((1, 2), (2, 0), (0, 1)))
    result = _gpu_unit(n)
    if ids in CAPS:
        if not (n[1].lo > 0 if ids[0] == 0 else n[1].hi < 0):
            fail("radial cap winding")
    return result


def normals(points, *, gpu=False):
    """Emit the normal at each of the 24 vertices in prepared order."""
    normalize = _gpu_unit if gpu else unit
    zero = (GPU(0.),)*3 if gpu else ZERO
    sums = [zero]*8
    for ids in CAPS:
        face = _polygon_normal(points, ids, gpu)
        for i in ids:
            sums[i] = tuple(x+y for x, y in zip(sums[i], face, strict=True)) if gpu else plus(sums[i], face)
    values = list(map(normalize, sums))
    for ids in SIDES:
        face = _polygon_normal(points, ids, gpu)
        if gpu:
            # The second trace triangle is required to remain nondegenerate too.
            _polygon_normal(points, (ids[0], ids[2], ids[3]), True)
        values.extend((normalize(face),)*4)
    return tuple(values)


@lru_cache(maxsize=1)
def certify_angles():
    # Cover every truncation bin for |angle| <= 29. Widen the quotient
    # before inversion to include both possible FTZ and the F32 multiply.
    top = 1.571
    for sign in (-1, 1):
        for k in range(5):
            ratio = Interval(k-2**-19, k+1+2**-19).over(Interval(F(1/TAU)))
            lo, hi = max(0., ratio.lo), min(29., ratio.hi)
            if lo > hi:
                continue
            angle = GPU(lo, hi) if sign > 0 else GPU(-hi, -lo)
            whole = k if sign > 0 else -k-1
            q = GPU(PI) - (angle - GPU(whole)*GPU(TAU))
            a = 0. if q.lo <= 0 <= q.hi else min(abs(q.lo), abs(q.hi))
            b = max(abs(q.lo), abs(q.hi))
            branches = []
            if a <= PI*.5:
                branches.append(GPU(a, min(b, PI*.5)))
            if b >= PI*.5:
                branches.append(GPU(PI) - GPU(max(a, PI*.5), b))
            for reduced in branches:
                for v in (reduced, GPU(PI*.5) - reduced):
                    if max(abs(v.lo), abs(v.hi)) > top:
                        fail("radial Euler reduction")
    for i in range(2048):
        x = GPU(down(i*top/2048), up((i+1)*top/2048))
        t = x*x
        p = GPU(F(-1.854219680e-4))*t + GPU(F(8.314273770e-3))
        p = p*t + GPU(F(-1.666585317e-1))
        p = (p*t + GPU(1.))*x
        if max(abs(p.lo), abs(p.hi)) > 1.01:
            fail("unproved radial Euler coefficient")
    return True


def _l1(a, b):
    total = 0.
    for x, y in zip(a, b, strict=True):
        total = up(total + up(abs(x-y)))
    return total


def sweep(front, fan, center, motion, offset, outer):
    back = back_points(front, fan, center, motion)
    if (max(abs(v) for p in front + back for v in p) > 64 or
            any(_l1(a, b) > 32 for a in front for b in front)):
        fail("radial corner or span exceeds local domain")
    exact = normals(front + back)
    gpu_front, gpu_back = _gpu_back(front, fan, motion)
    if any(max(abs(c.lo), abs(c.hi)) > 64 for p in gpu_front+gpu_back for c in p):
        fail("uncertified radial coordinate domain")
    bounds = normals(gpu_front+gpu_back, gpu=True)
    for ref, row in zip(exact, bounds, strict=True):
        if any(up(max(abs(a-b.lo), abs(a-b.hi))) > 2**-10 for a, b in zip(ref, row, strict=True)):
            fail("uncertified radial normal interval")
    end = max(0., add(*motion[7:9]))
    t = up(max(0., up(end+offset)) + 2**-10)
    speed, gravity = motion[14], motion[18]
    travel = Interval(gravity) * Interval(0., t).square()
    if (t > 2.252 or up(up(max(map(abs, motion[11:14]))*t)*1.001) > 50
            or max(abs(travel.lo), abs(travel.hi)) > 488):
        fail("uncertified radial clock or gravity")
    # Each Euler matrix entry is bounded by 1.01^3+1.01^2 plus rounding.
    # Bound signed random velocities in BOTH directions by the magnitude S.
    radius = 0.
    for p in front + back:
        l1 = _l1(p, center)
        radius = max(radius, up(up(speed*t) + up(2.0625*l1)))
    if not radius >= 0:
        fail("negative radial displacement radius")
    radius = up(radius+2**-6)
    low = tuple(down(x-radius) for x in center)
    high = tuple(up(x+radius) for x in center)
    low = low[0], down(low[1] + min(0., travel.lo)), low[2]
    high = high[0], up(high[1] + max(0., travel.hi)), high[2]
    low, high = affine_interval(outer, low, high, pad=2**-6)
    if max(map(abs, (*low, *high))) > DOMAIN:
        fail("radial swept piece exceeds world domain")
    return low, high
