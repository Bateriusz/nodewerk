"""Bounded portable arithmetic for an isolated, original-clock Common cut.

This is source evidence, not graph admission, a package reader or a GPU test.
The companion Sunset witness pins its original data; do not treat a claimed
recipe or caller-supplied table as original just because it passes arithmetic.
"""
from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction
import math
import struct
from typing import NamedTuple

RANK_LIMIT = 2816
STRIPS = 64
MAX_BITS = 256
SLAB_WORK = 256
SELECTOR_WORK = 64
CANDIDATE_WORK = 4096
PIXEL_LIMIT = 4 << 20
TOP = Fraction(14, 5)
CROP = (7043627, 7058317)
EVENT = (81788928, 85983232)
SOURCE_ORIGIN = 784 * 8 * 1687


def source_q16(master: int) -> int:
    if type(master) is not int or not 0 <= master <= 0xffffffff // 147:
        raise ValueError("master clock is outside the checked u32 window")
    sample = SOURCE_ORIGIN + master * 147 // 160
    whole, rest = divmod(sample, 1687)
    value = whole * 8192 + rest * 8192 // 1687
    if value > 0xffffffff:
        raise ValueError("source q16 overflows u32")
    return value


def phase(master: int) -> float:
    if type(master) is not int or not CROP[0] <= master < CROP[1]:
        raise ValueError("master tick is outside the half-open source cut")
    delta = source_q16(master) - EVENT[0]
    if not 0 <= delta < (1 << 22):
        raise ValueError("q16 clock is outside the original event")
    return math.ldexp(float(delta), -22)


def f32(value: float) -> float:
    return struct.unpack("<f", struct.pack("<f", value))[0]


def fword(value: float) -> int:
    return struct.unpack("<I", struct.pack("<f", value))[0]


def fvalue(word: int) -> float:
    return struct.unpack("<f", struct.pack("<I", word))[0]


class Dyad(NamedTuple):
    m: int
    e: int


def dyad(word: int) -> Dyad:
    """Canonical +0 or positive, normal, finite IEEE binary32 bits."""
    if type(word) is not int or not 0 <= word < 0x7f800000:
        raise ValueError("invalid positive binary32 word")
    if word == 0:
        return Dyad(0, 0)
    exponent = word >> 23
    if exponent == 0:
        raise ValueError("subnormal binary32 word")
    return Dyad((1 << 23) | (word & 0x7fffff), exponent - 150)


def bounded(m: int) -> int:
    if m < 0 or m.bit_length() > MAX_BITS:
        raise ValueError("certificate integer crosses 256-bit cap")
    return m


def mul(a: int, b: int) -> int:
    if a.bit_length() + b.bit_length() > MAX_BITS + 1:
        raise ValueError("certificate multiply crosses 256-bit cap")
    return bounded(a * b)


def shifted(a: int, bits: int) -> int:
    if not 0 <= bits <= MAX_BITS or (a and a.bit_length() + bits > MAX_BITS):
        raise ValueError("certificate shift crosses 256-bit cap")
    return a << bits


def compare(a: Dyad, b: Dyad) -> int:
    if not a.m or not b.m:
        return int(bool(a.m)) - int(bool(b.m))
    at, bt = a.m.bit_length() + a.e, b.m.bit_length() + b.e
    if at != bt:
        return (at > bt) - (at < bt)
    e = min(a.e, b.e)
    am, bm = shifted(a.m, a.e-e), shifted(b.m, b.e-e)
    return (am > bm) - (am < bm)


def midpoint(a: Dyad, b: Dyad) -> Dyad:
    if not a.m:
        return Dyad(b.m, b.e-1)
    if not b.m:
        return Dyad(a.m, a.e-1)
    e = min(a.e,b.e)
    return Dyad(bounded(shifted(a.m, a.e-e) + shifted(b.m, b.e-e)), e-1)


def times8_pow8(x: Dyad) -> Dyad:
    p2 = mul(x.m, x.m)
    p4 = mul(p2, p2)
    return Dyad(mul(p4, p4), (x.e+3)*8)


def q_cube(q: int) -> Dyad:
    x = dyad(q)
    if q and not 0x39800000 <= q <= 0x47800000:
        raise ValueError("q is outside the certified radial domain")
    return Dyad(mul(mul(x.m, x.m), x.m), 3*x.e)


def in_cell(target: Dyad, low: Dyad, high: Dyad, word: int) -> bool:
    a, b = compare(low,target), compare(target,high)
    return a <= 0 and b <= 0 and ((a < 0 and b < 0) or not word&1)


def release_cell(q: int, word: int) -> float:
    """Verify supplied initial magnitude; restore the separate source B−.5 step."""
    target = q_cube(q)
    b = dyad(word)
    if q == 0:
        if word:
            raise ValueError("zero q needs the canonical zero release word")
    else:
        if not 0x3a800000 <= word <= 0x42000000:
            raise ValueError("release word outside verified normal interval")
        lo = times8_pow8(midpoint(dyad(word-1),b))
        hi = times8_pow8(midpoint(b,dyad(word+1)))
        if not in_cell(target,lo,hi,word):
            raise ValueError("incorrect nearest-even release word")
    return f32(-fvalue(word)-.5)


def release_word(q: int) -> int:
    """Build the candidate without libm, then pass it to the independent cell test."""
    target = q_cube(q)
    if q == 0:
        return 0
    lo, hi = 0x3a800000, 0x42000000
    for _ in range(32):
        if hi-lo == 1:
            turn = compare(target,times8_pow8(midpoint(dyad(lo),dyad(hi))))
            return lo if turn < 0 or (turn == 0 and not lo&1) else hi
        word = (lo+hi)//2
        if compare(times8_pow8(dyad(word)),target) <= 0:
            lo = word
        else:
            hi = word
    raise ValueError("release word search exceeded its fixed work bound")


@dataclass(frozen=True)
class Envelope:
    lo: tuple[float, float, float]
    hi: tuple[float, float, float]

    def validate(self) -> None:
        if (len(self.lo) != 3 or len(self.hi) != 3
                or any(not math.isfinite(a) or not math.isfinite(b) or not -256 <= a <= b <= 256
                       for a,b in zip(self.lo,self.hi,strict=True))):
            raise ValueError("invalid ordered finite proof envelope")

    def contains(self, inner: Envelope) -> bool:
        return all(a <= b <= c <= d for a,b,c,d in zip(
            self.lo,inner.lo,inner.hi,self.hi,strict=True))


def union(a: Envelope, b: Envelope) -> Envelope:
    a.validate()
    b.validate()
    return Envelope(tuple(map(min,a.lo,b.lo)), tuple(map(max,a.hi,b.hi)))


class Charge(NamedTuple):
    histogram: tuple[int, ...]
    horizons: int
    behind: int
    modeled: int
    remaining: int


def charge(static: tuple[Envelope, ...], prepared: tuple[Envelope, ...],
           *, strips: int = STRIPS, extra: int = 0, halo: int = 0) -> Charge:
    """Charge both possible packed routes; leaf rows are in the same rank order."""
    n = len(static)
    if (type(static) is not tuple or type(prepared) is not tuple
            or not 1 <= n == len(prepared) <= RANK_LIMIT
            or type(strips) is not int or not 1 <= strips <= STRIPS
            or type(halo) is not int or not 0 <= halo < strips
            or type(extra) is not int or not 0 <= extra <= PIXEL_LIMIT):
        raise ValueError("certificate precharge limit")
    diff = [0]*(strips+1)
    horizons = behind = 0
    for a,b in zip(static,prepared,strict=True):
        box = union(a,b)
        yl,zl = box.lo[1:]
        yh,zh = box.hi[1:]
        if yh < 0:
            behind += 1
            continue
        if yl <= 0:
            horizons += 1
            first,last = 0,strips-1
        else:
            f = Fraction
            slopes = (f(z)/f(y) for z in (zl,zh) for y in (yl,yh))
            sl = tuple(slopes)
            # Inclusive endpoints and a full adjacent strip each side. Using
            # exact dyadics here avoids inward host-division decisions.
            first = max(0,math.ceil(min(sl)*strips/TOP-2))
            last = min(strips-1,math.floor(max(sl)*strips/TOP+1))
        if first <= last:
            # A consumer evaluating a union of neighboring strip lists pays
            # once per distinct rank. Expand its contiguous coverage before
            # accumulating, never sum overlapping histogram entries.
            first = max(0, first - halo)
            last = min(strips - 1, last + halo)
            diff[first] += 1
            diff[last+1] -= 1
    count, histogram = 0, []
    for value in diff[:-1]:
        count += value
        histogram.append(count)
    # One sample, no lights/history/secondary rays. Charge unchanged static
    # per-object work and peak one-frame path; geometry-output extra is separate.
    modeled = (max(histogram)*CANDIDATE_WORK+(2*n-1)*SLAB_WORK
               + n*SELECTOR_WORK+n+1+16+extra)
    return Charge(tuple(histogram),horizons,behind,modeled,PIXEL_LIMIT-modeled)


def slab_excluded(bounds: Envelope, eye: Envelope, ray: Envelope) -> bool:
    """Offline only: packed XYZ intervals, round-to-nearest f32 sub then div.

    Caller must enclose all origins and normalized directions for the cell.
    Never use a host-double gap, an unsupported ray or a possible FTZ as
    evidence of a miss. No near/far clipping or occlusion discount.
    """
    tiny = 2.0**-126

    def normal_interval(lo, hi):
        return hi <= -tiny or lo >= tiny

    try:
        for box in (bounds, eye, ray):
            box.validate()
            if any(f32(x) != x or 0 < abs(x) < tiny for x in (*box.lo, *box.hi)):
                return False
        entry, exit_ = -math.inf, math.inf
        for axis in range(3):
            d, e = ray.lo[axis], ray.hi[axis]
            if not normal_interval(d, e):
                return False
            # For either direction sign, bound all possible slab times.
            # Outward neighbors also cover host division double rounding.
            low = f32(bounds.lo[axis] - eye.hi[axis])
            high = f32(bounds.hi[axis] - eye.lo[axis])
            if not normal_interval(low, high):
                return False
            low = fvalue(fword(low) + (1 if low < 0 else -1))
            high = fvalue(fword(high) + (-1 if high < 0 else 1))
            if not normal_interval(low, high):
                return False
            times = [f32(x/y) for x in (low, high) for y in (d, e)]
            if not normal_interval(min(times), max(times)):
                return False
            left, right = min(times), max(times)
            left = fvalue(fword(left) + (1 if left < 0 else -1))
            right = fvalue(fword(right) + (-1 if right < 0 else 1))
            if not math.isfinite(left) or not math.isfinite(right):
                return False
            entry, exit_ = max(entry, left), min(exit_, right)
        return entry > exit_
    except (ValueError, OverflowError):
        return False
