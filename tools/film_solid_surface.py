"""Compiler-owned stationary solid surface color/normal fields, no NFS ABI."""
from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction
import json
import math
import struct

from film_wire_numeric import FLOAT32_MAX, FLOAT32_NORMAL_MIN, fp32
import film_wire_transform
import film_solid_postlight as postlight
import film_solid_relief as relief


KEY = "solid_surface"
MARKER = "#define NW_SOLID_SURFACE_V1 1"
POSTLIGHT_MARKER = "#define NW_SOLID_SURFACE_V2 1"
ROUNDED_RECT_MARKER = "#define NW_SOLID_SURFACE_V3 1"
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
    postlight: postlight.Recipe | None = None
    relief: relief.Profile | None = None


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
    if isinstance(value,dict) and isinstance(binding:=value.get(KEY),dict) and binding.get("version") in (2,3,4):
        # Keep the original decimal before authoring parsers can round a
        # tiny nonzero to zero or move a binary32 midpoint. Only postlight
        # uses this policy; existing v1 fields retain their parser unchanged.
        from decimal import Decimal
        from film_projected_surface import _RawNumber, _authored_float
        original=json.loads(raw,parse_float=_RawNumber,parse_int=_RawNumber).get(KEY,{})
        rows=original.get("materials")
        if isinstance(rows,dict):
            def exact(node,path,rgb=None,count=False):
                if isinstance(node,dict):
                    return {k:exact(v,f"{path}.{k}",k in ("ground","low","high"),
                                    binding["version"] in (3,4) and k in ("columns","rows"))
                            for k,v in node.items()}
                if isinstance(node,list):
                    return [exact(v,path,rgb) for v in node]
                if isinstance(node,_RawNumber):
                    if count:
                        if not node.token.lstrip("-").isdigit():
                            raise ValueError(f"{path}: expected an original JSON integer count")
                        return int(node.token)
                    canonical=_authored_float(node.token,path)
                    if rgb and not 0<=Decimal(node.token)<=1:
                        raise ValueError(f"{path}: expected linear RGB in [0,1]")
                    return canonical
                return node
            keys = ("postlight", "rounded_relief") if binding["version"] == 4 else ("postlight",)
            for name,row in rows.items():
                if isinstance(row,dict):
                    for key in keys:
                        if key in row:
                            binding["materials"][name][key] = exact(
                                row[key], f"{KEY} v{binding['version']} material {name!r}.{key}")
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


def postlight_bindings(raw, material_ids, used):
    """Lower the opt-in recipe in the same slot order the scene writer uses."""
    _object(raw, ("version", "materials"), KEY)
    rows = raw["materials"]
    version=raw["version"]
    if type(version) is not int or version not in (2,3,4):
        raise ValueError(f"{KEY}: unsupported version")
    if type(rows) is not dict or not rows or rows.keys()-set(material_ids) or rows.keys()-set(used):
        raise ValueError(f"{KEY} v{version}: expected nonempty bindings to used materials")
    result = {}
    fields = {"bump","color","postlight"}
    if version == 4:
        fields.add("rounded_relief")
    for name in material_ids:
        if name not in rows:
            continue
        row = rows[name]
        label = f"{KEY} v{version} material {name!r}"
        if type(row) is not dict or not row or set(row)-fields:
            raise ValueError(f"{label}: expected color, bump, and/or postlight")
        if "postlight" not in row:
            continue
        value = row["postlight"]
        _object(value, ("ground","course","wash"), label)
        def rgb(mapping, key):
            in_range = mapping[key]
            if type(in_range) is not list or any(type(x) not in (int,float) or not 0<=x<=1 for x in in_range):
                raise ValueError(f"{label}.{key}: expected linear RGB in [0,1]")
            return _vec(in_range,3,f"{label}.{key}")
        def layer(key):
            config = value[key]
            sub = f"{label}.{key}"
            fields = ("axes","phase","low","high")
            if (version in (3,4) and key=="course" and isinstance(config,dict)
                    and config.get("pattern")=="rounded_rect_array"):
                _object(config, fields+("pattern","flat_half","inverse_edge","columns","rows",
                                        "column_step","row_step"), sub)
                f = _field(config, sub)
                flat=_vec(config["flat_half"],2,sub+".flat_half")
                inverse=_vec(config["inverse_edge"],2,sub+".inverse_edge")
                if any(not 0<=v<.5 for v in flat) or any(v<=0 for v in inverse):
                    raise ValueError(f"{sub}: flat_half must be in [0,.5) and inverse_edge positive normal binary32")
                if any(Fraction(a)+1/Fraction(b)>Fraction(1,2)
                       for a,b in zip(flat,inverse,strict=True)):
                    raise ValueError(f"{sub}: rounded rectangle support must fit the periodic unit cell")
                counts=tuple(config[k] for k in ("columns","rows"))
                if any(type(n) is not int or n<1 for n in counts):
                    raise ValueError(f"{sub}: expected positive original JSON integer counts")
                steps=tuple(_vec(config[k],2,sub+"."+k) for k in ("column_step","row_step"))
                if any(not -1<=v<=1 for step in steps for v in step):
                    raise ValueError(f"{sub}: array steps must be in [-1,1]")
                return postlight.RoundedRectArray(f.axes,f.phase,rgb(config,"low"),rgb(config,"high"),
                                                 flat,inverse,*counts,*steps)
            _object(config, fields+("stagger",) if key=="course" else fields, sub)
            f = _field(config, sub)
            return postlight.Layer(f.axes,f.phase,rgb(config,"low"),rgb(config,"high"))
        course = layer("course")
        stagger = False if isinstance(course,postlight.RoundedRectArray) else value["course"]["stagger"]
        if type(stagger) is not bool:
            raise ValueError(f"{label}.course.stagger: expected boolean")
        result[name] = postlight.Recipe(rgb(value,"ground"),course,layer("wash"),stagger)
    if not result:
        raise ValueError(f"{KEY} v{version}: expected at least one reachable postlight recipe")
    if version in (3,4) and not any(isinstance(r.course,postlight.RoundedRectArray) for r in result.values()):
        raise ValueError(f"{KEY} v{version}: expected at least one reachable rounded_rect_array")
    return result


def relief_bindings(raw, post):
    if raw["version"] != 4:
        return {}
    result = {}
    for name, row in raw["materials"].items():
        if "rounded_relief" not in row:
            continue
        tag = f"{KEY} v4 material {name!r}.rounded_relief"
        if name not in post or not isinstance(post[name].course, postlight.RoundedRectArray):
            raise ValueError(f"{tag}: requires a rounded_rect_array course")
        if "bump" in row:
            _object(row["bump"], ("axes","phase","height"), f"{KEY} v4 material {name!r}.bump")
            if _scalar(row["bump"]["height"], tag + ".bump.height"):
                raise ValueError(f"{tag}: cannot bind with a live quartic bump")
        result[name] = relief.read(row["rounded_relief"], tag)
    if not result:
        raise ValueError(f"{KEY} v4: expected at least one reachable rounded_relief binding")
    return result


def admit(settings, scene, dispatch, feedback, emitter):
    if KEY not in settings:
        return None
    raw = settings[KEY]
    _object(raw, ("version","materials"), KEY)
    if type(raw["version"]) is not int or raw["version"] not in (1,2,3,4):
        raise ValueError(f"{KEY}: unsupported version")
    layered = raw["version"] in (2,3,4)
    if layered and (settings["rendering"]["reflection_bounces"] or
                    ("projected_surface" in settings or "screen_layers" in settings) or
                    any(light.type != "point" for light in scene.lights.values())):
        raise ValueError(f"{KEY} v{raw['version']}: requires ordinary Common without reflections, directional, projected or screen-layer shading")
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
    post = postlight_bindings(raw,tuple(scene.materials),by_mat) if layered else {}
    relieved = relief_bindings(raw, post)
    permitted = {"color","bump"}
    if layered:
        permitted.add("postlight")
    if raw["version"] == 4:
        permitted.add("rounded_relief")
    result = {}
    for material in scene.materials:  # exactly the ordering in film_scene_table.pack
        if material not in rows:
            continue
        rawmat = rows[material]
        name = f"{KEY} material {material!r}"
        if not isinstance(rawmat,dict) or not rawmat or set(rawmat)-permitted:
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
        if color or bump or material in post:
            result[material]=Surface(color,bump,post.get(material),relieved.get(material))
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


def _rounded_layers(scene):
    return tuple(s.postlight.course for s in scene.film_solid_surfaces.values()
                 if s.postlight is not None and isinstance(s.postlight.course,postlight.RoundedRectArray))


_ROUNDED_PREFIX = """    precise float2 courseBase=float2(postlightWrap(courseUV.x),postlightWrap(courseUV.y));
    precise float courseWeight=0.0;
"""
_ROUNDED_ROW = """    {
        precise float2 rowOffset=%s;
        precise float rowWeight=0.0;
"""
_ROUNDED_CELL = """        {
            precise float2 rowUV=courseBase+rowOffset;
            precise float2 offsetUV=rowUV+%s;
            precise float2 cellUV=float2(postlightWrap(offsetUV.x),postlightWrap(offsetUV.y));
            precise float2 centered=cellUV-0.5;
            precise float2 distance=max(abs(centered)-%s,0.0);
            precise float2 scaled=distance*%s;
            precise float2 edge=saturate(scaled);
            precise float2 squares=edge*edge;
            precise float sum=squares.x+squares.y;
            precise float patch=saturate(1.0-sum);
            rowWeight=saturate(rowWeight+patch);
        }
"""
_ROUNDED_END_ROW = """        courseWeight=saturate(courseWeight+rowWeight);
    }
"""


def rounded_rect_source_bytes(layer):
    """Exact expansion length without allocating/enumerating any array cells.

    Scoped names have fixed lengths, so no index-dependent identifier budget
    is needed. Every authored and derived scalar is an eight-hex-digit bit
    literal; its value cannot change the measured template length.
    """
    zero=_literal((0.0,0.0))
    cell=_ROUNDED_CELL % (zero,_literal(layer.flat_half),_literal(layer.inverse_edge))
    return (len(_ROUNDED_PREFIX)+layer.rows*(len(_ROUNDED_ROW % zero)
            +layer.columns*len(cell)+len(_ROUNDED_END_ROW)))


def _rounded_rect_shader(layer):
    parts=[_ROUNDED_PREFIX]
    for row in layer.row_offsets:
        parts.append(_ROUNDED_ROW % _literal(row))
        for column in layer.column_offsets:
            parts.append(_ROUNDED_CELL % (_literal(column),_literal(layer.flat_half),
                                         _literal(layer.inverse_edge)))
        parts.append(_ROUNDED_END_ROW)
    result="".join(parts)
    assert len(result)==rounded_rect_source_bytes(layer)
    return result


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

    marker=(relief.MARKER if any(recipe.relief is not None for _,recipe in rows) else
            ROUNDED_RECT_MARKER if _rounded_layers(scene) else
            POSTLIGHT_MARKER if any(recipe.postlight for _,recipe in rows) else MARKER)
    return "\n".join((marker,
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
        *([_BUMP_HLSL] if any(recipe.bump or (recipe.relief and recipe.relief.height)
                              for _,recipe in rows) else []),
        *routines,"void solidSurface(Hit hit,uint stateBase,inout float3 base,inout float3 shadingNormal){",
        "uint index=word(sceneObject(hit.objectId)+8u);",branch(0,len(rows)),"}"))


def _constant_postlight_groups(scene):
    """Group admitted v4 slots by array layout and exact constant RGB words."""
    groups = {}
    for i, name in enumerate(scene.materials):
        surface = scene.film_solid_surfaces.get(name)
        if surface is None or surface.relief is None:
            continue
        recipe = surface.postlight
        course, wash = recipe.course, recipe.wash
        colors = recipe.ground, course.low, wash.low
        if any(not FLOAT32_NORMAL_MIN <= v <= 1 for rgb in colors for v in rgb):
            continue
        if any(struct.pack("<3f", *layer.low) != struct.pack("<3f", *layer.high)
               for layer in (course, wash)):
            continue
        # Every intermediate must be exactly representable and normal.
        # Admission already supplies binary32 endpoints in [0,1].
        if any(not _exact_postlight_products(*channel) for channel in zip(*colors, strict=True)):
            continue
        packed = struct.pack("<9f", *recipe.ground, *course.low, *wash.low)
        groups.setdefault((course.layout_key, packed), []).append((i, surface))
    return tuple(tuple(group) for group in groups.values()
                 if sum(bool(surface.relief.height) for _, surface in group) >= 2)


def _exact_postlight_products(ground, course, wash):
    product = Fraction(4)
    for value in (ground, course, wash):
        product *= Fraction(value)
        if product < FLOAT32_NORMAL_MIN or fp32(float(product)) != product:
            return False
    return True


def _elided_array_bytes(groups):
    return sum(rounded_rect_source_bytes(surface.postlight.course)
               for group in groups for _, surface in group)


def _postlight_shader(scene, *, expand_arrays=True, constant_groups=()):
    slots = [(idx,scene.film_solid_surfaces[name].postlight) for idx,name in enumerate(scene.materials)
             if name in scene.film_solid_surfaces and scene.film_solid_surfaces[name].postlight is not None]
    if not slots:
        return ""
    constant = {i: group for group in constant_groups for i, _ in group}
    # DXIL noinline boundaries use only scalar inputs/outputs. Preserve
    # the stock hit arithmetic instead of letting precise field math mark
    # the producer (ray/march/depth) precise through a shared float vector.
    def functions():
        for i, recipe in slots:
            if i in constant:
                continue
            lines = [f"[noinline] void postlight{i}(uint bx,uint by,uint bz,uint stateBase,uint objectId,out float fx,out float fy,out float fz){{",
                     "    float4x4 inv=readPreparedFrame(stateBase,objectId).inverse;",
                     "    float3 world=float3(asfloat(bx),asfloat(by),asfloat(bz));",
                     "    precise float3 local=float3(solidAffine(inv[0],world),solidAffine(inv[1],world),solidAffine(inv[2],world));"]
            for name in ("course","wash"):
                layer = getattr(recipe,name)
                coords = _coords(Field(layer.axes,layer.phase),"local")
                lines.append(f"    precise float2 {name}UV={coords};")
                rounded=isinstance(layer,postlight.RoundedRectArray)
                if rounded:
                    lines.append(_rounded_rect_shader(layer) if expand_arrays else "")
                elif name=="course" and recipe.stagger:
                    lines.append("    courseUV.x=frac(courseUV.x)+(frac(courseUV.y*0.5)>=0.5?0.5:0.0);")
                if not rounded:
                    lines.append(f"    precise float {name}Weight=postlightPulse({name}UV.x)*postlightPulse({name}UV.y);")
                lines.append(f"    precise float3 {name}={_literal(layer.low)}+({_literal(layer.high)}-{_literal(layer.low)})*{name}Weight;")
            lines.extend((f"    precise float3 product=(4.0*{_literal(recipe.ground)}*course)*wash;",
                          "    float3 f=2.0*saturate(product);fx=f.x;fy=f.y;fz=f.z;","}"))
            yield "\n".join(lines)

    def cases():
        for i, recipe in slots:
            group = constant.get(i)
            if group is None:
                yield f"case {i}u:postlight{i}(bits.x,bits.y,bits.z,stateBase,objectId,f.x,f.y,f.z);break;"
            elif i == group[0][0]:
                labels = "\n".join(f"case {slot}u:" for slot, _ in group)
                ground, course, wash = map(_literal, (recipe.ground, recipe.course.low, recipe.wash.low))
                yield (labels + " {\n"
                       f"    precise float3 product=(4.0*{ground}*{course})*{wash};\n"
                       "    f=2.0*saturate(product);break;\n}")

    return "\n".join(("float postlightPulse(float t){",
                      "    precise float f=frac(t), s=1-f;",
                      "    precise float p=((16*f)*f)*s*s;return p;","}",
                      "bool postlightNormalOK(float3 n){",
                      "    uint3 b=asuint(n)&0x7fffffffu;",
                      "    uint q=max(b.x,max(b.y,b.z));",
                      "    return q>=0x3e800000u&&q<=0x3fa00000u;","}",
                      *(["float postlightWrap(float v){precise float r=v-floor(v);return r;}"]
                        if _rounded_layers(scene) else []),
                      *functions(),
                      "bool hasPostlight(uint slot){return "+"||".join(f"slot=={i}u" for i,_ in slots)+";}",
                      "float3 postlightFactor(uint slot,uint3 bits,uint stateBase,uint objectId){float3 f=1;switch(slot){",
                      *cases(),
                      "default:break;}return f;}"))


def normal_ok(n):
    return all(map(math.isfinite,n)) and .25<=max(map(abs,n))<=1.25


def specialize(source, scene):
    if not scene.film_solid_surfaces:
        return source
    rounded = _rounded_layers(scene)
    selected = relief.layout_groups(scene)
    if rounded:
        # Reserve the entire staged HLSL before expanding either rounded
        # array. The two expansions share the scene's static layout.
        from film_resources import require
        from nwp_package import MAX_BLOB_BYTES
        stock = _postlight_shader(scene, expand_arrays=False)
        small = _specialize_source(source, scene, stock, relief.shader_source(selected, expand_arrays=False))
        arrays = sum(map(rounded_rect_source_bytes, rounded))
        needed = (len(small.encode("ascii")) + arrays +
                  sum(map(relief.array_bytes, selected)))
        require("solid-surface complete shader source bytes", needed, MAX_BLOB_BYTES,
                "reuse material recipes or split the film scene")
        groups = _constant_postlight_groups(scene)
        post = _postlight_shader(scene, constant_groups=groups)
        emitted = (_postlight_shader(scene, expand_arrays=False, constant_groups=groups)
                   if groups else stock)
        post_bytes = len(emitted.encode("ascii")) + arrays - _elided_array_bytes(groups)
        assert len(post.encode("ascii")) == post_bytes
        result = _specialize_source(source, scene, post,
                                    relief.shader_source(selected, expand_arrays=True))
        assert len(result.encode("ascii")) == needed - len(stock.encode("ascii")) - arrays + post_bytes
        return result
    return _specialize_source(source, scene, _postlight_shader(scene))


def _specialize_source(source, scene, post, relief_source=""):
    from nw13_film import _specialize_once
    material = _shader_source(scene) + "\n" + (post+"\n" if post else "")
    if relief_source:
        material += relief_source + "\n"
    source=_specialize_once(source,"float3 direct(",material+"float3 direct(")
    source=_specialize_once(source,"    Material m=materialAt(hit.objectId);\n    float3 color=",
        "    Material m=materialAt(hit.objectId);\n    float3 shadingNormal=hit.normal;\n"
        "    solidSurface(hit,stateBase,m.base,shadingNormal);\n    float3 color=")
    source=_specialize_once(source,"        if (cosine<=0) continue;",
        "        if (cosine<=0) continue;\n        cosine=dot(shadingNormal,toward);\n        if (cosine<=0) continue;")
    source=_specialize_once(source,"dot(hit.normal,halfRay)","dot(shadingNormal,halfRay)")
    if post:
        source=_specialize_once(source,"    float3 color=0.025+m.base*0.04+m.emission;",
            "    uint postSlot=word(sceneObject(hit.objectId)+8u);\n"
            "    bool postSelected=hasPostlight(postSlot);\n"
            "    float3 color=0.025+m.base*0.04+m.emission;")
        source=_specialize_once(source,"        float3 toward=delta/d;",
            "        if (postSelected&&(!postlightNormalOK(hit.normal)||!postlightNormalOK(shadingNormal))) continue;\n"
            "        float3 toward=delta/d;")
        source=_specialize_once(source,"        float3 halfRay=normalize(toward-ray);",
            "        float3 halfRay;\n"
            "        if (postSelected) {float3 r=toward-ray;halfRay=dot(r,r)>1e-24?normalize(r):float3(0,0,0); }\n"
            "        else halfRay=normalize(toward-ray);")
        source=_specialize_once(source,"    return color;\n}\nfloat3 sceneSample(",
            "    if(postSelected) return color*postlightFactor(postSlot,asuint(hit.position),stateBase,hit.objectId);\n"
            "    return color;\n}\nfloat3 sceneSample(")
    return relief.specialize(source) if relief_source else source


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
    rounded=_rounded_layers(scene)
    # This path does not enumerate offsets, even for an enormous JSON count.
    post = _postlight_shader(scene,expand_arrays=not rounded)
    if post:
        cost += (96 + 2*len(scene.film_solid_surfaces))*rendering["samples"]
    code_bytes=len((_shader_source(scene)+post).encode("ascii"))
    shape_work=max((32*r.rows*r.columns+4*r.rows+8 for r in rounded),default=0)
    if rounded:
        cost += shape_work*rendering["samples"]
        code_bytes += sum(rounded_rect_source_bytes(r) for r in rounded)
    selected = relief.layout_groups(scene)
    if selected:
        relief_work = max(map(relief.group_work, selected)) + 8*len(scene.lights)
        cost += relief_work * rendering["samples"]
        code_bytes += len(relief.shader_source(selected,expand_arrays=False).encode("ascii")) + 1
        code_bytes += sum(map(relief.array_bytes, selected))
    from film_resources import require
    from nwp_package import MAX_BLOB_BYTES
    require("solid-surface generated shader source bytes",code_bytes,MAX_BLOB_BYTES,
            "reuse material recipes or split the film scene")
    total=report["work_units"]+cost
    require("worst pixel iterations with solid-surface shading",total,policy["max_pixel_iterations"],
            "reuse materials or adjust the measured film work budget")
    if groups := _constant_postlight_groups(scene):
        emitted = _postlight_shader(scene, expand_arrays=False, constant_groups=groups)
        code_bytes += len(emitted.encode("ascii")) - len(post.encode("ascii")) - _elided_array_bytes(groups)
    result=dict(report,work_units=total,solid_surface_shading_work=cost,solid_surface_code_bytes=code_bytes)
    if selected:
        result.update(solid_surface_relief_work_per_hit=relief_work,
                      solid_surface_relief_dispatch_work=relief_work*rendering["samples"]
                          *report["scene_samples_per_pass"]*report["max_scene_passes"])
    if rounded:
        result.update(solid_surface_rounded_rect_work_per_hit=shape_work,
                      solid_surface_rounded_rect_dispatch_work=(shape_work*rendering["samples"]
                          *report["scene_samples_per_pass"]*report["max_scene_passes"]))
    return result
