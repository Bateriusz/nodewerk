"""Typed projected_surface v1 and independent pre-light color reference.

This component uses the caller's resolved camera basis. Parsing is not full
film admission: actual packed camera/hit/phase precision and work proofs are
required before enabling this option in a compiler or native consumer.
"""
from bisect import bisect_right
from dataclasses import dataclass
from decimal import Decimal
import json
import math
import struct

KEY = "projected_surface"
_MARGIN = 64*2.0**-24  # existing solid-surface relative rank floor


def _object(raw, keys, label):
    if type(raw) is not dict or set(raw) != set(keys):
        raise ValueError(f"{label}: expected exactly {', '.join(keys)}")


# Consecutive binary32 values and their midpoint fit exactly in binary64.
# Converting that midpoint to Decimal is exact and ignores ambient contexts.
_MIN_BITS, _MAX_BITS = 0x00800000, 0x7f7fffff
_MIN_MID = Decimal.from_float(2.**-126 - 2.**-150)
_MAX_MID_FLOAT = 2.**128 - 2.**103
_MAX_MID = Decimal.from_float(_MAX_MID_FLOAT)


def _from_bits(bits):
    return struct.unpack("<f",struct.pack("<I",bits))[0]


def _exact_f32(value,label):
    magnitude=value.copy_abs()
    if magnitude<_MIN_MID:
        raise ValueError(f"{label}: expected normal binary32 number or zero")
    if magnitude>=_MAX_MID:
        raise ValueError(f"{label}: expected finite binary32 number")
    # Binary64 only locates a nearest candidate. Compare the original value
    # to its exact midpoints; double rounding can move at most one neighbour.
    approx=float(magnitude)
    bits=(_MAX_BITS if approx>=_MAX_MID_FLOAT else
          struct.unpack("<I",struct.pack("<f",approx))[0])
    guess=_from_bits(bits)
    if bits>_MIN_BITS:
        lower=_from_bits(bits-1)
        mid=Decimal.from_float((lower+guess)*.5)
        if magnitude<mid or (magnitude==mid and bits&1):
            guess=lower
            return -guess if value.is_signed() else guess
    if bits<_MAX_BITS:
        upper=_from_bits(bits+1)
        mid=Decimal.from_float((guess+upper)*.5)
        if magnitude>mid or (magnitude==mid and bits&1):
            guess=upper
    return -guess if value.is_signed() else guess


def _scalar(v, label):
    if type(v) not in (int,float):
        raise ValueError(f"{label}: expected finite binary32 number")
    if type(v) is int and abs(v)>2**53:
        return _exact_f32(Decimal(v),label)
    try:
        f = struct.unpack('<f',struct.pack('<f',v))[0]
    except (OverflowError,struct.error):
        raise ValueError(f"{label}: expected finite binary32 number") from None
    if not math.isfinite(f) or (v != 0 and abs(f) < 2.0**-126):
        raise ValueError(f"{label}: expected normal binary32 number or zero")
    return f if f else 0.


def _authored_float(token,label):
    mantissa,has_exponent,exponent=token.lower().partition("e")
    if not any("1"<=digit<="9" for digit in mantissa):
        return -0. if token[0]=="-" else 0.
    if has_exponent:
        digits=exponent.lstrip("+-").lstrip("0")
        # A mantissa of n characters cannot offset an exponent larger than
        # n+50 into the binary32 range. Never scale or expand such exponents.
        limit=len(mantissa)+50
        if len(digits)>len(str(limit)) or (digits and int(digits)>limit):
            kind="normal" if exponent.startswith("-") else "finite"
            raise ValueError(f"{label}: expected {kind} binary32 number or zero")
        token=mantissa+"e"+("-" if exponent.startswith("-") else "")+(digits or "0")
    exact=_exact_f32(Decimal(token),label)
    approx=float(token)
    # Keep the existing JSON spelling when safe both in memory and through a
    # normal JSON rewrite. Otherwise pass the exactly rounded, normal float,
    # whose shortest decimal spelling round-trips to the same binary32.
    try:
        if _scalar(approx,label)==exact and _exact_f32(Decimal(repr(approx)),label)==exact:
            return approx
    except ValueError:
        pass
    return exact

def _vec(raw, size, label):
    if type(raw) is not list or len(raw) != size:
        raise ValueError(f"{label}: expected {size} components")
    return tuple(_scalar(v,label) for v in raw)


def _dot(a,b):
    return sum(x*y for x,y in zip(a,b,strict=True))


def _cross(a,b):
    return tuple(a[i]*b[j]-a[j]*b[i] for i,j in ((1,2),(2,0),(0,1)))


@dataclass(frozen=True)
class Layer:
    coordinates: str
    axes: tuple[tuple[float,...], ...]
    color: tuple[float,...]
    opacity: float
    interpolation: str
    ticks: tuple[int,...]
    phases: tuple[tuple[float,...], ...]

    def phase_at(self,tick):
        i=max(0,bisect_right(self.ticks,tick)-1)
        a=self.phases[i]
        if (self.interpolation == "step" or tick <= self.ticks[0]
                or i == len(self.ticks)-1 or tick == self.ticks[i]):
            return a
        u=(tick-self.ticks[i])/(self.ticks[i+1]-self.ticks[i])
        return tuple(x+(y-x)*u for x,y in zip(a,self.phases[i+1],strict=True))


def parse(raw,duration,used_materials):
    """Canonical typed fields in the caller's actual material slot order."""
    if type(duration) is not int or not 1<=duration<=0xfffffffe:
        raise ValueError("invalid child duration")
    _object(raw,("version","materials"),KEY)
    if type(raw["version"]) is not int or raw["version"]!=1:
        raise ValueError(f"{KEY}: unsupported version")
    rows=raw["materials"]
    material_ids=tuple(used_materials)
    if type(rows) is not dict or not rows or not set(rows)<=set(material_ids):
        raise ValueError(f"{KEY}: expected nonempty bindings to used materials")
    result={}
    for name in material_ids:
        if name not in rows:
            continue
        label=f"{KEY}.materials.{name}"
        _object(rows[name],("layers",),label)
        layers=rows[name]["layers"]
        if type(layers) is not list or not 1<=len(layers)<=2:
            raise ValueError(f"{label}: expected one or two layers")
        typed=[]
        for row in layers:
            if type(row) is not dict:
                raise ValueError(f"{label}: expected layer object")
            constant="phase" in row
            _object(row,("coordinates","axes","pattern","color","opacity",
                         "phase" if constant else "phase_track"),label)
            mode=row["coordinates"]
            if mode not in ("camera_position","camera_normal") or any(v.coordinates==mode for v in typed):
                raise ValueError(f"{label}: invalid or duplicate coordinate mode")
            if row["pattern"]!="pulse_rect":
                raise ValueError(f"{label}: unsupported pattern")
            axes=row["axes"]
            if type(axes) is not list or len(axes)!=2:
                raise ValueError(f"{label}: expected 2-by-3 axes")
            u,v=(_vec(a,3,label+".axes") for a in axes)
            if math.hypot(*_cross(u,v))<=_MARGIN*math.hypot(*u)*math.hypot(*v):
                raise ValueError(f"{label}: degenerate axes")
            color=_vec(row["color"],3,label+".color")
            opacity=_scalar(row["opacity"],label+".opacity")
            if not all(0<=c<=1 for c in (*color,opacity)):
                raise ValueError(f"{label}: color and opacity must be in [0,1]")
            if constant:
                interp,ticks,phases="step",(0,),(_vec(row["phase"],2,label+".phase"),)
            else:
                track=row["phase_track"]
                _object(track,("interpolation","keys"),label+".track")
                interp=track["interpolation"]
                if interp not in ("linear","step") or type(track["keys"]) is not list or not track["keys"]:
                    raise ValueError(f"{label}: invalid phase track")
                ticks,phases=[],[]
                for k in track["keys"]:
                    _object(k,("tick","value"),label+".key")
                    t=k["tick"]
                    if type(t) is not int or not 0<=t<=duration or (ticks and t<=ticks[-1]):
                        raise ValueError(f"{label}: invalid phase tick order/domain")
                    ticks.append(t);phases.append(_vec(k["value"],2,label+".phase"))
                ticks,phases=tuple(ticks),tuple(phases)
            typed.append(Layer(mode,(u,v),color,opacity,interp,ticks,phases))
        result[name]=tuple(typed)
    return result


def strict_production(raw, *, extra_keys=()):
    from film_solid_surface import strict_production as stock
    return authored_production(raw,stock(raw,extra_keys=extra_keys),strict=True)


@dataclass(frozen=True)
class _RawNumber:
    token: str


@dataclass(frozen=True)
class _RawObject:
    fields: dict
    duplicate: str | None


def authored_production(raw,provisional, *, strict=False):
    """Check opted-in original JSON and return rewrite-safe projected values.

    Generic consumers keep their existing numeric and duplicate policy. The
    ordinary projected compiler already rejects duplicates throughout its
    production; rewrite callers must at least protect the projected object.
    """
    if not isinstance(provisional,dict) or KEY not in provisional:
        return provisional

    def pairs(items):
        merged={}
        duplicate=None
        for key,value in items:
            if key in merged:
                if strict:
                    raise ValueError(f"{KEY}: duplicate authored JSON field {key!r}")
                if duplicate is None or key==KEY:
                    duplicate=key
            merged[key]=value
        return _RawObject(merged,duplicate)

    def constant(name):
        if strict:
            raise ValueError(f"{KEY}: nonfinite authored JSON constant {name}")
        return float(name)

    parsed=json.loads(raw,object_pairs_hook=pairs,parse_constant=constant,parse_float=_RawNumber)
    if parsed.duplicate==KEY:
        raise ValueError(f"{KEY}: duplicate authored JSON field {KEY!r}")
    result=provisional.copy()
    todo=[(parsed.fields[KEY],KEY,result,KEY)]
    while todo:
        value,path,destination,key=todo.pop()
        if isinstance(value,_RawObject):
            if value.duplicate is not None:
                raise ValueError(f"{path}: duplicate authored JSON field {value.duplicate!r}")
            # Keep authored object order despite reverse traversal on the stack.
            member=dict.fromkeys(value.fields)
            todo.extend((v,f"{path}.{k}",member,k) for k,v in reversed(tuple(value.fields.items())))
            value=member
        elif isinstance(value,list):
            items=[None]*len(value)
            todo.extend((value[i],f"{path}[{i}]",items,i) for i in reversed(range(len(value))))
            value=items
        elif isinstance(value,_RawNumber):
            value=_authored_float(value.token,path)
        elif isinstance(value,float) and not math.isfinite(value):
            raise ValueError(f"{path}: expected finite binary32 number")
        # Integer metadata, in particular phase ticks and version, remains
        # exactly integer; large integers in scalar positions round in _scalar.
        destination[key]=value
    return result

def admit(settings, scene, dispatch, feedback, emitter):
    if KEY not in settings:
        return None
    if ("solid_surface" in settings or "analytic_surfaces" in settings or "media" in settings or
            dispatch.profile!="production-v1" or feedback is not None or emitter is not None or
            settings["rendering"]["reflection_bounces"]!=0):
        raise ValueError(f"{KEY}: requires an ordinary stateless solid Common clip without reflections or solid_surface v1")
    used={obj.material for obj in scene.objects.values()}
    return parse(settings[KEY],scene.duration_ticks,tuple(name for name in scene.materials if name in used))


def admit_work(scene, rendering, report, policy):
    from film_resources import require
    from nwp_package import MAX_BLOB_BYTES
    from film_projected_surface_hlsl import shader_source
    rows=scene.film_projected_surfaces
    if not rows:
        return report
    # Balanced material search plus the noinline scalar boundary and
    # bounded per-material layer/track math. Units remain not runtime.
    work=len(rows).bit_length()+24+max(
        sum(128+32*len(layer.ticks).bit_length() for layer in layers) for layers in rows.values())
    cost=work*rendering["samples"]
    samples=report["scene_samples_per_pass"]*rendering["samples"]*report["max_scene_passes"]
    require("projected shading samples",samples,policy["max_dispatch_samples"],"reduce halo or samples")
    total=report["work_units"]+cost
    require("worst pixel iterations with projected shading",total,policy["max_pixel_iterations"],
            "reuse material recipes or adjust the measured film work budget")
    # The source material description already holds all keys. The integer
    # key suffixes alone exceed the blob budget once this footprint does.
    minimum_bytes=sum(32*len(layer.ticks) for layers in rows.values() for layer in layers)
    require("projected shader source bytes",minimum_bytes,MAX_BLOB_BYTES,"reuse material recipes or split the film scene")
    source_bytes=len(shader_source(rows,scene.materials).encode("ascii"))
    require("projected shader source bytes",source_bytes,MAX_BLOB_BYTES,"reuse material recipes or split the film scene")
    return dict(report,work_units=total,projected_surface_shading_work=cost,
                projected_surface_dispatch_work=work*samples,projected_surface_code_bytes=source_bytes)


def _finite_vec(v):
    return len(v)==3 and all(math.isfinite(x) for x in v)


def weights(layers,eye,basis,hit,normal,tick):
    """Return independent weights at one existing world hit and resolved R,U,F."""
    if (not _finite_vec(eye) or not _finite_vec(hit) or len(basis)!=3
            or not all(_finite_vec(v) for v in basis)):
        raise ValueError("projected_surface: missing or invalid camera/hit context")
    if type(tick) is not int or not 0<=tick<=0xfffffffe:
        raise ValueError("projected_surface: invalid presentation tick")
    # The caller supplies the stock certified orthonormal basis; never
    # reconstruct it from a ray or a second camera lookup.
    if any(abs(_dot(v,w)-(i==j))>1.e-6 for i,v in enumerate(basis) for j,w in enumerate(basis)):
        raise ValueError("projected_surface: invalid resolved camera basis")
    point=tuple(_dot(v,tuple(p-e for p,e in zip(hit,eye,strict=True))) for v in basis)
    n=None
    if _finite_vec(normal):
        m=max(map(abs,normal))
        if .25<=m<=1.25:
            scaled=tuple(v/m for v in normal)
            n=tuple(_dot(v,scaled)/math.hypot(*scaled) for v in basis)
    out=[]
    for layer in layers:
        c=point if layer.coordinates=="camera_position" else n
        if c is None:
            out.append(0.);continue
        q=tuple(_dot(a,c)+p for a,p in zip(layer.axes,layer.phase_at(tick),strict=True))
        if not all(map(math.isfinite,q)):
            raise ValueError("projected_surface: nonfinite projected coordinates")
        f,g=(v-math.floor(v) for v in q)
        def pulse(x):
            return 16*x*x*(1-x)*(1-x)
        out.append(max(0.,min(1.,layer.opacity*pulse(f)*pulse(g))))
    return tuple(out)


def color_at(layers,base,eye,basis,hit,normal,tick):
    c=tuple(base)
    for layer,w in zip(layers,weights(layers,eye,basis,hit,normal,tick),strict=True):
        c=tuple(x+(y-x)*w for x,y in zip(c,layer.color,strict=True))
    return c
