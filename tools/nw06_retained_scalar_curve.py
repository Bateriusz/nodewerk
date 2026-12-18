"""Independent, bounded scalar cubic tracks for retained camera and model motion."""

from dataclasses import dataclass
from fractions import Fraction
import math
import struct


NORMAL_MIN = 2 ** -126
MAX_KEYS = 32
MAX_BANK_LANES = 16
MAX_BANK_KEYS = 128
LANE_WORK = 128
MAX_WORK = 2 ** 27


@dataclass(frozen=True)
class Curve:
    keys: tuple
    coefficients: tuple
    bounds: tuple


def stage(value):
    """The scalar program's separate binary32 operations and signed FTZ."""
    value, = struct.unpack('<f', struct.pack('<f', value))
    return math.copysign(0., value) if abs(value) < NORMAL_MIN else value


def control(value, low, high, label):
    if type(value) not in (int, float):
        raise ValueError(f'{label}: curve control outside finite domain')
    try:
        rounded = stage(value)
    except (OverflowError, struct.error):
        raise ValueError(f'{label}: curve control outside finite domain') from None
    if not low <= rounded <= high:
        raise ValueError(f'{label}: curve control outside finite domain')
    if value and not rounded:
        raise ValueError(f'{label}: curve control flushes to zero')
    return rounded


def _coefficients(keys, index):
    (a, x), (b, y) = keys[index:index + 2]
    span = stage(b - a)
    difference = stage(y - x)
    start = end = difference
    if index:
        time, value = keys[index - 1]
        start = stage(stage(span * stage(y - value)) / stage(b - time))
    if index + 2 < len(keys):
        time, value = keys[index + 2]
        end = stage(stage(span * stage(value - x)) / stage(time - a))
    cubic = stage(stage(start + end) - stage(2 * difference))
    quadratic = stage(stage(stage(3 * difference) - stage(2 * start)) - end)
    return cubic, quadratic, start, x


def _bounds(keys, coefficients):
    low = min(Fraction(value) for _, value in keys)
    high = max(Fraction(value) for _, value in keys)
    for row in coefficients:
        a, b, c, d = (Fraction(value) for value in row)
        controls = d, d + c / 3, d + (2 * c + b) / 3, d + c + b + a
        size = 1 + sum(abs(value) for value in (a, b, c, d))
        # A rounded Horner intermediate is below twice this magnitude. Six
        # local rounding + FTZ errors accumulate with multipliers at most one.
        error = size / (2 ** 20) + Fraction(8, 2 ** 126)
        low = min(low, min(controls) - error)
        high = max(high, max(controls) + error)
    return math.nextafter(float(low), -math.inf), math.nextafter(float(high), math.inf)


def read(raw, minimum, maximum, label):
    if type(raw) is not list or not 2 <= len(raw) <= MAX_KEYS:
        raise ValueError(f'{label}: scalar curve requires two to {MAX_KEYS} keys')
    keys = []
    for i, row in enumerate(raw):
        at = f'{label}.keys[{i}]'
        if type(row) is not list or len(row) != 2:
            raise ValueError(f'{at}: expected scalar time and value')
        keys.append((control(row[0], 0, 1, at), control(row[1], minimum, maximum, at)))
    if (keys[0][0] != 0 or keys[-1][0] != 1
            or any(Fraction(b[0]) - Fraction(a[0]) < Fraction(1, 2 ** 16)
                   for a, b in zip(keys, keys[1:]))):
        raise ValueError(f'{label}: scalar keys must span 0..1 with gaps of at least 2^-16')
    coefficients = tuple(_coefficients(keys, i) for i in range(len(keys) - 1))
    if any(not -4096 <= x <= 4096 for row in coefficients for x in row):
        raise ValueError(f'{label}: scalar curve coefficient exceeds finite domain')
    return Curve(tuple(keys), coefficients, _bounds(keys, coefficients))


def evaluate(curve, phase):
    keys = curve.keys
    if phase <= keys[0][0]:
        return keys[0][1]
    if phase >= keys[-1][0]:
        return keys[-1][1]
    first, last = 0, len(keys) - 1
    while last - first > 1:
        mid = (first + last) // 2
        if phase < keys[mid][0]:
            last = mid
        else:
            first = mid
    a, b = keys[first][0], keys[last][0]
    t = stage(stage(phase - a) / stage(b - a))
    c3, c2, c1, c0 = curve.coefficients[first]
    polynomial = stage(stage(c3 * t) + c2)
    polynomial = stage(stage(polynomial * t) + c1)
    return stage(stage(polynomial * t) + c0)


FTZ_HLSL = """float RetainedScalarFTZ(float value){
    uint bits=asuint(value);return asfloat((bits&0x7f800000u)==0u?bits&0x80000000u:bits);
}
"""


def shader(curve, name):
    def bits(value):
        return f'0x{struct.unpack("<I", struct.pack("<f", value))[0]:08x}u'

    times = ','.join(bits(t) for t, _ in curve.keys)
    last = len(curve.keys) - 1
    steps = (last - 1).bit_length()
    columns = []
    for i, column in enumerate(zip(*curve.coefficients, strict=True)):
        values = ','.join(f'asfloat({bits(value)})' for value in column)
        columns.append(f'static const float {name}C{i}[{last}]={{{values}}};')
    coefficient_source = '\n'.join(columns)
    # Once adjacent, mid==first and key[first]<=phase, so additional iterations
    # leave the bracket intact. Positive binary32 values are ordered by
    # signed integer bits, and either signed zero precedes an interior phase.
    search = f'''    uint first=0u,last={last}u;
    int phaseBits=asint(phase);
    [unroll] for(uint j=0u;j<{steps}u;++j){{
        uint mid=(first+last)/2u;
        bool lower=phaseBits<asint({name}Times[mid]);
        first=lower?first:mid;last=lower?mid:last;
    }}
''' if steps else '    const uint first=0u,last=1u;\n'
    # A nonzero start is at least 2^-16 and its next binary32 step is at
    # least 2^-39. At start zero, a nonzero phase is already normal. Dividing
    # either numerator by a gap <=1 cannot flush a nonzero result.
    return f"""static const uint {name}Times[{last+1}]={{{times}}};
{coefficient_source}
float {name}(float phase){{
    if(phase<=asfloat({name}Times[0]))return asfloat({bits(curve.keys[0][1])});
    if(phase>=asfloat({name}Times[{last}]))return asfloat({bits(curve.keys[-1][1])});
{search}    float a=asfloat({name}Times[first]),b=asfloat({name}Times[last]);
    precise float numerator=phase-a;
    precise float denominator=b-a;
    precise float t=numerator/denominator;
    precise float p=RetainedScalarFTZ({name}C0[first]*t);
    p=RetainedScalarFTZ(p+{name}C1[first]);p=RetainedScalarFTZ(p*t);
    p=RetainedScalarFTZ(p+{name}C2[first]);p=RetainedScalarFTZ(p*t);
    return RetainedScalarFTZ(p+{name}C3[first]);
}}
"""
