"""Overbound projected inputs from actual stock ordinary-film pose controls.

Camera domains are independent of material phase spans. This also covers
all in-domain camera overrides, not just the camera selected at a phase key.
"""
from bisect import bisect_left
from fractions import Fraction as Q
from operator import attrgetter

from film_projected_phase_precision import _ALPHA_ERROR, _stage_rounding, phase_spans
from film_projected_precision import (
    Bound, _mul, _round_add, _sub, base_after_layer, camera_basis,
    layer_error, point, primary_hit_delta, projected_coordinates, symmetric,
)
from film_wire_numeric import fp32


def _control(value):
    canonical = Q(fp32(value))
    return Bound(canonical, canonical, abs(canonical-Q(value)))


def _alpha(lo, hi, begin, end, interpolation):
    a=Bound(Q(lo-begin,end-begin), Q(hi-begin,end-begin), _ALPHA_ERROR)
    if interpolation=="smoothstep":
        # Preserve the true monotonic endpoint range while charging the
        # actual ordered arithmetic on each possible packed alpha.
        p=_mul(_mul(a, a), _sub(point(3), _mul(point(2), a)))
        exact=lambda x: x*x*(3-2*x)
        return Bound(exact(a.lo), exact(a.hi), p.e)
    return a


def _lerp(a,b,w):
    # Clip intervals preserve the nominal phase/lens blend, not grossly
    # decorrelated a and (b-a). Charge both split and contracted math.
    delta=_sub(b,a)
    scaled=_mul(delta,w)
    values=tuple(x+(y-x)*z for x in (a.lo,a.hi)
                 for y in (b.lo,b.hi) for z in (w.lo,w.hi))
    lo,hi=min(values),max(values)
    return Bound(lo,hi,_round_add(a,scaled,max(abs(lo),abs(hi))))


def _curve(base, track, a,b):
    if track is None:
        return tuple(map(_control,base))
    keys=track.keys
    pivot=Q(a+b,2)
    if pivot<=keys[0].tick or pivot>=keys[-1].tick:
        fixed=keys[0] if pivot<=keys[0].tick else keys[-1]
        return tuple(map(_control,fixed.value))
    i=bisect_left(keys,pivot,lo=1,key=attrgetter("tick"))
    left,right=keys[i-1:i+1]
    if not left.tick<=a<=b<=right.tick:
        raise ValueError("projected_surface: camera span crosses a stock control endpoint")
    # Existing camera tracks (unlike projected phase tracks) include the
    # right interior endpoint on the old side of a step.
    first=tuple(map(_control,left.value))
    if right.interpolation=="step":
        return first
    weight=_alpha(a,b,left.tick,right.tick,right.interpolation)
    return tuple(_lerp(x,_control(y),weight) for x,y in zip(first,right.value,strict=True))


def _control_spans(scene):
    for i,shot in enumerate(scene.shots):
        prev=scene.shots[i-1] if i and shot.transition!="cut" and shot.transition_ticks else None
        begin,end=shot.start_tick,shot.end_tick
        finish=begin+shot.transition_ticks if prev else begin
        edges={begin,end}
        if begin<finish<end:
            edges.add(finish)
        for candidate in (shot,) if prev is None else (shot,prev):
            for track in (candidate.position_track,candidate.target_track):
                if track is not None:
                    edges.update(k.tick for k in track.keys if begin<k.tick<end)
        edges=sorted(edges)
        for a,b in zip(edges,edges[1:]):
            # A singleton observes stock exact-key/shot selection. Between
            # edges the midpoint selects the branch, and the same branch
            # evaluated at both closed ends conservatively encloses the
            # open span. Include fractional samples used by CPU override.
            old=prev if a<finish else None
            yield shot,old,finish,Q(a),Q(a)
            yield shot,old,finish,Q(a),Q(b)
        if i+1==len(scene.shots):
            yield shot,None,finish,Q(end),Q(end)


def _camera_domain(shot,prev,finish,a,b):
    def pose(s):
        return (_curve(s.position,s.position_track,a,b),_curve(s.target,s.target_track,a,b))
    eye,target=pose(shot)
    if prev is not None:
        weight=_alpha(a,b,shot.start_tick,finish,shot.transition)
        old_eye,old_target=pose(prev)
        blend=lambda old,new: tuple(_lerp(x,y,weight) for x,y in zip(old,new,strict=True))
        eye,target=blend(old_eye,eye),blend(old_target,target)
    return eye,camera_basis(eye,target,tuple(map(_control,shot.up)))


def _hull(first, second):
    if first is None:
        return second
    return tuple(Bound(min(a.lo,b.lo),max(a.hi,b.hi),max(a.e,b.e)) for a,b in zip(first,second,strict=True))


def certify(scene, materials, *, native_limit, cpu_limit, visit_budget):
    """Check all integer presentation and continuous CPU override pose domains.

    Assumes ordinary bounce-zero solid traversal and its validated scene,
    lens and pose controls. Never assumes a normalized normal at a miss.
    Separately unions same-pose position and normal coordinates, and then
    checks every material phase span against each union. Full cross-product
    of tick counts is unnecessary; there is no clock correlation to retain.
    """
    modes={layer.coordinates for layers in materials.values() for layer in layers}
    used=0
    def charge():
        nonlocal used
        used+=1
        if used>visit_budget:
            raise ValueError("projected_surface: proof exhausted the scene record work budget")

    # The stock hit carries eye+ray*distance, distance < min(far/proj,
    # TRACE_LIMIT). Bounded normalized ray radius as in film_solid_precision.
    # CPU near seed/trace have two normalized ray values; accepted travel
    # is bounded by the same max_distance plus tiny FP64 boundary slack.
    cap=Q(5,4)*max(Q(cpu_limit),Q(native_limit))
    travel=_mul(symmetric(Q(5,4)),Bound(0,max(Q(cpu_limit),Q(native_limit))))
    domains={}
    queue=[]
    for shot,prev,finish,begin,end in _control_spans(scene):
        queue.append((begin,end))
        while queue:
            a,b=queue.pop()
            charge()
            try:
                eye,basis=_camera_domain(shot,prev,finish,a,b)
                current={}
                if "camera_position" in modes:
                    delta=primary_hit_delta(eye,(travel,)*3)
                    # Additional FP64 offset/seed addition and normalized-ray
                    # error for the CPU path, bounded by two FP32-sized envelopes.
                    delta=tuple(Bound(d.lo,d.hi,d.e+2*_stage_rounding(o.mag+cap))
                                for o,d in zip(eye,delta,strict=True))
                    current["camera_position"]=projected_coordinates(basis,position_delta=delta)
                if "camera_normal" in modes:
                    current["camera_normal"]=projected_coordinates(basis)
            except ValueError as exc:
                if a==b:
                    raise ValueError(f"projected_surface: camera {shot.id!r} tick {a}: {exc}; rebase or separate pose controls") from exc
                mid=(a+b)/2
                queue.extend(((mid,b),(a,mid)))
                continue
            for mode,value in current.items():
                domains[mode]=_hull(domains.get(mode),value)
    for name,layers in materials.items():
        generation=tuple(map(_control,scene.materials[name].base_color[:3]))
        for layer in layers:
            try:
                mask=Q(0)
                for phase in phase_spans(layer.ticks,layer.phases,layer.interpolation,scene.duration_ticks):
                    charge()
                    try:
                        _,err=layer_error(layer,phase,domains[layer.coordinates])
                    except ValueError as exc:
                        raise ValueError(f"ticks {phase.begin}..{phase.end}: {exc}") from exc
                    mask=max(mask,err)
                generation=base_after_layer(generation,layer,mask)
            except ValueError as exc:
                raise ValueError(f"projected_surface: material {name!r} {layer.coordinates}: {exc}; rebase or reduce effective frequency") from exc
    return used
