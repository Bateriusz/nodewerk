"""Finite source-local camera optics on the ordinary prepared Common camera."""
from dataclasses import dataclass, replace
import math
import struct

from film_wire_numeric import fp32


KEY = "camera_optics"
MARKER = "#define NW_CAMERA_OPTICS_V1 1"
PRIMARY_MARKER = "#define NW_CAMERA_APERTURE_V1 1"
PREPARE_MARKER = "#define NW_CAMERA_OPTICS_PREPARE_V1 1"
PREPARE_WORK = 192
APERTURE_WORK = 16
MAX_REACH = 256


@dataclass(frozen=True)
class Optics:
    aspect: tuple[int, int]
    offset: float
    span: float
    duration: int
    amplitude: tuple[float, float, float]
    frequency: tuple[float, float, float]

    def rectangle(self, width, height):
        a,b = self.aspect
        w,h = min(width, height*a//b), min(height, width*b//a)
        if w < 1 or h < 1:
            _fail("content aperture does not fit the selected output")
        return (width-w)//2, (height-h)//2, w, h


def _fail(reason):
    raise ValueError(f"{KEY}: {reason}")


def _number(value, low, high):
    if type(value) not in (int, float) or not low <= value <= high:
        _fail(f"expected finite numeric input within [{low}, {high}]")
    return fp32(value)


def _triple(value, low, high):
    if type(value) is not list or len(value) != 3:
        _fail("expected three camera-local axes")
    return tuple(_number(x,low,high) for x in value)


def admit(settings, scene, dispatch, feedback, emitter, graph_settings):
    if KEY not in settings:
        return None
    from film_point_shadow_casters import compile_options

    raw = settings[KEY]
    if (type(raw) is not dict or set(raw) != {"version", "mode", "content_aspect", "phase", "amplitude", "frequency"}
            or type(raw["version"]) is not int or raw["version"] != 1 or raw["mode"] != "reverse_sine_squared"):
        _fail("expected version 1 reverse_sine_squared optics and its closed controls")
    if (dispatch.profile != "production-v1" or feedback is not None or emitter is not None or
            settings.get("effects") or settings["rendering"]["reflection_bounces"] or
            any(key in settings for key in ("analytic_surfaces", "solid_surface", "projected_surface",
                                            "screen_layers", "media"))):
        _fail("requires stateless opaque Common without effects or reflections")
    compile_options(optimization=graph_settings.get("optimization", "O2"),
                    target="cs_" + graph_settings.get("shader_model", "6_0"), feature=KEY)
    aspect = raw["content_aspect"]
    if (type(aspect) is not list or len(aspect) != 2 or
            any(type(axis) is not int or not 1 <= axis <= 65535 for axis in aspect) or math.gcd(*aspect) != 1):
        _fail("content_aspect must be a reduced positive integer pair")
    phase = raw["phase"]
    if type(phase) is not list or len(phase) != 3:
        _fail("phase needs normalized offset, span and the owning shot duration")
    offset,span = (_number(x,0,1) for x in phase[:2])
    duration = phase[2]
    if (type(duration) is not int or not 1 <= duration <= 2**24 or duration != scene.duration_ticks or
            span <= 0 or sum(phase[:2]) > 1 or offset + span > 1):
        _fail("phase needs positive normalized progress and must match the shot's exact binary32 tick domain")
    if len(scene.shots) != 1:
        _fail("one fixed base shot must own the complete interval")
    shot = scene.shots[0]
    if (shot.start_tick != 0 or shot.end_tick != duration or shot.position_track is not None or
            shot.target_track is not None or shot.transition != "cut" or shot.transition_ticks):
        _fail("base shot must be fixed, unblended and agree with the phase interval")
    optics = Optics(tuple(aspect),offset,span,duration,_triple(raw["amplitude"],-.125,.125),
                    _triple(raw["frequency"],0,160))
    optics.rectangle(*dispatch.extent)
    _camera_domain(shot,settings["rendering"]["max_distance"],aspect[0]/aspect[1])
    return optics


def _camera_domain(shot, reach, content_aspect):
    # The shake rotates both basis rows by one orthogonal matrix. It cannot
    # collapse their angle. Ensure the packed base basis and the reconstructed
    # eye+forward subtraction have enough range for that invariant in FP32.
    from nw13_scene import _cross

    try:
        eye,target,up = (tuple(map(fp32,v)) for v in (shot.position,shot.target,shot.up))
        forward = tuple(fp32(b-a) for a,b in zip(eye,target,strict=True))
        fov,aspect,near,far,reach = map(fp32,(shot.fov_degrees,shot.aspect,shot.near,shot.far,reach))
    except (OverflowError,struct.error):
        _fail("base camera controls exceed the finite binary32 domain")
    if aspect != fp32(content_aspect):
        _fail("base shot aspect differs from the content aspect")
    length = math.hypot(*forward)
    packed_up = math.hypot(*up)
    quantization = max(1.0, *map(abs,eye), *map(abs,target)) * 2**-20
    if (not math.isfinite(length) or not math.isfinite(packed_up) or length <= 1024*quantization or
            packed_up < 2**-10 or math.hypot(*_cross(forward,up)) <= .5*length*packed_up):
        _fail("base basis cannot retain its transversality in binary32")
    if not 0 < near < far <= reach <= MAX_REACH:
        _fail("near and far must fit the certified finite primary segment")
    tangent = math.tan(math.radians(fov)*.5)
    corner_length = math.hypot(1.,tangent,tangent*aspect)
    if not 0 < corner_length < 2**16 or near*corner_length*(1+2**-16) >= reach:
        _fail("aperture corner rays cannot retain finite positive primary intervals")


def certify(scene, swept, reach):
    eye = tuple(map(fp32,scene.shots[0].position))
    for (low,high), name in zip(swept,scene.objects,strict=True):
        distance = math.hypot(*(max(abs(a-x),abs(b-x)) for a,b,x in zip(low,high,eye,strict=True)))
        if not distance*(1+2**-16) < fp32(reach):
            _fail(f"{name}: candidate cannot fit the off-axis primary reach for the entire shot")


def euler(controls, tick):
    phase = fp32(controls.offset + fp32(controls.span * fp32(fp32(tick)/fp32(controls.duration))))
    if not 0 < phase < 1:
        return (0.,0.,0.)
    reverse = fp32(1-phase)
    angles = []
    for a,f in zip(controls.amplitude,controls.frequency,strict=True):
        oscillator = fp32(math.sin(fp32(fp32(reverse*f)*fp32(math.tau))))
        gain = fp32(a*phase)
        angles.append(fp32(oscillator*fp32(gain*gain)))
    return tuple(angles)


def camera_at(controls, camera, tick):
    if controls is None:
        return camera
    from nw13_scene import _cross, _dot, _normalize, _sub

    rx,ry,rz = euler(controls,tick)
    if (rx,ry,rz) == (0,0,0):
        return camera
    sx,sy,sz = map(math.sin,(rx,ry,rz))
    cx,cy,cz = map(math.cos,(rx,ry,rz))
    right = _normalize(_cross(camera.forward,camera.up))
    up = _normalize(_cross(right,camera.forward))
    basis = tuple(zip(right,up,camera.forward,strict=True))
    local_up = (-cx*sz+sx*sy*cz,cx*cz+sx*sy*sz,sx*cy)
    local_forward = (sx*sz+cx*sy*cz,-sx*cz+cx*sy*sz,cx*cy)
    up = tuple(_dot(row,local_up) for row in basis)
    forward = _normalize(tuple(_dot(row,local_forward) for row in basis))
    baseline = math.hypot(*_sub(camera.target,camera.position))
    target = tuple(a+baseline*b for a,b in zip(camera.position,forward,strict=True))
    return replace(camera,target=target,up=up,forward=forward)


def specialize(source, optics, entry, extent, shaders):
    if optics is None:
        return source
    from film_resources import require
    from nw13_film import _literal, _specialize_once
    from nwp_package import MAX_BLOB_BYTES

    if entry == "FilmPrepare":
        helper = (shaders/"film_camera_optics.hlsl").read_text(encoding="utf-8")
        declarations = (MARKER + "\n" + PREPARE_MARKER + f"\n#define NW_OPTICS_PHASE float3({_literal(optics.offset)},"
                        f"{_literal(optics.span)},{_literal(optics.duration)})\n"
                        f"#define NW_OPTICS_AMPLITUDE {_literal(optics.amplitude)}\n"
                        f"#define NW_OPTICS_FREQUENCY {_literal(optics.frequency)}\n")
        anchor = "[numthreads(GROUP_X,GROUP_Y,1)]\nvoid FilmPrepare"
        source = _specialize_once(source,anchor,declarations+helper+"\n"+anchor)
        source = _specialize_once(source,"Camera c=cameraAt(t);","Camera c=applyCameraOptics(cameraAt(t),t);")
    elif entry == "CSMain":
        x,y,w,h = optics.rectangle(*extent)
        uv = "    float2 uv=(float2(pixel)+jitter)/float2(FRAME_WIDTH,FRAME_HEIGHT);"
        source = MARKER + "\n" + PRIMARY_MARKER + "\n" + _specialize_once(source,uv,
            f"    int2 localPixel=pixel-int2({x},{y});\n"
            f"    if(any(localPixel<0)||any(localPixel>=int2({w},{h}))){{depth=1e20;return 0;}}\n"
            f"    float2 uv=(float2(localPixel)+jitter)/float2({w},{h});")
    elif entry != "FilmRefit":
        _fail("unsupported prepared Common shader entry")
    require("camera optics generated shader source bytes", len(source.encode("utf-8")),
            MAX_BLOB_BYTES, "reuse static optic controls or split the film")
    return source
