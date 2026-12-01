"""Finite, editable potential bands on the existing production-film surfaces."""
from __future__ import annotations

from dataclasses import dataclass
import math
import struct
from typing import Mapping


# Numerical envelope, not an authored instance or size ceiling. Within it
# the distance and field sum stay finite and periodic modes retain resolution.
LIMIT = 2**20
MIN_CORE = 2**-12
MIN_NORMAL = 2**-126


def _f32(value):
    """Round ordinary binary32; make both signs of denormals canonical zero."""
    try:
        rounded, = struct.unpack("<f", struct.pack("<f", value))
    except OverflowError:
        return math.copysign(math.inf, value)
    return 0.0 if abs(rounded) < MIN_NORMAL else rounded


def continue_band(distance, step):
    """Advance a deliberately skipped band by an actual nonnegative binary32 sample."""
    at = _f32(distance)
    following = _f32(at + _f32(step))
    if not following > distance and 0 < at < math.inf:
        bits, = struct.unpack("<I", struct.pack("<f", at))
        following, = struct.unpack("<f", struct.pack("<I", bits+1))
    return following


def _scalar(value, name):
    if type(value) not in (int, float) or not -LIMIT <= value <= LIMIT:
        raise ValueError(f"{name} must be finite in [-{LIMIT}, {LIMIT}]")
    return _f32(value)


def _vector(value, name):
    if not isinstance(value, list) or len(value) != 3:
        raise ValueError(f"{name} must be a vec3")
    return tuple(_scalar(x, name) for x in value)


@dataclass(frozen=True)
class Motion:
    amplitude: tuple[float, float, float]
    period_ticks: int
    phase_turns: float


@dataclass(frozen=True)
class Source:
    center: tuple[float, float, float]
    core: float
    strength: float
    motion: Motion | None


@dataclass(frozen=True)
class SurfaceMask:
    sources: tuple[Source, ...]
    mode: str
    scale: float
    bias: float
    window: tuple[float, float]
    edge_width: float
    edge_tint: tuple[float, float, float]

    @property
    def operations(self):
        # Charge a conservative per-possible-surface-contact upper bound.
        return 40+sum(72 + (45 if source.motion else 0) for source in self.sources)


def parse(doc):
    keys = {"sources", "mode", "scale", "bias", "window", "edge_width", "edge_tint"}
    if not isinstance(doc, Mapping) or set(doc) != keys:
        raise ValueError("surface_mask requires sources, mode, scale, bias, window, edge_width and edge_tint")
    if doc["mode"] not in ("linear", "sine", "repeat"):
        raise ValueError("surface_mask mode must be linear, sine or repeat")
    if not isinstance(doc["sources"], list) or not doc["sources"]:
        raise ValueError("surface_mask requires at least one source")
    sources = []
    for value in doc["sources"]:
        if (not isinstance(value, Mapping) or set(value) - {"center", "core", "strength", "motion"}
                or not {"center", "core", "strength"} <= set(value)):
            raise ValueError("surface_mask source requires center, core and strength")
        center = _vector(value["center"], "surface_mask center")
        core = _scalar(value["core"], "surface_mask core")
        if core < MIN_CORE:
            raise ValueError("surface_mask core is too small")
        motion = None
        if "motion" in value:
            m = value["motion"]
            if not isinstance(m, Mapping) or set(m) != {"amplitude", "period_ticks", "phase_turns"}:
                raise ValueError("surface_mask motion requires amplitude, period_ticks and phase_turns")
            period = m["period_ticks"]
            if type(period) is not int or not 1 <= period <= 0xfffffffe:
                raise ValueError("surface_mask period must be positive exact action ticks")
            amplitude = _vector(m["amplitude"], "surface_mask amplitude")
            if any(abs(a) + abs(b) > LIMIT for a, b in zip(center, amplitude)):
                raise ValueError("surface_mask swept source leaves the numerical envelope")
            phase = _scalar(m["phase_turns"], "surface_mask phase")
            motion = Motion(amplitude, period, _f32(phase % 1.0))
        sources.append(Source(center, core, _scalar(value["strength"], "surface_mask strength"), motion))
    scale = _scalar(doc["scale"], "surface_mask scale")
    bias = _scalar(doc["bias"], "surface_mask bias")
    if abs(bias) + abs(scale)*sum(abs(p.strength) for p in sources) > LIMIT:
        raise ValueError("surface_mask potential leaves the numerical envelope")
    window = doc["window"]
    if not isinstance(window, list) or len(window) != 2:
        raise ValueError("surface_mask window must have two ordered endpoints")
    lo, hi = (_scalar(x, "surface_mask window") for x in window)
    bounds = {"linear":(-LIMIT,LIMIT), "sine":(-1,1), "repeat":(0,1)}
    lower, upper = bounds[doc["mode"]]
    if not lower <= lo < hi <= upper:
        raise ValueError("surface_mask window endpoints are outside the mode or collapsed")
    edge = _scalar(doc["edge_width"], "surface_mask edge_width")
    if not 0 <= edge <= (hi-lo)*.5:
        raise ValueError("surface_mask edge_width must fit half the window")
    tint = _vector(doc["edge_tint"], "surface_mask edge_tint")
    if any(not 0 <= x <= 1 for x in tint):
        raise ValueError("surface_mask edge tint must be in [0,1]")
    return SurfaceMask(tuple(sources), doc["mode"], scale, bias, (lo, hi), edge, tint)


def source_center(source: Source, tick):
    """Canonical point and interval center from the same action-time phase."""
    m=source.motion
    if not m:
        return source.center
    tau=_f32(math.tau)
    fraction=_f32(_f32(int(tick)%m.period_ticks)/_f32(m.period_ticks))
    offset=_f32(math.sin(_f32(tau*_f32(fraction+m.phase_turns))))
    return tuple(_f32(a+_f32(offset*b)) for a,b in zip(source.center,m.amplitude))


def weight(mask: SurfaceMask, point, tick):
    """Return tint weight, or None for a rejected geometric surface sample."""
    point = tuple(map(_f32, point))
    if not all(map(math.isfinite, point)):
        return None
    potential = 0.0
    tau = _f32(math.tau)
    for source in mask.sources:
        center = source_center(source,tick)
        delta = [_f32(a-b) for a,b in zip(point,center)]
        x,y,z = (_f32(v*v) for v in delta)
        distance = _f32(math.sqrt(_f32(_f32(x+y)+z)))
        attenuation = _f32(source.core/max(source.core,distance))
        potential = _f32(potential + _f32(source.strength*attenuation))
    value = _f32(_f32(potential*mask.scale)+mask.bias)
    if mask.mode == "sine":
        value = _f32(math.sin(_f32(tau * _f32(value-math.floor(value)))))
    elif mask.mode == "repeat":
        value = _f32(value-math.floor(value))
    lo, hi = mask.window
    if not lo <= value <= hi:
        return None
    if not mask.edge_width:
        return 0.0
    edge = min(_f32(value-lo), _f32(hi-value))
    return max(0.0, _f32(1-_f32(edge/mask.edge_width)))


def motion_expression(source, tick, literal):
    """Exactly the native point evaluator's center in either proof path."""
    c=literal(source.center)
    if not (m:=source.motion):
        return c
    return (f"maskMovingCenter({c},{literal(m.amplitude)},{tick},"
            f"{m.period_ticks}u,{literal(m.phase_turns)})")


def emit(scene, literal):
    used = {obj.material for obj in scene.objects.values()}
    active = [(i, m.surface_mask) for i, (name, m) in enumerate(scene.materials.items())
              if name in used and m.surface_mask]
    if not active:
        return ""
    rows = ["bool hasFilmSurfaceMask(uint m){switch(m){"]
    rows.extend(f"case {index}u:" for index, _ in active)
    rows.append("return true;default:return false;}}")
    rows.append("float maskFlush(float v){return (asuint(v)&0x7f800000u)==0u?0.0:v;}")
    rows.append("float maskWrap(float v){precise float lo=floor(v),r=v-lo;return maskFlush(r);}")
    rows.append("float3 maskFlush3(float3 v){return float3(maskFlush(v.x),maskFlush(v.y),maskFlush(v.z));}")
    rows.append("[noinline] float maskTimedSin(float phase){"
                "precise float wave=maskFlush(sin(maskFlush(6.28318530718*phase)));return wave;}")
    rows.append("float3 maskMovingCenter(float3 c,float3 amplitude,uint tick,uint period,float offset){"
                "precise float phase=maskFlush(maskFlush(float(tick%period)/float(period))+offset);"
                "precise float3 center=maskFlush3(c+maskFlush3(amplitude*maskTimedSin(phase)));return center;}")

    rows.append("float filmMaskDistance(float3 p,float3 c){"
                "precise float3 d=maskFlush3(p-c);precise float x=maskFlush(d.x*d.x),"
                "y=maskFlush(d.y*d.y),z=maskFlush(d.z*d.z);"
                "precise float dist=maskFlush(sqrt(maskFlush(maskFlush(x+y)+z)));return dist;}")
    rows.append("float4 sampleFilmSurfaceMask(uint m,float3 p,uint a){"
                "if(!all(isfinite(p)))return float4(0,0,0,-1);p=maskFlush3(p);switch(m){")
    for index, mask in active:
        rows.append(f"case {index}u:{{precise float f=0;")
        for i,source in enumerate(mask.sources):
            expression=literal(source.center)
            if motion := source.motion:
                expression=motion_expression(source,"a",literal)
            core,strength=literal(source.core),literal(source.strength)
            rows.append(f"precise float3 center{i}=maskFlush3({expression});"
                        f"precise float gain{i}=maskFlush({core}/max({core},filmMaskDistance(p,center{i})));"
                        f"f=maskFlush(f+maskFlush(({strength})*gain{i}));")
        rows.append(f"f=maskFlush(maskFlush(f*({literal(mask.scale)}))+({literal(mask.bias)}));")
        if mask.mode == "sine":
            rows.append("f=maskFlush(sin(maskFlush(6.28318530718*maskWrap(f))));")
        elif mask.mode == "repeat":
            rows.append("f=maskWrap(f);")
        lo,hi=map(literal,mask.window)
        rows.append(f"if(!(f>=({lo}) && f<=({hi})))return float4(0,0,0,-1);")
        edge = (f"saturate(maskFlush(1-maskFlush(min(maskFlush(f-({lo})),maskFlush(({hi})-f))/{literal(mask.edge_width)})))"
                if mask.edge_width > 0 else "0")
        rows.append(f"return float4({literal(mask.edge_tint)},{edge});}}")
    rows.append("default:return float4(0,0,0,0);}}")
    return "\n".join(rows)


def require_vendor_status_compatible(scene):
    """Vendor RGB/guide transfers cannot preserve an unresolved ray marker."""
    used={row.get("material") for row in scene.get("objects",()) if isinstance(row,Mapping)}
    if any(row.get("id") in used and row.get("surface_mask") is not None
           for row in scene.get("materials",()) if isinstance(row,Mapping)):
        raise ValueError("DLSS/DLAA cannot preserve masked film ray diagnostics; use Common")
