"""Private RDL7 numeric-design probe, not an engine implementation.

Finite canonical packet topology is an input. Position arithmetic is replayed
with an independent exact-rational RNE audit. Normal intervals admit the full
documented D3D reciprocal / rsqrt error, not the host libm result alone.
"""
from __future__ import annotations

from collections import Counter
from fractions import Fraction
from functools import lru_cache
from pathlib import Path
import argparse
import hashlib
import json
import math
import struct
import sys
import time


def bits(x):
    return struct.unpack('<I', struct.pack('<f', x))[0]


def val(x):
    return struct.unpack('<f', struct.pack('<I', x))[0]


def f32(x):
    y = val(bits(x))
    assert math.isfinite(y)
    return math.copysign(0., y) if abs(y) < 2.**-126 else y


def outward_sqrt(exact):
    value = math.sqrt(float(exact))
    while Fraction.from_float(value)**2 < exact:
        value = math.nextafter(value, math.inf)
    return value


@lru_cache(maxsize=131072)
def rational(x):
    return Fraction.from_float(x)


def neighbor(x, direction):
    word = bits(x)
    if not x:
        return val(1 if direction > 0 else 0x80000001)
    return val(word + (1 if (x > 0) == (direction > 0) else -1))


class PositionAudit:
    def __init__(self):
        self.ops = Counter()
        self.halfway = Counter()
        self.minimum = math.inf
        self.maximum = 0.
        self.halfway_examples = []

    def op(self, kind, a, b):
        exact = rational(a) + rational(b) if kind == 'add' else rational(a) * rational(b)
        result = f32(a + b if kind == 'add' else a * b)
        self.ops[kind] += 1
        distance = abs(rational(result) - exact)
        for side in (-1, 1):
            other = neighbor(result, side)
            alternative = abs(rational(other) - exact)
            assert distance <= alternative, (kind, a, b, result, other)
            if distance == alternative and distance:
                assert bits(result) & 1 == 0
                self.halfway[kind] += 1
                if len(self.halfway_examples) < 12:
                    self.halfway_examples.append([kind, hex(bits(a)), hex(bits(b)), hex(bits(result))])
        if result:
            self.minimum = min(self.minimum, abs(result))
        self.maximum = max(self.maximum, abs(result))
        return result


def positions(spec, t, caps, audit):
    mul = lambda a, b: audit.op('mul', a, b)
    add = lambda a, b: audit.op('add', a, b)
    if spec.kind == 'box':
        p = [tuple(add(float(k), -.5) for k in key) for key in t['SeedKey']]
        for prior, count, first, _ in t['Level']:
            assert len(p) == prior
            result = []
            for row in range(first, first + count):
                start, end = t['StencilOffset'][row][0], t['StencilOffset'][row + 1][0]
                q = [0., 0., 0.]
                for src, word in t['Term'][start:end]:
                    q = [add(q[k], mul(p[src][k], val(word))) for k in range(3)]
                result.append(tuple(q))
            p = result
        return p
    p = []
    for j, row in enumerate(t['Latitude']):
        sine, y = map(val, row)
        for k in range(spec.sectors):
            x, z = map(val, t['Longitude'][(k + (j > 0)) % spec.sectors])
            p.append((mul(x, sine), y, mul(z, sine)))
    # This is the proposed frozen exact nearest-even 1/N word, not fdiv.
    inverse = f32(1 / spec.sectors)
    exact = Fraction(1, spec.sectors)
    assert all(abs(rational(inverse) - exact) <= abs(rational(neighbor(inverse, side)) - exact)
               for side in (-1, 1))
    for cap in caps:
        q = [0., 0., 0.]
        for vertex in cap:
            q = [add(q[k], mul(p[vertex][k], inverse)) for k in range(3)]
        p.append(tuple(q))
    return p


def rounded_interval(lo, hi):
    # Adjacent binary64 endpoints enclose the real operation evaluated below;
    # monotonic binary32 RNE then encloses every permitted binary32 result.
    return f32(math.nextafter(lo, -math.inf)), f32(math.nextafter(hi, math.inf))


def iadd(a, b):
    return rounded_interval(a[0] + b[0], a[1] + b[1])


def imul(a, b):
    products = (a[0]*b[0], a[0]*b[1], a[1]*b[0], a[1]*b[1])
    return rounded_interval(min(products), max(products))


def isquare(a):
    low = 0. if a[0] <= 0 <= a[1] else min(a[0]*a[0], a[1]*a[1])
    high = max(a[0]*a[0], a[1]*a[1])
    return rounded_interval(low, high)


@lru_cache(maxsize=131072)
def reciprocal(a):
    assert a[0] > 0
    # A one-ULP reciprocal has relative error at most 2^-23.  Multiplication
    # by 1 is exact; use a larger closed interval before binary32 rounding.
    error = 2.**-23
    lo, hi = rounded_interval((1/a[1])*(1-error), (1/a[0])*(1+error))
    # Certify that the neighboring floats outside our interval cannot satisfy
    # the exact specified reciprocal tolerance. Host division only proposes
    # endpoints; this rational check supplies the enclosure.
    while rational(neighbor(lo, -1))*rational(a[1]) >= rational(1-error):
        lo = neighbor(lo, -1)
    while rational(neighbor(hi, 1))*rational(a[0]) <= rational(1+error):
        hi = neighbor(hi, 1)
    return lo, hi


@lru_cache(maxsize=131072)
def rsqrt(a):
    assert a[0] > 0
    # D3D11.3 22.10.19: relative rsqrt error <= 2^-21.
    error = 2.**-21
    lo, hi = rounded_interval((1/math.sqrt(a[1]))*(1-error), (1/math.sqrt(a[0]))*(1+error))
    # Squaring positive endpoints gives an exact rational certificate and
    # avoids assuming that host sqrt itself is a universal GPU error bound.
    while rational(neighbor(lo, -1))**2*rational(a[1]) >= rational(1-error)**2:
        lo = neighbor(lo, -1)
    while rational(neighbor(hi, 1))**2*rational(a[0]) <= rational(1+error)**2:
        hi = neighbor(hi, 1)
    return lo, hi


def dot(v):
    return f32(f32(f32(v[0]*v[0]) + f32(v[1]*v[1])) + f32(v[2]*v[2]))


def normal_enclosure(spec, t, p):
    maximum = 0.
    minimum_denom = math.inf
    minimum_sum = math.inf
    maximum_condition = 0.
    witness = None
    for alias, (welded,) in enumerate(t['Alias']):
        center = p[welded]
        s = [0., 0., 0.]
        enclosure = [(0., 0.)]*3
        absolute_terms = [0., 0., 0.]
        start = t['NormalStart'][alias][0]
        end = t['NormalStart'][alias + 1][0]
        for ai, bi in t['NormalPair'][start:end]:
            a = tuple(f32(x-y) for x, y in zip(p[ai], center))
            b = tuple(f32(x-y) for x, y in zip(p[bi], center))
            denominator = f32(dot(a)*dot(b))
            minimum_denom = min(minimum_denom, denominator)
            if denominator <= f32(1e-20):
                assert spec.kind == 'sphere'
                continue
            inv = f32(1 / (math.sqrt(denominator) if spec.kind == 'box' else denominator))
            inv_i = rsqrt((denominator, denominator)) if spec.kind == 'box' else reciprocal((denominator, denominator))
            cross = tuple(f32(f32(a[j]*b[k])-f32(a[k]*b[j])) for j, k in ((1, 2), (2, 0), (0, 1)))
            for k in range(3):
                s[k] = f32(s[k] + f32(cross[k]*inv))
                enclosure[k] = iadd(enclosure[k], imul((cross[k], cross[k]), inv_i))
                absolute_terms[k] += abs(cross[k]*inv)
        square = dot(s)
        square_i = iadd(iadd(isquare(enclosure[0]), isquare(enclosure[1])), isquare(enclosure[2]))
        minimum_sum = min(minimum_sum, square_i[0])
        assert square_i[0] > f32(1e-20)
        condition = math.hypot(*absolute_terms) / math.sqrt(square_i[0])
        maximum_condition = max(maximum_condition, condition)
        inv = f32(1/math.sqrt(square))
        inv_i = rsqrt(square_i)
        for k in range(3):
            reference = f32(s[k]*inv)
            interval = imul(enclosure[k], inv_i)
            error = max(abs(reference-interval[0]), abs(reference-interval[1]))
            if error > maximum:
                maximum = error
                witness = dict(alias=alias, component=k, reference=reference, interval=interval)
    return dict(max_component_error=maximum, witness=witness,
                minimum_denominator=minimum_denom, minimum_accumulator_square=minimum_sum,
                maximum_absolute_sum_condition=maximum_condition)


def finite_domain(root, include_normals):
    sys.path.insert(0, str(root/'tools'))
    import nw06_retained_prototype as prototype
    records = []
    audit = PositionAudit()
    min_position = math.inf
    min_sphere_position = math.inf
    max_position = 0.
    h = hashlib.sha256()
    specs = [prototype.PrototypeSpec('box', levels=i) for i in range(1, 4)]
    specs += [prototype.PrototypeSpec('sphere', sectors=n, stacks=m, uv_scale=4., uv_offset=(.125, .125, .125))
              for n in range(8, 33) for m in range(4, 25)]
    for index, spec in enumerate(specs):
        before_halfway = audit.halfway.copy()
        before_ops = audit.ops.copy()
        t, welded, caps = prototype._tables(spec)
        p = positions(spec, t, caps, audit)
        assert len(p) == welded
        expected = prototype._positions(spec, t, caps)
        actual_words = tuple(bits(v) for row in p for v in row)
        assert actual_words == tuple(bits(v) for row in expected for v in row)
        h.update(struct.pack('<' + str(len(actual_words)) + 'I', *actual_words))
        nonzero = [abs(v) for row in p for v in row if v]
        radius_squared = max(sum(rational(v)**2 for v in row) for row in p)
        min_position = min(min_position, *nonzero)
        max_position = max(max_position, *nonzero)
        if spec.kind == 'sphere':
            min_sphere_position = min(min_sphere_position, *nonzero)
        record = dict(kind=spec.kind, levels=spec.levels, sectors=spec.sectors, stacks=spec.stacks,
                      welded=welded, aliases=len(t['Alias']), minimum_nonzero_position=min(nonzero),
                      position_radius_upper=outward_sqrt(radius_squared),
                      position_ops=dict(audit.ops-before_ops),
                      halfway_occurrences=dict(audit.halfway-before_halfway))
        if include_normals:
            record['normal'] = normal_enclosure(spec, t, p)
        records.append(record)
        if index % 25 == 0:
            print(f'finite {index+1}/{len(specs)}', file=sys.stderr, flush=True)
    product_lower = f32(min_sphere_position*.25)
    assert product_lower > 0
    exponent = ((bits(product_lower) >> 23) & 255)-127
    # Any binary32 product is at least this positive magnitude. If opposite
    # normal offsets almost cancel it, the two binary32 operands differ by
    # at least the finer spacing immediately below the smallest binade.
    cancellation_gap = 2.**(exponent-24)
    assert cancellation_gap > 2.**-126
    result = dict(cases=len(records), sphere_cases=525, position_sha256=h.hexdigest(),
                  operations=dict(audit.ops), exact_halfway_occurrences=dict(audit.halfway),
                  halfway_examples=audit.halfway_examples,
                  minimum_nonzero_intermediate=audit.minimum,
                  maximum_intermediate=audit.maximum,
                  minimum_nonzero_position=min_position,
                  minimum_sphere_position=min_sphere_position,
                  minimum_scaled_sphere_position=product_lower,
                  min_nonzero_normal_offset_cancellation=cancellation_gap,
                  maximum_position=max_position,
                  maximum_sphere_radius_upper=max(r['position_radius_upper'] for r in records if r['kind']=='sphere'),
                  minimum_sphere_radius_upper=min(r['position_radius_upper'] for r in records if r['kind']=='sphere'),
                  subnormal_control_rule='raw-bit branch only: zero product returns offset sign-zero; nonzero product ignores subnormal offset; ordinary signed-zero controls use native RNE add',
                  reciprocal_words=[hex(bits(1/n)) for n in range(8, 33)], records=records)
    if include_normals:
        worst = max(records, key=lambda x: x['normal']['max_component_error'])
        result['worst_normal'] = worst
        result['normal_target_met'] = worst['normal']['max_component_error'] <= 2e-5
    return result


def generic_radius_bounds():
    u = Fraction(1, 2**24)
    e = Fraction(21, 100000000)
    gamma5 = 5*u/(1-5*u)
    sqrt3 = Fraction(1733, 1000)
    p2 = (1+e)**2*(1+u)-1
    p3 = (1+e)**3*(1+u)**2-1
    mixed = p2+p3+u*(2+p2+p3)
    matrix = Fraction(3, 1000000)
    assert 4*p2*p2+e*e+4*mixed*mixed < matrix*matrix
    step = (1+matrix)*(1+3*sqrt3*gamma5)-1
    repeat = (1+step)**31-1
    position = Fraction(500001, 1000000)
    distance = Fraction(31, 100)
    length = Fraction(1, 2**20)
    # Two distinct operations: distance=float(j)*normal_step, then n*distance.
    extra = distance*((1+length)*(1+u)**2-1)
    extra += u*(position+distance*(1+length)*(1+u)**2)
    relative = (1+extra/Fraction(49, 100))*(1+repeat)*(1+3*gamma5)*(1+u)**2-1
    chosen = Fraction(15, 100000)
    assert relative < chosen
    pre_model = (position+distance)*4*96
    assert pre_model < 312
    # Existing admission adds 1/64 before the first scale and another 1/64
    # after each stage. The first-stage minimum slack occurs where 312*s=128.
    s = Fraction(128, 312)
    model_error = Fraction(55, 100000)
    rotation_error = matrix+3*gamma5*(1+matrix)
    model_derived = 128*((1+u)*(1+rotation_error)-1)+128*u
    assert model_derived < model_error
    padding = Fraction(1, 64)*(1+s)
    worst = chosen*128+model_error
    assert worst < padding
    return dict(sincos_bound=float(e), euler_norm_bound=float(matrix),
                repeat_step_norm_bound=float(step), repeat_31_relative_error=float(repeat),
                complete_pre_model_relative_error=float(relative),
                chosen_pre_model_relative_error=float(chosen), pre_model_radius_upper=float(pre_model),
                model_stage_error_bound=float(model_error), model_stage_derived_error=float(model_derived),
                critical_first_scale=float(s), existing_padding_at_critical_scale=float(padding),
                error_at_critical_scale=float(worst), minimum_existing_padding_margin=float(padding-worst),
                admission_changes=False)


def transform_bounds(root, graph, normal_error):
    sys.path.insert(0, str(root/'tools'))
    import nw03_compiler as compiler
    import nw06_retained_surfaces as surfaces
    import nw06_retained_prototype as prototype
    scene = surfaces.read(compiler.load_graph(graph))
    packet = scene.prototypes[1]
    tables, _, caps = prototype._tables(packet.spec)
    sphere_positions = prototype._positions(packet.spec, tables, caps)
    sphere_squared = max(sum(rational(v)**2 for v in row) for row in sphere_positions)
    sphere_radius = rational(outward_sqrt(sphere_squared))
    u = Fraction(1, 2**24)
    e = Fraction(1, 2**21)
    gamma5 = 5*u/(1-5*u)
    p2 = (1+e)**2*(1+u)-1
    p3 = (1+e)**3*(1+u)**2-1
    mixed = p2+p3+u*(2+p2+p3)
    frobenius_squared = 4*p2*p2+e*e+4*mixed*mixed
    matrix_error = Fraction(1, 2**17)
    assert frobenius_squared < matrix_error**2
    # sqrt(3) < 1.733; both bounds are rational and outward.
    sqrt3 = Fraction(1733, 1000)
    matrix_multiply_error = (1+matrix_error)*(1+3*sqrt3*gamma5)-1
    vector_multiply_error = matrix_error+3*gamma5*(1+matrix_error)
    traces = []
    for batch in scene.surfaces:
        # Also cover deviation of the staged reference normal's length from
        # the ideal unit vector; dot rounding plus reciprocal-sqrt and final
        # multiply are bounded by 2^-20 for the nonzero admitted sums.
        normal = Fraction.from_float(normal_error)*sqrt3 + Fraction(1, 2**20)
        radius = sphere_radius if batch['prototype'] == 3 else sqrt3/2
        j = batch['count']-1
        step = rational(batch['normal_step'])
        distance = j*step
        rounded_distance = rational(f32(float(distance)))
        distance_error = abs(rounded_distance-distance)
        # Input position is exact canonical binary32. Bound the exact RDL7
        # prescribed normal offset, multiplication and add before repetition.
        error = normal*distance+distance_error*(1+normal)
        error += u*(distance+distance_error)*(1+normal)
        error += u*(radius+(distance+distance_error)*(1+normal)*(1+u))
        radius += distance
        repeat_error = (1+matrix_multiply_error)**j-1
        error = error*(1+repeat_error) + radius*repeat_error
        error += 3*gamma5*(1+repeat_error)*(radius+error)
        for factor in (batch['inner_scale'], batch['batch_scale']):
            factor = rational(factor)
            error = factor*(error+u*(radius+error))
            radius *= factor
        model = scene.surface_models[batch['model']]
        stage_trace = []
        for stage in model['stages']:
            assert len(set(stage['scale'])) == 1
            scale = rational(stage['scale'][0])
            translation = sum(abs(rational(x)) for x in stage['translation'])
            # Dynamic source terms rotate only; radial boundary independent
            # of the angle. Their finite admission remains unchanged.
            assert all(t['channel'] == 'transform.rotation' for t in stage['terms'])
            error = scale*(error+u*(radius+error))
            radius *= scale
            error = error*(1+vector_multiply_error)+radius*vector_multiply_error
            error += u*(radius+error+translation)
            radius += translation
            stage_trace.append(dict(radius=float(radius), error=float(error)))
        traces.append(dict(prototype=batch['prototype'], model=batch['model'],
                           instances=batch['count'], radius=float(radius),
                           distance_rounding_error=float(distance_error),
                           error=float(error), stages=stage_trace))
    # Source two-key Hermite camera, phase exactly representable q/2^20.
    # Each h coefficient uses <=16u absolute error for t in [0,1].
    # The tangent for both endpoints is the one RNE subtraction p1-p0.
    k0, k1 = scene.camera['keys']
    assert len(scene.camera['keys']) == 2 and k0['time'] == 0 and k1['time'] == 1
    assert scene.camera['time_scale'] == 1
    camera = {}
    for name in ('position', 'rotation_turns'):
        errors = []
        for a, b in zip(k0[name], k1[name]):
            a, b = rational(a), rational(b)
            delta = abs(b-a)
            # 3 final sums + 4 products; gamma7 bound on their magnitudes.
            magnitude = abs(a)+abs(b)+2*delta
            h_error = 16*u*magnitude
            tangent_error = 2*u*delta*(1+16*u)
            accumulation_error = 7*u/(1-7*u)*(magnitude+h_error+tangent_error)
            errors.append(h_error+tangent_error+accumulation_error)
        camera[name+'_component_errors'] = list(map(float, errors))
        camera[name+'_norm_error_l1'] = float(sum(errors))
    camera['zoom_error'] = float(2*16*u+3*u*(2+32*u))
    assert camera['position_norm_error_l1'] < 1e-4
    # Common translation is two piecewise linear tracks, fixed emitted
    # phase and finite [-.003066,.248276] result. Conservative 16u per track
    # covers strict fdiv, delta, scale, gain and ordered channel sum.
    common_error = 16*u*Fraction(1, 2)
    camera['common_translation_error'] = float(common_error)
    camera['eye_error'] = camera['position_norm_error_l1']+float(common_error)
    camera_rotation = float(vector_multiply_error)+2*math.pi*camera['rotation_turns_norm_error_l1']
    maximum_world = max(x['error'] for x in traces)
    # Relative world points <= source outer37.02 + eye12.02. Camera error
    # includes coordinate subtraction, ordered dot and Hermite angle error.
    view_error = maximum_world+camera['eye_error']+49.04*camera_rotation+float(u)*49.04
    # Vertex projection only: z is the same computed normal float in zc/w.
    near, far = rational(scene.camera['near']), rational(scene.camera['far'])
    a0, b0 = far/(far-near), near*far/(far-near)
    a, b = rational(f32(float(a0))), rational(f32(float(b0)))
    zmin = near*(1-4*u)
    div = (1+2*u)*(1+u)-1
    projection_error = abs(a-a0)+abs(b-b0)/zmin+u*a+u*(a+b/zmin)
    projection_error += div*(1+projection_error)
    return dict(graph_sha256=hashlib.sha256(graph.read_bytes()).hexdigest(),
                source_sphere_radius_upper=float(sphere_radius),
                world_reference='Exact rotations at the actual canonical staged track inputs. This is a radial/boundary enclosure, not a pointwise original-player trajectory identity.',
                euler_frobenius_error=float(matrix_error),
                repeat_step_norm_error=float(matrix_multiply_error),
                vector_rotation_norm_error=float(vector_multiply_error),
                batches=traces, maximum_surface_world_error=maximum_world,
                camera=camera, full_relative_view_error=view_error,
                all_surface_boundary_errors_below_02=maximum_world<.02 and view_error<.02,
                perspective_vertex_depth_error=float(projection_error),
                perspective_z_lower=float(zmin),
                depth_scope='Only z>=near*(1-4u), with emitted z*A-B over the same computed z/w and viewport Min0/Max1. Separately clipped vertices and raster barycentric/edge arithmetic require their own qualification witness; no universal raster <=3e-6 assertion.')


def polynomial_bounds():
    # Magnitude/error propagation for ordered Horner; exact rational
    # coefficients and rational outward arithmetic, not sampled estimates.
    u = Fraction(1, 2**24)
    pi_hi = Fraction(314159265358979323846264338327950288419716939937511, 10**50)
    pi_lo = pi_hi - Fraction(1, 10**50)
    tau = rational(val(0x40c90fdb))
    reduced = Fraction(1, 8)
    angle_magnitude = reduced*tau*(1+u)
    angle_error = reduced*max(abs(tau-2*pi_hi), abs(tau-2*pi_lo)) + reduced*tau*u
    z_magnitude = angle_magnitude**2*(1+u)
    z_error = angle_magnitude**2*u

    def horner(coefficients, xmax, xerror):
        exact_magnitude = abs(coefficients[-1])
        rounded = rational(f32(float(coefficients[-1])))
        error = abs(rounded-coefficients[-1])
        value_magnitude = abs(rounded)
        for coefficient in reversed(coefficients[:-1]):
            product_error = error*xmax + exact_magnitude*xerror
            product_magnitude = value_magnitude*xmax
            product_error += product_magnitude*u
            product_magnitude *= 1+u
            rounded = rational(f32(float(coefficient)))
            value_magnitude = product_magnitude+abs(rounded)
            error = product_error+abs(rounded-coefficient)+value_magnitude*u
            value_magnitude *= 1+u
            exact_magnitude = exact_magnitude*xmax+abs(coefficient)
        return exact_magnitude, value_magnitude, error

    sin_coeff = [Fraction((-1)**k, math.factorial(2*k+1)) for k in range(6)]
    cos_coeff = [Fraction((-1)**k, math.factorial(2*k)) for k in range(7)]
    _, sin_mag, sin_error = horner(sin_coeff, z_magnitude, z_error)
    sin_error = sin_error*angle_magnitude + sin_mag*angle_magnitude*u
    sin_error += angle_error + angle_magnitude**13 / math.factorial(13)
    _, cos_mag, cos_error = horner(cos_coeff, z_magnitude, z_error)
    cos_error += angle_error + angle_magnitude**14 / math.factorial(14)

    # atan(r), |r| <= 1/2. Strict divide may use a 1-ULP reciprocal
    # followed by one RNE multiply: relative <= (1+2u)(1+u)-1.
    div_error = (1+2*u)*(1+u)-1
    ratio_error = div_error
    # t <= .5: r=t. t>.5: (t-1)/(t+1), both native RNE, then strict div.
    # Derivative of (t-1)/(t+1) <= 8/9 for t>=.5. Include operation errors
    # separately; numerator <= .5, denominator >= 1.5, |r| <= 1/3.
    numerator_error = u/Fraction(2, 1)/(Fraction(3, 2)*(1-u))
    denominator_error = u/Fraction(3, 1)/(1-u)
    alternate_error = ratio_error+numerator_error+denominator_error
    alternate_error += div_error*(Fraction(1, 3)+numerator_error+denominator_error)
    r_error = max(ratio_error, alternate_error)
    rmax = Fraction(1, 2) + r_error
    zmax = rmax*rmax*(1+u)
    zerr = rmax*rmax*u
    atan_coeff = [Fraction((-1)**k, 2*k+1) for k in range(10)]
    _, atan_mag, atan_error = horner(atan_coeff, zmax, zerr)
    atan_error = atan_error*rmax + atan_mag*rmax*u + r_error
    atan_error += rmax**21/21
    # at most three quadrant additions/subtractions, each <= pi; include
    # canonical pi constant and pi/2 or pi/4 coefficient discrepancies.
    pi_word = rational(val(0x40490fdb))
    pi_error = max(abs(pi_word-pi_hi), abs(pi_word-pi_lo))
    angle_bound = atan_error + 3*(pi_error+pi_word*u)
    # Candidate forms raw U directly by signed quadrants: a/tau, .25-a/tau,
    # then u,1-u,.5+u,.5-u. This retains exact 0/1 when x is +/-0 and z<0,
    # without wrapping/clamping. Include both candidate arithmetic and the
    # existing reference's rounded atan2/divide/subtract for comparison.
    uv_bound = angle_bound/(2*pi_lo) + pi_error/(2*pi_lo) + 3*div_error/2 + 4*u
    result = dict(sin_error=float(sin_error), cos_error=float(cos_error),
                  selected_sincos_bound=2.**-21,
                  sin_coeff_words=[hex(bits(float(x))) for x in sin_coeff],
                  cos_coeff_words=[hex(bits(float(x))) for x in cos_coeff],
                  atan_coeff_words=[hex(bits(float(x))) for x in atan_coeff],
                  atan_angle_error=float(angle_bound), cylindrical_u_error=float(uv_bound),
                  selected_u_bound=1e-6,
                  strict_div_relative_error=float(div_error),
                  operations=dict(sincos_pair_mul=15, sincos_pair_add=11,
                                  atan_horner_mul=11, atan_horner_add=9))
    assert max(sin_error, cos_error) < Fraction(1, 2**21)
    assert uv_bound < Fraction(1, 1000000)
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('root', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--normals', action='store_true')
    parser.add_argument('--graph', type=Path)
    args = parser.parse_args()
    started = time.monotonic()
    result = dict(design_only=True, polynomial=polynomial_bounds(),
                  finite=finite_domain(args.root, args.normals), generic_radius=generic_radius_bounds())
    assert result['finite']['maximum_sphere_radius_upper'] < .500001
    assert result['finite']['minimum_sphere_radius_upper'] > .49
    if args.graph:
        result['transforms'] = transform_bounds(args.root, args.graph,
            result['finite']['worst_normal']['normal']['max_component_error'])
    result['elapsed_seconds'] = time.monotonic()-started
    result['probe_sha256'] = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    args.output.write_text(json.dumps(result, indent=2, sort_keys=True)+'\n')
    brief = dict(result, finite={k:v for k,v in result['finite'].items() if k != 'records'})
    print(json.dumps(brief, indent=2, sort_keys=True))


if __name__ == '__main__':
    main()
