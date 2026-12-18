"""Portable ordered-quad evaluator on the packed Common recipe."""
from dataclasses import dataclass
import math

from film_convex_runtime import _add as add, _div as div, _mul as mul, _sub as sub, f32
from film_quad_fracture import DOMAIN, HIT_PAD, MAX_REACH, NONE, RADIAL_VERSION
from film_quad_source import TAU, sincos as source_sincos
from nw06_retained_geometry_wire import GRADIENTS, permutation


def vadd(a, b):
    return tuple(add(x,y) for x,y in zip(a,b,strict=True))


def vsub(a, b):
    return tuple(sub(x,y) for x,y in zip(a,b,strict=True))


def scale(a, b):
    return tuple(mul(x,b) for x in a)


def dot(a,b):
    x,y,z = (mul(x,y) for x,y in zip(a,b,strict=True))
    return add(add(x,y),z)


def unit(v, fallback):
    square = dot(v,v)
    return fallback if square<1e-20 else tuple(div(x,f32(math.sqrt(square))) for x in v)


def face(a,b,c):
    x,y = vsub(b,a),vsub(c,a)
    n = tuple(sub(mul(x[i],y[j]),mul(x[j],y[i])) for i,j in ((1,2),(2,0),(0,1)))
    return unit(n,(1.,0.,0.))


def affine(row, p, position=True):
    return tuple(add(dot(row[i:i+3],p),row[i+3] if position else 0) for i in (0,4,8))


def noise(p):
    cells = tuple(math.floor(x) for x in p)
    f = tuple(sub(x,i) for x,i in zip(p,cells,strict=True))
    fade = tuple(min(1.,max(0.,mul(mul(mul(x,x),x),add(10,mul(x,sub(mul(6,x),15)))))) for x in f)
    x,y,z = (i&255 for i in cells)
    table = permutation()
    value = (0.,0.,0.)
    for k in range(8):
        dx,dy,dz = k&1,(k>>1)&1,k>>2
        g = GRADIENTS[table[table[table[x+dx]+y+dy]+z+dz]&15]
        w = tuple(s if step else sub(1.,s) for s,step in zip(fade,(dx,dy,dz),strict=True))
        value = vadd(value,scale(g,mul(mul(w[0],w[1]),w[2])))
    return value


def point(placement, packed):
    bits = placement[3]
    tess = placement[4:7]
    before, after = placement[12:24],placement[24:36]
    center,half,frequency,amplitude = (placement[i:i+3] for i in (36,39,42,45))
    coordinates = (packed&1023,(packed>>10)&1023,packed>>20)
    q = tuple(sub(div(v,n),.5) for v,n in zip(coordinates,tess,strict=True))
    if not bits&1:
        q = q[0],0.,q[2]
    if placement[10] == 1:
        q = sub(.5,div(tess[0]-coordinates[0],tess[0])),q[1],q[2]
    p = affine(before,q)
    if any(amplitude) and all(abs(v)<=h for v,h in zip(vsub(p,center),half,strict=True)):
        distorted = noise(tuple(mul(a,b) for a,b in zip(p,frequency,strict=True)))
        p = vadd(p,tuple(mul(a,b) for a,b in zip(distorted,amplitude,strict=True)))
    return affine(after,p),p,q


def texcoord(placement, side, p, lattice):
    flags,bits = placement[8],placement[3]
    transform = placement[48+12*side:60+12*side]
    if bits&4:
        return affine(transform,p)[:2]
    x,y,z = lattice
    sx,sy,sz = placement[133:136]
    if not bits&1:
        uv = (add(x,.5) if side==0 else sub(.5,x),sub(.5,z),0.)
    else:
        sign = 1 if side&1 else -1
        if side<2:
            u,v = mul(add(mul(sign,z),.5),sz),mul(sub(.5,y),sy)
        elif side<4:
            u,v = mul(add(x,.5),sx),mul(sub(.5,mul(sign,z)),sz)
        else:
            u,v = mul(sub(.5,mul(sign,x)),sx),mul(sub(.5,y),sy)
        if flags&2:
            u=add(u,{4:sz,1:add(sz,sx),5:add(mul(2,sz),sx)}.get(side,0.))
        uv = u,v,0.
    return affine(transform,uv)[:2]


def draws(state, rank):
    multiplier,increment = 0x343fd,0x269ec3
    skip = rank*14
    while skip:
        if skip&1:
            state = (multiplier*state+increment)&NONE
        increment = (multiplier*increment+increment)&NONE
        multiplier = multiplier*multiplier&NONE
        skip >>= 1
    for _ in range(7):
        a = (state*0x343fd+0x269ec3)&NONE
        state = (a*0x343fd+0x269ec3)&NONE
        yield mul((state>>10)&0xffff | (a<<6)&0x3fff0000,2**-30)


def euler(p,s,c):
    x = p[0],sub(mul(c[0],p[1]),mul(s[0],p[2])),add(mul(s[0],p[1]),mul(c[0],p[2]))
    y = add(mul(c[1],x[0]),mul(s[1],x[2])),x[1],sub(mul(c[1],x[2]),mul(s[1],x[0]))
    return sub(mul(c[2],y[0]),mul(s[2],y[1])),add(mul(s[2],y[0]),mul(c[2],y[1])),y[2]


@dataclass(frozen=True)
class Vertex:
    position: tuple
    normal: tuple
    uv: tuple


@dataclass(frozen=True)
class PreparedRank:
    reflected: bool
    vertices: tuple
    elapsed: float


def radial_clock(phase, motion, offset):
    """The job input and the per-rank elapsed time have distinct lower clamps."""
    raw = add(mul(phase, motion[7]), motion[8])
    return raw, max(0., add(max(0., raw), offset))


def radial_pose(center, motion, phase, release, seed, index):
    from film_quad_radial_math import IDENTITY, compose, euler as rotation

    _, elapsed = radial_clock(phase, motion, release)
    vx, vy, vz, _, rz, ry, rx = draws(seed, index)
    velocity = tuple(mul(sub(mul(2., u), 1.), motion[14]) for u in (vx, vy, vz))
    rates = tuple(mul(sub(mul(2., u), 1.), rate) for u, rate in
                  zip((rx, ry, rz), motion[11:14], strict=True))
    axes = rotation(tuple(mul(mul(rate, TAU), elapsed) for rate in rates))
    x, y, z = vadd(center, scale(velocity, elapsed))
    travel = (x, add(y, mul(motion[18], mul(elapsed, elapsed))), z)
    bone = compose((IDENTITY, tuple(-v for v in center)), (axes, travel))
    return elapsed, axes, bone


def _prepare_radial(recipe, phase):
    from film_quad_radial_math import SIDES, back_points, normals, pivot, transform, vector

    output = []
    for rank, row in enumerate(recipe.ranks):
        place = recipe.placements[row[0]]
        group = recipe.groups[place[0]]
        motion = group[4:23]
        records = [recipe.binds[i] for i in row[4:8]]
        front = tuple(r[2:5] for r in records)
        uv = tuple(r[5:7] for r in records)
        fan = tuple((0., r[7], 0.) for r in records)
        center = pivot(front)
        points = front + back_points(front, fan, center, motion)
        elapsed, axes, bone = radial_pose(center, motion, phase, recipe.releases[rank][1],
                                          group[2], row[1])
        outer = place[120:132]
        posed = [affine(outer, transform(bone, p)) for p in points]
        ids = (*range(8), *(v for polygon in SIDES for v in polygon))
        vertices = tuple(Vertex(posed[i], affine(outer, vector(axes, n), False), uv[i % 4])
                         for i, n in zip(ids, normals(points), strict=True))
        output.append(PreparedRank(False, vertices, elapsed))
    return tuple(output)


def prepare(recipe, action):
    """One bounded preparation per action tick, sharing unposed input normals."""
    if recipe.version == RADIAL_VERSION:
        if type(action) is not int or action < 0:
            raise ValueError("radial preparation requires nonnegative integer ticks")
        return _prepare_radial(recipe, div(min(action, recipe.duration), recipe.duration))
    action = min(action,recipe.duration)
    inputs = []
    for row in recipe.ranks:
        pl = recipe.placements[row[0]]
        points = tuple(point(pl,c) for c in row[4:8])
        front = tuple(p[0] for p in points)
        uv = tuple(texcoord(pl,row[2],p,q) for _,p,q in points)
        inputs.append((front,uv,face(*front[:3])))
    output = []
    for rank,row in enumerate(recipe.ranks):
        pl = recipe.placements[row[0]]
        seed,ticks = recipe.groups[pl[0]][2:4]
        motion = recipe.groups[pl[0]][4:23]
        front,uv,fa = inputs[rank]
        center = scale(vadd(vadd(vadd(front[0],front[1]),front[2]),front[3]),.25)
        bn = []
        for corner in range(4):
            combined = (0.,0.,0.)
            for adjacent in row[8+4*corner:12+4*corner]:
                if adjacent==NONE:
                    break
                combined = vadd(combined,inputs[adjacent][2])
            bn.append(unit(combined,(1.,0.,0.)))
        back = tuple(vsub(vadd(center,scale(vsub(p,center),sub(1,motion[3]))),scale(n,motion[2]))
                     for p,n in zip(front,bn,strict=True))
        fb = face(front[0],front[2],front[3])
        ba,bb = face(back[2],back[1],back[0]),face(back[3],back[2],back[0])
        fn,bn = tuple((unit(vadd(a,b),(1.,0.,0.)),a,unit(vadd(a,b),(1.,0.,0.)),b) for a,b in ((fa,fb),(ba,bb)))
        speed_x,speed_y,speed_z,delay_draw,rz,ry,rx = draws(seed,row[1])
        time = add(motion[0],mul(motion[1],div(action,ticks)))
        angular = tuple(mul(sub(mul(2,r),1),v) for r,v in zip((rx,ry,rz),motion[11:14],strict=True))
        if recipe.releases:
            scene_time=add(mul(time,motion[7]),motion[8])
            time=add(mul(scene_time,motion[9]),motion[10])
            enabled,offset = recipe.releases[rank]
            elapsed = max(0.,add(time,offset)) if enabled else 0.
            rates = tuple(mul(mul(rate,TAU),elapsed) for rate in angular)
            s,c = zip(*(source_sincos(rate) for rate in rates),strict=True)
            gravity = mul(motion[18],mul(elapsed,elapsed))
        else:
            separation = vsub(center,motion[4:7])
            delay = add(add(motion[10],mul(motion[7],math.pow(dot(separation,separation),motion[8]))),
                        mul(motion[9],delay_draw))
            elapsed = max(0.,sub(time,delay))
            rates = tuple(mul(mul(rate,elapsed),math.tau) for rate in angular)
            s,c = tuple(f32(math.sin(a)) for a in rates),tuple(f32(math.cos(a)) for a in rates)
            gravity = mul(mul(motion[18],elapsed),elapsed)
        velocity = vadd(tuple(mul(sub(mul(2,r),1),v) for r,v in zip((speed_x,speed_y,speed_z),motion[14:17],strict=True)),
                        scale(fa,motion[17]))
        pose = vadd(center,scale(velocity,elapsed))
        pose = pose[0],add(pose[1],gravity),pose[2]
        outer = pl[120:132]
        def transform_point(p):
            return affine(outer,vadd(pose,euler(vsub(p,center),s,c)))
        def transform_normal(n):
            return tuple(div(v,pl[132]) for v in affine(outer,euler(n,s,c),False))
        fp,bp = tuple(map(transform_point,front)),tuple(map(transform_point,back))
        vertices = [Vertex(p,transform_normal(n),t) for p,n,t in zip((*fp,*bp),(*fn,*bn),(*uv,*uv),strict=True)]
        for a in range(4):
            b = (a+1)&3
            normal = transform_normal(face(back[a],back[b],front[b]))
            vertices.extend(Vertex(p,normal,t) for p,t in zip((bp[a],bp[b],fp[b],fp[a]),(uv[a],uv[b],uv[b],uv[a]),strict=True))
        output.append(PreparedRank(bool(pl[3]&8),tuple(vertices),elapsed))
    return tuple(output)


TRIANGLES = ((0,1,2),(0,2,3),(6,5,4),(7,6,4),
             *((i,i+a,i+b) for i in (8,12,16,20) for a,b in ((1,2),(2,3))))


TRIANGULAR_PRISM = ((0, 1, 2), (5, 4, 3),
                    *((i, i+a, i+b) for i in (6, 10, 14) for a, b in ((1, 2), (2, 3))))


def prism_triangles(rank):
    """Select a prepared layout only. Packed quad recipes still emit 24 vertices."""
    if len(rank.vertices) == 24:
        return TRIANGLES
    if len(rank.vertices) == 18:
        return TRIANGULAR_PRISM
    raise ValueError("invalid prepared prism layout")


@dataclass(frozen=True)
class Hit:
    distance: float
    ordinal: int
    position: tuple
    normal: tuple
    uv: tuple


def intersect(rank, origin, ray, begin, end, *, occlusion=False):
    origin,ray=tuple(map(f32,origin)),tuple(map(f32,ray))
    begin,end=f32(begin),f32(end)
    axis=max(range(3),key=lambda j:abs(ray[j]))
    d=ray[axis]
    if not (all(abs(x)<=DOMAIN for x in origin) and all(abs(x)<=2 for x in ray)
            and abs(d)>=.5 and 0<=begin<end<=MAX_REACH):
        return None
    x,y=(axis+1)%3,(axis+2)%3
    shear=div(ray[x],d),div(ray[y],d)
    reciprocal=div(1,d)
    reverse=(d<0)!= (not rank.reflected)
    winner=None
    for ordinal,ids in enumerate(prism_triangles(rank)):
        vertices=tuple(rank.vertices[i] for i in ids)
        corners=tuple(vsub(v.position,origin) for v in vertices)
        p,q,r=((sub(v[x],mul(v[axis],shear[0])),sub(v[y],mul(v[axis],shear[1]))) for v in corners)
        edges=tuple(sub(mul(a[0],b[1]),mul(a[1],b[0])) for a,b in ((q,r),(r,p),(p,q)))
        if reverse:
            edges=tuple(-e for e in edges)
        determinant=add(add(edges[0],edges[1]),edges[2])
        if min(edges)<0 or not determinant>=2**-100:
            continue
        w=tuple(div(e,determinant) for e in edges)
        distance=mul(dot(w,tuple(v[axis] for v in corners)),reciprocal)
        if not begin<=distance<end or (winner is not None and distance>=winner[0]):
            continue
        position=vadd(origin,scale(ray,distance))
        if any(not sub(min(v.position[j] for v in vertices),HIT_PAD)<=p<=
                   add(max(v.position[j] for v in vertices),HIT_PAD) for j,p in enumerate(position)):
            continue
        winner=distance,ordinal,position,vertices,w
        if occlusion:
            break
    if winner is None:
        return None
    distance,ordinal,position,vertices,w=winner
    n=tuple(dot(w,column) for column in zip(*(v.normal for v in vertices),strict=True))
    uv=tuple(dot(w,column) for column in zip(*(v.uv for v in vertices),strict=True))
    return Hit(distance,ordinal,position,unit(n,(0.,0.,0.)),uv)
