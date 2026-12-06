"""Authoring-only period-precision certificate for ordinary solid materials.

Compare a finite selected ray's exact origin + direction * distance with
its actual material point. This does not certify geometric hit selection.
"""
from fractions import Fraction as Q

from film_wire_numeric import FLOAT32_MAX, FLOAT32_NORMAL_MIN, fp32, shader_alpha_bounds

_ZERO = (Q(0), Q(0))
_U64 = Q(2)**-53
_WRAP = Q(2)**-24  # Conservative circular error of frac, including upper endpoint.
_PHASE = Q(1,256)
_CPU_RAY = 1+8*_U64  # _normalize's positive length floor keeps squared terms normal at the max component.
_NATIVE_UNIT = Q(5,4)


def _point(x):
    return Q(x),Q(x)


def _magnitude(a):
    return max(map(abs,a))


def _hull(a,b):
    return min(a[0],b[0]),max(a[1],b[1])


def _add(a,b):
    return a[0]+b[0],a[1]+b[1]


def _wide(a,e):
    return a[0]-e,a[1]+e


def _product(a,b):
    terms=[x*y for x in a for y in b]
    return min(terms),max(terms)


def _flush(a):
    floor=Q(FLOAT32_NORMAL_MIN)
    return min(_magnitude(a),floor) if a[0]<floor and a[1]>-floor else Q(0)


def _rounding(a,*,native):
    m=_magnitude(a)
    if not m:
        return Q(0)
    # Finite native material input is part of the proof even for a CPU ray.
    # Host-only intermediate arithmetic is also far within Float64's range.
    if native and m>=FLOAT32_MAX:
        raise ValueError("binary32 enclosure is not finite")
    if not native and m<Q(2)**-1022:
        return min(m,Q(2)**-1075)
    e=m.numerator.bit_length()-m.denominator.bit_length()
    if m<Q(2)**e:
        e-=1
    half=Q(2)**(e-(24 if native else 53))
    return max(half,_flush(a)) if native else half


def _mul(a,b,*,native):
    v=_product(a,b)
    if a==_ZERO or b==_ZERO:
        return v,Q(0)
    if native and (a in ((1,1),(-1,-1)) or b in ((1,1),(-1,-1))):
        e=_flush(b if a in ((1,1),(-1,-1)) else a)
    elif not native and (a in ((1,1),(-1,-1)) or b in ((1,1),(-1,-1))):
        e=Q(0)
    else:
        f=(_flush(a)*_magnitude(b)+_flush(b)*_magnitude(a)) if native else Q(0)
        e=f+_rounding(_wide(v,f),native=native)
    return _wide(v,e),e


def _sum(a,b,*,native):
    v=_add(a,b)
    f=(_flush(a)+_flush(b)) if native else Q(0)
    e=f if a==_ZERO or b==_ZERO else f+_rounding(_wide(v,f),native=native)
    return _wide(v,e),e


def _lerp(a,b,weight,*,native):
    # Correlate a in the final bound, while separately charging the
    # actual difference, product and add (also encloses a contraction).
    if a[0]==a[1] and a==b:
        return _wide(a,_flush(a)) if native else a
    difference,ed=_sum(b,(-a[1],-a[0]),native=native)
    scaled,ep=_mul(difference,weight,native=native)
    values=[x+(y-x)*t for x in a for y in b for t in weight]
    v=_wide((min(values),max(values)),ed*_magnitude(weight)+ep)
    f=(_flush(a)+_flush(scaled)) if native else Q(0)
    return _wide(v,f+_rounding(_wide(v,f),native=native))


def _weight(duration,smooth,*,native):
    high=Q(shader_alpha_bounds(0,duration,0,duration,smooth)[1]) if native else 1+8*_U64
    return Q(0),high


def _eye_bounds(scene,*,native):
    def position(vec):
        return tuple(_point(fp32(x) if native else x) for x in vec)
    def span(shot):
        if shot.position_track is None:
            return position(shot.position)
        keys=shot.position_track.keys
        last=box=position(keys[0].value)
        for old,new in zip(keys,keys[1:]):
            nxt=position(new.value)
            box=tuple(map(_hull,box,nxt))
            if old.tick!=new.tick and new.interpolation!="step":
                w=_weight(new.tick-old.tick,new.interpolation=="smoothstep",native=native)
                box=tuple(_hull(x,_lerp(a,b,w,native=native)) for x,a,b in zip(box,last,nxt))
            last=nxt
        return box
    previous=None
    all_eyes=None
    for shot in scene.shots:
        active=span(shot)
        box=active
        if previous is not None and shot.transition!="cut" and shot.transition_ticks:
            w=_weight(shot.transition_ticks,shot.transition=="smoothstep",native=native)
            box=tuple(_hull(b,_lerp(a,b,w,native=native)) for a,b in zip(previous,active))
        all_eyes=box if all_eyes is None else tuple(map(_hull,all_eyes,box))
        previous=active
    return all_eyes


def _segment(origin,radius,distance,*,native,near_seed):
    radius_interval=(-radius,radius)
    travel=(Q(0),distance)
    product,e_product=_mul(radius_interval,travel,native=native)
    if near_seed:
        # CPU render_region advances by s = near/projection, with its own
        # dir, then trace renormalizes with its actual direction. For a finite
        # accepted hit, 0 <= s < far <= CPU max_distance and
        # t < fl64(far-s), hence s+t <= D+round64(D). Both direction
        # components are bounded independently; do not extend travel by D.
        # CPU seed rounding affects the domain, not the current hit error
        # relative to its own actual seed.
        _,e_seed=_sum(origin,product,native=False)
        travel=radius*(distance+_rounding(travel,native=False))
        raw=_wide(origin,travel+2*e_product+e_seed)
        e_sum=_rounding(raw,native=False)
        hit=_wide(raw,e_sum)
    else:
        hit,e_sum=_sum(origin,product,native=native)
    error=e_product+e_sum
    if native:
        return hit,hit,error
    # Actual FP64 hit seeds any subsequent reference ray. Material alone
    # converts that same hit to binary32 before the ordered affine mapping.
    convert=_rounding(hit,native=True)
    return hit,_wide(hit,convert),error+convert


def _offset(radius,epsilon,*,native):
    direction=(-radius,radius)
    six,_=_mul(direction,_point(6),native=native)
    ordered,_=_mul(six,_point(epsilon),native=native)
    scale,_=_mul(_point(6),_point(epsilon),native=native)
    folded,_=_mul(direction,scale,native=native)
    return _hull(ordered,folded)


def _ray_domains(scene,depths,limits,epsilons):
    native_depth,cpu_depth=depths
    native_limit,cpu_limit=limits
    native_eps,cpu_eps=epsilons
    origin=_eye_bounds(scene,native=True)
    radius=_NATIVE_UNIT
    for bounce in range(native_depth+1):
        evidence=tuple(_segment(a,radius,native_limit,native=True,near_seed=False) for a in origin)
        hit,world,errors=zip(*evidence)
        yield "Common",bounce,world,errors
        if bounce==native_depth:
            break
        # A finite normalized component is <=5/4: its largest square is
        # bounded by the positive dot plus rounding (also with preserved
        # denormals), then rsq + mul. Reflect's factor <=1+6*(5/4)^2
        # before small rounding allowances. The envelope 11 includes them.
        radius*=11
        offset=_offset(radius,native_eps,native=True)
        origin=tuple(_sum(a,offset,native=True)[0] for a in hit)

    evidence=tuple(_segment(a,_CPU_RAY,cpu_limit,native=False,near_seed=True)
                   for a in _eye_bounds(scene,native=False))
    hit,world,errors=zip(*evidence)
    yield "CPU",0,world,errors
    if cpu_depth:
        # CPU explicitly renormalizes every reflected direction. Enclose
        # all secondary seeds in one bound, not a loop over authored bounces.
        # Start from actual raw FP64 primary hit, never the material's f32.
        step=_magnitude(_mul((-_CPU_RAY,_CPU_RAY),(Q(0),cpu_limit),native=False)[0])
        offset=_magnitude(_offset(_CPU_RAY,cpu_eps,native=False))
        travel=(cpu_depth-1)*step+cpu_depth*offset
        def seeds(a):
            # For at most 2*n FP64 adds, a 2x envelope is inductive:
            # 2*n*u64*2 < 1 over the existing uint bounce representation.
            outer=2*(_magnitude(a)+travel)
            add_slack=2*cpu_depth*_rounding((-outer,outer),native=False)
            return _wide(a,travel+add_slack)
        evidence=tuple(_segment(seeds(a),_CPU_RAY,cpu_limit,native=False,near_seed=False) for a in hit)
        _,world,errors=zip(*evidence)
        yield "CPU secondary",cpu_depth,world,errors


def _affine(row,intervals):
    parts=[_mul(_point(a),b,native=True) for a,b in zip(row[:3],intervals,strict=True)]
    (a,ae),(b,be),(c,ce)=parts
    ab,e1=_sum(a,b,native=True)
    abc,e2=_sum(ab,c,native=True)
    value,e3=_sum(abc,_point(row[3]),native=True)
    return value,ae+be+ce+e1+e2+e3


def phase_error(inverse,axes,phases,world,world_error):
    local,affine_error=zip(*(_affine(row,world) for row in inverse[:3]))
    for axis,phase in zip(axes,phases,strict=True):
        effective=tuple(sum(Q(axis[i])*Q(inverse[i][j]) for i in range(3)) for j in range(3))
        projected=sum(abs(a)*e for a,e in zip(effective,world_error,strict=True))
        local_rounding=sum(abs(Q(a))*e for a,e in zip(axis,affine_error,strict=True))
        _,projection_rounding=_affine((*axis,phase),local)
        yield projected+local_rounding+projection_rounding+_WRAP


def certify(scene,rendering,packed,host_inverses,*,native_limit,native_epsilon):
    count=rendering["reflection_bounces"]
    materials={scene.materials[obj.material].metallic for obj in scene.objects.values()}
    # A non-patterned reflector may reach a patterned second hit. Source and
    # wire thresholds differ, so use each consumer's genuine predicate.
    depths=(count if any(fp32(v)>fp32(.2) for v in materials) else 0,
            count if any(v>.2 for v in materials) else 0)
    limits=Q(native_limit),Q(rendering["max_distance"])
    epsilons=Q(native_epsilon),Q(rendering["epsilon"])
    slots=[(obj_id,scene.objects[obj_id].material,packed[obj_id],host_inverses[obj_id])
           for obj_id in packed]
    try:
        # Stream one reachable segment at a time; stop at the first derived
        # uncertifiable range. There is no authored reflection count cap.
        for consumer,bounce,world,errors in _ray_domains(scene,depths,limits,epsilons):
            for obj_id,name,native_inverse,cpu_inverse in slots:
                recipe=scene.film_solid_surfaces[name]
                inverse=native_inverse if consumer=="Common" else cpu_inverse
                for channel,binding in (("color",recipe.color),("bump",recipe.bump)):
                    if binding is None:
                        continue
                    where=f"material {name!r} instance {obj_id!r} {channel} {consumer} bounce {bounce}"
                    try:
                        bounds=tuple(phase_error(inverse,binding[0].axes,binding[0].phase,world,errors))
                    except ValueError as exc:
                        raise ValueError(f"{where}: {exc}") from exc
                    for coordinate,error in zip("UV",bounds,strict=True):
                        if error>=_PHASE:
                            raise ValueError(f"{where} {coordinate}: projected phase would lose binary32 period precision "
                                             f"(error bound {float(error):.6g} periods; need <1/256)")
    except (OverflowError,ValueError) as exc:
        raise ValueError(f"solid_surface {exc}; rebase, reorient, reduce effective frequency, or shorten an unused ray segment") from exc
