"""Signed Common slab envelopes for finite packed ray domains.

The normal reciprocal branch and exact/confirmed-FTZ zero branch are separate.
Do not assume the latter when instructions may preserve a denormal direction.
This is not a certificate for fixed-function DXR traversal.
"""
from fractions import Fraction

from film_sweep_numeric import Interval, stored_f32
from film_sweep_ray import (DIV_RELATIVE, MAXIMUM, NORMAL, SUBNORMAL, U,
                            RayProofIncomplete, _ensure_finite, _ftz_loss,
                            _op_error, _upper, enclosed_dot, zero_axis_margin)


def _signed_branches(direction,*,tiny_ftz):
    whole=direction.magnitude()
    small=_ftz_loss(direction)
    if small and not tiny_ftz:
        raise RayProofIncomplete("a denormal direction can reach the unproved preserved slab-divide path")
    active=whole>=NORMAL
    zero=direction.low<=0<=direction.high or bool(small)
    if active and (1-U)/whole < NORMAL:
        raise RayProofIncomplete("slab reciprocal may not stay normal")
    # The smallest nonzero normal binary32 operand has a finite reciprocal;
    # if this changes for another execution domain, do not use the branch.
    if active and (1+U)/NORMAL > MAXIMUM:
        raise RayProofIncomplete("slab reciprocal may overflow")
    return active,zero,whole


def local_slab_support(field,origin,direction,limit,*,tiny_ftz=False):
    """Enclose actual sampled local coordinates at finite admitted t <= limit.

    TraceObject sorts the two endpoint quotients and updates one shared t/end.
    For either sign, |d| times the quotient error is bounded by the relative
    division error on the rounded subtraction plus FTZ/underflow losses.
    Ordinary signed overflow of an endpoint cannot admit points violating this
    enclosure: an inward-sign infinity rejects finite t; an outward-sign
    infinity is the correctly signed overflow of a product beyond finite t.
    This does not permit an overflowing subtraction or reciprocal intermediate.
    """
    limit=Fraction(limit)
    if limit<0:
        raise ValueError("portable local slab requires nonnegative distance")
    _ensure_finite(limit)
    active,zero,axis=_signed_branches(direction,tiny_ftz=tiny_ftz)
    field_loss=max(_ftz_loss(Interval.point(v)) for v in (field.low,field.high))
    extension=Fraction(0)
    if active:
        # Field's two endpoints and the actual local origin are decoded
        # binary32 values; allow comparison/operation FTZ of either operand.
        operand_loss=field_loss+_ftz_loss(origin)
        magnitude=(field-origin).magnitude()+operand_loss
        subtract_error=_op_error(magnitude)
        _ensure_finite(magnitude+subtract_error)
        coordinate_div_error=(DIV_RELATIVE*(magnitude+subtract_error)
                              +NORMAL+axis*(NORMAL+SUBNORMAL))
        sample_enclosure=enclosed_dot((direction,),(Interval(0,limit),),origin)
        extension=operand_loss+subtract_error+coordinate_div_error+sample_enclosure.error
    if zero:
        # If dir compares as zero, the compared origin must be inside the
        # compared support. A possible denormal previously flushed at the
        # comparison or multiplication may still shift the ideal estimate.
        extension=max(extension,field_loss+2*_ftz_loss(origin)
                      +zero_axis_margin(Interval.point(0),direction,limit))
    return Interval(field.low-extension,field.high+extension)


def world_slab_margin(origin,direction,limit,shortfall,*,endpoints=None,tiny_ftz=False):
    """Outward coordinate margin to keep the shared t in Common boundHit.

    The geometric certificate encloses origin+direction*s with 0<=s<limit.
    traceObject's start mul/div may yield s<begin; the caller supplies the
    independently bounded deficit. The margin preserves the shared parameter
    max(s,begin), not just an independently chosen time for each axis.
    Without final endpoints this is provisional; certify the outward-stored
    values and actual finite subtraction before using it.
    """
    limit,shortfall=Fraction(limit),Fraction(shortfall)
    if not 0<=shortfall<=limit:
        raise ValueError("invalid admitted world slab distance")
    active,zero,axis=_signed_branches(direction,tiny_ftz=tiny_ftz)
    # Outward f32 storage precedes these arithmetic/comparison operations.
    # An unclassified endpoint might be subnormal and flush towards zero.
    endpoint_loss=NORMAL if endpoints is None else max(_ftz_loss(p) for p in endpoints)
    required=Fraction(0)
    if active:
        if endpoints is not None:
            for endpoint in endpoints:
                maximum=(endpoint-origin).magnitude()+_ftz_loss(origin)+_ftz_loss(endpoint)
                _ensure_finite(maximum+_op_error(maximum))
        # Fold subtract and divide's coordinate-domain errors after orienting
        # the axis by sign. For exact signed numerator x, a comparison after
        # dividing is bounded by x ± (k|x|+tail) in coordinate units.
        # At both x_new=x±pad the absolute argument is <= axis*limit+pad;
        # solving pad>=k(axis*limit+pad)+tail yields the form below.
        k=U+DIV_RELATIVE+U*DIV_RELATIVE
        tail=(1+DIV_RELATIVE)*(NORMAL+SUBNORMAL)+NORMAL+axis*(NORMAL+SUBNORMAL)
        needed=(k*axis*limit+tail)/(1-k)
        required=axis*shortfall+_ftz_loss(origin)+endpoint_loss+needed
    if zero:
        required=max(required,zero_axis_margin(origin,direction,limit)+endpoint_loss)
    return _upper(required)

def certify_world_axis(bound,origin,direction,limit,shortfall,*,tiny_ftz=False):
    """Store a supported Common axis outward, then prove its emitted values."""
    radius=world_slab_margin(origin,direction,limit,shortfall,tiny_ftz=tiny_ftz)
    low=stored_f32(bound.low-radius,"down")
    high=stored_f32(bound.high+radius,"up")
    final=tuple(map(Interval.point,(low,high)))
    required=world_slab_margin(origin,direction,limit,shortfall,endpoints=final,tiny_ftz=tiny_ftz)
    if Fraction(low)>bound.low-required or Fraction(high)<bound.high+required:
        raise RayProofIncomplete("outward stored slab does not contain its proved margin")
    return low,high
