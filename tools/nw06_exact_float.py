"""Finite exact-rational to binary32 boundaries for source specializations."""

import struct

MAX_RATIO_BITS = 384


def round_ratio(numerator, denominator):
    if (type(numerator) is not int or type(denominator) is not int or denominator <= 0
            or max(numerator.bit_length(), denominator.bit_length()) > MAX_RATIO_BITS):
        raise ValueError("exact binary32: ratio exceeds the finite integer domain")
    quotient, remainder = divmod(abs(numerator), denominator)
    if 2 * remainder > denominator or (2 * remainder == denominator and quotient & 1):
        quotient += 1
    return -quotient if numerator < 0 else quotient


def normal_word(numerator, denominator=1):
    """Correctly round one exact ratio; canonical +0, normal finite results only."""
    round_ratio(numerator, denominator)  # admission is independent of the value
    if numerator == 0:
        return 0
    magnitude = abs(numerator)
    exponent = magnitude.bit_length() - denominator.bit_length()
    if ((magnitude < denominator << exponent) if exponent >= 0
            else (magnitude << -exponent < denominator)):
        exponent -= 1
    shift = 23 - exponent
    significand = (round_ratio(magnitude << shift, denominator) if shift >= 0
                   else round_ratio(magnitude, denominator << -shift))
    if significand == 1 << 24:
        significand >>= 1
        exponent += 1
    if not -126 <= exponent <= 127:
        raise ValueError("exact binary32: result is not finite normal binary32")
    return ((numerator < 0) << 31) | ((exponent + 127) << 23) | (significand & 0x7fffff)


def normal_value(value):
    numerator, denominator = value.as_integer_ratio()
    return struct.unpack("<f", struct.pack("<I", normal_word(numerator, denominator)))[0]
