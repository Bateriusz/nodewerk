"""Optional bounded three-lobe diffuse response for shared film materials.

Bindings reuse named scene lights and their presentation-time gates. A
binding without a direction uses linear point falloff; a binding with a
unit vector toward the source is directional. This is a diffuse-only,
unshadowed response, not a change to the default inverse-square lighting.
"""
from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Mapping


MAX_BINDINGS=8
MAX_RADIANCE=64.0


@dataclass(frozen=True)
class Binding:
    light: str
    middle: tuple[float,float,float]
    back: tuple[float,float,float]
    toward: tuple[float,float,float] | None
    linear_range: float | None


@dataclass(frozen=True)
class DiffuseLobes:
    ambient: tuple[float,float,float]
    bindings: tuple[Binding,...]


def _color(value):
    if (not isinstance(value,list) or len(value)!=3 or
            any(type(v) not in (int,float) or not 0<=v<=MAX_RADIANCE for v in value)):
        raise ValueError("diffuse_lobes colors must be finite RGB between 0 and 64")
    return tuple(map(float,value))


def parse(value):
    if not isinstance(value,Mapping) or set(value)!={"ambient","bindings"}:
        raise ValueError("diffuse_lobes requires ambient and bindings")
    bindings=value["bindings"]
    if not isinstance(bindings,list) or not 1<=len(bindings)<=MAX_BINDINGS:
        raise ValueError("diffuse_lobes requires 1..8 named light bindings")
    result=[];used=set()
    for b in bindings:
        keys={"light","middle","back"}
        if not isinstance(b,Mapping) or not keys<=set(b)<=keys|{"toward","linear_range"}:
            raise ValueError("diffuse_lobes binding requires light, middle and back")
        if ("toward" in b)==("linear_range" in b):
            raise ValueError("diffuse_lobes requires exactly one direction or linear point range")
        key=b["light"]
        if not isinstance(key,str) or not key or key in used:
            raise ValueError("diffuse_lobes light IDs must be unique nonempty strings")
        used.add(key)
        toward=None
        if "toward" in b:
            raw=b["toward"]
            if (not isinstance(raw,list) or len(raw)!=3 or
                    any(type(v) not in (int,float) or not -1<=v<=1 for v in raw)):
                raise ValueError("diffuse_lobes toward requires a finite nonzero direction")
            size=math.hypot(*raw)
            if not .5<=size<=2.:
                raise ValueError("diffuse_lobes toward requires a finite nonzero direction")
            toward=tuple(x/size for x in raw)
        reach=b.get("linear_range")
        if "linear_range" in b and (type(reach) not in (int,float) or not 0<reach<=2**20):
            raise ValueError("diffuse_lobes linear point range is outside the numerical envelope")
        result.append(Binding(key,_color(b["middle"]),_color(b["back"]),toward,reach))
    return DiffuseLobes(_color(value["ambient"]),tuple(result))


def validate(model,lights):
    for binding in model.bindings:
        if binding.light not in lights:
            raise ValueError(f"diffuse_lobes light '{binding.light}' is missing")
        source=lights[binding.light]
        if (source.type!="point" or not 0<=source.intensity<=MAX_RADIANCE or
                not all(0<=v<=MAX_RADIANCE for v in source.color)):
            raise ValueError("diffuse_lobes requires bounded point records for named light data")
        if binding.toward is not None and source.position_track is not None:
            raise ValueError("diffuse_lobes directional bindings cannot use position tracks")


def evaluate(model,lights,position,normal,tick,gains,epsilon):
    energy=list(model.ambient)
    for binding in model.bindings:
        light=lights[binding.light]
        intensity=light.intensity*gains.get(light.id,1.)
        if not intensity:
            continue
        toward=binding.toward
        if toward is None:
            pos=light.position_track.value_at(tick) if light.position_track else light.position
            delta=tuple(a-b for a,b in zip(pos,position,strict=True))
            d=math.hypot(*delta)
            reach=binding.linear_range
            if not epsilon<=d<reach:
                continue
            toward=tuple(a/d for a in delta)
            intensity*=max(0.,1.-d/reach)
        cosine=min(1.,max(-1.,sum(x*y for x,y in zip(normal,toward,strict=True))))
        for i in range(3):
            energy[i]+=intensity*(max(0.,cosine)*light.color[i] +
                         (1.-abs(cosine))*binding.middle[i]+max(0.,-cosine)*binding.back[i])
    return energy


def _used_models(scene):
    object_ids={}
    for index,obj in enumerate(scene.objects.values()):
        if scene.materials[obj.material].diffuse_lobes:
            object_ids.setdefault(obj.material,[]).append(index)
    return object_ids


def require_static_qualification(scene,settings,profile):
    """Admit only the inputs the historical static lobe lowering represents."""
    models=_used_models(scene)
    if not models:
        return
    singular=settings.get("flash")
    entries=settings.get("flashes",[])
    if not isinstance(entries,list):
        raise ValueError("flashes must be an ordered list")
    flashing={entry.get("light") for entry in ([singular] if singular else [])+entries
              if isinstance(entry,Mapping) and isinstance(entry.get("light"),str)}
    for name in models:
        for binding in scene.materials[name].diffuse_lobes.bindings:
            source=scene.lights[binding.light]
            if source.position_track is not None:
                raise ValueError(f"{profile} diffuse_lobes require static named light positions; use production-v1")
            if binding.light in flashing:
                raise ValueError(f"{profile} diffuse_lobes cannot use named light flash gates; use production-v1")


def admission_work(scene,*,production):
    """Bound the direct named-light branch per shaded (not shadow) hit."""
    models=_used_models(scene)
    if not models:
        return 0,0
    # Production switches on a material index from the packed scene;
    # qualification emits a case label for each bound object instead.
    # Charge all labels plus the lookup and exclusive branch setup.
    selector=12+(len(models) if production else sum(map(len,models.values())))
    selected=[scene.materials[name].diffuse_lobes.bindings for name in models]
    # Conservative scalar-equivalent weights: a prepared light has eight
    # scalar lanes, even before its intensity gate. Each surviving lobe
    # does dot/clamp, three angular weights, and three RGB blends. A point
    # binding also subtracts, measures, normalizes, and attenuates.
    return max(map(len,selected)),selector+max(
        sum(96 if b.toward is None else 64 for b in bindings) for bindings in selected)


def emit(scene,literal,production):
    """Emit a bounded exclusive response branch without extending light ABI."""
    object_ids=_used_models(scene)
    material_ids={name:i for i,name in enumerate(scene.materials)}
    if not object_ids:
        return ""
    light_ids={name:i for i,name in enumerate(scene.lights)}
    selector="word(sceneObject(hit.objectId)+8)" if production else "hit.objectId"
    rows=[f"    switch({selector}){{"]
    for name,ids in object_ids.items():
        keys=[material_ids[name]] if production else ids
        rows.extend(f"    case {k}u:" for k in keys)
        model=scene.materials[name].diffuse_lobes
        rows.append(f"    {{float3 lobes={literal(model.ambient)};")
        for b in model.bindings:
            if production:
                rows.append(f"    {{Light l=readPreparedLight(stateBase,{light_ids[b.light]}u);")
            else:
                # The admission guard allows only literal sources in
                # qualification. Do not fetch through the legacy lightAt
                # switch, whose flash predicate grows with the cue ledger.
                l=scene.lights[b.light]
                rows.append(f"    {{Light l=(Light)0;l.position={literal(l.position)};"
                            f"l.color={literal(l.color)};l.intensity={literal(l.intensity)};"
                            f"l.range={literal(l.range)};")
            if b.toward is None:
                rows.append(f"      float reach={literal(b.linear_range)};"
                            "float3 delta=l.position-hit.position;float d=length(delta);"
                            "if(l.intensity!=0 && d>=EPS && d<reach){"
                            "float c=clamp(dot(hit.normal,delta/d),-1.0,1.0);"
                            "float a=l.intensity*saturate(1.0-d/reach);")
            else:
                rows.append(f"      if(l.intensity!=0){{float c=clamp(dot(hit.normal,{literal(b.toward)}),-1.0,1.0);"
                            "float a=l.intensity;")
            rows.append(f"      lobes+=a*(max(c,0.0)*l.color+(1.0-abs(c))*{literal(b.middle)}+"
                        f"max(-c,0.0)*{literal(b.back)});}}}}")
        rows.append("    return m.base*lobes+m.emission;}")
    rows.append("    }")
    return "\n".join(rows)+"\n"
