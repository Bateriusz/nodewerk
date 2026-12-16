"""Closed source-owned UV materials on the ordinary Common hit path.

The procedural color field is a modern authored translation. Only the finite
animation-noise phase and six-face Cube mapping retain their source arithmetic.
No bitmap VM, runtime texture resource, or NFS record is introduced.
"""
from dataclasses import dataclass
from itertools import product
from math import acos, atan2, floor, hypot, isfinite, pi

from film_wire_numeric import fp32


KEY = "unlit_uv"
MARKER = "#define NW_UNLIT_UV_V1 1"
LOOKUP_WORK = 128
OCTAVE_WORK = 160
PHASE_WORK = 512
DOMAIN = 512


def fail(reason):
    raise ValueError(f"{KEY}: {reason}")


def record(raw, fields):
    if type(raw) is not dict or raw.keys() != set(fields.split()):
        fail(f"expected exactly {fields}")
    return raw


def number(raw, low, high):
    if type(raw) not in (int, float) or not low <= raw <= high:
        fail(f"expected a finite binary32 number in [{low}, {high}]")
    value = fp32(raw)
    if not isfinite(value) or raw and abs(value) < 2**-126:
        fail("nonzero scalar must survive binary32 storage and execution")
    return value or 0.


def uint(raw, low, high):
    if type(raw) is not int or not low <= raw <= high:
        fail(f"expected an original JSON integer in [{low}, {high}]")
    return raw


def vector(raw, length, low, high):
    if type(raw) is not list or len(raw) != length:
        fail(f"expected exactly {length} numeric components")
    return tuple(number(x, low, high) for x in raw)


def add(a, b):
    return fp32(a+b)


def mul(a, b):
    return fp32(a*b)


def dot(a, b):
    return add(add(mul(a[0], b[0]), mul(a[1], b[1])), mul(a[2], b[2]))


def mix(value):
    value = ((value ^ (value >> 16))*0x7feb352d) & 0xffffffff
    value = ((value ^ (value >> 15))*0x846ca68b) & 0xffffffff
    return value ^ (value >> 16)


def lerp(a, b, weight):
    return add(a, mul(fp32(b-a), weight))


def saturate(value):
    return min(1., max(0., value))


def noise(uv, frequency, seed):
    p = tuple(mul(fp32(x-floor(x)), frequency) for x in uv)
    cell = tuple(floor(x) for x in p)
    f = tuple(fp32(x-q) for x, q in zip(p, cell, strict=True))
    fade = tuple(mul(mul(mul(x, x), x), add(mul(x, fp32(mul(6., x)-15.)), 10.)) for x in f)

    def corner(x, y):
        key = (((x % frequency)*0x9e3779b9) ^ ((y % frequency)*0x85ebca6b) ^ seed) & 0xffffffff
        return mul(fp32(mix(key)), 2**-32)

    x, y = cell
    return lerp(lerp(corner(x, y), corner(x+1, y), fade[0]),
                lerp(corner(x, y+1), corner(x+1, y+1), fade[0]), fade[1])


@dataclass(frozen=True)
class Texture:
    seed: int
    frequency: int
    octaves: int
    persistence: float
    amplitude: float
    contrast: float
    low: tuple
    high: tuple

    @property
    def work(self):
        return LOOKUP_WORK + OCTAVE_WORK*self.octaves

    def at(self, uv):
        total, weights, weight = 0., 0., 1.
        for octave in range(self.octaves):
            total = add(total, mul(noise(uv, self.frequency << octave, self.seed), weight))
            weights = add(weights, weight)
            weight = mul(weight, self.persistence)
        value = saturate(add(.5, mul(self.contrast, fp32(fp32(total/weights)-.5))))
        return tuple(saturate(mul(self.amplitude, lerp(a, b, value)))
                     for a, b in zip(self.low, self.high, strict=True))


def texture(raw, *, max_octaves=4):
    record(raw, "seed frequency octaves persistence amplitude contrast low high")
    frequency = uint(raw["frequency"], 1, 128)
    octaves = uint(raw["octaves"], 1, max_octaves)
    if frequency & (frequency-1) or frequency << (octaves-1) > 256:
        fail("noise needs a power-of-two frequency and highest octave at most 256")
    return Texture(uint(raw["seed"], 0, 255), frequency, octaves,
                   number(raw["persistence"], 0, 1), number(raw["amplitude"], 0, 8),
                   number(raw["contrast"], 0, 8), vector(raw["low"], 3, 0, 1), vector(raw["high"], 3, 0, 1))


def source_noise(time):
    from nw06_retained_geometry_wire import permutation
    table = permutation()
    index = int(mul(fp32(time-floor(time)), 65536.))
    return fp32((table[index >> 8] | table[index & 255] << 8)/65535.)


@dataclass(frozen=True)
class Phase:
    value: tuple | None
    viewport: tuple = ()
    scale: float = 0.
    offsets: tuple = ()

    def at(self, tick):
        if self.value is not None:
            return self.value
        offset, span, duration = self.viewport
        time = mul(add(offset, mul(span, fp32(fp32(tick)/duration))), self.scale)
        return tuple(source_noise(add(time, shift)) for shift in self.offsets)


def phase(raw, scene):
    if type(raw) is not dict:
        fail("phase must be a closed frozen or source_noise16 record")
    if raw.get("kind") == "frozen":
        record(raw, "kind value")
        return Phase(vector(raw["value"], 2, 0, 1))
    record(raw, "kind viewport scene_scale offsets")
    if raw["kind"] != "source_noise16":
        fail("unknown phase kind")
    value = raw["viewport"]
    if type(value) is not list or len(value) != 3:
        fail("viewport requires offset, span and exact child duration")
    offset, span = (number(x, 0, 1) for x in value[:2])
    duration = uint(value[2], 1, 2**24)
    if duration != scene.duration_ticks or span == 0 or offset+span > 1 or sum(value[:2]) > 1:
        fail("viewport must match the exact normalized child duration")
    clock = offset, span, duration
    optics = scene.film_camera_optics
    lights = scene.film_source_point_lights
    scale = number(raw["scene_scale"], 0, 4)
    if optics and (optics.offset, optics.span, optics.duration) != clock:
        fail("viewport must match the source camera clock")
    if lights and (lights.viewport != clock or lights.scene_scale != scale):
        fail("phase must match the source point-light scene clock")
    fracture = scene.film_quad_fracture
    if fracture and fracture.releases and any((row[4], row[5], row[3]) != clock for row in fracture.groups):
        fail("viewport must match the ordered release clock")
    if mul(add(offset, span), scale) > 4:
        fail("source phase clock exceeds the finite domain")
    return Phase(None, clock, scale, vector(raw["offsets"], 2, 0, 1))


def box_uv(point, half, units, wraparound, face=None):
    """Six source Cube faces, including scale and wrap before UV affine."""
    if face is None:
        face = min(range(6), key=lambda f: (abs(point[f//2]-(-1 if f % 2 == 0 else 1)*half[f//2]), f))
    x, y, z = (mul(v, units) for v in point)
    hx, hy, hz = (mul(v, units) for v in half)
    result = ((fp32(hz-z), fp32(hy-y)), (add(hz, z), fp32(hy-y)),
              (add(hx, x), add(hz, z)), (add(hx, x), fp32(hz-z)),
              (add(hx, x), fp32(hy-y)), (fp32(hx-x), fp32(hy-y)))[face]
    if wraparound:
        shift = (0., add(mul(2., hz), mul(2., hx)), 0., 0., mul(2., hz),
                 add(mul(4., hz), mul(2., hx)))[face]
        result = add(result[0], shift), result[1]
    return result


def affine_uv(uv, transform):
    return tuple(add(add(mul(row[0], uv[0]), mul(row[1], uv[1])), row[2]) for row in transform)


@dataclass(frozen=True)
class Binding:
    owner: int
    objects: tuple
    kind: str
    field: Texture
    half: dict
    units: float = 1.
    wrap: bool = False
    transform: tuple = ()
    phase: Phase | None = None
    latitude: tuple = ()
    horizon: tuple = ()
    inner: float = 0.

    @property
    def work(self):
        return self.field.work + (192 if self.kind == "latitude_sky" else 128)

    def at(self, name, point, tick):
        if self.kind == "box_noise":
            uv = affine_uv(box_uv(point, self.half[name], self.units, self.wrap), self.transform)
            return self.field.at(tuple(add(a, b) for a, b in zip(uv, self.phase.at(tick), strict=True)))
        length = hypot(*point)
        n = tuple(x/length for x in point)
        uv = ((.5+atan2(n[2], n[0])/(2*pi)) % 1 if n[0] or n[2] else 0.,
              acos(max(-1., min(1., n[1])))/pi)
        center, width, tint, gain = self.horizon
        weight = max(0., 1-abs(uv[1]-center)/width)**2
        detail = self.field.at(uv)
        bottom, top = self.latitude
        return tuple(saturate(lerp(t, b, uv[1])+gain*c*weight+d)
                     for t, b, c, d in zip(top, bottom, tint, detail, strict=True))


@dataclass(frozen=True)
class Profile:
    materials: dict
    ordinals: dict

    @property
    def animated(self):
        return tuple(row for row in self.materials.values() if row.phase and row.phase.value is None)

    @property
    def sky_objects(self):
        return tuple(name for row in self.materials.values() if row.kind == "latitude_sky" for name in row.objects)

    @property
    def work(self):
        return 16+8*len(self.ordinals)+max(row.work for row in self.materials.values())


def common(settings, scene, dispatch, feedback, emitter, graph_settings, feature):
    from film_point_shadow_casters import compile_options
    if (dispatch.profile != "production-v1" or feedback is not None or emitter is not None or len(scene.shots) != 1
            or settings.get("effects") or settings["rendering"]["reflection_bounces"]
            or settings["rendering"]["samples"] != 1
            or any(key in settings for key in ("analytic_surfaces", "solid_surface", "projected_surface", "screen_layers", "media"))):
        raise ValueError(f"{feature}: requires one stateless single-sample Common shot without effects or reflections")
    shot = scene.shots[0]
    if shot.position_track or shot.target_track or shot.transition != "cut" or shot.transition_ticks:
        raise ValueError(f"{feature}: requires one fixed base camera with optional source optics")
    if not 0 < settings["rendering"]["max_distance"] <= 256:
        raise ValueError(f"{feature}: primary reach must fit 256 units")
    compile_options(optimization=graph_settings.get("optimization", "O2"),
                    target="cs_"+graph_settings.get("shader_model", "6_0"), feature=feature)


def admit(settings, scene, dispatch, feedback, emitter, recipes, bounds, graph_settings):
    if KEY not in settings:
        return None
    common(settings, scene, dispatch, feedback, emitter, graph_settings, KEY)
    raw = record(settings[KEY], "version materials")
    uint(raw["version"], 1, 1)
    rows = raw["materials"]
    used = {obj.material for obj in scene.objects.values()}
    if type(rows) is not dict or not 1 <= len(rows) <= 8 or not rows.keys() <= used:
        fail("materials must bind 1..8 exact used material names")
    ordinals = {name: index for index, name in enumerate(scene.objects)}
    policy = scene.film_point_shadow_casters
    lights = scene.film_source_point_lights
    result, owned, owners = {}, {}, set()
    for material in scene.materials:
        if material not in rows:
            continue
        row = rows[material]
        if type(row) is not dict or row.get("kind") not in ("box_noise", "latitude_sky"):
            fail("material kind must be box_noise or latitude_sky")
        sky = row["kind"] == "latitude_sky"
        record(row, "owner objects kind latitude horizon detail" if sky else "owner objects kind uv phase texture")
        owner = uint(row["owner"], 1, 0xfffffffe)
        if owner in owners:
            fail("material owners must be unique")
        owners.add(owner)
        names = row["objects"]
        actual = tuple(name for name, obj in scene.objects.items() if obj.material == material)
        if (type(names) is not list or any(type(name) is not str for name in names)
                or len(set(names)) != len(names) or set(names) != set(actual)):
            fail("each material must list every exact used object once")
        m = scene.materials[material]
        if m.base_color[3] != 1 or m.metallic or m.specular or any(m.emission):
            fail("selected materials must be opaque, nonreflective and free of a second emission")
        if lights and material in lights.receivers or any(name in scene.film_finite_receivers for name in actual):
            fail("binding overlaps another named material/receiver feature")
        half = {}
        inner = None
        for name in actual:
            obj, ordinal = scene.objects[name], ordinals[name]
            if (scene.film_quad_fracture and ordinal >= scene.film_quad_fracture.first_object
                    or obj.geometry in settings.get("convex_fields", {}).get("roots", ())):
                fail("selected material must own ordinary stock geometry")
            if settings["rendering"]["shadows"] and scene.lights and (policy is None or ordinal not in policy.ordinals):
                fail("selected objects must be excluded from point-shadow casters")
            recipe = recipes[obj.geometry]
            if sky:
                children = recipe["children"]
                if (recipe["operator"] != "nw.geom.subtract" or len(children) != 2
                        or any(child["operator"] != "nw.geom.sphere" for child in children)):
                    fail("sky requires an ordinary concentric sphere/subtract shell")
                outer, radius = (fp32(child["parameters"]["radius"]) for child in children)
                if not 2**-16 <= radius < outer <= 256 or outer-radius < 8*settings["rendering"]["epsilon"]:
                    fail("sky shell must have a positive resolved thickness")
                if inner is not None and inner != radius:
                    fail("one sky binding must retain the same inward radius")
                inner = radius
                current = obj
                while current:
                    if current.tracks:
                        fail("sky shell must have one static packed world transform")
                    current = scene.objects.get(current.parent)
            elif recipe["operator"] != "nw.geom.box":
                fail("box_noise requires ordinary box geometry")
            else:
                half[name] = tuple(fp32(x) for x in bounds[obj.geometry].maximum)
                if any(not 2**-16 <= x <= 256 for x in half[name]):
                    fail("box extent exceeds the finite UV mapping domain")
            owned[ordinal] = material
        if sky:
            latitude = record(row["latitude"], "bottom top")
            band = record(row["horizon"], "center width color gain")
            result[material] = Binding(owner, actual, row["kind"], texture(row["detail"], max_octaves=2), half,
                latitude=(vector(latitude["bottom"], 3, 0, 1), vector(latitude["top"], 3, 0, 1)),
                horizon=(number(band["center"], 0, 1), number(band["width"], 2**-16, 1),
                         vector(band["color"], 3, 0, 1), number(band["gain"], 0, 8)), inner=inner)
            continue
        uv = record(row["uv"], "units_per_local wraparound transform")
        units = number(uv["units_per_local"], 2**-16, 1024)
        if type(uv["wraparound"]) is not bool:
            fail("wraparound must be a boolean")
        transform = uv["transform"]
        if type(transform) is not list or len(transform) != 2:
            fail("UV affine must contain two rows")
        transform = tuple(vector(values, 3, -1024, 1024) for values in transform)
        # A marched point belongs to the stored field slab, which includes
        # the ordinary four-epsilon halo. Enclose its tangent coordinates as
        # well as the exact face corners before expanding any shader text.
        halo = 4*settings["rendering"]["epsilon"]
        for size in half.values():
            for face in range(6):
                for signs in product((-1, 1), repeat=2):
                    axes = [i for i in range(3) if i != face//2]
                    point = [0., 0., 0.]
                    point[face//2] = size[face//2]*(-1 if face % 2 == 0 else 1)
                    for axis, sign in zip(axes, signs, strict=True):
                        point[axis] = fp32(size[axis]+halo)*sign
                    raw_uv = box_uv(point, size, units, uv["wraparound"], face)
                    values = affine_uv(raw_uv, transform)
                    error = tuple(max(1., abs(a*raw_uv[0])+abs(b*raw_uv[1])+abs(c))*2**-18
                                  for a, b, c in transform)
                    if any(abs(x)+reserve > 4096 for x, reserve in zip(values, error, strict=True)):
                        fail("transformed face-corner UV exceeds [-4096,4096]")
        result[material] = Binding(owner, actual, row["kind"], texture(row["texture"]), half,
                                   units, uv["wraparound"], transform, phase(row["phase"], scene))
    return Profile(result, owned)


def eye_bounds(scene):
    optics = scene.film_camera_optics
    return (optics.eye_bounds if optics and hasattr(optics, "eye_bounds") else
            tuple((fp32(x), fp32(x)) for x in scene.shots[0].position))


def certify(profile, scene, packed, epsilon):
    if profile is None:
        return {}
    eye = eye_bounds(scene)
    result = {}
    for row in profile.materials.values():
        if row.kind != "latitude_sky":
            continue
        for name in row.objects:
            inverse = packed[name]
            intervals = []
            for axis in inverse[:3]:
                low = high = axis[3]
                for coefficient, (a, b) in zip(axis[:3], eye, strict=True):
                    low += min(coefficient*a, coefficient*b)
                    high += max(coefficient*a, coefficient*b)
                margin = (1+abs(low)+abs(high))*2**-18
                intervals.append((low-margin, high+margin))
            distance = hypot(*(max(abs(a), abs(b)) for a, b in intervals))
            clearance = row.inner-distance
            if clearance <= max(32*epsilon, row.inner*2**-16):
                fail(f"{name}: complete camera domain must be inside the shell air region")
            result[name] = {"camera_local_radius_upper": distance, "inner_radius": row.inner,
                            "camera_clearance_lower": clearance}
    return result


def texture_expression(field, uv, literal):
    return (f"unlitTexture({uv},{field.seed}u,{field.frequency}u,{field.octaves}u,"
            f"{literal(field.persistence)},{literal(field.amplitude)},{literal(field.contrast)},"
            f"{literal(field.low)},{literal(field.high)})")


def specialize(source, scene, entry, shaders):
    profile = scene.film_unlit_uv
    if profile is None or entry != "CSMain":
        return source
    from film_resources import require
    from nw13_film import _literal as literal, _specialize_once as change
    from nwp_package import MAX_BLOB_BYTES

    helper = (shaders/"film_unlit_uv.hlsl").read_text(encoding="utf-8")
    animated = profile.animated
    phases = {row.owner: i for i, row in enumerate(animated)}
    if animated:
        from nw06_retained_geometry_wire import permutation
        values = permutation()[:256]
        packed = tuple(sum(values[4*i+j] << (8*j) for j in range(4)) for i in range(64))
        helper += ("\nstatic const uint unlitPermutation[64]={"+",".join(f"{x}u" for x in packed)+"};\n"
                   f"groupshared float2 unlitPhase[{len(animated)}];\n"
                   "uint unlitByte(uint i){return (unlitPermutation[i>>2u]>>(8u*(i&3u)))&255u;}\n"
                   "float unlitSourceNoise(float x){precise float f=frac(x)*65536.0;uint i=(uint)f;"
                   "return float(unlitByte(i>>8u)|(unlitByte(i&255u)<<8u))/65535.0;}\n")
        rows = []
        for i, row in enumerate(animated):
            p = row.phase
            offset, span, duration = map(literal, p.viewport)
            rows.append(f"    if(lane==0u){{precise float progress=float(t)/{duration};"
                        f"precise float view={offset}+{span}*progress;precise float time=view*{literal(p.scale)};"
                        f"precise float2 shifted=time+{literal(p.offsets)};"
                        f"unlitPhase[{i}]=float2(unlitSourceNoise(shifted.x),unlitSourceNoise(shifted.y));}}")
        anchor = ("void CSMain(uint3 pixel:SV_DispatchThreadID, uint3 group:SV_GroupID, uint lane:SV_GroupIndex) {\n"
                  "    uint t=min(presentationTick,(uint)FILM_DURATION_TICKS);")
        source = change(source, anchor, anchor+"\n"+"\n".join(rows)+"\n    GroupMemoryBarrierWithGroupSync();")
    cases = []
    names = tuple(scene.objects)
    for ordinal, material in profile.ordinals.items():
        row = profile.materials[material]
        name = names[ordinal]
        if row.kind == "box_noise":
            phase_value = f"unlitPhase[{phases[row.owner]}]" if row.owner in phases else literal(row.phase.value)
            body = (f"float2 uv=unlitBoxUV(hit.localHit,{literal(row.half[name])},{literal(row.units)},"
                    f"{'true' if row.wrap else 'false'});\n"
                    f"        precise float2 mapped=float2(unlitDot({literal(row.transform[0])},float3(uv,1.0)),"
                    f"unlitDot({literal(row.transform[1])},float3(uv,1.0)))+{phase_value};\n"
                    f"        color={texture_expression(row.field, 'mapped', literal)};")
        else:
            center, width, tint, gain = row.horizon
            bottom, top = row.latitude
            body = ("float3 n=normalize(hit.localHit);float u=(n.x==0.0 && n.z==0.0)?0.0:frac(0.5+atan2(n.z,n.x)*0.15915494309189535);"
                    "float v=acos(clamp(n.y,-1.0,1.0))*0.3183098861837907;\n"
                    f"        float w=max(0.0,1.0-abs(v-{literal(center)})/{literal(width)});\n"
                    f"        color=saturate(lerp({literal(top)},{literal(bottom)},v)+"
                    f"({literal(gain)}*w*w)*{literal(tint)}+{texture_expression(row.field, 'float2(u,v)', literal)});")
        cases.append(f"    case {ordinal}u:{{{body}\n        return true;}}")
    helper += "\nbool unlitResponse(Hit hit,out float3 color){color=0;switch(hit.objectId){\n"+"\n".join(cases)+"\n    }return false;}\n"
    anchor = "float3 direct(FILM_OBJECT_PARAM Hit hit,float3 ray,uint t,uint stateBase) {"
    source = change(source, anchor, helper+"\n"+anchor+"\n    float3 unlit;if(unlitResponse(hit,unlit))return unlit;")
    source = MARKER+"\n"+source
    require("unlit UV generated shader bytes", len(source.encode("utf-8")), MAX_BLOB_BYTES,
            "reuse material bindings or split the film")
    return source
