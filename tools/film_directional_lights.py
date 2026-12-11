"""Isolated binary32 reference for the optional #131 continuous half-vector.

This module does not admit a light, change graph parsing or select a renderer.
Every argument is a finite ray component from the caller's separately evaluated
unit-vector path. Graph/wire validation and native optical error are separate.
"""
from __future__ import annotations

import math
import struct

TAU = 2.0**-10


def _f32(value: float) -> float:
    return struct.unpack("<f",struct.pack("<f",value))[0]


def _ray_component(value: float) -> float:
    # Wide enough for the native rounding enclosure around each unit element.
    if type(value) not in (int,float) or abs(value)>2 or not math.isfinite(value):
        raise ValueError("half-vector requires finite bounded ray components")
    q=_f32(value)
    # Model DXIL flush-to-zero here; the interval proof must also admit gradual
    # subnormal arithmetic where applicable. This is not a bound on art.
    return q if abs(q)>=2.0**-126 else 0.0


def regularized_half_vector(toward, incident) -> tuple[float,float,float]:
    """Project h/tau onto the unit ball with explicit binary32 intermediates."""
    h=tuple(_ray_component(_ray_component(a)-_ray_component(b))
            for a,b in zip(toward,incident,strict=True))
    if len(h)!=3:
        raise ValueError("half-vector requires three components per ray")
    hx,hy,hz=h
    h2=_f32(_f32(_f32(hx*hx)+_f32(hy*hy))+_f32(hz*hz))
    length=_f32(math.sqrt(max(TAU*TAU,h2)))
    return tuple(_ray_component(a/length) for a in h)
