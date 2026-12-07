"""Deterministic controls for the opt-in prepared Common camera bank.

This component has no renderer or package side effects. It owns the authored
track, canonical Q24 phase, nominal prepared-phase arithmetic, and the final
orientation reprojection inequality. Admission still has to certify the actual
basis/phase/extent intervals of the scheduled camera consumer.
"""

from bisect import bisect_left
from dataclasses import dataclass
from fractions import Fraction
from itertools import pairwise
from math import isfinite, isqrt, sqrt
from operator import attrgetter
import struct

from film_wire_numeric import fp32, vec32


PHASE_TURN = 1 << 24
PHASE_MASK = PHASE_TURN - 1
HALF_TURN = PHASE_TURN // 2
QUARTER_TURN = PHASE_TURN // 4
MAX_CAMERA_TICK = 0xFFFFFFFE
ORIENTATION_BUDGET_1080P = Fraction(2, 25)

_UNIT_ROUNDOFF = Fraction(1, 1 << 24)
# Two uint-to-float roundings, direct division or reciprocal/multiply, and the
# result rounding. This outward relative margin is applied to an exact ratio,
# before saturation; it is not a bound on the permitted interval duration.
_ALPHA_ROUNDOFF = 8 * _UNIT_ROUNDOFF
_TAU_PER_PHASE = struct.unpack('<f', struct.pack('<I', 0x34C90FDB))[0]
_SIN_POLY = tuple(map(fp32, (-1 / 6, 1 / 120, -1 / 5040, 1 / 362880)))
_COS_POLY = tuple(map(fp32, (-1 / 2, 1 / 24, -1 / 720, 1 / 40320)))


class CameraBankError(ValueError):
    """Malformed bank controls or an uncertifiable orientation bound."""


def _tick(value):
    if type(value) is not int or not 0 <= value <= MAX_CAMERA_TICK:
        raise CameraBankError("camera bank key must use a supported integer presentation tick")
    return value


def _phase(value):
    if type(value) is not int or not 0 <= value <= PHASE_MASK:
        raise CameraBankError("camera bank phase must be a canonical unsigned Q24 turn")
    return value


def q24(degrees):
    """Fold an exact authoring integer or binary64 ratio to one unsigned turn."""
    if type(degrees) is int:
        numerator, denominator = degrees, 1
    elif type(degrees) is float and isfinite(degrees):
        numerator, denominator = degrees.as_integer_ratio()
    else:
        raise CameraBankError("camera bank degrees must be a finite JSON number")
    cycle = 360 * denominator
    return round(Fraction((numerator % cycle) * PHASE_TURN, cycle)) & PHASE_MASK


def shortest_delta(before, after):
    """Signed packed arc; the quantized antipode needs a direction-defining key."""
    residue = (_phase(after) - _phase(before)) & PHASE_MASK
    if residue == HALF_TURN:
        raise CameraBankError("camera bank has an ambiguous half-turn; add an intermediate key")
    return residue if residue < HALF_TURN else residue - PHASE_TURN


@dataclass(frozen=True)
class BankKey:
    tick: int
    phase: int

    def __post_init__(self):
        _tick(self.tick)
        _phase(self.phase)


@dataclass(frozen=True)
class BankTrack:
    """One typed shot's immutable, canonical packed controls, not a global clock."""

    start_tick: int
    end_tick: int
    keys: tuple[BankKey, ...]

    def __post_init__(self):
        if (_tick(self.start_tick) >= _tick(self.end_tick) or
                type(self.keys) is not tuple or len(self.keys) < 2 or
                any(type(key) is not BankKey for key in self.keys) or
                self.keys[0].tick != self.start_tick or self.keys[-1].tick != self.end_tick):
            raise CameraBankError("camera bank keys must anchor the shot start and end")
        for before, after in pairwise(self.keys):
            if before.tick >= after.tick:
                raise CameraBankError("camera bank key ticks must be strictly increasing")
            shortest_delta(before.phase, after.phase)

    @classmethod
    def from_authored(cls, raw, start_tick, end_tick):
        # The outer v2 scene decoder must retain/reject duplicate JSON fields
        # before constructing this mapping; dicts cannot carry duplicates.
        if type(raw) is not dict or set(raw) != {"keys"} or type(raw["keys"]) is not list:
            raise CameraBankError("camera bank track requires exactly a keys array")
        keys = []
        for raw_key in raw["keys"]:
            if type(raw_key) is not dict or set(raw_key) != {"tick", "degrees"}:
                raise CameraBankError("camera bank key requires exactly tick and degrees")
            keys.append(BankKey(raw_key["tick"], q24(raw_key["degrees"])))
        return cls(start_tick, end_tick, tuple(keys))

    def phase_at(self, local_tick):
        """Use the caller's already-selected local presentation tick, never action time."""
        local_tick = _tick(local_tick)
        if local_tick <= self.start_tick:
            return self.keys[0].phase
        if local_tick >= self.end_tick:
            return self.keys[-1].phase
        right = bisect_left(self.keys, local_tick, key=attrgetter("tick"))
        after = self.keys[right]
        if local_tick == after.tick:
            return after.phase
        before = self.keys[right - 1]
        alpha = min(1., fp32(fp32(local_tick - before.tick) / fp32(after.tick - before.tick)))
        step = round(fp32(shortest_delta(before.phase, after.phase) * alpha))
        return (before.phase + step) & PHASE_MASK


def segment_step_bounds(before, after, first_tick, last_tick):
    """Enclose signed, unwrapped GPU steps relative to this segment's first key.

    Endpoints are exact branches. In an interior with a nonzero delta both
    alpha and its product are normal: the smallest nonzero magnitude before
    rounding is bounded below by the inverse of the finite uint tick span.
    Applying modulo to the endpoints is *not* an interval through a wrap.
    """
    if not before.tick <= _tick(first_tick) <= _tick(last_tick) <= after.tick or before.tick >= after.tick:
        raise CameraBankError("camera bank bound crosses its selected key segment")
    delta = shortest_delta(before.phase, after.phase)
    magnitude = abs(delta)
    span = after.tick - before.tick

    def bound(tick, error):
        if tick == before.tick:
            return 0
        if tick == after.tick:
            return magnitude
        alpha = min(Fraction(1), Fraction(tick - before.tick, span) * (1 + error * _ALPHA_ROUNDOFF))
        result = round(magnitude * alpha * (1 + error * _UNIT_ROUNDOFF))
        # The actual saturated alpha never exceeds 1. Its binary32 product
        # with the exactly representable magnitude cannot round above that
        # same representable endpoint.
        return min(magnitude, result)

    lo, hi = bound(first_tick, -1), bound(last_tick, 1)
    return (lo, hi) if delta >= 0 else (-hi, -lo)


def _horner(z, coefficients):
    value = coefficients[-1]
    for coefficient in reversed(coefficients[:-1]):
        value = fp32(coefficient + fp32(z * value))
    return fp32(1. + fp32(z * value))


def phase_sin_cos(phase):
    """Nominal ordered binary32 pair, with integer octant folding and no libm."""
    phase = _phase(phase)
    quadrant, local = divmod(phase, QUARTER_TURN)
    if local > QUARTER_TURN // 2:
        local -= QUARTER_TURN
        quadrant = (quadrant + 1) & 3
    x = fp32(local * _TAU_PER_PHASE)
    z = fp32(x * x)
    sine = fp32(x * _horner(z, _SIN_POLY))
    cosine = _horner(z, _COS_POLY)
    return ((sine, cosine), (cosine, -sine), (-sine, -cosine), (-cosine, sine))[quadrant]


def _ratio(value):
    if type(value) is int or type(value) is Fraction or (type(value) is float and isfinite(value)):
        return Fraction(value)
    raise CameraBankError("camera bank projection requires finite numeric bounds")


def _positive_interval(interval):
    low, high = map(_ratio, interval)
    if not 0 < low <= high:
        raise CameraBankError("camera bank projection requires positive ordered lens bounds")
    return low, high


def _sqrt_upper(value):
    # Bound sqrt on a dyadic mesh using integer arithmetic, so final rejection
    # does not depend on host sqrt/hypot or rounding at the budget boundary.
    scale = 1 << 55
    scaled = value.numerator * scale * scale
    root = isqrt(scaled // value.denominator)
    if root * root * value.denominator != scaled:
        root += 1
    return Fraction(root, scale)


def orientation_error_sq_1080p(extent, tangent_range, aspect_range, axes_error):
    """Squared upper bound in 1080p-equivalent pixels for the final consumer axes.

    The caller must supply outward lens bounds and Euclidean errors for final
    F/R/U against the same orthonormal nominal camera, at a matched eye. This
    bounds oriented reprojection, not visibility, translation, or other rays.
    """
    width, height = extent
    if type(width) is not int or type(height) is not int or min(width, height) < 1:
        raise CameraBankError("camera bank projection requires a validated positive raster")
    t_min, t_max = _positive_interval(tangent_range)
    a_min, a_max = _positive_interval(aspect_range)
    e_forward, e_right, e_up = map(_ratio, axes_error)
    if min(e_forward, e_right, e_up) < 0:
        raise CameraBankError("camera bank axis errors must be nonnegative")
    tx_min, tx_max = t_min * a_min, t_max * a_max
    ray_length = _sqrt_upper(1 + tx_max * tx_max + t_max * t_max)
    denominator = 1 - ray_length * e_forward
    if denominator <= 0:
        raise CameraBankError("camera bank projection has no positive lower forward depth")
    x = width * ray_length * (e_right + tx_max * e_forward) / (2 * tx_min * denominator)
    y = height * ray_length * (e_up + t_max * e_forward) / (2 * t_min * denominator)
    return Fraction(1080, height)**2 * (x * x + y * y)


def certify_orientation(extent, tangent_range, aspect_range, axes_error):
    """Reject a bank whose supplied final consumed-axis errors exceed R2/R3's reserve."""
    error = orientation_error_sq_1080p(extent, tangent_range, aspect_range, axes_error)
    if error > ORIENTATION_BUDGET_1080P**2:
        raise CameraBankError("camera bank exceeds the final 1080p-equivalent orientation error reserve")
    return error


def _cross_f32(left, right):
    return tuple(fp32(fp32(left[j] * right[k]) - fp32(left[k] * right[j]))
                 for j, k in ((1, 2), (2, 0), (0, 1)))


def _reciprocal_sqrt(value):
    return fp32(1. / sqrt(value))


def _unit_f32(vector):
    x, y, z = (fp32(value * value) for value in vector)
    length_sq = fp32(fp32(x + y) + z)
    if not isfinite(length_sq) or length_sq <= 0.:
        raise CameraBankError("camera bank basis cannot normalize")
    reciprocal = _reciprocal_sqrt(length_sq)
    return tuple(fp32(value * reciprocal) for value in vector)


def _camera_axes_f32(eye, target, reference_up):
    eye, target, reference_up = map(vec32, (eye, target, reference_up))
    forward = _unit_f32(tuple(fp32(b - a) for a, b in zip(eye, target, strict=True)))
    right = _unit_f32(_cross_f32(forward, reference_up))
    return forward, right, _unit_f32(_cross_f32(right, forward))


def prepared_bank_up(eye, target, reference_up, phase):
    """Nominal ordered binary32 helper for the unchanged prepared up slot.

    Receives the stock, already-selected/blended eye and target, and the
    incoming shot's packed reference up. No branch returns raw up at zero.
    Inputs must already belong to a certified camera; a finite answer here
    neither admits a scene nor bounds GPU rsqrt or FTZ.
    """
    sine, cosine = phase_sin_cos(phase)
    _, right, up = _camera_axes_f32(eye, target, reference_up)
    return tuple(fp32(fp32(cosine * u) + fp32(sine * r))
                 for r, u in zip(right, up, strict=True))


def nominal_consumed_bank_axes(eye, target, reference_up, phase):
    """Point model: prepared up is narrowed/stored, then stock raster rebuilds F/R/U.

    Separate multiplies/adds with rounded rsqrt are a nominal replay, not an
    envelope of every primary-shader implementation. Admission still needs
    outward final-axis errors accounting for the actual prepared and primary
    arithmetic over all reachable local ticks.
    """
    stored_up = prepared_bank_up(eye, target, reference_up, phase)
    return _camera_axes_f32(eye, target, stored_up)
