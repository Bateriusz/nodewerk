"""Private positive-scale numeric study; no graph/operator registration."""
from dataclasses import dataclass
from fractions import Fraction as F
from pathlib import Path
import re
import sys

ROOT = next(p for p in Path(__file__).resolve().parents if (p / "tools/nw06_source_tcb.py").is_file())
sys.path.insert(0, str(ROOT / "tools"))
from nw06_exact_float import normal_value, round_ratio
from nw06_source_tcb import _phase_ratio_hlsl
from nw06_raster_shaders import v

Q = 65536


def require(ok, message):
    if not ok:
        raise ValueError("private scale: " + message)


def integer(x, lo, hi):
    require(type(x) is int and lo <= x <= hi, "integer domain")
    return x


def vec(x):
    require(type(x) is list and len(x) == 3, "three Q16 lanes")
    return tuple(integer(a, -64*Q, 64*Q) for a in x)


@dataclass(frozen=True)
class Segment:
    begin: int
    end: int
    axes: tuple


@dataclass(frozen=True)
class Scale:
    base_q16: tuple
    keys: tuple
    segments: tuple
    bounds: tuple
    errors: tuple


def read_private(raw):
    require(type(raw) is dict and set(raw) == {"version", "tension_q16", "continuity_q16", "base_q16", "keys"},
            "closed private fields")
    integer(raw["version"], 1, 1)
    integer(raw["tension_q16"], 0, 0)
    integer(raw["continuity_q16"], 0, 0)
    base = vec(raw["base_q16"])
    require(type(raw["keys"]) is list and 1 <= len(raw["keys"]) <= 8, "one to eight active keys")
    keys = []
    for row in raw["keys"]:
        require(type(row) is list and len(row) == 2, "key row")
        phase = integer(row[0], 0, Q)
        require(not keys or keys[-1][0] < phase, "strict active phases")
        point = vec(row[1])
        require(all(Q//8 <= a+b <= 64*Q for a,b in zip(base,point)), "active key scale range")
        keys.append((phase,point))
    limits = [[F(min(p[i] for _,p in keys)+base[i],Q),F(max(p[i] for _,p in keys)+base[i],Q)] for i in range(3)]
    errors = [F(0)]*3
    segments = []
    for j,((begin,left),(end,right)) in enumerate(zip(keys,keys[1:])):
        span = end-begin
        before = keys[j-1] if j else None
        after = keys[j+2] if j+2<len(keys) else None
        axes=[]
        for i in range(3):
            a,b=F(left[i],Q),F(right[i],Q)
            delta=b-a
            outgoing=delta if before is None else F(span,end-before[0])*(b-F(before[1][i],Q))
            incoming=delta if after is None else F(span,after[0]-begin)*(F(after[1][i],Q)-a)
            exact=(a,outgoing,3*delta-2*outgoing-incoming,outgoing+incoming-2*delta)
            require(all(abs(x)<=1024 for x in exact),"coefficient bound")
            row=tuple(normal_value(x) for x in exact)
            z0,z1,z2,z3=map(F,row)
            hull=(z0,z0+z1/3,z0+(2*z1+z2)/3,z0+z1+z2+z3)
            margin=(1+sum(abs(F(x)) for x in row))*F(1,2**19)+F(1,2*Q)
            shift=F(base[i],Q)
            lo,hi=min(hull)+shift-margin,max(hull)+shift+margin
            require(F(1,8)<=lo<=hi<=64,"outward interior scale range")
            limits[i][0]=min(limits[i][0],lo)
            limits[i][1]=max(limits[i][1],hi)
            # Exact active key branches can differ from rounded cubic endpoints.
            endpoint_error=max(abs(z0-a),abs(z0+z1+z2+z3-b))
            errors[i]=max(errors[i],margin,endpoint_error)
            axes.append(row)
        segments.append(Segment(begin,end,tuple(axes)))
    return Scale(base,tuple(keys),tuple(segments),tuple(tuple(x) for x in limits),tuple(errors))


def trace(curve, phase):
    require(type(curve) is Scale,"private scale required")
    integer(phase,0,Q)
    if phase <= curve.keys[0][0]:
        p=curve.keys[0][1]
    elif phase >= curve.keys[-1][0]:
        p=curve.keys[-1][1]
    else:
        p=next((x for t,x in curve.keys if t==phase),None)
    if p is not None:
        return None,(),tuple(a+b for a,b in zip(curve.base_q16,p))
    s=next(s for s in curve.segments if s.begin<phase<s.end)
    t=F(normal_value(F(phase-s.begin,s.end-s.begin)))
    rows=[];result=[]
    for coefficients,base in zip(s.axes,curve.base_q16):
        a,b,c,d=map(F,coefficients)
        h0=F(normal_value(d*t));h1=F(normal_value(h0+c))
        h2=F(normal_value(h1*t));h3=F(normal_value(h2+b))
        h4=F(normal_value(h3*t));h5=F(normal_value(h4+a))
        rows.append(tuple(map(float,(h0,h1,h2,h3,h4,h5))))
        result.append(round_ratio(h5.numerator*Q,h5.denominator)+base)
    require(all(Q//8<=x<=64*Q for x in result),"scale evaluation range")
    return float(t),tuple(rows),tuple(result)


def emit_private(curve,name):
    require(type(curve) is Scale and type(name) is str and re.fullmatch(r"[A-Za-z_][A-Za-z_0-9]*",name),"emitter inputs")
    def endpoint(p):
        return "float3(int3("+",".join(str(a+b) for a,b in zip(curve.base_q16,p))+"))*(1.0/65536.0)"
    base="int3("+",".join(map(str,curve.base_q16))+")"
    rows=[f"    if(phase<={curve.keys[0][0]}u){{value={endpoint(curve.keys[0][1])};return true;}}"]
    rows += [f"    if(phase=={p}u){{value={endpoint(x)};return true;}}" for p,x in curve.keys[1:]]
    for s in curve.segments:
        a,b,c,d=map(v,zip(*s.axes))
        rows.append(f"""    if(phase<{s.end}u){{
        precise float t={name}PhaseRatio(phase-{s.begin}u,{s.end-s.begin}u);
        precise float3 h0={d}*t;
        precise float3 h1=h0+{c};
        precise float3 h2=h1*t;
        precise float3 h3=h2+{b};
        precise float3 h4=h3*t;
        precise float3 h5=h4+{a};
        int3 offset=int3(round(h5*65536.0));
        value=float3(offset+{base})*(1.0/65536.0);
        return true;
    }}""")
    return _phase_ratio_hlsl(name+"PhaseRatio")+f"bool {name}(uint phase,out float3 value){{\n    if(phase>65536u){{value=0.0;return false;}}\n"+"\n".join(rows)+f"\n    value={endpoint(curve.keys[-1][1])};return true;\n}}\n"
