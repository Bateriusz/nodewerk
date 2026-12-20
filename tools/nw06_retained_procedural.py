"""Ordered procedural mesh controls for assembly6.

Host evaluation authenticates the geometry; the packet stores the primitive
and operations, not this evaluation's vertices.
"""
from dataclasses import dataclass, replace
import math
import struct

from nw06_raster import integer, object_exact
from nw06_retained_geometry_wire import cylinder_ring
from nw06_retained_procedural_numeric import (
    IDENTITY, UV_LIMIT, affine_stage, apply, bounded_vector, checked_normal,
    compose, cubic_chart, cubic_uv, cylindrical_u, dot3, fan_normal, mesh_position, read_srt,
    sincos, sub3, transform,
)
from nw06_retained_scalar_curve import stage

MAX_PARTS = 64
MAX_STEPS = 16
MAX_PLACEMENTS = 2048
MAX_TRIANGLES = 16384
PRIMITIVES = ("capped_cylinder", "closed_torus", "unit_box", "subdivided_box", "capped_sphere")
TRANSFORMS = ("position_srt", "uv_srt", "position_to_uv_srt", "cubic_uv", "cylindrical_uv")
REPEATS = ("repeat_srt", "repeat_normal_offset")


@dataclass(frozen=True)
class Step:
    op: str
    values: tuple
    mask: int = 0


@dataclass(frozen=True)
class Part:
    kind: str
    controls: tuple
    steps: tuple


@dataclass(frozen=True)
class Assembly:
    material: int
    source_pass: int
    parts: tuple
    triangles: int
    view_triangles: int
    placements: int


@dataclass(frozen=True)
class Face:
    corners: tuple
    uv: tuple
    mask: int = 0
    fan: int | None = None
    source_aliases: tuple | None = None


@dataclass(frozen=True)
class Seed:
    points: tuple
    masks: tuple
    faces: tuple
    creases: frozenset
    source_fans: tuple = ()


def _list(raw, low, high, label):
    if type(raw) is not list or not low <= len(raw) <= high:
        raise ValueError(f"{label}: expected {low}..{high} rows")
    return raw


def _step(row):
    if type(row) is not dict:
        raise ValueError("assembly6: expected an ordered operation")
    op = row.get("op")
    if op in TRANSFORMS:
        object_exact(row, ("op", "srt", "mask"), op)
        mask = integer(row["mask"], 0, 1, op+".mask")
        srt = read_srt(row["srt"], op)
        return Step(op, srt, mask)
    if op in REPEATS:
        fields = ("op", "srt", "count", "offset") if op == "repeat_normal_offset" else ("op", "srt", "count")
        object_exact(row, fields, op)
        offset, = bounded_vector((row.get("offset",0),), 1, 0, 1, "normal offset")
        return Step(op, (*read_srt(row["srt"],op), integer(row["count"], 1, 32, op+".count"), offset))
    if op == "cube_select":
        object_exact(row, ("op", "center", "extent"), op)
        return Step(op, (*bounded_vector(row["center"],3,-128,128,op+".center"),
                         *bounded_vector(row["extent"],3,0,256,op+".extent")))
    if op == "crease_angle":
        object_exact(row, ("op", "angle"), op)
        return Step(op, bounded_vector((row["angle"],),1,0,1,op+".angle"))
    raise ValueError("assembly6: unknown ordered operation")


def _primitive(row):
    object_exact(row, ("kind", "primitive", "steps"), "assembly6 part")
    kind, raw = row["kind"], row["primitive"]
    if kind == "capped_cylinder":
        object_exact(raw, ("segments", "bottom_origin"), kind)
        if type(raw["bottom_origin"]) is not bool:
            raise ValueError("capped cylinder requires a boolean origin")
        n = integer(raw["segments"], 3, 32, "capped cylinder sectors")
        controls, triangles = (n, int(raw["bottom_origin"])), 4*n if n != 3 else 8
    elif kind == "closed_torus":
        object_exact(raw, ("major", "minor", "outer", "inner", "phase"), kind)
        major = integer(raw["major"], 3, 64, "torus major")
        # Preserve the largest legacy seed (64 x 16) before building topology.
        minor = integer(raw["minor"], 3, 1024 // major, "torus minor")
        outer, inner, phase = bounded_vector([raw["outer"],raw["inner"],raw["phase"]],3,0,8,kind)
        if not (inner >= 2**-12 and outer-inner >= 2**-12 and phase <= 1):
            raise ValueError("closed torus has invalid radii or phase")
        controls, triangles = (major, minor, outer, inner, phase), 2*major*minor
    elif kind == "unit_box":
        object_exact(raw, ("flags",), kind)
        controls, triangles = (integer(raw["flags"],0,15,"box flags"),), 12
    elif kind == "subdivided_box":
        object_exact(raw, ("levels", "orientation"), kind)
        levels = integer(raw["levels"], 1, 3, "box levels")
        if raw["orientation"] not in ("inward","outward"):
            raise ValueError("subdivided box orientation")
        controls, triangles = (levels, int(raw["orientation"]=="outward")), 12*4**levels
    elif kind == "capped_sphere":
        object_exact(raw, ("sectors","stacks"), kind)
        n, m = integer(raw["sectors"],8,32,"sphere sectors"), integer(raw["stacks"],4,24,"sphere stacks")
        controls, triangles = (n,m), 2*n*(m+1)
    else:
        raise ValueError("assembly6: unknown primitive")
    steps = tuple(_step(s) for s in _list(row["steps"], 0, MAX_STEPS, "ordered steps"))
    repeat_ops = [i for i,s in enumerate(steps) if s.op in REPEATS]
    offset_ops = [i for i in repeat_ops if steps[i].op == "repeat_normal_offset"]
    if len(repeat_ops)>8 or len(offset_ops)>1 or (offset_ops and len(repeat_ops)!=1):
        raise ValueError("assembly6: placement programs cannot mix independent instance kinds")
    if offset_ops and any(s.op != "position_srt" for s in steps[offset_ops[0]+1:]):
        raise ValueError("assembly6: normal-offset instance requires a position-only suffix")
    if repeat_ops and any(s.op not in (*REPEATS,"position_srt") or s.mask for s in steps[repeat_ops[0]+1:]):
        raise ValueError("assembly6: a repeat permits only unmasked position steps after expansion")
    if sum(s.op != "repeat_srt" for s in steps[:repeat_ops[0] if repeat_ops else len(steps)]) > 8:
        raise ValueError("assembly6: primitive step count")
    instances = math.prod(steps[i].values[9] for i in repeat_ops)
    if offset_ops:
        return Part(kind,controls,steps), triangles, triangles*instances, instances
    return Part(kind,controls,steps), triangles*instances, triangles*instances, instances


def read(raw):
    object_exact(raw, ("version","material","source_pass","parts"), "assembly6")
    integer(raw["version"], 6, 6, "assembly version")
    material = integer(raw["material"], 0, 65535, "assembly material")
    source_pass = integer(raw["source_pass"], 0, 65535, "assembly source pass")
    parts, stored, processed, placements = [], 0, 0, 0
    for row in _list(raw["parts"], 1, MAX_PARTS, "parts"):
        part, triangles, view, count = _primitive(row)
        parts.append(part)
        stored += triangles
        processed += view
        placements += count
        if stored > MAX_TRIANGLES or processed > 131072 or placements > MAX_PLACEMENTS:
            raise ValueError("assembly6: prospective primitive work limit")
    if len(parts) != 1 and any(step.op == "repeat_normal_offset" for part in parts for step in part.steps):
        raise ValueError("assembly6: a factored normal-offset seed is one geometry owner")
    return Assembly(material, source_pass, tuple(parts), stored, processed, placements)


def _ring(n):
    return tuple(struct.unpack("<2f", struct.pack("<2I", *row)) for row in cylinder_ring(n))


def _edge(a,b):
    return (a,b) if a<b else (b,a)


def _cylinder(n, bottom):
    ring = _ring(n)
    low = 0. if bottom else -.5
    points = tuple((x,y,z) for y in (low,low+1.) for x,z in ring)
    faces = []
    creases = set()
    for i in range(n):
        j = (i+1)%n
        a,b = stage(i/n),stage((i+1)/n)
        faces.append(Face((i,i+n,j+n,j),((a,1.,0.),(a,0.,0.),(b,0.,0.),(b,1.,0.))))
        creases.update((_edge(i,j),_edge(i+n,j+n)))
    center = tuple(_rounded_sum(stage(x[k]*stage(1/n)) for x in ring) for k in (0,1))
    for upper in (False,True):
        ids = tuple((n if upper else 0)+i for i in (reversed(range(n)) if upper else range(n)))
        uv = tuple((stage(points[i][0]+.5),stage(.5-(1 if upper else -1)*points[i][2]),0.) for i in ids)
        fan = len(points) if n>3 else None
        if fan is not None:
            points = (*points,(center[0],low+int(upper),center[1]))
        faces.append(Face(ids,uv,1,fan))
    return Seed(points,(1,)*len(points),tuple(faces),frozenset(creases))


def _torus(major, minor, outer, inner, phase):
    ring = []
    for i in range(minor):
        s,c = sincos(stage(stage(phase/minor)+stage(i/minor)))
        ring.append((stage(stage(s*inner)-outer),stage(-c*inner),0.))
    turn = transform((1.,1.,1.,0.,stage(1/major),0.,0.,0.,0.))
    points, faces = [], []
    for i in range(major):
        points.extend(ring)
        if i+1<major:
            ring = [mesh_position(p,turn) for p in ring]
        for j in range(minor):
            n, m = (j+1)%minor,(i+1)%major
            a,b,c,d = stage(j/minor),stage((j+1)/minor),stage(i/major),stage((i+1)/major)
            faces.append(Face((i*minor+j,m*minor+j,m*minor+n,i*minor+n),
                              ((a,c,0.),(a,d,0.),(b,d,0.),(b,c,0.))))
    return Seed(tuple(points),(0,)*len(points),tuple(faces),frozenset())


def _box(flags):
    # Unit-scale six charts from the production box topology.
    import nw06_retained_geometry_recipe as geometry
    primitive = dict(kind="box",tessellation=(1,1,1),flags=flags,srt=(1.,1.,1.,0.,0.,0.,0.,0.,0.))
    positions, indices, faces, creases = [], {}, [], set()
    for keys, count in geometry.topology(primitive):
        ids, uv = [], []
        for x,y,z,side in keys[:count]:
            x,y,z=x-.5,y-.5,z-.5
            sign=1 if side&1 else -1
            if side<2:
                u,v=sign*z+.5,.5-y
            elif side<4:
                u,v=x+.5,.5-sign*z
            else:
                u,v=.5-sign*x,.5-y
            if flags&2:
                u+={4:1,1:2,5:3}.get(side,0)
            point=(x,y+.5 if flags&4 else y,z)
            if point not in indices:
                indices[point] = len(positions)
                positions.append(point)
            ids.append(indices[point])
            uv.append((u,v,0.))
        faces.append(Face(tuple(ids),tuple(uv)))
        if flags & 1:
            creases.update(_edge(a,b) for a,b in zip(ids,(*ids[1:],ids[0]),strict=True))
    return Seed(tuple(positions),(0,)*len(positions),tuple(faces),frozenset(creases))


def _subdivided(levels,outward):
    from nw06_retained_shell_wire import evaluate, topology
    positions, uvs = evaluate(levels)
    layout=topology(levels)
    corners=tuple((face[1],face[0],face[3],face[2]) if outward else face for face in layout.faces)
    faces=tuple(Face(face,tuple((*uvs[i],0.) for i in face)) for face in corners)
    return Seed(positions,(0,)*len(positions),faces,frozenset())


def seed(part):
    if part.kind=="capped_cylinder":
        return _cylinder(*part.controls)
    if part.kind=="closed_torus":
        return _torus(*part.controls)
    if part.kind=="unit_box":
        return _box(*part.controls)
    if part.kind=="subdivided_box":
        return _subdivided(*part.controls)
    from nw06_retained_prototype import PrototypeSpec, _positions, _tables
    spec = PrototypeSpec("sphere",sectors=part.controls[0],stacks=part.controls[1],uv_scale=1.)
    tables, _, caps = _tables(spec)
    positions = tuple(_positions(spec,tables,caps))
    faces=[]
    for first,count in tables["Face"]:
        aliases=tuple(tables["Corner"][i][0] for i in range(first,first+count))
        faces.append(Face(tuple(tables["Alias"][i][0] for i in aliases),((0.,0.,0.),)*count,source_aliases=aliases))
    starts=tuple(begin for begin, in tables["NormalStart"])
    fans=tuple(tuple(tables["NormalPair"][a:b]) for a,b in zip(starts,starts[1:]))
    return Seed(positions,(0,)*len(positions),tuple(faces),frozenset(),fans)


def _oriented_face_normal(points, face):
    a,b,c = (points[i] for i in (face.corners[-1],*face.corners[:2]))
    return checked_normal(a,b,c)


def _rounded_sum(values):
    result=0.
    for value in values:
        result=stage(result+value)
    return result


def _fan_uv(face):
    n=len(face.uv)
    return tuple(_rounded_sum(stage(p[i]*stage(1/n)) for p in face.uv) for i in range(3))


def corners_of(face):
    v=tuple(zip(face.corners,face.uv,strict=True))
    if face.fan is not None:
        center=(face.fan,_fan_uv(face))
        return tuple((center,a,b) for a,b in zip(v,(*v[1:],v[0]),strict=True))
    return tuple((v[0],v[i],v[i+1]) for i in range(1,len(v)-1))


def _checked_faces(geometry):
    for face in geometry.faces:
        for triangle in corners_of(face):
            checked_normal(*(geometry.points[i] for i,_ in triangle))
    return geometry


def _normalized(n):
    scale=stage(math.sqrt(dot3(n,n)))
    return tuple(stage(x/scale) for x in n)


def _crease_edges(geometry, angle):
    threshold=sincos(stage(angle*.25))[1]
    by_edge = {}
    for face in geometry.faces:
        n = _normalized(_oriented_face_normal(geometry.points,face))
        for a,b in zip(face.corners,(*face.corners[1:],face.corners[0]),strict=True):
            by_edge.setdefault(_edge(a,b),[]).append(n)
    if any(len(normals)!=2 for normals in by_edge.values()):
        raise ValueError("assembly6: nonclosed edge adjacency")
    return frozenset(key for key,(a,b) in by_edge.items() if abs(dot3(a,b))<threshold)


def apply_step(geometry, step):
    op = step.op
    if op == "position_srt":
        affine = transform(step.values)
        points = tuple(mesh_position(p,affine) if not step.mask or mask & step.mask else p
                       for p,mask in zip(geometry.points,geometry.masks,strict=True))
        return _checked_faces(replace(geometry,points=points))
    if op == "cube_select":
        center, width = step.values[:3],step.values[3:]
        masks = tuple(int(all(abs(stage(x-y))<=stage(w*.5) for x,y,w in zip(p,center,width,strict=True)))
                      for p in geometry.points)
        faces = tuple(replace(f,mask=int(all(masks[i] for i in f.corners))) for f in geometry.faces)
        return replace(geometry,masks=masks,faces=faces)
    if op == "crease_angle":
        return replace(geometry,creases=geometry.creases | _crease_edges(geometry,step.values[0]),source_fans=())
    affine = transform(step.values)
    faces = []
    for face in geometry.faces:
        if op == "cubic_uv":
            if step.mask and not face.mask & step.mask:
                faces.append(face)
                continue
            axis,side = cubic_chart(_oriented_face_normal(geometry.points,face))
            uv = tuple(cubic_uv(geometry.points[i],affine,axis,side) for i in face.corners)
        elif op == "cylindrical_uv":
            rows = (apply(geometry.points[i],affine) for i in face.corners)
            uv = tuple((cylindrical_u(x,z),-y,0.) for x,y,z in rows)
        else:
            uv = tuple(apply(p if op=="uv_srt" else geometry.points[i],affine)
                       if not step.mask or geometry.masks[i] & step.mask else p
                       for i,p in zip(face.corners,face.uv,strict=True))
        if any(abs(x)>UV_LIMIT for p in uv for x in p):
            raise ValueError("assembly6: procedural UV outside finite address domain")
        faces.append(replace(face,uv=uv))
    return replace(geometry,faces=tuple(faces))


def prefixes(srt,count):
    matrix = transform(srt)
    prefix = IDENTITY
    for i in range(count):
        yield prefix
        if i+1<count:
            prefix = compose(prefix,matrix)


def _polygon_corners(geometry):
    # Source center fans are physical triangles with independent incident
    # neighbors. Regular quads keep their original four-edge normal fan.
    rows = []
    for face in geometry.faces:
        if face.fan is None:
            rows.append(face)
        else:
            for triangle in corners_of(face):
                ids, uvs = zip(*triangle, strict=True)
                rows.append(Face(ids,uvs,face.mask))
    return rows


def corner_fans(geometry):
    """Collect source-ordered adjacent edges for each physical corner."""
    polys = _polygon_corners(geometry)
    if geometry.source_fans:
        return polys,{(i,vertex): geometry.source_fans[alias] for i,face in enumerate(polys)
                      for vertex,alias in zip(face.corners,face.source_aliases,strict=True)}
    by_edge = {}
    neighbors = {}
    for fi,face in enumerate(polys):
        for i,v in enumerate(face.corners):
            a,b = face.corners[i-1],face.corners[(i+1)%len(face.corners)]
            key = (fi,v)
            neighbors[key] = (a,b)
            by_edge.setdefault(_edge(v,b),[]).append(fi)

    forward, backward = {}, {}
    for key, (previous, next_vertex) in neighbors.items():
        f,v = key
        for other, table in ((previous,forward),(next_vertex,backward)):
            edge = _edge(v,other)
            owners=by_edge[edge]
            if len(owners)!=2:
                raise ValueError("assembly6: nonclosed or nonmanifold procedural edge")
            if len(owners)==2 and edge not in geometry.creases:
                table[key]=(owners[0] if owners[1]==f else owners[1],v)
    fans = {}
    for corner in neighbors:
        if corner in fans:
            continue
        first=corner
        seen={corner}
        while first in backward and backward[first]!=corner:
            first=backward[first]
            if first in seen:
                raise ValueError("assembly6: inconsistent reverse corner fan")
            seen.add(first)
        ordered=[first]
        while ordered[-1] in forward and forward[ordered[-1]]!=first:
            ordered.append(forward[ordered[-1]])
            if len(ordered)>len(polys):
                raise ValueError("assembly6: inconsistent directed corner fan")
        edges = tuple((b,a) for a,b in (neighbors[k] for k in ordered))
        for key in ordered:
            fans[key] = edges
    return polys,fans


def corner_normals(geometry):
    polys,fans=corner_fans(geometry)
    normals={}
    deltas={}
    for key,edges in fans.items():
        anchor=key[1],edges
        if anchor not in deltas:
            deltas[anchor]=fan_normal(geometry.points[key[1]],
                ((geometry.points[a],geometry.points[b]) for a,b in edges))
        normals[key]=deltas[anchor]
    return polys,normals


def _placed(geometry, affine):
    return _checked_faces(replace(geometry,points=tuple(mesh_position(p,affine) for p in geometry.points)))


def _static_geometries(geometry, steps):
    """Enumerate declared placements in last-repeat/earlier-input order."""
    pieces=(geometry,)
    for step in steps:
        if step.op=="repeat_srt":
            pieces=tuple(_placed(piece,affine) for affine in prefixes(step.values[:9],step.values[9])
                         for piece in pieces)
        else:
            pieces=tuple(apply_step(piece,step) for piece in pieces)
    return pieces


def prepare_part(part):
    """Return one bounded base topology and the typed placement suffix."""
    first = next((i for i,s in enumerate(part.steps) if s.op in REPEATS),len(part.steps))
    geometry = _checked_faces(seed(part))
    for step in part.steps[:first]:
        geometry = apply_step(geometry,step)
    return geometry,part.steps[first:]


def verify(assembly, *, radius=False):
    stored,bound = 0,0.
    for part in assembly.parts:
        geometry, steps = prepare_part(part)
        if steps and steps[0].op=="repeat_normal_offset":
            # Seed normals own the pre-displacement normal fan. Validate each
            # authored placement without storing a repeated runtime bank.
            faces, normals = corner_normals(geometry)
            template = tuple(corners_of(face) for face in faces)
            repeat = steps[0]
            tail = tuple(transform(step.values) for step in steps[1:])
            for k, affine in enumerate(prefixes(repeat.values[:9],repeat.values[9])):
                distance=stage(k*repeat.values[10])
                for fi, triangles in enumerate(template):
                    for triangle in triangles:
                        points=[]
                        for i,_ in triangle:
                            original=geometry.points[i]
                            offset=tuple(stage(a+stage(b*distance)) for a,b in zip(original,normals[fi,i],strict=True))
                            p=mesh_position(offset,affine)
                            for outer in tail:
                                p=mesh_position(p,outer)
                            points.append(p)
                            if radius:
                                bound=max(bound,math.hypot(*p))
                        checked_normal(*points)
            stored += sum(len(triangles) for triangles in template)
        else:
            for placed in _static_geometries(geometry,steps):
                if part.kind=="subdivided_box":
                    # The stencil source keeps its physical alias seams and
                    # emits one flat normal for each retained draw triangle.
                    _checked_faces(placed)
                else:
                    corner_normals(placed)
                if radius:
                    bound=max(bound,max(math.hypot(*p) for p in placed.points))
                stored += sum(len(corners_of(face)) for face in placed.faces)
    if stored != assembly.triangles:
        raise ValueError("assembly6: procedural geometry does not match the admitted count")
    return bound if radius else stored
