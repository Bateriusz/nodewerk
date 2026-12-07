"""Authoring enclosure of rounded film ray operations, not a full slab proof.

Inputs enclose the *decoded* affine coefficients, finite origins/directions
and positive actual length(raw) on the supported ray domain. The caller must
independently prove these ranges from the packed frame, camera and secondary
ray producers. This module does not certify external DXR hardware or allow
replacing the existing writer/admission checks.
"""
from dataclasses import dataclass
from fractions import Fraction

from film_sweep_numeric import Interval, f32_bits, f32_rational


ZERO=Interval.point(0)
ONE=Interval.point(1)
NORMAL=f32_rational(0x00800000)
SUBNORMAL=f32_rational(1)
MAXIMUM=f32_rational(0x7f7fffff)
# The Direct3D floating-point rules use 1 ULP in the serial expansion of
# fused operations. An operand's magnitude * 2^-23 bounds a normal ULP.
U=Fraction(1,1<<23)
DIV_RELATIVE=4*U


class RayProofIncomplete(ValueError):
    """The proposed enclosure cannot prove a finite supported input domain."""


def _symmetric(radius):
    return Interval(-radius,radius)


def _upper(value):
    return Interval.point(value).high


def _ftz_loss(interval):
    if interval==ZERO or interval.low >= NORMAL or interval.high <= -NORMAL:
        return Fraction(0)
    return min(NORMAL,interval.magnitude())


def _op_error(magnitude):
    if not magnitude:
        return Fraction(0)
    # Subnormal results can round by one subnormal quantum and then flush.
    return _upper(max(U*magnitude,SUBNORMAL)+min(NORMAL,magnitude+SUBNORMAL))


def _ensure_finite(magnitude):
    if magnitude>MAXIMUM:
        raise RayProofIncomplete("finite binary32 operation range could not be certified")


@dataclass(frozen=True)
class Rounded:
    actual: Interval
    error: Fraction


def _with_error(exact,error):
    interval=exact+_symmetric(error)
    _ensure_finite(interval.magnitude())
    return Rounded(interval,_upper(error))


def _product_error(a,b):
    if a==ZERO or b==ZERO:
        return Fraction(0)
    if a==ONE or a==Interval.point(-1):
        return _ftz_loss(b)
    if b==ONE or b==Interval.point(-1):
        return _ftz_loss(a)
    am,bm=a.magnitude(),b.magnitude()
    # Optional operand flush moves toward zero. It never increases magnitude.
    operands=_ftz_loss(a)*bm+am*_ftz_loss(b)
    result=_op_error(am*bm)
    _ensure_finite(am*bm+result)
    return _upper(operands+result)


def enclosed_dot(row,vector,offset=ZERO):
    """Enclose sum(A_i*x_i)+b for every split order and allowed contraction.

    Model every rounded product and up to n−1 rounded accumulator stages.
    For each stage any partial sum is bounded by the sum of absolute product
    magnitudes plus all errors accounted for so far. Fused D3D dot/mad may
    not be less accurate than a worst serial expansion; using upper bounds
    for every ordering covers both without depending on compiler ordering.
    Distinguishing structural 0, ±1 preserves aligned exact controls.
    """
    products=tuple((a,x) for a,x in zip(row,vector,strict=True) if a!=ZERO and x!=ZERO)
    exact=sum((a*x for a,x in products),offset)
    count=len(products)+(offset!=ZERO)
    if count==0:
        return Rounded(ZERO,Fraction(0))
    # A packed signed identity times an exact normal point followed by an
    # exactly representable sum has no rounding loss in either split or
    # contracted evaluation. Keep aligned parent/child cancellation exact.
    if len(products)==1 and offset.low==offset.high and not _ftz_loss(offset):
        a,x=products[0]
        if (a in (ONE,Interval.point(-1)) and x.low==x.high and not _ftz_loss(x)
                and exact.low==exact.high and exact.magnitude()<=MAXIMUM
                and f32_rational(f32_bits(exact.low))==exact.low):
            return _with_error(exact,_ftz_loss(exact))
    radius=_upper(sum(_product_error(a,x) for a,x in products)+_ftz_loss(offset))
    terms=sum(a.magnitude()*x.magnitude() for a,x in products)+offset.magnitude()
    # The 0 multiplications/additions not in count are exact identities.
    # An additional FTZ at a stage is included in _op_error.
    for _ in range(count-1):
        radius=_upper(radius+_op_error(terms+radius))
        _ensure_finite(terms+radius)
    return _with_error(exact,radius)


def _positive_scale(scale):
    # Bound the implemented reciprocal before using a relative-error model.
    # This is an evidence requirement, not a new range on admitted films.
    if scale.low < NORMAL or (1-U)/scale.high < NORMAL or Fraction(1)/scale.low > MAXIMUM/(1+U):
        raise RayProofIncomplete("could not certify normal positive scale and finite reciprocal")


def _division_absolute(scale):
    _positive_scale(scale)
    # Both pre-multiply FTZ of the numerator and post-multiply FTZ matter.
    return _upper(NORMAL/scale.low+NORMAL+SUBNORMAL)


def enclosed_division(numerator,scale):
    """Positive-normal divisors and reciprocal/product (or no worse direct) DXIL."""
    _positive_scale(scale)
    if numerator==ZERO:
        return Rounded(ZERO,Fraction(0))
    if scale==ONE:
        return _with_error(numerator,_ftz_loss(numerator))
    exact=numerator/scale
    # rcp <= 1 normal ULP; then multiply <= 0.5 ULP. Four relative ULP
    # allowances cover the combined errors, including the cross term.
    error=DIV_RELATIVE*exact.magnitude()+_ftz_loss(numerator)/scale.low+NORMAL+SUBNORMAL
    return _with_error(exact,_upper(error))


@dataclass(frozen=True)
class RayRoundoff:
    local_sample_error: tuple
    world_candidate_error: Fraction
    begin_shortfall: Fraction
    local_tick_limit: Fraction
    reconstructed_position: tuple


def roundoff_for_candidate(matrix,offset,origin,direction,scale,ray_limit,begin):
    """Relate the actual march sample to its packed-ideal affine preimage.

    For accepted nonnegative local distance t let s be worldRayDistance(t,L),
    with L the positive actual length(raw) and s in [0, ray_limit]. Then
      O'=A*o+b+e_o, raw'=A*r+e_raw, dir'=raw'/L+e_dir;
      s=t/L+e_s, p=O'+dir'*t+e_sample.
    Subtracting A*(o+r*s)+b cancels the shared quantities, giving
      p - (A*(o+r*s)+b) = e_o + e_raw*s - raw'*e_s + e_dir*t + e_sample.
    Returning this per-axis upper error retains correlation even at translated
    coordinates where independent interval subtraction drops it. Origin/ray
    domains and L must be supplied by a separate certificate. Local slab
    acceptance, outer slab divisions and hardware traversal remain separate.
    """
    if (len(matrix)!=3 or any(len(row)!=3 for row in matrix)
            or len(offset)!=3 or len(origin)!=3 or len(direction)!=3):
        raise ValueError("portable ray roundoff expects 3D packed bounds")
    limit=Fraction(ray_limit)
    if limit<=0 or begin.low<0 or begin.high>limit:
        raise ValueError("invalid admitted ray distance or start range")
    absolute=_division_absolute(scale) if scale!=ONE else NORMAL
    # Start with a conservative bound from the actual acceptance comparison,
    # even when reciprocal/multiply or FTZ does not round-trip the local t.
    ceiling=_upper(scale.high*(limit+absolute)/(1-DIV_RELATIVE)) if scale!=ONE else max(limit,absolute)
    _ensure_finite(ceiling)
    t=Interval(0,ceiling)
    distance=enclosed_division(t,scale)
    s=Interval(0,limit)
    origins=tuple(enclosed_dot(row,origin,b) for row,b in zip(matrix,offset,strict=True))
    raw=tuple(enclosed_dot(row,direction) for row in matrix)
    normalized=tuple(enclosed_division(v.actual,scale) for v in raw)
    evaluated=tuple(enclosed_dot((v.actual,),(t,),o.actual)
                    for v,o in zip(normalized,origins,strict=True))
    errors=tuple(_upper(o.error+r.error*limit+r.actual.magnitude()*distance.error+d.error*ceiling+p.error)
                 for o,r,d,p in zip(origins,raw,normalized,evaluated,strict=True))
    # A finite accepted t can yield s < begin if t's local slab start was
    # rounded down. Enclose that shift explicitly instead of assuming s>=begin.
    if begin==ZERO:
        shortfall=Fraction(0)
    else:
        shortfall=min(begin.high,_upper(_product_error(begin,scale)/scale.low+distance.error))
    reconstructed=tuple(enclosed_dot((r,),(s,),o) for r,o in zip(direction,origin,strict=True))
    return RayRoundoff(errors,distance.error,shortfall,ceiling,reconstructed)


def zero_axis_margin(origin,direction,distance):
    """Extra world extent for boundHit's zero-direction branch under FTZ.

    When a possibly denormal direction is compared as zero, the origin must
    remain inside the enclosing leaf despite exact ideal travel on that axis.
    This is not a bound for normal-axis subtraction/division or DXR hardware.
    """
    distance=Fraction(distance)
    if distance<0:
        raise ValueError("negative portable ray distance")
    return _upper(_ftz_loss(origin)+_ftz_loss(direction)*distance)


def secondary_origins(hit_position,direction,epsilon,multiplier):
    """Enclose the rounded shadow (4*EPS) or reflection (6*EPS) origins.

    Cover the scaled offset parenthesizations and the add's
    contracted fma. `hit_position` must hold the actual reconstructed world
    point, not the affine preimage or an authored-local point.
    """
    if multiplier not in (4,6) or epsilon.low<=0:
        raise ValueError("unsupported secondary ray origin expression")
    if len(hit_position)!=3 or len(direction)!=3:
        raise ValueError("portable secondary ray origin expects 3D sources")
    k=Interval.point(multiplier)
    first=enclosed_dot((k,),(epsilon,)).actual
    ranges=[]
    for p,r in zip(hit_position,direction,strict=True):
        a=enclosed_dot((first,),(r,),p).actual
        second=enclosed_dot((k,),(r,)).actual
        b=enclosed_dot((second,),(epsilon,),p).actual
        third=enclosed_dot((epsilon,),(r,)).actual
        d=enclosed_dot((third,),(k,),p).actual
        # Include exact no-intermediate-rounding product before the add.
        mag=(k*epsilon*r).magnitude()+p.magnitude()
        c=_with_error(p+k*epsilon*r,_op_error(mag)+
                      _ftz_loss(k)*epsilon.magnitude()*r.magnitude()+
                      multiplier*(epsilon.magnitude()*_ftz_loss(r)+r.magnitude()*_ftz_loss(epsilon))+
                      _ftz_loss(p)).actual
        ranges.append(Interval(min(a.low,b.low,c.low,d.low),max(a.high,b.high,c.high,d.high)))
    return tuple(ranges)
