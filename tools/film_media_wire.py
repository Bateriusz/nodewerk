"""Standard-library-only NFM1 validation for shipping and frozen handoff readers."""
import math
import struct

from film_wire_numeric import FLOAT32_MAX, FLOAT32_NORMAL_MIN

MAGIC = 0x314d464e  # NFM1
HEADER = struct.Struct("<IIffII")
RECORD = struct.Struct("<19fI")
# Normalized ray arithmetic below squares at most two differences of world
# positions. Reserve exponent room for keeping those products finite.
COORD_LIMIT = 2.0**56
NOISE_COORD_LIMIT = 2.0**23 - 2
TICK_RATE = 48000


def shape_resolution(center, outer, height, distance):
    # A finite ray reaching this volume can start no farther from its
    # center than trace_limit plus the cylinder's support. Count the
    # binary32 subtraction, projection, square-root and world-depth
    # arithmetic conservatively. This is a relative precision condition,
    # not a fixed minimum thickness in metres.
    origin_scale = max(map(abs, center)) + (outer + height) + distance
    return origin_scale * 2.0**-19


def valid_tail(data, start):
    """Independent content validation for the exact typed media resource."""
    if start < 120 or start % 4 or start + HEADER.size > len(data):
        return False
    magic, count, step, distance, duration, max_cells = HEADER.unpack_from(data, start)
    if magic != MAGIC or not count or start + HEADER.size + count * RECORD.size != len(data):
        return False
    if (not FLOAT32_NORMAL_MIN <= step <= FLOAT32_MAX or not FLOAT32_NORMAL_MIN <= distance <= COORD_LIMIT
            or not duration or step < distance * 2.0**-21 or max_cells > 0xfffffffe
            or max_cells != math.ceil(distance / step * (1. + 2.0**-20)) + 4 * count):
        return False
    total_coefficient = 0.
    cursor = start + HEADER.size
    for row in RECORD.iter_unpack(memoryview(data)[cursor:]):
        if not all(math.isfinite(x) and (not x or abs(x) >= FLOAT32_NORMAL_MIN) for x in row[:-1]):
            return False
        c, axis = row[:3], row[3:6]
        inner, outer, h, den, sigma = row[6:11]
        emission, freq, strength, advection = row[11:14], row[14], row[15], row[16:19]
        resolution = shape_resolution(c,outer,h,distance)
        if (max(*map(abs, c), outer, h) > COORD_LIMIT or abs(math.hypot(*axis) - 1.) > 2.0**-20
                or not 0 <= inner < outer or outer - inner < outer * 2.0**-21 or min(outer, h) < 2.0**-60
                or min(outer-inner,h) < resolution or (inner and inner < resolution)
                or den <= 0 or min(sigma, *emission, freq, strength) < 0 or strength > 1
                or not (sigma or any(emission)) or (freq == 0. and (strength or any(advection)))):
            return False
        drift = duration / TICK_RATE * max(map(abs, advection))
        if drift > COORD_LIMIT or 3 * freq * (math.hypot(outer, h) + drift) > NOISE_COORD_LIMIT:
            return False
        total_coefficient += den * max(sigma, *emission)
    return max(1., distance) * total_coefficient <= FLOAT32_MAX / 8
