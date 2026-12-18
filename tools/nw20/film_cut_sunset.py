"""Source-side Sunset event 101 witness for the portable cut certificate.

Authority: fr_public@8c8f82c2ae01133370e649bbc05916e7aceecadd Debris blob
c325456c7fd64acc471aae210107ad9aaa168f01; genminmesh.cpp
6d7e080707df43af4e99d18f976b6fe262a55646. Geometry input follows the
#317 offline emitter fbf313dcc1bf9abda9caaee0ed4d4698fa85893d, not its PR
checkout. This is not any of that project's runtime or a graph compiler.
"""
from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction as Q
import hashlib
import math
import struct

from nw20 import film_cut_certificate as cert
import film_camera_envelope as env
import film_camera_layered as lay
import film_quad_radial_math as num
import film_quad_runtime as rt
from nw06_retained_geometry_wire import Random
from nw13_scene import CameraState

ROWS = [[0,13.537516593933105,2.14349365234375,-45.6143684387207,0.019999997690320015,0.11999998986721039,0,1],[0.10000000894069672,13.537516593933105,2.14349365234375,-45.6143684387207,0.019999997690320015,0.10999999195337296,0,1],[0.15000000596046448,13.537516593933105,2.14349365234375,-45.6143684387207,-0.14000000059604645,0.029999999329447746,0,1],[0.25,13.537516593933105,2.14349365234375,-45.6143684387207,-0.14999999105930328,0,0,1],[0.375,13.537516593933105,2.14349365234375,-45.6143684387207,-0.15062499046325684,0,0,1],[0.5,13.537516593933105,2.14349365234375,-45.6143684387207,-0.11999998986721039,0,0,1],[0.800000011920929,13.537516593933105,2.14349365234375,-45.6143684387207,-0.030437497422099113,0.009999999776482582,0,1],[1,13.537516593933105,2.14349365234375,-45.6143684387207,0.019999997690320015,0.4000000059604645,0,1]]
LAYERS = [[35,[0.012000001035630703,0.012000001035630703,0],[22.625,22.625,3.75]],[1,[0.07600000500679016,0.0820000022649765,0.07900000363588333],[320,311,323]]]
HEADER = struct.Struct("<8s8I")
KEY = struct.Struct("<8f")
LAYER = struct.Struct("<I6f")
SIZE = HEADER.size+8*KEY.size+2*LAYER.size
HASH = "004659234c136e4e0fcf1c0f9920e3f7a54528f8c57cb1b4290141bbfd860d29"
MESH_HASH = "de9ce06287fbd3294a4d7acccecaa7897526cc6beee021121222f038c2249a3f"
S = 2**-5
RANDOM = Random(1).seed
REF = (0.,1.,1.,0.,0.,136.,24.,8.,0.,.125,.375,1.,1.,1.,12.,12.,12.,0.,-32.)


def canonical_capsule() -> bytes:
    return (HEADER.pack(b"NWCUT001",len(ROWS),len(LAYERS),*cert.CROP,*cert.EVENT,cert.SOURCE_ORIGIN,64)
            + b"".join(KEY.pack(row[0],-row[1]*S,row[2]*S,row[3]*S,*row[4:]) for row in ROWS)
            + b"".join(LAYER.pack(m,*a,*f) for m,a,f in LAYERS))


def parse(raw: bytes):
    if (type(raw) is not bytes or len(raw) != SIZE
            or HEADER.unpack_from(raw) != (b"NWCUT001",8,2,*cert.CROP,*cert.EVENT,cert.SOURCE_ORIGIN,64)
            or hashlib.sha256(raw).hexdigest() != HASH):
        raise ValueError("unrecognized canonical Sunset capsule")
    end = HEADER.size+8*KEY.size
    keys = tuple(KEY.iter_unpack(raw[HEADER.size:end]))
    layers = tuple(lay.ZoomLayer(m,tuple(row[:3]),tuple(row[3:]))
                   for m,*row in LAYER.iter_unpack(raw[end:]))
    if (len(keys) != 8 or tuple(row.mode for row in layers) != (35,1)
            or any(not math.isfinite(x) or (x==0 and math.copysign(1,x)<0)
                   for row in keys for x in row)):
        raise ValueError("noncanonical camera words")
    return keys,layers


def up(x):
    return math.nextafter(float(x),math.inf)


def down(x):
    return math.nextafter(float(x),-math.inf)


def restricted(keys, segments):
    """Enclose both packed Hermite cells over the continuous closed crop."""
    lims = (Q(31,128),Q(33,128))
    channels = [list() for _ in range(7)]
    count = 0
    for i,packed in enumerate(segments):
        left,right = map(Q,(keys[i][0],keys[i+1][0]))
        lo,hi = max(left,lims[0]),min(right,lims[1])
        if lo > hi:
            continue
        count += 1
        if count > 2:
            raise ValueError("too many relative camera cells")
        h = right-left
        u,w = (lo-left)/h,(hi-left)/h
        wp,wq = map(Q,packed.denominators)
        weights = env._weights(packed,h,wp,wq)
        for j,out in enumerate(channels):
            a,b,c,d = map(Q,(packed.left[j],packed.right[j],packed.outgoing[j],packed.incoming[j]))
            p,q = c*h/wp,d*h/wq
            B,C,D = p,3*(b-a)-2*p-q,2*(a-b)+p+q
            value = lambda t: a+t*(B+t*(C+t*D))
            slope = lambda t: B+t*(2*C+3*t*D)
            hull = (value(u),value(u)+(w-u)*slope(u)/3,
                    value(w)-(w-u)*slope(w)/3,value(w))
            e,f,g,k = (env._mul(v,(abs(x),Q(0))) for v,x in zip(weights,(a,b,c,d),strict=True))
            margin = env._add(env._add(env._add(e,f),g),k)[1]
            out.append((min(hull)-margin,max(hull)+margin))
    if count != 2:
        raise ValueError("crop no longer crosses its two source cells")
    return tuple((down(min(a for a,_ in row)),up(max(b for _,b in row))) for row in channels)


@dataclass(frozen=True)
class Optic:
    basis: lay.ZoomOptics
    base: CameraState
    eye: tuple
    cone: tuple
    far: float


def camera(raw: bytes) -> Optic:
    keys,layers = parse(raw)
    segments = lay.segments(keys)
    base = CameraState((0,0,0),(0,0,1),(0,1,0),(0,0,1),
                       math.degrees(2*math.atan(.5)),2**-8,128.,2.,'source',0.,False)
    packed = env.certify(keys,segments,layers,base,256.)
    rows = restricted(keys,segments)
    # Exact reference X turn -0.15. All numeric reserves consume margin; a
    # failed inequality means HOLD, never downsizing the aperture.
    dev = sum(max(abs(a-c),abs(b-c)) for (a,b),c in zip(rows[3:6],(-.15,0.,0.),strict=True))
    perlin = sum(map(abs,layers[0].amplitude))*1.001+3*32*2**-24
    sine = sum(x*x for x in layers[1].amplitude)*(33/128)**2*1.001+3*32*2**-24
    theta = dev*math.tau+perlin+sine+.0001
    norm = 2**-16
    row_error = .0186
    if float(env._conditioning())+sum(map(sum,packed.layer_spread)) >= row_error:
        raise ValueError("packed row error reserve exhausted")
    def chord(d):
        return math.sqrt(2*d*d/(1+math.sqrt(1-d*d)))
    df = chord(row_error)+norm
    dr = chord(2*row_error+row_error**2+.0001)+norm
    du = chord(df+dr+df*dr+.0001)+norm
    x = (1+2**-22)/(rows[6][0]*(1-2**-24))*(1+2**-20)
    y = x/2
    displacement = theta*math.hypot(1,x,y)+df+x*dr+y*du+.002
    pad = .142
    if not displacement < pad:
        raise ValueError("whole-cut aperture displacement exceeds reserve")
    a,b = math.sin(.3*math.pi),math.cos(.3*math.pi)
    # Deliberately round margins well out of the host trig uncertainty.
    ymin = down(a-y*b-pad-2**-40)
    zmin = down(b-y*a-pad-2**-40)
    plane = up(b-2.8*a+y*(a+2.8*b)+pad*math.hypot(1,2.8)+2**-40)
    far = up(base.far*(1+2**-22)/packed.projection[0])
    if not (ymin >= .373120 and zmin >= .0412707 and plane <= -.0278399 and far < 192.11):
        raise ValueError("whole-cut aperture or finite reach unresolved")
    return Optic(lay.ZoomOptics((2,1),0,1,2**22,segments,layers,packed),base,rows[:3],
                 (ymin,zmin,plane,packed.projection[0]),far)


LONGITUDES = 64
STRIDE = LONGITUDES + 1
GRID = STRIDE ** 2


def sphere_positions():
    """Primitive XYZ. UV1 wraps longitude only, UV0 drives latitude."""
    positions = []
    step = cert.f32(LONGITUDES / STRIDE)
    offset = cert.f32(0.5 / STRIDE)
    for row in range(STRIDE):
        v = 1 - row / LONGITUDES
        fy = cert.f32(cert.f32(offset + cert.f32(v * step)) * cert.f32(math.pi))
        radius = -0.5 * math.sin(fy)
        y = cert.f32(0.5 * math.cos(fy))
        for col in range(STRIDE):
            u = (col % LONGITUDES) / LONGITUDES
            fx = cert.f32((1 - u) * cert.f32(math.tau))
            positions.append((cert.f32(radius * math.sin(fx)), y,
                              cert.f32(radius * math.cos(fx))))
    # The two center records have zero X/Z and inherit their border Y.
    positions.extend(((0.0, positions[0][1], 0.0),
                      (0.0, positions[-1][1], 0.0)))
    return positions


def selected(vertex):
    """Op 9883, mode 6. X/Z half widths .625 cover radius .5.

    Y in [-1, -.25] iff -.5*cos(pi*(row+.5)/65) <= -.25.
    Monotonicity gives the exact integer test below. The adjacent rows
    have >.003 separation from the threshold. Centers inherit border Y.
    """
    if vertex == GRID:
        row = 0
    elif vertex == GRID + 1:
        row = LONGITUDES
    elif 0 <= vertex < GRID:
        row = vertex // STRIDE
    else:
        raise ValueError("outside Sphere9878")
    return 3 * (2 * row + 1) <= 2 * STRIDE


def headers():
    """MakeGrid(64, 64, 11) in source order, including seam stitches."""
    for row in range(LONGITUDES):
        for col in range(LONGITUDES):
            v = row * STRIDE + col
            yield v, v + STRIDE, v + STRIDE + 1, v + 1
    for side in range(2):
        for col in range(LONGITUDES):
            v = side * LONGITUDES * STRIDE + col
            yield GRID + side, v + side, v + 1 - side
    for row in range(STRIDE):
        yield row * STRIDE, row * STRIDE + LONGITUDES


def uv0(vertex):
    if vertex >= GRID:
        return 1, 1 - (vertex - GRID)
    row, col = divmod(vertex, STRIDE)
    return col / LONGITUDES, 1 - row / LONGITUDES




def mesh():
    raw = tuple(sphere_positions())
    uv = tuple(uv0(i) for i in range(len(raw)))
    if len(raw) != 4227 or len(uv) != 4227:
        raise ValueError("unexpected raw chart extent")
    digest = hashlib.sha256()
    for p,t in zip(raw,uv,strict=True):
        if any(not math.isfinite(x) or abs(x) > 1 for x in (*p,*t)):
            raise ValueError("nonfinite or unbounded raw chart input")
        digest.update(struct.pack("<5f",*p,*t))
    scale = tuple(tuple(cert.f32(v*256) for v in x) for x in raw)
    fans = [(0.,0.,0.)]*len(scale)
    ranks = []
    end = -1
    for end,I in enumerate(headers()):
        if end >= 4289 or len(I) not in (2,3,4) or any(not 0 <= v < 4227 for v in I):
            raise ValueError("invalid bounded source header")
        digest.update(struct.pack("<I4HB",end,*I,*((0xffff,)*(4-len(I))),len(I)))
        if len(I) == 2:
            a,b = I
            fans[a] = fans[b] = num.plus(fans[a],fans[b])
            continue
        a,b,c = (scale[v] for v in I[:3])
        normal = num.unit(num.cross(num.minus(b,a),num.minus(c,a)))
        for v in I:
            fans[v] = num.plus(fans[v],normal)
        if not all(map(selected,I)):
            if len(ranks) == cert.RANK_LIMIT:
                raise ValueError("raw rank cap reached")
            ranks.append((end,I))
    if (end != 4288 or len(ranks) != cert.RANK_LIMIT
            or sum(len(I)==3 for _,I in ranks) != 64
            or digest.hexdigest() != MESH_HASH):
        raise ValueError("canonical source mesh proof differs: "+digest.hexdigest())
    # The source uses its +X zero-vector fallback; it is not an exporter fix.
    fans = tuple(num.unit(v) if num.dot(v,v)>=1e-20 else (1.,0.,0.) for v in fans)
    return scale,uv,tuple(ranks),fans


def outward_f32(x,direction):
    w = cert.f32(x)
    if direction == -1 and w > x:
        w = cert.fvalue(cert.fword(w)+(-1 if w > 0 else 1))
    elif direction == 1 and w < x:
        w = cert.fvalue(cert.fword(w)+(1 if w >= 0 else -1))
    return w


def cross_chart(v):
    x,y,z = v
    f = cert.f32
    return -f(f(x+12)*S),f(f(f(y-.02499999850988388)+16)*S),f(z*S)


def actual_vertices(points,pivot,release,rank,source_phase):
    elapsed,axes,bone = rt.radial_pose(pivot,REF,source_phase,release,RANDOM,rank)
    return elapsed,tuple(cross_chart(num.transform(bone,p)) for p in points)


def ideal_rotate(v, angles):
    x,y,z = v
    (sx,cx),(sy,cy),(sz,cz) = tuple((math.sin(a),math.cos(a)) for a in angles)
    y,z = cx*y-sx*z,sx*y+cx*z
    x,z = cy*x+sy*z,cy*z-sy*x
    return cz*x-sz*y,sz*x+cz*y,z


def envelopes(front,pivot,release,rank,eye):
    # Derived source shift moves the whole bind before bone evaluation.
    front = tuple(tuple(v-c+(.5 if i==1 else 0.) for i,(v,c) in enumerate(zip(p,pivot,strict=True)))
                  for p in front)
    radius = up(max(math.hypot(*p) for p in front)+2**-40)
    v0,v1,v2,_,r2,r1,r0 = tuple(rt.draws(RANDOM,rank))
    v = tuple(rt.mul(rt.sub(rt.mul(2.,x),1.),12.) for x in (v0,v1,v2))
    w = tuple(rt.sub(rt.mul(2.,x),1.)*math.tau for x in (r0,r1,r2))
    half = 1/128
    hi = up(max(0.,2+8*half+release+2**-18))
    mid = max(0.,2+release)
    lo = down(max(0.,2-8*half+release-2**-18))
    if not 0 <= mid <= hi < 1 or max(abs(x)*hi for x in w)>5:
        raise ValueError("rank left the bounded angular or elapsed window")
    delta = up(max(hi-mid,mid-lo))
    shift = (v[0]*mid,v[1]*mid-32*mid**2,v[2]*mid)
    vertices = []
    for p in front:
        r = ideal_rotate(p,tuple(rate*mid for rate in w))
        xyz = tuple(x+c+q+t for x,c,q,t in zip(r,pivot,shift,(12,15.975,0),strict=True))
        vertices.append((-xyz[0]*S,xyz[1]*S,xyz[2]*S))
    def box(pad):
        # 1.01 accounts for the radius-one fan extrusion under the packed
        # rotation. Each coordinate has a translation derivative; the Y
        # acceleration contributes 64*hi. The summed angular speed bounds
        # geometric displacement of the shifted front. .008*radius bounds
        # the stock polynomial's matrix discrepancy at |angle| < 5.
        margins = [up((delta*(abs(v[i])+(64*hi if i==1 else 0.)+radius*sum(map(abs,w)))
                       +1.01+.008*radius+pad)*S+2**-36) for i in range(3)]
        return cert.Envelope(tuple(outward_f32(down(min(p[i] for p in vertices)-margins[i]),-1)
                                   for i in range(3)),
                             tuple(outward_f32(up(max(p[i] for p in vertices)+margins[i]),1)
                                   for i in range(3)))
    def relative(b):
        return cert.Envelope(tuple(down(x-hi) for x,(_,hi) in zip(b.lo,eye,strict=True)),
                             tuple(up(x-lo) for x,(lo,_) in zip(b.hi,eye,strict=True)))
    inner,outer = box(.5),box(1.)
    if not outer.contains(inner):
        raise ValueError("portable static leaf failed containment")
    return inner,relative(outer),relative(inner),relative(box(2.)),hi


class ControlError(ValueError):
    pass


def hit_rows(bank):
    return tuple(sorted(bank)[:2])


@dataclass(frozen=True)
class Receipt:
    charge: cert.Charge
    moving: tuple
    frozen: tuple
    cone: tuple
    reach: float
    max_elapsed: float
    immutable_input: int
    logical_interval_scratch: int
    forty_eight_strip_control: cert.Charge
    two_unit_reserve_control: cert.Charge


def run(raw: bytes, *, reflected=True, extra=0, halo=0) -> Receipt:
    if type(reflected) is not bool or type(extra) is not int or not 0 <= extra <= cert.PIXEL_LIMIT:
        raise ValueError("invalid portable precharge")
    optic = camera(raw)  # Reject bad length/identity before mesh allocation.
    tab,uv,ranks,fan = mesh()
    h = cert.phase(7050972)
    cam = optic.basis.camera(optic.base,int(math.ldexp(h,22)))
    unit = lambda v: rt.scale(v,1./math.sqrt(rt.dot(v,v)))
    forward = unit(rt.vsub(cam.target,cam.position))
    right = unit(num.cross(forward,cam.up))
    up_direction = unit(num.cross(right,forward))
    ray = unit(rt.vadd(forward,rt.scale(up_direction,rt.mul(.55,cam.vertical_tangent))))
    projection = rt.dot(forward,ray)
    begin,end = rt.div(cam.near,projection),rt.div(cam.far,projection)
    static,swept,wider,found = [],[],[],[[],[]]
    high = 0.
    for rank,(header,I) in enumerate(ranks):
        F = tuple(tab[v] for v in I)
        ctr = (0.,0.,0.)
        for v in F:
            ctr = num.plus(ctr,v)
        ctr = num.scale(ctr,1./len(I))
        d = num.minus(ctr,REF[4:7])
        q = cert.fword(num.dot(d,d))
        release = cert.release_cell(q,cert.release_word(q))
        back = num.back_points(F,tuple(fan[v] for v in I),ctr,REF)
        pts = tuple(num.plus(v,(0.,.5,0.)) for v in F+back)
        inner,A,B,C,elapsed = envelopes(F,ctr,release,rank,optic.eye)
        high = max(high,elapsed)
        static.append(A)
        swept.append(B)
        wider.append(C)
        c = len(I)
        order = (*range(2*c),*(j for i in range(c)
                    for j in (c+i,c+(i+1)%c,(i+1)%c,i)))
        for i,t in enumerate((h,0.)):
            _,xyz = actual_vertices(pts,ctr,release,rank,t)
            if i == 0 and not all(all(a <= p <= b for a,p,b in zip(inner.lo,v,inner.hi,strict=True)) for v in xyz):
                raise ValueError("actual packed center-phase vertices escape the certified prepared leaf")
            vertices = tuple(rt.Vertex(xyz[j],(0.,0.,0.),uv[I[j%c]]) for j in order)
            hit = rt.intersect(rt.PreparedRank(reflected,vertices,elapsed),cam.position,ray,begin,end)
            if hit is not None:
                found[i].append((hit.distance,header,rank,hit.ordinal,*hit.uv))
    moving,frozen = map(hit_rows,found)
    if (not moving or not frozen or moving[0][1:4] != (4056,2712,5)
            or frozen[0][1:4] != (4061,2717,3)):
        raise ControlError("original moving/frozen or reflected winding discriminator disagrees")
    static,swept,wider = tuple(static),tuple(swept),tuple(wider)
    cost = cert.charge(static,swept,extra=extra,halo=halo)
    # Negative controls deliberately leave the production-facing guard alone.
    # All three runs reuse the same authenticated mesh and unchanged motion.
    coarse = cert.charge(static,swept,strips=48)
    broad = cert.charge(wider,swept)
    if coarse.remaining >= 0 or broad.remaining >= 0:
        raise ControlError("source overload rejection control no longer discriminates")
    # Logical FP64 interval components and the largest signed counter array,
    # not object RSS, product scene bytes or native storage.
    return Receipt(cost,moving,frozen,optic.cone,optic.far,high,len(raw),
                   3*len(ranks)*6*8+(cert.STRIPS+1)*4,coarse,broad)


if __name__ == "__main__":
    from dataclasses import asdict
    import json
    result = run(canonical_capsule())
    print(json.dumps({"disposition":"SOURCE_EVIDENCE" if result.charge.remaining >= 0 else "HOLD",
                      "graph_admitted":False,**asdict(result)},sort_keys=True))
    raise SystemExit(int(result.charge.remaining < 0))

