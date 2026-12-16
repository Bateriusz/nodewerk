"""Source admission and outward separation certificate for an RSH1 shell.

This module evaluates the finite recipe for admission only. Runtime vertices
are always produced by the fixed seed/stencil/emit INIT roles.
"""
from fractions import Fraction as Q
from functools import lru_cache
import math

import nw06_retained_shell_wire as wire


def recipe(raw):
    if type(raw) is not dict or set(raw)!={'version','levels','position_scale','material','source_pass'}:
        raise ValueError('RSH1 exact version/levels/position_scale/material/source_pass recipe required')
    wire._uint(raw['version'],1,1,'source version')
    levels=wire._uint(raw['levels'],1,3,'levels')
    material=wire._uint(raw['material'],0,65535,'material')
    wire._uint(raw['source_pass'],0,0,'source pass')
    scales=tuple(wire.value(w) for w in wire.scale_words(raw['position_scale']))
    return dict(shell=True,levels=levels,position_scale=scales,material=material,
                source_pass=0,triangles=12*4**levels)


def _dot(a,b):
    return sum(x*y for x,y in zip(a,b,strict=True))


def _cross(a,b):
    return (a[1]*b[2]-a[2]*b[1],a[2]*b[0]-a[0]*b[2],a[0]*b[1]-a[1]*b[0])


def _sqrt_bounds(value):
    """Dyadic square-root enclosure, independently checked with exact integers."""
    if value<0:raise ValueError('RSH1 negative squared bound')
    denominator=1<<24
    scaled=value*denominator**2
    low=math.isqrt(scaled.numerator//scaled.denominator)
    first=Q(low,denominator)
    return first,first if first*first==value else Q(low+1,denominator)


def _poly_product(a,b):
    out=[Q(0)]*(len(a)+len(b)-1)
    for i,x in enumerate(a):
        for j,y in enumerate(b):out[i+j]+=x*y
    return out


@lru_cache(maxsize=1)
def rotation_envelope():
    """Outward singular-value bound for the existing Rdl7SinCos/Euler body.

    Reduction places the binary32 angle in [-pi32/4,+pi32/4]. No host sin,
    cos or pi is used. Expand z*P(z)^2+Q(z)^2 to bound the polynomial unit
    circle defect, then account for separate binary32 operations and FTZ.
    """
    sine=tuple(Q(wire.value(w)) for w in (0x3f800000,0xbe2aaaab,0x3c088889,0xb9500d01,0x3638ef1d,0xb2d7322b))
    cosine=tuple(Q(wire.value(w)) for w in (0x3f800000,0xbf000000,0x3d2aaaab,0xbab60b61,0x37d00d01,0xb493f27e,0x310f76c7))
    angle=Q(wire.value(0x40c90fdb))/8
    exact_z=angle**2
    u,ftz=Q(1,1<<24),Q(1,1<<126)
    z_error=exact_z*u+ftz
    z=exact_z+z_error
    def horner(coeff):
        bound,error=abs(coeff[-1]),Q(0)
        for c in reversed(coeff[:-1]):
            multiplied=z*bound
            product_error=z*error+u*z*(bound+error)+ftz
            bound=abs(c)+multiplied
            error=product_error+u*(bound+product_error)+ftz
        derivative=sum(i*abs(c)*z**(i-1) for i,c in enumerate(coeff) if i)
        return bound,error+derivative*z_error
    sp,se=horner(sine);cp,ce=horner(cosine)
    se=angle*se+u*angle*(sp+se)+ftz
    s_bound=angle*sp
    squared_s=[Q(0),*_poly_product(sine,sine)]
    squared_c=_poly_product(cosine,cosine)
    identity=[(squared_s[i] if i<len(squared_s) else 0)+
              (squared_c[i] if i<len(squared_c) else 0) for i in range(max(len(squared_s),len(squared_c)))]
    identity[0]-=1
    defect=sum(abs(c)*exact_z**i for i,c in enumerate(identity))
    defect+=2*s_bound*se+se**2+2*cp*ce+ce**2
    if defect>=Q(1,1<<18):
        raise ValueError('RSH1 bounded Euler polynomial envelope changed')
    # Each exact coordinate rotation has norm in sqrt(1 +/- defect).
    # The explicit matrix differs from the exact three-rotation product by
    # <2^-18 per entry (at most seven separate operations on |s|,|c|<1.001).
    # Its operator error is <= its Frobenius bound 3*2^-18.
    low=_sqrt_bounds((1-defect)**3)[0]-Q(3,1<<18)
    high=_sqrt_bounds((1+defect)**3)[1]+Q(3,1<<18)
    admitted=(1-Q(1,1<<15),1+Q(1,1<<15))
    if not admitted[0]<=low<=high<=admitted[1]:
        raise ValueError('RSH1 bounded Euler matrix envelope changed')
    return admitted


@lru_cache(maxsize=24)
def geometry_certificate(levels,first,second):
    wire.scale_words((first,second))
    positions,_=wire.evaluate(levels)
    rounded=tuple(tuple(wire.f32(wire.f32(x*first)*second) for x in p) for p in positions)
    points=tuple(tuple(Q(x) for x in p) for p in rounded)
    radius_squared=max(_dot(p,p) for p in points)
    supports=[]
    for face in wire.topology(levels).faces:
        for fan in ((0,1,2),(0,2,3)):
            a,b,c=(points[face[i]] for i in fan)
            normal=_cross(tuple(y-x for x,y in zip(a,b)),tuple(y-x for x,y in zip(a,c)))
            norm=_dot(normal,normal);d=_dot(normal,a)
            if not norm or d>=0:
                raise ValueError('RSH1 degenerate or non-inward triangle')
            supports.append(d*d/norm)
    support=_sqrt_bounds(min(supports))[0]
    radius=_sqrt_bounds(radius_squared)[1]
    # All position/subtraction/projection intermediates in the certificate
    # stay below 2^20; the normal product remains finite and normal in f32.
    if not support>0 or radius>=32768:
        raise ValueError('RSH1 finite geometry certificate domain')
    return support,radius


def certify(shell,camera,common,viewport):
    """Prove the source geometry/camera separation and analytic depth envelope.

    No watertightness claim is made: the source's physical seam gaps remain.
    The existing foreground admission owns its radius <=128. One extra unit
    covers its finite model arithmetic. Fixed-function reciprocal-W and depth
    interpolation remain an independent native qualification obligation.
    """
    support,radius=geometry_certificate(shell['levels'],*shell['position_scale'])
    rotation_min,rotation_max=rotation_envelope()
    eye=[max(abs(Q(a)),abs(Q(b))) for a,b in (curve.bounds for curve in camera['position'])]
    stages=common['stages'] if common else ()
    for stage in stages:
        for i,(a,b) in enumerate(stage['translation_interval']):
            eye[i]+=max(abs(Q(a)),abs(Q(b)))+Q(1,64)
    eye_radius=_sqrt_bounds(_dot(eye,eye))[1]+1
    if eye_radius+129>=support:
        raise ValueError('RSH1 camera/foreground sphere is not inside the inward support planes')
    width,height=viewport[2:]
    if min(width,height)<1:raise ValueError('RSH1 empty viewport')
    zx,zy=map(Q,camera['zoom']);cx,cy=map(Q,camera['center'])
    kx=(1+abs(cx)+Q(1,width))/zx
    ky=(1+abs(cy)+Q(1,height))/zy
    ray=_sqrt_bounds(kx*kx+ky*ky+1)[1]
    # The source constant offset plus <1 absolute arithmetic error per clip
    # component. Max admitted positions/zoom/translation keep intermediates
    # below 2^20, so this exceeds all separate binary32/FTZ roundoff.
    bx=(Q(1,width)+1)/zx;by=(Q(1,height)+1)/zy
    offset=_sqrt_bounds(bx*bx+by*by)[1]+1
    if rotation_max*(radius+eye_radius)*max(zx,zy,1)>=1<<20:
        raise ValueError('RSH1 projection intermediate exceeds the certified arithmetic range')
    shell_near=(rotation_min*(support-eye_radius)-offset)/ray
    foreground_far=rotation_max*(129+eye_radius)+1
    near=Q(camera['near'])
    # Infinite-source-window analytic depth is (z-near)/z. Keep sixteen ULPs
    # at unit binary32 depth on each side as a source admission reserve. This
    # reserve alone is not evidence about fixed-function interpolation.
    error=Q(1,1<<19)
    if shell_near<=foreground_far or near*(1/foreground_far-1/shell_near)<=2*error:
        raise ValueError('RSH1 analytic depth separation cannot be certified for this camera window')
    return dict(support_lower=float(support),radius_upper=float(radius),eye_radius_upper=float(eye_radius),
                shell_depth_lower=float(shell_near),foreground_depth_upper=float(foreground_far),
                analytic_depth_gap_after_reserve=float(near*(1/foreground_far-1/shell_near)-2*error))
