"""Outward certificate for nonuniform camera channels, independent of tick count."""

from dataclasses import dataclass
from fractions import Fraction as Q
import math

from film_quad_source import TAU
from film_wire_numeric import fp32, valid_lens


# D3D FP rules §3.1.3. Basic operations allow half an ulp, division
# allows a reciprocal at one ulp followed by a multiply. Include a flushed
# normal-boundary value for each input/result. All divisors are normal.
BASIC = Q(1, 2**24)
DIVISION = Q(1, 2**22)
FLUSH = Q(1, 2**126)
PHASE = BASIC + DIVISION
VECTOR = Q(1, 2**16)
HOST_SINE = Q(1, 2**20)


@dataclass(frozen=True)
class Certificate:
    channels: tuple[tuple[float, float], ...]
    channel_spread: tuple[float, ...]
    layer_spread: tuple[tuple[float, ...], ...]
    row_spread: float
    projection: tuple[float, float]


def _upper(value):
    return math.nextafter(float(value), math.inf)


def _lower(value):
    return math.nextafter(float(value), -math.inf)


def checked_sine(coordinate, angle, actual):
    """Check the live binary64 sine before its first gain, preserving its value."""
    # The nearest cycle leaves |x| < 3.143, including packed tau error.
    # The degree-19 odd Taylor remainder is < 3.143**21/21! < 1e-9.
    # Cycle reduction and Horner arithmetic each cost < 1e-10 here.
    x = angle - round(coordinate) * math.tau
    square = x*x
    weight = 1.
    for degree in range(19, 1, -2):
        weight = 1. - square*weight/(degree*(degree-1))
    if not (abs(x) < 3.143 and abs(actual - x*weight) <= float(HOST_SINE)/2):
        raise ValueError("camera_optics: unresolved host sine")
    return actual


def _extrema(a, b, c, d):
    """Bound a + bu + cu² + du³ on [0,1] with exact derivative coefficients."""
    slope = abs(b) + 2*abs(c) + 3*abs(d)
    low, high = sorted((a, a+b+c+d))
    roots = []
    if d:
        disc = c*c - 3*d*b
        if disc >= 0:
            # Even a nearly linear cubic has a bounded root *interval*.
            scale = 1 << 96
            z = math.isqrt((disc.numerator * scale**2) // disc.denominator)
            start = Q(z, scale)
            stop = start if start*start == disc else Q(z+1, scale)
            for sign in (-1, 1):
                roots.append(sorted(((-c+sign*start)/(3*d), (-c+sign*stop)/(3*d))))
    elif c:
        root = -b/(2*c)
        roots.append((root, root))
    for left, right in roots:
        left, right = max(Q(0), left), min(Q(1), right)
        if left <= right:
            x = (left+right)/2
            y = a+x*(b+x*(c+x*d))
            error = slope*(right-left)/2
            low, high = min(low, y-error), max(high, y+error)
    return low, high, slope


# Each pair bounds absolute ideal magnitude and absolute error. All arithmetic
# is rational until the final outward conversion. Addition covers subtraction.
def _rounded(m, e, unit=BASIC):
    return m, e + (m+e)*unit + FLUSH


def _add(x, y):
    return _rounded(x[0]+y[0], x[1]+y[1])


def _mul(x, y):
    return _rounded(x[0]*y[0], x[0]*y[1] + x[1]*y[0] + x[1]*y[1])


def _div(x, y):
    # y[0] is the exact nominal positive denominator.
    if y[0] <= y[1]:
        raise ValueError("camera_optics: unresolved Hermite denominator")
    m = x[0]/y[0]
    return _rounded(m, (x[1]+m*y[1])/(y[0]-y[1]), DIVISION)


def _stored(ideal, packed):
    return abs(ideal), abs(ideal-Q(packed)) + FLUSH


def _weights(row, h, outgoing_width, incoming_width):
    # Phase lies in the chosen segment. Include both rounded differences
    # (phase - first and last - first) before the division forming u.
    width = _rounded(h, 0)
    u = _div(width, width)
    square = _mul(u, u)
    cube = _mul(square, u)
    twice = _mul(_mul((2, 0), u), u)
    second = _add(_mul(twice, u), _mul(_mul((3, 0), u), u))
    first = _add(second, (1, 0))
    third = _div(_mul(_add(_add(cube, twice), u), width),
                 _stored(outgoing_width, row.denominators[0]))
    fourth = _div(_mul(_add(cube, square), width),
                  _stored(incoming_width, row.denominators[1]))
    return first, second, third, fourth


def enclose(keys, rows):
    """Enclose all seven channels, including rounded slopes and key crossings."""
    values = tuple(tuple(map(Q, key)) for key in keys)
    channels = [[] for _ in range(7)]
    for i, row in enumerate(rows):
        a, b = values[i:i+2]
        h = b[0]-a[0]
        prev = values[i-1] if i else None
        after = values[i+2] if i+2 < len(values) else None
        left = b[0]-prev[0] if prev else 2*h
        right = after[0]-a[0] if after else 2*h
        weights = _weights(row, h, left, right)
        for j, channel in enumerate(channels):
            x, y = a[j+1], b[j+1]
            outgoing = y-prev[j+1] if prev else 2*(y-x)
            incoming = after[j+1]-x if after else 2*(y-x)
            p, q = outgoing*h/left, incoming*h/right
            low, high, slope = _extrema(x, p, 3*(y-x)-2*p-q, 2*(x-y)+p+q)
            coeffs = (_stored(x, row.left[j]), _stored(y, row.right[j]),
                      _stored(outgoing, row.outgoing[j]), _stored(incoming, row.incoming[j]))
            value = _mul(weights[0], coeffs[0])
            for w, v in zip(weights[1:], coeffs[1:], strict=True):
                value = _add(value, _mul(w, v))
            channel.append((low, high, slope/h, value[1]))
    boxes, spread = [], []
    for channel in channels:
        low, high, slope, error = zip(*channel, strict=True)
        displacement = PHASE*max(slope)
        margin = max(error) + displacement
        boxes.append((_lower(min(low)-margin), _upper(max(high)+margin)))
        spread.append(2*max(error) + displacement)
    return tuple(boxes), tuple(spread)


def _angles(layers, spread, *, allow_no_shaker=False, allow_single_mode35=False):
    """Bound CPU-to-shader angle differences, separately from conditioning."""
    modes = tuple(item.mode for item in layers)
    if (not (allow_no_shaker and not layers) and not (allow_single_mode35 and modes == (35,))
            and modes not in ((35, 1), (32, 3))):
        raise ValueError("camera_optics: unresolved layer order")
    tau = Q(TAU)
    reverse = PHASE + 2*BASIC + 2*FLUSH
    # Compare both sides of the base Euler shortcut with the full rotation.
    shortcut = 2*tau*Q(fp32(1e-6))
    base = sum(tau*(error + 8*BASIC) + shortcut + 2*FLUSH for error in spread[3:6])
    errors = []
    for layer in layers:
        ramp = {35: 0, 32: reverse, 1: PHASE, 3: 0}[layer.mode]
        local = reverse if layer.mode == 1 else PHASE
        rates = tuple(map(Q, layer.frequency))
        coordinates = tuple(f*(local + 2*BASIC) + 4*FLUSH for f in rates)
        if layer.mode & 32:
            # The exact continuous lattice has slope <= 2 * 15/8 per
            # coordinate. Include both projections onto the rounded cell,
            # the clamped fraction, quintic and all three lerp levels.
            drift = sum(w + 2*BASIC*(f + Q(3, 2)) + 4*FLUSH
                        for f, w in zip(rates, coordinates, strict=True))
            wave = Q(15, 4)*drift + Q(2, 2**12)
            waves, power = (wave,)*3, 1
        else:
            # nearest k <= 323. k*6.28125 is exact. The two differences
            # and residual literal/product cost < (4+4+2*.626)*u + 4F.
            reduction = Q(1, 2**20)
            waves = tuple(tau*(w + 2*BASIC*f) + 2*FLUSH + reduction + Q(8, 10000) + HOST_SINE
                          for f, w in zip(rates, coordinates, strict=True))
            power = 2
        axes = []
        for f, a, wave in zip(rates, layer.amplitude, waves, strict=True):
            gain = abs(Q(a))**power
            # Both waves are inside ±1.001. Budget at most four rounded
            # products per path, including any flushed amplitude or result.
            if not (0 <= f <= 323 and gain*Q(1001, 1000) + 32*BASIC <= Q(251, 1000)):
                raise ValueError("camera_optics: unresolved local angle")
            axes.append(gain*(wave + power*Q(1001, 1000)*ramp) + 32*BASIC)
        errors.append(tuple(axes))
    # Ideal rotation differences telescope, with norm at most two.
    return tuple(errors), min(2, base + sum(map(sum, errors)))


def _conditioning():
    # The folded sine polynomial has < .001 absolute error on the admitted
    # angles (see nw13-procedural-film). Each two-axis factor costs .002
    # in Frobenius norm. Include three Euler evaluations, two products
    # and packed target reconstruction for eyes in [-128,128].
    error = (1 + Q(2, 1000))**9 * (1 + Q(1, 2**14))**5 - 1 + Q(1, 2**15)
    cross = 1 - 2*error - error**2
    first = cross/(1+error) - VECTOR*(1+error)
    # Both computed normalized crosses are within 4E of the unit normal
    # to their actual inputs, hence pairwise absolute dots <= 5E.
    second = (1-VECTOR)**2 - 5*VECTOR
    if not (error < Q(2, 100) and min(first, second) > Q(9, 10)
            and VECTOR + 2*VECTOR/min(first, second) < 4*VECTOR
            and 4*VECTOR*(1+VECTOR) < 5*VECTOR):
        raise ValueError("camera_optics: unresolved prepared basis")
    return error


def _projection(shot, minimum, reach):
    fov, aspect, near, far, reach = (Q(fp32(x)) for x in
                                     (shot.fov_degrees, shot.aspect, shot.near, shot.far, reach))
    if not valid_lens(*map(float, (fov, aspect, near, far))):
        raise ValueError("camera_optics: zoom requires normal ordered clip planes")
    tangent = (1+DIVISION)/(aspect*Q(minimum)*(1-BASIC))
    squared = 1 + ((1+VECTOR)*tangent)**2*(1+aspect**2)
    scale = 2**64
    corner = Q(math.isqrt(squared.numerator*scale**2 // squared.denominator) + 1, scale)
    # Gram row error <= 13E plus E on the ordered ray sum. A 3E reserve
    # covers normalization of that sum and the final rounded forward dot.
    low = ((1-2*VECTOR)/corner - 10*VECTOR)/(1+14*VECTOR) - 3*VECTOR
    high = 1 + 4*VECTOR
    if corner >= 2**18 or low < 2*FLUSH or far*(1+DIVISION) >= low*reach:
        raise ValueError("camera_optics: continuous zoom far corners exceed primary reach")
    # Both distances divide by the same positive normal projection. It
    # cancels from the strict separation test, even for adjacent inputs.
    if near*(1-DIVISION) < 2*FLUSH*high or near*(1+DIVISION) >= far*(1-DIVISION):
        raise ValueError("camera_optics: zoom requires separated normal clip distances")
    return _lower(low), _upper(high)


def certify(keys, rows, layers, shot, reach, *, allow_no_shaker=False, allow_single_mode35=False):
    bounds, spread = enclose(keys, rows)
    for (low, high), limit in zip(bounds[:6], (128, 128, 128, 4, 4, 4), strict=True):
        if max(abs(low), abs(high)) > limit:
            raise ValueError("camera_optics: continuous Hermite eye or Euler bound exceeded")
    minimum, maximum = bounds[6]
    if not .5 <= minimum <= maximum <= 16:
        raise ValueError("camera_optics: continuous zoom must stay within [0.5, 16]")
    layer_spread, orientation = _angles(layers, spread, allow_no_shaker=allow_no_shaker,
                                        allow_single_mode35=allow_single_mode35)
    row_spread = orientation + 2*_conditioning()
    return Certificate(bounds, tuple(map(_upper, spread)),
                       tuple(tuple(map(_upper, axes)) for axes in layer_spread),
                       _upper(row_spread), _projection(shot, minimum, reach))
