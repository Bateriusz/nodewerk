"""Finite section-surface source admission and formula-driven indexed GPU INIT."""
from dataclasses import dataclass
from functools import lru_cache
import math

from nw06_raster import fail, f32, integer, object_exact, rotation, strict_json, vector
from section_loft import f32 as rounded, minmod_tangents

OPERATOR = "nw.mesh.section_surface"
MAX_VERTICES = 4098
MAX_INDICES = 24576
PART_FIELDS = ("name", "axis", "sections", "cap_lengths", "radial", "subdivisions",
               "canonical_centers", "canonical_a", "canonical_b")
CAP_ANGLES = tuple((rounded(math.sin(a)), rounded(math.cos(a))) for a in (math.pi / 6, math.pi / 3))


def add(a, b):
    return tuple(rounded(x + y) for x, y in zip(a, b, strict=True))


def sub(a, b):
    return tuple(rounded(x - y) for x, y in zip(a, b, strict=True))


def scale(a, factor):
    return tuple(rounded(x * factor) for x in a)


def dot(a, b):
    result = 0.
    for x, y in zip(a, b, strict=True):
        result = rounded(result + rounded(x * y))
    return result


def cross(a, b):
    return tuple(rounded(rounded(a[i] * b[j]) - rounded(a[j] * b[i])) for i, j in ((1, 2), (2, 0), (0, 1)))


def unit(a):
    length = dot(a, a)
    if not math.isfinite(length) or length <= 0:
        fail("section_surface", "unresolvable normal or canonical direction")
    return scale(a, rounded(1/math.sqrt(length)))


@lru_cache(maxsize=30)
def circle(radial):
    return tuple((rounded(math.cos(math.tau*j/radial)), rounded(math.sin(math.tau*j/radial))) for j in range(radial))


@dataclass(frozen=True)
class Part:
    name: str
    axis: int
    sections: tuple
    canonical: tuple
    derivatives: tuple
    canonical_derivatives: tuple
    cap_lengths: tuple
    canonical_a: tuple
    canonical_b: tuple
    canonical_direction: tuple
    radial: int
    subdivisions: int

    @property
    def rings(self):
        return (len(self.sections)-1) * self.subdivisions + 5

    @property
    def vertices(self):
        return self.rings * self.radial + 2

    @property
    def index_count(self):
        return 6 * self.rings * self.radial


@dataclass(frozen=True)
class Surface:
    parts: tuple
    scale: tuple
    rotation: tuple
    translation: tuple
    uv_projection: tuple

    @property
    def vertices(self):
        return sum(part.vertices for part in self.parts)

    @property
    def index_count(self):
        return sum(part.index_count for part in self.parts)


def tangents(knots, rows, label):
    slopes = [tuple((v-u)/(right-left) for u, v in zip(a, b, strict=True))
              for left, right, a, b in zip(knots[:-1], knots[1:], rows[:-1], rows[1:], strict=True)]
    try:
        result = tuple(tuple(map(rounded, row)) for row in minmod_tangents(slopes, len(rows[0])))
    except (OverflowError, ArithmeticError):
        fail(label, "unrepresentable binary32 section derivative")
    if not all(math.isfinite(v) for row in result for v in row):
        fail(label, "nonfinite section derivative")
    return result


def _read_part(raw, label):
    object_exact(raw, PART_FIELDS, label)
    name = raw["name"]
    if type(name) is not str:
        fail(label, "part name must be a label")
    axis = integer(raw["axis"], 0, 2, label+".axis")
    radial = integer(raw["radial"], 3, 32, label+".radial")
    subdiv = integer(raw["subdivisions"], 1, 4, label+".subdivisions")
    raw_rows = raw["sections"]
    if type(raw_rows) is not list or not 2 <= len(raw_rows) <= 16:
        fail(label, "expected two to sixteen sections")
    rows = tuple(vector(row, 5, -128, 128, label+".section") for row in raw_rows)
    knots = tuple(row[0] for row in rows)
    if any(b <= a or b-a < 2**-126 for a, b in zip(knots, knots[1:])):
        fail(label, "section knots must increase in normal binary32 intervals")
    for _, ca, cb, ra, rb in rows:
        if not (ra > 0 and rb > 0 and rounded(ca-ra) < ca < rounded(ca+ra) and
                rounded(cb-rb) < cb < rounded(cb+rb)):
            fail(label, "section radius must resolve on both sides of its center")
    caps = vector(raw["cap_lengths"], 2, 0, 128, label+".cap_lengths")
    if not (rounded(knots[0]-caps[0]) < knots[0] and rounded(knots[-1]+caps[1]) > knots[-1]):
        fail(label, "cap length must resolve beyond its end section")
    choices = raw["canonical_centers"]
    if type(choices) is not list or len(choices) != len(rows):
        fail(label, "expected one canonical center per section")
    centers = tuple(vector(p, 3, -128, 128, label+".canonical_center") for p in choices)
    ca, cb = (vector(raw[key], 3, -1, 1, label+"."+key, integers=True)
              for key in ("canonical_a", "canonical_b"))
    if dot(ca, ca) != 1 or dot(cb, cb) != 1 or dot(ca, cb) != 0:
        fail(label, "canonical axes must be orthogonal signed axes")
    return Part(name, axis, rows, centers, tangents(knots, tuple(r[1:] for r in rows), label),
                tangents(knots, centers, label), caps, ca, cb, unit(sub(centers[-1], centers[0])), radial, subdiv)


def read(raw, box_vertices=0, box_indices=0):
    label = "section_surface"
    object_exact(raw, ("version", "pre_transform", "uv_projection", "parts"), label)
    integer(raw["version"], 1, 1, label+".version")
    srt = raw["pre_transform"]
    if type(srt) is not list or len(srt) != 9:
        fail(label, "pre_transform must be nine affine values")
    values = (vector(srt[:3], 3, .125, 32, label+".scale"),
              rotation(vector(srt[3:6], 3, -16, 16, label+".rotation")),
              vector(srt[6:], 3, -64, 64, label+".translation"))
    projected = raw["uv_projection"]
    if type(projected) is not list or len(projected) != 2:
        fail(label, "UV projection must have two affine rows")
    projected = tuple(vector(row, 4, -128, 128, label+".uv_projection") for row in projected)
    parts = raw["parts"]
    if type(parts) is not list or not 1 <= len(parts) <= 32:
        fail(label, "expected one to thirty-two surface parts")
    surface = Surface(tuple(_read_part(row, f"{label}.parts[{i}]") for i, row in enumerate(parts)), *values, projected)
    if (sum(len(part.sections) for part in surface.parts) > 128 or
            surface.vertices + box_vertices > MAX_VERTICES or surface.index_count + box_indices > MAX_INDICES):
        fail(label, "combined surface exceeds section or raster bank capacity")
    for part in surface.parts:
        evaluate(surface, part)
    return surface


def read_text(text, box_vertices=0, box_indices=0):
    return read(strict_json(text, OPERATOR), box_vertices, box_indices)


def _hermite(a, b, left, right, span, t):
    q = rounded(t*t)
    v = rounded(1-t)
    h = rounded(q*rounded(3-rounded(2*t)))
    l = rounded(rounded(rounded(t*v)*v)*span)
    r = rounded(rounded(q*v)*span)
    return sub(add(add(a, scale(sub(b, a), h)), scale(left, l)), scale(right, r))


def point(part, vertex):
    """Use the same station, pole and ring arithmetic consumed by GPU INIT."""
    radial = part.radial
    pole = vertex in (0, part.vertices-1)
    ring, angle = divmod(max(0, vertex-1), radial)
    at_start = vertex == 0 or (not pole and ring < 2)
    at_end = vertex == part.vertices-1 or (not pole and ring >= part.rings-2)
    cap = at_start or at_end
    index = 0 if at_start else len(part.sections)-1 if at_end else (ring-2)//part.subdivisions
    row = part.sections[index]
    axial, ca, cb, ra, rb = row
    canonical = part.canonical[index]
    delta = 0.
    if cap:
        distance = part.cap_lengths[0 if at_start else 1]
        if at_start:
            distance = -distance
        sine, cosine = (0., 1.) if pole else CAP_ANGLES[ring if at_start else part.rings-1-ring]
        delta = rounded(distance*cosine)
        ra, rb = rounded(ra*sine), rounded(rb*sine)
        canonical = add(canonical, scale(part.canonical_direction, delta))
    elif index+1 < len(part.sections):
        offset = (ring-2) % part.subdivisions
        t = rounded(offset/part.subdivisions)
        next_row = part.sections[index+1]
        span = rounded(next_row[0]-axial)
        axial = rounded(axial + rounded(t*span))
        ca, cb, ra, rb = _hermite(row[1:], next_row[1:], part.derivatives[index], part.derivatives[index+1], span, t)
        canonical = _hermite(canonical, part.canonical[index+1], part.canonical_derivatives[index],
                             part.canonical_derivatives[index+1], span, t)
    ca_offset, cb_offset = circle(radial)[angle] if not pole else (0., 0.)
    ca_offset, cb_offset = rounded(ca_offset*ra), rounded(cb_offset*rb)
    axes = [i for i in range(3) if i != part.axis]
    position = [0., 0., 0.]
    position[part.axis] = rounded(axial+delta)
    position[axes[0]], position[axes[1]] = rounded(ca+ca_offset), rounded(cb+cb_offset)
    canonical = add(add(canonical, scale(part.canonical_a, ca_offset)), scale(part.canonical_b, cb_offset))
    return tuple(position), canonical


def triangle(part, column, index):
    radial = part.radial
    next_column = (column+1) % radial
    if index == 0:
        row = (0, 1+column, 1+next_column)
    elif index == 2*part.rings-1:
        base = 1 + (part.rings-1)*radial
        row = (part.vertices-1, base+next_column, base+column)
    else:
        base = 1 + ((index-1)//2)*radial
        if index % 2:
            row = (base+column, base+radial+column, base+radial+next_column)
        else:
            row = (base+column, base+radial+next_column, base+next_column)
    return row if part.axis == 1 else (row[0], row[2], row[1])


def _rotate(p, matrix):
    return tuple(dot(p, row) for row in zip(*matrix, strict=True))


def evaluate(surface, part):
    """Check every admitted binary32 point, triangle and incident normal sum."""
    try:
        return _evaluate(surface, part)
    except (OverflowError, ArithmeticError):
        fail(part.name, "nonfinite binary32 surface arithmetic")


def _evaluate(surface, part):
    points = tuple(point(part, i) for i in range(part.vertices))
    transformed = tuple(add(_rotate(tuple(rounded(v*s) for v, s in zip(p, surface.scale, strict=True)),
                                   surface.rotation), surface.translation) for p, _ in points)
    triangles = tuple(triangle(part, j, i) for j in range(part.radial) for i in range(2*part.rings))
    normals = [(0., 0., 0.) for _ in points]
    for face in triangles:
        for i, v in enumerate(face):
            a, b = face[(i+1)%3], face[(i+2)%3]
            for array in (points, transformed):
                p, pa, pb = ((array[j][0] if array is points else array[j]) for j in (v, a, b))
                da, db = sub(pa, p), sub(pb, p)
                aa, bb = dot(da, da), dot(db, db)
                normal = cross(da, db)
                nn = dot(normal, normal)
                if not all(map(math.isfinite, (aa, bb, nn))) or min(aa, bb) < 2**-24 or nn < 2**-40:
                    fail(part.name, "degenerate or unresolvable binary32 triangle")
                if array is points:
                    normals[v] = add(normals[v], scale(normal, rounded(1/math.sqrt(rounded(aa*bb)))))
    normals = tuple(unit(_rotate(tuple(rounded(q/s) for q, s in zip(unit(row), surface.scale, strict=True)),
                                 surface.rotation)) for row in normals)
    uv = tuple(tuple(dot((*p, 1.), row) for row in surface.uv_projection) for _, p in points)
    if not all(math.isfinite(value) for rows in (transformed, normals, uv) for row in rows for value in row):
        fail(part.name, "nonfinite evaluated surface lane")
    return transformed, normals, uv, triangles


def shader(surface, box_vertices, box_indices):
    """Specialize from section coefficients; generate positions and indices by formula."""
    from nw06_raster_shaders import array, f, u, v

    bases, shapes, samples = [], [], []
    caps, canonical_a, canonical_b, canonical_direction = [], [], [], []
    sections, derivatives, canonical, canonical_derivatives, knots = [], [], [], [], []
    positions = indices = 0
    angles = {}
    for part in surface.parts:
        if part.radial not in angles:
            angles[part.radial] = len(samples)
            samples.extend(circle(part.radial))
        bases.append((positions, indices, part.axis, angles[part.radial]))
        shapes.append((len(knots), len(part.sections), part.radial, part.subdivisions))
        caps.append(part.cap_lengths)
        canonical_a.append(part.canonical_a)
        canonical_b.append(part.canonical_b)
        canonical_direction.append(part.canonical_direction)
        knots.extend(row[0] for row in part.sections)
        sections.extend(row[1:] for row in part.sections)
        derivatives.extend(part.derivatives)
        canonical.extend(part.canonical)
        canonical_derivatives.extend(part.canonical_derivatives)
        positions += part.vertices
        indices += part.index_count
    declarations = array("uint4", "PartBase", map(u, bases)) + array("uint4", "PartShape", map(u, shapes))
    declarations += array("float", "Knot", map(f, knots))
    for kind, name, rows in (("float4", "Station", sections), ("float4", "Slope", derivatives),
                             ("float3", "Canonical", canonical), ("float3", "RestSlope", canonical_derivatives),
                             ("float2", "CapLength", caps), ("float3", "AxisA", canonical_a),
                             ("float3", "AxisB", canonical_b), ("float3", "RestDirection", canonical_direction),
                             ("float2", "RingAngle", samples), ("float2", "CapAngle", CAP_ANGLES)):
        declarations += array(kind, name, map(v, rows))
    declarations += (f"static const uint PartCount={len(bases)}u,VertexBase={box_vertices}u,IndexBase={box_indices}u;\n"
                     f"static const uint VertexCount={positions}u,IndexCount={indices}u;\n"
                     f"static const float3 PreScale={v(surface.scale)},PreShift={v(surface.translation)};\n"
                     f"static const float4 UV0={v(surface.uv_projection[0])},UV1={v(surface.uv_projection[1])};\n"
                     + array("float3", "RotationColumn", (v(row) for row in zip(*surface.rotation, strict=True))))
    return declarations + _HLSL


_HLSL = r"""
RWByteAddressBuffer Vertices : register(u3);
RWBuffer<uint> Indices : register(u4);

uint Rings(uint4 shape) { return (shape.y-1u)*shape.w+5u; }
uint3 Triangle(uint axis, uint radial, uint rings, uint column, uint id) {
    uint next=(column+1u)%radial;
    uint3 face;
    if (id==0u) face=uint3(0u,1u+column,1u+next);
    else if (id==2u*rings-1u) {
        uint base=1u+(rings-1u)*radial;
        face=uint3(1u+rings*radial,base+next,base+column);
    } else {
        uint base=1u+((id-1u)/2u)*radial;
        face=(id%2u)==1u ? uint3(base+column,base+radial+column,base+radial+next)
                         : uint3(base+column,base+radial+next,base+next);
    }
    return axis==1u ? face : face.xzy;
}

float3 Point(uint part, uint id, out float3 rest) {
    uint4 shape=PartShape[part], base=PartBase[part];
    uint radial=shape.z, rings=Rings(shape);
    bool first=id==0u, last=id==1u+radial*rings, pole=first||last;
    uint lane=first ? 0u : id-1u;
    uint ring=lane/radial, angle=lane%radial;
    bool start=first||(!pole&&ring<2u), end=last||(!pole&&ring>=rings-2u);
    uint local=start ? 0u : (end ? shape.y-1u : (ring-2u)/shape.w);
    uint j=shape.x+local;
    precise float axial=Knot[j], delta=0;
    precise float4 section=Station[j];
    precise float3 canonical=Canonical[j];
    if (start||end) {
        float2 polar=float2(0,1);
        if (!pole) polar=CapAngle[start ? ring : rings-1u-ring];
        delta=(start ? -CapLength[part].x : CapLength[part].y)*polar.y;
        section.zw*=polar.x;
        canonical+=RestDirection[part]*delta;
    } else if (local+1u<shape.y) {
        precise float t=float((ring-2u)%shape.w)/float(shape.w);
        precise float span=Knot[j+1u]-axial;
        axial+=t*span;
        precise float q=t*t, v=1-t;
        precise float h=q*(3-2*t), l=(t*v*v)*span, r=(q*v)*span;
        section+=((Station[j+1u]-section)*h);
        section+=Slope[j]*l;
        section-=Slope[j+1u]*r;
        canonical+=((Canonical[j+1u]-canonical)*h);
        canonical+=RestSlope[j]*l;
        canonical-=RestSlope[j+1u]*r;
    }
    precise float2 offset=pole ? float2(0,0) : RingAngle[base.w+angle]*section.zw;
    precise float2 center=section.xy+offset;
    precise float height=axial+delta;
    rest=canonical+AxisA[part]*offset.x+AxisB[part]*offset.y;
    return base.z==0u ? float3(height,center) : (base.z==1u ? float3(center.x,height,center.y) : float3(center,height));
}

void AddFace(uint part, uint id, float3 p, uint column, uint face, inout float3 sum) {
    uint4 shape=PartShape[part];
    uint3 ix=Triangle(PartBase[part].z,shape.z,Rings(shape),column,face);
    if (ix.y==id) ix=ix.yzx;
    else if (ix.z==id) ix=ix.zxy;
    if (ix.x!=id) return;
    float3 rest;
    precise float3 a=Point(part,ix.y,rest)-p,b=Point(part,ix.z,rest)-p;
    precise float factor=dot(a,a)*dot(b,b);
    precise float3 normal=cross(a,b)*rsqrt(factor);
    sum+=normal;
}

float3 AdjacentNormal(uint part, uint id, float3 p) {
    uint4 shape=PartShape[part];
    uint radial=shape.z, rings=Rings(shape), high=1u+radial*rings;
    precise float3 sum=0;
    if (id==0u||id==high) {
        for (uint j=0u;j<radial;j++) AddFace(part,id,p,j,id==0u ? 0u : 2u*rings-1u,sum);
    } else {
        uint ring=(id-1u)/radial, column=(id-1u)%radial;
        uint previous=(column+radial-1u)%radial;
        uint first=ring==0u ? 0u : 2u*ring-1u;
        uint end=min(2u*rings,2u*ring+3u);
        for (uint j=first;j<end;j++) AddFace(part,id,p,min(column,previous),j,sum);
        for (uint k=first;k<end;k++) AddFace(part,id,p,max(column,previous),k,sum);
    }
    return normalize(sum);
}

float3 Rotate(float3 p) {
    return float3(dot(p,RotationColumn[0]),dot(p,RotationColumn[1]),dot(p,RotationColumn[2]));
}

[numthreads(64,1,1)]
void RasterSectionCS(uint3 id : SV_DispatchThreadID) {
    if (id.x<IndexCount) {
        for (uint i=0u;i<PartCount;i++) {
            uint4 shape=PartShape[i], base=PartBase[i];
            uint rings=Rings(shape), wide=6u*rings;
            if (id.x>=base.y+wide*shape.z) continue;
            uint local=id.x-base.y, sub=local%wide;
            uint3 face=Triangle(base.z,shape.z,rings,local/wide,sub/3u);
            Indices[IndexBase+id.x]=VertexBase+base.x+face[sub%3u];
            break;
        }
    }
    if (id.x>=VertexCount) return;
    for (uint j=0u;j<PartCount;j++) {
        uint4 shape=PartShape[j], base=PartBase[j];
        if (id.x>=base.x+Rings(shape)*shape.z+2u) continue;
        uint local=id.x-base.x;
        float3 rest;
        precise float3 p=Point(j,local,rest);
        precise float3 normal=normalize(Rotate(AdjacentNormal(j,local,p)/PreScale));
        precise float3 world=Rotate(p*PreScale)+PreShift;
        precise float2 uv=float2(dot(float4(rest,1),UV0),dot(float4(rest,1),UV1));
        uint address=(VertexBase+id.x)*32u;
        Vertices.Store3(address,asuint(world));
        Vertices.Store3(address+12u,asuint(normal));
        Vertices.Store2(address+24u,asuint(uv));
        break;
    }
}
"""
