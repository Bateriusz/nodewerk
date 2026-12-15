"""Analytic readback contract for the small finite material witness.

No imports from the authoring, shader, march or post-processing paths. Values
are preregistered decisions for these WARP samples, not DXIL accuracy bounds.
"""
from itertools import product
from math import hypot, isfinite
import struct

EXTENT = (64, 48)
FRAME_BYTES = 64 * 48 * 16
RADIUS = 1 / 128
SWITCH, SHELF, SHADOW = (32, 23), (19, 23), (19, 10)
FRONT, PEER, HALO, MISS = (44, 23), (32, 11), (38, 11), (57, 26)
A = {SWITCH: (.0565603, .0520779, .0291607), SHELF: (.2374683, .1413784, .2345827),
     SHADOW: (.0403548, .0315378, .0416509), FRONT: (.2393538, .3747279, .8005937),
     PEER: (.6901946, .4341444, .0440005), HALO: (.4278167, .3184602, .2288825),
     MISS: (1 / 65,) * 3}
EXPECTED = {"A": A, "B": {**A, SWITCH: (.3467332, .3143543, .0907658)}}

# name, owner, Z, normal sign, X and Y support
FACES = (("plane", "receiver", 0, 1, -6, 6, -4, 4),
         ("shelf", "receiver", 2, -1, -.5, .5, -1, 1),
         ("front", "foreign", 2, 1, 1.5, 2.5, -1, 1),
         ("inset", "foreign", 1.75, 1, 1.5, 2.25, -.75, .75))
# perturb one feature, designated arm, point, channel
NEGATIVES = (("exclude", "A", SWITCH, 0), ("self", "B", SHELF, 0),
             ("all-lit", "B", SHADOW, 2), ("deleted", "B", FRONT, 0),
             ("plain", "B", SWITCH, 0), ("smooth", "B", SWITCH, 0),
             ("no-post", "B", PEER, 2), ("course-low", "B", PEER, 0),
             ("no-bloom", "B", HALO, 0), ("repeat-center", "B", HALO, 0),
             ("linear", "B", SWITCH, 0))


def need(condition, reason):
    if not condition:
        raise ValueError("finite material: " + reason)


def unit(x, y, z):
    length = hypot(x, y, z)
    return x / length, y / length, z / length


def along(origin, direction, distance):
    return tuple(a + distance * v for a, v in zip(origin, direction, strict=True))


def intersections(origin, ray, end, depth, *, shadow, mutation):
    for name, owner, z, sign, left, right, bottom, top in FACES:
        if (not shadow and sign * ray[2] >= 0) or (owner == "foreign" and mutation == "deleted"):
            continue
        distance = (z - origin[2]) / ray[2]
        x, y, _ = along(origin, ray, distance)
        if 0 < distance < end and left <= x <= right and bottom <= y <= top:
            yield distance, name, owner
    # Slab entry for the translated ordinary peer. Keep the winning axis
    # so that an unexpected side hit cannot count as a front sample.
    near, far, face = 0, end, None
    for axis, (lo, hi) in enumerate(((-.9375, .9375), (1.25, 2.75), (1.75, depth))):
        slope = ray[axis]
        if slope == 0:
            if not lo <= origin[axis] <= hi:
                return
            continue
        t0, t1 = sorted(((lo - origin[axis]) / slope, (hi - origin[axis]) / slope))
        if t0 > near:
            near, face = t0, "peer" if axis == 2 and slope < 0 else "side"
        far = min(far, t1)
    if 0 < near < far:
        yield near, face, "peer"


def pulse(t):
    f = t % 1
    return 16 * f**2 * (1 - f)**2


def derivative(t):
    f = t % 1
    return 32 * f * (1 - f) * (1 - 2 * f)


def mix(lo, hi, weight):
    return tuple(a + (b - a) * weight for a, b in zip(lo, hi, strict=True))


def shade(owner, point, light, distance, occluded, mutation):
    x, y, _ = point
    normal, emission, gain = (0, 0, 1), (0,) * 3, (1,) * 3
    if owner == "receiver":
        u, v = x / 8 + .125, y / 16 + .5
        base = mix((.375, .125, .5), (.875, .75, .125), pulse(u + .375) * pulse(v))
        if mutation == "plain":
            base = (.125,) * 3
        if mutation != "smooth":
            normal = unit(-1.5 * derivative(u) * pulse(v) / 8,
                          -1.5 * pulse(u) * derivative(v) / 16, 1)
    elif owner == "foreign":
        base = (.0625, .125, .875)
    else:
        base, emission = (.125, .25, .125), (1, .5, .125)
        uv = (.5 + x / 8, .5 + (y - 2) / 8)
        weight = max(0, 1 - sum(min(1, max(0, abs(t % 1 - .5) - .25) * 8)**2 for t in uv))
        need(weight == 1, "peer outside rounded plateau")
        course = mix((.125,) * 3, (.75, .25, .0625), 0 if mutation == "course-low" else weight)
        wash = mix((.5,) * 3, (.5, .75, .5), pulse(uv[0]) * pulse(uv[1]))
        if mutation != "no-post":
            gain = tuple(2 * min(1, 2 * c * w) for c, w in zip(course, wash, strict=True))
    cosine = sum(a * b for a, b in zip(light, normal, strict=True))
    flux = 0 if occluded or light[2] <= 0 else max(0, cosine) * 128 * (1 - distance / 32)**2 / (1 + distance**2)
    return tuple((.025 + c * (.04 + flux) + e) * g for c, e, g in zip(base, emission, gain, strict=True))


def sample(i, j, arm, scale, depth, mutation):
    eye = (0, 0, 6)
    ray = unit(scale * (i - 31.5) / 4, scale * (23.5 - j) / 4, -6)
    first = min(intersections(eye, ray, 20, depth, shadow=False, mutation=mutation), default=None)
    if first is None:
        need(ray[1] < 0, "miss above horizon")
        return ("miss", (), ()), (1 / 64,) * 3
    distance, face, owner = first
    point = along(eye, ray, distance)
    delta = (5 - point[0], -point[1], 5 - point[2])
    light, length = unit(*delta), hypot(*delta)
    hits = list(intersections(along(point, light, .008), light, length - .004, depth,
                              shadow=True, mutation=mutation))
    exclude = {"foreign"} if arm == "B" or mutation == "exclude" else set()
    if mutation != "self":
        exclude.add(owner)
    blockers = tuple(sorted(name for _, name, obj in hits if obj not in exclude and mutation != "all-lit"))
    return (face, tuple(sorted(name for _, name, _ in hits)), blockers), shade(
        owner, point, light, length, bool(blockers), mutation)


def expected_support(anchor, dx, arm):
    if anchor == SWITCH:
        both = ("front", "inset")
        return "plane", both, both if arm == "A" else ()
    if anchor == SHELF:
        return "plane", ("shelf",), ()
    if anchor == SHADOW:
        return "plane", ("side",), ("side",)
    if anchor == HALO:
        return ("peer" if dx == -1 else "plane"), (), ()
    return {PEER: "peer", FRONT: "front", MISS: "miss"}[anchor], (), ()


def predict(arm, anchor, scale=1, depth=2.25, mutation=None):
    taps = []
    for dx, dy in product((-1, 0, 1), repeat=2):
        label, color = sample(anchor[0] + dx, anchor[1] + dy, arm, scale, depth, mutation)
        if mutation is None:
            need(label == expected_support(anchor, dx, arm), f"support {anchor}/{dx}/{dy}: {label}")
        weight = max(0, sum(a * b for a, b in zip(color, (.2126, .7152, .0722), strict=True)) - .25)
        taps.append(tuple(a * weight for a in color))
        if dx == dy == 0:
            center = color
    if mutation == "repeat-center":
        taps = [taps[4]] * 9
    rgb = [c + (0 if mutation == "no-bloom" else sum(row[k] for row in taps) / 18)
           for k, c in enumerate(center)]
    return tuple(c if mutation == "linear" else c / (1 + c) for c in rgb)


def difference(left, right):
    return max(abs(a - b) for a, b in zip(left, right, strict=True))


def verify_points(arm, values):
    need(values.keys() == A.keys(), "incomplete anchor set")
    for pixel, expected in EXPECTED[arm].items():
        rgb = values[pixel]
        need(len(rgb) == 3 and all(isfinite(c) for c in rgb) and difference(rgb, expected) <= RADIUS,
             f"{arm} pixel {pixel} out of band: {rgb}")


def rejected(arm, values):
    try:
        verify_points(arm, values)
    except ValueError:
        return
    raise ValueError(f"{arm} accepted the wrong response")


def frame(arm, raw):
    need(len(raw) == FRAME_BYTES, "incomplete readback")
    for r, g, b, a in struct.iter_unpack("<4f", raw):
        need(0 <= r <= 1 and 0 <= g <= 1 and 0 <= b <= 1 and a == 1, "invalid pixel")
    points = {p: struct.unpack_from("<3f", raw, 16 * (64 * p[1] + p[0])) for p in A}
    verify_points(arm, points)
    if arm == "A":
        rejected("B", points)
    return points


def pair(before, after):
    need(after[SWITCH][0] - before[SWITCH][0] > .25, "missing shadow response")
    for p in A.keys() - {SWITCH}:
        need(difference(before[p], after[p]) <= 1 / 64, f"unrelated change at {p}")


def controls():
    nominal = {}
    stress = []
    for scale, depth in product((1, 255 / 256, 257 / 256), (2.25, 2.247, 2.253)):
        delta = 0
        for arm in EXPECTED:
            values = {p: predict(arm, p, scale, depth) for p in A}
            verify_points(arm, values)
            if (scale, depth) == (1, 2.25):
                need(all(difference(c, EXPECTED[arm][p]) <= 1e-6 for p, c in values.items()), "nominal drift")
                nominal[arm] = values
            delta = max(delta, *(difference(c, nominal[arm][p]) for p, c in values.items()))
        need(delta < RADIUS / 5, "stress response drift")
        stress.append([scale, depth, round(delta, 8)])
    pair(nominal["A"], nominal["B"])
    rejected("B", nominal["A"])
    gaps = {}
    for mutation, arm, p, k in NEGATIVES:
        wrong = predict(arm, p, mutation=mutation)
        gap = abs(wrong[k] - nominal[arm][p][k])
        need(gap > 8 * RADIUS, mutation + " lost designated separation")
        rejected(arm, {**nominal[arm], p: wrong})
        gaps[mutation] = round(gap, 8)
    return dict(stresses=stress, separations=gaps, stale_rejected=True,
                nominal={a: [[*p, *(round(c, 8) for c in colors)] for p, colors in v.items()]
                         for a, v in nominal.items()})
