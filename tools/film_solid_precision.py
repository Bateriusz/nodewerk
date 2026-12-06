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


# Independent arithmetic allowances, not bounds on authoring controls.
_U32 = Q(2)**-24
_MIN32 = Q(FLOAT32_NORMAL_MIN)
_RSQ_REL = 8*_U32


def _symmetric(m):
    return -m,m


def _dot_stage(lhs,rhs):
    """Finite, separately rounded three products, then the two ordered sums."""
    (a,ae),(b,be),(c,ce)=(_mul(x,y,native=True) for x,y in zip(lhs,rhs,strict=True))
    ab,e1=_sum(a,b,native=True)
    total,e2=_sum(ab,c,native=True)
    return total,ae+be+ce+e1+e2


def _unit_error(vector,min_norm):
    # Explicitly prove finite products and sums for the executed squared
    # length. For nonnegative terms its lower end is better bounded by
    # relative error, rather than subtracting an unrelated maximum ULP.
    _dot_stage(vector,vector)
    square=min_norm*min_norm
    if min_norm<=0:
        raise ValueError("raw shading normal is not provably nonzero")
    # Three products/two sums, including our input and output FTZ envelope.
    relative=8*_U32+8*_MIN32/square
    if square*(1-relative)<=_MIN32:
        raise ValueError("raw shading normal squared length is not provably normal and positive")
    # Reciprocal square root relative error against actual dot + reciprocal
    # sensitivity to that dot. Then one multiply per component and FTZ.
    perturbation=relative/(1-relative)
    scale=(1+perturbation)*(1+_RSQ_REL)
    return scale-1+_U32*scale+8*_MIN32


def _input_unit_error():
    # The stock normal is already a normalize result. For any finite
    # nonzero result, its largest component has magnitude in [1/4,5/4]:
    # the positive source square sum is no more than 3*max(src)^2,
    # rounded/denormal positive terms are at most twice their real value,
    # and rsq's relative error leaves margin both ways. The HLSL defends
    # this operational input domain without changing the geometric normal.
    # Each /max component is at most 1; an allowed reciprocal + multiply
    # uses at most (8+1+small)u relative error, conservatively 16u.
    divide=16*_U32
    # The normalizing map moves by at most twice the L2 input error.
    # sqrt(3)<2, so divide is charged 4x and the raw rescale norm is >=1-2e.
    return 4*divide+_unit_error((_symmetric(1+divide),)*3,1-2*divide)


def bump_error(inverse,axes,height,phase_errors):
    """Bound numerical chord error against the same valid selected geometry.

    The exact target uses a unit copy of Ng, never a modified geometric hit.
    Color has no derivative consumer and is not included in this certificate.
    """
    u,v=phase_errors
    weights=(32*u+16*v,32*v+16*u)
    axes=tuple(tuple(map(Q,row)) for row in axes)
    height=Q(height)
    effective=tuple(tuple(height*sum(row[i]*Q(inverse[i][j]) for i in range(3))
                          for j in range(3)) for row in axes)
    phase=sum(e*abs(x) for e,row in zip(weights,effective,strict=True) for x in row)
    ideal_magnitude=4*sum(abs(x) for row in effective for x in row)

    # In the bump-only split pulse/slope expression, k=f(1-f)<=1/4,
    # and the pulse/slope errors are bounded by 18u and 96u. The
    # multiply produces an error <192u on a derivative weight (with FTZ).
    # Propagate that separately from the input phase error above.
    coeff=192*_U32
    w=_symmetric(4+coeff)
    local=[]
    for a,b in zip(*axes,strict=True):
        try:
            ax,ea=_mul(w,_point(a),native=True)
            bx,eb=_mul(w,_point(b),native=True)
            value,es=_sum(ax,bx,native=True)
        except ValueError as exc:
            raise ValueError("pre-inverse local bump derivative is not finite") from exc
        local.append((value,coeff*(abs(a)+abs(b))+ea+eb+es))
    world=[]
    for j in range(3):
        col=tuple(_point(inverse[i][j]) for i in range(3))
        try:
            transformed,e=_dot_stage(tuple(x[0] for x in local),col)
            scaled,es=_mul(_point(height),transformed,native=True)
        except ValueError as exc:
            raise ValueError("bump inverse derivative or signed height operation is not finite") from exc
        inherited=sum(abs(Q(inverse[i][j]))*local[i][1] for i in range(3))
        world.append((scaled,abs(height)*(e+inherited)+es))
    e_gradient=phase+sum(e for _,e in world)

    n_error=_input_unit_error()
    n=(_symmetric(1+n_error),)*3
    g=tuple(x for x,_ in world)
    dot,e_dot=_dot_stage(n,g)
    raw=[]
    for ni,gi in zip(n,g,strict=True):
        along,e1=_mul(ni,dot,native=True)
        # Intervals here are symmetric: changing sign leaves their bounds.
        tangent,e2=_sum(gi,along,native=True)
        final,e3=_sum(ni,tangent,native=True)
        raw.append((final,_magnitude(ni)*e_dot+e1+e2+e3))
    # For exact unit n, P=I-n*n^T is an orthogonal projector. The ideal
    # raw vector n-PG has norm >= 1 under both signed height directions.
    projector=(2+n_error)*n_error
    delta=n_error+e_gradient+projector*(ideal_magnitude+e_gradient)+sum(e for _,e in raw)
    if 2*delta>=_PHASE:
        return 2*delta
    return 2*delta+_unit_error(tuple(x for x,_ in raw),1-delta)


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
                    if channel=="bump":
                        try:
                            chord=bump_error(inverse,binding[0].axes,binding[1],bounds)
                        except ValueError as exc:
                            raise ValueError(f"{where}: {exc}") from exc
                        if chord>=_PHASE:
                            raise ValueError(f"{where}: normalized bump numerical error cannot be certified "
                                             f"(unit normal chord bound {float(chord):.6g}; need <1/256)")
    except (OverflowError,ValueError) as exc:
        raise ValueError(f"solid_surface {exc}; rebase, reorient, reduce effective frequency, or shorten an unused ray segment") from exc
