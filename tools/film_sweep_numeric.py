"""Exact authoring arithmetic for portable swept-bound certificates.

This module supplies numeric primitives, not an affine or ray certificate.
Its results do not affect runtime admission or serialized bounds by themselves.
"""
from dataclasses import dataclass
from fractions import Fraction
from math import isqrt
import struct


def _pow2(exponent):
    return Fraction(1 << exponent) if exponent >= 0 else Fraction(1, 1 << -exponent)


def _log2_floor(value):
    # value>0: bit lengths give either the answer or exactly one more.
    n,d=value.numerator,value.denominator
    e=n.bit_length()-d.bit_length()
    return e-(value < _pow2(e))


def _integer(value, rounding):
    k,remainder=divmod(value.numerator,value.denominator)
    if rounding == "down":
        return k
    if rounding == "up":
        return k+bool(remainder)
    return k+(2*remainder > value.denominator or
              (2*remainder == value.denominator and bool(k & 1)))


def _dyadic(value, rounding):
    if not value:
        return Fraction(0)
    if value.denominator.bit_count() == 1 and abs(value.numerator).bit_length() <= 128:
        return value
    step=_pow2(_log2_floor(abs(value))-127)
    return _integer(value/step,rounding)*step


def rn_binary64(value):
    """Round an exact rational to finite binary64 RN-even; return it exactly.

    Use this for the established BVH center, axis extent and sort key. These
    operations could compare differently at ties if performed as exact-real
    instead of reproducing each separate binary64 rounding.
    """
    value=Fraction(value)
    if not value:
        return value
    step=_pow2(max(-1074,_log2_floor(abs(value))-52))
    rounded=_integer(value/step,"nearest")*step
    if abs(rounded)>((1<<53)-1)*_pow2(971):
        raise ValueError("nonfinite portable binary64 result")
    return rounded


def f32_bits(value, rounding="nearest"):
    """Narrow exact rational directly to finite IEEE binary32 (no binary64 cast).

    Directed bound endpoints normalize zero by construction. Nonzero values
    that round to zero also return the canonical zero used by the bound table.
    """
    value=Fraction(value)
    if rounding not in ("nearest", "down", "up"):
        raise ValueError("unknown binary32 rounding direction")
    if not value:
        return 0
    negative=value<0
    if negative:
        value=-value
        if rounding != "nearest":
            rounding="up" if rounding=="down" else "down"
    exponent=max(-126,_log2_floor(value))
    if exponent > 127:
        raise ValueError("nonfinite portable binary32 bound")
    significand=_integer(value/_pow2(exponent-23),rounding)
    if significand == 1 << 24:
        significand >>= 1
        exponent += 1
    if exponent > 127:
        raise ValueError("nonfinite portable binary32 bound")
    if not significand:
        return 0
    if exponent == -126 and significand < 1 << 23:
        magnitude=significand
    else:
        magnitude=((exponent+127) << 23) | (significand-(1 << 23))
    return (int(negative) << 31) | magnitude


def f32_rational(bits):
    """Decode one packed binary32 coefficient as its exact rational."""
    if not 0 <= bits < 1 << 32:
        raise ValueError("outside binary32 encoding")
    bias=(bits >> 23) & 255
    if bias == 255:
        raise ValueError("nonfinite portable binary32 value")
    sig=(bits & ((1 << 23)-1)) | ((1 << 23) if bias else 0)
    return (-1 if bits >> 31 else 1)*sig*_pow2((bias or 1)-150)


def stored_f32(value, rounding):
    # binary32 -> Python float is exact; only the integer path does rounding.
    return struct.unpack("<f",struct.pack("<I",f32_bits(value,rounding)))[0]


@dataclass(frozen=True)
class Interval:
    """Closed interval with outward 128-significand-bit dyadic endpoints."""
    low: Fraction
    high: Fraction

    def __post_init__(self):
        low,high=Fraction(self.low),Fraction(self.high)
        if low > high:
            raise ValueError("inverted portable certificate interval")
        object.__setattr__(self,"low",_dyadic(low,"down"))
        object.__setattr__(self,"high",_dyadic(high,"up"))

    @classmethod
    def point(cls,value):
        return cls(value,value)

    def __add__(self,other):
        return Interval(self.low+other.low,self.high+other.high)

    def __sub__(self,other):
        return Interval(self.low-other.high,self.high-other.low)

    def __mul__(self,other):
        corners=tuple(a*b for a in (self.low,self.high) for b in (other.low,other.high))
        return Interval(min(corners),max(corners))

    def __truediv__(self,other):
        if other.low <= 0 <= other.high:
            raise ValueError("portable certificate divisor includes zero")
        corners=tuple(a/b for a in (self.low,self.high) for b in (other.low,other.high))
        return Interval(min(corners),max(corners))

    def sqrt(self):
        if self.low < 0:
            raise ValueError("portable certificate square root includes negatives")
        return Interval(_sqrt_endpoint(self.low,False),_sqrt_endpoint(self.high,True))

    def magnitude(self):
        return max(abs(self.low),abs(self.high))


def _sqrt_endpoint(value, upper):
    if not value:
        return Fraction(0)
    step=_pow2(_log2_floor(value)//2-127)
    grid=value/(step*step)
    root=isqrt(grid.numerator//grid.denominator)
    if upper and root*root*grid.denominator != grid.numerator:
        root+=1
    return root*step
