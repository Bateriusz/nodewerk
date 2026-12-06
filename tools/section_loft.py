"""One closed, capped solid with a C1 elliptical section profile along local Y.

Station rows are [y,cx,cz,rx,rz]. Radius and center curves share the same
piecewise monotone cubic Bézier interpolation in Python and generated HLSL.
See docs/section-loft.md for the signed field and conservative step bound.
"""
from __future__ import annotations

import bisect
from dataclasses import dataclass
import functools
import json
import math
import struct

OP = "nw.geom.section_loft"
DEFAULT = "[[-1,0,0,1,1],[1,0,0,1,1]]"


def f32(value):
    return struct.unpack("<f", struct.pack("<f", value))[0]


def number(v):
    if type(v) not in (int,float) or not -1e6 <= v <= 1e6:
        raise ValueError("loft station coordinates and radii must be finite numbers in [-1e6,1e6]")
    return f32(v)


def mix(a, b, t):
    return tuple(x+(y-x)*t for x,y in zip(a,b))


def ellipse_distance(x,z,rx,rz):
    """Signed Euclidean distance to one ellipse; the closest point lies in the same quadrant.

    For major/minor axes a,b solve using mu=lambda+b*b so the minor-axis
    singularity is never crossed. Axis/center/circle cases have exact limits.
    """
    if rx<rz: x,z,rx,rz=z,x,rz,rx
    x,z=abs(x),abs(z);a,b=rx,rz
    if a==b:return math.hypot(x,z)-a
    if not x:return z-b
    delta=(a-b)*(a+b);ax=a*x;bz=b*z
    if not bz:
        c=min(1.,ax/delta);sn=math.sqrt(max(0.,(1.-c)*(1.+c)))
    else:
        lo=max(bz,ax-delta);hi=ax+bz
        for _ in range(28):
            mid=math.sqrt(lo)*math.sqrt(hi) if hi>4*lo else lo+(hi-lo)*.5
            if mid==lo or mid==hi:break
            c=ax/(mid+delta);sn=bz/mid
            if c*c+sn*sn>1:lo=mid
            else:hi=mid
        mid=lo+(hi-lo)*.5;c=ax/(mid+delta);sn=bz/mid
        mag=math.hypot(c,sn);c/=mag;sn/=mag
    dist=math.hypot(x-a*c,z-b*sn)
    return -dist if math.hypot(x/a,z/b)<1 else dist


ELLIPSE_HLSL = """
float nwSectionEllipseDistance(float2 v,float2 radii) {
    if(radii.x<radii.y){radii=radii.yx;v=v.yx;}
    v=abs(v); float a=radii.x,b=radii.y,x=v.x,z=v.y;
    if(a==b)return length(v)-a;
    if(x==0)return z-b;
    precise float delta=(a-b)*(a+b);
    float ax=a*x,bz=b*z;float2 uv;
    if(bz==0){uv.x=min(1.0,ax/delta);uv.y=sqrt(max(0.0,(1-uv.x)*(1+uv.x)));}
    else {
        float lo=max(bz,ax-delta),hi=ax+bz;
        [loop] for(uint j=0;j<28;++j){
            precise float mid=hi>4*lo?sqrt(lo)*sqrt(hi):lo+0.5*(hi-lo);
            if(mid==lo||mid==hi)break;
            float2 u=float2(ax/(mid+delta),bz/mid);
            if(dot(u,u)>1)lo=mid;else hi=mid;
        }
        float mid=lo+0.5*(hi-lo);
        uv=normalize(float2(ax/(mid+delta),bz/mid));
    }
    precise float2 diff=v-radii*uv;
    float d=length(diff);
    return length(v/radii)<1?-d:d;
}
""".strip()


@dataclass(frozen=True)
class Profile:
    knots: tuple
    segments: tuple
    minimum: tuple
    maximum: tuple
    rmin: float
    rmax: float
    lip: float

    @property
    def work(self):
        # A balanced interval lookup and three vector levels of de Casteljau,
        # ellipse and conservative exterior distance. No per-pixel station walk.
        return 20 + 28*7 + (len(self.segments)-1).bit_length()

    @property
    def memory(self):
        # Interval endpoints and four float4 coefficients per segment.
        return 72*len(self.segments)

    def _local(self,y):
        i=max(0,min(len(self.segments)-1,bisect.bisect_right(self.knots,y)-1))
        a,b,left,right=self.segments[i];y0,y1=self.knots[i:i+2];dy=y1-y0
        # Always interpolate away from the nearer endpoint. The four control
        # vectors are two *source stations* and their shared metric tangents.
        backwards=y-y0>y1-y;t=min(1.,max(0.,((y1-y) if backwards else (y-y0))/dy))
        if backwards:a,b,left,right=b,a,right,left;dy=-dy
        h=t*t*(3-2*t);l=t*(1-t)*(1-t)*dy;r=-t*t*(1-t)*dy
        return a,tuple((end-start)*h+dl*l+dr*r for start,end,dl,dr in zip(a,b,left,right))

    def at(self,y):
        a,b=self._local(y)
        return tuple(v+d for v,d in zip(a,b))

    def field(self,p):
        x,y,z=p;a,d=self._local(y)
        v=ellipse_distance((x-a[0])-d[0],(z-a[1])-d[1],a[2]+d[2],a[3]+d[3])
        return max(v,self.knots[0]-y,y-self.knots[-1])

    def bounds(self,level):
        level=max(0.,level)
        return ((self.minimum[0]-self.maximum[2]-level,self.knots[0]-level,
                 self.minimum[1]-self.maximum[3]-level),
                (self.maximum[0]+self.maximum[2]+level,self.knots[-1]+level,
                 self.maximum[1]+self.maximum[3]+level))

    def hlsl(self,n):
        def choose(lo,hi):
            if hi-lo>1:
                mid=(lo+hi)//2
                return f"if(p.y<{n(self.knots[mid])}){{{choose(lo,mid)}}}else{{{choose(mid,hi)}}}"
            k0,k1=self.knots[lo:lo+2]
            a,b,left,right=map(n,self.segments[lo])
            return (f"float d0=p.y-{n(k0)},d1={n(k1)}-p.y,dy={n(k1-k0)};"
                    f"float4 a={a},b={b},m0={left},m1={right};"
                    "bool rev=d0>d1;float t=saturate((rev?d1:d0)/dy),v=1-t;"
                    "anchor=rev?b:a;float4 end=rev?a:b,l=rev?m1:m0,r=rev?m0:m1;"
                    "dy=rev?-dy:dy;"
                    "s=(end-anchor)*(t*t*(3-2*t))+l*(t*v*v*dy)-r*(t*t*v*dy);")

        return ("float4 anchor;precise float4 s;"+choose(0,len(self.segments))+
                "precise float2 radialPoint=(p.xz-anchor.xy)-s.xy;"
                "return max(nwSectionEllipseDistance(radialPoint,anchor.zw+s.zw),"
                f"max({n(self.knots[0])}-p.y,p.y-{n(self.knots[-1])}));").replace("--","- -")


def profile(params):
    raw=params.get("sections")
    if set(params)!={"sections"} or not isinstance(raw,str):
        raise ValueError("loft expects exactly the editable JSON string 'sections'")
    return parse(raw)


@functools.lru_cache(maxsize=32)
def parse(raw):
    try:
        table=json.loads(raw)
    except (ValueError,RecursionError) as exc:
        raise ValueError("loft sections must be a JSON array of station rows") from exc
    if not isinstance(table,list) or len(table)<2:
        raise ValueError("loft needs two or more closed elliptical sections")
    rows=[]
    for row in table:
        if not isinstance(row,list) or len(row)!=5:
            raise ValueError("loft row must be [y,cx,cz,rx,rz]")
        y,cx,cz,rx,rz=map(number,row)
        if min(rx,rz)<1e-6 or (rows and y<=rows[-1][0]):
            raise ValueError("loft stations must increase after float32 conversion and have strictly positive radii")
        # Axis endpoints and station intervals must remain distinguishable in shader arithmetic.
        if not (f32(cx-rx)<cx<f32(cx+rx) and f32(cz-rz)<cz<f32(cz+rz)):
            raise ValueError("loft radius is unresolvable at its float32 station center")
        if rows and y-rows[-1][0]<2.0**-126:
            raise ValueError("loft station interval is subnormal in portable float32")
        rows.append((y,cx,cz,rx,rz))
    ys=tuple(row[0] for row in rows);points=tuple(row[1:] for row in rows)
    slopes=[tuple((v-u)/(yb-ya) for u,v in zip(a,b)) for ya,yb,a,b in zip(ys,ys[1:],points,points[1:])]
    if any(not math.isfinite(q) or abs(q)>1.e12 for row in slopes for q in row):
        raise ValueError("loft slopes exceed the portable finite field bound")
    # One shared tangent per station. A metric-aware minmod tangent preserves
    # monotonicity even when the axial station distances differ.
    derivatives=[(0.,)*4]
    for a,b in zip(slopes,slopes[1:]):
        derivatives.append(tuple(math.copysign(min(abs(u),abs(v)),u) if u*v>0 else 0. for u,v in zip(a,b)))
    derivatives.append((0.,)*4)
    segments=[];vertical=0.
    for i,secant in enumerate(slopes):
        dy=ys[i+1]-ys[i]
        a,d=points[i:i+2]
        m0,m1=[tuple(map(f32,v)) for v in derivatives[i:i+2]]
        segments.append((a,d,m0,m1))
        # Quadratic Bézier controls of the metric derivative of this cubic.
        mid=tuple(3*(dv-av)/dy-start-end for av,dv,start,end in zip(a,d,m0,m1))
        for s in (m0,mid,m1):
            vertical=max(vertical,math.hypot(*s[:2])+max(map(abs,s[2:])))
    lower=tuple(map(min,zip(*points)));upper=tuple(map(max,zip(*points)))
    lip=math.hypot(1.,vertical)*(1.+2e-6)
    if not math.isfinite(lip) or lip>1.e12:
        raise ValueError("loft slopes exceed the portable finite field bound")
    return Profile(ys,tuple(segments),lower,upper,min(lower[2:]),max(upper[2:]),lip)

def storage_error(profile):
    """Absolute coordinate round-off envelope (length units, not an arbitrary size/radius cap).

    Binary32 input rounding, subtraction, the three relative Hermite terms and
    their derivative-amplified Y input. This is a conservative frame-admission
    envelope, not a generic promise about marching iterations or all geometry.
    """
    u=2.**-24
    worst=0.
    for i,(a,b,m0,m1) in enumerate(profile.segments):
        y0,y1=profile.knots[i:i+2];dy=y1-y0
        # The cubic derivative is a convex combination of these 3 vectors.
        derivative=[m0,tuple(3*(e-s)/dy-l-r for s,e,l,r in zip(a,b,m0,m1)),m1]
        rate=max(math.hypot(*v[:2])+max(abs(x) for x in v[2:]) for v in derivative)
        # 2u covers the transform-local point and slab/p-coordinate input. For
        # float Hermite expression (~12 dependent elementary operations), 16u
        # covers a unit-scale term, including products and the final additions.
        magnitude=max(abs(x) for x in (*a,*b))
        change=max(abs(e-s)+dy*(abs(l)+abs(r)) for s,e,l,r in zip(a,b,m0,m1))
        err=u*(4*max(magnitude,abs(y0),abs(y1))+16*change+rate*(4*max(abs(y0),abs(y1))+16*dy))
        worst=max(worst,err)
    return worst


def _axis_scale_range(obj):
    """Bound the *real shader lerp*, not just its authoring keys.

    Orthogonal rotations have spectral norm one; for a TRS chain its maximum
    inverse magnification is bounded by the product of reciprocal minimum
    scale magnitudes. Crossing zero anywhere cannot satisfy this contract.
    """
    from film_wire_numeric import scale_segment_bounds
    tr=obj.get('transform',{})
    tracks=[t for t in obj.get('tracks',[]) if t.get('channel')=='transform.scale']
    if not tracks:
        vals=[abs(f32(float(v))) for v in tr.get('scale',(1,1,1))]
        return min(vals),max(vals)
    keys=tracks[0]['keys']
    values=[tuple(f32(float(x)) for x in k['value']) for k in keys]
    lo=min(abs(v) for row in values for v in row);hi=max(abs(v) for row in values for v in row)
    for i,(k,nxt,a,b) in enumerate(zip(keys,keys[1:],values,values[1:]),start=1):
        duration=nxt['tick']-k['tick']
        mode=nxt.get('interpolation','linear')
        if duration<=0 or mode=='step':continue
        # The right-hand key selects the interpolation; only the terminal
        # control is fetched directly instead of evaluating the preceding lerp.
        last=duration-int(i==len(keys)-1)
        for left,right in zip(a,b):
            l,r=scale_segment_bounds(left,right,duration,last,mode=='smoothstep')
            lo=min(lo,0 if l<=0<=r else min(abs(l),abs(r)));hi=max(hi,abs(l),abs(r))
    return lo,hi


def _ray_frame(obj,indexed,memo):
    """World magnification, frame origin and inverse displacement/norm envelopes."""
    parents=[];visited=set();p=obj
    while p is not None and p['id'] not in memo:
        if p['id'] in visited:raise ValueError('cyclic section object hierarchy')
        visited.add(p['id']);parents.append(p)
        p=indexed.get(p.get('parent')) if p.get('parent') is not None else None
    scale,at,inv,bias=memo[p['id']] if p is not None else (1.,0.,1.,0.)
    for parent in reversed(parents):
        lo,hi=_axis_scale_range(parent)
        motion=[parent.get('transform',{}).get('position',(0.,0.,0.))]
        motion.extend(k['value'] for t in parent.get('tracks',[]) if t.get('channel')=='transform.position' for k in t['keys'])
        pos=max(math.hypot(*v) for v in motion)
        if not (math.isfinite(hi) and 0<lo<=hi):raise ValueError('section precision exceeds the selected hit epsilon under a singular scale interval')
        at+=scale*pos;scale*=hi;inv/=lo;bias=(bias+pos)/lo
        memo[parent['id']]=scale,at,inv,bias
    return scale,at,inv,bias


def prepare_scene(recipes,scene,epsilon,max_distance=None):
    """Numerical normalization of a direct standalone section solid; source nodes stay editable.

    When an unsafe offset belongs only to directly rendered translation-only
    leaves, move it out of the evaluated field into the existing object
    transform in compiler precision, before any f32 scene buffers exist.
    Ancestor transforms still apply unchanged. Never move a parent or a CSG/
    deformation input behind the user's back. Refuse genuine residual loss.
    """
    if not any(r['operator']==OP for r in recipes.values()):return
    if not math.isfinite(epsilon) or epsilon<=0:raise ValueError('invalid section hit tolerance')
    if not isinstance(scene,dict) or not isinstance(scene.get('objects'),list) or not all(isinstance(o,dict) for o in scene['objects']):
        raise ValueError('invalid section scene objects')
    # Reserve 7/8 of the selected hit threshold for actual geometry distance;
    # errors consuming multiple normal-stencil samples cannot be papered over.
    allowance=epsilon/8
    objects=scene['objects'];parents={o.get('parent') for o in objects}
    raw={n:r for n,r in recipes.items() if r['operator']==OP}
    users={k:[] for k in raw}
    # One DAG pass: avoid expanding linked geometry repeatedly.
    by_root={}
    for o in objects:
        g=o.get('geometry')
        if g not in by_root:
            seen=set();todo=[recipes[g]] if g in recipes else []
            while todo:
                r=todo.pop();key=r['id']
                if key not in seen:
                    seen.add(key);todo.extend(r['children'])
            by_root[g]=seen.intersection(raw)
        for n in by_root[g]:users[n].append(o)
    for n,instances in users.items():
        if not instances:continue
        r=raw[n];p=profile(r['parameters'])
        if storage_error(p)<=allowance:continue
        why=f"{n}: section precision exceeds the selected hit epsilon; center the editable stations in object space or divide a long profile into shorter local pieces"
        # Moving an attached parent would move its children; time-varying R/S
        # would require a time-varying correction. These cases are not folded.
        for o in instances:
            tr=o.get('transform',{})
            if (o['geometry']!=n or o['id'] in parents or any(tr.get('rotation',(0,0,0)))
                    or tuple(tr.get('scale',(1,1,1)))!=(1,1,1)
                    or any(t.get('channel') not in ('transform.position',) for t in o.get('tracks',[]))):
                raise ValueError(why)
        pivot=[f32((p.minimum[0]+p.maximum[0])/2),f32((p.knots[0]+p.knots[-1])/2),f32((p.minimum[1]+p.maximum[1])/2)]
        rows=[[f32(y-pivot[1]),f32(cx-pivot[0]),f32(cz-pivot[2]),rx,rz]
              for y,(cx,cz,rx,rz) in zip(p.knots,[v[0] for v in p.segments]+[p.segments[-1][1]])]
        text=json.dumps(rows,separators=(',',':'))
        localized=parse(text)
        if storage_error(localized)>allowance:raise ValueError(why)
        r['parameters']={'sections':text}
        for o in instances:
            tr=o.setdefault('transform',{})
            def move(pos):
                if not isinstance(pos,(list,tuple)) or len(pos)!=3 or any(type(v) not in (float,int) or not math.isfinite(v) for v in pos):
                    raise ValueError('invalid section object translation')
                result=[math.fsum((v,shift)) for v,shift in zip(pos,pivot)]
                if 2*2.**-24*max(map(abs,result))>allowance:raise ValueError(why)
                return result
            tr['position']=move(tr.get('position',[0,0,0]))
            for track in o.get('tracks',[]):
                for key in track['keys']:key['value']=move(key['value'])
    # A CSG transform around an otherwise small leaf can also force the marcher
    # to form absolute, coarse p coordinates before field evaluation. Check all
    # *actually used* roots/reachable operands, not an unused aggregate library.
    from nw13_geometry import bounds_node, field_lipschitz
    from geometry_dag import postorder
    indexed={o.get('id'):o for o in objects}
    checked_transforms=set()
    # Traverse only ancestors that really contain the leaf. Unrelated stock
    # geometry is not subject to this operator's precision contract.
    box_cache={};contains={};frames={};root_shape={}
    for o in objects:
        g=o.get('geometry')
        if not by_root.get(g):continue
        parent=o
        while parent is not None and parent.get('id') not in checked_transforms:
            checked_transforms.add(parent.get('id'))
            positions=[parent.get('transform',{}).get('position',(0,0,0))]
            positions.extend(k['value'] for t in parent.get('tracks',[]) if t['channel']=='transform.position' for k in t['keys'])
            if any(2*2.**-24*max(map(abs,v))>allowance for v in positions):
                raise ValueError(f"{g}: section precision exceeds the selected hit epsilon in its transform hierarchy; center the editable object transforms")
            parent=indexed.get(parent.get('parent')) if parent.get('parent') is not None else None
        for r in postorder(recipes[g],lambda n:n['children'],lambda n:n['id']):
            key=r['id']
            if key not in contains:contains[key]=key in raw or any(contains[c['id']] for c in r['children'])
            if not contains[key]:continue
            if key not in box_cache:
                b=bounds_node(r);box_cache[key]=2*2.**-24*max(map(abs,(*b.minimum,*b.maximum)))
            if box_cache[key]>allowance:
                raise ValueError(f"{g}: section precision exceeds the selected hit epsilon in evaluated geometry space; center its geometry transforms")
        if max_distance is not None:
            # The Common tracer advances absolute t from the transformed ray
            # origin, even after its slab intersection. Bound the binary32
            # distance scale, affine origin and p=origin+direction*t for
            # any ray reaching this instance (primary, shadow or reflection).
            scale,at,inv,bias=_ray_frame(o,indexed,frames)
            if g not in root_shape:
                box=bounds_node(recipes[g]).expanded(4*epsilon)
                radius=math.hypot(*(max(abs(a),abs(b)) for a,b in zip(box.minimum,box.maximum)))
                root_shape[g]=radius,field_lipschitz(recipes[g],box)
            radius,lip=root_shape[g]
            travel=inv*max_distance
            world=at+scale*radius+max_distance
            envelope=2.**-24*(8*travel+4*(inv*world+bias)+2*radius)
            # A steep but representable contour can require tiny local steps.
            # Around any valid pre-contact d>EPS, even the smallest allowed
            # 0.95*d/L step must advance the binary32 absolute t.
            spacing=2.**-23*travel
            if (not math.isfinite(envelope) or envelope>epsilon/2 or
                    spacing*lip>=.95*epsilon):
                raise ValueError(f"{g}: section precision exceeds the selected hit epsilon for the transformed ray interval; reduce ray distance, center the frame, or bake object scale into local geometry")
