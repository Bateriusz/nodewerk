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


@dataclass(frozen=True)
class Field:
    axes: tuple[tuple[float, ...], ...]
    phase: tuple[float, ...]


@dataclass(frozen=True)
class Surface:
    color: tuple[Field, tuple[float, ...], tuple[float, ...]] | None
    bump: tuple[Field, float] | None


def strict_production(raw, *, extra_keys=()):
    """Retain pre-existing JSON behavior unless an explicitly selected option is authored."""
    keys = (KEY, *extra_keys)
    duplicates = []
    patterned = False

    def pairs(items):
        nonlocal patterned
        d = {}
        for key, value in items:
            if key in keys:
                patterned = True
            if key in d:
                duplicates.append(key)
            d[key] = value
        return d

    value = json.loads(raw, object_pairs_hook=pairs)
    if patterned and isinstance(value, dict) and duplicates:
        selected = next((key for key in keys if key in value), None)
        if selected is not None:
            raise ValueError(f"{selected}: duplicate authored JSON field {duplicates[0]!r}")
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


def admit(settings, scene, dispatch, feedback, emitter):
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
    if config.bump and all(map(math.isfinite,geometric)):
        size=max(map(abs,geometric))
        # Same operational domain as the Common geometric-normal producer.
        # No bump for an invalid legacy direction; never modify Ng itself.
        if .25<=size<=1.25:
            scaled=tuple(v/size for v in geometric)
            length=math.hypot(*scaled)
            shading=tuple(v/length for v in scaled)
            field,height=config.bump
            _,local=_sample(field,p)
            g=tuple(height*sum(inverse[i][j]*local[i] for i in range(3)) for j in range(3))
            dn=_dot(g,shading)
            raw=tuple(n-(x-dn*n) for n,x in zip(shading,g,strict=True))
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


# Bump-only arithmetic mirrors film_solid_precision's certified operation
# graph. Do not let a fused dot or reassociation move the height ahead of
# a certified primitive, nor specialize the color-only helper.
_BUMP_HLSL = """
float solidBumpWeight(float u,float v){
    precise float ku=u*(1-u),kv=v*(1-v);
    precise float slope=(32*ku)*(1-2*u);
    precise float pulse=(16*kv)*kv;
    precise float w=slope*pulse;return w;
}
float solidBumpDot(float3 a,float3 b){
    precise float x=a.x*b.x;
    precise float y=a.y*b.y;
    precise float z=a.z*b.z;
    precise float ab=x+y;
    precise float r=ab+z;return r;
}
float3 solidBumpUnit(float3 v){
    precise float d=solidBumpDot(v,v);
    precise float inverseLength=rsqrt(d);
    precise float3 unit=v*inverseLength;return unit;
}
// Keep precise shading arithmetic inside the internal scalar DXIL call.
// An inline bitcast round trip does not stop precise from reaching Ng's
// local-hit reconstruction and finite-difference stencil.
[noinline] void solidBumpNormalOut(
    uint gx,uint gy,uint gz,float dx,float dy,float dz,
    out float nx,out float ny,out float nz){
    float3 geometric=asfloat(uint3(gx,gy,gz));
    float3 gradient=float3(dx,dy,dz);
    float size=max(abs(geometric.x),max(abs(geometric.y),abs(geometric.z)));
    if(!all(isfinite(geometric)) || size<.25 || size>1.25){
        nx=geometric.x;ny=geometric.y;nz=geometric.z;return;
    }
    precise float3 scaled=geometric/size;
    precise float3 n=solidBumpUnit(scaled);
    precise float d=solidBumpDot(n,gradient);
    precise float3 along=n*d;
    precise float3 tangent=gradient-along;
    precise float3 raw=n-tangent;
    float3 shaded=solidBumpUnit(raw);
    nx=shaded.x;ny=shaded.y;nz=shaded.z;
}
"""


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
                          f"precise float3 du=solidBumpWeight(bumpUV.x,bumpUV.y)*{u};",
                          f"precise float3 dv=solidBumpWeight(bumpUV.y,bumpUV.x)*{v};",
                          "precise float3 localGradient=du+dv;",
                          "precise float3 worldGradient=float3("+
                          ",".join("solidBumpDot(localGradient,float3("+
                                   ",".join(f"inverse[{i}][{j}]" for i in range(3))+"))"
                                   for j in range(3))+");",
                          f"precise float3 gradient={_literal(height)}*worldGradient;",
                          "solidBumpNormalOut(asuint(hit.normal.x),asuint(hit.normal.y),asuint(hit.normal.z),"
                          "gradient.x,gradient.y,gradient.z,shadingNormal.x,shadingNormal.y,shadingNormal.z);"))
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
        *([_BUMP_HLSL] if any(recipe.bump for _,recipe in rows) else []),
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
    # At most one chosen bump recipe calls the helper per shaded hit.
    # Reserve one call, three input bit copies and three scalar output
    # stores/loads, only for live bump. Static private slots are emitted
    # per call site; they are not extra runtime calls or GPU resources.
    boundary=10 if any(recipe.bump for recipe in scene.film_solid_surfaces.values()) else 0
    cost=(len(scene.film_solid_surfaces).bit_length()+128+boundary)*rendering["samples"]*(1+rendering["reflection_bounces"])
    code_bytes=len(_shader_source(scene).encode("ascii"))
    from film_resources import require
    from nwp_package import MAX_BLOB_BYTES
    require("solid-surface generated shader source bytes",code_bytes,MAX_BLOB_BYTES,
            "reuse material recipes or split the film scene")
    total=report["work_units"]+cost
    require("worst pixel iterations with solid-surface shading",total,policy["max_pixel_iterations"],
            "reuse materials or adjust the measured film work budget")
    return dict(report,work_units=total,solid_surface_shading_work=cost,solid_surface_code_bytes=code_bytes)
