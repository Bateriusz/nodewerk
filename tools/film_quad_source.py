"""Source-ordered grid and release arithmetic for the Common fracture author."""

from dataclasses import dataclass
from math import copysign, cos, pi, sin, sqrt, trunc

from film_wire_numeric import fp32
from nw06_raster_mesh import grid


# The selected source turn path uses individually rounded binary32 products.
TAU = fp32(2 * pi)
PI = fp32(pi)
HALF_PI = fp32(PI * .5)


def _add(a, b):
    return fp32(a + b)


def _multiply(a, b):
    return fp32(a * b)


def _dot(a, b):
    x, y, z = (_multiply(left, right) for left, right in zip(a, b, strict=True))
    return _add(_add(x, y), z)


def _subtract(a, b):
    return tuple(_add(x, -y) for x, y in zip(a, b, strict=True))


def sincos(angle):
    turns = trunc(_multiply(angle, fp32(1 / TAU))) - (angle < 0)
    reduced = _add(angle, -_multiply(fp32(turns), TAU))
    pivot = _add(PI, -reduced)
    magnitude = abs(pivot)
    t = min(magnitude, _add(PI, -magnitude))
    u = _add(HALF_PI, -t)

    def polynomial(position, sign):
        square = _multiply(position, position)
        result = _add(_multiply(fp32(-1.854219680e-4), square), fp32(8.314273770e-3))
        result = _add(_multiply(result, square), fp32(-1.666585317e-1))
        return _multiply(_add(_multiply(result, square), 1.), copysign(position, sign))

    return polynomial(t, pivot), polynomial(u, -1. if magnitude < HALF_PI else 1.)


def source_affine(controls):
    """Prepare the source SRT in row-major 3x4 form."""
    sx, sy, sz, a, b, c, *translation = controls
    if max(abs(a), abs(b), abs(c)) < 1e-6:
        axes = ((1., 0., 0.), (0., 1., 0.), (0., 0., 1.))
    else:
        (sa, ca), (sb, cb), (sc, cc) = (sincos(_multiply(angle, TAU)) for angle in (a, b, c))
        axes = (
            (_multiply(cb, cc), _multiply(cb, sc), -sb),
            (_add(-_multiply(ca, sc), _multiply(_multiply(sa, sb), cc)),
             _add(_multiply(ca, cc), _multiply(_multiply(sa, sb), sc)), _multiply(sa, cb)),
            (_add(_multiply(sa, sc), _multiply(_multiply(ca, sb), cc)),
             _add(-_multiply(sa, cc), _multiply(_multiply(ca, sb), sc)), _multiply(ca, cb)),
        )
    scale = (sx, sy, sz)
    return tuple(tuple(_multiply(axes[column][axis], scale[column]) for column in range(3)) + (offset,)
                 for axis, offset in enumerate(translation))


def transform_point(point, rows):
    return tuple(_add(_dot(row[:3], point), row[3]) for row in rows)


def minmesh_cells(width, length):
    """The source MinMesh Grid face order and negative-Y fan."""
    for z in range(length):
        for x in range(width, 0, -1):
            yield ((x, 0, z), (x, 0, z + 1), (x - 1, 0, z + 1), (x - 1, 0, z))


def genmesh_grid(width, length):
    """The ordinary face order with the original Ring and F32 Lin4 positions."""
    radius = fp32(sqrt(2) / 2)
    phase = _multiply(TAU, .125)
    rotation = source_affine((1., 1., 1., .25, 0., 0., 0., 0., 0.))
    corners = []
    for index in range(4):
        angle = _add(phase, fp32(_multiply(index, TAU) / 4.))
        point = (fp32(sin(angle) * radius), fp32(-cos(angle) * radius), 0.)
        corners.append(transform_point(point, rotation))
    return grid.__wrapped__(width, length, corners=tuple(corners), interpolate=_source_interpolate)


def _source_interpolate(left, right, ratio):
    t = fp32(ratio)
    delta = _subtract(right, left)
    return tuple(_add(value, _multiply(change, t)) for value, change in zip(left, delta, strict=True))


def source_grid_positions(mode, width, length):
    """Reconstruct vertex positions keyed by canonical lattice coordinate."""
    if mode == 1:
        return {(x, 0, z): (_add(.5, -fp32((width-x) / width)), 0., _add(fp32(z / length), -.5))
                for x in range(width + 1) for z in range(length + 1)}
    mesh = genmesh_grid(width, length)
    return {(round((x + .5) * width), 0, round((z + .5) * length)): (x, y, z)
            for x, y, z in mesh.positions}


def _signed_short(value):
    return ((value + 32768) & 65535) - 32768


def _blend_low(a, b, fraction):
    return (a + ((_signed_short(b - a) * (fraction >> 1)) >> 16) * 2) & 65535


@dataclass(frozen=True)
class BitmapGradient:
    extent: int
    first: int
    last: int
    distance: float

    @property
    def topology(self):
        return 1

    def _gradient(self, x):
        start = self.first * 257 >> 1
        stop = self.last * 257 >> 1
        weight = x * ((32768 * (65536 // self.extent)) >> 16)
        inverse = min(32767, 32768 - weight)
        return (((_signed_short(stop) * weight) >> 16) + ((_signed_short(start) * inverse) >> 16)) * 2 & 65535

    def release(self, corners):
        # The gradient is constant in V. The original bilinear low-word
        # horizontal filter and final signed adjustment still matter at wrap.
        u = 0.
        for pair in corners:
            u = _add(u, pair[0])
        mean = _multiply(u, .25)
        wrapped = trunc(_multiply(_multiply(mean, 65536.), self.extent)) & ((self.extent << 16) - 1)
        index, fraction = divmod(wrapped, 65536)
        value = _blend_low(self._gradient(index), self._gradient((index + 1) % self.extent), fraction)
        blue = max(0, ((value + 32768) & 65535) - 32768)
        if not blue:
            return False, 0.
        return True, _multiply(-self.distance, _add(1., -fp32(blue / 32767.)))


@dataclass(frozen=True)
class Towards:
    center: tuple
    target: tuple
    distance: float
    radius: float

    @property
    def topology(self):
        return 2

    def release(self, corners):
        center = tuple(_multiply(_add(_add(_add(a, b), c), d), .25)
                       for a, b, c, d in zip(*corners, strict=True))
        axis = _subtract(self.target, self.center)
        relative = _subtract(center, self.center)
        axis_squared = _dot(axis, axis)
        projection = _dot(relative, tuple(fp32(value / axis_squared) for value in axis))
        radial = _subtract(relative, tuple(_multiply(projection, value) for value in axis))
        distance = fp32(sqrt(_dot(radial, radial)))
        outside = _add(distance, -self.radius)
        if outside < 0.:
            local = max(0., _add(self.radius, outside))
            advance = fp32(fp32(sqrt(max(0., _add(_multiply(self.radius, self.radius), -_multiply(local, local)))))
                           / fp32(sqrt(axis_squared)))
            projection = _add(projection, -advance)
            outside = 0.
        return True, _add(-_multiply(self.distance, outside), -projection)
