"""Rounded-course relief for the ordinary static Common material path."""
from dataclasses import dataclass
from fractions import Fraction as Q
import math

MARKER = "#define NW_SOLID_SURFACE_V4 1"
MIN_INCIDENCE = 1 / 256
_TAPS = ((-1, -1), (-1, 1), (1, -1), (1, 1))


@dataclass(frozen=True)
class Profile:
    height: float
    flat_half: tuple[float, float]
    inverse_edge: tuple[float, float]
    phase_offset: tuple[float, float]


def read(raw, name):
    from film_solid_surface import _object, _scalar, _vec
    fields = ("height", "flat_half", "inverse_edge", "phase_offset")
    _object(raw, fields, name)
    height = _scalar(raw["height"], name + ".height")
    flat, edge, offset = (_vec(raw[key], 2, name + "." + key) for key in fields[1:])
    if any(not 0 <= f < .5 or e <= 0 or Q(f) + 1 / Q(e) > Q(1, 2)
           for f, e in zip(flat, edge, strict=True)):
        raise ValueError(f"{name}: relief support must fit the periodic unit cell")
    if any(not -.5 <= v < .5 for v in offset):
        raise ValueError(f"{name}: relief phase_offset must be in [-.5,.5)")
    return Profile(height, flat, edge, offset)


def _dot(a, b):
    x, y, z = (p * q for p, q in zip(a, b, strict=True))
    return (x + y) + z


def _normal(v):
    length = math.sqrt(_dot(v, v))
    return tuple(x / length for x in v)


def gradient(course, profile, uv):
    """Periodic gradient of additive squared caps, in canonical array order."""
    base = tuple(x % 1 for x in uv)
    total = [0., 0.]
    for row in course.row_offsets:
        row_uv = tuple(a + b for a, b in zip(base, row, strict=True))
        for column in course.column_offsets:
            center = tuple((a + b) % 1 - .5 for a, b in zip(row_uv, column, strict=True))
            kx, ky = (min(1., max(0., (abs(x) - f) * e)) for x, f, e in
                      zip(center, profile.flat_half, profile.inverse_edge, strict=True))
            q = max(0., 1. - (kx * kx + ky * ky))
            for i, k in enumerate((kx, ky)):
                total[i] -= math.copysign(((4. * q) * k) * profile.inverse_edge[i], center[i])
    return tuple(total)


def response(course, profile, inverse, local, hit_position, geometric, ray, camera):
    """Shade the same hit using a guarded one-pixel tangent-plane footprint."""
    from film_solid_surface import _affine, normal_ok
    if not profile.height or not normal_ok(geometric):
        return geometric
    eye, forward, bx, by = camera
    n = _normal(geometric)
    depth = _dot(tuple(p - e for p, e in zip(hit_position, eye, strict=True)), forward)
    signed = _dot(n, ray)
    incidence = abs(signed)
    if not math.isfinite(depth) or depth <= 0 or not math.isfinite(incidence) or incidence <= MIN_INCIDENCE:
        return geometric
    columns = tuple(tuple(inverse[i][j] for i in range(3)) for j in range(3))
    axes = tuple(tuple(_dot(a, col) for col in columns) for a in course.axes)
    uv = tuple(_affine((*a, phase), local) for a, phase in zip(course.axes, course.phase, strict=True))
    deltas = []
    for basis in (bx, by):
        ratio = _dot(n, basis) / signed
        world = tuple(depth * (v - r * ratio) for v, r in zip(basis, ray, strict=True))
        deltas.append(tuple(_dot(a, world) for a in axes))
    dx, dy = deltas
    risk = max((abs(x) + abs(y)) * edge for x, y, edge in zip(dx, dy, profile.inverse_edge, strict=True))
    if not math.isfinite(risk) or risk >= 1.:
        return geometric
    fade = min(1., 2. - 2. * risk) * min(1., 256. * incidence - 1.)
    phase = tuple((u % 1) + offset for u, offset in zip(uv, profile.phase_offset, strict=True))
    taps = [gradient(course, profile, tuple(
        a + (sx * x + sy * y) * .25 for a, x, y in zip(phase, dx, dy, strict=True)))
        for sx, sy in _TAPS]
    du, dv = (sum(values) * .25 * fade for values in zip(*taps, strict=True))
    if not (du or dv):
        return geometric
    g = tuple(profile.height * (du * u + dv * v) for u, v in zip(*axes, strict=True))
    along = _dot(n, g)
    return _normal(tuple(v - (x - v * along) for v, x in zip(n, g, strict=True)))


_HLSL = """
float2 solidReliefWrap(float2 v) {
    precise float2 wrapped=v-floor(v);
    return wrapped;
}
float2 solidReliefCell(float2 p,float2 flatHalf,float2 inverseEdge) {
    precise float2 distance=max(abs(p)-flatHalf,0);
    precise float2 k=saturate(distance*inverseEdge);
    precise float2 squared=k*k;
    precise float sum=squared.x+squared.y;
    precise float q=max(0,1-sum);
    precise float2 slope=(((4*q)*k)*inverseEdge)*sign(p);
    return -slope;
}
float2 solidReliefDifferential(float3 basis,float3 ray,float3 n,float signedIncidence,
                               float depth,float3 u,float3 v) {
    precise float ratio=solidBumpDot(n,basis)/signedIncidence;
    precise float3 away=ray*ratio;
    precise float3 delta=basis-away;
    precise float3 world=depth*delta;
    return float2(solidBumpDot(u,world),solidBumpDot(v,world));
}
"""

_CELL = """        {
            precise float2 rowUV=wrapped+rowOffset;
            precise float2 cellUV=solidReliefWrap(rowUV+%s);
            precise float2 contribution=solidReliefCell(cellUV-0.5,%s,%s);
            gradient=gradient+contribution;
        }
"""
_ROW = "    { const float2 rowOffset=%s;\n"


def layout_groups(scene):
    """Canonical steps determine all offsets. Group before enumerating any."""
    groups = {}
    for slot, material in enumerate(scene.materials):
        recipe = scene.film_solid_surfaces.get(material)
        if recipe is None or recipe.relief is None or not recipe.relief.height:
            continue
        course = recipe.postlight.course
        key = course.rows, course.columns, course.row_step, course.column_step
        groups.setdefault(key, []).append((slot, course, recipe.relief))
    return tuple(tuple(group) for group in groups.values())


def group_work(group):
    _, course, _ = group[0]
    # One additional immutable slot lookup (8), 15 literal copies (30),
    # two axis rows (8), four pairs of pairs (16), exits (2), and a
    # worst-case linear selector (two operands, comparison and transfer).
    selector = 64 + 4*len(group) if len(group) > 1 else 0
    return 384 + 256*course.rows*course.columns + 16*course.rows + selector


def _cell_args(group):
    from film_solid_surface import _literal
    if len(group) > 1:
        return "flatHalf", "inverseEdge"
    _, _, profile = group[0]
    return _literal(profile.flat_half), _literal(profile.inverse_edge)


def array_bytes(group):
    from film_solid_surface import _literal
    _, course, _ = group[0]
    pair = _literal((0., 0.))
    return course.rows * (len(_ROW % pair) + len("    }\n") +
                          course.columns * len(_CELL % (pair, *_cell_args(group))))


def _gradient_shader(group, expand_arrays):
    from film_solid_surface import _literal
    index, course, _ = group[0]
    extra = ",float2 flatHalf,float2 inverseEdge" if len(group) > 1 else ""
    source = [f"float2 solidReliefGradient{index}(float2 p{extra}) {{\n",
              "    precise float2 wrapped=solidReliefWrap(p);\n",
              "    precise float2 gradient=0;\n"]
    if expand_arrays:
        args = _cell_args(group)
        for row in course.row_offsets:
            source.append(_ROW % _literal(row))
            for column in course.column_offsets:
                source.append(_CELL % (_literal(column), *args))
            source.append("    }\n")
    source.append("    return gradient;\n}\n")
    return "".join(source)


# Keep scalar bit inputs across the noinline boundary. Otherwise precise
# propagation can change the geometric stencil and native ray/hit bytes.
_PARAMS = ("px", "py", "pz", "gx", "gy", "gz", "rx", "ry", "rz",
           "ex", "ey", "ez", "fx", "fy", "fz", "xx", "xy", "xz",
           "yx", "yy", "yz", "lens", "aspect")
_ARGV = ("hit.position", "hit.normal", "ray", "cam.eye", "forward", "right", "up")


def _selector(group):
    from film_solid_surface import _literal
    lines = ["    float4 rowU,rowV;",
             "    float2 flatHalf,inverseEdge,phaseOffset;",
             "    float reliefHeight;",
             "    switch(word(sceneObject(objectId)+8u)){"]
    for slot, course, profile in group:
        u, v = (_literal((*axis, phase)) for axis, phase in zip(course.axes, course.phase, strict=True))
        lines.extend((f"    case {slot}u:",
                      f"        rowU={u};rowV={v};",
                      f"        flatHalf={_literal(profile.flat_half)};inverseEdge={_literal(profile.inverse_edge)};",
                      f"        phaseOffset={_literal(profile.phase_offset)};reliefHeight={_literal(profile.height)};",
                      "        break;"))
    return "\n".join((*lines, "    default:return;", "    }", ""))


def _shader(group):
    from film_solid_surface import Field, _coords, _literal
    index, course, profile = group[0]
    params = ",".join("uint " + name for name in _PARAMS)
    if len(group) > 1:
        selector = _selector(group)
        u, v = "rowU.xyz", "rowV.xyz"
        coords = "float2(solidAffine(rowU,local),solidAffine(rowV,local))"
        edge, offset, height = "inverseEdge", "phaseOffset", "reliefHeight"
        extra = ",flatHalf,inverseEdge"
    else:
        selector = extra = ""
        u, v = map(_literal, course.axes)
        coords = _coords(Field(course.axes, course.phase), "local")
        edge, offset, height = map(_literal, (profile.inverse_edge, profile.phase_offset, profile.height))
    gradient = f"solidReliefGradient{index}"
    return f"""
[noinline] void solidReliefNormal{index}(uint stateBase,uint objectId,{params},
                                        out float nx,out float ny,out float nz) {{
    float3 geometric=asfloat(uint3(gx,gy,gz));
    nx=geometric.x;ny=geometric.y;nz=geometric.z;
{selector}    float size=max(abs(geometric.x),max(abs(geometric.y),abs(geometric.z)));
    if(!all(isfinite(geometric)) || size<.25 || size>1.25)return;
    float3 p=asfloat(uint3(px,py,pz));
    float3 eye=asfloat(uint3(ex,ey,ez));
    float3 ray=asfloat(uint3(rx,ry,rz));
    float3 forward=asfloat(uint3(fx,fy,fz));
    float3 right=asfloat(uint3(xx,xy,xz));
    float3 up=asfloat(uint3(yx,yy,yz));
    if(!all(isfinite(p)) || !all(isfinite(eye)) || !all(isfinite(ray)) ||
       !all(isfinite(forward)) || !all(isfinite(right)) || !all(isfinite(up)))return;
    precise float3 n=solidBumpUnit(geometric);
    precise float signedIncidence=solidBumpDot(n,ray);
    precise float incidence=abs(signedIncidence);
    precise float3 eyeDelta=p-eye;
    precise float depth=solidBumpDot(eyeDelta,forward);
    if(!isfinite(depth) || depth<=0 || !isfinite(incidence) || incidence<=0.00390625)return;
    float fov=asfloat(lens), pixelAspect=asfloat(aspect);
    if(!isfinite(fov) || !isfinite(pixelAspect) || fov<=0 || fov>=180 || pixelAspect<=0)return;
    precise float lensScale=2.0*tan(radians(fov)*0.5);
    precise float scaleX=(lensScale*pixelAspect)/FRAME_WIDTH;
    precise float scaleY=-lensScale/FRAME_HEIGHT;
    precise float3 bx=right*scaleX;
    precise float3 by=up*scaleY;
    float4x4 inverse=readPreparedFrame(stateBase,objectId).inverse;
    float3 ix=float3(inverse[0][0],inverse[1][0],inverse[2][0]);
    float3 iy=float3(inverse[0][1],inverse[1][1],inverse[2][1]);
    float3 iz=float3(inverse[0][2],inverse[1][2],inverse[2][2]);
    precise float3 u=float3(solidBumpDot({u},ix),solidBumpDot({u},iy),solidBumpDot({u},iz));
    precise float3 v=float3(solidBumpDot({v},ix),solidBumpDot({v},iy),solidBumpDot({v},iz));
    precise float2 jx=solidReliefDifferential(bx,ray,n,signedIncidence,depth,u,v);
    precise float2 jy=solidReliefDifferential(by,ray,n,signedIncidence,depth,u,v);
    if(!all(isfinite(jx)) || !all(isfinite(jy)))return;
    precise float2 span=abs(jx)+abs(jy);
    precise float2 widths=span*{edge};
    precise float risk=max(widths.x,widths.y);
    if(!isfinite(risk) || risk>=1)return;
    precise float grazing=saturate(256*incidence-1);
    precise float window=saturate(2-2*risk);
    precise float fade=grazing*window;
    precise float3 local=float3(solidAffine(inverse[0],p),solidAffine(inverse[1],p),solidAffine(inverse[2],p));
    precise float2 uv={coords};
    precise float2 phase=solidReliefWrap(uv)+{offset};
    precise float2 dx=jx*0.25;
    precise float2 dy=jy*0.25;
    precise float2 tap0={gradient}(phase+(-dx-dy){extra});
    precise float2 tap1={gradient}(phase+(-dx+dy){extra});
    precise float2 tap2={gradient}(phase+(dx-dy){extra});
    precise float2 tap3={gradient}(phase+(dx+dy){extra});
    precise float2 both=tap0+tap1;
    precise float2 three=both+tap2;
    precise float2 four=three+tap3;
    precise float2 mean=four*0.25;
    precise float2 filtered=mean*fade;
    if(!any(filtered))return;
    precise float3 gu=filtered.x*u;
    precise float3 gv=filtered.y*v;
    precise float3 sum=gu+gv;
    precise float3 g=sum*{height};
    precise float along=solidBumpDot(n,g);
    precise float3 parallel=n*along;
    precise float3 tangent=g-parallel;
    precise float3 raw=n-tangent;
    float3 shaded=solidBumpUnit(raw);
    nx=shaded.x;ny=shaded.y;nz=shaded.z;
}}
"""


def shader_source(groups, *, expand_arrays):
    if not groups:
        return ""
    snippets = [_HLSL]
    args = ",".join([*(f"asuint({name}.{axis})" for name in _ARGV for axis in "xyz"),
                     "asuint(cam.lens.x)", "asuint(cam.lens.y)"])
    cases = []
    for group in groups:
        snippets.extend((_gradient_shader(group, expand_arrays), _shader(group)))
        index = group[0][0]
        labels = "\n".join(f"    case {slot}u:" for slot, _, _ in group)
        cases.append(f"{labels}solidReliefNormal{index}(stateBase,hit.objectId,{args},"
                     "normal.x,normal.y,normal.z);return true;")
    snippets.append("bool solidRelief(Hit hit,float3 ray,uint stateBase,Camera cam,float3 forward,"
                    "float3 right,float3 up,inout float3 normal){\n"
                    "    switch(word(sceneObject(hit.objectId)+8u)){\n" + "\n".join(cases) + "\n"
                    "    default:return false;\n    }\n}")
    return "\n".join(snippets)


def specialize(source):
    from nw13_film import _specialize_once
    signature = "float3 direct(FILM_OBJECT_PARAM Hit hit,float3 ray,uint t,uint stateBase"
    source = _specialize_once(source, signature + ") {",
                              signature + ",Camera cam,float3 forward,float3 right,float3 up) {")
    ray_call = "direct(FILM_OBJECT_ARG hit,ray,t,stateBase"
    for anchor in ("        color=", "            hit=nextHit;color="):
        source = _specialize_once(source, anchor + ray_call + ");",
                                  anchor + ray_call + ",cam,forward,right,up);")
    old = "    solidSurface(hit,stateBase,m.base,shadingNormal);"
    source = _specialize_once(source, old, old+"\n    bool reliefSelected="
                              "solidRelief(hit,ray,stateBase,cam,forward,right,up,shadingNormal);")
    gate = "        cosine=dot(shadingNormal,toward);\n        if (cosine<=0) continue;"
    source = _specialize_once(source, gate, "        cosine=dot(shadingNormal,toward);\n"
                              "        if (!reliefSelected && cosine<=0) continue;")
    shadow = ("        if (SHADOWS && trace(FILM_OBJECT_ARG hit.position+toward*4*EPS,toward,"
              "0,d-2*EPS,hit.objectId,stateBase,true,occluder)) continue;")
    return _specialize_once(source, shadow, shadow + "\n        if (reliefSelected && cosine<=0) continue;")
