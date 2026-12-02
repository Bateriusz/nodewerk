"""Optional per-shot radial media and explicit display transfer for film."""
from dataclasses import dataclass
import math
import struct
from typing import Mapping

OPTION = "shot_atmosphere"
DIRECT_LINEAR = "direct-linear"
_MAX_DISTANCE = 2**20
_MIN_SPAN = 2**-12
FOG = 1
FOG_MISS = 2
DIRECT = 4
# Conservative authored scalar constants (two uint times, one flags word,
# six float values), rounded up per selector row. No packed scene change.
ROW_BYTES = 48


@dataclass(frozen=True)
class Fog:
    near: float
    span: float
    density: float
    color: tuple[float, float, float]
    saturated_miss: bool


@dataclass(frozen=True)
class ShotOptics:
    shot: str
    start: int
    end: int
    final: bool
    fog: Fog | None
    direct: bool


def authored(effects):
    return isinstance(effects, Mapping) and OPTION in effects and effects[OPTION] != []


def require_vendor_compatible(effects):
    if authored(effects):
        raise ValueError("DLSS/DLAA does not support shot_atmosphere; use native film")


def _scalar(value, name, low, high):
    if type(value) not in (int,float) or not low <= value <= high:
        raise ValueError(f"shot_atmosphere {name} must be finite in [{low}, {high}]")
    f, = struct.unpack("<f",struct.pack("<f",value))
    return f


def parse(effects, shots, *, production, feedback):
    if not authored(effects):
        return ()
    raw=effects[OPTION]
    if not production or feedback:
        raise ValueError("shot_atmosphere requires production-v1 without temporal feedback")
    if not isinstance(raw,list):
        raise ValueError("shot_atmosphere must be a list of shot records")
    lookup={shot.id:(index,shot) for index,shot in enumerate(shots)}
    result={}
    for item in raw:
        if not isinstance(item,Mapping) or not {"shot"}<=set(item)<={"shot","fog","transfer"}:
            raise ValueError("shot_atmosphere requires a shot and fog or transfer")
        name=item["shot"]
        if not isinstance(name,str) or name not in lookup or name in result:
            raise ValueError("shot_atmosphere requires unique authored shot IDs")
        index,shot=lookup[name]
        boundaries=shots[index:index+2]
        if any(s.transition!="cut" and s.transition_ticks for s in boundaries):
            raise ValueError("shot_atmosphere requires hard cuts around the selected shot")
        transfer=item.get("transfer","inherit")
        if transfer not in ("inherit",DIRECT_LINEAR):
            raise ValueError("shot_atmosphere transfer must be inherit or direct-linear")
        fog=None
        if "fog" in item:
            value=item["fog"]
            required={"near","span","density","color"}
            if not isinstance(value,Mapping) or not required<=set(value)<=required|{"miss"}:
                raise ValueError("shot_atmosphere fog requires near, span, density and color")
            miss=value.get("miss","unfogged")
            if miss not in ("unfogged","saturated"):
                raise ValueError("shot_atmosphere fog miss must be unfogged or saturated")
            color=value["color"]
            if not isinstance(color,list) or len(color)!=3:
                raise ValueError("shot_atmosphere fog color requires three RGB values")
            fog=Fog(_scalar(value["near"],"near",0,_MAX_DISTANCE),
                    _scalar(value["span"],"span",_MIN_SPAN,_MAX_DISTANCE),
                    _scalar(value["density"],"density",0,1),
                    tuple(_scalar(v,"color",0,1) for v in color),miss=="saturated")
        direct=transfer==DIRECT_LINEAR
        if fog is None and not direct:
            raise ValueError("shot_atmosphere shot has no fog or direct-linear transfer")
        result[name]=ShotOptics(name,shot.start_tick,shot.end_tick,index==len(shots)-1,fog,direct)
    return tuple(result[s.id] for s in shots if s.id in result)


def at(rows,tick):
    # Film admission already verifies a contiguous authored camera timeline.
    # Presentation time, never action/transport time, selects the record.
    return next((row for row in rows if row.start<=tick and (
                 tick<row.end or row.final and tick==row.end)),None)


def mix(fog,color,distance):
    if not all(map(math.isfinite,color)):
        return color # Preserve invalid RGB for the strict output validator.
    if distance is None:
        if not fog.saturated_miss:
            return color
        amount=fog.density
    else:
        f=min(1.,max(0.,(distance-fog.near)/fog.span))
        amount=(2*f-f*f)*fog.density
    if not amount:
        return color
    return tuple(v*(1-amount)+c*amount for v,c in zip(color,fog.color,strict=True))


def direct_transfer(image):
    # This transfer never authorizes or replaces the separate alpha marker.
    return [min(1.,max(0.,v)) if i%4!=3 and math.isfinite(v) else v for i,v in enumerate(image)]


def costs(rows):
    if not rows:
        return 0,0,0,0
    # Selector per launched lane, fog per shaded sample, transfer per
    # output pixel. Charge guards even outside an active shot.
    selector=24+8*len(rows)
    fog=48 if any(row.fog for row in rows) else 8
    transfer=16
    return selector,fog,transfer,ROW_BYTES*len(rows)


def emit(rows,literal):
    code=["struct FilmOptics { float3 fogColor; float nearDistance, span, density; uint flags; };",
          "FilmOptics filmOptics(uint t){",
          "    FilmOptics r=(FilmOptics)0;"]
    for row in rows:
        end="<=" if row.final else "<"
        code.append(f"    if(t>={row.start}u && t{end}{row.end}u){{")
        flags=DIRECT if row.direct else 0
        if fog:=row.fog:
            flags|=FOG|(FOG_MISS if fog.saturated_miss else 0)
            code.append(f"        r.fogColor={literal(fog.color)}; r.nearDistance={literal(fog.near)}; "
                        f"r.span={literal(fog.span)}; r.density={literal(fog.density)};")
        code.append(f"        r.flags={flags}u; return r;")
        code.append("    }")
    code.extend(("    return r;", "}",
        "float3 filmFog(float3 color,float d,FilmOptics o){",
        "    if((o.flags&1u)==0u || !all(isfinite(color)))return color;",
        "    precise float weight=o.density;",
        "    if(d<0.0){if((o.flags&2u)==0u)return color;}",
        "    else {",
        "        precise float p=saturate((d-o.nearDistance)/o.span);",
        "        precise float fade=2.0*p-p*p;",
        "        weight=fade*o.density;",
        "    }",
        "    if(weight==0.0)return color;",
        "    precise float3 fogged=color*(1.0-weight)+o.fogColor*weight;",
        "    return fogged;",
        "}",
        "float3 filmDirectLinear(float3 c){",
        "    return float3(isfinite(c.x)?saturate(c.x):c.x,",
        "                  isfinite(c.y)?saturate(c.y):c.y,",
        "                  isfinite(c.z)?saturate(c.z):c.z);",
        "}"))
    return "\n".join(code)+"\n"
