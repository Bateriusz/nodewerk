"""Outward certificate for nonuniform camera channels, independent of tick count."""

from fractions import Fraction as Q
import math

from film_wire_numeric import fp32


# D3D FP rules §3.1.3. Basic operations allow half an ulp, division
# allows a reciprocal at one ulp followed by a multiply. Include a flushed
# normal-boundary value for each input/result. All divisors are normal.
BASIC = Q(1, 2**24)
DIVISION = Q(1, 2**22)
FLUSH = Q(1, 2**126)
PHASE = BASIC + DIVISION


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
    result = []
    for channel in channels:
        low, high, slope, error = zip(*channel, strict=True)
        margin = max(error) + PHASE*max(slope)
        result.append((math.nextafter(float(min(low)-margin), -math.inf),
                       math.nextafter(float(max(high)+margin), math.inf)))
    return tuple(result)


def certify(keys, rows, shot, reach):
    bounds = enclose(keys, rows)
    for (low, high), limit in zip(bounds[:6], (128, 128, 128, 4, 4, 4), strict=True):
        if max(abs(low), abs(high)) > limit:
            raise ValueError("camera_optics: continuous Hermite eye or Euler bound exceeded")
    minimum, maximum = bounds[6]
    if not .5 <= minimum <= maximum <= 16:
        raise ValueError("camera_optics: continuous zoom must stay within [0.5, 16]")
    # Bound packed aspect*zoom and reciprocal, then ray coefficients. The
    # normalized basis is reconstructed from the packed target by two cross
    # products. Reserve an absolute projection error as well as a relative
    # corner margin so a very wide aperture cannot amplify a near-zero dot.
    aspect = fp32(shot.aspect)
    tangent = (1 + float(DIVISION)) / (aspect * minimum * (1 - float(BASIC)))
    corner = math.nextafter(math.hypot(1., tangent, tangent*aspect), math.inf)
    projection = (1 - 2**-16)/corner - 2**-16
    if not projection > 0 or not fp32(shot.far) < projection*fp32(reach):
        raise ValueError("camera_optics: continuous zoom far corners exceed primary reach")
    return bounds
