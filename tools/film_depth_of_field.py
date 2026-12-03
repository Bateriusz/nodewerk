"""Depth-aware post reference; no hidden substitution for the low-res Z pass."""
from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
import math
import struct


def _f32(value):
    return struct.unpack("<f",struct.pack("<f",value))[0]


def _bounded(value,minimum,maximum):
    if type(value) not in (float,int) or not minimum<=value<=maximum:
        raise ValueError("depth of field value outside the finite domain")
    return _f32(value)


@dataclass(frozen=True)
class DepthOfField:
    focal_depth: float
    focus_range: float
    unfocus_range: float
    medium_radius: float
    large_radius: float


def parse(raw):
    if not isinstance(raw,dict) or set(raw)!={"focal_depth","focus_range","unfocus_range","medium_radius","large_radius"}:
        raise ValueError("depth of field requires focus band, transition range and two blur radii")
    return DepthOfField(_bounded(raw["focal_depth"],-65536,65536),_bounded(raw["focus_range"],0,65536),
        _bounded(raw["unfocus_range"],1e-6,65536),_bounded(raw["medium_radius"],1,256),
        _bounded(raw["large_radius"],1,256))


def sat(x):
    return min(1.,max(0.,x))


def circle(profile,z):
    if not 0<=z<=float.fromhex("0x1.fffffep+127"):
        raise ValueError("depth of field needs finite nonnegative linear view depth")
    # The post transport stores linear depth in an R32 slot. Match the
    # ordered binary32 subtraction at each focal-band boundary, not a
    # sub-ULP Python-only focus transition.
    distance=abs(_f32(_f32(z)-profile.focal_depth))
    outside=_f32(distance-profile.focus_range)
    if outside<=0:
        return 0.
    if outside>=profile.unfocus_range:
        return 1.
    return _f32(outside/profile.unfocus_range)


def blend_weights(defocus):
    # Source focus regions are [0,.5], [.5,.75] and [.75,1].
    # Small uses four 4/17 samples, so its remaining 1/17 comes
    # from the sharp sample; this conserves constant color.
    d=sat(defocus)
    small=min(2*d,1.,sat(3.-4*d))
    medium=min(1.,max(0.,4*d-2.),sat(4.-4*d))
    large=sat(4*d-3.)
    sharp=1.-sat(small*(16./17.)+medium+large)
    return sharp,small,medium,large


@lru_cache(maxsize=32)
def kernel(radius):
    # A bilinear tap represents each positive 2x2 sub-block of the
    # seven-by-seven radial tent; use true pixel-center coordinates.
    g={(x,y):max(0.,radius-math.hypot(x,y)) for y in range(-3,4) for x in range(-3,4)}
    total=sum(g.values())
    if not total:
        raise ValueError("zero depth of field kernel")
    taps=[]
    for by in range(4):
        for bx in range(4):
            x,y=2*bx-3,2*by-3
            a=g.get((x,y),0.);b=g.get((x+1,y),0.)
            c=g.get((x,y+1),0.);d=g.get((x+1,y+1),0.)
            s=a+b+c+d
            if s:
                taps.append((x+(b+d)/s,y+(c+d)/s,s/total,bx==by==1))
    return tuple(taps)


def _clamp(i,n):
    return min(n-1,max(0,i))


def _position(index,src,dst):
    return (index+.5)*src/dst-.5


def _sample(sample,extent,x,y):
    ix,iy=math.floor(x),math.floor(y)
    fx,fy=x-ix,y-iy
    terms=[]
    for dx,wx in ((0,1.-fx),(1,fx)):
        for dy,wy in ((0,1.-fy),(1,fy)):
            if wx*wy:
                terms.append((sample(_clamp(ix+dx,extent[0]),_clamp(iy+dy,extent[1])),wx*wy))
    return tuple(sum(values[k]*weight for values,weight in terms) for k in range(len(terms[0][0])))


def _weighted_color(taps,read,extent,x,y):
    total=[0.,0.,0.]
    opacity=denominator=0.
    for dx,dy,w,center in taps:
        value=_sample(read,extent,x+dx,y+dy)
        alpha=sat(value[3])
        weight=w if center else w*alpha
        for k in range(3):
            total[k]+=value[k]*weight
        opacity+=alpha*w
        denominator+=weight
    if denominator<=0:
        raise ValueError("depth of field center support is missing")
    return (*(v/denominator for v in total),opacity)


def compose(profile,width,height,color,depth,quarter_depth,*,reference_scale=1):
    """Return a lazily evaluated full-resolution pixel function.

    `quarter_depth` is the separate low-res geometry-depth rendering,
    not a blur of display alpha or an inferred average of full-res depth.
    Callers can evaluate a dependency-aware crop without tiling seams.
    """
    full=(width,height)
    if any(type(n) is not int or n<1 for n in full):
        raise ValueError("invalid depth of field extent")
    half=tuple((n+1)//2 for n in full)
    quarter=tuple((n+3)//4 for n in full)
    def scaled(taps):
        # Keep the authored radial weights and center flag. Enlarging the
        # radius passed to the fixed 7x7 kernel would be clipped at +/-3.
        return tuple((dx*reference_scale,dy*reference_scale,w,c) for dx,dy,w,c in taps)
    mk=scaled(kernel(profile.medium_radius*.5))
    lk=scaled(kernel(profile.large_radius*.25))

    @lru_cache(None)
    def half_seed(x,y):
        fx,fy=(_clamp(math.floor((i+.5)*a/b),a) for i,a,b in zip((x,y),full,half,strict=True))
        return (*color(fx,fy),circle(profile,depth(fx,fy)))

    @lru_cache(None)
    def medium(x,y):
        return _weighted_color(mk,half_seed,half,x,y)

    @lru_cache(None)
    def quarter_seed(x,y):
        hx,hy=(_position(i,a,b) for i,a,b in zip((x,y),half,quarter,strict=True))
        return _sample(medium,half,hx,hy)

    @lru_cache(None)
    def large(x,y):
        return _weighted_color(lk,quarter_seed,quarter,x,y)

    @lru_cache(None)
    def far_depth_seed(x,y):
        z=quarter_depth(x,y)
        if not math.isfinite(z) or z<0:
            raise ValueError("depth of field needs finite nonnegative quarter-depth evidence")
        return (z,)

    @lru_cache(None)
    def blurred_depth(x,y):
        return (sum(w*_sample(far_depth_seed,quarter,x+dx,y+dy)[0] for dx,dy,w,_ in lk),)

    @lru_cache(None)
    def result(x,y):
        if not (0<=x<width and 0<=y<height):
            raise ValueError("depth of field output pixel outside raster")
        qx,qy=(_position(i,a,b) for i,a,b in zip((x,y),quarter,full,strict=True))
        hx,hy=(_position(i,a,b) for i,a,b in zip((x,y),half,full,strict=True))
        original=color(x,y)
        out_of_focus=_sample(large,quarter,qx,qy)
        fullz=depth(x,y)
        # A foreground pixel must not pick up a blur selected by farther
        # low-res geometry. Preserve its own sharper CoC in that case.
        dof=circle(profile,fullz) if _sample(blurred_depth,quarter,qx,qy)[0]>fullz else out_of_focus[3]
        sharp,small,mid,far=blend_weights(dof)
        taps=(_sample(color,full,x+dx*reference_scale,y+dy*reference_scale)
              for dx,dy in ((.5,-1.5),(-1.5,-.5),(-.5,1.5),(1.5,.5)))
        near=tuple(4./17.*sum(ch) for ch in zip(*taps,strict=True))
        medium_color=_sample(medium,half,hx,hy)
        return tuple(sharp*original[k]+small*near[k]+mid*medium_color[k]+far*out_of_focus[k] for k in range(3))

    return result
