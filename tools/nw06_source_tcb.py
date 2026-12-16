"""Closed signed-Q16 source TCB curves with explicit binary32 boundaries.

The GenThree source equation attribution in nw06_raster_mesh.py applies.
Only authored keys and rounded cubic coefficients are emitted, never sampled
timeline tables. Existing zero-T/C specialization retains its emitter bytes.
"""

from dataclasses import dataclass
from fractions import Fraction
from math import pi
import re

from nw06_exact_float import normal_value, round_ratio
from nw06_raster_motion import PositionCurve, Segment, _curve_segment, _rounding_bound

Q = 65536


def require(condition, label, reason):
    if not condition:
        raise ValueError(f"source TCB {label}: {reason}")


def integer(value, low, high, label):
    require(type(value) is int and low <= value <= high, label, "integer outside its declared range")
    return value


def _bounded(value):
    require(max(value.numerator.bit_length(), value.denominator.bit_length()) <= 384,
            "coefficient", "rational exceeds the 384-bit preparation domain")
    return value


@dataclass(frozen=True)
class SourceCurve(PositionCurve):
    tension_q16: int = 0
    continuity_q16: int = 0


def _segment(keys, index, tension, continuity, label):
    begin, left = keys[index]
    end, right = keys[index + 1]
    before = keys[index - 1] if index else (2 * begin - end, right)
    after = keys[index + 2] if index + 2 < len(keys) else (2 * end - begin, left)
    a1 = _bounded((1 - tension) * (1 - continuity) / 2)
    b1 = _bounded((1 - tension) * (1 + continuity) / 2)
    a2, b2 = b1, a1
    if index == 0:
        a1 = -a1
    if index + 2 == len(keys):
        b2 = -b2
    span = end - begin
    coefficient_rows, bounds = [], []
    for axis in range(3):
        p0, p1, p2, p3 = (Fraction(row[axis], Q) for row in (before[1], left, right, after[1]))
        m1 = _bounded(_bounded(a1 * (p1 - p0) + b1 * (p2 - p1)) * Fraction(2 * span, end - before[0]))
        m2 = _bounded(_bounded(a2 * (p2 - p1) + b2 * (p3 - p2)) * Fraction(2 * span, after[0] - begin))
        exact = (p1, m1, _bounded(3 * (p2 - p1) - 2 * m1 - m2),
                 _bounded(m1 + m2 - 2 * (p2 - p1)))
        require(all(abs(value) <= 1024 for value in exact), label, "coefficient exceeds +/-1024")
        c0, c1, c2, c3 = tuple(normal_value(value) for value in exact)
        coefficient_rows.append((c0, c1, c2, c3))
        hull = (c0, c0 + c1 / 3, c0 + (2 * c1 + c2) / 3, c0 + c1 + c2 + c3)
        error = _rounding_bound((c0, c1, c2, c3))
        bounds.append((min(hull) - error, max(hull) + error))
    return Segment(begin, end, tuple(zip(*coefficient_rows, strict=True)), tuple(bounds))


def read_curve(raw, label, *, result_bound=128):
    require(type(raw) is dict and set(raw) == {
        "version", "tension_q16", "continuity_q16", "base_q16", "keys"}, label, "unexpected curve fields")
    integer(raw["version"], 1, 1, label + ".version")
    tension = integer(raw["tension_q16"], -4 * Q, Q, label + ".tension")
    continuity = integer(raw["continuity_q16"], -Q, Q, label + ".continuity")

    def vector(value):
        require(type(value) is list and len(value) == 3, label, "expected three signed Q16 components")
        return tuple(integer(component, -64 * Q, 64 * Q, label) for component in value)

    base = vector(raw["base_q16"])
    require(type(raw["keys"]) is list and 1 <= len(raw["keys"]) <= 8, label, "expected one to eight keys")
    keys = []
    for row in raw["keys"]:
        require(type(row) is list and len(row) == 2, label, "expected phase and component row")
        phase = integer(row[0], 0, Q, label + ".phase")
        require(not keys or keys[-1][0] < phase, label, "phases must strictly increase")
        keys.append((phase, vector(row[1])))
    packed = tuple((phase, tuple(component / Q for component in point)) for phase, point in keys)
    segments = tuple((_curve_segment(packed, i, label) if tension == continuity == 0
                      else _segment(keys, i, Fraction(tension, Q), Fraction(continuity, Q), label))
                     for i in range(len(keys) - 1))
    curve = SourceCurve(packed, segments, 16, tuple(value / Q for value in base), tension, continuity)
    require(all(max(abs(lo), abs(hi)) <= result_bound for lo, hi in curve.bounds), label,
            "outward curve exceeds its finite result domain")
    return curve


def evaluate_q16(curve, phase):
    """Independent exact-ratio CPU evaluation of the emitted rounding order."""
    integer(phase, 0, Q, "phase")
    if phase <= curve.keys[0][0]:
        offset = tuple(int(value * Q) for value in curve.keys[0][1])
    elif phase >= curve.keys[-1][0]:
        offset = tuple(int(value * Q) for value in curve.keys[-1][1])
    else:
        exact = next((point for key, point in curve.keys if phase == key), None)
        if exact is not None:
            offset = tuple(int(value * Q) for value in exact)
        else:
            segment = next(seg for seg in curve.segments if phase < seg.end)
            t = Fraction(normal_value(Fraction(phase - segment.begin, segment.end - segment.begin)))
            result = []
            for c0, c1, c2, c3 in zip(*segment.coefficients, strict=True):
                value = Fraction(c3)
                for coefficient in (c2, c1, c0):
                    value = Fraction(normal_value(value * t))
                    value = Fraction(normal_value(value + Fraction(coefficient)))
                result.append(round_ratio(value.numerator * Q, value.denominator))
            offset = tuple(result)
    return tuple(value + int(base * Q) for value, base in zip(offset, curve.base, strict=True))


def _phase_ratio_hlsl(name):
    # n<d<=65536. Normalize first, then divide the fraction in 16+7 bits.
    # (remainder<<16) <= 0xffff0000 and the second shift is <=0x007fff80.
    return f"""float {name}(uint n,uint d){{
    if(n==0u)return 0.0;
    uint shift=0u;
    while(n<d){{n<<=1u;++shift;}}
    uint remainder=n-d;
    uint limb=remainder<<16u;
    uint high=limb/d;remainder=limb%d;
    limb=remainder<<7u;
    uint mantissa=8388608u+(high<<7u)+limb/d;remainder=limb%d;
    uint twice=remainder*2u;
    if(twice>d||(twice==d&&(mantissa&1u)!=0u))++mantissa;
    if(mantissa==16777216u){{mantissa>>=1u;--shift;}}
    return asfloat(((127u-shift)<<23u)|(mantissa&8388607u));
}}
"""


def curve_hlsl(curve, name):
    from nw06_raster_motion import curve_hlsl as legacy_hlsl
    from nw06_raster_shaders import v

    require(re.fullmatch(r"[A-Za-z_][A-Za-z_0-9]*", name) is not None, "name", "invalid specialization identifier")
    if curve.tension_q16 == curve.continuity_q16 == 0:
        return legacy_hlsl(curve, name)
    base = "int3(" + ",".join(str(int(value * Q)) for value in curve.base) + ")"
    rows = []
    for phase, point in curve.keys:
        value = tuple(offset + base_value for offset, base_value in zip(point, curve.base, strict=True))
        rows.append(f"    if(phase=={phase}u)return {v(value)};")
    for segment in curve.segments:
        c0, c1, c2, c3 = map(v, segment.coefficients)
        rows.append(f"""    if(phase<{segment.end}u){{
        precise float t={name}PhaseRatio(phase-{segment.begin}u,{segment.end-segment.begin}u);
        precise float3 h0={c3}*t;
        precise float3 h1=h0+{c2};
        precise float3 h2=h1*t;
        precise float3 h3=h2+{c1};
        precise float3 h4=h3*t;
        precise float3 h5=h4+{c0};
        int3 offset=int3(round(h5*65536.0));
        return float3(offset+{base})*(1.0/65536.0);
    }}""")
    first = v(tuple(a + b for a, b in zip(curve.keys[0][1], curve.base, strict=True)))
    last = v(tuple(a + b for a, b in zip(curve.keys[-1][1], curve.base, strict=True)))
    return _phase_ratio_hlsl(name + "PhaseRatio") + f"""float3 {name}(uint phase){{
    if(phase<={curve.keys[0][0]}u)return {first};
""" + "\n".join(rows) + f"\n    return {last};\n}}\n"


def read_camera(raw, duration, label):
    from nw06_raster import f32, object_exact, vector
    from nw06_raster_motion import EulerView
    from nw06_raster_projection import read_windows

    object_exact(raw, ("clock", "windows", "position", "euler_radians", "projection_scale", "near", "far"), label)
    require(type(raw["windows"]) is list and 1 <= len(raw["windows"]) <= 8, label, "expected one to eight clock windows")
    clock, windows = read_windows(raw["clock"], raw["windows"], duration, label)
    require(all(row.local_begin == begin for row, begin in
                zip(windows, (0, *(row.local_end for row in windows[:-1])), strict=True))
            and windows[-1].local_end == duration, label, "clock must cover the visible interval without gaps")
    position = read_curve(raw["position"], label + ".position", result_bound=64)
    angles = read_curve(raw["euler_radians"], label + ".euler_radians", result_bound=16 * pi)
    near, far = f32(raw["near"], .03125, 1, label), f32(raw["far"], 2, 1024, label)
    require(far >= 2 * near, label, "far must be at least twice near")
    return dict(source_euler=EulerView(position, angles, clock, windows),
                projection_scale=vector(raw["projection_scale"], 2, .25, 8, label), near=near, far=far)
