"""Private Stage-A zero-T/C terminal tangent-guard experiment.

Not a graph parser, runtime operator, package selector, or approved active clock.
Only the explicitly invoked study-local reader admits version 2.
"""
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path
import re
import sys

ROOT = next(p for p in Path(__file__).resolve().parents if (p / "tools/nw06_source_tcb.py").is_file())
sys.path.insert(0, str(ROOT / "tools"))
from nw06_exact_float import normal_value, round_ratio
from nw06_raster_motion import _rounding_bound
from nw06_source_tcb import _phase_ratio_hlsl
from nw06_raster_shaders import v

Q = 65536


def require(ok, message):
    if not ok:
        raise ValueError(f"private tangent guard: {message}")


def integer(value, low, high):
    require(type(value) is int and low <= value <= high, "integer outside finite domain")
    return value


def vec(raw):
    require(type(raw) is list and len(raw) == 3, "expected three signed Q16 components")
    return tuple(integer(x, -64*Q, 64*Q) for x in raw)


def row(raw, low, high):
    require(type(raw) is list and len(raw) == 2, "expected phase and component row")
    return integer(raw[0], low, high), vec(raw[1])


@dataclass(frozen=True)
class Segment:
    begin: int
    end: int
    # axis-major, ascending coefficient powers
    axes: tuple


@dataclass(frozen=True)
class GuardedSourceCurve:
    keys: tuple
    tangent_guard: tuple
    base_q16: tuple
    segments: tuple


def read_private(raw):
    require(type(raw) is dict and set(raw) == {
        "version", "tension_q16", "continuity_q16", "base_q16", "keys", "tangent_guard"
    }, "closed version-2 fields")
    integer(raw["version"], 2, 2)
    integer(raw["tension_q16"], 0, 0)
    integer(raw["continuity_q16"], 0, 0)
    base = vec(raw["base_q16"])
    require(type(raw["keys"]) is list and 2 <= len(raw["keys"]) <= 7,
            "2 to 7 active keys and one guard")
    keys = tuple(row(x, 0, Q) for x in raw["keys"])
    require(all(a[0] < b[0] for a, b in zip(keys, keys[1:])) and keys[-1][0] == Q,
            "strict active phases ending at Q")
    guard = row(raw["tangent_guard"], Q+1, 2*Q)
    # The guard is used only as successor for coefficient construction. Do
    # not include it in active keys, segment roster or emitter predicates.
    segments = []
    for i, ((begin, left), (end, right)) in enumerate(zip(keys, keys[1:])):
        span = end - begin
        before = keys[i-1] if i else None
        after = keys[i+2] if i+2 < len(keys) else guard
        axes = []
        for axis, (a, b) in enumerate(zip(left, right, strict=True)):
            a, b = Fraction(a, Q), Fraction(b, Q)
            delta = b-a
            outgoing = delta if before is None else Fraction(span, end-before[0]) * (b-Fraction(before[1][axis], Q))
            incoming = Fraction(span, after[0]-begin) * (Fraction(after[1][axis], Q)-a)
            exact = (a, outgoing, 3*delta-2*outgoing-incoming, outgoing+incoming-2*delta)
            require(all(abs(x) <= 1024 for x in exact), "coefficient bound")
            c0, c1, c2, c3 = tuple(normal_value(x) for x in exact)
            z0,z1,z2,z3 = map(Fraction,(c0,c1,c2,c3))
            hull = (z0, z0+z1/3, z0+(2*z1+z2)/3, z0+z1+z2+z3)
            # The existing helper's outward binary32 error allowance includes
            # ratio/Horner error. Add Q16 rounding; hull arithmetic is exact.
            margin = Fraction(_rounding_bound((c0,c1,c2,c3))) + Fraction(1,2*Q)
            shift = Fraction(base[axis], Q)
            require(min(hull)+shift-margin >= -128 and max(hull)+shift+margin <= 128,
                    "outward active result exceeds 128")
            axes.append((c0,c1,c2,c3))
        segments.append(Segment(begin,end,tuple(axes)))
    require(all(-128*Q <= a+b <= 128*Q for _, point in keys for a,b in zip(point,base,strict=True)),
            "active endpoint outside bound")
    return GuardedSourceCurve(keys,guard,base,tuple(segments))


def trace(curve, phase):
    """Independent Fraction evaluation, returning intermediate binary32 values."""
    require(type(curve) is GuardedSourceCurve, "private curve required")
    integer(phase, 0, Q)
    if phase <= curve.keys[0][0]:
        point = curve.keys[0][1]
    elif phase == Q:
        point = curve.keys[-1][1]
    else:
        point = next((p for t,p in curve.keys if t == phase), None)
    if point is not None:
        return None, (), tuple(a+b for a,b in zip(point,curve.base_q16,strict=True))
    segment = next(s for s in curve.segments if s.begin < phase < s.end)
    t = Fraction(normal_value(Fraction(phase-segment.begin,segment.end-segment.begin)))
    rows = []
    result = []
    for coefficients, base in zip(segment.axes,curve.base_q16,strict=True):
        c0,c1,c2,c3 = map(Fraction,coefficients)
        h0 = Fraction(normal_value(c3*t))
        h1 = Fraction(normal_value(h0+c2))
        h2 = Fraction(normal_value(h1*t))
        h3 = Fraction(normal_value(h2+c1))
        h4 = Fraction(normal_value(h3*t))
        h5 = Fraction(normal_value(h4+c0))
        rows.append(tuple(map(float,(h0,h1,h2,h3,h4,h5))))
        result.append(round_ratio(h5.numerator*Q,h5.denominator)+base)
    require(all(-128*Q <= x <= 128*Q for x in result), "evaluated output outside proved bound")
    return float(t),tuple(rows),tuple(result)


def emit_private(curve, name):
    """Standalone private function with explicit refusal; no active caller."""
    require(type(curve) is GuardedSourceCurve, "private curve required")
    require(type(name) is str and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*",name), "identifier")
    def endpoint(point):
        q = tuple(a+b for a,b in zip(point,curve.base_q16,strict=True))
        return "float3(int3("+",".join(map(str,q))+"))*(1.0/65536.0)"
    base = "int3("+",".join(map(str,curve.base_q16))+")"
    rows = [f"    if(phase<= {curve.keys[0][0]}u){{value={endpoint(curve.keys[0][1])};return true;}}"]
    for phase, point in curve.keys[1:]:
        rows.append(f"    if(phase=={phase}u){{value={endpoint(point)};return true;}}")
    for seg in curve.segments:
        c0,c1,c2,c3 = map(v,zip(*seg.axes,strict=True))
        rows.append(f"""    if(phase<{seg.end}u){{
        precise float t={name}PhaseRatio(phase-{seg.begin}u,{seg.end-seg.begin}u);
        precise float3 h0={c3}*t;
        precise float3 h1=h0+{c2};
        precise float3 h2=h1*t;
        precise float3 h3=h2+{c1};
        precise float3 h4=h3*t;
        precise float3 h5=h4+{c0};
        int3 offset=int3(round(h5*65536.0));
        value=float3(offset+{base})*(1.0/65536.0);
        return true;
    }}""")
    return _phase_ratio_hlsl(name+"PhaseRatio")+f"bool {name}(uint phase,out float3 value){{\n    if(phase>65536u){{value=0.0;return false;}}\n"+"\n".join(rows)+"\n    value=0.0;return false;\n}\n"
