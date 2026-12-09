"""R3 source-side directional constants; no production admission or dispatch.

The caller still owns scene validation, eligibility and finite mixed-light
arithmetic. Legacy rows without an explicit toward key are not reinterpreted.
"""
from dataclasses import dataclass
import math
import struct


def _number(value, name):
    if type(value) not in (int, float):
        raise ValueError(f"{name} requires a finite number")
    try:
        result = float(value)
    except OverflowError as exc:
        raise ValueError(f"{name} requires a finite number") from exc
    if not math.isfinite(result):
        raise ValueError(f"{name} requires a finite number")
    return result


def _f32(value, name):
    try:
        result = struct.unpack('<f', struct.pack('<f', value))[0]
    except OverflowError as exc:
        raise ValueError(f"{name} is not finite binary32") from exc
    if not math.isfinite(result):
        raise ValueError(f"{name} is not finite binary32")
    return result if result != 0 else 0.0


def _vec3(value, name):
    if not isinstance(value, (list, tuple)) or len(value) != 3:
        raise ValueError(f"{name} requires three components")
    return tuple(_number(component, name) for component in value)


def _f32_units(bits):
    """Decode a nonnegative binary32 magnitude in units of 2**-149."""
    exponent, fraction = bits >> 23, bits & 0x7fffff
    return ((0x800000 | fraction) << (exponent - 1)) if exponent else fraction


def _round_unit_axis(square, length_square):
    """Round sqrt(square/length_square) in [0, 1] to binary32 bits."""
    if not square:
        return 0
    # Positive binary32 encodings are ordered. Search the adjacent-pair
    # midpoints (in units of 2**-150); all comparisons are exact squares.
    scaled_square = square << 300
    lo, hi = 0, 0x3f800000
    while lo < hi:
        lower = (lo + hi) // 2
        midpoint = _f32_units(lower) + _f32_units(lower + 1)
        boundary_square = midpoint * midpoint * length_square
        if scaled_square > boundary_square or (scaled_square == boundary_square and lower & 1):
            lo = lower + 1
        else:
            hi = lower
    return lo


def canonical_toward(value):
    """Normalize receiver-to-source from parsed operands and round once."""
    ratios = tuple(axis.as_integer_ratio() for axis in _vec3(value, 'toward'))
    # Binary64 denominators are powers of two. Use their largest exactly;
    # at most 2098 bits per scaled operand, with at most 30 probes per axis.
    denominator = max(d for _, d in ratios)
    axes = tuple(n * (denominator // d) for n, d in ratios)
    squares = tuple(axis * axis for axis in axes)
    length_square = sum(squares)
    if not length_square:
        raise ValueError('toward must be nonzero')
    magnitudes = tuple(_round_unit_axis(square, length_square) for square in squares)
    bits = tuple(magnitude | 0x80000000 if axis < 0 and magnitude else magnitude
                 for axis, magnitude in zip(axes, magnitudes))
    result = struct.unpack('<3f', struct.pack('<3I', *bits))
    # Downstream approximate sanity check only; it cannot select the bits.
    if abs(math.hypot(*result) - 1) > 2**-23:
        raise ValueError('toward is not a finite normalized binary32 vector')
    return result


def _bits(vector):
    return tuple(struct.unpack('<I', struct.pack('<f', axis))[0] for axis in vector)


@dataclass(frozen=True)
class DirectionalRow:
    index: int
    id: str
    toward: tuple[float, float, float]
    color: tuple[float, float, float]
    intensity: float

    @property
    def toward_bits(self):
        return _bits(self.toward)

    @property
    def toward_hlsl(self):
        return 'asfloat(uint3(' + ','.join(f'0x{bits:08x}u' for bits in self.toward_bits) + '))'


def directional_rows(lights):
    """Derive explicit directional demand in original authored row order.

    This is not a replacement for the ordinary scene reader: legacy rows and
    their identifiers, activation windows and other fields remain its job.
    """
    if not isinstance(lights, list):
        raise ValueError('lights must be an ordered list')
    rows = []
    for index, row in enumerate(lights):
        if not isinstance(row, dict):
            raise ValueError('light entries must be objects')
        if 'toward' not in row:
            continue
        if set(row) != {'id', 'type', 'toward', 'color', 'intensity'} or row['type'] != 'directional':
            raise ValueError('explicit directional light requires id/type/toward/color/intensity only')
        if not isinstance(row['id'], str) or not row['id']:
            raise ValueError('directional light requires a nonempty id')
        intensity = _number(row['intensity'], 'intensity')
        if intensity < 0:
            raise ValueError('directional intensity must be nonnegative')
        rows.append(DirectionalRow(index, row['id'], canonical_toward(row['toward']),
                    tuple(_f32(axis, 'color') for axis in _vec3(row['color'], 'color')),
                    _f32(intensity, 'intensity')))
    return tuple(rows)
