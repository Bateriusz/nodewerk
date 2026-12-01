"""Numerical admission for the shared FP32 film scene, independent of proof fixtures."""
from bisect import bisect_left
from dataclasses import replace
from operator import attrgetter
import math
import struct

from film_wire_numeric import (
    FLOAT32_NORMAL_MIN, _SAFE_DOT_MAX, MAX_LINEAR_NORM, TRANSFORM_PIVOT_EPSILON,
    _lerp_corners, _lerp_error, _blend_error, scale_segment_bounds,
    allow_input_ftz, fp32, length2_limits, lerp_overflow, minus, times, valid_forward, valid_lens, usable_scale, vec32,
    shader_alpha_bounds as _alpha_range, shader_lerp_values as _lerp32,
)
from nw13_render import RenderError, invert_matrix
from nw13_scene import SceneError, _pose_state, multiply_matrix, transform_matrix


def _validate_track_lerp(track, identifier):
    if track is None:
        return
    packed=[]
    for key in track.keys:
        try:
            packed.append(vec32(key.value))
        except (OverflowError,struct.error) as error:
            raise ValueError(f"{identifier} at tick {key.tick}: key is not representable in NFS1 binary32; rebase the controls") from error
    for i,(left,right) in enumerate(zip(track.keys,track.keys[1:])):
        if left.tick==right.tick or right.interpolation=="step":
            continue
        for axis,a,b in zip("xyz",packed[i],packed[i+1],strict=True):
            if failure:=lerp_overflow(a,b):
                raise ValueError(f"{identifier}.{axis} ticks {left.tick}..{right.tick}: binary32 {failure} overflows shader lerp; rebase, add an intermediate key, or author a step")


def _track32(track):
    if track is None:
        return None
    keys = tuple(replace(key, value=vec32(key.value)) for key in track.keys)
    return replace(track, keys=keys), track


def _axis_interval(values):
    values=tuple(values)
    return min(values),max(values)


def _curve_range(base, view, a, b, *, source_only=False):
    # Each interval is cut at the union of control ticks and their integer
    # successors. At most one pair and one easing rule apply throughout it.
    if not view:
        packed,source=base
        samples=[source] if source_only else [packed,source]
    else:
        track,source_track=view
        source=source_track.value_at(a)
        packed=source if source_only else track.value_at(a)
        samples=[source,source_track.value_at(b)]
        if not source_only:
            samples.extend((packed,track.value_at(b)))
        if a>track.keys[0].tick and b<track.keys[-1].tick:
            right=bisect_left(track.keys,a,lo=1,key=attrgetter("tick"))
            left=track.keys[right-1]; end=track.keys[right]
            left_src=source_track.keys[right-1]; end_src=source_track.keys[right]
            if end.interpolation!="step":
                clock=(left.tick,end.tick,end.interpolation)
                smooth=end.interpolation=="smoothstep"
                gpu_weights=None if source_only else _alpha_range(left.tick,end.tick,a,b,smooth)
                cpu_weights=[(t-left.tick)/(end.tick-left.tick) for t in (a,b)]
                if smooth:
                    cpu_weights=[w*w*(3-2*w) for w in cpu_weights]
                    if source_only:
                        # Eased FP64 samples may round nonmonotonically close
                        # to a flat endpoint. Bound the calculation, not just
                        # two sampled values.
                        pad=8*2.0**-53*max(cpu_weights)
                        cpu_weights=[max(0.,cpu_weights[0]-pad),cpu_weights[1]+pad]
                result=[]; signatures=[]
                for x,y,c,d in zip(left.value,end.value,left_src.value,end_src.value,strict=True):
                    actual=_lerp_corners((c,),(d,),cpu_weights)
                    if not source_only:
                        actual.extend(_lerp32(x,y,gpu_weights))
                    else:
                        x,y=c,d
                    result.append(_axis_interval(actual))
                    signatures.append(("constant",x,c) if x==y and c==d else
                        ("lerp",clock,x,y,c,d,gpu_weights,cpu_weights))
                return result,signatures
    if source_only:
        ranges=list(map(_axis_interval,zip(*samples,strict=True)))
        packed=source
    else:
        ranges=[_axis_interval([*values,*allow_input_ftz(x)])
                for values,x in zip(zip(*samples,strict=True),packed,strict=True)]
    signatures=[("constant",x,y) if lo==hi or (not view or b<=track.keys[0].tick or
                 a>=track.keys[-1].tick or a==b) else None
                for (lo,hi),x,y in zip(ranges,packed,source,strict=True)]
    return ranges,signatures


def _axis_forward(eye,target,eco,tco,source_only):
    if eco is not None and eco==tco:
        return 0.,0.
    if eco and tco and eco[0]==tco[0]=="lerp" and eco[1]==tco[1]:
        _,_,e0,e1,ec0,ec1,gw,cw=eco
        _,_,t0,t1,tc0,tc1,_,_=tco
        cpu=[(tc0-ec0)+((tc1-tc0)-(ec1-ec0))*w for w in cw]
        cpu_error=16*2.0**-53*max(map(abs,(ec0,ec1,tc0,tc1)))
        if source_only:
            return min(cpu)-cpu_error,max(cpu)+cpu_error
        de=fp32(e1-e0); dt=fp32(t1-t0)
        if any(0<abs(v)<FLOAT32_NORMAL_MIN for v in (e0,e1,t0,t1,de,dt)):
            return minus(target,eye)
        gpu=[(t0-e0)+(dt-de)*w for w in gw]
        error=_lerp_error(e0,de,gw)+_lerp_error(t0,dt,gw)
        return min(min(gpu)-error,min(cpu)-cpu_error),max(max(gpu)+error,max(cpu)+cpu_error)
    return minus(target,eye)


def _forward(eye,target,*,source_only=False):
    return [_axis_forward(*row,source_only) for row in zip(eye[0],target[0],eye[1],target[1],strict=True)]


def _cpu_pose_valid(row,shot,a,b):
    # The independent CPU reference really constructs and normalizes both
    # source poses before blending. Its double values are not NFS1 controls.
    if a==b:
        try:
            _pose_state(shot,a,0.,False)
        except SceneError:
            return False
        return True
    eye,target,_,pt,tt=row
    view_eye=_curve_range(eye,pt,a,b,source_only=True)
    view_target=_curve_range(target,tt,a,b,source_only=True)
    forward=_forward(view_eye,view_target,source_only=True)
    lower,upper=length2_limits(forward)
    margin=32*2.0**-53
    if not lower>1e-18*(1+margin):
        return False
    cross=[]
    for j,k in ((1,2),(2,0),(0,1)):
        left=times(forward[j],(shot.up[k],)*2)
        right=times(forward[k],(shot.up[j],)*2)
        lo,hi=minus(left,right)
        slack=margin*(max(map(abs,left))+max(map(abs,right)))
        cross.append((lo-slack,hi+slack))
    cross_lower,_=length2_limits(cross)
    return cross_lower>1e-18*upper*(1+margin)


def _blend_lerp_failure(before,current,weights):
    for axis,old,new,before_sig,current_sig in zip("xyz",before[0],current[0],before[1],current[1],strict=True):
        if before_sig is not None and before_sig==current_sig:
            continue  # Both operands are the same already-certified expression.
        if any(lerp_overflow(x,y,weights[1]) for x in old for y in new):
            return axis
    return None


def _blend_forward(old_eye,old_target,eye,target,old_forward,forward,weights):
    if weights[1]==0.:
        # The caller already proved both subtractions finite. Adding an exact
        # zero product must not spend rounding allowance on a large camera rail.
        return old_forward
    result=[]
    for a,b,oe,ot,e,t,osh,tsh,esh,csh in zip(old_forward,forward,
            old_eye[0],old_target[0],eye[0],target[0],
            old_eye[1],old_target[1],eye[1],target[1],strict=True):
        if osh is not None and esh is not None and osh==tsh and esh==csh:
            result.append((0.,0.))
            continue
        if osh is not None and tsh is not None and osh==esh and tsh==csh:
            result.append(a)  # Blending identical active expressions leaves their difference unchanged.
            continue
        # Compose the relative channel using the common blend weight. Only
        # the two actual per-axis lerps incur independent additive rounding.
        values=_lerp_corners(a,b,weights)
        err=(0. if osh is not None and osh==esh else _blend_error(oe,e,weights))
        err+=(0. if tsh is not None and tsh==csh else _blend_error(ot,t,weights))
        result.append((min(values)-err,max(values)+err))
    return result


def _validate_cameras(scene, visit_budget):
    def source_and_wire(value):
        return vec32(value),value

    shots=[]
    for shot in scene.shots:
        _validate_track_lerp(shot.position_track,f"film camera {shot.id} eye")
        _validate_track_lerp(shot.target_track,f"film camera {shot.id} target")
        try:
            up=[_axis_interval([*allow_input_ftz(v),s]) for v,s in zip(*source_and_wire(shot.up),strict=True)]
            row=(source_and_wire(shot.position),source_and_wire(shot.target),up,
                 _track32(shot.position_track),_track32(shot.target_track))
            lens=tuple(map(fp32, (shot.fov_degrees,shot.aspect,shot.near,shot.far)))
        except (OverflowError, struct.error) as error:
            raise ValueError(f"film camera {shot.id}: pose/projection overflows NFS1 float32; rebase the shot") from error
        if not valid_lens(*lens):
            raise ValueError(f"film camera {shot.id}: projection is invalid after NFS1 float32 quantization; adjust lens/clipping")
        shots.append(row)

    for index, shot in enumerate(scene.shots):
        eye,target,up,pt,tt = shots[index]
        prior = shots[index-1] if index and shot.transition != "cut" and shot.transition_ticks else None
        begin=shot.start_tick
        end=shot.end_tick + int(index+1 == len(shots))
        # Fixed/readable pose segments, plus step boundaries and transitions.
        transition=begin+shot.transition_ticks if prior else begin
        boundaries={begin,end,transition}
        for view in (pt,tt,*(() if prior is None else prior[3:])):
            if view:
                for key in view[0].keys:
                    boundaries.update(t for t in (key.tick,key.tick+1) if begin<t<end)
        ordered=sorted(boundaries)
        for low,high in zip(ordered,ordered[1:]):
            queue=[(low,high-1)]
            while queue:
                a,b=queue.pop()
                visit_budget-=1
                if visit_budget < 0:
                    raise ValueError(f"film camera {shot.id}: numerical validation requires more intervals than available; simplify or rebase poses")
                try:
                    now_eye,now_target=_curve_range(eye,pt,a,b),_curve_range(target,tt,a,b)
                    forward=_forward(now_eye,now_target)
                    cpu_poses_safe=True
                    blend_failure=None
                    if prior and b < transition:
                        weights=_alpha_range(begin,transition,a,b,shot.transition=="smoothstep")
                        old_eye=_curve_range(prior[0],prior[3],a,b)
                        old_target=_curve_range(prior[1],prior[4],a,b)
                        old_forward=_forward(old_eye,old_target)
                        cpu_poses_safe=(_cpu_pose_valid(prior,scene.shots[index-1],a,b)
                                        and _cpu_pose_valid(shots[index],shot,a,b))
                        # Each eye/target lerp must be finite even when they
                        # share a signature. Infinity minus infinity is not
                        # a correlated zero in the shader.
                        for label,old,new in (("eye",old_eye,now_eye),("target",old_target,now_target)):
                            if axis:=_blend_lerp_failure(old,new,weights):
                                blend_failure=f"{label}.{axis}"
                                break
                        if blend_failure is None:
                            forward=_blend_forward(old_eye,old_target,now_eye,now_target,old_forward,forward,weights)
                except (OverflowError,struct.error) as error:
                    raise ValueError(f"film camera {shot.id} at tick {a}: pose arithmetic overwhelms NFS1 float32; rebase the controls") from error
                if blend_failure is None and cpu_poses_safe and valid_forward(forward,up):
                    continue
                if a==b and blend_failure is not None:
                    raise ValueError(f"film camera {shot.id} {blend_failure} transition at tick {a}: binary32 shader lerp can overflow; rebase the shots or author a cut")
                if a==b and not cpu_poses_safe:
                    raise ValueError(f"film camera {shot.id} at tick {a}: source eye/target/up cannot form a CPU reference basis during the transition; rebase or separate the controls")
                if a==b:
                    raise ValueError(f"film camera {shot.id} at tick {a}: eye/target/up cannot form a safe NFS1 float32 basis; rebase or separate the controls")
                mid=(a+b)//2
                queue.extend(((mid+1,b),(a,mid)))


def _linear_norm_bound(matrix):
    rows = [tuple(map(abs,row[:3])) for row in matrix[:3]]
    return math.sqrt(max(map(sum,rows))*max(map(sum,zip(*rows,strict=True))))


def _inverse_linear(matrix):
    # The shipped matrix is already an inverse. Check its binary32 linear
    # part's rank without imposing the CPU forward-transform pivot floor on
    # those inverse coefficients themselves.
    (a,b,c),(d,e,f),(g,h,i)=(row[:3] for row in matrix[:3])
    adj=((e*i-f*h,c*h-b*i,b*f-c*e),
         (f*g-d*i,a*i-c*g,c*d-a*f),
         (d*h-e*g,b*g-a*h,a*e-b*d))
    det=math.fsum((a*adj[0][0],b*adj[1][0],c*adj[2][0]))
    if not det:
        raise RenderError("packed world inverse is singular")
    return tuple(tuple(value/det for value in row) for row in adj)


def _static_frame(obj, parent):
    local = obj.local_matrix(0)
    local_inverse = invert_matrix(local)
    world = multiply_matrix(parent[0],local) if parent else local
    # Same multiply order as the NFS1 cached inverse, before storing floats.
    cached_inverse = multiply_matrix(local_inverse,parent[1]) if parent else local_inverse
    wire_inverse = tuple(vec32(row) for row in cached_inverse)
    authored_inverse = invert_matrix(world)
    wire_world = _inverse_linear(wire_inverse)
    lower=1/max(_linear_norm_bound(authored_inverse),_linear_norm_bound(wire_inverse))
    upper=max(_linear_norm_bound(world),_linear_norm_bound(wire_world))
    if not (0 < lower <= upper <= MAX_LINEAR_NORM and 1/lower <= math.sqrt(_SAFE_DOT_MAX)):
        raise RenderError("static affine span exceeds the finite ray-normalization envelope")
    return (world,cached_inverse),(lower,upper)


def _translation_frame(obj,parent_world):
    """The CPU inverts the actual constant linear kernel, not rounded GPU estimates.

    Translation (even if animated) cannot change its 3×3 pivots. Binary32
    coefficients, varying offsets and ray normalization are independently
    checked on the actual emitted records by validate_authored_transforms.
    A one-size-fits-all subtraction of the largest coefficient's rounding
    error from every singular value would reject e.g. diag(1e8,1,1).
    """
    local=obj.local_matrix(0)
    world=multiply_matrix(parent_world,local) if parent_world else local
    inverse=invert_matrix(world)
    return world,(1/_linear_norm_bound(inverse),_linear_norm_bound(world))


def _constant_linear(obj):
    for channel in ("transform.rotation","transform.scale"):
        track=obj.tracks.get(channel)
        if track and any(key.value!=track.keys[0].value for key in track.keys[1:]):
            return False
    return True


def validate_scene(scene, *, camera_visit_budget):
    # Every active scale curve stays inside its key extrema (linear/eased/
    # step); products bound the singular values of the parent composition.
    # This applies to every tick without iterating the playback duration.
    envelopes={}
    cpu_check=set()
    static_frames={}
    constant_frames={}
    for obj in scene.objects.values():
        chain=[]
        while obj.id not in envelopes:
            chain.append(obj)
            if obj.parent is None:
                break
            obj=scene.objects[obj.parent]
        for obj in reversed(chain):
            for channel,curve in obj.tracks.items():
                _validate_track_lerp(curve,f"film object {obj.id} {channel}")
            track=obj.tracks.get("transform.scale")
            controls=[(None,obj.scale)] if not track else [(key.tick,key.value) for key in track.keys]
            lo,hi=math.inf,0
            for tick,value in controls:
                try:
                    q=vec32(value)
                except (OverflowError, struct.error):
                    q=(0,0,0)
                if not all(usable_scale(v) for v in (*value,*q)):
                    at=f" at tick {tick}" if tick is not None else ""
                    raise ValueError(f"film object {obj.id} transform.scale{at}: inverse cannot be represented safely; use a larger nonzero scale or normalize geometry units")
                lo=min(lo,*map(abs,value),*map(abs,q));hi=max(hi,*map(abs,value),*map(abs,q))
            if track:
                for i, (left, right) in enumerate(zip(track.keys, track.keys[1:]), start=1):
                    duration = right.tick-left.tick
                    if not duration or right.interpolation == "step":
                        continue
                    # At the span's final tick trackAt returns the stored last
                    # key; at inner control ticks the preceding lerp executes.
                    last = duration-int(i == len(track.keys)-1)
                    for axis, a, b in zip("xyz", vec32(left.value), vec32(right.value), strict=True):
                        low, high = scale_segment_bounds(a,b,duration,last,right.interpolation == "smoothstep")
                        if not (low > TRANSFORM_PIVOT_EPSILON and high <= MAX_LINEAR_NORM):
                            raise ValueError(f"film object {obj.id} transform.scale.{axis} ticks {left.tick}..{right.tick}: binary32 interpolation cannot guarantee an invertible scale; add an intermediate key or author a step")
                        lo,hi=min(lo,low),max(hi,high)
            if _constant_linear(obj) and (obj.parent is None or obj.parent in constant_frames):
                try:
                    if not obj.tracks and (obj.parent is None or obj.parent in static_frames):
                        frame,envelopes[obj.id]=_static_frame(obj,static_frames.get(obj.parent))
                        static_frames[obj.id]=frame
                        constant_frames[obj.id]=frame[0]
                    else:
                        constant_frames[obj.id],envelopes[obj.id]=_translation_frame(obj,constant_frames.get(obj.parent))
                except (RenderError, OverflowError, struct.error) as error:
                    raise ValueError(f"film object {obj.id} inherited transform.scale bounds: composed constant-linear inverse is unsafe; normalize parent scale ({error})") from error
                continue
            lower,upper=envelopes.get(obj.parent,(1,1))
            lo*=lower;hi*=upper
            # A max-column pivot is >= sigma_min/sqrt(3), including the
            # Schur complements (their inverse is a subblock of the inverse).
            if lo <= math.sqrt(3)*TRANSFORM_PIVOT_EPSILON or hi > MAX_LINEAR_NORM:
                # Prove exceptional paths from their synchronized effective keys.
                # Independent extrema can come from opposite sides of a step.
                cpu_check.add(obj.id)
            envelopes[obj.id]=(lo,hi)
    for light in scene.lights.values():
        _validate_track_lerp(light.position_track,f"film light {light.id} position")
    if scene.film_lanes:
        import film_effects
        for emitter in film_effects.lanes(scene.film_lanes[0]):
            _validate_track_lerp(emitter.origin_track,f"film emitter {emitter.id} origin")
    _validate_cameras(scene,camera_visit_budget)
    return cpu_check
