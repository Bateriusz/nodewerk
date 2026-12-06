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
        return 20 + (len(self.segments)-1).bit_length()

    @property
    def memory(self):
        # Interval endpoints and four float4 coefficients per segment.
        return 72*len(self.segments)

    def at(self,y):
        i=max(0,min(len(self.segments)-1,bisect.bisect_right(self.knots,y)-1))
        t=min(1.,max(0.,(y-self.knots[i])/(self.knots[i+1]-self.knots[i])))
        a,b,c,d=self.segments[i]
        e,f,g=mix(a,b,t),mix(b,c,t),mix(c,d,t)
        return mix(mix(e,f,t),mix(f,g,t),t)

    def field(self,p):
        x,y,z=p
        cx,cz,rx,rz=self.at(y)
        dx,dz=x-cx,z-cz
        q=math.hypot(dx/rx,dz/rz)
        # Keep a uniform derivative bound even arbitrarily far from the loft.
        side=self.rmin*((q-1.)/max(1.,q))
        outer=math.hypot(dx,dz)-self.rmax
        return max(side,outer,self.knots[0]-y,y-self.knots[-1])

    def bounds(self,level):
        # The exterior radial term encloses every nonnegative sublevel. Near the
        # zero set the bounded ellipse term supplies the tighter axis intervals.
        level=max(0.,level)
        center_x,center_z,_,_=self.minimum
        top_x,top_z,max_rx,max_rz=self.maximum
        outer=self.rmax+level
        factor=1/(1-level/self.rmin) if level<self.rmin else math.inf
        dx=min(outer,max_rx*factor);dz=min(outer,max_rz*factor)
        return (center_x-dx,self.knots[0]-level,center_z-dz),(top_x+dx,self.knots[-1]+level,top_z+dz)

    def hlsl(self,n):
        def choose(lo,hi):
            if hi-lo>1:
                mid=(lo+hi)//2
                return f"if(p.y<{n(self.knots[mid])}){{{choose(lo,mid)}}}else{{{choose(mid,hi)}}}"
            k0,k1=self.knots[lo:lo+2]
            a,b,c,d=map(n,self.segments[lo])
            return (f"float t=saturate((p.y-{n(k0)})/{n(k1-k0)});"
                    f"float4 a={a},b={b},c={c},d={d};"
                    "float4 e=lerp(a,b,t),f=lerp(b,c,t),g=lerp(c,d,t);"
                    "s=lerp(lerp(e,f,t),lerp(f,g,t),t);")
        return ("float4 s;"+choose(0,len(self.segments))+
                "float2 v=p.xz-s.xy;float q=length(v/s.zw);"
                f"float side={n(self.rmin)}*((q-1.0)/max(1.0,q));"
                f"return max(max(side,length(v)-{n(self.rmax)}),"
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
        b=tuple(f32(v+dv*dy/3) for v,dv in zip(a,derivatives[i]))
        c=tuple(f32(v-dv*dy/3) for v,dv in zip(d,derivatives[i+1]))
        segments.append((a,b,c,d))
        # Cubic derivative is a convex combination of these three vectors.
        for u,v in ((a,b),(b,c),(c,d)):
            s=[3*(t-k)/dy for k,t in zip(u,v)]
            vertical=max(vertical,math.hypot(*s[:2])+max(map(abs,s[2:])))
    lower=tuple(map(min,zip(*points)));upper=tuple(map(max,zip(*points)))
    lip=math.hypot(1.,vertical)*(1.+2e-6)
    if not math.isfinite(lip) or lip>1.e12:
        raise ValueError("loft slopes exceed the portable finite field bound")
    return Profile(ys,tuple(segments),lower,upper,min(lower[2:]),max(upper[2:]),lip)
