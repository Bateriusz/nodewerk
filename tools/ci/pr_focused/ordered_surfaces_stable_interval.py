"""Outward operation replay for the fixed source stable-depth samples.

This is not a GPU receipt. Basic scalar operations use exact rational
nearest-even rounding. Strict division allows reciprocal error; the view dot
product admits worst separate-operation FMad error and every product order.
An actual raster observation must still consume the remaining depth budget.
"""
from argparse import ArgumentParser
from fractions import Fraction as F
from hashlib import sha256
from itertools import permutations, product
from pathlib import Path
import json
import math
import struct
import sys

U = F(1, 1 << 24)
NORMAL_ERROR = F(27, 1 << 24)
SNAP_ERROR = F(1, 256)
COORDINATE_CEILING = F(1, 128)
DEPTH_CEILING = F(3, 1000000)


def bits(x):
    return struct.unpack('<I', struct.pack('<f', x))[0]


def value(word):
    return struct.unpack('<f', struct.pack('<I', word))[0]


def rn(x):
    """Correct rational RNE, with neighbor certification and output FTZ."""
    x = F(x)
    if not x:
        return F(0)
    sign = -1 if x < 0 else 1
    magnitude = abs(x)
    proposed = bits(float(magnitude))
    assert proposed < 0x7f800000
    candidates = range(max(0, proposed-1), min(0x7f800000, proposed+2))
    word = min(candidates, key=lambda w: (abs(F(value(w))-magnitude), w & 1))
    return F(sign*value(word)) if word >= 0x00800000 else F(0)


class I:
    def __init__(self, lo, hi=None):
        self.lo, self.hi = F(lo), F(lo if hi is None else hi)
        assert self.lo <= self.hi

    def point(self):
        assert self.lo == self.hi, (float(self.lo), float(self.hi))
        return self.lo

    def __neg__(self):
        return I(-self.hi, -self.lo)

    def __add__(self, other):
        other = interval(other)
        return I(rn(self.lo+other.lo), rn(self.hi+other.hi))

    __radd__ = __add__

    def __sub__(self, other):
        return self+-interval(other)

    def __rsub__(self, other):
        return interval(other)+-self

    def __mul__(self, other):
        other = interval(other)
        values = [a*b for a, b in product((self.lo, self.hi), (other.lo, other.hi))]
        return I(rn(min(values)), rn(max(values)))

    __rmul__ = __mul__

    def divide(self, other):
        other = interval(other)
        assert other.lo > 0
        # D3D reciprocal may differ by one ULP, at most relative2u.
        reciprocal = I((1-2*U)/other.hi, (1+2*U)/other.lo)
        return self*reciprocal

    def expanded(self, error):
        return I(self.lo-error, self.hi+error)

    def serial(self):
        return [math.nextafter(float(self.lo), -math.inf), math.nextafter(float(self.hi), math.inf)]


def interval(x):
    return x if isinstance(x, I) else I(x)


def vec(values):
    return tuple(interval(x) for x in values)


def vadd(a, b):
    return tuple(x+y for x, y in zip(a, b, strict=True))


def vmul(a, b):
    return tuple(x*y for x, y in zip(a, b, strict=True))


def scale(a, s):
    return tuple(x*s for x in a)


def rotate(p, matrix):
    return tuple((p[0]*matrix[0][j]+p[1]*matrix[1][j])+p[2]*matrix[2][j] for j in range(3))


def fmad(a, b, c):
    # FMad accuracy is bounded by the worst separate multiply/add expansion;
    # do not assume that its implementation chooses one of two exact results.
    products = [x*y for x, y in product((a.lo, a.hi), (b.lo, b.hi))]
    exact = [p+z for p, z in product(products, (c.lo, c.hi))]
    def half_ulp(magnitude):
        proposed = bits(float(abs(magnitude)))
        exponent = max(1, (proposed >> 23) & 255)-127-24
        return F(2)**exponent
    product_error = half_ulp(max(map(abs, products)))
    add_error = half_ulp(max(map(abs, exact))+product_error)
    return I(min(exact)-product_error-add_error, max(exact)+product_error+add_error)


def view_dot(a, b):
    values = []
    for order in permutations(range(3)):
        x, y, z = order
        values.append(fmad(a[z], b[z], fmad(a[y], b[y], a[x]*b[x])))
    return I(min(v.lo for v in values), max(v.hi for v in values))


def sincos(turn):
    turn = interval(turn).point()
    sign = -1 if turn < 0 else 1
    absolute = I(abs(turn))
    q = int((absolute*4).point()//1)
    r = absolute-I(q)*F(1, 4)
    if r.point() > F(1, 8):
        r, q = r-F(1, 4), q+1
    a = r*value(0x40c90fdb)
    z = a*a
    s = I(value(0xb2d7322b))
    for word in (0x3638ef1d, 0xb9500d01, 0x3c088889, 0xbe2aaaab, 0x3f800000):
        s = value(word)+z*s
    s = a*s
    c = I(value(0x310f76c7))
    for word in (0xb493f27e, 0x37d00d01, 0xbab60b61, 0x3d2aaaab, 0xbf000000, 0x3f800000):
        c = value(word)+z*c
    s, c = ((s, c), (c, -s), (-s, -c), (-c, s))[q & 3]
    return (s if sign > 0 else -s), c


def euler(turns):
    (sx, cx), (sy, cy), (sz, cz) = map(sincos, turns)
    return ((cy*cz, cy*sz, -sy),
            (-cx*sz+sx*sy*cz, cx*cz+sx*sy*sz, sx*cy),
            (sx*sz+cx*sy*cz, -sx*cz+cx*sy*sz, cx*cy))


def phase(clock, tick, duration):
    n, d = clock['numerator'], clock['denominator']
    q = min(clock['span'], clock['offset']+(min(tick, duration)*n+clock['remainder'])//d)
    assert clock['span'] == 1 << 20
    return I(F(q, clock['span']))


def track(term, u, *, unit_span=False):
    assert term['interpolation'] == 'linear'
    p = term['phase']
    t = u*p['multiply']+p['add']
    if p['repeat']:
        t = t-int(t.point()//1)
    else:
        t = I(max(0, min(1, t.point())))
    keys = term['keys']
    if t.point() <= keys[0][0]:
        result = vec(keys[0][1])
    elif t.point() >= keys[-1][0]:
        result = vec(keys[-1][1])
    else:
        k = max(i for i in range(len(keys)-1) if t.point() >= keys[i][0])
        numerator = t-keys[k][0]
        denominator = I(keys[k+1][0])-keys[k][0]
        if unit_span:
            # The two-key source model has constant dt1. The actual DXIL
            # contains no divide here; two remaining fdiv are the common terms.
            assert denominator.point() == 1 and len(keys) == 2
            ratio = numerator
        else:
            ratio = numerator.divide(denominator)
        delta = vadd(vec(keys[k+1][1]), (-x for x in vec(keys[k][1])))
        result = vadd(vec(keys[k][1]), scale(delta, ratio))
    return scale(result, term['gain'])


def model(p, spec, u):
    for stage in spec['stages']:
        turns, translation = vec(stage['rotation_turns']), vec(stage['translation'])
        for term in stage['terms']:
            assert term['channel'] == 'transform.rotation'
            turns = vadd(turns, track(term, u, unit_span=True))
        p = vadd(rotate(vmul(p, vec(stage['scale'])), euler(turns)), translation)
    return p


def camera(scene, u):
    k0, k1 = scene.camera['keys']
    assert (k0['time'], k1['time'], k0['zoom'], k1['zoom'], scene.camera['time_scale']) == (0, 1, 1, 1, 1)
    t = u
    h0 = ((2*t)*t)*t-(3*t)*t+1
    h1 = ((-2*t)*t)*t+(3*t)*t
    h2 = (t*t)*t-(2*t)*t+t
    h3 = (t*t)*t-t*t
    def hermite(a, b):
        a, b = interval(a), interval(b)
        delta = b-a
        return ((h0*a+h1*b)+h2*delta)+h3*delta
    eye = tuple(hermite(a, b) for a, b in zip(k0['position'], k1['position']))
    turns = tuple(hermite(a, b) for a, b in zip(k0['rotation_turns'], k1['rotation_turns']))
    zoom = hermite(1, 1)
    common = vec((0, 0, 0))
    for stage in scene.scene_translation['stages']:
        translation = vec(stage['translation'])
        for term in stage['terms']:
            assert term['channel'] == 'transform.position'
            translation = vadd(translation, track(term, u))
        common = vadd(common, translation)
    return vadd(eye, (-x for x in common)), euler(turns), zoom


def project(scene, world, eye, rotation, zoom):
    relative = vadd(world, (-x for x in eye))
    view = tuple(view_dot(relative, row) for row in rotation)
    near, far = scene.camera['near'], scene.camera['far']
    a, b = value(bits(far/(far-near))), value(bits(near*far/(far-near)))
    clip = (view[0]*zoom, (view[1]*zoom)*value(bits(scene.aspect[0]/scene.aspect[1])), view[2]*a-b, view[2])
    assert clip[3].lo > near and clip[3].hi < far
    assert clip[2].lo > 0 and clip[2].hi < clip[3].lo
    assert all(v.lo > -clip[3].lo and v.hi < clip[3].lo for v in clip[:2])
    x, y, depth = (v.divide(clip[3]) for v in clip[:3])
    vx, vy, w, h = scene.viewport
    # Outward viewport operation envelope, then a full1/256-pixel allowance
    # (larger than the nearest-half-grid error). Include a fused alternative.
    sx = (x+1)*(w/2)+vx
    sy = (1-y)*(h/2)+vy
    fx = fmad(x, I(w/2), I(vx+w/2))
    fy = fmad(-y, I(h/2), I(vy+h/2))
    sx = I(min(sx.lo, fx.lo), max(sx.hi, fx.hi)).expanded(SNAP_ERROR)
    sy = I(min(sy.lo, fy.lo), max(sy.hi, fy.hi)).expanded(SNAP_ERROR)
    return (sx, sy, depth), clip


def main(argv=None):
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('root', type=Path)
    parser.add_argument('graph', type=Path)
    parser.add_argument('manifest', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--vertices', type=Path)
    args = parser.parse_args(argv)
    sys.path.insert(0, str(args.root/'tools'))
    import nw03_compiler as compiler
    import nw06_retained as retained
    import nw06_retained_motion as motion
    import nw06_retained_prototype as prototype

    manifest = json.loads(args.manifest.read_text())
    assert manifest['graph_sha256'] == sha256(args.graph.read_bytes()).hexdigest()
    scene = retained.read(compiler.load_graph(args.graph))
    assert scene.viewport == (240, 0, 1440, 1080) and scene.aspect == (4, 3)
    vertices = [prototype.evaluate(packet) for packet in scene.prototypes]
    observed = None
    if args.vertices:
        observed = list(struct.iter_unpack('<8f', args.vertices.read_bytes()))
        assert len(observed) == 3*sum(scene.triangles)
        for ordinal, group in enumerate(vertices):
            start = 3*sum(scene.triangles[:ordinal+2])
            for expected, actual in zip(group, observed[start:start+len(group)], strict=True):
                assert struct.pack('<3f', *expected[:3]) == struct.pack('<3f', *actual[:3])
                assert all(abs(F(a)-F(b)) <= NORMAL_ERROR for a, b in zip(actual[3:6], expected[3:6]))

    # Frozen reference arithmetic is the same declared staged track input
    # domain as preregistration. Its binary64 values define nominal vertices;
    # the actual HLSL operation intervals are generated independently above.
    def nominal_euler(t):
        sx, sy, sz = [math.sin(x*math.tau) for x in t]
        cx, cy, cz = [math.cos(x*math.tau) for x in t]
        return ((cy*cz, cy*sz, -sy), (-cx*sz+sx*sy*cz, cx*cz+sx*sy*sz, sx*cy),
                (sx*sz+cx*sy*cz, -sx*cz+cx*sy*sz, cx*cy))
    def nominal_rotate(p, matrix):
        return tuple(sum(p[k]*matrix[k][j] for k in range(3)) for j in range(3))

    rows = []
    for fixed in manifest['rows']:
        tick = fixed['tick']
        u = phase(scene.surface_models[0]['clock'], tick, scene.duration)
        eye, view_matrix, zoom = camera(scene, u)
        k0, k1 = scene.camera['keys']
        nominal_eye = tuple(a+float(u.point())*(b-a) for a, b in zip(k0['position'], k1['position']))
        nominal_turns = tuple(a+float(u.point())*(b-a) for a, b in zip(k0['rotation_turns'], k1['rotation_turns']))
        for _, _, translation in motion.evaluate(scene.scene_translation, tick, scene.duration)[2]:
            nominal_eye = tuple(x-y for x, y in zip(nominal_eye, translation))
        nominal_view = tuple(zip(*nominal_euler(nominal_turns)))
        background = next(b for b in scene.surfaces if b['prototype'] == 3 and b['source_pass'] == 0)
        groups = [(scene.surfaces[0], 0, fixed['body'])]
        groups += [(background, j, item) for j, item in enumerate(fixed['background'])]
        receipts = []
        for batch, instance, chosen in groups:
            ordinal = batch['prototype']-2
            start = 3*sum(scene.triangles[:batch['prototype']])
            repeat = (vec((1, 0, 0)), vec((0, 1, 0)), vec((0, 0, 1)))
            step = euler(vec(batch['rotation_step_turns']))
            nominal_repeat = ((1., 0., 0.), (0., 1., 0.), (0., 0., 1.))
            nominal_step = nominal_euler(batch['rotation_step_turns'])
            for _ in range(instance):
                repeat = tuple(rotate(row, step) for row in repeat)
                nominal_repeat = tuple(nominal_rotate(row, nominal_step) for row in nominal_repeat)
            selected = range(3*chosen['triangle'], 3*chosen['triangle']+3)
            actual_points, nominal_points, clips = [], [], []
            for index in selected:
                vertex = vertices[ordinal][index]
                position = vec(vertex[:3])
                normal = (vec(observed[start+index][3:6]) if observed else
                          tuple(I(x).expanded(NORMAL_ERROR) for x in vertex[3:6]))
                position = vadd(position, scale(normal, I(instance)*batch['normal_step']))
                position = scale(scale(rotate(position, repeat), batch['inner_scale']), batch['batch_scale'])
                world = model(position, scene.surface_models[batch['model']], u)
                projected, clip = project(scene, world, eye, view_matrix, zoom)
                actual_points.append(projected)
                clips.append([v.serial() for v in clip])
                p = tuple(x+n*(instance*batch['normal_step']) for x, n in zip(vertex[:3], vertex[3:6]))
                p = tuple(x*batch['inner_scale']*batch['batch_scale'] for x in nominal_rotate(p, nominal_repeat))
                for s, t, d in motion.evaluate(scene.surface_models[batch['model']], tick, scene.duration)[2]:
                    p = tuple(x+y for x, y in zip(nominal_rotate(tuple(a*b for a, b in zip(p, s)), nominal_euler(t)), d))
                v = nominal_rotate(tuple(x-y for x, y in zip(p, nominal_eye)), nominal_view)
                near, far = scene.camera['near'], scene.camera['far']
                nominal_points.append((240+720*(1+v[0]/v[2]), 540*(1-v[1]*4/3/v[2]),
                                       far/(far-near)-near*far/(far-near)/v[2]))
            coordinate = max(max(abs(q.lo-F(n)), abs(q.hi-F(n)))
                             for actual, nominal in zip(actual_points, nominal_points)
                             for q, n in zip(actual[:2], nominal[:2]))
            vertex_depth = max(max(abs(actual[2].lo-F(nominal[2])), abs(actual[2].hi-F(nominal[2])))
                               for actual, nominal in zip(actual_points, nominal_points))
            q0, q1, q2 = [tuple(F(v) for v in point) for point in nominal_points]
            m00, m01, m10, m11 = q0[0]-q2[0], q1[0]-q2[0], q0[1]-q2[1], q1[1]-q2[1]
            determinant = m00*m11-m01*m10
            inverse = ((m11/determinant, -m01/determinant), (-m10/determinant, m00/determinant))
            norm = max(sum(abs(x) for x in row) for row in inverse)
            beta = 4*COORDINATE_CEILING*norm
            assert beta < 1
            perturb = 3*COORDINATE_CEILING*norm/(1-beta)
            barycentrics = []
            left, top, right, bottom = fixed['crop']
            for y in range(top, bottom):
                for x in range(left, right):
                    delta = F(2*x+1, 2)-q2[0], F(2*y+1, 2)-q2[1]
                    b0, b1 = (sum(a*b for a, b in zip(row, delta)) for row in inverse)
                    barycentrics.append((b0, b1, 1-b0-b1))
            assert min(x for row in barycentrics for x in row) > 2*perturb
            geometric = (abs(q0[2]-q2[2])+abs(q1[2]-q2[2]))*perturb
            assert geometric < F(2, 1000000)
            assert math.isclose(float(geometric), chosen['geometric_depth_error'], rel_tol=1e-12)
            analytic = geometric+vertex_depth
            assert coordinate <= COORDINATE_CEILING, (tick, instance, 'coordinate', float(coordinate))
            assert analytic < DEPTH_CEILING, (tick, instance, 'depth', float(analytic))
            receipts.append(dict(prototype=batch['prototype'], instance=instance, triangle=chosen['triangle'],
                screen_coordinate_error=math.nextafter(float(coordinate), math.inf),
                vertex_depth_error=math.nextafter(float(vertex_depth), math.inf),
                geometric_depth_error=math.nextafter(float(geometric), math.inf),
                analytic_geometry_depth_error=math.nextafter(float(analytic), math.inf),
                remaining_observed_interpolation_budget=math.nextafter(float(DEPTH_CEILING-analytic), -math.inf),
                nominal_projected=nominal_points, projected_intervals=[[v.serial() for v in p] for p in actual_points],
                clip_intervals=clips))
        rows.append(dict(tick=tick, crop=fixed['crop'], triangles=receipts))
    receipt = dict(graph_sha256=manifest['graph_sha256'], manifest_sha256=sha256(args.manifest.read_bytes()).hexdigest(),
        vertices_sha256=sha256(args.vertices.read_bytes()).hexdigest() if args.vertices else None,
        observed_initialization=bool(args.vertices), native_raster_acceptance=False, samples=54,
        coordinate_ceiling=float(COORDINATE_CEILING), depth_ceiling=float(DEPTH_CEILING),
        scope='Emitted operation and geometry enclosure. Native isolated-triangle D32 observations must still fit the frozen depth budget; no portable raster interpolation algorithm is assumed.', rows=rows)
    args.output.write_text(json.dumps(receipt, indent=2, sort_keys=True)+'\n')
    all_triangles = [t for row in rows for t in row['triangles']]
    print(json.dumps(dict(triangles=len(all_triangles), samples=54,
        max_coordinate_error=max(r['screen_coordinate_error'] for r in all_triangles),
        max_analytic_depth_error=max(r['analytic_geometry_depth_error'] for r in all_triangles),
        minimum_native_budget=min(r['remaining_observed_interpolation_budget'] for r in all_triangles))))


if __name__ == '__main__':
    main()
