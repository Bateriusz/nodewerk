"""Finite, one-sided rectangles owned by ordinary static Common box rows."""
from dataclasses import dataclass
import math

from film_wire_numeric import fp32


KEY = "finite_receivers"
MARKER = "#define NW_FINITE_RECEIVERS_V1 1"
MAX_RECEIVERS = 32
CANDIDATE_WORK = 128
AXES = ((1, 2), (0, 2), (0, 1))


@dataclass(frozen=True)
class Receiver:
    ordinal: int
    axis: int
    front: int
    half_extents: tuple[float, float, float]
    uv_min: tuple[float, float]
    uv_max: tuple[float, float]

    @property
    def axes(self):
        return AXES[self.axis]


def _fail(reason):
    raise ValueError(f"{KEY}: {reason}")


def _uv(value):
    if (type(value) is not list or len(value) != 2 or
            any(type(x) not in (int, float) or not -4096 <= x <= 4096 for x in value)):
        _fail("UV0 endpoints must be two finite numeric coordinates in [-4096,4096]")
    return tuple(map(fp32, value))


def admit(settings, scene, dispatch, feedback, emitter, recipes, bounds, graph_settings):
    if KEY not in settings:
        return {}
    from film_point_shadow_casters import compile_options

    raw = settings[KEY]
    if (type(raw) is not dict or set(raw) != {"version", "objects"} or
            type(raw["version"]) is not int or raw["version"] != 1):
        _fail("expected version 1 and objects")
    rows = raw["objects"]
    if type(rows) is not list or not 1 <= len(rows) <= MAX_RECEIVERS:
        _fail(f"requires 1..{MAX_RECEIVERS} receiver rows")
    if (dispatch.profile != "production-v1" or feedback is not None or emitter is not None or
            settings.get("effects") or settings["rendering"]["reflection_bounces"] or
            any(key in settings for key in ("analytic_surfaces", "solid_surface", "projected_surface",
                                            "screen_layers", "media", "convex_fields"))):
        _fail("requires stateless opaque Common without effects or reflections")
    compile_options(optimization=graph_settings.get("optimization", "O2"),
                    target="cs_" + graph_settings.get("shader_model", "6_0"), feature=KEY)
    policy = scene.film_point_shadow_casters
    if policy is None or policy.lights is None:
        _fail("requires point_shadow_casters version 2 with explicit receiver exclusions")
    ordinals = {name: index for index, name in enumerate(scene.objects)}
    result = {}
    for row in rows:
        if type(row) is not dict or set(row) != {"object", "axis", "front", "uv_min", "uv_max"}:
            _fail("each row owns one object, axis, front, uv_min and uv_max")
        name, axis, front = (row[key] for key in ("object", "axis", "front"))
        if type(name) is not str or name not in ordinals or name in result:
            _fail("receiver IDs must be unique existing object names")
        if type(axis) is not str or axis not in ("x", "y", "z") or type(front) is not int or front not in (-1, 1):
            _fail(f"{name}: expected local axis x/y/z and front sign -1 or +1")
        index = ordinals[name]
        if index not in policy.ordinals:
            _fail(f"{name}: receiver must be excluded from point-shadow casters")
        obj = scene.objects[name]
        if ((scene.film_quad_fracture is not None and index >= scene.film_quad_fracture.first_object) or
                recipes[obj.geometry]["operator"] != "nw.geom.box"):
            _fail(f"{name}: receiver must own an ordinary box envelope")
        current = obj
        while current is not None:
            if current.tracks:
                _fail(f"{name}: receiver world transform must be static")
            current = scene.objects.get(current.parent)
        size = tuple(map(fp32, bounds[obj.geometry].maximum))
        if any(not math.isfinite(x) or x <= 0 for x in size):
            _fail(f"{name}: collapsed or nonfinite binary32 local envelope")
        uv_min, uv_max = _uv(row["uv_min"]), _uv(row["uv_max"])
        if any(a == b for a,b in zip(uv_min, uv_max, strict=True)):
            _fail(f"{name}: collapsed binary32 UV0 interval")
        result[name] = Receiver(index, "xyz".index(axis), front, size, uv_min, uv_max)
    return result


def certify(receivers, scene, packed, swept):
    """Check the actual packed plane and its broad-phase reserve in world space."""
    from film_wire_transform import static_bounds

    for name, receiver in receivers.items():
        half = receiver.half_extents
        local = tuple(0.0 if i == receiver.axis else x for i,x in enumerate(half))
        low, high = static_bounds((tuple(-x for x in local), local), packed[name])
        box_low, box_high = swept[receiver.ordinal]
        reserve = max(1.0, *map(abs, low), *map(abs, high)) * 2**-20
        if (sum(fp32(a) < fp32(b) for a,b in zip(low, high, strict=True)) < 2 or
                any(fp32(a) + reserve > x or y + reserve > fp32(b)
                    for a,b,x,y in zip(box_low, box_high, low, high, strict=True)) or
                any(not scene.contains_point(p) for p in (low, high))):
            _fail(f"{name}: packed receiver extent or enclosing world reserve is unsafe")


def selector_work(receivers):
    return 8 + 4 * len(receivers)


def intersect(receiver, local_origin, local_ray, begin, end):
    """Reference hit in world-ray distance with an exclusive segment end."""
    axis = receiver.axis
    if local_ray[axis] * receiver.front >= 0:
        return None
    distance = -local_origin[axis] / local_ray[axis]
    if not begin <= distance < end:
        return None
    point = tuple(a + b * distance for a,b in zip(local_origin, local_ray, strict=True))
    axes = receiver.axes
    if any(abs(point[i]) > receiver.half_extents[i] for i in axes):
        return None
    uv = tuple(a + (b-a) * (0.5 + 0.5 * point[i] / receiver.half_extents[i])
               for a,b,i in zip(receiver.uv_min, receiver.uv_max, axes, strict=True))
    normal = tuple(float(receiver.front) if i == axis else 0.0 for i in range(3))
    return distance, point, normal, uv


def specialize(source, receivers, shaders):
    if not receivers:
        return source
    from nw13_film import _literal, _specialize_once
    from film_resources import require
    from nwp_package import MAX_BLOB_BYTES

    change = _specialize_once
    helper = (shaders / "film_finite_receiver.hlsl").read_text(encoding="utf-8")
    cases = []
    for row in sorted(receivers.values(), key=lambda row: row.ordinal):
        u,v = row.axes
        cases.append(f"    case {row.ordinal}u:return traceFiniteReceiver(pose,i,origin,ray,begin,rayEnd,"
                     f"{row.axis}u,{u}u,{v}u,{row.front}.0,{_literal((row.half_extents[u],row.half_extents[v]))},"
                     f"{_literal(row.uv_min)},{_literal(row.uv_max)},hit);")
    anchor = "bool traceObject(ObjectFrame pose,uint i,float3 origin,float3 ray,float begin,float rayEnd,inout Hit hit) {"
    source = change(source, "normal, localHit; uint objectId", "normal, localHit; float2 receiverUV; uint finiteReceiver, objectId")
    source = change(source, anchor, MARKER + "\n" + helper + "\n" + anchor +
                    "\n    switch(i){\n" + "\n".join(cases) + "\n    }")
    source = change(source, "if (hit.objectId==0xffffffffu) return false;",
                    "if (hit.objectId==0xffffffffu) return false;\n    if(hit.finiteReceiver!=0u)return true;")
    # A nearer ordinary/fracture hit must clear the prior receiver tag.
    source = change(source, "    hit.localHit=p;\n    hit.objectId=i;",
                    "    hit.localHit=p;\n    hit.finiteReceiver=0u;\n    hit.objectId=i;")
    if "#define FRACTURE_FIRST " in source:
        source = change(source, "hit.distance=best;hit.objectId=i;hit.position=world;",
                        "hit.distance=best;hit.objectId=i;hit.position=world;hit.finiteReceiver=0u;")
    require("finite receiver generated shader source bytes", len(source.encode("utf-8")),
            MAX_BLOB_BYTES, "reuse static receiver owners or split the film")
    return source
