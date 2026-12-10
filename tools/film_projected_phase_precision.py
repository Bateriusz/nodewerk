"""Exact-rational phase-stage bounds for projected_surface R2.

This is only the keyed phase interpolation part of the certificate. Camera,
world-hit, projection, wrap and shading bounds must still be established by
the consuming film admission path before enabling the material.
"""
from dataclasses import dataclass
from fractions import Fraction as Q

_U = Q(2)**-24
_NORMAL = Q(2)**-126
_MAX = (2-Q(2)**-23)*2**127
# Covers the uint-to-f32 casts and the supported reciprocal/division error,
# including the conservative stock shader_alpha_bounds allowance. Saturation
# to [0,1] cannot increase the error relative to an exact interior weight.
_ALPHA_ERROR = 16*_U


@dataclass(frozen=True)
class PhaseSpan:
    begin: int
    end: int  # inclusive child-local ticks
    magnitude: tuple[Q, Q]  # exact canonical expression, absolute bound
    error: tuple[Q, Q]  # absolute arithmetic error per component


def _stage_rounding(magnitude):
    # Relative rounding plus FTZ at the operation boundary, including the
    # possibility that a preserved subnormal is flushed by its consumer.
    if magnitude > _MAX:
        raise ValueError("phase arithmetic exceeds finite binary32")
    return _U*magnitude+2*_NORMAL if magnitude else Q(0)


def _linear_error(a,b):
    if a==b:
        # Equal canonical normal/zero controls give an exact zero difference.
        return Q(0)
    delta=abs(b-a)
    subtract=_stage_rounding(delta)
    # Both ideal and saturated executed alpha are in [0,1].
    scale_input=delta+subtract
    scale_error=subtract+delta*_ALPHA_ERROR+_stage_rounding(scale_input)
    # Preserve the correlation with a: the ideal interpolant remains in the
    # convex hull of its endpoints, even for signed cancellation.
    add_input=max(abs(a),abs(b))+scale_error
    return scale_error+_stage_rounding(add_input)


def phase_spans(ticks,phases,interpolation,duration):
    """Bound every integer tick of an already typed canonical phase track.

    Return exact keys/holds and bounded interior intervals separately. Work
    is proportional to keys, never duration; no wrapped interpolation or
    sample-based acceptance. The caller must charge its actual proof budget.
    """
    if (type(duration) is not int or not 1<=duration<=0xfffffffe
            or not ticks or len(ticks)!=len(phases)
            or interpolation not in ("linear","step")
            or any(type(t) is not int or not 0<=t<=duration for t in ticks)
            or any(a>=b for a,b in zip(ticks,ticks[1:]))):
        raise ValueError("invalid typed phase track")
    values=tuple(tuple(Q(v) for v in row) for row in phases)
    if any(len(row)!=2 or any(abs(v)>_MAX or 0<abs(v)<_NORMAL for v in row)
           for row in values):
        raise ValueError("expected finite canonical normal-or-zero phase controls")

    def hold(begin,end,value):
        return PhaseSpan(begin,end,tuple(map(abs,value)),(Q(0),Q(0)))

    if ticks[0]:
        yield hold(0,ticks[0]-1,values[0])
    for i,(tick,a) in enumerate(zip(ticks,values,strict=True)):
        if i==len(ticks)-1:
            yield hold(tick,duration,a)
            break
        next_tick,b=ticks[i+1],values[i+1]
        if interpolation=="step" or next_tick-tick==1:
            yield hold(tick,next_tick-1,a)
            continue
        yield hold(tick,tick,a)
        try:
            errors=tuple(_linear_error(x,y) for x,y in zip(a,b,strict=True))
        except ValueError as exc:
            raise ValueError(f"phase ticks {tick}..{next_tick}: {exc}") from exc
        yield PhaseSpan(tick+1,next_tick-1,
                        tuple(max(abs(x),abs(y)) for x,y in zip(a,b,strict=True)),errors)
