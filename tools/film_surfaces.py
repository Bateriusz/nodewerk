"""Analytic film surface collections: exact sheet/face intersections, coverage
and three-lobe diffuse lighting. The ordinary geometry library supplies
conservative box envelopes; those boxes are never marched as visible solids
in this opt-in mode. Independent of any particular production or legacy API.
"""
from __future__ import annotations

import math
from bisect import bisect_right
from pathlib import Path


def _keys(value, required):
    if not isinstance(value, dict) or set(value) != set(required.split()):
        raise ValueError(f"analytic surface expects fields {required}")


def _number(x, lo=-1e6, hi=1e6):
    if type(x) not in (int, float) or not math.isfinite(x) or not lo <= x <= hi:
        raise ValueError("analytic surface number outside finite domain")
    return float(x)


def _vec(x, n, lo=-1e6, hi=1e6):
    if not isinstance(x, (list, tuple)) or len(x) != n:
        raise ValueError("analytic surface vector length")
    return tuple(_number(v, lo, hi) for v in x)


def _unit(v):
    size = math.hypot(*v)
    return tuple(x / size for x in v) if size else (0., 0., 0.)


def compile_surfaces(scene, recipes, settings, dispatch, emitter, feedback):
    """Fail closed for combinations that have no surface implementation yet."""
    if "analytic_surfaces" not in settings:
        return None
    d = settings["analytic_surfaces"]
    _keys(d, "objects field ambient lights screen" if isinstance(d,dict) and "screen" in d else "objects field ambient lights")
    r = settings["rendering"]
    if (dispatch.profile != "production-v1" or emitter is not None or feedback is not None
            or r["shadows"] or r["reflection_bounces"] or r["samples"] != 1
            or scene.lights or settings.get("effects")):
        raise ValueError("analytic surfaces v1 need production-v1, one primary sample, explicit surface lights and no solid effects")
    if not isinstance(d["objects"], dict) or set(d["objects"]) != set(scene.objects):
        raise ValueError("every analytic object must declare its visible surface")
    specs = {}
    for id, obj in scene.objects.items():
        spec = d["objects"][id]
        if not isinstance(spec, dict):
            raise ValueError("analytic object declaration must be an object")
        kind = spec.get("kind")
        if kind == "stack":
            _keys(spec, "kind axis count spacing masked flat")
        elif kind == "shell":
            _keys(spec, "kind facing masked flat")
        else:
            raise ValueError("unknown analytic surface kind")
        if type(spec["masked"]) is not bool or type(spec["flat"]) is not bool:
            raise ValueError("analytic surface material flags must be boolean")
        recipe = recipes[obj.geometry]
        if recipe["operator"] != "nw.geom.box":
            raise ValueError("analytic surfaces require a conservative box envelope")
        half = _vec(recipe["parameters"]["half_extents"], 3, 1e-6, 1e6)
        mat = scene.materials[obj.material]
        if mat.metallic or mat.specular or any(mat.emission):
            raise ValueError("analytic diffuse/flat material cannot silently ignore solid response")
        if kind == "stack":
            axis, count = spec["axis"], spec["count"]
            spacing = _number(spec["spacing"], 1e-6)
            if (type(axis) is not int or axis not in range(3) or type(count) is not int
                    or not 1 <= count <= 16777216 or (count-1)*spacing/2 > half[axis]):
                raise ValueError("plane stack exceeds its conservative envelope")
            # A centered stack consists of distinct, zero-thickness rectangles.
            # Exclude nonrepresentable layer separations at the authored scale.
            if count > 1 and spacing < max(half)*2**-23:
                raise ValueError("plane spacing below float32 coordinate resolution")
            specs[id] = dict(spec, half=half, spacing=spacing, facing=0)
        else:
            if spec["facing"] not in ("outward", "inward"):
                raise ValueError("shell facing must be outward or inward")
            specs[id] = dict(spec, half=half, axis=0, count=6, spacing=0.,
                             facing=1 if spec["facing"] == "outward" else -1)
    f = d["field"]
    optional = [k for k in ("radial_mode", "phase_track") if isinstance(f, dict) and k in f]
    _keys(f, "center amplitude bias visible tint_interval tint" + "".join(" "+k for k in optional))
    # A fractional potential can have an authored interval extending beyond
    # [0,1]. Preserve the real endpoints instead of clamping the band width.
    v = _vec(f["visible"], 2, -16, 16)
    t = _vec(f["tint_interval"], 2, -16, 16)
    if not v[0] <= t[0] <= t[1] <= v[1] or v[0] == v[1]:
        raise ValueError("invalid fractional coverage/tint intervals")
    mode = f.get("radial_mode", "reciprocal")
    if mode not in ("reciprocal", "distance"):
        raise ValueError("invalid analytic radial mode")
    phase = f.get("phase_track", [])
    if not isinstance(phase, list) or ("phase_track" in f and len(phase)<2):
        raise ValueError("phase track needs ordered endpoint keys")
    ticks, offsets = [], []
    for key in phase:
        _keys(key, "tick offset")
        tick = key["tick"]
        if type(tick) is not int or not 0<=tick<=scene.duration_ticks or (ticks and tick<=ticks[-1]):
            raise ValueError("phase track ticks must increase within the scene")
        ticks.append(tick)
        offsets.append(_number(key["offset"], -16, 16))
    if ticks and (ticks[0]!=0 or ticks[-1]!=scene.duration_ticks):
        raise ValueError("phase track must span the scene")
    field = dict(center=_vec(f["center"],3), amplitude=_number(f["amplitude"]),
                 bias=_vec(f["bias"],2), visible=v, tint_interval=t, tint=_vec(f["tint"],3,0,1),
                 radial_mode=mode, phase_ticks=tuple(ticks), phase_offsets=tuple(offsets))
    lights = []
    if not isinstance(d["lights"], list):
        raise ValueError("analytic surface lights must be a list")
    for light in d["lights"]:
        if not isinstance(light, dict):
            raise ValueError("invalid analytic surface light")
        kind = light.get("kind")
        if kind == "point":
            _keys(light, "kind position range front middle back")
            item = dict(kind=kind, position=_vec(light["position"],3),
                        range=_number(light["range"],1e-6))
        elif kind == "directional":
            _keys(light, "kind toward front middle back")
            direction = _unit(_vec(light["toward"],3))
            if not any(direction):
                raise ValueError("zero directional light")
            item = dict(kind=kind, toward=direction)
        else:
            raise ValueError("unsupported analytic surface light")
        lights.append(dict(item, **{c:_vec(light[c],3,0,16) for c in ("front","middle","back")}))
    from film_surface_screen import compile_screen
    return dict(objects=specs, field=field, lights=lights, ambient=_vec(d["ambient"],3,0,16),
                duration=scene.duration_ticks, screen=compile_screen(d["screen"]) if "screen" in d else None)


def phase_at(field, tick):
    ticks, offsets = field["phase_ticks"], field["phase_offsets"]
    if not ticks:
        return 0.
    if tick<=ticks[0]:
        return offsets[0]
    if tick>=ticks[-1]:
        return offsets[-1]
    hi=bisect_right(ticks,tick)
    lo=hi-1
    alpha=(tick-ticks[lo])/(ticks[hi]-ticks[lo])
    return offsets[lo]+(offsets[hi]-offsets[lo])*alpha


def coverage(config, tick, point):
    """Return (visible,tinted). Undefined singular samples are rejected."""
    f = config["field"]
    radius = math.dist(f["center"], point)
    if radius == 0:
        return False, False
    u = min(1., max(0., tick/config["duration"]))
    radial = f["amplitude"]*radius if f["radial_mode"]=="distance" else f["amplitude"]/radius
    value = radial + f["bias"][0] + (f["bias"][1]-f["bias"][0])*u
    if not math.isfinite(value):
        return False, False
    value -= math.floor(value)
    if f["phase_ticks"]:
        phase=phase_at(f,tick)
        return f["visible"][0]+phase <= value <= f["visible"][1]+phase, f["tint_interval"][0]+phase < value < f["tint_interval"][1]+phase
    return f["visible"][0] <= value <= f["visible"][1], f["tint_interval"][0] < value < f["tint_interval"][1]


def intersect(config, spec, tick, local_origin, local_ray, origin, ray, begin, end):
    """Use world ray distance directly, even with affine object transforms.

    Reject masked/cull-failed candidates before the minimum. The loop order
    breaks exact within-object ties; the renderer applies the authored object
    tie-break independently. No marching epsilon moves an actual surface.
    """
    half = spec["half"]
    if spec["kind"] == "stack":
        a = spec["axis"]
        if local_ray[a] == 0:
            return None
        order=range(spec["count"]) if local_ray[a]>0 else range(spec["count"]-1,-1,-1)
        candidates = ((a, (i-(spec["count"]-1)*.5)*spec["spacing"],
                       -1 if local_ray[a] > 0 else 1) for i in order)
    else:
        candidates = ((a, sign*half[a], sign*spec["facing"])
                      for a in range(3) for sign in (-1,1))
    best = None
    for axis, coordinate, sign in candidates:
        component = local_ray[axis]
        if component == 0 or component*sign >= 0:
            continue
        t = (coordinate-local_origin[axis])/component
        if not begin <= t < end or (best is not None and t >= best[0]):
            continue
        local = tuple(o+t*d for o,d in zip(local_origin,local_ray))
        if any(abs(local[i]) > half[i] for i in range(3) if i != axis):
            continue
        point = tuple(o+t*d for o,d in zip(origin,ray))
        if spec["masked"] and not coverage(config,tick,point)[0]:
            continue
        normal = tuple(float(sign) if i == axis else 0. for i in range(3))
        best = (t, local, normal)
        if spec["kind"]=="stack": break # ordered by world distance
    return best


def shade(config, spec, tick, base, point, normal):
    if spec["flat"]:
        return tuple(base[:3])
    if spec["masked"] and coverage(config,tick,point)[1]:
        base = config["field"]["tint"]
    response = list(config["ambient"])
    for light in config["lights"]:
        if light["kind"] == "point":
            delta = tuple(a-b for a,b in zip(light["position"],point))
            distance = math.hypot(*delta)
            if distance == 0:
                continue
            attenuation = max(0., 1.-distance/light["range"])
            toward = tuple(x/distance for x in delta)
        else:
            attenuation, toward = 1., light["toward"]
        cosine = sum(a*b for a,b in zip(normal,toward))
        for c in range(3):
            response[c] += attenuation*(max(0.,cosine)*light["front"][c]
                + max(0.,1.-abs(cosine))*light["middle"][c]
                + max(0.,-cosine)*light["back"][c])
    return tuple(min(1.,max(0.,base[c]*response[c])) for c in range(3))


def admit_work(config, workload, rendering, policy):
    if config is None:
        return workload
    candidates = sum(x["count"] for x in config["objects"].values())
    # Conservative weight includes local intersections, coverage and lighting.
    weight = 32*candidates + 32*len(config["lights"])
    key_count=len(config["field"]["phase_ticks"])
    if key_count:
        weight+=key_count+candidates*(8*key_count.bit_length()+8)
    extra={}
    if config["screen"] is not None:
        from film_surface_screen import scratch_bytes
        import nwp_package as nwp
        scratch=scratch_bytes(rendering["width"],rendering["height"])
        size=workload["prepared_scene_bytes"]+scratch
        if size>nwp.MAX_BUFFER_BYTES:
            raise ValueError("analytic surface screen scratch exceeds package buffer limit")
        extra=dict(prepared_scene_bytes=size,analytic_screen_scratch_bytes=scratch)
        weight+=256+config["screen"]["ssao"]["samples"]*16
    required = workload["work_units"] + weight
    if required > policy(rendering)["max_pixel_iterations"]:
        raise ValueError("analytic surface candidates exceed configured per-pixel iteration budget")
    return dict(workload, work_units=required, analytic_surface_candidates=candidates,
                analytic_surface_lights=len(config["lights"]),**extra)


def _replace(source, old, new):
    if source.count(old) != 1:
        raise ValueError("analytic film specialization anchor changed: "+old[:80])
    return source.replace(old,new)


def specialize(source, config, literal, entry_point):
    """Lower the opt-in geometry into the existing Common/DXR trace function.

    All existing generated shaders are unchanged when the feature is absent.
    The immutable scene table and prepared-frame ABI are reused verbatim.
    """
    if config is None:
        return source
    f = config["field"]
    constants = [
        f"#define SURFACE_CENTER {literal(f['center'])}",
        f"#define SURFACE_AMP {literal(f['amplitude'])}",
        f"#define SURFACE_BIAS {literal(f['bias'])}",
        f"#define SURFACE_VISIBLE {literal(f['visible'])}",
        f"#define SURFACE_TINT_INTERVAL {literal(f['tint_interval'])}",
        f"#define SURFACE_TINT {literal(f['tint'])}",
        f"#define SURFACE_AMBIENT {literal(config['ambient'])}",
    ]
    if f["radial_mode"]=="distance":
        constants.append("#define SURFACE_RADIAL_DISTANCE 1")
    if f["phase_ticks"]:
        count=len(f["phase_ticks"])
        constants.append(f"#define SURFACE_PHASE_KEYS {count}")
        constants.append("static const uint surfacePhaseTicks[SURFACE_PHASE_KEYS]={"+",".join(str(t)+"u" for t in f["phase_ticks"])+"};")
        constants.append("static const float surfacePhaseOffsets[SURFACE_PHASE_KEYS]={"+",".join(literal(x) for x in f["phase_offsets"])+"};")
    cases = []
    for i, spec in enumerate(config["objects"].values()):
        cases.append(f"case {i}u: s.kind={int(spec['kind']=='shell')}u;"
                     f"s.axis={spec['axis']}u;s.count={spec['count']}u;"
                     f"s.spacing={literal(spec['spacing'])};s.halfSize={literal(spec['half'])};"
                     f"s.facing={spec['facing']};s.masked={str(spec['masked']).lower()};"
                     f"s.flat={str(spec['flat']).lower()};break;")
    definitions = "\n".join(constants) + """
struct SurfaceSpec { uint kind,axis,count; float spacing; float3 halfSize; int facing; bool masked,flat; };
SurfaceSpec surfaceSpec(uint i) { SurfaceSpec s=(SurfaceSpec)0; switch(i) {
""" + "\n".join(cases) + "\n} return s; }\n"
    lights = []
    for l in config["lights"]:
        if l["kind"] == "point":
            setup = (f"float3 delta={literal(l['position'])}-hit.position;"
                     f"float distance=length(delta);float attenuation=distance>0?saturate(1-distance/{literal(l['range'])}):0;"
                     "float3 toward=distance>0?delta/distance:float3(0,0,0);")
        else:
            setup = f"float3 toward={literal(l['toward'])};float attenuation=1;"
        lights.append("{"+setup+"float cosine=dot(hit.normal,toward);response+=attenuation*("
                      f"saturate(cosine)*{literal(l['front'])}+saturate(1-abs(cosine))*{literal(l['middle'])}"
                      f"+saturate(-cosine)*{literal(l['back'])});"+"}")
    defs = definitions + Path(__file__).resolve().parents[1].joinpath("shaders/nw13/film_surfaces.hlsl").read_text(encoding="utf-8")
    a,b = source.index("bool traceObject("),source.index("bool trace(", source.index("bool traceObject("))
    source = source[:a]+defs+"\n"+source[b:]
    a=source.index("    uint i=hit.objectId;\n    ObjectFrame pose=FILM_OBJECT(i);")
    b=source.index("\nfloat3 miss(",a)
    source=source[:a]+"    return true;\n}\n"+source[b:]
    a=source.index("float3 miss(")
    b=source.index("float3 sceneSample(",a)
    source=source[:a]+"""float3 miss(float3 ray) { return MISS_RADIANCE; }
float3 direct(FILM_OBJECT_PARAM Hit hit,float3 ray,uint t,uint stateBase) {
    SurfaceSpec s=surfaceSpec(hit.objectId);
    float3 base=materialAt(hit.objectId).base;
    if(s.flat)return base;
    bool tinted=false;
    if(s.masked)surfaceCoverage(hit.position,actionAt(t),tinted);
    if(tinted)base=SURFACE_TINT;
    float3 response=SURFACE_AMBIENT;
"""+"\n".join(lights)+"\n    return saturate(base*response);\n}\n"+source[b:]
    if config["screen"] is not None:
        from film_surface_screen import specialize as screen_specialize
        return screen_specialize(source,config["screen"],literal,entry_point)
    return source
