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


def canonical_toward(value):
    """Normalize receiver-to-source in world space, then round each axis once."""
    vector = _vec3(value, 'toward')
    scale = max(map(abs, vector))
    if scale == 0:
        raise ValueError('toward must be nonzero')
    scaled = tuple(axis / scale for axis in vector)
    length = math.hypot(*scaled)
    result = tuple(_f32(axis / length, 'toward') for axis in scaled)
    # Each unit-vector component rounds within 2**-24; the Euclidean
    # aggregate bound, including binary64 normalization error, is < 2**-23.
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
