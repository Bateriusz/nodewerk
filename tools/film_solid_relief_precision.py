"""Finite prefixes and outward same-input error for selected v4 arithmetic."""
from fractions import Fraction as Q
import math

import film_solid_precision as precision
from film_wire_numeric import fp32

_U = Q(1, 2**24)
_FTZ = Q(1, 2**126)
_INC = Q(1, 256)
_UNIT = Q(5, 4)
_PI_LO = Q("3.1415926535897932384626433832795028")
_PI_HI = Q("3.1415926535897932384626433832795029")


def _bounds(x):
    return precision._symmetric(x)


def _product(a, b):
    return precision._mul(a, b, native=True)


def _sum(a, b):
    return precision._sum(a, b, native=True)


def _abs(a):
    return precision._magnitude(a)


def _ceil_float(a):
    value = float(a)
    return math.nextafter(value, math.inf) if Q(value) < a else value


def _camera_steps(scene, width, height, native):
    values = []
    for shot in scene.shots:
        fov, aspect = (Q(fp32(v) if native else v) for v in (shot.fov_degrees, shot.aspect))
        # Outward angle reserve for radians(), multiplication, and the stock
        # finite reduced-angle tangent. sin <= 1 and cos >= 2*distance/π.
        angle = fov * _PI_HI * (1 + 16*_U) / 360
        distance = _PI_LO/2 - angle
        if distance <= 0:
            raise ValueError("relief camera lens cannot be bounded away from the tangent pole")
        diameter = _PI_HI * (1 + 32*_U) / distance
        scaled, _ = _product(_bounds(diameter), _bounds(aspect))
        values.extend((_abs(scaled) / width, diameter / height))
    return _bounds(_UNIT * max(values) * (1 + 32*_U) + _FTZ)


def _effective(inverse, axes):
    values = []
    for axis in axes:
        values.append(tuple(precision._dot_stage(tuple(precision._point(v) for v in axis),
                                                 tuple(precision._point(inverse[i][j]) for i in range(3)))
                            for j in range(3)))
    return values


def _normalization(gradient, n_error):
    n = (_bounds(1+n_error),)*3
    dot, dot_error = precision._dot_stage(n, gradient)
    raw, errors = [], []
    for ni, gi in zip(n, gradient, strict=True):
        along, e1 = _product(ni, dot)
        tangent, e2 = _sum(gi, along)
        final, e3 = _sum(ni, tangent)
        raw.append(final)
        errors.append(_abs(ni)*dot_error + e1 + e2 + e3)
    # Compare with the exact orthogonal projection of the *computed* finite
    # gradient. That raw vector has length >= 1 regardless of gradient size.
    delta = n_error + (2+n_error)*n_error*sum(map(_abs, gradient)) + sum(errors)
    if delta >= Q(1, 2):
        raise ValueError("relief tangent projection cannot certify a positive raw normal")
    unit_error = precision._unit_error(tuple(raw), 1-delta)
    if 1 + unit_error > Q(257, 256):
        raise ValueError("relief cannot certify the existing postlight normalization ceiling")
    return 2*delta + unit_error, unit_error


def _certify_instance(course, profile, inverse, phase, steps, eye, world):
    point = precision._point
    eye_delta = tuple(_sum(hit, (-e[1],-e[0])) for hit,e in zip(world,eye,strict=True))
    basis = (_bounds(_UNIT),)*3
    depth, depth_stage_error = precision._dot_stage(tuple(v for v,_ in eye_delta), basis)
    depth_error = depth_stage_error + _UNIT*sum(e for _,e in eye_delta)
    # The valid Ng guard gives at least one component with magnitude >= .25.
    n_error = 2*precision._unit_error(basis,Q(1,4))
    n = (_bounds(1+n_error),)*3
    _, incidence_rounding = precision._dot_stage(n,basis)
    incidence_error = incidence_rounding + 3*_UNIT*n_error
    numerator, numerator_rounding = precision._dot_stage(n,(steps,)*3)
    numerator_error = numerator_rounding + 3*n_error*_abs(steps)
    # The computed denominator is strictly above INC on the dividing arm.
    # The continuous incidence fade handles the two sides of the guard.
    ratio = _bounds(_abs(numerator)/_INC*(1 + 16*_U) + _FTZ)
    projected, e1 = _product(basis[0],ratio)
    tangent, e2 = _sum(steps,projected)
    differential, e3 = _product(depth,tangent)
    safe_real_incidence = _INC - incidence_error
    if safe_real_incidence <= 0:
        raise ValueError("relief incidence uncertainty consumes its guard reserve")
    ratio_rounding = (_abs(ratio)*16*_U+_FTZ)
    ratio_error = (ratio_rounding + numerator_error/safe_real_incidence
                   + _abs(numerator)*incidence_error/(_INC*safe_real_incidence))
    world_error = (e3 + depth_error*_abs(tangent)
                   + (_abs(depth)+depth_error)*(e2+e1+_UNIT*ratio_error))
    axes = _effective(inverse,course.axes)
    j_intervals, j_errors, risk_errors = [], [], []
    risk_prefixes = []
    for axis, edge in zip(axes,profile.inverse_edge,strict=True):
        values = tuple(v for v,_ in axis)
        j, j_rounding = precision._dot_stage(values,(differential,)*3)
        span, span_error = _sum(j,j)
        risk, risk_rounding = _product(span,point(edge))
        j_error = (j_rounding + _abs(differential)*sum(e for _,e in axis)
                   + world_error*sum(map(_abs,values)))
        j_intervals.append(j)
        j_errors.append(j_error)
        risk_prefixes.append(_abs(risk))
        risk_errors.append(risk_rounding + (span_error+2*j_error)*Q(edge))
    fade_error = min(1, 512*_U + 256*incidence_error + 2*max(risk_errors))
    # Division-free early exit for m>=1 bounds every offset by one inverse
    # edge in live arithmetic. The wrap error is circular at the periods.
    tap = tuple(e + j/2 + (24+4*_abs(s))*_U
                for e,j,s in zip(phase,j_errors,j_intervals,strict=True))
    du,dv = map(Q,profile.inverse_edge)
    count = course.columns*course.rows
    weights, weight_errors = [], []
    for i,edge in enumerate((du,dv)):
        width, _ = _product(point(4),point(edge))
        # Caps and the two independent UV derivatives can have either sign.
        # Do not credit cancellation of the effective axes in a finite bound.
        component = _bounds(_abs(width))
        gradient, _ = _product(component,point(count))
        accumulation = count*_abs(width)*(count-1)*_U/(1-(count-1)*_U)+(count-1)*_FTZ
        gradient = precision._wide(gradient,accumulation)
        # Bound the three ordered additions, exact quarter, and fade.
        pair, _ = _sum(gradient,gradient)
        three, _ = _sum(pair,gradient)
        four, _ = _sum(three,gradient)
        mean, _ = _product(four,point(Q(1,4)))
        weights.append(_product(mean,(Q(0),Q(1)))[0])
        diagonal, cross = 12*edge*edge, 8*du*dv
        cell_rounding = 4*edge*(24+4*(du+dv))*_U
        accumulated = (_abs(gradient)+1)*(count+16)*_U/(1-(count+16)*_U)
        weight_errors.append(count*(diagonal*tap[i]+cross*tap[1-i]+cell_rounding)
                             + accumulated + _abs(gradient)*fade_error)
    gradient, error = [], Q(0)
    for j in range(3):
        uv = tuple(axis[j][0] for axis in axes)
        terms = tuple(_product(v,w) for v,w in zip(uv,weights,strict=True))
        g, ge = _sum(terms[0][0],terms[1][0])
        scaled,se = _product(g,point(profile.height))
        gradient.append(scaled)
        error += se + abs(Q(profile.height))*(ge + sum(rounding for _,rounding in terms) + sum(
            _abs(v)*e + (_abs(w)+e)*a[j][1]
            for v,w,e,a in zip(uv,weights,weight_errors,axes,strict=True)))
    projection_error, unit_error = _normalization(tuple(gradient), n_error)
    # Compare unit directions on common resolved pixel bases and a shared
    # positive depth decision. Incidence and risk fade continuously. Depth
    # does not: a witness crossing zero needs both copy and live outcomes.
    # Exact-copy paths preserve Ng bits independently of this direction bound.
    chord = min(2+unit_error, projection_error + 2*error)
    return dict(depth_upper=_ceil_float(_abs(depth)), risk_prefix_upper=_ceil_float(max(risk_prefixes)),
                tap_phase_error=list(map(_ceil_float,tap)), footprint_fade_error=_ceil_float(fade_error),
                normal_chord_upper=_ceil_float(chord),
                normal_chord_scope="same-input-resolved-pixel-bases-positive-depth",
                normalized_length_upper=_ceil_float(1+unit_error))


def certify(scene, rendering, dispatch, packed, *, native_limit, native_epsilon):
    slots = [(obj.id, scene.film_solid_surfaces[obj.material]) for obj in scene.objects.values()
             if obj.material in scene.film_solid_surfaces
             and (relief := scene.film_solid_surfaces[obj.material].relief) is not None and relief.height]
    if not slots:
        return []
    result = []
    domain = precision._ray_domains(scene,(0,0),(Q(native_limit),Q(rendering["max_distance"])),
                                    (Q(native_epsilon),Q(rendering["epsilon"])))
    for consumer, _, world, hit_error in domain:
        native = consumer == "Common"
        eye = precision._eye_bounds(scene,native=native)
        steps = _camera_steps(scene,dispatch.width,dispatch.height,native)
        outward = tuple(precision._wide(v,e) for v,e in zip(world,hit_error,strict=True))
        for identifier, recipe in slots:
            course = recipe.postlight.course
            inverse = (packed if native else scene.film_portable_transforms)[identifier]
            try:
                phase = tuple(precision.phase_error(inverse,course.axes,course.phase,world,hit_error))
                bound = _certify_instance(course,recipe.relief,inverse,phase,steps,eye,outward)
            except (ValueError,OverflowError) as error:
                raise ValueError(f"solid_surface v4 relief {identifier!r} {consumer}: {error}") from None
            result.append(dict(receiver=identifier,consumer=consumer,**bound))
    return result
