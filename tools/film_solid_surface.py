"""Compiler-owned stationary solid surface color/normal fields, no NFS ABI."""
from __future__ import annotations

from dataclasses import dataclass
import json
import math
import struct

from film_wire_numeric import FLOAT32_MAX, FLOAT32_NORMAL_MIN, fp32
import film_wire_transform


KEY = "solid_surface"
MARKER = "#define NW_SOLID_SURFACE_V1 1"
# Conservative forward error of the small projected-phase/normal expression.
_MARGIN = 64 * 2.0**-24
# An interval reaching this error cannot prove 1/256-period phase resolution.
_PHASE_RESOLUTION = 1.0 / 256


@dataclass(frozen=True)
class Field:
    axes: tuple[tuple[float, ...], ...]
    phase: tuple[float, ...]


@dataclass(frozen=True)
class Surface:
    color: tuple[Field, tuple[float, ...], tuple[float, ...]] | None
    bump: tuple[Field, float] | None


def strict_production(raw):
    """Retain pre-existing JSON behavior unless this specific option was authored."""
    duplicates = []
    patterned = False

    def pairs(items):
        nonlocal patterned
        d = {}
        for key, value in items:
            if key == KEY:
                patterned = True
            if key in d:
                duplicates.append(key)
            d[key] = value
        return d

    value = json.loads(raw, object_pairs_hook=pairs)
    if patterned and isinstance(value, dict) and KEY in value and duplicates:
        raise ValueError(f"{KEY}: duplicate authored JSON field {duplicates[0]!r}")
    return value


def _object(raw, wanted, context):
    if not isinstance(raw, dict) or set(raw) != set(wanted):
        raise ValueError(f"{context}: expected exactly {', '.join(wanted)}")


def _scalar(value, name):
    if type(value) not in (int, float):
        raise ValueError(f"{name}: expected finite binary32 number")
    try:
        converted = fp32(value)
    except (OverflowError, struct.error):
        raise ValueError(f"{name}: expected finite binary32 number") from None
    if not math.isfinite(converted) or (value != 0 and abs(converted)<FLOAT32_NORMAL_MIN):
        raise ValueError(f"{name}: expected finite normal binary32 number or zero")
    return converted if converted else 0.0


def _vec(value, count, name):
    if not isinstance(value, list) or len(value) != count:
        raise ValueError(f"{name}: expected a {count}-component array")
    return tuple(_scalar(v, name) for v in value)


def _dot(a, b):
    return sum(x*y for x,y in zip(a,b,strict=True))


def _field(raw, name):
    axes = raw["axes"]
    if not isinstance(axes, list) or len(axes)!=2:
        raise ValueError(f"{name}: expected a 2-by-3 local projection")
    u,v = (_vec(row, 3, name+".axes") for row in axes)
    cross = tuple(u[i]*v[j]-u[j]*v[i] for i,j in ((1,2),(2,0),(0,1)))
    if math.hypot(*cross) <= _MARGIN*math.hypot(*u)*math.hypot(*v):
        raise ValueError(f"{name}: local projection axes are degenerate")
    return Field((u,v), _vec(raw["phase"], 2, name+".phase"))


def _material_extent(box, inverse, context):
    # Starting with the existing admitted local SDF envelope, bound the
    # actual packed-affine image of that envelope in world space. Add the
    # rounding margin of the shading-only world→local conversion, including
    # the magnitude of the terms that may cancel under large translations.
    lo,hi=film_wire_transform.static_bounds((box.minimum,box.maximum),inverse)
    w=tuple(max(abs(a),abs(b)) for a,b in zip(lo,hi,strict=True))
    terms=tuple(abs(row[3])+sum(abs(row[i])*w[i] for i in range(3)) for row in inverse[:3])
    if not all(math.isfinite(x) and x*(1+_MARGIN)<FLOAT32_MAX for x in (*w,*terms)):
        raise ValueError(f"{context}: canonical shading coordinate is not safely representable")
    return tuple(max(abs(a),abs(b))+m*_MARGIN
                 for a,b,m in zip(box.minimum,box.maximum,terms,strict=True))


def _bounds(field, extent, inverse, height, context):
    # Certify unrelated color and bump phases at the canonical material point.
    magnitude = [abs(p)+sum(abs(a)*x for a,x in zip(row,extent,strict=True))
                 for p,row in zip(field.phase, field.axes, strict=True)]
    if not all(math.isfinite(x) and _MARGIN*x < _PHASE_RESOLUTION for x in magnitude):
        raise ValueError(f"{context}: projected phase would lose binary32 period precision")
    if height is not None:
        # max |g'| < 4 and max |g| = 1; absolute pre-cancellation terms.
        # Keep the arithmetic margin well below the unit normal component.
        m = 4*abs(height)*sum(abs(row[i])*abs(inverse[i][j])
                             for row in field.axes for i in range(3) for j in range(3))
        if not math.isfinite(m) or _MARGIN*max(m,1.) >= .25:
            raise ValueError(f"{context}: world bump gradient is not safely representable")


def admit(settings, scene, dispatch, bounds, epsilon, feedback, emitter):
    if KEY not in settings:
        return None
    raw = settings[KEY]
    _object(raw, ("version","materials"), KEY)
    if type(raw["version"]) is not int or raw["version"] != 1:
        raise ValueError(f"{KEY}: unsupported version")
    rows = raw["materials"]
    if not isinstance(rows, dict) or not rows:
        raise ValueError(f"{KEY}: expected nonempty material bindings")
    if (dispatch.profile!="production-v1" or feedback is not None or emitter is not None
            or "analytic_surfaces" in settings or "media" in settings):
        raise ValueError(f"{KEY}: requires an ordinary stateless solid film")
    inverses = film_wire_transform.cached(scene)
    by_mat = {}
    for obj in scene.objects.values():
        by_mat.setdefault(obj.material, []).append(obj)
    result = {}
    for material in scene.materials:  # exactly the ordering in film_scene_table.pack
        if material not in rows:
            continue
        rawmat = rows[material]
        name = f"{KEY} material {material!r}"
        if not isinstance(rawmat,dict) or not rawmat or not set(rawmat)<={"color","bump"}:
            raise ValueError(f"{name}: expected color and/or bump")
        color=bump=None
        if "color" in rawmat:
            d=rawmat["color"]
            _object(d, ("axes","phase","low","high"), name+".color")
            lo,hi=(_vec(d[key],3,name+".color."+key) for key in ("low","high"))
            if not all(0<=v<=1 for v in (*lo,*hi)):
                raise ValueError(f"{name}: linear color endpoints must be in [0,1]")
            color=_field(d,name+".color"),lo,hi
        if "bump" in rawmat:
            d=rawmat["bump"]
            _object(d, ("axes","phase","height"), name+".bump")
            bump=_field(d,name+".bump"),_scalar(d["height"],name+".bump.height")
        for obj in by_mat.get(material,()):
            if obj.id not in inverses:
                raise ValueError(f"{name}: {obj.id!r} requires an isolated world-static instance with canonical inverse (tracked ancestry or dependent)")
            box=bounds[obj.geometry].expanded(4*epsilon)
            extent=_material_extent(box,inverses[obj.id],name)
            if color:
                _bounds(color[0],extent,inverses[obj.id],None,name+".color")
            if bump:
                _bounds(bump[0],extent,inverses[obj.id],bump[1],name+".bump")
        if material not in by_mat:
            raise ValueError(f"{name}: bound material is not used by a solid")
        if bump and not bump[1]:
            bump=None
        if color or bump:
            result[material]=Surface(color,bump)
    if rows.keys()-scene.materials.keys():
        raise ValueError(f"{KEY}: unknown solid material {sorted(rows.keys()-scene.materials.keys())[0]!r}")
    return result


def _round(value):
    x=fp32(value)
    return math.copysign(0.,x) if abs(x)<FLOAT32_NORMAL_MIN else x


def _affine(row,p):
    x,y,z=(_round(_round(a)*b) for a,b in zip(row[:3],p,strict=True))
    return _round(_round(_round(x+y)+z)+_round(row[3]))


def material_point(inverse,world):
    """Common's shading-only material position; never fed back into a ray."""
    p=tuple(map(_round,world))
    return tuple(_affine(row,p) for row in inverse[:3])


def _pulse(x):
    f=_round(x-math.floor(x))
    return 16*f*f*(1-f)*(1-f),32*f*(1-f)*(1-2*f)


def _sample(field, p):
    (a,da),(b,db)=(_pulse(_affine((*row,phase),p)) for row,phase in zip(field.axes,field.phase,strict=True))
    return a*b,tuple(da*b*field.axes[0][i]+db*a*field.axes[1][i] for i in range(3))


def response(config, inverse, p, geometric, albedo):
    normal=geometric
    if config.color:
        field,lo,hi=config.color
        w,_=_sample(field,p)
        albedo=tuple(a+(b-a)*w for a,b in zip(lo,hi,strict=True))
    if config.bump:
        field,height=config.bump
        _,local=_sample(field,p)
        g=tuple(height*sum(inverse[i][j]*local[i] for i in range(3)) for j in range(3))
        dn=_dot(g,geometric)
        raw=tuple(n-(x-dn*n) for n,x in zip(geometric,g,strict=True))
        length=math.hypot(*raw)
        normal=tuple(v/length for v in raw)
    return albedo,normal


def _literal(x):
    if isinstance(x,tuple):
        return f"float{len(x)}("+",".join(_literal(v) for v in x)+")"
    return f"asfloat(0x{struct.unpack('<I',struct.pack('<f',x))[0]:08x}u)"


def _coords(field,var):
    u,v=map(_literal,tuple((*row,p) for row,p in zip(field.axes,field.phase,strict=True)))
    return f"float2(solidAffine({u},{var}),solidAffine({v},{var}))"


def _shader_source(scene):
    rows=[(idx,scene.film_solid_surfaces[name]) for idx,name in enumerate(scene.materials)
          if name in scene.film_solid_surfaces]
    groups={recipe:i for i,recipe in enumerate(dict.fromkeys(recipe for idx,recipe in rows))}
    routines=[]
    for recipe,i in groups.items():
        lines=[f"void solidSurface{i}(Hit hit,uint stateBase,inout float3 base,inout float3 shadingNormal){{",
               "    float4x4 inverse=readPreparedFrame(stateBase,hit.objectId).inverse;",
               "    float3 world=hit.position;",
               "    precise float3 local=float3(solidAffine(inverse[0],world),"
               "solidAffine(inverse[1],world),solidAffine(inverse[2],world));"]
        if recipe.color:
            field,lo,hi=recipe.color
            lines.extend((f"precise float2 colorUV=frac({_coords(field,'local')});",
                          f"base=lerp({_literal(lo)},{_literal(hi)},solidPulse(colorUV.x)*solidPulse(colorUV.y));"))
        if recipe.bump:
            field,height=recipe.bump
            u,v=map(_literal,field.axes)
            lines.extend((f"precise float2 bumpUV=frac({_coords(field,'local')});",
                          f"float3 localGradient=solidSlope(bumpUV.x)*solidPulse(bumpUV.y)*{u}"
                          f"+solidSlope(bumpUV.y)*solidPulse(bumpUV.x)*{v};",
                          f"float3 gradient={_literal(height)}*mul(localGradient,(float3x3)inverse);",
                          "float3 tangent=gradient-hit.normal*dot(hit.normal,gradient);",
                          "shadingNormal=normalize(hit.normal-tangent);"))
        routines.append("\n".join((*lines,"}")))

    def branch(a,b):
        if b-a==1:
            slot,config=rows[a]
            return f"if(index=={slot}u) solidSurface{groups[config]}(hit,stateBase,base,shadingNormal);"
        mid=(a+b)//2
        return f"if(index<{rows[mid][0]}u){{{branch(a,mid)}}}else{{{branch(mid,b)}}}"

    return "\n".join((MARKER,
        "#ifdef INLINE_RAY",
        "#error solid-surface fields require Common, not inline DXR",
        "#endif",
        # Keep each binary32 rounding visible: no fused MAD or reassociation.
        "float solidAffine(float4 row,float3 p){",
        "    precise float a=row.x*p.x;",
        "    precise float b=row.y*p.y;",
        "    precise float c=row.z*p.z;",
        "    precise float ab=a+b;",
        "    precise float abc=ab+c;",
        "    precise float result=abc+row.w;return result;",
        "}",
        "float solidPulse(float f){float k=f*(1-f);return 16*k*k;}",
        "float solidSlope(float f){return 32*f*(1-f)*(1-2*f);}",
        *routines,"void solidSurface(Hit hit,uint stateBase,inout float3 base,inout float3 shadingNormal){",
        "uint index=word(sceneObject(hit.objectId)+8u);",branch(0,len(rows)),"}"))


def specialize(source, scene):
    if not scene.film_solid_surfaces:
        return source
    from nw13_film import _specialize_once
    source=_specialize_once(source,"float3 direct(",_shader_source(scene)+"\nfloat3 direct(")
    source=_specialize_once(source,"    Material m=materialAt(hit.objectId);\n    float3 color=",
        "    Material m=materialAt(hit.objectId);\n    float3 shadingNormal=hit.normal;\n"
        "    solidSurface(hit,stateBase,m.base,shadingNormal);\n    float3 color=")
    source=_specialize_once(source,"        if (cosine<=0) continue;",
        "        if (cosine<=0) continue;\n        cosine=dot(shadingNormal,toward);\n        if (cosine<=0) continue;")
    return _specialize_once(source,"dot(hit.normal,halfRay)","dot(shadingNormal,halfRay)")


def admit_work(scene, rendering, report, policy):
    if not scene.film_solid_surfaces:
        return report
    # One bounded lookup and at most one pair of evaluations per shaded hit.
    # This charge is deliberately conservative; shader module size is also
    # subject to the existing blob limit, not a bespoke material-count cap.
    cost=(len(scene.film_solid_surfaces).bit_length()+128)*rendering["samples"]*(1+rendering["reflection_bounces"])
    code_bytes=len(_shader_source(scene).encode("ascii"))
    from film_resources import require
    from nwp_package import MAX_BLOB_BYTES
    require("solid-surface generated shader source bytes",code_bytes,MAX_BLOB_BYTES,
            "reuse material recipes or split the film scene")
    total=report["work_units"]+cost
    require("worst pixel iterations with solid-surface shading",total,policy["max_pixel_iterations"],
            "reuse materials or adjust the measured film work budget")
    return dict(report,work_units=total,solid_surface_shading_work=cost,solid_surface_code_bytes=code_bytes)
