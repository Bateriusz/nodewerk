"""Private, source-owned static WorldFrame CPU admission witness.

No caller selects this helper. It consumes fresh A2 tokens, not a purported
receipt or typed scene. No graph digest, package, native execution or physical
GPU result is inferred. The first route is a stationary zero-turn camera and
stock no-step unit-lattice box/grid static geometry, with conservative identical zero directional
attenuation support. All actual stock material and point-light rows survive.
"""
from dataclasses import dataclass
from fractions import Fraction
from functools import lru_cache
import math
from types import SimpleNamespace
from typing import NamedTuple

import nw03_compiler as compiler
import nw06_retained as retained
import nw06_retained_layout as abi
import nw06_retained_mesh as mesh
import nw06_retained_shaders as shaders
import nw06_static_retained as static
import nw06_world_frame_source as source_frame
import nwp_package as nwp
from nw06_multipart import image_recipe
from nw06_raster import integer, object_exact, strict_json, vector
from nwp_retained_v3 import resource_spec


class StaticWorldFrameError(source_frame.WorldFrameSourceError):
    """Unsupported static source, projection, resource or support proof."""


def _require(condition, message):
    if not condition:
        raise StaticWorldFrameError(message)


@dataclass(frozen=True, slots=True)
class StaticRequest:
    """The already-authored scalar fields; not a graph provenance claim."""
    duration_ticks: int
    extent: tuple[int, int]
    aspect: tuple[int, int]
    sampling: str
    output_view: str
    frame_step_numerator: int
    frame_step_denominator: int


class FrozenMap(NamedTuple):
    fields: tuple


class FrozenSequence(NamedTuple):
    items: tuple


def _freeze(value):
    if type(value) is dict:
        return FrozenMap(tuple((key, _freeze(v)) for key, v in sorted(value.items())))
    if type(value) in (list, tuple):
        return FrozenSequence(tuple(_freeze(item) for item in value))
    _require(type(value) in (str, int, float, bool, type(None)), "non-scalar typed field")
    return value


class PayloadView(NamedTuple):
    owner: str
    parameter: str
    value: FrozenMap


class Role(NamedTuple):
    shader: int
    root: int
    entry: str
    target: str
    family: str
    group: tuple
    hlsl_sha256: str


class Resource(NamedTuple):
    resource: int
    kind: str
    size_bytes: int


@dataclass(frozen=True, slots=True)
class StaticEvidence:
    source: source_frame.SourceReceipt
    request: StaticRequest
    projected: tuple[PayloadView, ...]
    vertex_bounds: tuple
    interpolated_bounds: tuple
    directional_axis: int
    directional_plane: int
    local_preclamp: tuple
    absolute_preclamp: tuple
    zero_voxel_indices: tuple
    roles: tuple[Role, ...]
    resources: tuple[Resource, ...]
    roots: int
    parameter_bytes: int
    initialization_count: int
    frame_count: int


def _stock_int(token):
    # All six closed stock payload readers bound their non-world integer
    # ids/ranges to <=u16 (65535), and scalar magnitudes to <=4096; every
    # larger integer literal is outside those already-existing constraints.
    # This avoids calling Python int() on a huge untrusted coefficient, even
    # if its interpreter-wide decimal digit guard has been disabled.
    digits = token[1:] if token.startswith("-") else token
    _require(len(digits) <= len(str(0xffff)), "non-world integer outside stock scalar domain")
    n = int(token)
    _require(abs(n) <= 0xffff, "non-world integer outside stock scalar domain")
    return n


def _project(receipt, original, budget):
    # A2 charged the source-token pass and immutable output. This second
    # typed-materialization pass also consumes the *caller's* work allowance.
    text = tuple(getattr(original, key) for key in original.__dataclass_fields__)
    budget.reserve_scan(sum(map(len, text)))
    budget.reserve_materialization(sum(source_frame._utf8_size(s) for s in text))
    patches = {}
    for p in (*receipt.camera_positions, *receipt.light_positions, receipt.assembly_translation):
        for i, axis in enumerate(p.axes):
            path = ("transform", 6+i) if p is receipt.assembly_translation else (*p.path, i)
            key = p.owner, p.parameter, path
            _require(key not in patches, "repeated coordinate projection")
            patches[key] = axis

    def thaw(owner, parameter, value, path=()):
        key = owner, parameter, path
        if key in patches:
            _require(type(value) is source_frame.NumberToken and value==patches[key].token,
                     "lost coordinate token provenance")
            return patches.pop(key).value
        if type(value) is source_frame.FrozenObject:
            return {k: thaw(owner, parameter, v, (*path, k)) for k, v in value.fields}
        if type(value) is source_frame.FrozenArray:
            return [thaw(owner, parameter, v, (*path, i)) for i, v in enumerate(value.items)]
        if type(value) is source_frame.NumberToken:
            # Use the stock strict parser's actual int/float hooks only on
            # untouched non-world scalars. No world decimal reaches float().
            return strict_json(value.text, parameter, parse_int=_stock_int)
        return value

    result = {(p.owner, p.parameter): thaw(p.owner, p.parameter, p.tree) for p in receipt.payloads}
    _require(not patches, "unused coordinate projection")
    return result


# Exact rational intervals for the emitted FP32 operations. One operation's
# widened envelope is deliberately no narrower than eight relative ULPs
# plus FTZ allowance (conservative for the documented basic operation/divide
# bounds). Not a new authored tolerance/cap. Device interpolation/conformance
# is a separate qualification gate. Fractions contain only already-bounded
# binary32 geometry and i64/u32/2^24 coordinate values, not authored integers.
_MIN_NORMAL = Fraction(1, 1 << 126)
_MAX_FLOAT = Fraction((1 << 24)-1) * (1 << 104)
_REL = Fraction(1, 1 << 20)


class Interval(NamedTuple):
    lo: Fraction
    hi: Fraction


class IntervalWitness(NamedTuple):
    """Primitive integer pairs; Fraction's internal slots are mutable."""
    lower: tuple[int,int]
    upper: tuple[int,int]

    @property
    def lo(self):
        return Fraction(*self.lower)

    @property
    def hi(self):
        return Fraction(*self.upper)


def _snapshot_interval(value):
    return IntervalWitness((value.lo.numerator,value.lo.denominator),
                           (value.hi.numerator,value.hi.denominator))


def _ival(a, b=None):
    a = Fraction(a)
    return Interval(a, a if b is None else Fraction(b))


def _err(magnitude):
    return magnitude*_REL + _MIN_NORMAL


def _out(lo, hi):
    mag = max(abs(lo), abs(hi))
    error = _err(mag)
    _require(lo <= hi and mag+error <= _MAX_FLOAT, "unbounded binary32 intermediate")
    return Interval(lo-error, hi+error)


def _add(a, b):
    return _out(a.lo+b.lo, a.hi+b.hi)


def _sub(a, b):
    return _out(a.lo-b.hi, a.hi-b.lo)


def _mul(a, b):
    terms = [x*y for x in a for y in b]
    return _out(min(terms), max(terms))


def _div(a, b):
    _require(b.lo > 0, "nonpositive perspective/support divisor")
    terms = [x/y for x in a for y in b]
    return _out(min(terms), max(terms))


def _union(values):
    return Interval(min(v.lo for v in values), max(v.hi for v in values))


def _zoom_interval(z):
    # Saturated t represents a finite float in [0,1]. For the shared stock
    # Hermite implementation with all key values identical, tangent terms
    # are exactly zero in FP32, h0+h1=1 in exact algebra. Bound each calculation
    # along its emitted order against the same t, including arithmetic drift.
    # Exact products 2*t*t*t and 3*t*t have magnitudes <=2 and <=3.
    a = Fraction(0)
    for _ in range(3):
        a += _err(2+a)
    b = Fraction(0)
    for _ in range(2):
        b += _err(3+b)
    # h0=(a-b)+1, h1=(b-a), each exact magnitude <=1.
    error_sum = a+b+_err(3+a+b)
    h0 = error_sum+_err(1+error_sum)
    h1 = error_sum
    zoom = Fraction(z)
    e0 = h0*zoom+_err(zoom*(1+h0))
    e1 = h1*zoom+_err(zoom*(1+h1))
    e = e0+e1+_err(zoom+e0+e1)
    _require(zoom-e > 0, "unproved positive fixed zoom")
    return Interval(zoom-e, zoom+e)


def _camera_matrix():
    # The source requires packed zero turns and exact local zero positions.
    # sin/cos at zero: enclose the documented approximate transcendental
    # outputs, then execute the stock Euler matrix formula outward.
    s = _out(Fraction(0)-_REL, _REL)
    c = _out(1-_REL, 1+_REL)
    zero = _ival(0)
    negs = _sub(zero, s)
    return ((_mul(c,c), _mul(c,s), negs),
            (_add(_mul(negs,c), _mul(_mul(s,s),c)),
             _add(_mul(c,c), _mul(_mul(s,s),s)), _mul(s,c)),
            (_add(_mul(s,s), _mul(_mul(c,s),c)),
             _add(_mul(negs,c), _mul(_mul(c,s),s)), _mul(c,c)))


def _srt_bounds(point, transform):
    # The *emitted* stock StaticTransform has precisely this order:
    # q=p*scale; r=q.x*rotation[0]+q.y*rotation[1];
    # r+=q.z*rotation[2]; r+=translation. The shader generator emits SRT
    # constants as asfloat(u32) of the actual packed binary32 coefficients,
    # including rotation()'s CPU-precomputed matrix; no decimal reparse or
    # GPU trigonometry occurs in either of these two geometry transforms.
    # This is an outward enclosure, not a second nominal mesh generator.
    matrix=shaders.rotation(transform[3:6])
    q=tuple(_mul(p,_ival(s)) for p,s in zip(point,transform[:3],strict=True))
    result=[]
    for k in range(3):
        t=tuple(_mul(q[j],_ival(matrix[j][k])) for j in range(3))
        result.append(_add(_add(_add(t[0],t[1]),t[2]),_ival(transform[6+k])))
    return tuple(result)


def _primitive_bounds(primitive, topology, assembly_transform):
    # Use the stock shader's actual integer topology records. Only the
    # separately reviewed unit-lattice box/grid class is admitted here, not
    # a new limit on the general engine. Nonunit division, cylinders and
    # placement steps require a separately qualified extension.
    keys,count=topology
    _require(primitive["kind"] in ("box","grid") and primitive["tessellation"]==(1,1,1)
             and count==4 and len(keys)==count, "unsupported unit-lattice geometry certificate")
    points=[]
    for key in keys:
        _require(len(key)==4 and all(type(k) is int and k in (0,1) for k in key[:3]),
                 "unexpected emitted unit-lattice corner")
        # Integer-to-f32 conversion of 0/1 is exact. Still enclose actual
        # HLSL division by 1, subtraction and flag offset, rather than assume
        # that a mathematically exact quotient is the only permitted result.
        def half_axis(k):
            return _sub(_div(_ival(k),_ival(1)),_ival(Fraction(1,2)))
        if primitive["kind"]=="box":
            _require(0<=key[3]<6, "unexpected box face index")
            q=[half_axis(k) for k in key[:3]]
            if primitive["flags"]&4:
                q[1]=_add(q[1],_ival(Fraction(1,2)))
        else:
            _require(key[1]==0 and key[3] in (0,1), "unexpected grid face index")
            q=(half_axis(key[0]),_ival(0),half_axis(key[2]))
        points.append(_srt_bounds(_srt_bounds(q,primitive["srt"]),assembly_transform))
    return tuple(points)


def _triangle_nonzero(points):
    # Stock shader normal cross and explicit precise norm2. If rounding /
    # cancellation makes any triangle's actual normal unproved, decline;
    # neither nominal CPU RNE checks nor a single sample are sufficient.
    a=tuple(_sub(v,u) for v,u in zip(points[1],points[0],strict=True))
    b=tuple(_sub(v,u) for v,u in zip(points[2],points[0],strict=True))
    cross=tuple(_sub(_mul(a[j],b[k]),_mul(a[k],b[j])) for j,k in ((1,2),(2,0),(0,1)))
    square=[]
    for v in cross:
        lo=0 if v.lo<=0<=v.hi else min(v.lo*v.lo,v.hi*v.hi)
        square.append(_out(lo,max(v.lo*v.lo,v.hi*v.hi)))
    norm2=_add(_add(square[0],square[1]),square[2])
    _require(norm2.lo>Fraction(static._rounded(1e-20)),
             "unproved emitted triangle normal after geometry rounding/cancellation")


def _view(p, rotation):
    # stock precise mul(world-eye, transpose(Euler(turns))); eye=zero.
    p=tuple(_sub(x,_ival(0)) for x in p)
    return tuple(_add(_add(_mul(p[0], row[0]), _mul(p[1], row[1])), _mul(p[2], row[2]))
                 for row in rotation)


def _perspective_bounds(points, weights):
    # For covered pixels, shared snapped vertex positions => convex
    # perspective numerator and positive denominator. Conservative widening
    # around extreme per-vertex values covers finite interpolation and
    # final division; no claim about hidden rasterizer instructions.
    def convex(intervals):
        v = _union(intervals)
        mag = max(abs(v.lo), abs(v.hi))
        # Three finite terms, two adds, representation/normalization and
        # interpolation output: outward allowance, not a coordinate cap.
        e = 8*_err(mag)
        return Interval(v.lo-e, v.hi+e)
    d = convex([_div(_ival(1), w) for w in weights])
    return tuple(_div(convex([_div(p[k], w) for p, w in zip(points, weights, strict=True)]), d)
                 for k in range(3))


def _geometry(scene, active):
    # Reuse stock binary32 topology validation, *including* normals and UV.
    # We separately need the actual emitted vertices, not a radius. The
    # narrow no-step route takes stock lattice identity and checks the actual
    # emitted primitive and both SRT operation intervals independently.
    # No reconstruction of arbitrary placement transformations.
    static._checked_geometry(scene.assembly, active)
    recipe = scene.assembly
    prototypes = {p["id"]: p for p in recipe["prototypes"]}
    topologies = {i: shaders._topology(p) for i, p in prototypes.items()}
    camera = scene.camera
    rotation = _camera_matrix()
    zoom = _zoom_interval(camera["keys"][0]["zoom"])
    aspect = _ival(static._rounded(scene.aspect[0]/scene.aspect[1]))
    near, far = camera["near"], camera["far"]
    _require(near < far, "reversed camera clip planes")
    a = _ival(static._rounded(far/(far-near)))
    b = _ival(static._rounded(near*far/(far-near)))
    # Aggregate only checked covered-triangle domains, no memory copy of an
    # entire alternate vertex buffer.
    vertex_bounds = None
    interpolated = None
    for _, instance, face in active:
        # Preserve the stock read's separate CPU reference position, UV and
        # degenerate triangle checks; binary32 checks above remain the owner.
        ref = [mesh.srt(p, recipe["transform"]) for p in face.positions]
        _require(all(math.isfinite(x) and abs(x) <= 128 for p in ref for x in p),
                 "stock finite local position bound")
        _require(all(math.isfinite(x) and abs(x) <= 4096 for uv in face.uv for x in uv),
                 "stock finite UV bound")
        _require(all(any(mesh.cross(mesh.sub(ref[j-1], ref[0]), mesh.sub(ref[j], ref[0])))
                     for j in range(2,len(ref))), "stock degenerate triangle")
        placement = recipe["placements"][instance]
        ident = placement["prototype"]
        topo=topologies[ident][face.source_face]
        nominal, _, _ = static._primitive32(prototypes[ident],topo)
        nominal=tuple(static._srt32(p,recipe["transform"]) for p in nominal)
        points=_primitive_bounds(prototypes[ident],topo,recipe["transform"])
        _require(len(points)==len(nominal)==len(face.positions) and
                 all(v.lo<=Fraction(x)<=v.hi for p,q in zip(points,nominal,strict=True)
                     for v,x in zip(p,q,strict=True)), "stock reference outside emitted vertex enclosure")
        _require(all(-128<=v.lo<=v.hi<=128 for p in points for v in p),
                 "unproved emitted finite local position bound")
        views = tuple(_view(p, rotation) for p in points)
        for v in views:
            x, y, w = v
            _require(w.lo > Fraction(near) and w.hi < Fraction(far),
                     "positive-w interior near/far proof unavailable")
            sx = _mul(x, zoom)
            sy = _mul(_mul(y, zoom), aspect)
            sz = _sub(_mul(w, a), b)
            _require(-w.lo < sx.lo <= sx.hi < w.lo and -w.lo < sy.lo <= sy.hi < w.lo
                     and 0 < sz.lo <= sz.hi < w.lo, "unproved interior clip support")
        for j in range(2, len(points)):
            tri = (0,j-1,j)
            p = tuple(points[i] for i in tri)
            w = tuple(views[i][2] for i in tri)
            _triangle_nonzero(p)
            v = tuple(_union([row[k] for row in p]) for k in range(3))
            q = _perspective_bounds(p, w)
            vertex_bounds = v if vertex_bounds is None else tuple(_union((a,b)) for a,b in zip(vertex_bounds,v))
            interpolated = q if interpolated is None else tuple(_union((a,b)) for a,b in zip(interpolated,q))
    _require(vertex_bounds is not None, "no actual triangles to prove")
    return vertex_bounds, interpolated


def _coordinate(coord):
    return Fraction((coord.cell << 32) + coord.remainder, 1 << 24)


def _preclamp(p, c, r):
    # Exactly stock q=.5+(model-c4)/(2*range), p=q*32-.5.
    return _sub(_mul(_add(_ival(Fraction(1,2)), _div(_sub(p,_ival(c)),_mul(_ival(2),_ival(r)))),
                     _ival(32)), _ival(Fraction(1,2)))


def volume_voxel(index):
    """Exact stock Wz3 byte generation CPU witness, using real 32^3 indices."""
    _require(type(index) is tuple and len(index)==3 and
             all(type(i) is int and 0<=i<=31 for i in index), "invalid attenuation voxel")
    rnd=static._rounded
    p=tuple(rnd(rnd(i-16)*rnd(2/30)) for i in index)
    dot=rnd(rnd(rnd(p[0]*p[0])+rnd(p[1]*p[1]))+rnd(p[2]*p[2]))
    return round(rnd(max(rnd(1-dot),0)*255))


@lru_cache(maxsize=6)
def _zero_plane(axis, side):
    # The stock volume is input independent. Cache only this immutable
    # mathematical plane proof, never a scene/coordinate/source receipt.
    indices = []
    step = _ival(static._rounded(2/30))
    for z in range(32):
        for y in range(32):
            for x in range(32):
                idx = x,y,z
                if idx[axis]!=side:
                    continue
                q = [_mul(_sub(_ival(i),_ival(16)), step) for i in idx]
                dots = [_mul(p,p) for p in q]
                d = _add(_add(dots[0],dots[1]),dots[2])
                v = _sub(_ival(1),d)
                r = _mul(_ival(max(0,v.lo),max(0,v.hi)),_ival(255))
                _require(r.hi < Fraction(1,2) and volume_voxel(idx)==0,
                         "boundary plane attenuation is not provably zero")
                indices.append(x+32*y+1024*z)
    _require(len(indices)==32*32, "incomplete attenuation plane")
    return tuple(indices)


def _support(intervals, origin, directional):
    direction = shaders.rotation(directional["rotation_turns"])[2]
    samples=[]
    for p,c,o in zip(intervals,direction,origin,strict=True):
        local = _preclamp(p,c,directional["range"])
        coord = _coordinate(o)
        absolute = _preclamp(Interval(p.lo+coord,p.hi+coord),c,directional["range"])
        samples.append((local,absolute))
    # Every axis must be finite even if a single clamped plane suffices.
    for axis,(local,absolute) in enumerate(samples):
        for side in (0,31):
            saturated = (local.hi < 0 and absolute.hi < 0 if side==0 else
                         local.lo > 31 and absolute.lo > 31)
            if saturated:
                return axis,side,local,absolute,_zero_plane(axis,side)
    raise StaticWorldFrameError("absolute and local directional attenuation support not proved identical zero")


def derive_static_evidence(source, source_budget, coordinate_budget, request):
    """Admit and inspect one fresh source. Return immutable *CPU evidence*.

    No externally supplied receipt, scene, cache, projected typed dict,
    graph identity or role demand is accepted. Actual local scene and stock
    role projection live only in this call. No package or ordinary admission.
    """
    _require(type(source) is source_frame.SourceTokens and type(request) is StaticRequest,
             "expected fresh source tokens and immutable scalar request")
    _require(type(request.extent) is tuple and type(request.aspect) is tuple,
             "expected immutable extent and aspect")
    w,h=vector(request.extent,2,2,8192,"extent",True)
    duration=integer(request.duration_ticks,1,0xfffffffe,"duration")
    aspect=vector(request.aspect,2,1,65535,"aspect",True)
    _require(math.gcd(*aspect)==1 and type(request.sampling) is str and
             request.sampling=="uv0_wrap_aniso4_v1" and type(request.output_view) is str and
             request.output_view=="receiver", "unsupported static authored scalar contract")
    step_n=integer(request.frame_step_numerator,*compiler.NW06_SETTING_BOUNDS["nw06_frame_step_numerator"],"frame step numerator")
    step_d=integer(request.frame_step_denominator,*compiler.NW06_SETTING_BOUNDS["nw06_frame_step_denominator"],"frame step denominator")
    _require(0<16*w*h<=nwp.MAX_BUFFER_BYTES, "stock direct output buffer limit")
    # Defensive copies contain exact immutable scalar/text fields only.
    source=source_frame.SourceTokens(*(getattr(source,k) for k in source.__dataclass_fields__))
    request=StaticRequest(duration,(w,h),aspect,request.sampling,request.output_view,step_n,step_d)
    try:
        receipt = source_frame.admit_source_tokens(source,source_budget,coordinate_budget)
        values = _project(receipt,source,source_budget)
        projected = tuple(PayloadView(p.owner,p.parameter,_freeze(values[(p.owner,p.parameter)])) for p in receipt.payloads)
        render = source.render_owner
        asm=retained.assembly(values[(source.mesh_owner,"recipe")],version=2)
        _require(not any(p["steps"] for p in asm["placements"]), "unsupported placement steps in static proof")
        _require(all(p["kind"] in ("box","grid") and p["tessellation"]==(1,1,1)
                     for p in asm["prototypes"]), "unsupported unit-lattice geometry certificate")
        cam=retained.camera(values[(render,"camera")])
        _require(all(tuple(a.absolute for a in p.axes)==receipt.origin for p in receipt.camera_positions)
                 and all(k["position"]==(0.,0.,0.) and k["rotation_turns"]==(0.,0.,0.)
                         and k["zoom"]==cam["keys"][0]["zoom"] for k in cam["keys"]),
                 "unsupported nonstationary or nonzero-turn camera")
        lights=retained.lights(values[(render,"lights")],version=3)
        im=image_recipe(values[(source.texture_owner,"recipe")],"2.0.0")
        grade=values[(render,"grade")]
        object_exact(grade,("c0","c1","gain"),"grade")
        grade=dict(c0=retained._rgb(grade["c0"],"grade"),c1=retained._rgb(grade["c1"],"grade"),
                   gain=retained.f32(grade["gain"],0,4,"grade"))
        mat,ambient=retained.receiver_materials(values[(render,"receiver_materials")],1)[0]
        pairs={(p["material"],p["source_pass"]) for p in asm["placements"]}
        _require(len(pairs)==1 and next(iter(pairs))[0]==mat,"stock single material/source pass")
        active=mesh.assembly_faces(asm,triangle_limit=abi.MAX_V2_PRODUCER_TRIANGLES)
        ranges,triangles=mesh.assembly_ranges(asm,(mat,),active)
        _require(len(ranges)==1 and 1<=len(triangles)<=abi.MAX_V2_PRODUCER_TRIANGLES,"stock active triangle range")
        scene=static.StaticScene(node_id=render,source_nodes=tuple(sorted(receipt.owners)),width=w,height=h,
                                 duration=duration,aspect=aspect,assembly=asm,image=im,camera=cam,lights=lights,
                                 grade=grade,ranges=ranges,triangles=triangles,
                                 receivers=(SimpleNamespace(material=mat,ambient=ambient),))
        _require(min(scene.viewport[2:])>=1,"empty stock static viewport")
        # Existing stock reader's resource roster establishes real direct
        # buffer sizes before HLSL roles. No enlarged buffer allowance.
        spec=resource_spec(3*len(triangles),im["width"],im["height"],len(im["branches"]),(w,h))
        _require(all(0<s<=nwp.MAX_BUFFER_BYTES for _,_,s in spec.values()), "stock static resource extent/buffer limit")
        bounds, interpolated = _geometry(scene,active)
        axis,side,lp,ap,indices = _support(interpolated,receipt.origin,lights["rows"][0])

        # This is only the existing stock leaf projection over the local
        # typed scene, after all ownership/admission/support checks.
        fields={"nw06_frame_step_numerator":str(step_n),"nw06_frame_step_denominator":str(step_d)}
        leaf=static.lower_program(SimpleNamespace(settings=fields),scene,(w,h))
        actual={r.resource_id:r for r in leaf.resources}
        _require(len(actual)==len(leaf.resources) and set(actual)==set(spec)|{1,2} and
                 all(actual[i].size_bytes==s and actual[i].pass_family==f and
                     actual[i].binding_slot==slot for i,(f,slot,s) in spec.items()) and
                 actual[2].size_bytes==16*w*h and actual[1].size_bytes==compiler.PARAMETER_BUFFER_BYTES,
                 "stock local resource roster differs from preflight")
        roles=tuple(Role(r.shader_id,r.root_signature_id,r.generated.entry_point,r.generated.target,
                         r.generated.family,tuple(r.generated.thread_group),r.generated.hlsl_sha256) for r in leaf.shaders)
        return StaticEvidence(receipt,request,projected,tuple(map(_snapshot_interval,bounds)),
                              tuple(map(_snapshot_interval,interpolated)),axis,side,
                              _snapshot_interval(lp),_snapshot_interval(ap),indices,
                              roles,tuple(Resource(r.resource_id,r.kind,r.size_bytes) for r in leaf.resources),
                              len(leaf.roots),sum(len(p.value) for p in leaf.parameters),
                              len(leaf.initialization),len(leaf.frame_body))
    except (MemoryError, RecursionError, OverflowError) as exc:
        raise StaticWorldFrameError("static source materialization or arithmetic failed") from exc
