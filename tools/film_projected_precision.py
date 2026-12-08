"""R2 projected-field proof on certified pose and same-hit input domains.

The caller must enclose the *actual* source and packed camera tracks, shot
transitions and overrides, and actual primary ray/normal domains. These
rational bounds do not certify hit selection or admit a graph by themselves.
"""
from dataclasses import dataclass
from fractions import Fraction as Q
from math import isqrt

from film_solid_precision import _input_unit_error, _unit_error
from film_projected_phase_precision import _NORMAL, _stage_rounding

_U = Q(2)**-24
_UV_LIMIT = Q(1, 1024)
_MASK_LIMIT = Q(1, 64)
_BASE_LIMIT = Q(1, 32)
# Rational growth across many normalizations must stay bounded in the
# compiler. This dyadic grid retains every binary32 value and gives another
# 75 fractional bits below even its smallest subnormal.
_GRID = 1 << 224


def _down(value):
    return Q(value.numerator*_GRID//value.denominator, _GRID)


def _up(value):
    return -_down(-value)


@dataclass(frozen=True)
class Bound:
    """Ideal component in [lo, hi], sharing absolute error e across consumers."""
    lo: Q
    hi: Q
    e: Q = Q(0)

    def __post_init__(self):
        # Do not let a caller introduce inexact interval arithmetic via float.
        lo, hi, e = (Q(v) for v in (self.lo, self.hi, self.e))
        if lo > hi or e < 0:
            raise ValueError("invalid projected arithmetic enclosure")
        object.__setattr__(self, "lo", _down(lo))
        object.__setattr__(self, "hi", _up(hi))
        object.__setattr__(self, "e", _up(e))
        _stage_rounding(self.mag + self.e)

    @property
    def mag(self):
        return max(abs(self.lo), abs(self.hi))

    @property
    def actual(self):
        return self.lo-self.e, self.hi+self.e


def point(x):
    return Bound(x, x)


def symmetric(m, e=0):
    return Bound(-m, m, e)


def _neg(x):
    return Bound(-x.hi, -x.lo, x.e)


def _round_add(x, y, ideal_mag, err=None):
    if err is None:
        err = x.e+y.e
    # Charge source operands as well as result. The rounding helper includes
    # output FTZ (and slack for a preserved subnormal consumed downstream).
    ftz = sum(min(_NORMAL, a.mag+a.e) for a in (x, y))
    return err+ftz+_stage_rounding(ideal_mag+err+ftz)


def _add(x, y):
    lo, hi = x.lo+y.lo, x.hi+y.hi
    return Bound(lo, hi, _round_add(x, y, max(abs(lo), abs(hi))))


def _sub(x, y):
    return _add(x, _neg(y))


def _mul(x, y):
    values = tuple(a*b for a in (x.lo, x.hi) for b in (y.lo, y.hi))
    ex, ey = (a.e+min(_NORMAL, a.mag+a.e) for a in (x, y))
    err = x.mag*ey+y.mag*ex+ex*ey
    return Bound(min(values), max(values), err+_stage_rounding(max(map(abs, values))+err))


def _dot(a, b):
    x, y, z = (_mul(x, y) for x, y in zip(a, b, strict=True))
    return _add(_add(x, y), z)


def _cross(a, b):
    return tuple(_sub(_mul(a[i], b[j]), _mul(a[j], b[i]))
                 for i,j in ((1,2), (2,0), (0,1)))


def _sqrt_range(square):
    # A dyadic bracket with >= 256 fractional bits also handles squared
    # magnitudes near the binary32 normal/subnormal boundary.
    step = 1 << 256
    floor = isqrt((square.numerator << 512)//square.denominator)
    return Q(floor, step), Q(floor+1, step)


def _normalize(vector):
    sq_lo = sum(min(v.lo*v.lo, v.hi*v.hi) for v in vector if not v.lo <= 0 <= v.hi)
    sq_hi = sum(v.mag*v.mag for v in vector)
    lower = _sqrt_range(Q(sq_lo))[0]
    upper = _sqrt_range(Q(sq_hi))[1]
    d = sum(v.e for v in vector)
    if lower <= 2*d:
        raise ValueError("camera basis has no positive normalization margin")
    # L1 dominates Euclidean error. The ideal direction changes by no more
    # than the chord bound; actual dot/rsqrt/multiply adds a separate error.
    err = 2*d/(lower-d)+_unit_error(tuple(v.actual for v in vector), lower-d)
    result = []
    for v in vector:
        if v.lo==v.hi==v.e==0:
            # Positive finite normalizer cannot make an exactly zero source
            # component nonzero. Keeping those components exact is especially
            # useful for straight camera dolly/axis-aligned poses.
            result.append(point(0))
            continue
        q = tuple(x/y for x in (v.lo, v.hi) for y in (lower, upper))
        result.append(Bound(max(-1, min(q)), min(1, max(q)), err))
    return tuple(result)


def camera_basis(eye, target, authored_up):
    """Enclose signed stock R,U,F using a common exact pose domain."""
    forward = _normalize(tuple(_sub(t,e) for t,e in zip(target,eye,strict=True)))
    right = _normalize(_cross(forward, authored_up))
    up = _normalize(_cross(right, forward))
    return right, up, forward


def primary_hit_delta(eyes, travels):
    """Bound (round(eye + travel) - eye) with the same eye in both operations.

    travels already include actual ray-distance multiply errors. The inlined
    producer may fuse multiply/add: checking the split includes both cases.
    """
    result = []
    for eye, travel in zip(eyes, travels, strict=True):
        hit = _add(eye, travel)
        # Eye input error is common; subtract the same resolved camera eye.
        # Charge arithmetic/FTZ on both actual values even where cancellation
        # removes the ideal position magnitude.
        inherited = hit.e-eye.e
        er = _round_add(hit, eye, travel.mag, inherited)
        result.append(Bound(travel.lo, travel.hi, er))
    return tuple(result)


def projected_coordinates(basis, *, position_delta=None):
    """At the world-hit inputs, condition normal analysis on passing its guard."""
    if position_delta is None:
        # max(abs(Ng)) is finite in [.25,1.25]; stock input-normal proof
        # encloses divide/rescale and the subsequent dot/rsqrt/multiply.
        position_delta = (symmetric(1, _input_unit_error()),)*3
    return tuple(_dot(row, position_delta) for row in basis)


def _weight_rounding(opacity):
    # frac result is in [0,1]; handle across-wrap input error separately.
    f = Bound(0, 1)
    one_minus = _sub(point(1), f)
    product = _mul(f, one_minus)
    k = Bound(0, Q(1, 4), product.e)  # correlated f*(1-f)
    # 16*k is exact for normal exponent-scaled values and safely enclosed
    # here even with FTZ. Isolate the correlated polynomial's true range.
    result = _mul(_mul(point(16), k), k)
    pulse = Bound(0, 1, result.e)
    return _mul(_mul(point(opacity), pulse), pulse).e


def layer_error(layer, phase, coordinates):
    """Return circular UV and mask errors at a certified exact phase span."""
    uv = tuple(_add(_dot(tuple(map(point, axis)), coordinates),
                    symmetric(m, e)).e+_U
               for axis,m,e in zip(layer.axes, phase.magnitude, phase.error, strict=True))
    opacity = Q(layer.opacity)
    # p'(f)=32*f*(1-f)*(1-2*f) has maximum magnitude <4, and
    # p is continuously periodic. 4*(eU+eV) also covers crossing 0/1.
    error = 4*opacity*sum(uv)+_weight_rounding(opacity)
    if max(uv) >= _UV_LIMIT:
        raise ValueError(f"circular UV error {float(max(uv)):.6g} periods; need <1/1024")
    if error >= _MASK_LIMIT:
        raise ValueError(f"mask error {float(error):.6g}; need <1/64")
    return uv, error


def base_after_layer(base, layer, mask_error):
    """Enclose independent pre-light RGB w/ arbitrary finite stock base values.

    For ideal weight w and actual saturated w', propagate e(base) with
    multiplier (1-w'), not via two decorrelated occurrences of the base.
    Also check split operands and roundings: this dominates a contracted
    multiply-add. The authored endpoint mixture remains convex.
    """
    if not 0 <= mask_error < _MASK_LIMIT:
        raise ValueError("invalid projected mask error")
    result = []
    for channel, color in zip(base, map(Q, layer.color), strict=True):
        endpoint = point(color)
        difference = _sub(endpoint, channel)
        # Evaluate arithmetic with w' as the bound's input. Separately charge
        # ideal vs actual weight below, once and not as unbounded extrapolation.
        scaled = _mul(difference, Bound(0, 1))
        lo, hi = min(channel.lo, color), max(channel.hi, color)
        error = channel.e+mask_error*difference.mag
        # scaled.e includes channel.e from difference: its correlated effect
        # at the result is already accounted above. Rounding terms cannot
        # subtract more than the independently propagated input error.
        local = scaled.e-channel.e
        error += _round_add(channel, scaled, max(abs(lo), abs(hi)), local)
        if error >= _BASE_LIMIT:
            raise ValueError(f"pre-light base error {float(error):.6g}; need <1/32")
        result.append(Bound(lo, hi, error))
    return tuple(result)
