"""Geometry-specialized ordered ray intervals for finite masked film solids.

All parameters are local ray distances, including under affine leaf maps.
A branch is a convex intersection with at most one disjoint regular repeat.
Root unions merge closed branch intervals, suppressing covered/internal edges.
Unsupported shapes retain the bounded SDF path; no object names select a plan.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from functools import lru_cache
import math
import struct

import geometry_dag

MAX_LOOP = 0xfffffffe


class Indeterminate(ValueError):
    """Finite analytic progress or representation could not be established."""


class Coplanar(Indeterminate):
    """A ray can overlap a continuous face instead of crossing an isolated root."""


class UncertainSphere(Indeterminate):
    """An isolated sphere event is not numerically distinguished from a miss."""


@dataclass(frozen=True)
class Leaf:
    shape: str
    dimensions: tuple
    # Inverse author transforms, outermost first; ray direction is not normalized.
    transforms: tuple = ()
    counts: tuple = (1, 1, 1)
    spacing: tuple = (1., 1., 1.)

    @property
    def repeated(self):
        return self.counts != (1, 1, 1)

    @property
    def visits(self):
        return 1 + sum(n - 1 for n in self.counts)


@dataclass(frozen=True)
class Plan:
    branches: tuple[tuple[Leaf, ...], ...]
    holes: tuple[Leaf, ...] = ()

    @property
    def intervals(self):
        return (sum(max(leaf.visits for leaf in branch) for branch in self.branches)
                + max((leaf.visits for leaf in self.holes),default=0))

    @property
    def constant_bytes(self):
        return sum(32 + 24 * len(leaf.transforms)
                   for branch in (*self.branches,self.holes) for leaf in branch)

    @property
    def work(self):
        # Admission weights, not GPU instruction counts. Charge every clip test
        # and DDA visit whenever the stream can be re-entered, including after
        # rejected coverage. Union resolution also charges every closure pass.
        if self.holes:
            # At most the containing hole and the next disjoint hole can
            # precede the next occupied component of a convex minuend.
            base=sum(5+4*len(l.transforms) for l in self.branches[0])
            holes=sum(5+4*len(l.transforms)+8*l.visits for l in self.holes)
            return (self.intervals+1)*(12+base+2*holes)
        calls = (self.intervals + 1) * (1 if len(self.branches) == 1 else self.intervals + 2)
        return calls * sum(4 + sum(5 + len(leaf.transforms) * 4 + 8 * leaf.visits
                                   for leaf in branch) for branch in self.branches)


def compile_plans(recipes, targets, *, byte_budget):
    """Compile the supported subset without recursively expanding a geometry DAG."""
    out, extents = {}, {}
    retained=0
    children = lambda n: n["children"]
    for root in sorted(targets):
        if root in out:
            continue
        for node in geometry_dag.postorder(recipes[root], children, lambda n: n["id"]):
            key, op, p = node["id"], node["operator"].removeprefix("nw.geom."), node["parameters"]
            if key in out:
                continue
            c = [out[n["id"]] for n in node["children"]]
            result = None
            if op in ("box", "sphere"):
                dims = tuple(p["half_extents"]) if op == "box" else (p["radius"],) * 3
                result = Plan(((Leaf(op, dims),),))
                extents[key] = dims
            elif op == "repeat" and c[0] is not None and node["children"][0]["id"] in extents:
                child = c[0].branches[0][0]
                counts, spacing = tuple(p["counts"]), tuple(p["spacing"])
                # Only centered primitives strictly contained along repeated
                # axes. Nearest-cell semantics then equal the disjoint union.
                if (all(n == 1 or _resolved_cell_gap(n,h,step)
                        for n,h,step in zip(counts,child.dimensions,spacing))
                        and 1 + sum(n-1 for n in counts) < MAX_LOOP):
                    result = Plan(((Leaf(child.shape, child.dimensions, (), counts, spacing),),))
            elif op in ("translate", "scale", "rotate") and c[0] is not None and not c[0].holes:
                arg = (tuple(p["offset"]) if op == "translate" else tuple(p["scale"]) if op == "scale"
                       else ("xyz".index(p["axis"]), -math.radians(p["degrees"])))
                if c[0].constant_bytes + 24 * sum(map(len, c[0].branches)) <= byte_budget:
                    result = Plan(tuple(tuple(replace(leaf, transforms=((op, arg),) + leaf.transforms)
                                              for leaf in group) for group in c[0].branches))
            elif op == "union" and all(c) and not any(x.holes for x in c):
                if sum(x.constant_bytes for x in c) <= byte_budget:
                    result = Plan(tuple(branch for plan in c for branch in plan.branches))
            elif op == "intersection":
                if all(c) and all(len(x.branches)==1 and not x.holes for x in c):
                    if (sum(x.constant_bytes for x in c)<=byte_budget
                            and sum(leaf.repeated for x in c for leaf in x.branches[0])<=1):
                        result=Plan((tuple(leaf for x in c for leaf in x.branches[0]),))
                elif len(c)==2:
                    result=_certified_bend_clip(node["children"],c,out,byte_budget)
            elif op=="subtract" and all(c) and all(len(x.branches)==1 and not x.holes for x in c):
                a,b=(x.branches[0] for x in c)
                if not any(l.repeated for l in a) and sum(l.repeated for l in b)<=1:
                    result=Plan((a,),b)
            if result and (retained+result.constant_bytes > byte_budget or result.intervals >= MAX_LOOP):
                result = None
            if result:
                retained+=result.constant_bytes
            else:
                extents.pop(key,None)
            out[key] = result
    return {key: out[key] for key in targets if out[key] is not None}


def _certified_bend_clip(children,plans,compiled,budget):
    """Prove an XY bend is immaterial inside an origin-centered ellipsoid.

    A Z-axis bend preserves the plate coordinate Z exactly. For only this
    topology, prove that all of the clipping ellipsoid lies within the
    repeated child's original XY rectangle both before and after the bend.
    Without the containment proof the node remains on the original SDF path.
    """
    for index in (0,1):
        bent,clip=children[index],children[1-index]
        clip_plan=plans[1-index]
        angle=0.;axis=-1;transform=()
        if bent["operator"]=="nw.geom.rotate":
            info=bent["parameters"]
            if info["axis"] not in ("x","y"):continue
            axis="xyz".index(info["axis"])
            angle=-math.radians(info["degrees"])
            transform=(("rotate",(axis,angle)),)
            bent=bent["children"][0]
        if (bent["operator"]!="nw.geom.bend" or clip["operator"]!="nw.geom.scale"
                or clip["children"][0]["operator"]!="nw.geom.sphere" or not clip_plan):
            continue
        repeat=bent["children"][0]
        source=compiled[repeat["id"]]
        if repeat["operator"]!="nw.geom.repeat" or not source:continue
        leaf=source.branches[0][0]
        if leaf.shape!="box" or leaf.counts[:2]!=(1,1):continue
        world=tuple(v*clip["children"][0]["parameters"]["radius"] for v in clip["parameters"]["scale"])
        rx,ry,rz=world
        if axis==0:ry=math.hypot(ry*math.cos(angle),rz*math.sin(angle))
        if axis==1:rx=math.hypot(rx*math.cos(angle),rz*math.sin(angle))
        p=bent["parameters"];theta=abs(math.radians(p["max_degrees"]))
        if theta>math.pi/2:continue
        # A separation margin for finite authored/binary32 arithmetic,
        # not a geometric modification or a ray/coverage tolerance.
        margin=max(rx,ry,*leaf.dimensions)*2**-14
        if max(rx,ry)+margin>=leaf.dimensions[0] or ry+margin>=leaf.dimensions[1]:continue
        # Projection is a centered axis-aligned ellipse for these X/Y rotations.
        # Rotate (x,y) within the bend footprint. Its absolute Y at fixed |x|
        # is at most x*sin(a(x))+yMax(x)*cos(a(x)). Over [lo,hi], the
        # first product increases and the second decreases; bound each at
        # its opposite endpoint. This is a covering interval proof, not sampling.
        queue=[(0.,rx)]
        for _ in range(budget//32):
            if not queue:
                return Plan(((replace(leaf,transforms=transform),*clip_plan.branches[0]),))
            lo,hi=queue.pop()
            low_angle=theta*min(1.,lo/p["half_width"])
            high_angle=theta*min(1.,hi/p["half_width"])
            y=ry*math.sqrt(max(0.,1.-(lo/rx)**2))
            if hi*math.sin(high_angle)+y*math.cos(low_angle)+margin < leaf.dimensions[1]:continue
            mid=(lo+hi)*.5
            if not lo<mid<hi:break
            queue.extend(((mid,hi),(lo,mid)))
    return None


def _resolved_cell_gap(count,half_extent,spacing):
    # The shader must distinguish a face of the signed cell from the
    # primitive inside it. Check the authored and canonical binary32 gaps
    # against two ULPs at the outermost grid coordinate.
    f32=lambda x:struct.unpack("<f",struct.pack("<f",x))[0]
    h,s=f32(half_extent),f32(spacing)
    bits=struct.unpack("<I",struct.pack("<f",f32((count//2+.5)*s)))[0]
    ulp=struct.unpack("<f",struct.pack("<I",bits+1))[0]-f32((count//2+.5)*s)
    return 2*half_extent<spacing and .5*s-h>2*ulp


def _dot(a, b):
    return sum(x*y for x,y in zip(a,b,strict=True))


def _inverse(leaf, origin, ray):
    def rotate(v, axis, theta):
        a,b = ((1,2), (2,0), (0,1))[axis]
        s,c = math.sin(theta), math.cos(theta)
        r=list(v)
        r[a],r[b]=c*v[a]-s*v[b],s*v[a]+c*v[b]
        return tuple(r)
    for op, value in leaf.transforms:
        if op == "translate":
            origin = tuple(x-y for x,y in zip(origin,value,strict=True))
        elif op == "scale":
            origin = tuple(x/y for x,y in zip(origin,value,strict=True))
            ray = tuple(x/y for x,y in zip(ray,value,strict=True))
        else:
            origin,ray=rotate(origin,*value),rotate(ray,*value)
    return origin,ray


def _slabs(origin, ray, low, high):
    near, far = -math.inf, math.inf
    for o,d,a,b in zip(origin,ray,low,high,strict=True):
        if not d:
            if o < a or o > b:
                return None
        else:
            x,y = (a-o)/d,(b-o)/d
            near,far=max(near,min(x,y)),min(far,max(x,y))
    return (near,far) if near<=far else None


def _coplanar_box(origin,ray,half):
    # A ray in a box face can remain on its boundary over a continuum.
    # An interval with a strictly occupied interior does not represent it.
    return any(d==0 and abs(abs(o)-h)<=max(1.,abs(o),h)*2**-20
               for o,d,h in zip(origin,ray,half,strict=True))


def _primitive(leaf, origin, ray, *, forward_only=False):
    if not any(ray) or not all(math.isfinite(x) for x in (*origin,*ray)):
        raise Indeterminate("nonrepresentable analytic primitive ray")
    if leaf.shape == "box":
        return _slabs(origin,ray,tuple(-v for v in leaf.dimensions),leaf.dimensions)
    length = _dot(ray,ray)
    if not 2**-122<=length<math.inf:
        raise UncertainSphere("invalid analytic sphere direction")
    center = -_dot(origin,ray)/length
    # Use perpendicular projection to avoid cancelling |origin|^2 against a
    # similarly large b*b on distant nearly axial rays.
    radius=leaf.dimensions[0]
    shifted=tuple(center*x for x in ray)
    perpendicular=tuple(o+x for o,x in zip(origin,shifted,strict=True))
    gap=radius**2-_dot(perpendicular,perpendicular)
    # An axial line with one fixed coordinate at ±radius and the other
    # at zero is a true tangent without dot/square cancellation.
    stationary=[o for o,d in zip(origin,ray,strict=True) if not d]
    if len(stationary)==2 and sorted(map(abs,stationary))==[0.,radius] and math.isfinite(center):
        return center,center
    # Propagate a binary32 error bound through the projected coordinate
    # terms and the final norm. Use the perpendicular radius scale, not
    # origin²: cancellation in one coordinate does not taint unrelated
    # coordinates enough to reject otherwise decisive small-sphere rays.
    unit=2**-22
    extent=max(radius,*map(abs,origin),*map(abs,shifted))
    if not (extent<=2**60 and math.isfinite(gap)):
        raise UncertainSphere("sphere projection sign is unresolved")
    center_error=8*unit*(sum(abs(o*d) for o,d in zip(origin,ray,strict=True))/length+abs(center))
    position_error=tuple(abs(d)*center_error+4*unit*(abs(o)+abs(s))
                         for o,d,s in zip(origin,ray,shifted,strict=True))
    guard=sum((2*abs(p)+e)*e for p,e in zip(perpendicular,position_error,strict=True))
    guard+=8*unit*(radius**2+_dot(perpendicular,perpendicular))
    if not abs(gap)>guard:
        origin2=_dot(origin,origin)
        radial=_dot(origin,ray)
        # If the origin is robustly outside and squared distance is
        # already increasing, infinite-line ambiguity cannot affect a
        # search restricted to nonnegative ray distances.
        if (forward_only and origin2-radius**2>8*unit*(origin2+radius**2) and
                radial>8*unit*sum(abs(o*d) for o,d in zip(origin,ray,strict=True))):
            return None
        # A second, independent condition number uses the line's
        # perpendicular determinant: r²|d|² - |o×d|², without projection
        # division. Propagate product/subtraction error for each cross
        # component; accept its sign only outside that entire bound.
        products=tuple((origin[j]*ray[k],origin[k]*ray[j]) for j,k in ((1,2),(2,0),(0,1)))
        cross=tuple(a-b for a,b in products)
        cross_error=tuple(3*unit*(abs(a)+abs(b)) for a,b in products)
        cross2=_dot(cross,cross)
        numerator=radius**2*length-cross2
        residual_guard=sum((2*abs(x)+e)*e for x,e in zip(cross,cross_error,strict=True))
        residual_guard+=8*unit*(radius**2*length+cross2)
        if not (math.isfinite(numerator) and abs(numerator)>residual_guard):
            raise UncertainSphere("sphere projection sign is unresolved")
        gap=numerator/length
    if gap<0:
        return None
    half=math.sqrt(gap/length)
    near,far=center-half,center+half
    if not math.isfinite(near) or not math.isfinite(far) or not near<far:
        raise UncertainSphere("sphere roots are unresolved")
    return near,far


def _repeat(leaf, origin, ray, cursor, limit, clip, exclusive):
    if not any(ray) or not all(math.isfinite(x) for x in (*origin,*ray)):
        raise Indeterminate("nonrepresentable analytic repeat ray")
    nlo,nhi = tuple(-(n//2) for n in leaf.counts),tuple(n-1-n//2 for n in leaf.counts)
    low=tuple((a-.5)*s if n>1 else -h for a,s,n,h in zip(nlo,leaf.spacing,leaf.counts,leaf.dimensions))
    high=tuple((a+.5)*s if n>1 else h for a,s,n,h in zip(nhi,leaf.spacing,leaf.counts,leaf.dimensions))
    grid=_slabs(origin,ray,low,high)
    if grid is None:
        return None
    begin,end=max(grid[0],cursor,clip[0]),min(grid[1],limit,clip[1])
    if begin>end or begin>=limit:
        return None
    steps=tuple((int(d>0)-int(d<0)) if n>1 else 0 for d,n in zip(ray,leaf.counts))
    cell=[]
    for i,n in enumerate(leaf.counts):
        q=(origin[i]+begin*ray[i])/leaf.spacing[i] if n>1 else 0
        if n>1 and (abs(origin[i])+abs(begin*ray[i]))*2**-23 >= .5*leaf.spacing[i]-leaf.dimensions[i]:
            raise Indeterminate("analytic repeat cell origin is numerically unresolved")
        at=max(nlo[i],min(nhi[i],math.floor(q+.5)))
        if steps[i]<0 and q==at-.5 and at>nlo[i]:
            at-=1
        cell.append(at)
    last=-math.inf
    for _ in range(leaf.visits):
        z=tuple(o-s*a for o,s,a in zip(origin,leaf.spacing,cell))
        pair=_primitive(leaf,z,ray,forward_only=cursor>=0.)
        if pair:
            a,b=max(pair[0],clip[0]),min(pair[1],clip[1])
            if a<=b and a<limit and (b>cursor or not exclusive and b==cursor):
                if leaf.shape=="box" and _coplanar_box(z,ray,leaf.dimensions):
                    raise Coplanar("coplanar repeated box face")
                return a,b
        crossing=tuple(((a+.5*d)*s-o)/v if d else math.inf
                       for a,d,s,o,v in zip(cell,steps,leaf.spacing,origin,ray))
        advance=min(crossing)
        if advance>end or advance>=limit:
            return None
        if advance<=last:
            raise Indeterminate("analytic repeat made no representable progress")
        last=advance
        for i,v in enumerate(crossing):
            if v==advance:
                cell[i]+=steps[i]
                if not nlo[i]<=cell[i]<=nhi[i]:
                    return None
    raise Indeterminate("analytic repeat exceeded its derived visit bound")


def _branch(branch, origin, ray, cursor, limit, exclusive):
    clip=(-math.inf,math.inf)
    repeated=None
    coplanar=False
    for leaf in branch:
        o,d=_inverse(leaf,origin,ray)
        if leaf.repeated:
            repeated=(leaf,o,d)
            continue
        interval=_primitive(leaf,o,d,forward_only=cursor>=0.)
        if interval is None:
            return None
        clip=max(clip[0],interval[0]),min(clip[1],interval[1])
        if clip[0]>clip[1] or clip[0]>=limit or clip[1]<cursor:
            return None
        coplanar |= leaf.shape=="box" and _coplanar_box(o,d,leaf.dimensions)
    hit=_repeat(*repeated,cursor,limit,clip,exclusive) if repeated else (clip if clip[1]>cursor or not exclusive else None)
    if hit is not None and coplanar:
        raise Coplanar("coplanar box face")
    return hit


def _difference(plan,origin,ray,cursor,limit,exclusive):
    base=_branch(plan.branches[0],origin,ray,cursor,limit,exclusive)
    if base is None:return None
    start,edge=base
    skip=exclusive
    for _ in range(2):
        probe=max(start,cursor)
        # The base end is closed; the caller's end alone is exclusive.
        # A hole can contain a coincident base exit even when probe==edge.
        hole=_branch(plan.holes,origin,ray,probe,limit,skip)
        if hole is None or hole[0]>=edge:
            return (start,edge) if edge>cursor or not exclusive else None
        a,b=hole
        if a>=start and (a>cursor or not exclusive and a==cursor):
            return start,a
        if b>edge:return None
        start=max(start,b)
        skip=True
    # For disjoint holes the second query must have exposed a nonempty
    # occupied prefix (or a real tangent). Do not turn numerical failure into a miss.
    raise Indeterminate("disjoint subtraction did not advance to an exposed interval")


def _next(plan, origin, ray, cursor, limit, exclusive):
    if plan.holes:
        return _difference(plan,origin,ray,cursor,limit,exclusive)
    if len(plan.branches)==1:
        return _branch(plan.branches[0],origin,ray,cursor,limit,exclusive)
    branches=plan.branches
    first=min((p for b in branches if (p:=_branch(b,origin,ray,cursor,limit,exclusive)) is not None),
              default=None)
    if first is None:
        return None
    start,edge=first
    for _ in range(plan.intervals):
        if edge>=limit:
            return start,edge
        next_edge=max((q[1] for b in branches if
                       (q:=_branch(b,origin,ray,edge,limit,True)) is not None and q[0]<=edge),default=edge)
        if next_edge==edge:
            return start,edge
        edge=next_edge
    raise Indeterminate("analytic union exceeded its derived closure bound")


def intersection(plan, origin, ray, begin, end, coverage):
    """Return first accepted real entry/exit in [begin,end), or a proven miss."""
    cursor,exclusive=begin,False
    for _ in range(plan.intervals+1):
        pair=_next(plan,origin,ray,cursor,end,exclusive)
        if pair is None:
            return None
        a,b=pair
        if begin<=a<end and (not exclusive or a>cursor) and coverage(a):
            return a
        if b!=a and begin<=b<end and (not exclusive or b>cursor) and coverage(b):
            return b
        if b>=end:
            return None
        if b<cursor or exclusive and b==cursor:
            raise Indeterminate("non-increasing analytic coverage cursor")
        cursor,exclusive=b,True
    raise Indeterminate("analytic coverage exceeded its derived interval bound")


def emit(plans, fields, literal):
    """Emit the same interval plans for Common, Fallback and inline DXR."""
    rows=[]
    for key, plan in sorted(plans.items()):
        index=fields[key]
        variants=(*plan.branches,plan.holes) if plan.holes else plan.branches
        for branch_id, branch in enumerate(variants):
            lines=[f"float2 analyticBranch{index}_{branch_id}(float3 o,float3 d,float cursor,float limit,bool exclusive){{",
                   "float2 clip=float2(-ANALYTIC_INFINITY,ANALYTIC_INFINITY);bool coplanar=false;"]
            repeated=None
            for i, leaf in enumerate(branch):
                lines.append(f"precise float3 o{i}=o,d{i}=d;")
                for op,value in leaf.transforms:
                    if op=="translate":
                        lines.append(f"o{i}-={literal(value)};")
                    elif op=="scale":
                        lines.append(f"o{i}/={literal(value)};d{i}/={literal(value)};")
                    else:
                        axis,angle=value
                        lines.append(f"o{i}=rotateAxis(o{i},{axis}u,{literal(angle)});"
                                     f"d{i}=rotateAxis(d{i},{axis}u,{literal(angle)});")
                size=literal(leaf.dimensions)
                sphere="true" if leaf.shape=="sphere" else "false"
                args=f"{sphere},{size},o{i},d{i}"
                if leaf.repeated:
                    counts="int3("+",".join(map(str,leaf.counts))+")"
                    repeated=(f"float2 solved=analyticRepeat({args},{counts},{literal(leaf.spacing)},"
                              f"cursor,limit,clip,exclusive,{leaf.visits}u);")
                else:
                    lines.extend((f"float2 hit{i}=analyticPrimitive({args},cursor>=0.0);",
                                  f"if(hit{i}.x>hit{i}.y)return hit{i};",
                                  f"clip=float2(max(clip.x,hit{i}.x),min(clip.y,hit{i}.y));",
                                  "if(clip.x>clip.y || clip.x>=limit || clip.y<cursor)return ANALYTIC_MISS;"))
                    if leaf.shape=="box":
                        lines.append(f"coplanar=analyticCoplanarBox(o{i},d{i},{size}) || coplanar;")
            lines.append(repeated or "float2 solved=analyticEligible(clip,cursor,limit,exclusive)?clip:ANALYTIC_MISS;")
            lines.append("return solved.x<=solved.y && coplanar?ANALYTIC_CONTACT:solved;")
            rows.append("".join(lines)+"}")
        if plan.holes:
            rows.extend((f"float2 analyticDifference{index}(float3 o,float3 d,float cursor,float limit,bool exclusive){{",
                         f"float2 base=analyticBranch{index}_0(o,d,cursor,limit,exclusive);",
                         "if(base.x>base.y)return base;precise float start=base.x;bool skip=exclusive;",
                         "[unroll] for(uint i=0;i<2;++i){",
                         f"float2 hole=analyticBranch{index}_1(o,d,max(start,cursor),limit,skip);",
                         "if(hole.x>hole.y){if(hole.x>=2.0)return hole;return float2(start,base.y);}"
                         "if(hole.x>=base.y)return float2(start,base.y);",
                         "if(hole.x>=start && (hole.x>cursor || (!exclusive && hole.x==cursor)))return float2(start,hole.x);",
                         "if(hole.y>base.y)return ANALYTIC_MISS;start=max(start,hole.y);skip=true;}",
                         "return ANALYTIC_UNKNOWN;}"))
        elif len(plan.branches)>1:
            rows.append(f"float2 analyticUnionBranch{index}(uint branch,float3 o,float3 d,float cursor,float limit,bool exclusive){{switch(branch){{"
                        +"".join(f"case {i}u:return analyticBranch{index}_{i}(o,d,cursor,limit,exclusive);"
                                 for i in range(len(plan.branches)))+"default:return ANALYTIC_UNKNOWN;}}")
            calls=f"analyticUnionBranch{index}(i,o,d"
            rows.extend((f"float2 analyticUnion{index}(float3 o,float3 d,float cursor,float limit,bool exclusive){{",
                         "float2 first=ANALYTIC_MISS;",
                         f"[loop] for(uint i=0;i<{len(plan.branches)}u;++i){{float2 q={calls},cursor,limit,exclusive);",
                         "if(q.x>q.y){if(q.x>=2.0)return q;continue;}if(first.x>first.y || q.x<first.x)first=q;}",
                         "if(first.x>first.y)return first;precise float edge=first.y;",
                         f"[loop] for(uint c=0;c<{plan.intervals}u;++c){{",
                         "if(edge>=limit)return float2(first.x,edge);precise float nextEdge=edge;",
                         f"[loop] for(uint i=0;i<{len(plan.branches)}u;++i){{float2 q={calls},edge,limit,true);",
                         "if(q.x>q.y){if(q.x>=2.0)return q;continue;}if(q.x<=edge)nextEdge=max(nextEdge,q.y);}",
                         "if(nextEdge==edge)return float2(first.x,edge);edge=nextEdge;}return ANALYTIC_UNKNOWN;}"))
    rows.append("uint analyticIntervalBound(uint field){switch(field){")
    rows.extend(f"case {fields[key]}u:return {plan.intervals+1}u;" for key,plan in sorted(plans.items()))
    rows.append("default:return 0u;}}")
    # Keep one interval dispatcher in the lowered shader, shared by primary,
    # shadow and reflected queries. DXIL 6.0 supports scalar out parameters,
    # but not an out-of-line vector return.
    rows.append("[noinline] void analyticNextInterval(uint field,float ox,float oy,float oz,"
                "float dx,float dy,float dz,float cursor,float limit,bool exclusive,"
                "out float entry,out float leave){"
                "float3 o=float3(ox,oy,oz),d=float3(dx,dy,dz);float2 pair=ANALYTIC_UNKNOWN;switch(field){")
    for key,plan in sorted(plans.items()):
        index=fields[key]
        entry=(f"analyticDifference{index}" if plan.holes else f"analyticUnion{index}" if
               len(plan.branches)>1 else f"analyticBranch{index}_0")
        rows.append(f"case {index}u:pair={entry}(o,d,cursor,limit,exclusive);break;")
    rows.append("}entry=pair.x;leave=pair.y;}")
    return "\n".join(rows)


@dataclass(frozen=True)
class Envelope:
    leaf: Leaf
    amplitude: float
    frequency: float
    field_scale: float
    seed: int

    @property
    def work(self):
        return 48+4*len(self.leaf.transforms)

    @property
    def constant_bytes(self):
        return 56+24*len(self.leaf.transforms)


def fallback_envelope(node):
    """Necessary local band for an affine displaced box or affine torus."""
    steps=[]
    field_scale=1.
    while (op:=node["operator"].removeprefix("nw.geom.")) in ("translate","rotate","scale"):
        p=node["parameters"]
        if op=="translate":info=tuple(p["offset"])
        elif op=="rotate":info=("xyz".index(p["axis"]),-math.radians(p["degrees"]))
        else:
            info=tuple(p["scale"])
            field_scale*=min(info)
            if not 1e-12<=field_scale<=1e12:return None
        steps.append((op,info))
        node=node["children"][0]
    if op=="displace" and node["children"][0]["operator"]=="nw.geom.box":
        half=tuple(node["children"][0]["parameters"]["half_extents"])
        amplitude,frequency,seed=(node["parameters"][k] for k in ("amplitude","frequency","seed"))
    elif op=="torus":
        major,minor=(node["parameters"][k] for k in ("major_radius","minor_radius"))
        half=(major+minor,minor,major+minor)
        amplitude=frequency=0.
        seed=0
    else:
        return None
    return Envelope(Leaf(op,half,tuple(steps)),amplitude,frequency,field_scale,seed)


def envelope_interval(envelope,origin,ray,end,epsilon):
    leaf=envelope.leaf
    o,d=_inverse(leaf,origin,ray)
    guard=2**-20*max(1.,*leaf.dimensions,*map(abs,o),*(abs(x*end) for x in d))
    pad=envelope.amplitude+epsilon/envelope.field_scale+guard
    half=tuple(h+pad for h in leaf.dimensions)
    # A true SDF is 1-Lipschitz in the child metric. Each quintic axis
    # derivative is bounded by 15/8; corner interpolation is in [0,1].
    # Pull back the ray, not a worst-case spatial direction. Reuse 0.95
    # step safety and inflate the derivative for finite arithmetic.
    directional=1.00001*envelope.field_scale*(
        math.hypot(*d)+3.75*envelope.amplitude*envelope.frequency*sum(map(abs,d)))
    if not all(map(math.isfinite,(*o,*d,*half,directional))) or directional<=0:
        raise Indeterminate("fallback envelope coordinate or direction is unresolved")
    local=(envelope,o,d) if envelope.amplitude else None
    return _slabs(o,d,tuple(-v for v in half),half),directional,local


@lru_cache(maxsize=1024)
def _corner_deltas(cell,seed):
    # Same uint hash and corner order used by authored value_noise3.
    from nw13_geometry import _hash_coord
    x,y,z=cell
    corners=[_hash_coord(x+(i&1),y+((i>>1)&1),z+(i>>2),seed)*2**-32 for i in range(8)]
    return tuple(max(abs(corners[i]-corners[i+axis]) for i in range(8) if not i&axis)+2**-22
                 for axis in (1,2,4))


def local_noise_step(local,t,value):
    """Certify a larger step only within one safely identified noise cell."""
    env,o,d=local
    q=tuple((a+b*t)*env.frequency for a,b in zip(o,d,strict=True))
    if not all(math.isfinite(x) and abs(x)<2**22 for x in q):
        return 0.
    cell=tuple(math.floor(x) for x in q)
    room=math.inf
    for i in range(3):
        # Protect the current cell choice and the complete candidate
        # segment from rounded coordinates crossing a cell face.
        slack=2**-20*(max(1.,abs(o[i]),abs(d[i]*t))*env.frequency+abs(q[i])+1.)
        frac=q[i]-cell[i]
        if frac<=slack or 1.-frac<=slack:return 0.
        velocity=env.frequency*d[i]
        if velocity:
            room=min(room,((1.-frac if velocity>0 else frac)-slack)/(1.00001*abs(velocity)))
    deltas=_corner_deltas(cell,env.seed)
    lip=1.00001*env.field_scale*(math.hypot(*d)+3.75*env.amplitude*env.frequency*
                                sum(abs(axis)*delta for axis,delta in zip(d,deltas,strict=True)))
    return min(room,.95*abs(value)/lip) if 0.<lip<math.inf else 0.


def emit_envelopes(envelopes,fields,literal,frozen_rotations=()):
    rows=["[noinline] void maskedEnvelope(uint field,float ox,float oy,float oz,float dx,float dy,float dz,"
          "float rayEnd,out float entry,out float leave,out float stepScale,"
          "out float nox,out float noy,out float noz,out float ndx,out float ndy,out float ndz,"
          "out float frequency,out float noise,out float fieldScale,out uint seed){float2 pair=ANALYTIC_UNKNOWN;"
          "stepScale=0.0;nox=0.0;noy=0.0;noz=0.0;ndx=0.0;ndy=0.0;ndz=0.0;"
          "frequency=0.0;noise=0.0;fieldScale=1.0;seed=0u;switch(field){"]
    for key,envelope in sorted(envelopes.items()):
        leaf=envelope.leaf
        rows.append(f"case {fields[key]}u:{{precise float3 o=float3(ox,oy,oz),d=float3(dx,dy,dz);")
        for op,value in leaf.transforms:
            if op=="translate":rows.append(f"o-={literal(value)};")
            elif op=="scale":rows.append(f"o/={literal(value)};d/={literal(value)};")
            else:
                axis,angle=value
                if key in frozen_rotations:
                    s,c=literal(math.sin(angle)),literal(math.cos(angle))
                    rows.append(f"o=rotateFrozenField(o,{axis}u,{s},{c});d=rotateFrozenField(d,{axis}u,{s},{c});")
                else:
                    rows.append(f"o=rotateAxis(o,{axis}u,{literal(angle)});d=rotateAxis(d,{axis}u,{literal(angle)});")
        amplitude,scale=envelope.amplitude,envelope.field_scale
        noise=3.75*amplitude*envelope.frequency
        rows.extend((f"const float3 halfSize={literal(leaf.dimensions)};",
                     "precise float3 spread=max(max(abs(o),abs(d*rayEnd)),halfSize);",
                     "precise float guard=max(1.0,max(spread.x,max(spread.y,spread.z)))*9.5367431640625e-7;",
                     f"precise float3 bound=halfSize+{literal(amplitude)}+EPS/{literal(scale)}+guard;",
                     f"precise float lip=1.00001*{literal(scale)}*(length(d)+{literal(noise)}*dot(abs(d),float3(1,1,1)));",
                     "if(all(isfinite(bound)) && all(isfinite(o)) && all(isfinite(d)) && isfinite(lip) && lip>0.0){"
                     "pair=analyticSlabs(o,d,-bound,bound);stepScale=.95/lip;",
                     (f"nox=o.x;noy=o.y;noz=o.z;ndx=d.x;ndy=d.y;ndz=d.z;"
                      f"frequency={literal(envelope.frequency)};noise={literal(noise)};"
                      f"fieldScale={literal(scale)};seed={envelope.seed}u;" if amplitude else ""),
                     "}break;}"))
    rows.append("}entry=pair.x;leave=pair.y;}")
    return "\n".join(rows)
