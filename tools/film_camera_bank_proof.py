"""Outward, same-pose reprojection certificate for the scoped Common bank path.

The caller supplies paired exact-real/actual boxes *after* selecting and
blending the effective shot, an unwrapped Q24 window, and the authoritative
raster and outward stock lens limits. This proves an already bounded window;
it does not select clips, admit a package, or authorize native execution.
"""

from dataclasses import dataclass
from fractions import Fraction
from functools import lru_cache
from math import factorial, isqrt

import film_camera_bank as bank


_U = Fraction(1, 1 << 24)
_NORMAL = Fraction(1, 1 << 126)
_MAX_FINITE = Fraction(((1 << 24) - 1) << 104)
_RSQ_REL = Fraction(1, 1 << 21)
# D3D 11.3 arithmetic rules §3.1.3.2 and rsq §22.10.19:
# https://microsoft.github.io/DirectX-Specs/d3d/archive/D3D11_3_FunctionalSpec.htm
# A positive three-square dot costs at most one mul and two rounded adds
# on any term, under any serial order used to bound the fused dot.
_DOT_REL = (1 + _U)**3 - 1
# Each of the 5 operations can incur subnormal loss < NORMAL before the
# remaining (at most two) normal rounding gains; 5*(1+U)**2 < 6.
_DOT_FTZ = 6 * _NORMAL
# Exact interval endpoints on an outward dyadic mesh below binary32's
# subnormal grid. This bounds proof work, not authored values.
_GRID = 1 << 160


def _floor(value):
    return Fraction(value.numerator * _GRID // value.denominator, _GRID)


def _ceil(value):
    return -_floor(-value)


def _sqrt_bounds(value):
    scaled = value.numerator * _GRID**2
    root = isqrt(scaled // value.denominator)
    low = Fraction(root, _GRID)
    high = low if root**2 * value.denominator == scaled else Fraction(root + 1, _GRID)
    return low, high


@dataclass(frozen=True)
class _Range:
    low: Fraction
    high: Fraction

    @property
    def magnitude(self):
        return max(abs(self.low), abs(self.high))

    @property
    def least_abs(self):
        return max(self.low, -self.high, 0)

    def widen(self, amount):
        return _Range(self.low - amount, self.high + amount)

    def add(self, other):
        return _Range(self.low + other.low, self.high + other.high)

    def multiply(self, other):
        products = (self.low * other.low, self.low * other.high,
                    self.high * other.low, self.high * other.high)
        return _Range(_floor(min(products)), _ceil(max(products)))

    def square(self):
        return _Range(self.least_abs**2, self.magnitude**2)

    def unit_component(self):
        low, high = max(self.low, -1), min(self.high, 1)
        if low > high:
            raise bank.CameraBankError("camera bank ideal unit component is inconsistent")
        return _Range(low, high)


@dataclass(frozen=True)
class CameraLane:
    """A nominal range and |implemented - nominal| bound at the same tick.

    The caller must establish the paired error from actual effective operands
    over the whole selected window; a range inferred from samples is not that
    proof. Exact fixed packed controls use equal endpoints and zero error.
    """

    low: Fraction
    high: Fraction
    error: Fraction = Fraction(0)

    def __post_init__(self):
        lo, hi, error = map(bank._ratio, (self.low, self.high, self.error))
        if lo > hi or error < 0:
            raise bank.CameraBankError("camera bank requires ordered finite lane/error bounds")
        object.__setattr__(self, "low", _floor(lo))
        object.__setattr__(self, "high", _ceil(hi))
        object.__setattr__(self, "error", _ceil(error))

    @classmethod
    def fixed(cls, value):
        return cls(value, value)

    @property
    def ideal(self):
        return _Range(self.low, self.high)

    @property
    def actual(self):
        return self.ideal.widen(self.error)

    def _ftz(self):
        loss = _ftz_loss(self.actual)
        return self if not loss else CameraLane(self.low, self.high, self.error + loss)

    def _negate(self):
        return CameraLane(-self.high, -self.low, self.error)

    def _clip_unit(self):
        nominal = self.ideal.unit_component()
        return CameraLane(nominal.low, nominal.high, self.error)


def _ftz_loss(values):
    return min(values.magnitude, _NORMAL) if values.least_abs < _NORMAL else Fraction(0)


def _with_rounding(nominal, error):
    actual = nominal.widen(error)
    roundoff = actual.magnitude * _U
    if actual.magnitude + roundoff > _MAX_FINITE:
        raise bank.CameraBankError("camera bank arithmetic can overflow binary32")
    return CameraLane(nominal.low, nominal.high,
                      error + roundoff + _ftz_loss(actual.widen(roundoff)))


def _add(a, b):
    a, b = a._ftz(), b._ftz()
    return _with_rounding(a.ideal.add(b.ideal), a.error + b.error)


def _mul(a, b):
    a, b = a._ftz(), b._ftz()
    # Both terms are paired against their ideal value at the same tick.
    error = a.ideal.magnitude*b.error + b.ideal.magnitude*a.error + a.error*b.error
    return _with_rounding(a.ideal.multiply(b.ideal), error)


def _square(a):
    a = a._ftz()
    return _with_rounding(a.ideal.square(), (2*a.ideal.magnitude + a.error)*a.error)


def _vector(components):
    result = tuple(components)
    if len(result) != 3 or any(type(c) is not CameraLane for c in result):
        raise bank.CameraBankError("camera bank requires three paired component bounds")
    if any(c.actual.magnitude > _MAX_FINITE for c in result):
        raise bank.CameraBankError("camera bank input exceeds finite binary32")
    return result


def effective_forward(eye, target):
    """Bound the selected target-eye subtraction; retain exact zero lanes.

    An upstream resolver may take a sharper correlation-aware difference
    instead, provided its paired lane error includes the actual subtraction.
    """
    return tuple(_add(t, e._negate()) for e, t in zip(_vector(eye), _vector(target), strict=True))


def _cross(a, b):
    # Covers either subtraction ordering and the contracted primary form:
    # product/sum error about the exact perturbed expression is no smaller
    # than a fused implementation's allowed worst serial evaluation.
    return tuple(_add(_mul(a[j], b[k]), _mul(a[k], b[j])._negate())
                 for j, k in ((1, 2), (2, 0), (0, 1)))


def _length_bounds(boxes):
    squares = tuple(box.square() for box in boxes)
    return (_sqrt_bounds(sum(box.low for box in squares))[0],
            _sqrt_bounds(sum(box.high for box in squares))[1])


def _unit(values, stage, *, exact_unit=False):
    # Envelope the operands at dot entry. A backend can either flush or
    # preserve each subnormal; keep any different multiply-after-rsq input
    # loss explicit below rather than assuming it agrees with the dot.
    mul_input_loss = tuple(_ftz_loss(v.actual) for v in values)
    values = tuple(v._ftz() for v in values)
    nominal_low, nominal_high = ((Fraction(1), Fraction(1)) if exact_unit else
                                 _length_bounds(v.ideal for v in values))
    _, distance = _sqrt_bounds(sum(v.error**2 for v in values))
    box_low, box_high = _length_bounds(v.actual for v in values)
    real_low = max(nominal_low - distance, box_low)
    real_high = min(nominal_high + distance, box_high)
    dot_low = real_low**2 * (1 - _DOT_REL) - _DOT_FTZ
    dot_high = real_high**2 * (1 + _DOT_REL) + _DOT_FTZ
    if not (0 < nominal_low and 0 < real_low <= real_high and
            _NORMAL <= dot_low <= dot_high <= _MAX_FINITE):
        raise bank.CameraBankError(f"camera bank cannot certify {stage} normalization")

    dot_error = _DOT_REL + _DOT_FTZ / real_low**2
    reciprocal_low = 1 / _sqrt_bounds(1 + dot_error)[1]
    reciprocal_high = 1 / _sqrt_bounds(1 - dot_error)[0]
    arithmetic_error = max((1 + _RSQ_REL)*(1 + _U)*reciprocal_high - 1,
                           1 - (1 - _RSQ_REL)*(1 - _U)*reciprocal_low)
    output = []
    inv_l = _Range(1 / nominal_high, 1 / nominal_low)
    magnitudes = tuple(v.actual.magnitude for v in values)
    for i, value in enumerate(values):
        nominal = value.ideal if exact_unit else value.ideal.multiply(inv_l).unit_component()
        if magnitudes[i] == 0:
            output.append(CameraLane.fixed(0))
            continue
        # Apply the derivative of normalize_i along the straight segment from
        # each ideal v to its matched v+dv. All points stay in the actual box
        # with length >= real_low. The diagonal is sum(other unit lanes^2)/L;
        # that is identically zero when only this one axis can be nonzero.
        other = tuple(j for j in range(3) if j != i)
        diagonal = min(1, sum(magnitudes[j]**2 for j in other) / real_low**2)
        off_diagonal = sum(values[j].error *
                           min(Fraction(1, 2), magnitudes[i]*magnitudes[j] / real_low**2)
                           for j in other)
        derivative = (diagonal*value.error + off_diagonal) / real_low
        # A second valid enclosure sometimes wins for diffused wider boxes.
        vector_change = (value.error + value.ideal.magnitude * distance / nominal_low) / real_low
        normalized_bound = min(1, magnitudes[i] / real_low)
        separate_input = mul_input_loss[i] * (1 + arithmetic_error) / real_low
        error = (min(derivative, vector_change) + normalized_bound * arithmetic_error +
                 separate_input + _NORMAL)
        output.append(CameraLane(nominal.low, nominal.high, error))
    return tuple(output)


def _atan_reciprocal_bounds(divisor, terms):
    terms_sum = sum(Fraction((-1)**k, (2*k+1)*divisor**(2*k+1)) for k in range(terms))
    next_sum = terms_sum + Fraction((-1)**terms, (2*terms+1)*divisor**(2*terms+1))
    return _Range(min(terms_sum, next_sum), max(terms_sum, next_sum))


def _tau_range():
    five, other = _atan_reciprocal_bounds(5, 24), _atan_reciprocal_bounds(239, 8)
    # Twice Machin's pi identity, bounded by alternating series.
    return _Range(_floor(32*five.low - 8*other.high), _ceil(32*five.high - 8*other.low))


_TAU = _tau_range()
_ZERO = CameraLane.fixed(0)
_ONE = CameraLane.fixed(1)


@dataclass(frozen=True)
class PhaseBand:
    """Closed *unwrapped* nominal Q24 range plus maximum same-tick step error."""

    low: Fraction
    high: Fraction
    error_quanta: Fraction = Fraction(0)

    def __post_init__(self):
        low, high, error = map(bank._ratio, (self.low, self.high, self.error_quanta))
        if low > high or error < 0:
            raise bank.CameraBankError("camera bank requires an ordered phase/error range")
        object.__setattr__(self, "low", low)
        object.__setattr__(self, "high", high)
        object.__setattr__(self, "error_quanta", error)

    @classmethod
    def fixed(cls, phase):
        phase = bank._phase(phase)
        return cls(phase, phase)

    @classmethod
    def segment(cls, before, after, first_tick, last_tick):
        # Shared signed domain checks (including exact anchors and half-turn).
        bank.segment_step_bounds(before, after, first_tick, last_tick)
        delta = bank.shortest_delta(before.phase, after.phase)
        span = after.tick - before.tick
        phases = [before.phase + Fraction(delta*(tick-before.tick), span)
                  for tick in (first_tick, last_tick)]
        first_middle = max(first_tick, before.tick + 1)
        last_middle = min(last_tick, after.tick - 1)
        error = Fraction(0)
        if delta and first_middle <= last_middle:
            alpha = Fraction(last_middle - before.tick, span)
            gain = (1 + bank._ALPHA_ROUNDOFF)*(1 + _U) - 1
            error = min(abs(delta), abs(delta)*alpha*gain + Fraction(1, 2))
        return cls(*sorted(phases), error)


def _fold(phase):
    quadrant, local = divmod(phase, bank.QUARTER_TURN)
    if local > bank.QUARTER_TURN // 2:
        local -= bank.QUARTER_TURN
        quadrant += 1
    return int(quadrant) & 3, local


def _circle(quadrant, sine, cosine):
    return ((sine, cosine), (cosine, sine._negate()),
            (sine._negate(), cosine._negate()), (cosine._negate(), sine))[quadrant]


def _polynomial(x, z, coefficients, mul, add, one):
    tail = coefficients[-1]
    for coefficient in reversed(coefficients[:-1]):
        tail = add(coefficient, mul(z, tail))
    value = add(one, mul(z, tail))
    return value if x is None else mul(x, value)


_SIN = tuple(Fraction((-1)**i, factorial(2*i+1)) for i in range(1, 5))
_COS = tuple(Fraction((-1)**i, factorial(2*i)) for i in range(1, 5))


def _point_range(value):
    return _Range(value, value)


@lru_cache(maxsize=1)
def _trig_error():
    folded_max = _TAU.high / 8
    nominal_x = _Range(-folded_max, folded_max)
    ratio = _Range(_TAU.low / bank.PHASE_TURN, _TAU.high / bank.PHASE_TURN)
    x_error = (bank.QUARTER_TURN // 2) * max(abs(bank._ratio(bank._TAU_PER_PHASE) - q)
                                            for q in (ratio.low, ratio.high))
    x = _with_rounding(nominal_x, x_error)
    z = _square(x)

    def poly(simd_values, rationals, odd, remainder_power):
        terms = tuple(CameraLane(c, c, abs(c - bank._ratio(b)))
                      for b, c in zip(simd_values, rationals, strict=True))
        bound = _polynomial(x if odd else None, z, terms, _mul, _add, _ONE)
        return bound.error + folded_max**remainder_power / factorial(remainder_power)

    return (poly(bank._SIN_POLY, _SIN, True, 11),
            poly(bank._COS_POLY, _COS, False, 10))


def _nominal_sc(phase):
    quadrant, local = _fold(phase)
    x = _TAU.multiply(_point_range(local / bank.PHASE_TURN))
    z = x.square()

    def poly(coeffs, odd, power):
        v = _polynomial(x if odd else None, z, tuple(map(_point_range, coeffs)),
                        _Range.multiply, _Range.add, _point_range(Fraction(1)))
        bound = v.widen(x.magnitude**power / factorial(power)).unit_component()
        return CameraLane(bound.low, bound.high)

    return _circle(quadrant, poly(_SIN, True, 11), poly(_COS, False, 10))


def _phase_lanes(phase):
    if type(phase) is not PhaseBand:
        raise bank.CameraBankError("camera bank requires a paired unwrapped phase window")
    if phase.low == phase.high and not phase.error_quanta and phase.low % bank.QUARTER_TURN == 0:
        # Exact cardinal dispatch: local zero, so both CPU and HLSL produce
        # an exact 0/1 pair; retain structural zeros for this selected pose.
        return _circle(_fold(phase.low)[0], _ZERO, _ONE)
    sine, cosine = _nominal_sc((phase.low + phase.high)/2)
    # sin and cos are 1-Lipschitz in radians. Movement widens the nominal
    # range, not the paired error. Phase interpolation error widens both
    # execution routes about that same nominal value, even across a wrap.
    radians_per_quantum = _TAU.high / bank.PHASE_TURN
    movement = (phase.high - phase.low)/2 * radians_per_quantum
    phase_error = phase.error_quanta * radians_per_quantum
    # Folding swaps the two different polynomial errors at quadrant edges.
    worst_poly_error = max(_trig_error())

    def affected(value):
        bound = value.ideal.widen(movement).unit_component()
        return CameraLane(bound.low, bound.high, worst_poly_error + phase_error)

    return affected(sine), affected(cosine)


@dataclass(frozen=True)
class BankFrameBound:
    axis_errors: tuple[Fraction, Fraction, Fraction]
    orientation_error_sq_1080p: Fraction


def certify_bank_frame(extent, tangent_range, aspect_range, forward, reference_up, phase):
    """Prove both prepared and final raster axes for the selected pose range.

    `forward` includes the *effective* stock target-eye operation's error.
    `reference_up` is the incoming shot's actual packed axis, not a blended
    axis or a special right reference. The raster/lens bounds must come from
    the matched, separately validated actual output, not bank-track metadata.
    If no witness can be certified on a wide input box, subdivide upstream;
    reaching a still-uncertifiable pose is fail-closed, not a runtime fallback.
    """
    forward, reference_up = _vector(forward), _vector(reference_up)
    # Both shader stages independently normalize their physical forward.
    # The same bound covers both, but their operation errors need not agree.
    f = _unit(forward, "forward")
    r = _unit(_cross(f, reference_up), "prepared right")
    # These crosses are exactly unit length on the common *nominal* frame.
    # Errors are carried separately; the actual norm is still checked.
    up = _unit(tuple(v._clip_unit() for v in _cross(r, f)), "prepared up", exact_unit=True)
    sine, cosine = _phase_lanes(phase)
    stored = tuple(_add(_mul(cosine, u), _mul(sine, q))._clip_unit()
                   for u, q in zip(up, r, strict=True))
    final_right = _unit(tuple(v._clip_unit() for v in _cross(f, stored)),
                        "consumed right", exact_unit=True)
    final_up = _unit(tuple(v._clip_unit() for v in _cross(final_right, f)),
                     "consumed up", exact_unit=True)
    axes = tuple(_sqrt_bounds(sum(v.error**2 for v in axis))[1]
                 for axis in (f, final_right, final_up))
    budget = bank.certify_orientation(extent, tangent_range, aspect_range, axes)
    return BankFrameBound(axes, budget)
