"""Finite source-local camera optics on the ordinary prepared Common camera."""
from dataclasses import dataclass, replace
import math
import struct

from film_wire_numeric import fp32
from film_camera_layered import Layer, LayeredOptics, ZoomLayer, ZoomOptics, segments


KEY = "camera_optics"
MARKER = "#define NW_CAMERA_OPTICS_V1 1"
ZOOM_MARKER = "#define NW_CAMERA_OPTICS_V3 1"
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

    @property
    def prepare_work(self):
        return PREPARE_WORK

    def rectangle(self, width, height):
        return content_rectangle(self.aspect,width,height)


def content_rectangle(aspect,width,height):
    a,b = aspect
    w,h = min(width,height*a//b),min(height,width*b//a)
    if min(w,h)<1:
        _fail("content aperture does not fit the selected output")
    return (width-w)//2,(height-h)//2,w,h


def _fail(reason):
    raise ValueError(f"{KEY}: {reason}")


def check_authored_phase(source, settings):
    """Keep offsets and spans exact even before the JSON float conversion."""
    raw = settings.get(KEY)
    if type(raw) is dict and raw.get("version") == 3:
        import json
        from decimal import Decimal, InvalidOperation

        try:
            phase = json.loads(source, parse_float=Decimal)[KEY].get("phase")
        except InvalidOperation:
            _fail("invalid zoom numeric input")
        if type(phase) is not list or phase[:2] != [0, 1]:
            _fail("zoom requires the full phase [0,1,duration]")


def _number(value, low, high):
    if type(value) not in (int, float) or not low <= value <= high:
        _fail(f"expected finite numeric input within [{low}, {high}]")
    return fp32(value)


def _triple(value, low, high):
    if type(value) is not list or len(value) != 3:
        _fail("expected three camera-local axes")
    return tuple(_number(x,low,high) for x in value)


def _layered(raw, aspect, offset, span, duration, shot, reach):
    zoom = raw["version"] == 3
    rows=raw["keys"]
    if type(rows) is not list or not 2<=len(rows)<=8:
        _fail("layered optics requires two to eight bounded Hermite keys")
    keys=[]
    for row in rows:
        if zoom and (type(row) is not list or len(row)!=4):
            _fail("zoom keys require phase, chart eye, Euler turns and zoom")
        if not zoom and (type(row) is not list or len(row)!=3):
            _fail("each Hermite key requires phase, chart eye and Euler turns")
        key=(_number(row[0],0,1),*_triple(row[1],-128,128),*_triple(row[2],-4,4))
        if zoom:
            key += (_number(row[3], 1, 8),)
        if keys and key[0]-keys[-1][0]<2**-12:
            _fail("Hermite phases must be increasing with a finite minimum span")
        keys.append(key)
    if keys[0][0]!=0. or keys[-1][0]!=1.:
        _fail("Hermite keys must span the complete normalized phase")
    layers=raw["layers"]
    if type(layers) is not list or len(layers)!=2:
        _fail("zoom requires two ordered layers" if zoom else "layered optics requires one sine then one Perlin layer")
    chosen=[]
    choices = ((35,32),(1,3)) if zoom else ((1,2),(33,34))
    layer = ZoomLayer if zoom else Layer
    for row,modes in zip(layers,choices,strict=True):
        if (type(row) is not dict or set(row)!={"mode","amplitude","frequency"}
                or type(row["mode"]) is not int or row["mode"] not in modes):
            _fail("layered optics requires the closed ordered layer modes and fields")
        chosen.append(layer(row["mode"],_triple(row["amplitude"],-.25,.25),
                            _triple(row["frequency"],0,323 if zoom else 160)))
    if zoom:
        from film_camera_envelope import certify as certify_zoom

        if tuple(item.mode for item in chosen) not in ((35, 1), (32, 3)):
            _fail("zoom requires ordered modes (35, 1) or (32, 3)")
        if fp32(shot.fov_degrees) != fp32(math.degrees(2*math.atan(1/fp32(shot.aspect)))):
            _fail("zoom requires a unit horizontal half-angle tangent")
        pieces = segments(tuple(keys))
        certificate = certify_zoom(keys, pieces, chosen, shot, reach)
        return ZoomOptics(aspect, offset, span, duration, pieces, tuple(chosen), certificate)
    optics=LayeredOptics(aspect,offset,span,duration,segments(tuple(keys)),tuple(chosen))
    for segment in optics.segments:
        for (lo,hi),bound in zip(segment.bounds(),(128.,128.,128.,4.,4.,4.),strict=True):
            if max(abs(lo),abs(hi))>bound:
                _fail("continuous Hermite eye or Euler bound exceeds the position/turn domain")
    tangent=math.tan(math.radians(fp32(shot.fov_degrees))*.5)
    corner=math.hypot(1.,tangent,tangent*shot.aspect)
    if not fp32(shot.far)*corner*(1+2**-16)<fp32(reach):
        _fail("layered source camera far corners exceed the finite primary reach")
    return optics



def admit(settings, scene, dispatch, feedback, emitter, graph_settings):
    if KEY not in settings:
        return None
    from film_point_shadow_casters import compile_options

    raw = settings[KEY]
    base={"version","mode","content_aspect","phase"}
    variants={1:("reverse_sine_squared",base|{"amplitude","frequency"}),
              2:("layered_source",base|{"keys","layers"}),
              3:("layered_zoom",base|{"keys","layers"})}
    version=raw.get("version") if type(raw) is dict else None
    if (type(version) is not int or version not in variants
            or set(raw)!=variants[version][1] or raw["mode"]!=variants[version][0]):
        _fail("expected a supported version and the corresponding closed optic controls")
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
    if version == 3:
        if any(key in settings for key in ("ordered_ribbons", "ordered_planar_layers")):
            _fail("zoom cannot be combined with fixed-FOV ordered layers")
        # Compare original inputs before narrowing a nearly unit span.
        if any(type(n) not in (int, float) for n in phase[:2]) or phase[:2] != [0, 1]:
            _fail("zoom requires the full phase [0,1,duration]")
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
    reach=settings["rendering"]["max_distance"]
    _camera_domain(shot,reach,aspect[0]/aspect[1])
    if version in (2,3):
        optics=_layered(raw,tuple(aspect),offset,span,duration,shot,reach)
    else:
        optics=Optics(tuple(aspect),offset,span,duration,_triple(raw["amplitude"],-.125,.125),
                      _triple(raw["frequency"],0,160))
    optics.rectangle(*dispatch.extent)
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
    controls=scene.film_camera_optics
    eye=controls.eye_bounds if isinstance(controls,LayeredOptics) else tuple((fp32(v),fp32(v)) for v in scene.shots[0].position)
    for (low,high), name in zip(swept,scene.objects,strict=True):
        distance=math.hypot(*(max(abs(a-y),abs(b-x)) for a,b,(x,y) in zip(low,high,eye,strict=True)))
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
    if isinstance(controls,LayeredOptics):
        return controls.camera(camera,tick)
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


def require_zoom_role(source, entry):
    """Verify one member of the private prepared-tangent pair."""
    expected = {"CSMain": PRIMARY_MARKER, "FilmPrepare": PREPARE_MARKER}.get(entry)
    if (expected is None or source.count(ZOOM_MARKER) != 1 or MARKER in source
            or source.count(expected) != 1
            or source.count(PRIMARY_MARKER)+source.count(PREPARE_MARKER) != 1):
        _fail("invalid zoom shader role markers")
    if entry == "CSMain":
        if source.count("cam.lens.x") != 1 or "*cam.lens.x*float2(cam.lens.y,-1)" not in source:
            _fail("expected a single prepared zoom tangent consumer")
    elif (source.count("camera.lens.x=tangent;") != 1 or
          source.count("Camera c=applyCameraOptics(cameraAt(t),t);") != 1 or
          source.count("preparedScene.Store4(base+36,asuint(c.lens));") != 1):
        _fail("expected a single prepared zoom tangent writer")


def specialize(source, optics, entry, extent, shaders):
    if optics is None:
        return source
    from film_resources import require
    from nw13_film import _literal, _specialize_once
    from nwp_package import MAX_BLOB_BYTES

    zoom = isinstance(optics, ZoomOptics)
    marker = ZOOM_MARKER if zoom else MARKER
    if entry == "FilmPrepare":
        declarations = (marker + "\n" + PREPARE_MARKER + f"\n#define NW_OPTICS_PHASE float3({_literal(optics.offset)},"
                        f"{_literal(optics.span)},{_literal(optics.duration)})\n")
        if isinstance(optics,LayeredOptics):
            from film_camera_layered import shader_data

            layered = (shaders/"film_camera_layered.hlsl").read_text(encoding="utf-8")
            if zoom:
                # Share the Euler and Perlin routines without adding any
                # declarations to older translation units.
                prefix, _ = layered.split("float3 layeredOpticsAngles(uint layer,float phase){")
                layered = prefix + (shaders/"film_camera_zoom.hlsl").read_text(encoding="utf-8")
            helper = (shaders/"film_quad_source_motion.hlsl").read_text(encoding="utf-8")+"\n"+layered
            declarations += shader_data(optics,_literal)
        else:
            helper = (shaders/"film_camera_optics.hlsl").read_text(encoding="utf-8")
            declarations += (f"#define NW_OPTICS_AMPLITUDE {_literal(optics.amplitude)}\n"
                             f"#define NW_OPTICS_FREQUENCY {_literal(optics.frequency)}\n")
        anchor = "[numthreads(GROUP_X,GROUP_Y,1)]\nvoid FilmPrepare"
        source = _specialize_once(source,anchor,declarations+helper+"\n"+anchor)
        source = _specialize_once(source,"Camera c=cameraAt(t);","Camera c=applyCameraOptics(cameraAt(t),t);")
    elif entry == "CSMain":
        x,y,w,h = optics.rectangle(*extent)
        uv = "    float2 uv=(float2(pixel)+jitter)/float2(FRAME_WIDTH,FRAME_HEIGHT);"
        if zoom:
            source = _specialize_once(source,"tan(radians(cam.lens.x)*0.5)","cam.lens.x")
        source = marker + "\n" + PRIMARY_MARKER + "\n" + _specialize_once(source,uv,
            f"    int2 localPixel=pixel-int2({x},{y});\n"
            f"    if(any(localPixel<0)||any(localPixel>=int2({w},{h}))){{depth=1e20;return 0;}}\n"
            f"    float2 uv=(float2(localPixel)+jitter)/float2({w},{h});")
    elif entry != "FilmRefit":
        _fail("unsupported prepared Common shader entry")
    if zoom and entry != "FilmRefit":
        require_zoom_role(source, entry)
    require("camera optics generated shader source bytes", len(source.encode("utf-8")),
            MAX_BLOB_BYTES, "reuse static optic controls or split the film")
    return source
