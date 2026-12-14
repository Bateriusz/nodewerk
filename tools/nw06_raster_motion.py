"""Packed nonuniform position curves and a world-up look-at raster camera."""

from dataclasses import dataclass
from math import hypot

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

    @property
    def bounds(self):
        boxes = (tuple((v, v) for v in self.keys[0][1]),
                 tuple((v, v) for v in self.keys[-1][1]),
                 *(segment.bounds for segment in self.segments))
        return tuple((min(b[i][0] for b in boxes), max(b[i][1] for b in boxes)) for i in range(3))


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
        error = (1 + sum(map(abs, (c0, c1, c2, c3)))) * 2**-19
        bounds.append((min(hull) - error, max(hull) + error))
    return Segment(begin, end, tuple(zip(*coefficients, strict=True)), tuple(bounds))


def read_curve(raw, label):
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
    return PositionCurve(keys, segments)


@dataclass(frozen=True)
class LookAt:
    position: PositionCurve
    target: tuple
    clock: object
    windows: tuple


def _minimum_abs(low, high):
    return 0 if low <= 0 <= high else min(abs(low), abs(high))


def _radius(bounds, origin=(0, 0, 0)):
    return hypot(*(max(abs(lo - center), abs(hi - center))
                   for (lo, hi), center in zip(bounds, origin, strict=True)))


def camera_radius(camera):
    track = camera.get("look_at")
    return _radius(track.position.bounds) if track is not None else hypot(*camera["position"])


def view_radius(camera, point):
    track = camera["look_at"]
    return _radius(track.position.bounds, point) * (1 + 2**-16)


def read_camera(raw, duration, label):
    from nw06_raster import fail, f32, object_exact, vector

    object_exact(raw, ("clock", "windows", "position", "target", "projection_scale", "near", "far"), label)
    clock, windows = read_windows(raw["clock"], raw["windows"], duration, label)
    if any(row.local_begin != beginning for row, beginning in
           zip(windows, (0, *(row.local_end for row in windows[:-1])), strict=True)) or windows[-1].local_end != duration:
        fail(label, "camera clock must cover the visible interval without gaps")
    position = read_curve(raw["position"], label + ".position")
    target = vector(raw["target"], 3, -64, 64, label + ".target")
    for box in (position.bounds, *(segment.bounds for segment in position.segments)):
        if any(lo < -64 or hi > 64 for lo, hi in box):
            fail(label, "packed eye curve exceeds the finite position domain")
    boxes = tuple(segment.bounds for segment in position.segments) or (position.bounds,)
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


def curve_hlsl(curve, name):
    from nw06_raster_shaders import v

    cases = []
    for seg in curve.segments:
        c0, c1, c2, c3 = map(v, seg.coefficients)
        cases.append(f"""    if(phase<{seg.end}u){{
        precise float t=float(phase-{seg.begin}u)/{seg.end - seg.begin}.0;
        precise float3 value=((({c3}*t+{c2})*t+{c1})*t)+{c0};
        return value;
    }}""")
    first, last = curve.keys[0][0], curve.keys[-1][1]
    return f"""float3 {name}(uint phase){{
    if(phase<={first}u)return {v(curve.keys[0][1])};
""" + "\n".join(cases) + f"""
    return {v(last)};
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
