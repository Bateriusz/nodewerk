"""Pure arithmetic for opt-in hit-local v2/v3 post-light multipliers.

No graph-admission, renderer, or replay authority lives here. Coordinates
are derived from a certified static inverse and phase bounds by the caller.
"""

from dataclasses import dataclass
from fractions import Fraction
from functools import cached_property
import math

from film_wire_numeric import FLOAT32_NORMAL_MIN, fp32


Vec3 = tuple[float, float, float]


@dataclass(frozen=True)
class Layer:
    axes: tuple[Vec3, Vec3]
    phase: tuple[float, float]
    low: Vec3
    high: Vec3


def canonical_offset(step: float, index: int) -> float:
    """One exact dyadic multiply/modulo, then binary32 RNE/FTZ.

    Do not round the index or multiply in host floating point. In particular,
    negative steps and indices beyond binary64's integer precision are exact.
    """
    q = (Fraction(step) * index) % 1
    if not q:
        return 0.0
    exponent = q.numerator.bit_length() - q.denominator.bit_length()
    if q < Fraction(2)**exponent:
        exponent -= 1
    shift = max(exponent - 23, -149)
    scaled = q / Fraction(2)**shift
    n, remainder = divmod(scaled.numerator, scaled.denominator)
    if 2*remainder > scaled.denominator or (2*remainder == scaled.denominator and n % 2):
        n += 1
    result = Fraction(n) * Fraction(2)**shift
    return 0.0 if result < Fraction(2)**-126 or result == 1 else float(result)


@dataclass(frozen=True)
class RoundedRectArray(Layer):
    flat_half: tuple[float, float]
    inverse_edge: tuple[float, float]
    columns: int
    rows: int
    column_step: tuple[float, float]
    row_step: tuple[float, float]

    @property
    def layout_key(self):
        return self.rows, self.columns, self.row_step, self.column_step

    # Pure derived constants, populated only after source/work admission.
    # They add no renderer resource, bitmap or cross-frame state.
    @cached_property
    def column_offsets(self):
        return tuple(tuple(canonical_offset(v, i) for v in self.column_step)
                     for i in range(self.columns))

    @cached_property
    def row_offsets(self):
        return tuple(tuple(canonical_offset(v, i) for v in self.row_step)
                     for i in range(self.rows))


@dataclass(frozen=True)
class Recipe:
    ground: Vec3
    course: Layer
    wash: Layer
    stagger: bool


def _f32(value: float) -> float:
    x = fp32(value)
    return math.copysign(0., x) if abs(x) < FLOAT32_NORMAL_MIN else x


def _projection(axis: Vec3, position: Vec3, phase: float) -> float:
    x, y, z = (_f32(a * p) for a, p in zip(axis, position, strict=True))
    return _f32(_f32(_f32(x + y) + z) + phase)


def _fract(value: float) -> float:
    return _f32(value - math.floor(value))


def _pulse(value: float) -> float:
    t = _fract(value)
    s = _f32(1.0 - t)
    # Mirror the fixed ordered binary32 arithmetic, without FMA.
    return _f32(_f32(_f32(_f32(16.0 * t) * t) * s) * s)


def _mix(layer: Layer, position: Vec3, *, stagger: bool) -> Vec3:
    u, v = (_projection(axis, position, phase)
            for axis, phase in zip(layer.axes, layer.phase, strict=True))
    if isinstance(layer, RoundedRectArray):
        weight = rounded_rect_weight(layer, (u, v))
    elif stagger:
        offset = 0.5 if _fract(_f32(v * 0.5)) >= 0.5 else 0.0
        u = _f32(_fract(u) + offset)
        weight = _f32(_pulse(u) * _pulse(v))
    else:
        weight = _f32(_pulse(u) * _pulse(v))
    return tuple(_f32(lo + _f32(_f32(hi - lo) * weight))
                 for lo, hi in zip(layer.low, layer.high, strict=True))


def rounded_rect_weight(layer: RoundedRectArray, projected) -> float:
    """Ordered canonical array weight at projected (not world) coordinates."""
    base = tuple(_fract(v) for v in projected)
    total = 0.0
    for row in layer.row_offsets:
        row_weight = 0.0
        for column in layer.column_offsets:
            axes = []
            for value, r, c, flat, inverse in zip(base, row, column, layer.flat_half,
                                                  layer.inverse_edge, strict=True):
                q = _fract(_f32(_f32(value + r) + c))
                distance = max(0.0, _f32(abs(_f32(q - 0.5)) - flat))
                axes.append(min(1.0, max(0.0, _f32(distance * inverse))))
            squared = _f32(_f32(axes[0]*axes[0]) + _f32(axes[1]*axes[1]))
            patch = min(1.0, max(0.0, _f32(1.0 - squared)))
            row_weight = min(1.0, _f32(row_weight + patch))
        total = min(1.0, _f32(total + row_weight))
    return total


def factor(recipe: Recipe, position: Vec3) -> Vec3:
    """Canonical linear multiplier in [0,2], not direct RGB or a tone curve."""
    course = _mix(recipe.course, position, stagger=recipe.stagger)
    wash = _mix(recipe.wash, position, stagger=False)
    return tuple(_f32(2.0 * min(1.0, max(0.0, _f32(_f32(_f32(4.0 * a) * b) * c))))
                 for a, b, c in zip(recipe.ground, course, wash, strict=True))


_U = Fraction(2)**-24
_FTZ = Fraction(2)**-126


def rounded_rect_error_bound(layer: RoundedRectArray, errors):
    """Outward rational bound against the continuous canonical array field."""
    eu, ev = map(Fraction, errors)
    if min(eu, ev) < 0:
        raise ValueError("phase error bounds must be nonnegative")
    ix, iy = map(Fraction, layer.inverse_edge)
    patch = (2*ix*(eu+16*_U+4*_FTZ) + 2*iy*(ev+16*_U+4*_FTZ)
             + 64*_U+16*_FTZ)
    cells = layer.rows * layer.columns
    return min(Fraction(1), cells*patch + 4*(cells+layer.rows)*(_U+_FTZ))


def factor_error_bound(recipe: Recipe, course_error, wash_error):
    """Bound per-channel factor error from outward binary32 phase bounds.

    The caller supplies absolute phase bounds against the same canonical
    authored axes/phase. This covers the analytic phase/mix expression only,
    not shader normalization, framebuffer radiance, hit error or aliasing.
    """
    def weight_error(errors, stagger):
        eu, ev = map(Fraction, errors)
        if min(eu, ev) < 0:
            raise ValueError("phase error bounds must be nonnegative")
        # |P'| < 4, P in [0,1]. Four binary32 rounding allowances
        # on u cover wrapping, offset addition and rewrapping. Two
        # allowances on v cover arithmetic/flush around the frac.
        error = 4*(eu + ev + 6*_U)
        if stagger:
            # If rounded v/2 changes row parity, a row seam lies within
            # this distance. Its pulse vanishes quadratically, so charge
            # only that possible change in the horizontal displacement.
            error += 16*(ev + 2*_U + 2*_FTZ)**2
        # Two quartic evaluations, their product and possible FTZ stay
        # below this absolute unit-interval stage allowance.
        return error + 64*_U

    rounded = isinstance(recipe.course, RoundedRectArray)
    course_e = (rounded_rect_error_bound(recipe.course, course_error) if rounded
                else weight_error(course_error, recipe.stagger))
    wash_e = weight_error(wash_error, False)
    result = []
    for c, g in enumerate(recipe.ground):
        dc = abs(Fraction(recipe.course.high[c])-Fraction(recipe.course.low[c]))
        dw = abs(Fraction(recipe.wash.high[c])-Fraction(recipe.wash.low[c]))
        ec, ew = dc*course_e + 8*_U, dw*wash_e + 8*_U
        # Exact course/wash colours are [0,1]. Multiplication propagates
        # both individual errors and their cross term. Saturation is
        # 1-Lipschitz. The residual covers ordered products and FTZ;
        # never extrapolate this bound to HDR radiance multiplication.
        bound = 8*Fraction(g)*(ec + ew + ec*ew) + 128*_U
        result.append(min(Fraction(2), bound) if rounded else bound)
    return tuple(result)
