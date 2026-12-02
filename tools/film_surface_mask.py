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

# Admission weights are conservative scalar-equivalent operations, not
# durations. A cached center uses three shared reads plus register moves.
MOTION_WORK = 45
CACHED_CENTER_WORK = 6
CENTER_SLOT_BYTES = 16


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
class BiasRamp:
    start_tick: int
    end_tick: int
    start_value: float
    end_value: float


@dataclass(frozen=True)
class SurfaceMask:
    sources: tuple[Source, ...]
    mode: str
    scale: float
    bias: float
    window: tuple[float, float]
    edge_width: float
    edge_tint: tuple[float, float, float]
    bias_ramp: BiasRamp | None = None
    tint_window: tuple[float, float] | None = None

    @property
    def operations(self):
        # Charge a conservative per-possible-surface-contact upper bound.
        return (40+sum(72 + (MOTION_WORK if source.motion else 0) for source in self.sources)
                +(20 if self.bias_ramp else 0)+(4 if self.tint_window else 0))


def parse(doc):
    keys = {"sources", "mode", "scale", "bias", "window", "edge_width", "edge_tint"}
    optional={"bias_ramp","tint_window"}
    if not isinstance(doc, Mapping) or not keys<=set(doc)<=keys|optional:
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
    ramp=None
    if "bias_ramp" in doc:
        r=doc["bias_ramp"]
        if not isinstance(r,Mapping) or set(r)!={"start_tick","end_tick","start_value","end_value"}:
            raise ValueError("surface_mask bias_ramp requires exact start/end ticks and values")
        start,end=r["start_tick"],r["end_tick"]
        if type(start) is not int or type(end) is not int or not 0<=start<end<=0xfffffffe:
            raise ValueError("surface_mask bias_ramp ticks must be strictly ordered uint32 action ticks")
        a,b=(_scalar(r[k],"surface_mask bias_ramp value") for k in ("start_value","end_value"))
        ramp=BiasRamp(start,end,a,b)
    max_bias=max(abs(bias),abs(ramp.start_value),abs(ramp.end_value)) if ramp else abs(bias)
    if max_bias + abs(scale)*sum(abs(p.strength) for p in sources) > LIMIT:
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
    color_window=None
    if "tint_window" in doc:
        window=doc["tint_window"]
        if edge:
            raise ValueError("surface_mask tint_window and nonzero edge_width are mutually exclusive")
        if not isinstance(window,list) or len(window)!=2:
            raise ValueError("surface_mask tint_window must have two ordered endpoints")
        a,b=(_scalar(x,"surface_mask tint_window") for x in window)
        if not lower<=a<b<=upper:
            raise ValueError("surface_mask tint_window endpoints are outside the mode or collapsed")
        color_window=(a,b)
    return SurfaceMask(tuple(sources), doc["mode"], scale, bias, (lo, hi), edge, tint,ramp,color_window)


def bias_at(mask: SurfaceMask, tick):
    """The same rounded affine action-time value used by point and proof."""
    r=mask.bias_ramp
    if r is None:return mask.bias
    at=int(tick)
    if at<=r.start_tick:return r.start_value
    if at>=r.end_tick:return r.end_value
    fraction=_f32(_f32(at-r.start_tick)/_f32(r.end_tick-r.start_tick))
    bias=_f32(r.start_value+_f32(_f32(r.end_value-r.start_value)*fraction))
    return min(max(r.start_value,r.end_value),max(min(r.start_value,r.end_value),bias))


def bias_expression(mask, tick, literal):
    r=mask.bias_ramp
    if r is None:return literal(mask.bias)
    return (f"maskBiasRamp({tick},{r.start_tick}u,{r.end_tick}u,"
            f"{literal(r.start_value)},{literal(r.end_value)})")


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
    value = _f32(_f32(potential*mask.scale)+bias_at(mask,tick))
    if mask.mode == "sine":
        value = _f32(math.sin(_f32(tau * _f32(value-math.floor(value)))))
    elif mask.mode == "repeat":
        value = _f32(value-math.floor(value))
    lo, hi = mask.window
    if not lo <= value <= hi:
        return None
    if mask.tint_window:
        return float(mask.tint_window[0]<value<mask.tint_window[1])
    if not mask.edge_width:
        return 0.0
    edge = min(_f32(value-lo), _f32(hi-value))
    return max(0.0, _f32(1-_f32(edge/mask.edge_width)))


def motion_layout(scene):
    """One deterministic slot per used, moving source, not per ray/object."""
    used={obj.material for obj in scene.objects.values()}
    sources=dict.fromkeys(source for name,material in scene.materials.items() if name in used
                          and material.surface_mask for source in material.surface_mask.sources if source.motion)
    return {source:index for index,source in enumerate(sources)}


def motion_prepare_work(layout, lanes):
    # Charge all workgroup lanes' tests plus one complete source evaluation
    # and four shared writes per slot to even a single output pixel. The
    # signed scene bounds and workgroup-local storage admission are separate.
    return len(layout)*(lanes+MOTION_WORK+4)+2*lanes if layout else 0


def contact_work(mask, layout):
    return mask.operations - sum(MOTION_WORK-CACHED_CENTER_WORK for s in mask.sources if s in layout)


def motion_expression(source, tick, literal, *, layout=None):
    """Exactly the native point evaluator's center in either proof path."""
    if layout and source in layout:
        return f"asfloat(cachedFilmMaskCenters[{layout[source]}u].xyz)"
    c=literal(source.center)
    if not (m:=source.motion):
        return c
    return (f"maskMovingCenter({c},{literal(m.amplitude)},{tick},"
            f"{m.period_ticks}u,{literal(m.phase_turns)})")


def emit(scene, literal, *, motion_cache=None):
    used = {obj.material for obj in scene.objects.values()}
    active = [(i, m.surface_mask) for i, (name, m) in enumerate(scene.materials.items())
              if name in used and m.surface_mask]
    if not active:
        return ""
    rows = ["bool hasFilmSurfaceMask(uint m){switch(m){"]
    rows.extend(f"case {index}u:" for index, _ in active)
    rows.append("return true;default:return false;}}")
    rows.append("float maskFlush(float v){return (asuint(v)&0x7f800000u)==0u?0.0:v;}")
    if any(m.bias_ramp for _,m in active):
        rows.append("float maskBiasRamp(uint tick,uint first,uint last,float a,float b){"
                    "if(tick<=first)return a;if(tick>=last)return b;"
                    "precise float fraction=maskFlush(float(tick-first)/float(last-first));"
                    "precise float slope=maskFlush(b-a);"
                    "precise float v=maskFlush(a+maskFlush(slope*fraction));"
                    "return clamp(v,min(a,b),max(a,b));}")
    rows.append("float maskWrap(float v){precise float lo=floor(v),r=v-lo;return maskFlush(r);}")
    rows.append("float3 maskFlush3(float3 v){return float3(maskFlush(v.x),maskFlush(v.y),maskFlush(v.z));}")
    rows.append("[noinline] float maskTimedSin(float phase){"
                "precise float wave=maskFlush(sin(maskFlush(6.28318530718*phase)));return wave;}")
    rows.append("float3 maskMovingCenter(float3 c,float3 amplitude,uint tick,uint period,float offset){"
                "precise float phase=maskFlush(maskFlush(float(tick%period)/float(period))+offset);"
                "precise float3 center=maskFlush3(c+maskFlush3(amplitude*maskTimedSin(phase)));return center;}")
    if motion_cache:
        rows.append(f"groupshared uint4 cachedFilmMaskCenters[{len(motion_cache)}];")
        rows.append("void prepareFilmMaskCenters(uint lane,uint action){")
        for source,index in motion_cache.items():
            value=motion_expression(source,"action",literal)
            rows.append(f"    if(lane=={index}u%(GROUP_X*GROUP_Y))"
                        f"cachedFilmMaskCenters[{index}u]=uint4(asuint({value}),0u);")
        rows.append("}")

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
                expression=motion_expression(source,"a",literal,layout=motion_cache)
            core,strength=literal(source.core),literal(source.strength)
            rows.append(f"precise float3 center{i}=maskFlush3({expression});"
                        f"precise float gain{i}=maskFlush({core}/max({core},filmMaskDistance(p,center{i})));"
                        f"f=maskFlush(f+maskFlush(({strength})*gain{i}));")
        rows.append(f"f=maskFlush(maskFlush(f*({literal(mask.scale)}))+({bias_expression(mask,'a',literal)}));")
        if mask.mode == "sine":
            rows.append("f=maskFlush(sin(maskFlush(6.28318530718*maskWrap(f))));")
        elif mask.mode == "repeat":
            rows.append("f=maskWrap(f);")
        lo,hi=map(literal,mask.window)
        rows.append(f"if(!(f>=({lo}) && f<=({hi})))return float4(0,0,0,-1);")
        edge = (f"saturate(maskFlush(1-maskFlush(min(maskFlush(f-({lo})),maskFlush(({hi})-f))/{literal(mask.edge_width)})))"
                if mask.edge_width > 0 else "0")
        if mask.tint_window:
            start,end=map(literal,mask.tint_window)
            edge=f"((f>({start}) && f<({end}))?1.0:0.0)"
        rows.append(f"return float4({literal(mask.edge_tint)},{edge});}}")
    rows.append("default:return float4(0,0,0,0);}}")
    return "\n".join(rows)


def require_vendor_status_compatible(scene):
    """Vendor RGB/guide transfers cannot preserve an unresolved ray marker."""
    used={row.get("material") for row in scene.get("objects",()) if isinstance(row,Mapping)}
    if any(row.get("id") in used and row.get("surface_mask") is not None
           for row in scene.get("materials",()) if isinstance(row,Mapping)):
        raise ValueError("DLSS/DLAA cannot preserve masked film ray diagnostics; use Common")
