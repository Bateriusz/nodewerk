"""Bounded source-number admission for versioned WorldFrame coordinates.

This module supplies a portable scalar contract; no renderer or graph reader
selects it yet. Input is an existing immutable byte span, not an asserted size.
"""
from dataclasses import dataclass
from math import ldexp
from struct import Struct

_FRACTION_BITS = 24
_CELL_BITS = 32
_CELL_QUANTA = 1 << _CELL_BITS
_CELL_MIN = -(1 << 63)
_CELL_MAX = (1 << 63) - 1
_MAX_POSITIVE = (_CELL_MAX + 1) * _CELL_QUANTA - 1
_MAX_NEGATIVE = -_CELL_MIN * _CELL_QUANTA
_WIRE = Struct("<qI")
# A midpoint is (2*k+1)*5**25 / 10**25. For the entire wire
# domain its coefficient has at most 156 bits and 47 decimal digits.
_PREFIX = 48
_MIDPOINT_SHIFT = _FRACTION_BITS + 1
_MIDPOINT_FACTOR = 5 ** _MIDPOINT_SHIFT
_ZERO_MIDPOINT_ORDER = len(str(_MIDPOINT_FACTOR)) - _MIDPOINT_SHIFT - 1
# Each midpoint comparison can inspect at most this many significant digits.
# The token's search performs one endpoint check and at most 96 more checks.
_COMPARE_DIGITS_PER_CALL = _PREFIX


class WorldFrameError(ValueError):
    """Invalid source, unsupported representation, or insufficient budget."""


@dataclass
class WorkBudget:
    """Caller-owned logical work ledger, not a byte limit on world position."""

    lexical_bytes: int
    comparison_digits: int

    def __post_init__(self):
        if any(type(x) is not int or x < 0
               for x in (self.lexical_bytes, self.comparison_digits)):
            raise WorldFrameError("work allowances must be nonnegative integers")

    def _reserve_lexical(self, size):
        self.__post_init__()
        if size > self.lexical_bytes:
            raise WorldFrameError("insufficient world-coordinate lexical work allowance")
        self.lexical_bytes -= size

    def _charge_comparison(self):
        if self.comparison_digits < _COMPARE_DIGITS_PER_CALL:
            raise WorldFrameError("insufficient world-coordinate comparison work allowance")
        self.comparison_digits -= _COMPARE_DIGITS_PER_CALL


@dataclass(frozen=True)
class WorldCoordinate:
    """Canonical little-endian i64 cell plus u32 remainder; 12 bytes."""

    cell: int
    remainder: int

    def __post_init__(self):
        if type(self.cell) is not int or not _CELL_MIN <= self.cell <= _CELL_MAX:
            raise WorldFrameError("cell is outside the signed i64 representation")
        if type(self.remainder) is not int or not 0 <= self.remainder < _CELL_QUANTA:
            raise WorldFrameError("remainder is outside the canonical u32 interval")

    def encode(self):
        return _WIRE.pack(self.cell, self.remainder)

    @classmethod
    def decode(cls, wire):
        if type(wire) is not bytes or len(wire) != _WIRE.size:
            raise WorldFrameError("world-coordinate record must be exactly 12 bytes")
        return cls(*_WIRE.unpack(wire))

    def relative_quanta(self, origin):
        if type(origin) is not WorldCoordinate:
            raise WorldFrameError("origin must be a canonical WorldCoordinate")
        # Fields are already checked at construction. The difference is at
        # most 2**96-1 in magnitude; Python integers widen before subtracting.
        return ((self.cell - origin.cell) * _CELL_QUANTA
                + self.remainder - origin.remainder)

    def relative_f64(self, origin):
        # Round the small difference (not the world operands) to binary64.
        return ldexp(self.relative_quanta(origin), -_FRACTION_BITS)


def _scan(token, start, end):
    """Return sign, decimal order, capped prefix and nonzero-tail flag."""
    i = start
    negative = False
    if i < end and token[i] in (43, 45):
        negative = token[i] == 45
        i += 1
    digits = before_point = 0
    first = None
    point = sticky = False
    prefix = bytearray()
    while i < end and token[i] not in (69, 101):
        c = token[i]
        i += 1
        if c == 46 and not point:
            point = True
        elif 48 <= c <= 57:
            before_point += not point
            if first is None and c != 48:
                first = digits
            digits += 1
            if first is not None:
                if len(prefix) < _PREFIX:
                    prefix.append(c)
                elif c != 48:
                    sticky = True
        else:
            raise WorldFrameError("invalid decimal significand")
    if not digits:
        raise WorldFrameError("decimal significand requires digits")
    exponent = 0
    if i < end:
        i += 1
        sign = 1
        if i < end and token[i] in (43, 45):
            sign = -1 if token[i] == 45 else 1
            i += 1
        if i == end:
            raise WorldFrameError("decimal exponent requires digits")
        # At most end-start digits can change the order normalization; all
        # format midpoint orders are well within +/-_PREFIX.
        saturation = end - start + _PREFIX + 2
        while i < end:
            digit = token[i] - 48
            i += 1
            if not 0 <= digit <= 9:
                raise WorldFrameError("invalid decimal exponent")
            exponent = (saturation if exponent > (saturation - digit) // 10
                        else exponent * 10 + digit)
        exponent *= sign
    order = None if first is None else exponent + before_point - first - 1
    return negative, order, prefix, sticky


def _compare_midpoint(order, prefix, sticky, lower):
    digits = str((2 * lower + 1) * _MIDPOINT_FACTOR)
    return _compare_digits(order, prefix, sticky, digits, _MIDPOINT_SHIFT)


def _compare_digits(order, prefix, sticky, digits, scale):
    target_order = len(digits) - scale - 1
    if order != target_order:
        return -1 if order < target_order else 1
    for i in range(max(len(prefix), len(digits))):
        left = prefix[i] if i < len(prefix) else 48
        right = ord(digits[i]) if i < len(digits) else 48
        if left != right:
            return -1 if left < right else 1
    return int(sticky)


def parse_decimal(source, budget, *, start=0, end=None):
    """Read an authenticated caller-side [start, end) using exact RNE.

    Bounds must describe an actual immutable span. The function does not
    verify source provenance or trust a length from an authored header.
    The actual span is debited before traversal, including rejected tokens.
    Conversion separately debits up to 48 digit slots per attempted midpoint
    comparison before doing that work. No unattempted comparison is charged.
    """
    return _parse(source, budget, start, end, exact=False)


def parse_exact_decimal(source, budget, *, start=0, end=None):
    """Require a multiple of 2**-24 without rounding the authored value.

    As for parse_decimal, plus one comparison for a nonzero candidate.
    """
    return _parse(source, budget, start, end, exact=True)


def _parse(source, budget, start, end, *, exact):
    if type(source) is not bytes or type(budget) is not WorkBudget:
        raise WorldFrameError("expected immutable source bytes and a work ledger")
    if end is None:
        end = len(source)
    if type(start) is not int or type(end) is not int or not 0 <= start <= end <= len(source):
        raise WorldFrameError("invalid source byte span")
    budget._reserve_lexical(end - start)
    negative, order, prefix, sticky = _scan(source, start, end)
    if order is None or order < _ZERO_MIDPOINT_ORDER:
        if exact and order is not None:
            raise WorldFrameError("nonzero source below the coordinate grid")
        return WorldCoordinate(0, 0)
    cap = _MAX_NEGATIVE if negative else _MAX_POSITIVE
    budget._charge_comparison()
    cmp = _compare_midpoint(order, prefix, sticky, cap)
    if cmp > 0 or (cmp == 0 and cap & 1):
        raise WorldFrameError("decimal rounds outside the world-coordinate representation")
    lo, hi = 0, cap
    while lo < hi:
        mid = (lo + hi) // 2
        budget._charge_comparison()
        cmp = _compare_midpoint(order, prefix, sticky, mid)
        if cmp > 0 or (cmp == 0 and mid & 1):
            lo = mid + 1
        else:
            hi = mid
    if exact:
        if not lo:
            raise WorldFrameError("nonzero source rounds to zero")
        budget._charge_comparison()
        # lo / 2**24 has at most 46 coefficient digits. The scan keeps
        # 48, so a sticky tail always distinguishes an off-grid token.
        digits = str(lo * 5**_FRACTION_BITS)
        if _compare_digits(order, prefix, sticky, digits, _FRACTION_BITS):
            raise WorldFrameError("source is off the coordinate grid")
    cell, remainder = divmod(-lo if negative else lo, _CELL_QUANTA)
    return WorldCoordinate(cell, remainder)
