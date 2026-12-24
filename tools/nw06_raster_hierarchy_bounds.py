"""Finite affine admission, including a 64-subinterval point-distance cover.

Each smooth interval is enclosed by a line and an outward second-derivative
remainder. Quantized TCB and binary32 matrix error are separate allowances;
there is no sampled-distance-only acceptance path. Failed covers fail closed.
"""

from math import ceil, cos, floor, hypot, inf, nextafter, pi, sin, sqrt
import struct

from nw06_raster import fail
from nw06_raster_motion import _rounding_bound


def _out(lo, hi):
    return nextafter(lo, -inf), nextafter(hi, inf)


def _add(a, b):
    return _out(a[0]+b[0], a[1]+b[1])


def _mul(a, b):
    products = (a[0]*b[0], a[0]*b[1], a[1]*b[0], a[1]*b[1])
    return _out(min(products), max(products))


def _scale(a, value):
    return _mul(a, (value, value))


def _trig(a, cosine=False):
    fn = cos if cosine else sin
    lo, hi = a
    if hi-lo >= 2*pi:
        return -1., 1.
    values = [fn(lo), fn(hi)]
    shift = 0 if cosine else pi/2
    for k in range(ceil((lo-shift)/pi), floor((hi-shift)/pi)+1):
        values.append(1. if k % 2 == 0 else -1.)
    return _out(min(values), max(values))


def _constant(value):
    return ((value, value), (0., 0.), (0., 0.))


def _jadd(a, b):
    return tuple(_add(x, y) for x, y in zip(a, b, strict=True))


def _jmul(a, b):
    return (_mul(a[0], b[0]), _add(_mul(a[1], b[0]), _mul(a[0], b[1])),
            _add(_add(_mul(a[2], b[0]), _scale(_mul(a[1], b[1]), 2)), _mul(a[0], b[2])))


def _jscale(a, value):
    return tuple(_scale(v, value) for v in a)


def _jsin(a, cosine=False):
    s, c = _trig(a[0]), _trig(a[0], True)
    if cosine:
        return c, _scale(_mul(s, a[1]), -1), _scale(_add(_mul(c, _mul(a[1], a[1])), _mul(s, a[2])), -1)
    return s, _mul(c, a[1]), _add(_scale(_mul(s, _mul(a[1], a[1])), -1), _mul(c, a[2]))


def _curve(curve, begin, end):
    middle = (begin+end)/2
    if middle <= curve.keys[0][0]/65536:
        return tuple(_constant(a+b) for a, b in zip(curve.keys[0][1], curve.base, strict=True))
    if middle >= curve.keys[-1][0]/65536:
        return tuple(_constant(a+b) for a, b in zip(curve.keys[-1][1], curve.base, strict=True))
    segment = next(s for s in curve.segments if middle < s.end/65536)
    origin, span = segment.begin/65536, (segment.end-segment.begin)/65536
    t = _out((begin-origin)/span, (end-origin)/span)
    result = []
    for coefficients, base in zip(zip(*segment.coefficients, strict=True), curve.base, strict=True):
        a, b, c, d = coefficients
        value = _add(_mul(_add(_mul(_add(_scale(t, d), (c, c)), t), (b, b)), t), (a+base, a+base))
        derivative = _scale(_add(_mul(_add(_scale(t, 3*d), (2*c, 2*c)), t), (b, b)), 1/span)
        second = _scale(_add(_scale(t, 6*d), (2*c, 2*c)), 1/(span*span))
        result.append((value, derivative, second))
    return tuple(result)


def _rotation(angles):
    sx, sy, sz = (_jsin(_jscale(x, 2*pi)) for x in angles)
    cx, cy, cz = (_jsin(_jscale(x, 2*pi), True) for x in angles)
    return ((_jmul(cy, cz), _jmul(cy, sz), _jscale(sy, -1)),
            (_jadd(_jscale(_jmul(cx, sz), -1), _jmul(_jmul(sx, sy), cz)),
             _jadd(_jmul(cx, cz), _jmul(_jmul(sx, sy), sz)), _jmul(sx, cy)),
            (_jadd(_jmul(sx, sz), _jmul(_jmul(cx, sy), cz)),
             _jadd(_jscale(_jmul(sx, cz), -1), _jmul(_jmul(cx, sy), sz)), _jmul(cx, cy)))


def _identity():
    return tuple(tuple(_constant(float(i == j)) for j in range(4)) for i in range(4))


def _product(a, b):
    return tuple(tuple(_jadd(_jadd(_jmul(a[i][0], b[0][j]), _jmul(a[i][1], b[1][j])),
                                  _jadd(_jmul(a[i][2], b[2][j]), _jmul(a[i][3], b[3][j])))
                       for j in range(4)) for i in range(4))


def _matrix(path, bank, begin, end):
    value = _identity()
    for n, node in enumerate(path):
        transform = node.transform
        for i, stage in enumerate(transform.stages):
            last = i == len(transform.stages)-1
            angles = (_curve(transform.rotation, begin, end) if last and transform.rotation else
                      tuple(_constant(x) for x in stage["rotation_turns"]))
            shift = (_curve(transform.translation, begin, end) if last and transform.translation else
                     tuple(_constant(x) for x in stage["translation"]))
            rotation = _rotation(angles)
            local = tuple(tuple(_jscale(x, scale) for x in row)+(_constant(0.),)
                          for row, scale in zip(rotation, stage["scale"], strict=True)) + (shift+(_constant(1.),),)
            value = _product(value, local)
        if n == 0:
            value = _product(value, tuple(tuple(_constant(x) for x in row) for row in bank))
    return value


def _curve_error(curve):
    if curve is None:
        return 0.
    return max((_rounding_bound(row) for segment in curve.segments
                for row in zip(*segment.coefficients, strict=True)), default=0.) + .5/65536


def _error_radius(path, bank, mesh_radius, normal_radius):
    radius, error, normal = mesh_radius, 0., normal_radius
    for n, node in enumerate(path):
        transform = node.transform
        for i, stage in enumerate(transform.stages):
            last = i == len(transform.stages)-1
            scale = max(stage["scale"])
            radius *= scale; error *= scale; normal /= min(stage["scale"])
            # Euler rotations are orthogonal; perturbing each Euler angle is
            # bounded by its angle in radians, in application order.
            angle_error = 6*pi*_curve_error(transform.rotation) if last else 0.
            error += (radius+error)*angle_error
            shift = (hypot(*(max(abs(a), abs(b)) for a, b in transform.translation.bounds))
                     if last and transform.translation else hypot(*stage["translation"]))
            radius += shift
            error += sqrt(3)*_curve_error(transform.translation) if last else 0.
            error += (1+radius+error)*2**-13
            normal *= 1+2**-13
            if normal > 128:
                fail("hierarchy normal", "intermediate normal exceeds 128")
        if n == 0:
            radius = radius*(1+2**-12)+hypot(*bank[3][:3])
            error = error*(1+2**-12)+(1+radius)*2**-13
            normal *= 1+2**-11
            if normal > 128:
                fail("hierarchy normal", "bank normal exceeds 128")
    return radius+error, error, normal


def _point(matrix, point, derivative=0):
    return tuple(sum(value*sum(matrix[j][k][derivative])/2 for j, value in enumerate((*point, 1.)))
                 for k in range(3))


def _box(matrix, low, high, error):
    result = []
    for k in range(3):
        value = matrix[3][k][0]
        for j in range(3):
            value = _add(value, _mul((low[j], high[j]), matrix[j][k][0]))
        result.append((value[0]-error, value[1]+error))
    return tuple(result)


def _box_distance(box, point):
    return hypot(*(max(0., lo-p, p-hi) for (lo, hi), p in zip(box, point, strict=True)))


def _line_distance(point, velocity, target, half_width):
    delta = tuple(a-b for a, b in zip(point, target, strict=True))
    squared = sum(v*v for v in velocity)
    t = max(-half_width, min(half_width, -sum(a*b for a, b in zip(delta, velocity, strict=True))/squared)) if squared else 0.
    return hypot(*(a+t*b for a, b in zip(delta, velocity, strict=True)))


def admit(scene):
    receipts = []
    for group_id, group in enumerate(scene.groups):
        proto = scene.prototypes[group.prototype]
        dynamic = group.prototype == scene.actor
        if dynamic:
            mesh_radius, normal_radius, uv_radius = 64., 1.001, 46.
        else:
            rows = tuple(struct.iter_unpack("<8f", proto.vertex_bytes))
            points = tuple(dict.fromkeys(row[:3] for row in rows))
            low = tuple(min(p[i] for p in points) for i in range(3))
            high = tuple(max(p[i] for p in points) for i in range(3))
            mesh_radius = max(hypot(*p) for p in points)
            normal_radius = max(hypot(*r[3:6]) for r in rows)
            uv_radius = max(hypot(*r[6:]) for r in rows)
        path = tuple(scene.path(group.scene))
        curves = tuple(c for node in path for c in (node.transform.translation, node.transform.rotation) if c is not None)
        cuts = sorted({0., 1., *(phase/65536 for c in curves for phase, _ in c.keys)})
        intervals = tuple((a+(b-a)*i/64, a+(b-a)*(i+1)/64)
                          for a, b in zip(cuts, cuts[1:]) for i in range(64)) if curves else ((0., 0.),)
        materials = scene.materials[group.prototype]
        lamps = tuple(light["position"] for kind, light in scene.lights if kind == "point" and light["amplitude"]
                      and any(material["light_mask"] & light["mask"] and
                              (any(material["ambient"]) or any(material["diffuse"]) or
                               material["specular_mode"] == "camera_local" and any(material["specular"]))
                              for material in materials))
        nearest = inf
        for bank in scene.banks[group.bank].matrices():
            coarse, error, normal = _error_radius(path, bank, mesh_radius, normal_radius)
            if dynamic and (not coarse <= 128 or lamps):
                fail("skinned hierarchy", "moving mesh requires directional lights and a proven world bound 128")
            world_bound = coarse if coarse <= 128 else 0.
            outside = min((hypot(*lamp)-coarse for lamp in lamps), default=inf)
            check_intervals = () if coarse <= 128 and outside >= 2**-8 else intervals
            if outside >= 2**-8:
                nearest = min(nearest, outside)
            for begin, end in check_intervals:
                matrix = _matrix(path, bank, begin, end)
                box = _box(matrix, low, high, error)
                box_radius = hypot(*(max(abs(a), abs(b)) for a, b in box))
                if coarse > 128 and box_radius <= 128:
                    world_bound = max(world_bound, box_radius)
                candidates = tuple(lamp for lamp in lamps if _box_distance(box, lamp) < 2**-8)
                if coarse <= 128 and not candidates or coarse > 128 and box_radius <= 128 and not candidates:
                    nearest = min(nearest, *(_box_distance(box, lamp) for lamp in lamps)) if lamps else nearest
                    continue
                mid, half = (begin+end)/2, (end-begin)/2
                center = _matrix(path, bank, mid, mid)
                second = tuple(tuple(max(map(abs, matrix[j][k][2])) for k in range(3)) for j in range(4))
                for point in points:
                    position, velocity = _point(center, point), _point(center, point, 1)
                    remainder = hypot(*(sum(abs(v)*second[j][k] for j, v in enumerate((*point, 1.)))
                                        for k in range(3))) * half*half/2 + error
                    radius = max(hypot(*(p-half*v for p, v in zip(position, velocity, strict=True))),
                                 hypot(*(p+half*v for p, v in zip(position, velocity, strict=True))))+remainder
                    if radius > 128:
                        fail("hierarchy position", "64-subinterval cover does not prove the world bound 128")
                    world_bound = max(world_bound, radius)
                    for lamp in candidates:
                        distance = max(0., _line_distance(position, velocity, lamp, half)-remainder)
                        if distance < 2**-8:
                            fail("hierarchy point light", "64-subinterval outward cover does not prove distance >= 2^-8")
                        nearest = min(nearest, distance)
            view = world_bound/4+scene.camera["source_euler"].eye_radius
            if view >= 128:
                fail("hierarchy camera", "view position exceeds the finite raster domain")
            for material in materials:
                magnitude = normal if material["normal_mode"] == "source" else 1.
                coordinates = {"uv0": uv_radius, "camera_position": view*4, "camera_normal": magnitude,
                               "camera_reflection": 2*magnitude*magnitude+1}
                bound = coordinates[material["coordinates"]]*max(map(abs, material["uv_scale"]))
                if bound*(1+2**-16)+hypot(*material["uv_translation"]) > 1024:
                    fail("hierarchy material", "projection coordinates exceed 1024")
            receipts.append((group_id, world_bound, normal, None if nearest == inf else nearest, len(intervals)))
    return tuple(receipts)
