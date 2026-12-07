"""Deterministic finite envelopes of packed NFS1 frameAt and length(raw).

Reconstructs the actual track selection, rounded kernel and child-to-parent
composition without authored pose re-evaluation. Callers must certify scene
and camera reach and both slabs before using a frame to publish any bound.
"""
from dataclasses import dataclass
from fractions import Fraction
from math import factorial
from functools import lru_cache

from film_scene_table import KEY, NONE, OBJECT, SHOT, _track_segment
from film_sweep_affine import certify_preimage
from film_sweep_numeric import Interval, f32_bits, f32_rational
from film_sweep_ray import (NORMAL, ONE, U, ZERO, RayProofIncomplete,
                            _ensure_finite, _product_error, _upper, _with_error,
                            enclosed_division, enclosed_dot)


NEGONE=Interval.point(-1)
_PI=Interval(Fraction("3.14159265358979323846264338327950288419716939937510"),
             Fraction("3.14159265358979323846264338327950288419716939937511"))
_HALF_PI=_PI*Interval.point(Fraction(1,2))
_RAD=Interval.point(f32_rational(0x3c8efa35))
_TRIG_ERROR=Fraction(8,10000)


def _neg(x):
    return ZERO-x


def _square(x):
    return Interval(0 if x.low<=0<=x.high else min(x.low*x.low,x.high*x.high),x.magnitude()**2)


def _hdot(row,vector,offset=ZERO):
    return enclosed_dot(row,vector,offset).actual


def _rounded_product(a,b):
    return _with_error(a*b,_product_error(a,b)).actual


def _cmin(x):
    return 0 if x.low<=0<=x.high else min(abs(x.low),abs(x.high))


def _integer_hlsl(value):
    return f32_rational(f32_bits(value))


def _alpha(first,last,lo,hi,smooth):
    numer=Interval(_integer_hlsl(lo-first),_integer_hlsl(hi-first))
    alpha=enclosed_division(numer,Interval.point(_integer_hlsl(last-first))).actual
    # The unsigned numerator and positive denominator cannot produce a
    # negative finite rounded result, and exact endpoints are representable.
    alpha=Interval(max(0,alpha.low),alpha.high)
    if not smooth:
        return alpha
    x2=_square(alpha)
    x2_actual=_rounded_product(alpha,alpha)
    y=Interval.point(3)-alpha*Interval.point(2)
    y_actual=enclosed_dot((Interval.point(-2),),(alpha,),Interval.point(3))
    ex=_product_error(alpha,alpha)
    ey=y_actual.error
    radius=ex*y.magnitude()+ey*x2.magnitude()+ex*ey+_product_error(x2_actual,y_actual.actual)
    # Use the range of the exact polynomial before operation errors; treating
    # w² and 3−2w as independent would amplify eased tracks at their endpoints.
    values=[w*w*(3-2*w) for w in (alpha.low,alpha.high)]
    if alpha.low<1<alpha.high:
        values.append(1)
    return _with_error(Interval(min(values),max(values)),_upper(radius)).actual


def _lerp(x,y,weight):
    delta=enclosed_dot((NEGONE,),(x,),y)
    # DXIL lerp: left + (right-left)*alpha, fused or split after the
    # subtract. Preserve the correlation with the ideal endpoint slope.
    sample=enclosed_dot((delta.actual,),(weight,),x)
    points=tuple(p+(q-p)*w for p in (x.low,x.high) for q in (y.low,y.high)
                 for w in (weight.low,weight.high))
    ideal=Interval(min(points),max(points))
    return _with_error(ideal,_upper(delta.error*weight.magnitude()+sample.error)).actual


def _channel(segment,a,b):
    if not segment[0]:
        return tuple(Interval.point(v) for v in segment[1])
    mode,left,right,first,last=segment
    weight=_alpha(first,last,a,b,mode==3)
    return tuple(_lerp(Interval.point(p),Interval.point(q),weight)
                 for p,q in zip(left,right,strict=True))


def packed_primary_origin(shots,keys,begin,end):
    """Certify actual cameraAt eye input on one packed transition/key span.

    This covers eye translation only (including the previous camera's track
    during blends). The normalized primary direction, projection-derived
    begin/limit and reflective normal reach still need separate proof.
    """
    if not shots or len(shots)%SHOT.size or len(keys)%KEY.size or not 0<=begin<=end:
        raise ValueError("invalid admitted packed camera input")
    count=len(shots)//SHOT.size
    def shot(i):
        return SHOT.unpack_from(shots,i*SHOT.size)
    def key(i):
        return KEY.unpack_from(keys,i*KEY.size)
    lo,hi=0,count-1
    while lo<hi:
        mid=(lo+hi+1)//2
        if shot(mid)[0]<=begin:
            lo=mid
        else:
            hi=mid-1
    row=shot(lo)
    if lo<count-1 and end>=shot(lo+1)[0]:
        raise RayProofIncomplete("packed shot boundary inside candidate span")
    blend=bool(lo and row[3] and begin-row[0]<row[2])
    if blend and end-row[0]>=row[2]:
        raise RayProofIncomplete("packed camera blend boundary inside candidate span")
    def eye(record):
        segment,stop=_track_segment(record[4:7],record[17],record[18],begin,key)
        if end>stop:
            raise RayProofIncomplete("packed camera key boundary inside candidate span")
        return _channel(segment,begin,end)
    current=eye(row)
    if not blend:
        return current
    previous=eye(shot(lo-1))
    w=_alpha(row[0],row[0]+row[2],begin,end,row[3]==2)
    return tuple(_lerp(a,b,w) for a,b in zip(previous,current,strict=True))


@lru_cache(maxsize=4096)
def _trig_at(x):
    nominal=_HALF_PI.low/2+_HALF_PI.high/2
    quadrant=(x/nominal+Fraction(1,2))//1
    z=Interval.point(x)-_HALF_PI*Interval.point(quadrant)
    if z.magnitude()>1:
        raise RayProofIncomplete("could not reduce packed shader phase to one radian")
    z2=_square(z)
    def taylor(odd):
        # Taylor through degree 16+odd; coefficients for the next power
        # vanish. The following absolute remainder is valid since all
        # derivatives of sin/cos have magnitude <= 1 on this reduced range.
        poly=ZERO
        for n in range(8,-1,-1):
            poly=poly*z2+Interval.point(Fraction((-1)**n, factorial(2*n+odd)))
        if odd:
            poly=poly*z
        rem=z.magnitude()**(18+odd)/factorial(18+odd)
        return Interval(poly.low-rem,poly.high+rem)
    ss,cc=taylor(1),taylor(0)
    return ((ss,cc),(cc,_neg(ss)),(_neg(ss),_neg(cc)),(_neg(cc),ss))[quadrant%4]


def _sincos(phase):
    if phase==ZERO:
        return ZERO,ONE  # DXIL exact for zero.
    if phase.magnitude()>100*_PI.low:
        raise RayProofIncomplete("packed phase is outside certified DXIL sincos range")
    if phase.high-phase.low>=2*_PI.low:
        y=Interval(-1-_TRIG_ERROR,1+_TRIG_ERROR)
        return y,y
    left,right=_trig_at(phase.low),_trig_at(phase.high)
    candidates=[[left[0],right[0]],[left[1],right[1]]]
    low=min(phase.low/_HALF_PI.low,phase.low/_HALF_PI.high)
    high=max(phase.high/_HALF_PI.low,phase.high/_HALF_PI.high)
    for k in range(low//1,high//1+2):
        at=_HALF_PI*Interval.point(k)
        if at.low<=phase.high and at.high>=phase.low:
            re,im=((0,1),(1,0),(0,-1),(-1,0))[k%4]
            candidates[0].append(Interval.point(re));candidates[1].append(Interval.point(im))
    return tuple(Interval(max(-1,min(v.low for v in arm))-_TRIG_ERROR,
                          min(1,max(v.high for v in arm))+_TRIG_ERROR) for arm in candidates)


def _rotate(axis,vector,s,c):
    if s==ZERO and c==ONE:
        return vector
    out=list(vector)
    j,k=(axis+1)%3,(axis+2)%3
    out[j]=_hdot((c,_neg(s)),(vector[j],vector[k]))
    out[k]=_hdot((s,c),(vector[j],vector[k]))
    return tuple(out)


def _signed_division(numerator,scale):
    if scale.low>0:
        return enclosed_division(numerator,scale).actual
    if scale.high<0:
        return _neg(enclosed_division(numerator,_neg(scale)).actual)
    raise RayProofIncomplete("packed scale span cannot prove one nonzero sign")


def _dynamic(position,rotation,scale):
    # localInverse: rotate basis Z, then Y, then X through negative radians,
    # scale each row, and evaluate -(x*p.x + y*p.y + z*p.z).
    rotations=tuple(_sincos(_neg(_rounded_product(v,_RAD))) for v in rotation)
    columns=[]
    for i in range(3):
        vec=tuple(ONE if i==j else ZERO for j in range(3))
        for axis in (2,1,0):
            vec=_rotate(axis,vec,*rotations[axis])
        columns.append(tuple(_signed_division(v,k) for v,k in zip(vec,scale,strict=True)))
    return tuple((*row,_neg(_hdot(row,position))) for row in zip(*columns,strict=True))


def _compose(left,right):
    # float4x4 mul(previous, kernel), with fixed packed bottom row 0,0,0,1.
    columns=tuple(zip(*right,strict=True))
    return tuple(tuple(_hdot(row[:3],col,row[3] if j==3 else ZERO)
                       for j,col in enumerate(columns)) for row in left)


@dataclass(frozen=True)
class FrameEnclosure:
    rows: tuple
    visits: int

    @property
    def linear(self):
        return tuple(row[:3] for row in self.rows)

    @property
    def bias(self):
        return tuple(row[3] for row in self.rows)


def packed_frame(objects,keys,index,begin,end):
    """Evaluate one synchronized span [begin,end] of actual object/key bytes.

    Metadata and parent/curve closure must already have passed the existing
    decoder; this routine is not a new reader or substitute admission check.
    Crossing a track boundary is incomplete evidence: the caller must use
    synchronized record-sized partitioning rather than certify mixed spans.
    """
    if len(objects)%OBJECT.size or len(keys)%KEY.size or not 0<=begin<=end:
        raise ValueError("invalid admitted packed frame inputs")
    count=len(objects)//OBJECT.size
    if not 0<=index<count:
        raise ValueError("invalid admitted packed object index")
    key=lambda i:KEY.unpack_from(keys,i*KEY.size)
    result=None
    for visits in range(1,count+1):
        row=OBJECT.unpack_from(objects,index*OBJECT.size)
        if any(row[13:18:2]):
            triples=[]
            for j in range(3):
                segment,stop=_track_segment(row[3+3*j:6+3*j],row[12+2*j],row[13+2*j],begin,key)
                if end>stop:
                    raise RayProofIncomplete("packed track boundary inside candidate span")
                triples.append(_channel(segment,begin,end))
            local=_dynamic(*triples)
            parent=row[0]
        else:
            local=tuple(tuple(map(Interval.point,row[19+4*i:23+4*i])) for i in range(3))
            parent=row[18]
        result=local if result is None else _compose(result,local)
        if parent==NONE:
            return FrameEnclosure(result,visits)
        if not 0<=parent<count:
            raise ValueError("invalid admitted packed parent index")
        index=parent
    raise ValueError("cyclic admitted packed frame chain")


def positive_raw_length(frame,direction,*,ray_length_lower=0):
    """Enclose actual length(raw), using packed matrix and actual ray ranges.

    The optional nonzero ray lower bound must come from the ray producer.
    If component intervals alone cannot prove a positive length, a packed
    affine inverse-norm bound and that external witness supply a lower bound.
    A nonpositive/uncertified divisor requests subdivision, never fallback
    to a host-derived affine summary or a claim that the scene is invalid.
    """
    if len(direction)!=3 or ray_length_lower<0:
        raise ValueError("invalid packed direction range")
    raw=tuple(enclosed_dot(row,direction) for row in frame.linear)
    lower=Interval.point(sum(_cmin(v.actual)**2 for v in raw))
    upper=sum(v.actual.magnitude()**2 for v in raw)
    if ray_length_lower>0:
        columns=tuple(certify_preimage(frame.linear,(ZERO,)*3,
                           tuple(ONE if a==b else ZERO for a in range(3))) for b in range(3))
        if all(columns):
            inverse=max(sum(p.bounds[i].magnitude() for p in columns) for i in range(3))
            sqrt3=Interval.point(3).sqrt().high
            # ||r||₂ <= sqrt(3)||A^-1||∞||A*r||₂, then charge raw dot
            # errors before taking the norm of the resulting shader vector.
            error=Interval.point(sum(v.error**2 for v in raw)).sqrt().high
            l=max(0,Fraction(ray_length_lower)/(sqrt3*inverse)-error)
            lower=Interval.point(max(l*l,lower.low))
    # length's nonnegative products and 2 adds admit a relative bound for
    # each input ray, with absolute loss for subnormal products/intermediates.
    squared=Interval(max(0,(1-8*U)*lower.low-8*NORMAL),(1+8*U)*upper+8*NORMAL)
    _ensure_finite(squared.high)
    if squared.low<NORMAL:
        raise RayProofIncomplete("packed frame and reachable ray do not prove positive raw length")
    exact=squared.sqrt()
    # SQRT may have 1 ULP error. Charge the bound at each endpoint, not
    # the largest positive ray against the smallest positive direction.
    lo,hi=(1-U)*exact.low-NORMAL,(1+U)*exact.high+NORMAL
    _ensure_finite(hi)
    if lo<NORMAL:
        raise RayProofIncomplete("rounded raw length enclosure crosses zero")
    return Interval(lo,hi)
