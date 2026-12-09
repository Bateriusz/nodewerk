"""Deterministic finite envelopes of packed NFS1 frameAt and length(raw).

Reconstructs the actual track selection, rounded kernel and child-to-parent
composition without authored pose re-evaluation. Callers must certify scene
and camera reach and both slabs before using a frame to publish any bound.
"""
from dataclasses import dataclass, field
from fractions import Fraction
from functools import lru_cache
import hashlib
from math import factorial, isfinite

from film_scene_table import HEADER, KEY, NONE, OBJECT, SHOT, _track_segment
from film_sweep_affine import SweepIncomplete, SweepWork, certify_preimage
from film_sweep_numeric import Interval, f32_bits, f32_rational
from film_sweep_ray import (MAXIMUM, NORMAL, ONE, U, ZERO, RayProofIncomplete,
                            _ensure_finite, _ftz_loss, _op_error, _product_error, _upper,
                            _with_error, enclosed_division, enclosed_dot)


NEGONE=Interval.point(-1)
_PI=Interval(Fraction("3.14159265358979323846264338327950288419716939937510"),
             Fraction("3.14159265358979323846264338327950288419716939937511"))
_HALF_PI=_PI*Interval.point(Fraction(1,2))
_RAD=Interval.point(f32_rational(0x3c8efa35))
_TRIG_ERROR=Fraction(8,10000)


def _neg(x):
    return ZERO-x


def _square(x):
    return Interval(0 if x.low<=0<=x.high else min(x.low*x.low,x.high*x.high),x.magnitude()**2)


def _hdot(row,vector,offset=ZERO):
    return enclosed_dot(row,vector,offset).actual


def _rounded_product(a,b):
    return _with_error(a*b,_product_error(a,b)).actual


def _cmin(x):
    return 0 if x.low<=0<=x.high else min(abs(x.low),abs(x.high))


def _integer_hlsl(value):
    return f32_rational(f32_bits(value))


def _alpha(first,last,lo,hi,smooth):
    numer=Interval(_integer_hlsl(lo-first),_integer_hlsl(hi-first))
    alpha=enclosed_division(numer,Interval.point(_integer_hlsl(last-first))).actual
    # The unsigned numerator and positive denominator cannot produce a
    # negative finite rounded result, and exact endpoints are representable.
    alpha=Interval(max(0,alpha.low),alpha.high)
    if not smooth:
        return alpha
    x2=_square(alpha)
    x2_actual=_rounded_product(alpha,alpha)
    y=Interval.point(3)-alpha*Interval.point(2)
    y_actual=enclosed_dot((Interval.point(-2),),(alpha,),Interval.point(3))
    ex=_product_error(alpha,alpha)
    ey=y_actual.error
    radius=ex*y.magnitude()+ey*x2.magnitude()+ex*ey+_product_error(x2_actual,y_actual.actual)
    # Use the range of the exact polynomial before operation errors; treating
    # w² and 3−2w as independent would amplify eased tracks at their endpoints.
    values=[w*w*(3-2*w) for w in (alpha.low,alpha.high)]
    if alpha.low<1<alpha.high:
        values.append(1)
    return _with_error(Interval(min(values),max(values)),_upper(radius)).actual


def _lerp(x,y,weight):
    delta=enclosed_dot((NEGONE,),(x,),y)
    # DXIL lerp: left + (right-left)*alpha, fused or split after the
    # subtract. Preserve the correlation with the ideal endpoint slope.
    sample=enclosed_dot((delta.actual,),(weight,),x)
    points=tuple(p+(q-p)*w for p in (x.low,x.high) for q in (y.low,y.high)
                 for w in (weight.low,weight.high))
    ideal=Interval(min(points),max(points))
    return _with_error(ideal,_upper(delta.error*weight.magnitude()+sample.error)).actual


def _channel(segment,a,b):
    if not segment[0]:
        return tuple(Interval.point(v) for v in segment[1])
    mode,left,right,first,last=segment
    weight=_alpha(first,last,a,b,mode==3)
    return tuple(_lerp(Interval.point(p),Interval.point(q),weight)
                 for p,q in zip(left,right,strict=True))


def _camera_records(shots,keys,begin,end):
    if not shots or len(shots)%SHOT.size or len(keys)%KEY.size or not 0<=begin<=end:
        raise ValueError("invalid admitted packed camera input")
    count=len(shots)//SHOT.size
    def shot(i):
        return SHOT.unpack_from(shots,i*SHOT.size)
    def key(i):
        return KEY.unpack_from(keys,i*KEY.size)
    if begin<shot(0)[0] or end>shot(count-1)[1]:
        raise ValueError("packed camera interval outside admitted presentation clock")
    return count,shot,key


def packed_camera_spans(shots,keys,begin,end):
    """Split a closed presentation interval at actual packed camera cuts.

    Include both tracked channels and any prior shot still read by a blend.
    Keys and key+1 are independent boundaries: at an interior key a step
    channel still uses its predecessor. Work is proportional to packed
    records, not duration or pixel count. No action-time mapping here.
    """
    count,shot,key=_camera_records(shots,keys,begin,end)

    def cut_track(cuts,row,a,b):
        for start,size in (row[17:19],row[19:21]):
            for i in range(start,start+size):
                tick=key(i)[0]
                cuts.update(t for t in (tick,tick+1) if a<t<b)

    cuts={begin,end+1}
    for i in range(count):
        row=shot(i)
        a=max(begin,row[0])
        b=min(end+1,shot(i+1)[0]) if i+1<count else end+1
        if a>=b:
            continue
        cuts.update((a,b))
        cut_track(cuts,row,a,b)
        if i and row[3]:
            # The previous shot's own end does not clamp its track read.
            blend=min(b,row[0]+row[2])
            if a<blend:
                cuts.add(blend)
                cut_track(cuts,shot(i-1),a,blend)
    ordered=sorted(cuts)
    return tuple((a,b-1) for a,b in zip(ordered,ordered[1:]))


def _camera_span(shots,keys,begin,end):
    count,shot,key=_camera_records(shots,keys,begin,end)
    lo,hi=0,count-1
    while lo<hi:
        mid=(lo+hi+1)//2
        if shot(mid)[0]<=begin:
            lo=mid
        else:
            hi=mid-1
    row=shot(lo)
    if lo<count-1 and end>=shot(lo+1)[0]:
        raise RayProofIncomplete("packed shot boundary inside candidate span")
    blend=bool(lo and row[3] and begin-row[0]<row[2])
    if blend and end-row[0]>=row[2]:
        raise RayProofIncomplete("packed camera blend boundary inside candidate span")
    prev,weight=(shot(lo-1),_alpha(row[0],row[0]+row[2],begin,end,row[3]==2)) if blend else (None,None)
    return row,prev,weight,key


def _camera_component(row,previous,weight,key,base,start,begin,end):
    def value(record):
        segment,stop=_track_segment(record[base:base+3],record[start],record[start+1],begin,key)
        if end>stop:
            raise RayProofIncomplete("packed camera key boundary inside candidate span")
        return _channel(segment,begin,end)
    current=value(row)
    if previous is None:
        return current
    return tuple(_lerp(a,b,weight) for a,b in zip(value(previous),current,strict=True))


def packed_primary_origin(shots,keys,begin,end):
    """Certify actual cameraAt eye input on one packed transition/key span."""
    row,previous,weight,key=_camera_span(shots,keys,begin,end)
    return _camera_component(row,previous,weight,key,4,17,begin,end)


@dataclass(frozen=True)
class BasisVector:
    components: tuple
    length: Interval
    squared_dot: Interval
    reciprocal: Interval
    multiply_error: Fraction


@dataclass(frozen=True)
class CameraBasis:
    eye: tuple
    target: tuple
    authored_up: tuple
    forward: BasisVector
    right: BasisVector
    up: BasisVector
    forward_right_dot: Fraction
    forward_up_dot: Fraction


def _l2_upper(values):
    return Interval.point(sum(x*x for x in values)).sqrt().high


def _cross(a,b):
    pairs=((1,2),(2,0),(0,1))
    return tuple(enclosed_dot((a[j],_neg(a[k])),(b[k],b[j])) for j,k in pairs)


def _normalize_components(vector,*,length_lower=0):
    """Enclose the observed Dot3/Rsqrt, then mul normalization.

    Positive squared length and normal reciprocal are proved, not assumed.
    Retain the common scale across components for the output norm (an
    independent component box alone would include zero). The rsq bound is
    the Direct3D functional spec's 2^-21 relative bound for positive normal
    operands. No statement about normalize(0) or adversarial NaNs.
    """
    v2=Interval(max(Fraction(length_lower)**2,sum(_cmin(v)**2 for v in vector)),
                sum(v.magnitude()**2 for v in vector))
    # Take the operation envelope, but intersect the ideal dot with its
    # actual sum-of-squares range instead of treating v_j*v_j independently.
    error=enclosed_dot(vector,vector).error
    dot=Interval(v2.low-error,v2.high+error)
    if dot.low<NORMAL:
        raise RayProofIncomplete("packed basis dot does not prove a positive normal squared length")
    _ensure_finite(dot.high)
    rsq_error=4*U
    rsq=Interval(1-rsq_error,1+rsq_error)/dot.sqrt()
    _ensure_finite(rsq.high)
    if rsq.low<NORMAL:
        raise RayProofIncomplete("packed basis reciprocal square root may not stay normal")
    # For any same actual v and y=Dot3(v,v), y/v^2 lies within
    # [1-rho,1+rho]. This bounds ||v*rsqrt(y)|| prior to mul rounding.
    rho=error/v2.low
    ideal_length=Interval(1-rsq_error,1+rsq_error)/Interval(1-rho,1+rho).sqrt()
    components=[]
    errors=[]
    for v in vector:
        ideal=v*rsq
        ideal=Interval(max(ideal.low,-ideal_length.high),min(ideal.high,ideal_length.high))
        e=_upper(_ftz_loss(v)*rsq.high+_op_error(ideal.magnitude()))
        components.append(_with_error(ideal,e).actual)
        errors.append(e)
    radius=_l2_upper(errors)
    length=Interval(ideal_length.low-radius,ideal_length.high+radius)
    if length.low<NORMAL:
        raise RayProofIncomplete("packed basis normalization loses its positive length")
    return BasisVector(tuple(components),length,dot,rsq,radius)


def _normalized_cross(a,b,*,length_lower=0):
    actual=_cross(a,b)
    radius=_l2_upper(row.error for row in actual)
    basis=_normalize_components(tuple(row.actual for row in actual),
                                 length_lower=max(0,Fraction(length_lower)-radius))
    # The unrounded cross is orthogonal to both original inputs. Only the
    # cross arithmetic and final normalize mul contribute to their dot.
    return basis,_upper(basis.reciprocal.high*radius+basis.multiply_error)


def packed_primary_basis(shots,keys,begin,end):
    """Certify cameraAt followed by ordinary Common forward/right/up only.

    This does NOT enclose Tan, lens projection, primary/secondary ray
    direction, or candidate reach. It supplies no leaf-writer eligibility.
    """
    row,previous,weight,key=_camera_span(shots,keys,begin,end)
    eye=_camera_component(row,previous,weight,key,4,17,begin,end)
    target=_camera_component(row,previous,weight,key,7,19,begin,end)
    up=tuple(map(Interval.point,row[10:13]))  # Current up: the shader doesn't blend it.
    delta=tuple(enclosed_dot((NEGONE,),(a,),b).actual for a,b in zip(eye,target,strict=True))
    forward=_normalize_components(delta)
    right,right_error=_normalized_cross(forward.components,up)
    forward_right=_upper(forward.length.high*right_error)
    # Independent component intervals for the second cross may include
    # zero throughout, even though the same actual axes are nearly
    # orthogonal. Apply Lagrange's identity using their correlated norm/dot.
    length2=(forward.length.low*right.length.low)**2-forward_right**2
    normal_lower=Interval.point(max(0,length2)).sqrt().low
    vertical,up_error=_normalized_cross(right.components,forward.components,length_lower=normal_lower)
    forward_up=_upper(forward.length.high*up_error)
    return CameraBasis(eye,target,up,forward,right,vertical,forward_right,forward_up)


@dataclass(frozen=True)
class PreparedCameraIdentity:
    """Occurrence and exact ordinary Common producer/consumer handoff."""
    package_sha256: str
    prepare_dxil_sha256: str
    refit_dxil_sha256: str
    occurrence: int
    presentation_begin: int
    presentation_stop: int
    local_start: int
    timeline_parameter_id: int
    prepare_dispatch: int
    refit_dispatch: int
    primary_dispatch: int
    scene_resource_id: int
    prepared_resource_id: int
    prepared_table_index: int
    state_base: int
    camera_record_bytes: int

    def local_ticks(self,begin,end):
        if not self.presentation_begin<=begin<=end<self.presentation_stop:
            raise RayProofIncomplete("presentation span is outside the selected prepared-camera occurrence")
        return (self.local_start+begin-self.presentation_begin,
                self.local_start+end-self.presentation_begin)


def _prepared_camera_handoff(raw,occurrence,extent):
    # Reuse the shipped strict NWP reader, then select the precise pre-global
    # camera handoff. Its structural validation does not qualify shader code.
    from nwp_package import COMMON_PROFILE_ID, PackageValidationError, decode_package
    if type(raw) is not bytes or type(occurrence) is not int or occurrence<0:
        raise RayProofIncomplete("expected exact NWP bytes and a prepared-camera occurrence")
    try:
        package=decode_package(raw)
    except PackageValidationError as exc:
        raise RayProofIncomplete("invalid NWP prepared-camera handoff") from exc
    if (package.capability.profile_id!=COMMON_PROFILE_ID or package.capability.optional_profile_id
            or package.history or package.release_checkpoints):
        raise RayProofIncomplete("prepared-camera proof requires an ordinary stateless Common cue")
    frame=package.frame
    cuts=[i for i,o in enumerate(frame) if o.opcode=="frame.select_cue"]
    if occurrence>=len(cuts):
        raise RayProofIncomplete("unknown prepared-camera occurrence")
    start=cuts[occurrence]
    stop=cuts[occurrence+1] if occurrence+1<len(cuts) else len(frame)
    begin,end,local=(a.value for a in frame[start].operands)
    body=frame[start+1:stop]
    pre=[i for i,o in enumerate(body) if o.opcode=="frame.global_clock"]
    if len(pre)!=1:
        raise RayProofIncomplete("prepared-camera occurrence has no exact local clock boundary")
    body=body[:pre[0]]
    def values(op):return tuple((a.type,a.value) for a in op.operands)
    def is_op(index,opcode,*args):
        return index<len(body) and body[index].opcode==opcode and values(body[index])==args
    tables={p.name:p for p in package.parameters}
    resources={r.resource_id:r for r in package.resources}
    shaders={s.shader_id:s for s in package.shaders}
    def dimension(name,wanted):
        p=tables.get("nw05.present."+name)
        return p is not None and p.type=="uint" and p.value==wanted.to_bytes(4,"little")
    if not (dimension("width",extent[0]) and dimension("height",extent[1])):
        raise RayProofIncomplete("prepared-camera occurrence does not have the declared exact render extent")
    binding=body[4] if len(body)>4 else None
    if (binding is None or binding.opcode!="frame.set_descriptor_table"
            or values(binding)[:2]!=(("u32",2),("string","cbv_srv_uav"))
            or len(binding.operands)!=3 or binding.operands[2].type!="resource_ref"):
        raise RayProofIncomplete("missing exact selected scene resource")
    scene_id=binding.operands[2].value
    scene=tables.get(f"nw.buffer.init.{scene_id}")
    prepared=resources.get(7)
    if (scene is None or scene.type!="film_scene_v1" or prepared is None or
            (prepared.name,prepared.kind,prepared.usage,prepared.binding_slot,prepared.binding_space)!=
            ("film_prepared","buffer","uav",1,0) or prepared.size_bytes<64
            or not is_op(0,"frame.set_timeline",("u32",1),("u64",0))
            or not is_op(1,"frame.set_root_signature",("root_signature_ref",1))
            or not is_op(2,"frame.set_root_constants",("u32",0),("resource_ref",1),("u32",4))
            or not is_op(5,"frame.set_descriptor_table",("u32",3),("string","cbv_srv_uav"),("resource_ref",7))
            or any(not is_op(i,"frame.barrier",("u32",4),("resource_ref",7)) for i in (6,8,10))):
        raise RayProofIncomplete("unproved prepared-camera clock/resource handoff")
    def scheduled(index,entry):
        if index>=len(body) or body[index].opcode!="frame.dispatch":
            raise RayProofIncomplete("missing exact prepared-camera dispatch")
        args=body[index].operands
        s=shaders.get(args[3].value) if len(args)==4 and args[3].type=="shader_ref" else None
        if s is None or s.entry_point!=entry or s.target!="cs_6_0" or s.root_signature_id!=1:
            raise RayProofIncomplete("unsupported exact prepared-camera dispatch order")
        return s.blob
    prepare=scheduled(7,"FilmPrepare")
    refit=scheduled(9,"FilmRefit")
    primary=scheduled(11,"CSMain")
    def digest(b):return hashlib.sha256(b).hexdigest()
    # Ordinary FilmPrepare stores the 64-byte header at base zero and
    # ordinary CSMain uses base zero. The separate semantic qualification
    # must attest those facts for these actual DXIL bytes (including Refit).
    identity=PreparedCameraIdentity(digest(raw),digest(prepare),digest(refit),
        occurrence,begin,end,local,1,start+8,start+10,start+12,scene_id,7,3,0,64)
    return scene.value,primary,identity


@dataclass(frozen=True)
class PrimaryProjectionIdentity:
    """Exact packed authority and scheduled primary plus prepared input."""
    scene_sha256: str
    primary_dxil_sha256: str
    extent: tuple[int, int]
    ray_samples: int
    trace_limit: Fraction
    prepared: PreparedCameraIdentity


@dataclass(frozen=True)
class StockPrimaryProjectionSource:
    """Bind the ordinary split-op, one-center-sample proof inputs once.

    Decode immutable NWP bytes and bind one exact cue, rather than accepting
    unrelated scene and primary blobs as a prepared-camera producer proof.
    A separate qualification must establish the shader semantics for this
    exact identity. Neither class disassembles DXIL, certifies Tan, or grants
    newly swept bound writer/runtime eligibility.
    """
    package: bytes = field(repr=False, compare=False)
    occurrence: int
    extent: tuple[int, int]
    ray_samples: int
    trace_limit: Fraction
    identity: PrimaryProjectionIdentity = field(init=False)
    shots: bytes = field(init=False, repr=False, compare=False)
    keys: bytes = field(init=False, repr=False, compare=False)

    def __post_init__(self):
        # The largest exact (integer + 1/2) for binary32 is 2**23 - 1/2.
        # This is a proof premise, not a new engine extent restriction.
        if (type(self.extent) is not tuple or len(self.extent)!=2 or
                any(type(v) is not int or not 1<=v<=1<<23 for v in self.extent) or
                type(self.ray_samples) is not int or self.ray_samples!=1):
            raise RayProofIncomplete("unknown extent or unsupported stock primary sample contract")
        if type(self.trace_limit) not in (int,Fraction):
            raise RayProofIncomplete("expected exact finite TRACE_LIMIT evidence")
        limit=Fraction(self.trace_limit)
        if limit<NORMAL:
            raise RayProofIncomplete("expected positive normal TRACE_LIMIT")
        _ensure_finite(limit)
        if limit!=f32_rational(f32_bits(limit)):
            raise RayProofIncomplete("TRACE_LIMIT does not identify an exact packed float")
        data,primary,prepared=_prepared_camera_handoff(self.package,self.occurrence,self.extent)
        h=HEADER.unpack_from(data)
        key_start,key_end=h[11],h[12]
        shot_start,shot_count,shot_end=h[20:23]
        if (data[:4]!=b"NFS1" or h[1]!=1 or not shot_count or
                not HEADER.size<=key_start<=key_end<=shot_start<shot_end<=len(data) or
                key_end-key_start!=h[6]*KEY.size or shot_end-shot_start!=shot_count*SHOT.size):
            raise RayProofIncomplete("invalid packed NFS1 camera table shape")
        object.__setattr__(self,"trace_limit",limit)
        object.__setattr__(self,"shots",data[shot_start:shot_end])
        object.__setattr__(self,"keys",data[key_start:key_end])
        object.__setattr__(self,"identity",PrimaryProjectionIdentity(
            hashlib.sha256(data).hexdigest(),hashlib.sha256(primary).hexdigest(),
            self.extent,self.ray_samples,limit,prepared))


@dataclass(frozen=True)
class PreparedCameraQualification:
    """Independent semantic premise, not evidence from the NWP parser.

    For this exact occurrence and program pair, FilmPrepare must write the
    current cue-local packed camera/clip record at state base zero; FilmRefit
    must preserve it; CSMain must read the same record for the same tick
    before switching to global time. It must use the modeled split primary
    arithmetic and the identified extent, samples, and TRACE_LIMIT.
    Shape/byte admission alone is not permission to assert this premise.
    """
    source: PrimaryProjectionIdentity


@dataclass(frozen=True)
class PrimaryTangentBound:
    """Caller-supplied interval on the actual scheduled Tan result.

    Presentation ticks identify the occurrence before its local clock mapping.
    Authored FOV, nominal CPU tan(), or a bank-specific helper does not
    establish this assumption.
    """
    source: PrimaryProjectionIdentity
    presentation_ticks: tuple[int, int]
    actual: Interval


@dataclass(frozen=True)
class PrimaryProjectionEnclosure:
    """Conditional ordinary Common primary; no slab or native claim."""
    origin: tuple
    ray: BasisVector
    projection: Interval
    begin: Interval
    end: Interval
    clip_gap_lower: Fraction


def _raster_plane(low,high,extent):
    # The integer conversion and center addition are exact on this domain.
    pixel=Interval(Fraction(2*low+1,2),Fraction(2*high+1,2))
    uv=enclosed_division(pixel,Interval.point(extent)).actual
    return enclosed_dot((Interval.point(2),),(uv,),NEGONE).actual


def packed_primary_projection(source,tangent,begin,end,*,prepared=None,pixels=None):
    """Enclose split ordinary Common primary operations on a packed key span.

    Ticks are global presentation ticks; select/marshal the same local tick
    used by both shaders before the separate overlay global clock. The
    optional raster rectangle is inclusive (left, top, right, bottom).
    A positive F dot C, with correlated nearly orthogonal basis vectors,
    proves a positive normalization input without independent ray-component
    signs. This does not classify zero/subnormal axes for downstream slabs.
    """
    if (type(source) is not StockPrimaryProjectionSource or
            type(tangent) is not PrimaryTangentBound or
            type(tangent.source) is not PrimaryProjectionIdentity or tangent.source!=source.identity or
            type(begin) is not int or type(end) is not int or type(tangent.presentation_ticks) is not tuple or
            any(type(v) is not int for v in tangent.presentation_ticks) or tangent.presentation_ticks!=(begin,end) or
            type(tangent.actual) is not Interval):
        raise RayProofIncomplete("missing or mismatched exact-source tangent interval")
    if (type(prepared) is not PreparedCameraQualification or
            type(prepared.source) is not PrimaryProjectionIdentity or prepared.source!=source.identity):
        raise RayProofIncomplete("missing or mismatched independent prepared-camera qualification")
    begin,end=source.identity.prepared.local_ticks(begin,end)
    t=tangent.actual
    _ensure_finite(t.magnitude())
    width,height=source.extent
    if pixels is None:
        pixels=(0,0,width-1,height-1)
    if type(pixels) is not tuple or len(pixels)!=4 or any(type(v) is not int for v in pixels):
        raise RayProofIncomplete("unknown projection raster rectangle")
    x0,y0,x1,y1=pixels
    if not (0<=x0<=x1<width and 0<=y0<=y1<height):
        raise RayProofIncomplete("projection rectangle outside exact extent")
    row,_,_,_=_camera_span(source.shots,source.keys,begin,end)
    fov,aspect,near,far=row[13:17]
    if not (all(map(isfinite,(fov,aspect,near,far))) and
            0<fov<180 and aspect>0 and 0<near<far):
        raise RayProofIncomplete("invalid packed primary lens")
    basis=packed_primary_basis(source.shots,source.keys,begin,end)
    qx=_rounded_product(_rounded_product(_raster_plane(x0,x1,width),t),Interval.point(aspect))
    # The scheduled subtract-from-negative-zero also permits an FTZ
    # loss, separate from the preceding multiply on this lane.
    qy=_rounded_product(NEGONE,_rounded_product(_raster_plane(y0,y1,height),t))
    raw=tuple(enclosed_dot((qx,qy),(r,u),f) for f,r,u in zip(
        basis.forward.components,basis.right.components,basis.up.components,strict=True))
    f_lo,f_hi=basis.forward.length.low,basis.forward.length.high
    forward_dot=(f_lo**2-qx.magnitude()*basis.forward_right_dot-
                 qy.magnitude()*basis.forward_up_dot-f_hi*_l2_upper(v.error for v in raw))
    if forward_dot<=0:
        raise RayProofIncomplete("supplied Tan range cannot prove forward ray reach")
    ray=_normalize_components(tuple(v.actual for v in raw),
                              length_lower=Interval.point(forward_dot/f_hi).low)
    dot_error=enclosed_dot(ray.components,basis.forward.components).error
    p=Interval(ray.reciprocal.low*forward_dot-f_hi*ray.multiply_error-dot_error,
               ray.length.high*f_hi+dot_error)
    if p.low<NORMAL:
        raise RayProofIncomplete("stock primary projection is not proved positive normal")
    clip_begin=enclosed_division(Interval.point(near),p)
    clip_far=enclosed_division(Interval.point(far),p)
    # The two divides share one actual positive projection: a whole interval
    # for the high near at one pixel must not be compared to the low far at
    # another. The hard trace cap is independent and still bounds every ray.
    gap=Interval.point(min((Fraction(far)-Fraction(near))/p.high-
                           clip_begin.error-clip_far.error,
                           source.trace_limit-clip_begin.actual.high)).low
    if clip_begin.actual.low<0 or gap<=0:
        raise RayProofIncomplete("stock primary cannot prove a positive nonempty trace segment")
    stop=Interval(min(clip_far.actual.low,source.trace_limit),
                  min(clip_far.actual.high,source.trace_limit))
    return PrimaryProjectionEnclosure(basis.eye,ray,p,clip_begin.actual,stop,gap)


@lru_cache(maxsize=4096)
def _trig_at(x):
    nominal=_HALF_PI.low/2+_HALF_PI.high/2
    quadrant=(x/nominal+Fraction(1,2))//1
    z=Interval.point(x)-_HALF_PI*Interval.point(quadrant)
    if z.magnitude()>1:
        raise RayProofIncomplete("could not reduce packed shader phase to one radian")
    z2=_square(z)
    def taylor(odd):
        # Taylor through degree 16+odd; coefficients for the next power
        # vanish. The following absolute remainder is valid since all
        # derivatives of sin/cos have magnitude <= 1 on this reduced range.
        poly=ZERO
        for n in range(8,-1,-1):
            poly=poly*z2+Interval.point(Fraction((-1)**n, factorial(2*n+odd)))
        if odd:
            poly=poly*z
        rem=z.magnitude()**(18+odd)/factorial(18+odd)
        return Interval(poly.low-rem,poly.high+rem)
    ss,cc=taylor(1),taylor(0)
    return ((ss,cc),(cc,_neg(ss)),(_neg(ss),_neg(cc)),(_neg(cc),ss))[quadrant%4]


def _sincos(phase):
    if phase==ZERO:
        return ZERO,ONE  # DXIL exact for zero.
    if phase.magnitude()>100*_PI.low:
        raise RayProofIncomplete("packed phase is outside certified DXIL sincos range")
    if phase.high-phase.low>=2*_PI.low:
        y=Interval(-1-_TRIG_ERROR,1+_TRIG_ERROR)
        return y,y
    left,right=_trig_at(phase.low),_trig_at(phase.high)
    candidates=[[left[0],right[0]],[left[1],right[1]]]
    low=min(phase.low/_HALF_PI.low,phase.low/_HALF_PI.high)
    high=max(phase.high/_HALF_PI.low,phase.high/_HALF_PI.high)
    for k in range(low//1,high//1+2):
        at=_HALF_PI*Interval.point(k)
        if at.low<=phase.high and at.high>=phase.low:
            re,im=((0,1),(1,0),(0,-1),(-1,0))[k%4]
            candidates[0].append(Interval.point(re));candidates[1].append(Interval.point(im))
    return tuple(Interval(max(-1,min(v.low for v in arm))-_TRIG_ERROR,
                          min(1,max(v.high for v in arm))+_TRIG_ERROR) for arm in candidates)


def _rotate(axis,vector,s,c):
    if s==ZERO and c==ONE:
        return vector
    out=list(vector)
    j,k=(axis+1)%3,(axis+2)%3
    out[j]=_hdot((c,_neg(s)),(vector[j],vector[k]))
    out[k]=_hdot((s,c),(vector[j],vector[k]))
    return tuple(out)


def _signed_division(numerator,scale):
    if scale.low>0:
        return enclosed_division(numerator,scale).actual
    if scale.high<0:
        return _neg(enclosed_division(numerator,_neg(scale)).actual)
    raise RayProofIncomplete("packed scale span cannot prove one nonzero sign")


def _dynamic(position,rotation,scale):
    # localInverse: rotate basis Z, then Y, then X through negative radians,
    # scale each row, and evaluate -(x*p.x + y*p.y + z*p.z).
    rotations=tuple(_sincos(_neg(_rounded_product(v,_RAD))) for v in rotation)
    columns=[]
    for i in range(3):
        vec=tuple(ONE if i==j else ZERO for j in range(3))
        for axis in (2,1,0):
            vec=_rotate(axis,vec,*rotations[axis])
        columns.append(tuple(_signed_division(v,k) for v,k in zip(vec,scale,strict=True)))
    return tuple((*row,_neg(_hdot(row,position))) for row in zip(*columns,strict=True))


def _compose(left,right):
    # float4x4 mul(previous, kernel), with fixed packed bottom row 0,0,0,1.
    columns=tuple(zip(*right,strict=True))
    return tuple(tuple(_hdot(row[:3],col,row[3] if j==3 else ZERO)
                       for j,col in enumerate(columns)) for row in left)


@dataclass(frozen=True)
class FrameEnclosure:
    rows: tuple
    visits: int

    @property
    def linear(self):
        return tuple(row[:3] for row in self.rows)

    @property
    def bias(self):
        return tuple(row[3] for row in self.rows)


def _packed_frame_link(row):
    # frameAt selects transform tracks and the immediate parent for a
    # tracked row. Only a cached row reads the packed static inverse/jump.
    spans=tuple(zip(row[12:18:2],row[13:18:2],strict=True))
    return (spans,row[0]) if any(count for _,count in spans) else ((),row[18])


@dataclass(frozen=True)
class PackedFrameSweepPlan:
    """Inputs to swept_preimage, derived from one admitted packed chain.

    The domain is an already authorized *action* clock [0,last]. This plan
    does not establish a cue/clock conversion, affine/ray/slab containment,
    or writer eligibility. Partition reads are charged to the same scene
    ledger as later proof spans, but not counted as interval evaluations.
    """
    object_index: int
    last: int
    chain: tuple[int,...]
    key_ticks: tuple[int,...]
    key_records: int


def packed_frame_sweep_plan(objects,keys,index,last,work):
    """Derive mandatory cuts from the stock compressed frameAt chain only.

    Existing NFS1 admission, including all curve and matrix invariants,
    remains a separate prerequisite. Visit each referenced key *record*
    at most once for this plan, even when adjacent/overlapping ranges
    share storage. Distinct records with equal action ticks yield one cut.
    """
    if (type(objects) is not bytes or type(keys) is not bytes or
            len(objects)%OBJECT.size or len(keys)%KEY.size or
            type(last) is not int or not 0<=last<1<<32 or type(index) is not int or
            not 0<=index<len(objects)//OBJECT.size or type(work) is not SweepWork):
        raise ValueError("invalid admitted packed action sweep inputs")
    count,key_count=len(objects)//OBJECT.size,len(keys)//KEY.size
    start=index
    chain=[]
    seen=set()
    ranges=set()
    def charge(units):
        if work.remaining<units:
            raise SweepIncomplete(f"film object {start} at action ticks 0..{last}: incomplete packed partition (work exhausted)")
        work.remaining-=units
    while index!=NONE:
        if index in seen or not 0<=index<count:
            raise ValueError("invalid admitted packed frame chain")
        charge(1)
        seen.add(index)
        chain.append(index)
        spans,index=_packed_frame_link(OBJECT.unpack_from(objects,index*OBJECT.size))
        for first,count_ in spans:
            if count_:
                if first+count_>key_count:
                    raise ValueError("invalid admitted packed frame key range")
                ranges.add((first,first+count_))
    merged=[]
    for a,b in sorted(ranges):
        if merged and a<=merged[-1][1]:
            merged[-1]=(merged[-1][0],max(merged[-1][1],b))
        else:
            merged.append((a,b))
    ticks=set()
    reads=0
    for a,b in merged:
        charge(b-a)
        reads+=b-a
        for index in range(a,b):
            tick=KEY.unpack_from(keys,index*KEY.size)[0]
            # A later key can influence interpolation up to last but never
            # changes the selected track expression within this domain.
            if tick<=last:
                ticks.add(tick)
    return PackedFrameSweepPlan(start,last,tuple(chain),tuple(sorted(ticks)),reads)


def packed_frame(objects,keys,index,begin,end,*,_charge=None):
    """Evaluate one synchronized span [begin,end] of actual object/key bytes.

    Metadata and parent/curve closure must already have passed the existing
    decoder; this routine is not a new reader or substitute admission check.
    Crossing a track boundary is incomplete evidence: the caller must use
    synchronized record-sized partitioning rather than certify mixed spans.
    """
    if len(objects)%OBJECT.size or len(keys)%KEY.size or not 0<=begin<=end:
        raise ValueError("invalid admitted packed frame inputs")
    count=len(objects)//OBJECT.size
    if not 0<=index<count:
        raise ValueError("invalid admitted packed object index")
    def key(i):
        if _charge is not None:
            _charge("key lookup")
        return KEY.unpack_from(keys,i*KEY.size)
    result=None
    for visits in range(1,count+1):
        if _charge is not None:
            _charge("packed transform")
        row=OBJECT.unpack_from(objects,index*OBJECT.size)
        spans,parent=_packed_frame_link(row)
        if spans:
            triples=[]
            for j,(first,count_) in enumerate(spans):
                segment,stop=_track_segment(row[3+3*j:6+3*j],first,count_,begin,key)
                if end>stop:
                    raise RayProofIncomplete("packed track boundary inside candidate span")
                triples.append(_channel(segment,begin,end))
            local=_dynamic(*triples)
        else:
            local=tuple(tuple(map(Interval.point,row[19+4*i:23+4*i])) for i in range(3))
        result=local if result is None else _compose(result,local)
        if parent==NONE:
            return FrameEnclosure(result,visits)
        if not 0<=parent<count:
            raise ValueError("invalid admitted packed parent index")
        index=parent
    raise ValueError("cyclic admitted packed frame chain")


def positive_raw_length(frame,direction,*,ray_length_lower=0):
    """Enclose actual length(raw), using packed matrix and actual ray ranges.

    The optional nonzero ray lower bound must come from the ray producer.
    If component intervals alone cannot prove a positive length, a packed
    affine inverse-norm bound and that external witness supply a lower bound.
    A nonpositive/uncertified divisor requests subdivision, never fallback
    to a host-derived affine summary or a claim that the scene is invalid.
    """
    if len(direction)!=3 or ray_length_lower<0:
        raise ValueError("invalid packed direction range")
    raw=tuple(enclosed_dot(row,direction) for row in frame.linear)
    lower=Interval.point(sum(_cmin(v.actual)**2 for v in raw))
    upper=sum(v.actual.magnitude()**2 for v in raw)
    if ray_length_lower>0:
        columns=tuple(certify_preimage(frame.linear,(ZERO,)*3,
                           tuple(ONE if a==b else ZERO for a in range(3))) for b in range(3))
        if all(columns):
            inverse=max(sum(p.bounds[i].magnitude() for p in columns) for i in range(3))
            sqrt3=Interval.point(3).sqrt().high
            # ||r||₂ <= sqrt(3)||A^-1||∞||A*r||₂, then charge raw dot
            # errors before taking the norm of the resulting shader vector.
            error=Interval.point(sum(v.error**2 for v in raw)).sqrt().high
            l=max(0,Fraction(ray_length_lower)/(sqrt3*inverse)-error)
            lower=Interval.point(max(l*l,lower.low))
    # length's nonnegative products and 2 adds admit a relative bound for
    # each input ray, with absolute loss for subnormal products/intermediates.
    squared=Interval(max(0,(1-8*U)*lower.low-8*NORMAL),(1+8*U)*upper+8*NORMAL)
    _ensure_finite(squared.high)
    if squared.low<NORMAL:
        raise RayProofIncomplete("packed frame and reachable ray do not prove positive raw length")
    exact=squared.sqrt()
    # SQRT may have 1 ULP error. Charge the bound at each endpoint, not
    # the largest positive ray against the smallest positive direction.
    lo,hi=(1-U)*exact.low-NORMAL,(1+U)*exact.high+NORMAL
    _ensure_finite(hi)
    if lo<NORMAL:
        raise RayProofIncomplete("rounded raw length enclosure crosses zero")
    return Interval(lo,hi)


@dataclass(frozen=True)
class AffectedLeafSpan:
    """Conditional Common march support for ONE candidate, action span and ray family.

    Not a quantification over rays, a hit-selection result, a secondary-ray proof,
    a prepared/refit/DXR certificate, or a leaf the writer may serialize.
    """
    object_index: int
    field_index: int
    action_ticks: tuple
    local_hit: tuple
    reconstructed_position: tuple
    world_slab: tuple


def affected_leaf_span(objects,keys,fields,index,action_begin,action_end,
                       origin,direction,begin,ray_limit,work,*,ray_norm_lower=0):
    """Connect admitted candidate bytes to the R4-A affected-path consumer.

    The caller owns packed-input admission, the ray producer and its actual
    finite domain. The object can be any eligible candidate, not an old winner.
    A necessary premise that fails is reported at its consumer, never converted
    to a missing hit, an old box, or an authoring restriction.
    """
    from film_scene_table import FIELD
    from film_sweep_ray import roundoff_for_candidate
    from film_sweep_slab import certify_world_axis, local_slab_support, world_slab_margin
    if (type(index) is not int or type(objects) is not bytes or type(keys) is not bytes
            or type(fields) is not bytes or not fields or len(fields)%FIELD.size
            or len(objects)%OBJECT.size or len(keys)%KEY.size or not 0<=index<len(objects)//OBJECT.size
            or len(origin)!=3 or len(direction)!=3 or type(action_begin) is not int
            or type(action_end) is not int or not 0<=action_begin<=action_end<1<<32
            or type(work) is not SweepWork):
        raise ValueError("invalid admitted packed leaf span")
    where=f"object {index} at action ticks {action_begin}..{action_end}"
    def charge(stage):
        if work.remaining<1:
            raise SweepIncomplete(f"{where}: {stage}: shared work exhausted")
        work.remaining-=1
        if stage=="packed transform":
            work.chain_visits+=1
    def step(stage,op,*args,**kwargs):
        charge(stage)
        try:
            return op(*args,**kwargs)
        except RayProofIncomplete as error:
            raise RayProofIncomplete(f"{where}: {stage}: {error}") from error

    charge("selected OBJECT/FIELD")
    work.intervals+=1
    field_index=OBJECT.unpack_from(objects,index*OBJECT.size)[1]
    if field_index>=len(fields)//FIELD.size:
        raise ValueError("invalid admitted candidate field index")
    row=FIELD.unpack_from(fields,field_index*FIELD.size)
    support=tuple(Interval(lo,hi) for lo,hi in zip(row[:3],row[3:6],strict=True))
    frame=step("packed frame",packed_frame,objects,keys,index,action_begin,action_end,_charge=charge)
    # positive_raw_length tries three affine unit-column preimages on the
    # correlated-norm branch. Charge those even when later proof fails.
    if ray_norm_lower>0:
        for _ in range(3):
            charge("inverse-column attempt")
    scale=step("length(raw)",positive_raw_length,frame,direction,ray_length_lower=ray_norm_lower)
    e=step("rounded march",roundoff_for_candidate,frame.linear,frame.bias,origin,direction,
           scale,ray_limit,begin)
    hits=[]
    for axis,(field,linear,bias) in enumerate(zip(support,frame.linear,frame.bias,strict=True)):
        local=step(f"axis {axis} local origin",enclosed_dot,linear,origin,bias).actual
        raw=step(f"axis {axis} raw direction",enclosed_dot,linear,direction).actual
        norm=step(f"axis {axis} local direction",enclosed_division,raw,scale).actual
        # The stock march samples inside the three slab intervals at a common
        # parameter. Each bound here is necessary, never sufficient for a hit.
        hits.append(step(f"axis {axis} local slab",local_slab_support,field,local,norm,e.local_tick_limit))
    geometric=step("packed affine preimage",certify_preimage,frame.linear,frame.bias,
                   tuple(Interval(v.low-r,v.high+r) for v,r in zip(hits,e.local_sample_error,strict=True)))
    if geometric is None:
        raise RayProofIncomplete(f"{where}: no invertible packed affine enclosure for local sample support")
    def world_axis(i,bound,o,d):
        # The stock consumer stores the padded low downward and high upward.
        # Test that exact mathematical precondition before converting; a
        # finite input may have a conservative bound with no finite endpoint.
        # Do not translate ValueError (malformed inputs) into proof failure.
        charge(f"axis {i} world endpoint preflight")
        radius=world_slab_margin(o,d,ray_limit,e.begin_shortfall)
        if bound.low-radius < -MAXIMUM or bound.high+radius > MAXIMUM:
            raise RayProofIncomplete("outward world endpoint is not representable in finite binary32")
        return certify_world_axis(bound,o,d,ray_limit,e.begin_shortfall)
    outer=tuple(step(f"axis {i} world slab",world_axis,i,b,o,d)
                for i,(b,o,d) in enumerate(zip(geometric.bounds,origin,direction,strict=True)))
    return AffectedLeafSpan(index,field_index,(action_begin,action_end),tuple(hits),
                            tuple(v.actual for v in e.reconstructed_position),outer)
