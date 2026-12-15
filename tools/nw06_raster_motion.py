"""Packed nonuniform curves and independently owned raster camera tracks."""

from dataclasses import dataclass
from math import hypot, pi

from nw06_raster_affine import phase_hlsl
from nw06_raster_projection import Q, read_windows


@dataclass(frozen=True)
class Segment:
    begin: int
    end: int
    coefficients: tuple
    bounds: tuple


@dataclass(frozen=True)
class PositionCurve:
    keys: tuple
    segments: tuple[Segment, ...]
    fraction_bits: int | None = None
    base: tuple = (0., 0., 0.)

    def offset_bounds(self, box):
        delta = 0 if self.fraction_bits is None else 0.5 * 2**-self.fraction_bits
        return tuple((lo + base - delta, hi + base + delta)
                     for (lo, hi), base in zip(box, self.base, strict=True))

    @property
    def bounds(self):
        boxes = (tuple((v, v) for v in self.keys[0][1]),
                 tuple((v, v) for v in self.keys[-1][1]),
                 *(segment.bounds for segment in self.segments))
        return self.offset_bounds(tuple((min(b[i][0] for b in boxes), max(b[i][1] for b in boxes))
                                        for i in range(3)))

    def subsegment_bounds(self):
        """Outward hulls of the emitted cubics on 1/64-width intervals."""
        for _, endpoint in (self.keys[0], self.keys[-1]):
            yield self.offset_bounds(tuple((v, v) for v in endpoint))
        for segment in self.segments:
            for step in range(64):
                t = (step + .5) / 64
                bounds = []
                for a, b, c, d in zip(*segment.coefficients, strict=True):
                    mid = ((d*t + c)*t + b)*t + a
                    radius = abs(b + (2*c + 3*d*t)*t)/128 + abs(c + 3*d*t)/128**2 + abs(d)/128**3
                    radius += _rounding_bound((a, b, c, d))
                    bounds.append((mid-radius, mid+radius))
                yield self.offset_bounds(bounds)


def _rounding_bound(coefficients):
    return (1 + sum(map(abs, coefficients))) * 2**-19


def _curve_segment(keys, index, label):
    from nw06_raster import f32

    begin, left = keys[index]
    end, right = keys[index + 1]
    span = end - begin
    before = keys[index - 1] if index else None
    after = keys[index + 2] if index + 2 < len(keys) else None
    coefficients, bounds = [], []
    for axis, (a, b) in enumerate(zip(left, right, strict=True)):
        delta = b - a
        outgoing = delta if before is None else span * (b - before[1][axis]) / (end - before[0])
        incoming = delta if after is None else span * (after[1][axis] - a) / (after[0] - begin)
        c0, c1, c2, c3 = (f32(v, -1024, 1024, label) for v in
                           (a, outgoing, 3 * delta - 2 * outgoing - incoming, outgoing + incoming - 2 * delta))
        coefficients.append((c0, c1, c2, c3))
        hull = (c0, c0 + c1 / 3, c0 + (2 * c1 + c2) / 3, c0 + c1 + c2 + c3)
        # A Q16 phase is exactly representable. One division and the six
        # precise Horner operations round before use. Bound all intermediate
        # magnitudes by the coefficient L1 norm and allow for FTZ and host
        # hull calculation with an outward binary32 margin.
        error = _rounding_bound((c0, c1, c2, c3))
        bounds.append((min(hull) - error, max(hull) + error))
    return Segment(begin, end, tuple(zip(*coefficients, strict=True)), tuple(bounds))


def read_curve(raw, label, *, fraction_bits=None, base=None):
    from nw06_raster import fail, integer, vector

    if type(raw) is not list or not 1 <= len(raw) <= 8:
        fail(label, "expected one to eight position keys")
    keys = []
    for row in raw:
        if type(row) is not list or len(row) != 2:
            fail(label, "expected a Q16 phase and three position components")
        key = integer(row[0], 0, Q, label)
        if keys and key <= keys[-1][0]:
            fail(label, "position key phases must strictly increase")
        keys.append((key, vector(row[1], 3, -64, 64, label)))
    keys = tuple(keys)
    segments = tuple(_curve_segment(keys, i, label) for i in range(len(keys) - 1))
    fraction_bits = None if fraction_bits is None else integer(fraction_bits, 0, 18, label + ".fraction_bits")
    base = (0., 0., 0.) if base is None else vector(base, 3, -64, 64, label + ".position_base")
    if fraction_bits is not None and any(not (component * 2**fraction_bits).is_integer() for component in base):
        fail(label, "quantized curve base must lie on its fixed-point grid")
    return PositionCurve(keys, segments, fraction_bits, base)


@dataclass(frozen=True)
class LookAt:
    position: PositionCurve
    target: tuple
    clock: object
    windows: tuple


@dataclass(frozen=True)
class EulerView:
    position: PositionCurve
    angles: PositionCurve
    clock: object
    windows: tuple

    @property
    def eye_radius(self):
        return _radius(self.position.bounds) / 4


def _minimum_abs(low, high):
    return 0 if low <= 0 <= high else min(abs(low), abs(high))


def _radius(bounds, origin=(0, 0, 0)):
    return hypot(*(max(abs(lo - center), abs(hi - center))
                   for (lo, hi), center in zip(bounds, origin, strict=True)))


def camera_radius(camera):
    track = camera.get("look_at")
    if "source_euler" in camera:
        return camera["source_euler"].eye_radius
    return _radius(track.position.bounds) if track is not None else hypot(*camera["position"])


def view_radius(camera, point):
    track = camera["look_at"]
    return _radius(track.position.bounds, point) * (1 + 2**-16)


def read_camera(raw, duration, label):
    from nw06_raster import fail, f32, integer, object_exact, vector

    object_exact(raw, ("clock", "windows", "position", "target", "projection_scale", "near", "far"), label,
                 ("fraction_bits", "position_base"))
    clock, windows = read_windows(raw["clock"], raw["windows"], duration, label)
    if any(row.local_begin != beginning for row, beginning in
           zip(windows, (0, *(row.local_end for row in windows[:-1])), strict=True)) or windows[-1].local_end != duration:
        fail(label, "camera clock must cover the visible interval without gaps")
    fraction_bits = integer(raw["fraction_bits"], 0, 18, label + ".fraction_bits") if "fraction_bits" in raw else None
    base = list(vector(raw["position_base"], 3, -64, 64, label + ".position_base")) if "position_base" in raw else None
    position = read_curve(raw["position"], label + ".position", fraction_bits=fraction_bits, base=base)
    target = vector(raw["target"], 3, -64, 64, label + ".target")
    boxes = tuple(position.offset_bounds(segment.bounds) for segment in position.segments) or (position.bounds,)
    for box in (position.bounds, *boxes):
        if any(lo < -64 or hi > 64 for lo, hi in box):
            fail(label, "packed eye curve exceeds the finite position domain")
    for box in boxes:
        horizontal = hypot(*(_minimum_abs(box[i][0] - target[i], box[i][1] - target[i]) for i in (0, 2)))
        # World up and the view direction must remain independent after
        # normalization, well inside the finite-unit shader denominator.
        if horizontal < max(2**-8, _radius(box, target) / 4096):
            fail(label, "packed view direction can approach the world-up axis or the target")
    near = f32(raw["near"], .03125, 1, label + ".near")
    far = f32(raw["far"], 2, 1024, label + ".far")
    if far < 2 * near:
        fail(label, "far must be at least twice near")
    return dict(look_at=LookAt(position, target, clock, windows),
                projection_scale=vector(raw["projection_scale"], 2, .25, 8, label + ".projection_scale"),
                near=near, far=far)


def read_source_curve(keys, base, label):
    from nw06_raster import fail, vector

    vector(base, 3, -64, 64, label + ".base")
    curve = read_curve(keys, label, base=base, fraction_bits=16)
    if any(not (component * Q).is_integer() for _, point in curve.keys for component in point):
        fail(label, "source curve keys must lie on the signed Q16 grid")
    return curve


def read_euler_camera(raw, duration, label):
    from nw06_raster import fail, f32, object_exact, vector

    object_exact(raw, ("clock", "windows", "position", "position_base", "euler_radians", "euler_base",
                       "projection_scale", "near", "far"), label)
    clock, windows = read_windows(raw["clock"], raw["windows"], duration, label)
    if any(row.local_begin != beginning for row, beginning in
           zip(windows, (0, *(row.local_end for row in windows[:-1])), strict=True)) or windows[-1].local_end != duration:
        fail(label, "camera clock must cover the visible interval without gaps")
    position = read_source_curve(raw["position"], raw["position_base"], label + ".position")
    angles = read_source_curve(raw["euler_radians"], raw["euler_base"], label + ".euler_radians")
    if any(max(abs(lo), abs(hi)) > 64 for lo, hi in position.bounds):
        fail(label, "source eye curve exceeds the finite position domain")
    if any(max(abs(lo), abs(hi)) > 16*pi for lo, hi in angles.bounds):
        fail(label, "source Euler curve exceeds the finite angular domain")
    near = f32(raw["near"], .03125, 1, label + ".near")
    far = f32(raw["far"], 2, 1024, label + ".far")
    if far < 2 * near:
        fail(label, "far must be at least twice near")
    return dict(source_euler=EulerView(position, angles, clock, windows),
                projection_scale=vector(raw["projection_scale"], 2, .25, 8, label + ".projection_scale"),
                near=near, far=far)


EULER_MATRIX = """float3x3 EulerRasterMatrix(float3 a){
    precise float3 s=sin(a), c=cos(a);
    return float3x3(c.y*c.z,c.y*s.z,-s.y,
        -c.x*s.z+s.x*s.y*c.z,c.x*c.z+s.x*s.y*s.z,s.x*c.y,
        s.x*s.z+c.x*s.y*c.z,-s.x*c.z+c.x*s.y*s.z,c.x*c.y);
}
"""


def euler_camera_hlsl(camera, duration):
    track = camera["source_euler"]
    functions = phase_hlsl(track.clock, track.windows, "ViewPhaseQ16")
    functions += curve_hlsl(track.position, "ViewPosition") + curve_hlsl(track.angles, "ViewAngles")
    basis = f"""uint viewPhase=ViewPhaseQ16(min(Tick,{duration - 1}u));
    precise float3 eyePosition=ViewPosition(viewPhase)*float3(-.25,.25,.25);
    precise float3x3 viewBasis=EulerRasterMatrix(ViewAngles(viewPhase));
    precise float3x3 viewRotation=transpose(float3x3(viewBasis[0]*float3(-1,1,1),
        viewBasis[1]*float3(-1,1,1),viewBasis[2]*float3(-1,1,1)));"""
    return functions, basis


def curve_hlsl(curve, name):
    if getattr(curve, "tension_q16", 0) or getattr(curve, "continuity_q16", 0):
        from nw06_source_tcb import curve_hlsl as source_hlsl
        return source_hlsl(curve, name)
    from nw06_raster_shaders import f, v

    def result(value):
        if curve.fraction_bits is not None:
            factor = 2**curve.fraction_bits
            value = f"(round({value}*{f(factor)})*{f(1/factor)})"
        return value if not any(curve.base) else f"({value}+{v(curve.base)})"

    cases = []
    for seg in curve.segments:
        c0, c1, c2, c3 = map(v, seg.coefficients)
        cases.append(f"""    if(phase<{seg.end}u){{
        precise float t=float(phase-{seg.begin}u)/{seg.end - seg.begin}.0;
        precise float3 value=((({c3}*t+{c2})*t+{c1})*t)+{c0};
        return {result('value')};
    }}""")
    first, last = curve.keys[0][0], curve.keys[-1][1]
    return f"""float3 {name}(uint phase){{
    if(phase<={first}u)return {result(v(curve.keys[0][1]))};
""" + "\n".join(cases) + f"""
    return {result(v(last))};
}}
"""


def camera_hlsl(camera, duration):
    from nw06_raster_shaders import v

    track = camera["look_at"]
    functions = phase_hlsl(track.clock, track.windows, "ViewPhaseQ16") + curve_hlsl(track.position, "ViewPosition")
    basis = f"""precise float3 eyePosition=ViewPosition(ViewPhaseQ16(min(Tick,{duration - 1}u)));
    precise float3 forward=FiniteUnit({v(track.target)}-eyePosition);
    precise float3 right=FiniteUnit(cross(float3(0,1,0),forward));
    precise float3 up=FiniteUnit(cross(forward,right));
    precise float3x3 viewRotation=transpose(float3x3(right,up,forward));"""
    return functions, basis
