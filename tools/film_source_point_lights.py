"""Named source-local point transport and Material2.0 range response."""
from dataclasses import dataclass
from math import pi, sin

from film_wire_numeric import fp32


KEY = "source_point_lights"
MARKER = "#define NW_SOURCE_POINT_LIGHTS_V1 1"
PRIMARY_MARKER = "#define NW_SOURCE_POINT_RESPONSE_V1 1"
PREPARE_MARKER = "#define NW_SOURCE_POINT_PREPARE_V1 1"
TAU = fp32(2*pi)
DOMAIN = 512
PREPARE_WORK = 64
RESPONSE_WORK = 32


def _fail(reason):
    raise ValueError(f"{KEY}: {reason}")


def _number(value, low, high):
    if type(value) not in (int,float) or not low <= value <= high:
        _fail(f"expected a binary32 scalar in [{low}, {high}]")
    packed = fp32(value)
    if value and abs(packed) < 2**-126:
        _fail("nonzero scalar must survive binary32 storage and execution")
    return packed or 0.


def _vector(raw, length, low, high):
    if type(raw) is not list or len(raw) != length:
        _fail(f"expected exactly {length} numeric components")
    return tuple(_number(value,low,high) for value in raw)


@dataclass(frozen=True)
class Transport:
    rate: tuple
    outer: tuple
    gain: tuple | None

    def position(self, base, time):
        return tuple(fp32(fp32(fp32(x)+fp32(rate*time))+outer)
                     for x,rate,outer in zip(base,self.rate,self.outer,strict=True))

    def intensity(self, base, time):
        if self.gain is None:
            return base
        frequency,bias,multiplier,constant = self.gain
        angle = fp32(fp32(time*frequency)*TAU)
        value = fp32(fp32(fp32(fp32(sin(angle))+bias)*multiplier)+constant)
        return fp32(base*value)


@dataclass(frozen=True)
class PointProfile:
    viewport: tuple
    scene_scale: float
    ambient: tuple
    receivers: dict
    movement: dict

    def scene_time(self,tick):
        offset,span,duration = self.viewport
        viewport = fp32(offset+fp32(span*fp32(tick/duration)))
        return fp32(viewport*self.scene_scale)

    def endpoints(self, light):
        move = self.movement.get(light.id)
        if move is None:
            return ()
        return tuple(move.position(light.position,self.scene_time(tick)) for tick in (0,self.viewport[2]))


def response(base, specular, color, distance, radius, intensity):
    """Saturate the light pass per channel before any later light is added."""
    ratio = distance/radius
    weight = (1-min(1.,ratio*ratio))*intensity
    return min(1.,max(0.,(base+specular)*color*weight))


def admit(settings, scene, dispatch, feedback, emitter, graph_settings):
    if KEY not in settings:
        return None
    from film_point_shadow_casters import compile_options

    raw = settings[KEY]
    if (type(raw) is not dict or set(raw) != {"version","viewport","scene_scale","ambient","receivers","movement"}
            or type(raw["version"]) is not int or raw["version"] != 1):
        _fail("expected version 1 and its closed source-local members")
    if (dispatch.profile != "production-v1" or feedback is not None or emitter is not None
            or settings.get("effects") or settings["rendering"]["reflection_bounces"]
            or any(key in settings for key in ("analytic_surfaces","solid_surface","projected_surface",
                                               "screen_layers","media"))):
        _fail("requires stateless opaque Common without effects or reflections")
    compile_options(optimization=graph_settings.get("optimization","O2"),
                    target="cs_"+graph_settings.get("shader_model","6_0"),feature=KEY)
    phase = raw["viewport"]
    if type(phase) is not list or len(phase) != 3:
        _fail("viewport requires offset, span and child duration")
    offset,span = (_number(x,0,1) for x in phase[:2])
    duration = phase[2]
    if (type(duration) is not int or duration != scene.duration_ticks or not 1<=duration<=2**24
            or span <= 0 or offset+span > 1 or sum(phase[:2]) > 1):
        _fail("viewport must span an exact normalized child tick domain")
    profile_clock = offset,span,duration
    optics = scene.film_camera_optics
    if optics is not None and (optics.offset,optics.span,optics.duration) != profile_clock:
        _fail("viewport must match the source camera clock")
    fracture = scene.film_quad_fracture
    if fracture is not None and fracture.releases and any(
            (row[4],row[5],row[3]) != profile_clock for row in fracture.groups):
        _fail("viewport must match the ordered release clock")

    used = {obj.material for obj in scene.objects.values()}
    receivers = raw["receivers"]
    if type(receivers) is not dict or not 1<=len(receivers)<=32 or not receivers.keys() <= used:
        _fail("each of the 1–32 receiver materials must own an existing visible object")
    for lights in receivers.values():
        if (type(lights) is not list or not 1<=len(lights)<=8 or any(type(light) is not str for light in lights)
                or len(set(lights)) != len(lights) or not set(lights) <= scene.lights.keys()):
            _fail("receiver lights must be 1–8 unique existing point owners")
    movement = raw["movement"]
    selected = set().union(*map(set,receivers.values()))
    if type(movement) is not dict or not movement.keys() <= selected:
        _fail("motion needs an explicitly selected point owner")
    controls = {}
    for name,row in movement.items():
        if type(row) is not dict or set(row) != {"rate","outer","gain"}:
            _fail("motion needs rate, outer translation and a nullable gain row")
        gain = row["gain"]
        if gain is not None:
            frequency,bias,multiplier,constant = _vector(gain,4,0,64)
            if max(bias,multiplier,constant)>4 or (bias-1)*multiplier+constant<0:
                _fail("gain must remain nonnegative across the complete sine range")
            gain = frequency,bias,multiplier,constant
        controls[name] = Transport(_vector(row["rate"],3,-64,64),_vector(row["outer"],3,-128,128),gain)
    profile = PointProfile(profile_clock,_number(raw["scene_scale"],2**-4,2),_vector(raw["ambient"],3,0,1),
                           {name:frozenset(lights) for name,lights in receivers.items()},controls)
    for name in selected:
        light = scene.lights[name]
        if (light.type != "point" or not settings["rendering"]["epsilon"] < light.range <= 256
                or not 0<=light.intensity<=4 or min(light.color)<0 or max(light.color)>4
                or max(map(abs,light.position))>DOMAIN):
            _fail("selected point owner exceeds the finite light domain")
        if light.position_track is not None:
            _fail("selected point position must have one source owner")
        positions = profile.endpoints(light) or (light.position,)
        if any(max(map(abs,position))+light.range+2**-8>DOMAIN for position in positions):
            _fail("selected point swept sphere exceeds the finite scene domain")
    return profile


def specialize(source, scene, entry):
    profile = scene.film_source_point_lights
    if profile is None or entry not in ("CSMain","FilmPrepare"):
        return source
    from film_resources import require
    from nw13_film import _literal, _specialize_once
    from nwp_package import MAX_BLOB_BYTES

    lights = {name:slot for slot,name in enumerate(scene.lights)}
    if entry == "CSMain":
        rows = tuple((i,profile.receivers[name]) for i,name in enumerate(scene.materials) if name in profile.receivers)
        selectors = " || ".join(f"material=={i}u" for i,_ in rows)
        predicates = []
        for material,names in rows:
            chosen = " || ".join(f"i=={lights[name]}u" for name in sorted(names))
            predicates.append(f"(material=={material}u && ({chosen}))")
        pairs = " || ".join(predicates)
        source = _specialize_once(source,"    float3 color=0.025+m.base*0.04+m.emission;",f"""
    uint material=word(sceneObject(hit.objectId)+8u);
    float3 color=({selectors})?m.base*{_literal(profile.ambient)}+m.emission:0.025+m.base*0.04+m.emission;""".lstrip("\n"))
        anchor = "        color+=(m.base*cosine+shine*m.response.z*(0.25+m.response.y))*light.color*attenuation;"
        source = _specialize_once(source,anchor,f"""        if({pairs}) {{
            float ratio=d/light.range;
            float rangeWeight=(1-saturate(ratio*ratio))*light.intensity;
            color+=saturate((m.base*cosine+shine*m.response.z*(0.25+m.response.y))*light.color*rangeWeight);
        }} else {{
{anchor}
        }}""")
        marker = PRIMARY_MARKER
    else:
        offset,span,duration = map(_literal,profile.viewport)
        rows = [f"precise float viewport={offset}+{span}*(float(t)/{duration});",
                f"precise float sourceTime=viewport*{_literal(profile.scene_scale)};"]
        for name,slot in lights.items():
            move = profile.movement.get(name)
            if move is None:
                continue
            rows.extend((f"if(i=={slot}u){{",f"precise float3 delta=sourceTime*{_literal(move.rate)};",
                         f"precise float3 at=(l.position+delta)+{_literal(move.outer)};","l.position=at;"))
            if move.gain is not None:
                frequency,bias,multiplier,constant = map(_literal,move.gain)
                # The original VM rounds radians before calling its sine. A
                # split-period reduction then keeps DXIL Sin in its accuracy
                # domain without erasing that original binary32 phase error.
                rows.extend((f"precise float turns=sourceTime*{frequency};",
                             f"precise float angle=turns*{_literal(TAU)};",
                             "precise float periods=round(angle*0.15915494309189535);",
                             "precise float reduced=(angle-periods*6.28125)-periods*0.001935307179586477;",
                             f"precise float sourceGain=(sin(reduced)+{bias})*{multiplier}+{constant};",
                             "l.intensity*=sourceGain;"))
            rows.append("}")
        if profile.movement:
            anchor = "        Light l=lightAt(i,t);"
            source = _specialize_once(source,anchor,anchor+"\n        "+"\n        ".join(rows))
        marker = PREPARE_MARKER
    source = MARKER+"\n"+marker+"\n"+source
    require("source point light generated bytes",len(source.encode("utf-8")),MAX_BLOB_BYTES,
            "reuse named point owners or split the film")
    return source
