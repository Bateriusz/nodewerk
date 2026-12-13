"""Literal selected-field helpers; no resource, command or player ABI changes."""
from __future__ import annotations

import math
import re
import struct


def _identifier(name):
    if not isinstance(name, str) or re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name) is None:
        raise ValueError("convex_fields: invalid generated helper name")
    return name


def _float_word(value):
    try:
        packed = struct.pack("<f", value)
    except (OverflowError, struct.error):
        raise ValueError("convex_fields: coefficient is not finite binary32") from None
    rounded = struct.unpack("<f", packed)[0]
    if (not math.isfinite(rounded) or rounded != value
            or 0 < abs(rounded) < 2.0**-126):
        raise ValueError("convex_fields: helper requires canonical normal-or-zero binary32 words")
    return struct.unpack('<I', packed)[0]


def float_literal(value):
    """Retain the admitted normal-or-zero binary32 word, including signed zero."""
    return f"asfloat(0x{_float_word(value):08x}u)"


def constant_literal(value):
    """An exact hexadecimal float literal, including negative zero.

    Unlike an asfloat intrinsic in a local static array initializer, this is
    a compile-time constant under the pinned HLSL compiler. Every digit is
    binary, so there is no intervening decimal rounding decision.
    """
    _float_word(value)
    return float(value).hex()+"f"


def clip_function(name, planes, scale_min, scale_max, *, empty=False):
    """Emit one scalar helper returning local t, with one endpoint plane pass."""
    name = _identifier(name)
    signature = (f"[noinline] float {name}(float ox,float oy,float oz,float dx,float dy,float dz,"
                 "float begin,float end,float scale,float rayEnd)")
    if empty:
        return signature + "{return -1.0;}"
    if not 2.0**-40 <= scale_min <= scale_max <= 2.0**60:
        raise ValueError("convex_fields: certified scale interval is outside the safe domain")
    lower, upper = float_literal(scale_min), float_literal(scale_max)
    if not planes:
        raise ValueError("convex_fields: a nonempty selected root requires planes")
    records = []
    for plane in planes:
        if len(plane) != 4:
            raise ValueError("convex_fields: expected four canonical plane components")
        records.append(tuple(map(constant_literal, plane)))
    axes=("planeX","planeY","planeZ","planeOffset")
    # Separate constant scalar arrays avoid both lazy per-thread stores and
    # the redundant four-component address arithmetic of an indexed float4.
    literals = "\n".join(f"    static const float {axis}[{len(records)}]={{"
                         + ",".join(row[i] for row in records)+"};"
                         for i,axis in enumerate(axes))
    return signature + f"""{{
    if(!(all(isfinite(float4(ox,oy,oz,begin))) &&
         all(isfinite(float4(dx,dy,dz,end))) &&
         isfinite(scale) && isfinite(rayEnd) &&
         scale>={lower} && scale<={upper} && begin>=0.0 && rayEnd>0.0))return -1.0;
    precise float finiteProduct=rayEnd*scale;
    float upperEnd=asfloat(asuint(finiteProduct)+1u);
    end=min(end,upperEnd);
    if(begin>end)return -1.0;
    precise float x0=ox+dx*begin,y0=oy+dy*begin,z0=oz+dz*begin;
    precise float x1=ox+dx*end,y1=oy+dy*end,z1=oz+dz*end;
{literals}
    float enter=0.0,leave=1.0;
    bool outside=false,on=false,exitDefined=false;
    [loop] for(uint j=0;j<{len(records)}u;++j){{
        float4 p=float4(planeX[j],planeY[j],planeZ[j],planeOffset[j]);
        precise float a=((p.x*x0+p.y*y0)+p.z*z0)-p.w;
        precise float b=((p.x*x1+p.y*y1)+p.z*z1)-p.w;
        outside=outside||(a>0.0);on=on||(a==0.0);
        if(a>0.0&&b>0.0)return -1.0;
        if(a>0.0&&b<=0.0){{
            precise float denominator=a-b;
            precise float fraction=a/denominator;
            enter=max(enter,b==0.0?1.0:saturate(fraction));
        }}else if(a<=0.0&&b>0.0){{
            precise float denominator=a-b;
            precise float fraction=a/denominator;
            leave=min(leave,a==0.0?0.0:saturate(fraction));exitDefined=true;
        }}else if(a<0.0&&b==0.0)exitDefined=true;
    }}
    if(enter>leave)return -1.0;
    float fraction;
    if(outside)fraction=enter;
    else if(on)fraction=0.0;
    else if(exitDefined)fraction=leave;
    else return -1.0;
    precise float span=end-begin;
    precise float localDistance=begin+span*fraction;
    return localDistance;
}}"""


def normal_function(name="convexNormal"):
    """Inline selected normal guard, evaluated after the existing six samples."""
    name = _identifier(name)
    return f"""float3 {name}(float3 g){{
    if(!all(isfinite(g)))return float3(0,0,0);
    precise float m=max(abs(g.x),max(abs(g.y),abs(g.z)));
    if(m<asfloat(0x00800000u)||m>asfloat(0x7b800000u))return float3(0,0,0);
    precise float x=g.x/m,y=g.y/m,z=g.z/m;
    precise float square=(x*x+y*y)+z*z;
    precise float length=sqrt(square);
    precise float nx=x/length,ny=y/length,nz=z/length;
    return float3(nx,ny,nz);
}}"""
