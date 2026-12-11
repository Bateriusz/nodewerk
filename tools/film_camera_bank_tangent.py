"""Isolated tangent arithmetic for the opt-in prepared Common bank primary.

This is not a new lens parameter or a substitute for authenticating the
actual scheduled shader. The stock Tan operation remains unqualified by
this helper. Callers must verify the bank primary before using the bounds.
"""

from dataclasses import dataclass
from fractions import Fraction
from math import factorial
import struct

import film_camera_bank as bank
import film_camera_bank_proof as proof
from film_wire_numeric import fp32


_FOV_SCALE_BITS = 0x3C0EFA35
_FOV_SCALE = Fraction(struct.unpack("<f",struct.pack("<I",_FOV_SCALE_BITS))[0])
# D3D 11.3 §3.1.3.2: unfused reciprocal has 1 ULP, unfused multiply
# has .5 ULP. A direct divide must be no worse than the two-step form.
# We model the normal range here and reject FTZ/overflow separately.
_DIV_ERROR = (1 + 2*proof._U)*(1 + proof._U) - 1
# For a finite binary32 uv, the closest values to .5 lie 2^-25 below
# or 2^-24 above. Multiplication by 2 is exact near .5, so a nonzero
# (2*uv-1) has magnitude >= 2^-24, or is nowhere near cancellation.
_UV_NONZERO = Fraction(1,1 << 24)


def _require_packed(fov):
    fov = bank._ratio(fov)
    if not 0 < fov < 180 or fp32(float(fov)) != fov:
        raise bank.CameraBankError("camera bank tangent requires the selected packed positive FOV below 180 degrees")
    return fov


def _fold(fov):
    high = fov > 90
    # In the upper half both packed operands are within a factor two;
    # Sterbenz gives the exact difference in binary32.
    return high,180-fov if high else fov


def nominal_bank_tangent(fov):
    """Nominal ordered binary32 replay, without admission or driver claims."""
    high,folded = _fold(_require_packed(fov))
    x = fp32(float(folded*_FOV_SCALE))
    z = fp32(x*x)
    sine = fp32(x*bank._horner(z,bank._SIN_POLY))
    cosine = bank._horner(z,bank._COS_POLY)
    if not sine > 0 or not cosine > 0:
        raise bank.CameraBankError("camera bank tangent denominator cannot be evaluated")
    return fp32(cosine/sine if high else sine/cosine)


def _angle(folded):
    # The ideal folded radian conversion uses Machin's enclosure for pi.
    # The paired actual interval additionally covers the exact f32 constant
    # and multiply and input/output FTZ. No clamp at mathematical pi/4.
    ideal = proof._Range(folded*proof._TAU.low/720,
                         folded*proof._TAU.high/720)
    theta = folded*_FOV_SCALE
    input_loss = proof._ftz_loss(proof._Range(folded,folded))*_FOV_SCALE
    return proof._with_rounding(ideal,max(abs(theta-ideal.low),abs(theta-ideal.high))+input_loss)


def _terms(ideal,encoded):
    return tuple(proof.CameraLane(a,a,abs(a-Fraction(b))) for a,b in zip(ideal,encoded,strict=True))


def _trig_ranges(angle):
    z = proof._square(angle)
    radius = max(angle.ideal.magnitude,angle.actual.magnitude)
    # The first omitted term bounds the respective decreasing alternating
    # remainder both at the ideal and at the actual rounded folded operand.
    # This includes the positive overshoot of true pi/4 at a 90 degree FOV.
    if not radius < 1:
        raise bank.CameraBankError("camera bank folded angle is outside the proved polynomial range")

    def interval(x,ideal_coeff,encoded_coeff,order):
        paired = proof._polynomial(x,z,_terms(ideal_coeff,encoded_coeff),proof._mul,
                                   proof._add,proof._ONE)
        return paired.actual.widen(radius**order/factorial(order))

    sine = interval(angle,proof._SIN,bank._SIN_POLY,11)
    cosine = interval(None,proof._COS,bank._COS_POLY,10)
    return sine,cosine


def _quotient(numerator,denominator):
    if min(numerator.low,denominator.low) < proof._NORMAL:
        raise bank.CameraBankError("camera bank tangent numerator or denominator is not provably normal and positive")
    reciprocal = (1/denominator.high,1/denominator.low)
    if not (proof._NORMAL <= reciprocal[0]*(1-2*proof._U) and
            reciprocal[1]*(1+2*proof._U) <= proof._MAX_FINITE):
        raise bank.CameraBankError("camera bank tangent reciprocal can flush or overflow")
    lower = proof._floor(numerator.low*(1-_DIV_ERROR)/denominator.high)
    upper = proof._ceil(numerator.high*(1+_DIV_ERROR)/denominator.low)
    if not proof._NORMAL <= lower <= upper <= proof._MAX_FINITE:
        raise bank.CameraBankError("camera bank tangent can flush or overflow")
    return lower,upper


@dataclass(frozen=True)
class TangentCertificate:
    tangent_range: tuple[Fraction,Fraction]
    folded_radians: tuple[Fraction,Fraction]


def certify_bank_tangent(fov, aspect_range):
    """Enclose the D1 helper and ensure the unchanged q-scale inputs survive.

    `fov` is the authoritative selected packed binary32 value. The aspect
    interval and actual shader order must be verified by the caller. The
    result covers the isolated helper/axis scales, not a complete oriented
    frame certificate. Still run that proof for the actual raster and basis.
    """
    high,folded = _fold(_require_packed(fov))
    angle = _angle(folded)
    sine,cosine = _trig_ranges(angle)
    tangent = _quotient(cosine,sine) if high else _quotient(sine,cosine)
    lo,hi = bank._positive_interval(aspect_range)
    # Stock q=(2*uv-1)*T*(aspect,-1). Verify its nonzero normal
    # coefficients and intermediate without requiring the exact center to
    # be nonzero. An unverifiable tiny lens is not normalized by fiat.
    minimum = _UV_NONZERO*tangent[0]*min(lo,1)*(1-proof._U)**2
    # In-frame jitter puts the exact uv in [0,1]. Allow rounded conversion
    # and divide to overshoot the upper edge before the three operations.
    max_uv_scale = 1+2*bank._ALPHA_ROUNDOFF
    maximum = max_uv_scale*tangent[1]*max(hi,1)*(1+proof._U)**3
    if not (proof._NORMAL <= minimum and maximum <= proof._MAX_FINITE):
        raise bank.CameraBankError("camera bank projected ray coefficient can flush or overflow")
    return TangentCertificate(tangent,(angle.actual.low,angle.actual.high))
