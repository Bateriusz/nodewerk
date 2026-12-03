"""Analytic film surface collections: exact sheet/face intersections, coverage
and three-lobe diffuse lighting. The ordinary geometry library supplies
conservative box envelopes; those boxes are never marched as visible solids
in this opt-in mode. Independent of any particular production or legacy API.
"""
from __future__ import annotations

import math
import struct
import film_heightfield
import film_partition
from bisect import bisect_right
from pathlib import Path


import film_slice_controls as curves


def _keys(value, required):
    if not isinstance(value, dict) or set(value) != set(required.split()):
        raise ValueError(f"analytic surface expects fields {required}")


def _number(x, lo=-1e6, hi=1e6):
    if type(x) not in (int, float) or not math.isfinite(x) or not lo <= x <= hi:
        raise ValueError("analytic surface number outside finite domain")
    return float(x)


def _vec(x, n, lo=-1e6, hi=1e6):
    if not isinstance(x, (list, tuple)) or len(x) != n:
        raise ValueError("analytic surface vector length")
    return tuple(_number(v, lo, hi) for v in x)


def _unit(v):
    size = math.hypot(*v)
    return tuple(x / size for x in v) if size else (0., 0., 0.)


def compile_surfaces(scene, recipes, settings, dispatch, emitter, feedback):
    """Fail closed for combinations that have no surface implementation yet."""
    if "analytic_surfaces" not in settings:
        return None
    d = settings["analytic_surfaces"]
    optional = [k for k in ("screen", "fog", "deformation", "partition", "camera_reference","layer_blend") if isinstance(d, dict) and k in d]
    _keys(d, "objects field ambient lights" + "".join(" "+k for k in optional))
    r = settings["rendering"]
    if (dispatch.profile != "production-v1" or emitter is not None or feedback is not None
            or r["shadows"] or r["reflection_bounces"] or r["samples"] != 1
            or scene.lights or settings.get("effects")):
        raise ValueError("analytic surfaces v1 need production-v1, one primary sample, explicit surface lights and no solid effects")
    reference=d.get("camera_reference")
    if "camera_reference" in d:
        if reference!="right":
            raise ValueError("analytic camera_reference must be right when present")
        # The packed up slot is a unit reference-right vector in this
        # explicitly opted-in profile. The existing camera wire checks
        # already prove transverse support through all track intervals.
        if any(abs(math.hypot(*shot.up)-1.0)>2e-6 for shot in scene.shots):
            raise ValueError("analytic camera reference right must be a unit direction")
    if not isinstance(d["objects"], dict) or set(d["objects"]) != set(scene.objects):
        raise ValueError("every analytic object must declare its visible surface")
    layer_blend=d.get("layer_blend")
    if isinstance(layer_blend,dict):
        _keys(layer_blend,"mode order alpha diffuse gain")
        order=layer_blend["order"]
        if (layer_blend["mode"]!="premultiplied" or not isinstance(order,list)
                or any(not isinstance(name,str) for name in order)
                or len(order)!=len(d["objects"]) or set(order)!=set(d["objects"])):
            raise ValueError("invalid premultiplied layer order")
        for key in ("alpha","diffuse","gain"):
            samples=layer_blend[key]
            if not isinstance(samples,list) or not 1<=len(samples)<=4097:
                raise ValueError("invalid premultiplied layer samples")
            for sample in samples:_number(sample,0,1)
    elif "layer_blend" in d and layer_blend!="addsmooth":
        raise ValueError("unsupported surface layer blend")
    partition=None
    partition_reflect_x=False
    if "partition" in d:
        import film_resources
        import nwp_package as nwp
        budget=min(film_resources.policy(r)["max_scene_bytes"],nwp.MAX_BLOB_BYTES)
        raw_partition=d["partition"]
        if isinstance(raw_partition,dict) and "reflection" in raw_partition:
            if raw_partition["reflection"]!="x":
                raise ValueError("analytic partition reflection must be x")
            partition_reflect_x=True
            raw_partition={k:v for k,v in raw_partition.items() if k!="reflection"}
        partition=film_partition.parse(raw_partition,budget)
    deformation = None
    if "deformation" in d:
        raw = d["deformation"]
        falloff = isinstance(raw,dict) and "gain_falloff" in raw
        _keys(raw, "size cells map gain time_range uv_scale rotation_turns"+(" gain_falloff" if falloff else "")+(" gain_curve uv_drift" if "gain_curve" in raw else ""))
        if falloff and raw["gain_falloff"]!="falling-square":
            raise ValueError("unknown analytic heightfield falloff")
        cells=raw["cells"]
        if type(cells) is not int or not 1<=cells<=16384:
            raise ValueError("invalid heightfield subdivision count")
        deformation=dict(size=_number(raw["size"],1e-6),cells=cells,map=film_heightfield.ScalarMap(raw["map"]),
                         gain=_number(raw["gain"]),time_range=_vec(raw["time_range"],2,0,1.001),
                         uv_scale=_number(raw["uv_scale"]),rotation_turns=_vec(raw["rotation_turns"],2),
                         falling=falloff)
        if "gain_curve" in raw:
            curve=curves.parse({"upper":raw["gain_curve"]})["upper"]
            if max(map(abs,curve))>deformation["gain"] or falloff:
                raise ValueError("animated displacement exceeds declared gain")
            deformation.update(gain_curve=curve,uv_drift=_number(raw["uv_drift"]))
        if falloff and not 0<=deformation["time_range"][0]<=deformation["time_range"][1]<=1:
            raise ValueError("falling heightfield requires ordered time_range within [0,1]")
    specs = {}
    for id, obj in scene.objects.items():
        spec = d["objects"][id]
        if not isinstance(spec, dict):
            raise ValueError("analytic object declaration must be an object")
        kind = spec.get("kind")
        if kind in ("stack","height_stack"):
            _keys(spec, "kind axis count spacing masked flat")
        elif kind == "shell":
            _keys(spec, "kind facing masked flat")
        elif kind == "partition":
            _keys(spec, "kind masked flat")
        else:
            raise ValueError("unknown analytic surface kind")
        if type(spec["masked"]) is not bool or type(spec["flat"]) is not bool:
            raise ValueError("analytic surface material flags must be boolean")
        recipe = recipes[obj.geometry]
        if recipe["operator"] != "nw.geom.box":
            raise ValueError("analytic surfaces require a conservative box envelope")
        half = _vec(recipe["parameters"]["half_extents"], 3, 1e-6, 1e6)
        mat = scene.materials[obj.material]
        if mat.metallic or mat.specular or any(mat.emission):
            raise ValueError("analytic diffuse/flat material cannot silently ignore solid response")
        if kind in ("stack","height_stack"):
            axis, count = spec["axis"], spec["count"]
            spacing = _number(spec["spacing"], 1e-6)
            if (type(axis) is not int or axis not in range(3) or type(count) is not int
                    or not 1 <= count <= 16777216 or (count-1)*spacing/2 > half[axis]):
                raise ValueError("plane stack exceeds its conservative envelope")
            if kind=="height_stack":
                if deformation is None:
                    raise ValueError("height stack requires deformation")
                a,b=deformation["time_range"]
                gain=abs(deformation["gain"])
                if deformation["falling"] or deformation.get("gain_curve"):
                    # The whole admitted domain [0,1] bounds the falling
                    # factor by one. Do not rely on the current time or a
                    # tighter endpoint that can round down in shader math.
                    displacement=.5*max(gain,_float32(gain))
                else:
                    displacement=.5*gain*max(a,b)**2
                if ((count-1)*spacing/2+displacement>half[axis] or
                        any(half[i]<deformation["size"]/2 for i in range(3) if i!=axis)):
                    raise ValueError("height stack exceeds its conservative envelope")
            # A centered stack consists of distinct, zero-thickness rectangles.
            # Exclude nonrepresentable layer separations at the authored scale.
            if count > 1 and spacing < max(half)*2**-23:
                raise ValueError("plane spacing below float32 coordinate resolution")
            specs[id] = dict(spec, half=half, spacing=spacing, facing=0)
        elif kind == "shell":
            if spec["facing"] not in ("outward", "inward"):
                raise ValueError("shell facing must be outward or inward")
            specs[id] = dict(spec, half=half, axis=0, count=6, spacing=0.,
                             facing=1 if spec["facing"] == "outward" else -1)
        else:
            if partition is None or any(a>b for a,b in zip(partition.cluster_half,half,strict=True)):
                raise ValueError("analytic partition exceeds or lacks its conservative box envelope")
            specs[id] = dict(spec,half=half,axis=0,count=partition.replica_count,spacing=0.,facing=0)
    if deformation and not any(s["kind"]=="height_stack" for s in specs.values()):
        raise ValueError("orphaned stack deformation")
    if partition and not any(s["kind"]=="partition" for s in specs.values()):
        raise ValueError("orphaned analytic partition")
    f = d["field"]
    multi = isinstance(f, dict) and "centers" in f
    optional = [k for k in (("phase_track","reciprocal_sum","texture","center_scale","upper_end","controls","invert_wave","invert_tint") if multi else ("radial_mode", "phase_track"))
                if isinstance(f, dict) and k in f]
    required = "centers time_range waveform" if multi else "center"
    _keys(f, required+" amplitude bias visible tint_interval tint" + "".join(" "+k for k in optional))
    # A fractional potential can have an authored interval extending beyond
    # [0,1]. Preserve the real endpoints instead of clamping the band width.
    v = _vec(f["visible"], 2, -16, 16)
    t = _vec(f["tint_interval"], 2, -16, 16)
    if not v[0] <= t[0] <= t[1] <= v[1] or v[0] == v[1]:
        raise ValueError("invalid fractional coverage/tint intervals")
    mode = f.get("radial_mode", "reciprocal")
    if mode not in ("reciprocal", "distance"):
        raise ValueError("invalid analytic radial mode")
    phase = f.get("phase_track", [])
    if not isinstance(phase, list) or ("phase_track" in f and len(phase)<2):
        raise ValueError("phase track needs ordered endpoint keys")
    ticks, offsets = [], []
    for key in phase:
        _keys(key, "tick offset")
        tick = key["tick"]
        if type(tick) is not int or not 0<=tick<=scene.duration_ticks or (ticks and tick<=ticks[-1]):
            raise ValueError("phase track ticks must increase within the scene")
        ticks.append(tick)
        offsets.append(_number(key["offset"], -16, 16))
    if ticks and (ticks[0]!=0 or ticks[-1]!=scene.duration_ticks):
        raise ValueError("phase track must span the scene")
    centers = []
    time_range, waveform = (0.,1.), "fractional"
    if multi:
        time_range = _vec(f["time_range"],2)
        waveform = f["waveform"]
        if time_range[0]>time_range[1] or waveform not in ("fractional","sine","half_sine"):
            raise ValueError("invalid analytic center time range or waveform")
        if not isinstance(f["centers"], list) or not f["centers"]:
            raise ValueError("analytic field requires nonempty centers")
        for index,center in enumerate(f["centers"]):
            linear=isinstance(center,dict) and "linear" in center
            _keys(center, "position strength motion"+(" linear" if linear else ""))
            drift=None
            if linear:
                linear_decl=center["linear"]
                _keys(linear_decl,"axis rate")
                axis=linear_decl["axis"]
                if type(axis) is not int or axis not in range(3):
                    raise ValueError("invalid analytic linear center axis")
                drift=(axis,_number(linear_decl["rate"]))
            if not isinstance(center["motion"], list):
                raise ValueError("analytic center motion must be a list")
            motion = []
            for h in center["motion"]:
                _keys(h, "axis amplitude cycles phase_turns")
                if type(h["axis"]) is not int or h["axis"] not in range(3):
                    raise ValueError("invalid analytic motion axis")
                motion.append(dict(axis=h["axis"], amplitude=_number(h["amplitude"]),
                                   cycles=_number(h["cycles"]), phase_turns=_number(h["phase_turns"])))
            centers.append(dict(position=_vec(center["position"],3),
                                strength=_number(center["strength"]), motion=tuple(motion),linear=drift))
    field = dict(center=(0.,0.,0.) if multi else _vec(f["center"],3),
                 centers=tuple(centers), time_range=time_range, waveform=waveform,
                 amplitude=_number(f["amplitude"]),
                 bias=_vec(f["bias"],2), visible=v, tint_interval=t, tint=_vec(f["tint"],3,0,1),
                 radial_mode=mode, phase_ticks=tuple(ticks), phase_offsets=tuple(offsets))
    center_scale=_vec(f["center_scale"],2,0,1) if "center_scale" in f else None
    aperture=None
    if "upper_end" in f:
        # Keep the lower endpoint anchored and the strict tint follows the
        # upper edge. Canonicalize the opted-in comparison window, not any
        # historical field or window. A noncollapsed width and final values
        # are required on the whole interpolated interval.
        a,b,c=map(_float32,(v[0],v[1],_number(f["upper_end"],-16,16)))
        width=_float32(t[1]-t[0])
        max_ulp=max(_f32_down_gap(b),_f32_down_gap(c))
        if (waveform!="fractional" or ticks or t[1]!=v[1] or width<=max_ulp*.5
                or not a<min(b,c) or _float32(min(b,c)-width)<a):
            raise ValueError("analytic upper_end requires a fixed lower bound and a noncollapsed attached tint band")
        slope=_float32((c-b)/scene.duration_ticks)
        if b!=c and not slope:
            raise ValueError("analytic upper_end slope collapses in binary32")
        aperture=(a,b,c,width,slope)
    controls=curves.parse(f.get("controls",{}))
    for flag in ("invert_wave","invert_tint"):
        if type(f.get(flag,False)) is not bool:
            raise ValueError("invalid slice polarity")
    field.update(controls=controls,invert_wave=f.get("invert_wave",False),invert_tint=f.get("invert_tint",False))
    texture=f.get("texture")
    if "texture" in f:
        space=texture.get("coordinates","world_xy")
        if space not in ("world_xy","model_xy","model_triplanar"):
            raise ValueError("unknown field texture coordinates")
        _keys(texture,"map uv_scale amplitude"+(" coordinates" if "coordinates" in texture else "")+(" rotation" if "rotation" in texture else ""))
        texture=dict(rotation=_vec(texture.get("rotation",[0,0,0]),3),coordinates=space,map=film_heightfield.ScalarMap(texture["map"]),uv_scale=_vec(texture["uv_scale"],2),
                     amplitude=_vec(texture["amplitude"],2))
    reciprocal=f.get("reciprocal_sum",False)
    if type(reciprocal) is not bool:
        raise ValueError("reciprocal_sum must be boolean")
    field.update(texture=texture,reciprocal_sum=reciprocal,center_scale=center_scale,aperture=aperture)
    if layer_blend and (not controls or any(s["kind"] not in ("stack","shell") or not s["masked"] for s in specs.values())):
        raise ValueError("layer blend requires masked planar surfaces")
    lights = []
    if not isinstance(d["lights"], list):
        raise ValueError("analytic surface lights must be a list")
    for light in d["lights"]:
        if not isinstance(light, dict):
            raise ValueError("invalid analytic surface light")
        kind = light.get("kind")
        if kind == "point":
            _keys(light, "kind position range front middle back"+(" motion_x" if "motion_x" in light else ""))
            item = dict(kind=kind, position=_vec(light["position"],3),
                        range=_number(light["range"],1e-6))
        elif kind == "directional":
            _keys(light, "kind toward front middle back")
            direction = _unit(_vec(light["toward"],3))
            if not any(direction):
                raise ValueError("zero directional light")
            item = dict(kind=kind, toward=direction)
        else:
            raise ValueError("unsupported analytic surface light")
        if "motion_x" in light:item["motion_x"]=_vec(light["motion_x"],3)
        lights.append(dict(item, **{c:_vec(light[c],3,0,16) for c in ("front","middle","back")}))
    fog = None
    if "fog" in d:
        raw = d["fog"]
        _keys(raw, "near range density color")
        fog = dict(near=_number(raw["near"],0), range=_number(raw["range"],.001),
                   density=_number(raw["density"],0,1), color=_vec(raw["color"],3,0,1))
    from film_surface_screen import compile_screen
    return dict(layer_blend=layer_blend,objects=specs, deformation=deformation, partition=partition, field=field, lights=lights, ambient=_vec(d["ambient"],3,0,16),
                fog=fog, duration=scene.duration_ticks, camera_reference=reference,
                partition_reflect_x=partition_reflect_x,
                screen=compile_screen(d["screen"]) if "screen" in d else None)


def _float32(value):
    try:
        result,=struct.unpack("<f",struct.pack("<f",value))
    except OverflowError:
        return math.copysign(math.inf,value)
    return 0. if abs(result)<2**-126 else result


def _f32_down_gap(value):
    if not value:
        return 2**-149
    bits,=struct.unpack("<I",struct.pack("<f",value))
    below,=struct.unpack("<f",struct.pack("<I",bits+(1 if value<0 else -1)))
    return value-below


def _window(config,tick):
    lower,first,last,width,slope=config["field"]["aperture"]
    if tick<=0:
        upper=first
    elif tick>=config["duration"]:
        upper=last
    else:
        upper=max(min(first,last),min(max(first,last),
                    _float32(first+_float32(_float32(tick)*slope))))
    return lower,_float32(upper-width),upper


def phase_at(field, tick):
    ticks, offsets = field["phase_ticks"], field["phase_offsets"]
    if not ticks:
        return 0.
    if tick<=ticks[0]:
        return offsets[0]
    if tick>=ticks[-1]:
        return offsets[-1]
    hi=bisect_right(ticks,tick)
    lo=hi-1
    alpha=(tick-ticks[lo])/(ticks[hi]-ticks[lo])
    return offsets[lo]+(offsets[hi]-offsets[lo])*alpha


def field_value(config, tick, point, local=None, normal=None):
    """Evaluate the authored world-space potential; None means singular."""
    f = config["field"]
    u = min(1., max(0., tick/config["duration"]))
    if f["centers"]:
        a,b = f["time_range"]
        t = a+(b-a)*u
        potential = 0.
        center_scale=f["center_scale"]
        factor=center_scale[0]+(center_scale[1]-center_scale[0])*u if center_scale else None
        for index,center in enumerate(f["centers"]):
            position = list(center["position"])
            if center["linear"] is not None:
                axis,rate=center["linear"]
                position[axis]+=rate*t
            for h in center["motion"]:
                position[h["axis"]] += h["amplitude"]*math.sin(math.tau*(h["cycles"]*t+h["phase_turns"]))
            if factor is not None:
                position=[x*factor for x in position]
            radius = math.dist(position, point)
            # Even a zero-strength coincident source has undefined 0/0.
            if radius == 0:
                return None
            strength=f["controls"].get(f"strength{index}")
            potential += (curves.value(strength,u) if strength else center["strength"])/radius
        if f["reciprocal_sum"]:
            if potential==0:return None
            potential=1/potential
        radial = f["amplitude"]*potential
    else:
        radius = math.dist(f["center"], point)
        if radius == 0:
            return None
        radial = f["amplitude"]*radius if f["radial_mode"]=="distance" else f["amplitude"]/radius
    value = radial + f["bias"][0] + (f["bias"][1]-f["bias"][0])*u
    if bias:=f["controls"].get("bias"):
        value=radial+curves.value(bias,u)
    texture=f["texture"]
    if texture:
        x,y=texture["uv_scale"]
        a,b=texture["amplitude"]
        p=local if local is not None and texture["coordinates"]!="world_xy" else point
        sample=texture["map"].sample
        if any(texture["rotation"]):
            # Source matrix is in left-handed model space. Reflect X before its Euler rotation.
            px,py,pz=-p[0],p[1],p[2]
            ax,ay,az=[v*math.tau for v in texture["rotation"]]
            cy,sy=math.cos(ay),math.sin(ay)
            py,pz=py*math.cos(ax)-pz*math.sin(ax),py*math.sin(ax)+pz*math.cos(ax)
            px,pz=px*cy+pz*sy,-px*sy+pz*cy
            px,py=px*math.cos(az)-py*math.sin(az),px*math.sin(az)+py*math.cos(az)
            p=(-px,py,pz)
        red=sample(p[0]*x,p[1]*y)
        if texture["coordinates"]=="model_triplanar":
            nx,ny,nz=normal or (0,0,1)
            red=(red*nz*nz + sample(p[1]*y,p[2]*y)*nx*nx + sample(p[0]*x,p[2]*y)*ny*ny)/(nx*nx+ny*ny+nz*nz)
        amp=f["controls"].get("texture_gain")
        value+=red*(curves.value(amp,u) if amp else a+(b-a)*u)
    if not math.isfinite(value):
        return None
    if f["waveform"] in ("sine","half_sine"):
        wave=math.sin(math.tau*value)
        if f["waveform"]=="half_sine":wave=max(0.,wave)
        return 1-wave if f["invert_wave"] else wave
    if f["aperture"]:
        value=_float32(value)
        if not math.isfinite(value):
            return None
        return _float32(value-math.floor(value))
    return value-math.floor(value)


def coverage(config, tick, point, local=None, normal=None):
    """Return (visible,tinted). Undefined singular samples are rejected."""
    f = config["field"]
    value = field_value(config,tick,point,local,normal)
    if value is None:
        return False, False
    if f["controls"]:
        u=tick/config["duration"]
        limits=(*f["visible"],*f["tint_interval"])
        lo,hi,col0,col1=[curves.value(f["controls"][k],u) if k in f["controls"] else v for k,v in
                         zip(("lower","upper","tint_low","tint_high"),limits)]
        return lo<=value<=hi, (col0<value<col1) != f["invert_tint"]
    if f["aperture"]:
        lower,tint_lower,upper=_window(config,tick)
        phase=_float32(value)
        return lower<=phase<=upper, tint_lower<phase<upper
    if f["phase_ticks"]:
        phase=phase_at(f,tick)
        return f["visible"][0]+phase <= value <= f["visible"][1]+phase, f["tint_interval"][0]+phase < value < f["tint_interval"][1]+phase
    return f["visible"][0] <= value <= f["visible"][1], f["tint_interval"][0] < value < f["tint_interval"][1]


def intersect(config, spec, tick, local_origin, local_ray, origin, ray, begin, end):
    """Use world ray distance directly, even with affine object transforms.

    Reject masked/cull-failed candidates before the minimum. The loop order
    breaks exact within-object ties; the renderer applies the authored object
    tie-break independently. No marching epsilon moves an actual surface.
    """
    if spec["kind"]=="height_stack":
        return film_heightfield.intersect(config,spec,tick,local_origin,local_ray,origin,ray,begin,end,coverage)
    if spec["kind"]=="partition":
        def accepted(point,local,normal):
            return not spec["masked"] or coverage(config,tick,point,local,normal)[0]
        return film_partition.intersect(config["partition"],local_origin,local_ray,origin,ray,begin,end,accepted,
                                        reflect_x=config["partition_reflect_x"], model_coordinates=True)
    half = spec["half"]
    if spec["kind"] == "stack":
        a = spec["axis"]
        if local_ray[a] == 0:
            return None
        order=range(spec["count"]) if local_ray[a]>0 else range(spec["count"]-1,-1,-1)
        candidates = ((a, (i-(spec["count"]-1)*.5)*spec["spacing"],
                       -1 if local_ray[a] > 0 else 1) for i in order)
    else:
        candidates = ((a, sign*half[a], sign*spec["facing"])
                      for a in range(3) for sign in (-1,1))
    best = None
    for axis, coordinate, sign in candidates:
        component = local_ray[axis]
        if component == 0 or component*sign >= 0:
            continue
        t = (coordinate-local_origin[axis])/component
        if not begin <= t < end or (best is not None and t >= best[0]):
            continue
        local = tuple(o+t*d for o,d in zip(local_origin,local_ray))
        if any(abs(local[i]) > half[i] for i in range(3) if i != axis):
            continue
        point = tuple(o+t*d for o,d in zip(origin,ray))
        normal = tuple(float(sign) if i == axis else 0. for i in range(3))
        if spec["masked"] and not coverage(config,tick,point,local,normal)[0]:
            continue
        best = (t, local, normal)
        if spec["kind"]=="stack": break # ordered by world distance
    return best


def _fog_color(config, color, camera_distance):
    fog = config["fog"]
    if fog is not None:
        if camera_distance is None or not math.isfinite(camera_distance) or camera_distance<0:
            raise ValueError("analytic fog needs finite camera distance")
        q = min(1.,max(0.,(camera_distance-fog["near"])/fog["range"]))
        amount = (2*q-q*q)*fog["density"]
        color = tuple(c*(1-amount)+v*amount for c,v in zip(color,fog["color"]))
    return tuple(min(1.,max(0.,v)) for v in color)


def shade(config, spec, tick, base, point, normal, camera_distance=None, local=None, local_normal=None):
    if spec["flat"]:
        return _fog_color(config, base[:3], camera_distance)
    if spec["masked"] and coverage(config,tick,point,local,local_normal)[1]:
        base = config["field"]["tint"]
    response = list(config["ambient"])
    for light in config["lights"]:
        if light["kind"] == "point":
            position=list(light["position"])
            if motion:=light.get("motion_x"):
                amp,freq,phase=motion;position[0]+=amp*math.sin(math.tau*(freq*tick/config["duration"]+phase))
            delta = tuple(a-b for a,b in zip(position,point))
            distance = math.hypot(*delta)
            if distance == 0:
                continue
            attenuation = max(0., 1.-distance/light["range"])
            toward = tuple(x/distance for x in delta)
        else:
            attenuation, toward = 1., light["toward"]
        cosine = sum(a*b for a,b in zip(normal,toward))
        for c in range(3):
            response[c] += attenuation*(max(0.,cosine)*light["front"][c]
                + max(0.,1.-abs(cosine))*light["middle"][c]
                + max(0.,-cosine)*light["back"][c])
    return _fog_color(config, tuple(base[c]*response[c] for c in range(3)), camera_distance)


def admit_work(config, workload, rendering, policy, *, composition_output=False):
    if config is None:
        return workload
    candidates = sum(x["count"] for x in config["objects"].values())
    # Conservative weight includes local intersections, coverage and lighting.
    weight = 32*candidates + 32*len(config["lights"])
    if config["camera_reference"]=="right":
        # Camera preparation adds two normalizations and one cross product.
        # Charge a full per-pixel allowance although preparation is shared.
        weight+=32
    deformation=config.get("deformation")
    if deformation:
        cells=deformation["cells"]
        # At most 2*cells+1 projected cells, two sides and two triangles.
        weight+=sum((2*cells+1)*2*(64+2*s["count"]*32)
                    for s in config["objects"].values() if s["kind"]=="height_stack")
    centers=config["field"]["centers"]
    linear_cost=4*sum(c["linear"] is not None for c in centers)
    weight+=candidates*(32*len(centers)+16*sum(len(c["motion"]) for c in centers))
    # One scalar multiply/add; charge it for every possible coverage test
    # (including displaced candidates), plus the final shaded sample.
    evaluations=sum(s["count"] * ((2*deformation["cells"]+1)*4 if s["kind"]=="height_stack" else 1)
                    for s in config["objects"].values() if s["masked"]) if linear_cost else 0
    controls=linear_cost*(evaluations+1)
    if config["field"]["center_scale"] or config["field"]["aperture"]:
        extra=(8+8*len(centers) if config["field"]["center_scale"] else 0)+(
            40 if config["field"]["aperture"] else 0)
        # Each candidate may sample coverage; a displaced stack tests every
        # layer in both triangles of each crossed cell and on both sides.
        evaluations=sum(s["count"] * ((2*deformation["cells"]+1)*4 if s["kind"]=="height_stack" else 1)
                        for s in config["objects"].values() if s["masked"])
        controls+=extra*(evaluations+1)  # and material tint at the shaded winner
    if deformation and deformation["falling"]:
        controls+=16*sum(s["kind"]=="height_stack" for s in config["objects"].values())
    # Charge each interpolated field channel and each extra planar lookup.
    field=config["field"]
    animated_cost=sum(12 if len(values)>1 else 1 for values in field["controls"].values())
    if field["texture"] and field["texture"]["coordinates"]=="model_triplanar":
        animated_cost+=176
    if animated_cost:
        ordinary=sum(s["count"]*((2*deformation["cells"]+1)*4 if s["kind"]=="height_stack" else 1)
                     for s in config["objects"].values() if s["masked"] and s["kind"]!="partition")
        controls+=animated_cost*(ordinary+1)
    partition=config["partition"]
    summary={}
    if partition:
        # Up to one finite crossing per node and a front box face per
        # tile. All copies count, including a ray lying on an exact seam.
        point_cost=animated_cost+32+32*len(centers)+16*sum(len(c["motion"]) for c in centers)+linear_cost
        field=config["field"]
        point_cost+=8+8*len(centers) if field["center_scale"] else 0
        point_cost+=40 if field["aperture"] else 0
        point_cost+=8*len(field["phase_ticks"]).bit_length()+8 if field["phase_ticks"] else 0
        point_cost+=80 if field["texture"] else 0
        per_tile=(film_partition.TILE_WORK+len(partition.planes)*film_partition.TRAVERSAL_WORK
                  +(8 if config["partition_reflect_x"] else 0))
        partition_work=sum(12+partition.replica_count*(per_tile+
            ((1+len(partition.planes))*point_cost if s["masked"] else 0))
            for s in config["objects"].values() if s["kind"]=="partition")
        weight+=partition_work
        # The native table bytes are already included in scene_table_bytes.
        summary=dict(analytic_partition_records=len(partition.planes),analytic_partition_stack=partition.stack+1,
                     analytic_partition_table_bytes=partition.table_bytes,analytic_partition_work=partition_work)
    if config["layer_blend"]:
        weight+=candidates*(256+64*len(config["lights"])+animated_cost)+weight
    weight+=controls
    if config["fog"] is not None:
        weight+=32
    key_count=len(config["field"]["phase_ticks"])
    if key_count:
        weight+=key_count+candidates*(8*key_count.bit_length()+8)
    extra={"analytic_surface_control_work":controls} if controls else {}
    if config["screen"] is not None:
        from film_surface_screen import scratch_bytes,entry_groups
        import nwp_package as nwp
        width,height=workload["raster"]
        depth=bool(config["screen"]["depth_of_field"])
        scratch=scratch_bytes(width,height,depth)
        size=workload["prepared_scene_bytes"]+scratch
        # Prepared scene data is already bounded separately. For the private
        # higher-raster composition path, permit only its calculated screen
        # banks. The native whole-film wire independently proves the exact sum.
        limit = nwp.MAX_BUFFER_BYTES + (scratch if composition_output else 0)
        if size>limit:
            raise ValueError("analytic surface screen scratch exceeds package buffer limit")
        extra.update(prepared_scene_bytes=size,analytic_screen_scratch_bytes=scratch)
        weight+=256+config["screen"]["ssao"]["samples"]*16
        if depth:
            # The independent quarter-depth pass performs one real scene
            # ray per output texel. Its per-ray work is bounded by the same
            # admitted primary trace. Count its dispatch separately as
            # well as the bounded depth-dependent filter work.
            groups=entry_groups("FilmSurfaceDofDepth",width,height)
            additional=math.prod(groups)*64
            steps=workload["dispatch_groups"]
            primary=math.prod(steps)*64
            if primary+additional>policy(rendering)["max_dispatch_samples"]:
                raise ValueError("analytic depth of field exceeds dispatch shading sample budget")
            weight+=2304
            extra.update(depth_of_field_depth_samples=additional,depth_of_field_filter_work=2304)
    required = workload["work_units"] + weight
    if required > policy(rendering)["max_pixel_iterations"]:
        raise ValueError("analytic surface candidates exceed configured per-pixel iteration budget")
    return dict(workload, work_units=required, analytic_surface_candidates=candidates,
                analytic_surface_lights=len(config["lights"]),**summary,**extra)


def _replace(source, old, new):
    if source.count(old) != 1:
        raise ValueError("analytic film specialization anchor changed: "+old[:80])
    return source.replace(old,new)


def specialize(source, config, literal, entry_point):
    """Lower the opt-in geometry into the existing Common/DXR trace function.

    All existing generated shaders are unchanged when the feature is absent.
    The immutable scene table and prepared-frame ABI are reused verbatim.
    """
    if config is None:
        return source
    f = config["field"]
    constants = [
        f"#define SURFACE_CENTER {literal(f['center'])}",
        f"#define SURFACE_AMP {literal(f['amplitude'])}",
        f"#define SURFACE_BIAS {literal(f['bias'])}",
        f"#define SURFACE_VISIBLE {literal(f['visible'])}",
        f"#define SURFACE_TINT_INTERVAL {literal(f['tint_interval'])}",
        f"#define SURFACE_TINT {literal(f['tint'])}",
        f"#define SURFACE_AMBIENT {literal(config['ambient'])}",
    ]
    if f["radial_mode"]=="distance":
        constants.append("#define SURFACE_RADIAL_DISTANCE 1")
    if f["centers"]:
        constants.append("#define SURFACE_MULTICENTER 1")
        if f["waveform"] in ("sine","half_sine"):
            constants.append("#define SURFACE_WAVE_SINE 1")
        a,b=f["time_range"]
        code=["bool surfacePotential(float3 p,uint tick,out float value){",
              "value=0;",
              f"float localTime=lerp({literal(a)},{literal(b)},saturate(float(tick)/FILM_DURATION_TICKS));"]
        constants.extend(curves.shader("slice_"+k,v,literal) for k,v in f["controls"].items())
        for index,center in enumerate(f["centers"]):
            code.append("{float3 center="+literal(center["position"])+";")
            if center["linear"] is not None:
                axis,rate=center["linear"]
                code.append(f"center.{'xyz'[axis]}+={literal(rate)}*localTime;")
            for h in center["motion"]:
                axis="xyz"[h["axis"]]
                code.append(f"center.{axis}+={literal(h['amplitude'])}*sin(6.283185307179586*({literal(h['cycles'])}*localTime+{literal(h['phase_turns'])}));")
            if f["center_scale"]:
                start,end=f["center_scale"]
                code.append(f"center*=lerp({literal(start)},{literal(end)},saturate(float(tick)/FILM_DURATION_TICKS));")
            strength=f"slice_strength{index}(tick)" if f"strength{index}" in f["controls"] else literal(center["strength"])
            code.append(f"float r=length(p-center);if(r==0)return false;value+={strength}/r;}}")
        if f["reciprocal_sum"]:
            code.append("if(value==0)return false;value=1/value;")
        code.append("return isfinite(value);}")
        constants.extend(code)
    if config["fog"] is not None:
        fog=config["fog"]
        constants.extend(["#define SURFACE_FOG 1",
                          "float3 surfaceFog(float3 color,float distance){",
                          f"float q=saturate((distance-{literal(fog['near'])})/{literal(fog['range'])});",
                          f"float amount=(2*q-q*q)*{literal(fog['density'])};",
                          f"return saturate(color*(1-amount)+{literal(fog['color'])}*amount);}}"])
    if f["phase_ticks"]:
        count=len(f["phase_ticks"])
        constants.append(f"#define SURFACE_PHASE_KEYS {count}")
        constants.append("static const uint surfacePhaseTicks[SURFACE_PHASE_KEYS]={"+",".join(str(t)+"u" for t in f["phase_ticks"])+"};")
        constants.append("static const float surfacePhaseOffsets[SURFACE_PHASE_KEYS]={"+",".join(literal(x) for x in f["phase_offsets"])+"};")
    if any(film_heightfield.scalar_maps(config)):
        loader=film_heightfield.SCALAR_MAP_HLSL
        if config["partition"]:
            loader=_replace(loader,"if(word(4)!=2u)","if(word(4)!=3u)")
        constants.append(loader)
    if f["texture"]:
        tex=f["texture"]
        constants.extend([tex["map"].shader("fieldMap",0),"#define SURFACE_TEXTURE 1",
                          "#define FIELD_UV "+literal(tex["uv_scale"]),
                          "#define FIELD_TEX_AMP "+literal(tex["amplitude"])])
    deform=config.get("deformation")
    if deform:
        constants.extend([deform["map"].shader("heightMap",1), "#define HEIGHT_CELLS "+str(deform["cells"])])
        for key, macro in (("size","SIZE"),("time_range","TIME"),("rotation_turns","TURNS"),
                           ("uv_scale","UV_SCALE"),("gain","GAIN")):
            constants.append("#define HEIGHT_"+macro+" "+literal(deform[key]))
    cases = []
    for i, spec in enumerate(config["objects"].values()):
        kind={"stack":0,"shell":1,"height_stack":2,"partition":3}[spec["kind"]]
        cases.append(f"case {i}u: s.kind={kind}u;"
                     f"s.axis={spec['axis']}u;s.count={spec['count']}u;"
                     f"s.spacing={literal(spec['spacing'])};s.halfSize={literal(spec['half'])};"
                     f"s.facing={spec['facing']};s.masked={str(spec['masked']).lower()};"
                     f"s.flat={str(spec['flat']).lower()};break;")
    definitions = "\n".join(constants) + """
struct SurfaceSpec { uint kind,axis,count; float spacing; float3 halfSize; int facing; bool masked,flat; };
SurfaceSpec surfaceSpec(uint i) { SurfaceSpec s=(SurfaceSpec)0; switch(i) {
""" + "\n".join(cases) + "\n} return s; }\n"
    lights = []
    for l in config["lights"]:
        if l["kind"] == "point":
            position=literal(l["position"])
            if motion:=l.get("motion_x"):
                amp,freq,phase=map(literal,motion);position+=f"+float3(({amp})*sin(6.28318530718*(({freq})*actionAt(t)/FILM_DURATION_TICKS+({phase}))),0,0)"
            setup = (f"float3 delta={position}-hit.position;"
                     f"float distance=length(delta);float attenuation=distance>0?saturate(1-distance/{literal(l['range'])}):0;"
                     "float3 toward=distance>0?delta/distance:float3(0,0,0);")
        else:
            setup = f"float3 toward={literal(l['toward'])};float attenuation=1;"
        lights.append("{"+setup+"float cosine=dot(hit.normal,toward);response+=attenuation*("
                      f"saturate(cosine)*{literal(l['front'])}+saturate(1-abs(cosine))*{literal(l['middle'])}"
                      f"+saturate(-cosine)*{literal(l['back'])});"+"}")
    defs = definitions + Path(__file__).resolve().parents[1].joinpath("shaders/nw13/film_surfaces.hlsl").read_text(encoding="utf-8")
    if part:=config["partition"]:
        defs=_replace(defs,"bool traceObject(ObjectFrame pose",
                      film_partition.emit(part,literal,reflect_x=config["partition_reflect_x"])
                      +"\nbool traceObject(ObjectFrame pose")
        defs=_replace(defs,"    uint tick=actionAt(min(presentationTick,(uint)FILM_DURATION_TICKS));",
                      "    uint tick=actionAt(min(presentationTick,(uint)FILM_DURATION_TICKS));\n"
                      "    if(s.kind==3)return tracePartition(pose,s,i,tick,origin,ray,localOrigin,localRay,begin,rayEnd,hit);")
    if f["aperture"]:
        lower,first,last,width,slope=map(literal,f["aperture"])
        # Modify only the opted-in emitter, leaving all older generated HLSL
        # untouched (including preprocessor text and line endings).
        defs=_replace(defs,"    tinted=value>SURFACE_TINT_INTERVAL.x && value<SURFACE_TINT_INTERVAL.y;\n"
                           "    return value>=SURFACE_VISIBLE.x && value<=SURFACE_VISIBLE.y;",
                      f"""    precise float advance=surfaceApertureFlush(float(tick)*({slope}));
    precise float interior=surfaceApertureFlush(({first})+advance);
    precise float upper=tick>=FILM_DURATION_TICKS?({last}):clamp(interior,min({first},{last}),max({first},{last}));
    precise float tintLower=surfaceApertureFlush(upper-({width}));
    value=surfaceApertureFlush(value);
    tinted=value>tintLower && value<upper;
    return value>=({lower}) && value<=upper;""")
        defs=_replace(defs,"bool surfaceCoverage(float3 p,uint tick,out bool tinted) {",
                      "float surfaceApertureFlush(float v){return (asuint(v)&0x7f800000u)==0u?0.0:v;}\n"
                      "bool surfaceCoverage(float3 p,uint tick,out bool tinted) {")
        defs=_replace(defs,"    value=frac(value);",
                      "    precise float finite=surfaceApertureFlush(value);\n"
                      "    precise float wrapped=finite-floor(finite);\n"
                      "    value=surfaceApertureFlush(wrapped);")
    if deform:
        height_shader=Path(__file__).resolve().parents[1]/"shaders/nw13/film_heightfield.hlsl"
        height_source=height_shader.read_text(encoding="utf-8")
        if deform.get("gain_curve"):
            height_source=curves.shader("heightGain",deform["gain_curve"],literal)+"\n"+height_source
            height_source=height_source.replace("float gain=facing*HEIGHT_GAIN*time*time;","float gain=facing*heightGain(tick);")
            height_source=height_source.replace("float4 basis,float gain)","float4 basis,float gain,float offset)")
            height_source=height_source.replace("dot(uv,basis.xy)","dot(uv,basis.xy)+offset")
            height_source=height_source.replace(",basis,gain)",",basis,gain,time*"+literal(deform["uv_drift"])+")")
        if deform["falling"]:
            height_source=_replace(height_source,"float gain=facing*HEIGHT_GAIN*time*time;",
                                  "float gain=facing*HEIGHT_GAIN*(1.0-time*time);")
        defs=_replace(defs,"// @heightfield",height_source)
    if f["controls"]:
        # At a candidate the coordinates and face normal are still in mesh space.
        defs=defs.replace("surfaceCoverage(float3 p,uint tick", "surfaceCoverage(float3 p,float3 local,float3 n,uint tick")
        defs=defs.replace("surfaceCoverage(worldHit,tick,tinted))return;", "surfaceCoverage(worldHit,localOrigin+t*localRay,normal,tick,tinted))return;")
        defs=defs.replace("surfaceCoverage(worldHit,tick,tinted))continue;", "surfaceCoverage(worldHit,local,axis==0?float3(1,0,0):axis==1?float3(0,1,0):float3(0,0,1),tick,tinted))continue;")
        defs=defs.replace("surfaceCoverage(p,tick,tinted)", "surfaceCoverage(p,localOrigin+t*localRay,s.axis==0?float3(1,0,0):s.axis==1?float3(0,1,0):float3(0,0,1),tick,tinted)")
        # Retain the winning tint alongside the winning distance on both paths.
        source=source.replace("normal, localHit; uint objectId;", "normal, localHit; uint objectId; uint sliceTint;")
        defs=defs.replace("hit.distance=t;", "hit.sliceTint=tinted?1u:0u;hit.distance=t;").replace("hit.distance=distance;", "hit.sliceTint=tinted?1u:0u;hit.distance=distance;").replace("bool tinted;", "bool tinted=false;")
        if f["texture"]:
            space=f["texture"]["coordinates"]
            if space!="world_xy":
                if any(f["texture"]["rotation"]):
                    turns=f["texture"]["rotation"]
                    statements=["local.x=-local.x;"]
                    for axes,angle in zip(("yz","zx","xy"),turns):
                        co=literal(math.cos(math.tau*angle));si=literal(math.sin(math.tau*angle))
                        statements.append(f"local.{axes}=float2(local.{axes[0]}*({co})-local.{axes[1]}*({si}),local.{axes[0]}*({si})+local.{axes[1]}*({co}));")
                    statements.append("local.x=-local.x;")
                    defs=defs.replace("    value+=fieldMapSample","    "+"".join(statements)+"\n    value+=fieldMapSample")
                sample="fieldMapSample(local.xy*FIELD_UV)"
                if space=="model_triplanar":
                    sample="("+sample+"*n.z*n.z+fieldMapSample(local.yz*FIELD_UV.yy)*n.x*n.x+fieldMapSample(local.xz*FIELD_UV)*n.y*n.y)/dot(n,n)"
                defs=defs.replace("fieldMapSample(p.xy*FIELD_UV)",sample)
        for key,expr in (("bias","lerp(SURFACE_BIAS.x,SURFACE_BIAS.y,saturate(float(tick)/FILM_DURATION_TICKS))"),
                         ("texture_gain","lerp(FIELD_TEX_AMP.x,FIELD_TEX_AMP.y,saturate(float(tick)/FILM_DURATION_TICKS))"),
                         ("lower","SURFACE_VISIBLE.x"),("upper","SURFACE_VISIBLE.y"),
                         ("tint_low","SURFACE_TINT_INTERVAL.x"),("tint_high","SURFACE_TINT_INTERVAL.y")):
            if key in f["controls"]:defs=defs.replace(expr,"slice_"+key+"(tick)")
        wave="sin(6.283185307179586*value)"
        if f["waveform"]=="half_sine":wave="saturate("+wave+")"
        if f["invert_wave"]:wave="1-"+wave
        defs=defs.replace("value=sin(6.283185307179586*value);","value="+wave+";")
        if f["invert_tint"]:defs=defs.replace("return value>=", "tinted=!tinted;return value>=")
    a,b = source.index("bool traceObject("),source.index("bool trace(", source.index("bool traceObject("))
    source = source[:a]+defs+"\n"+source[b:]
    a=source.index("    uint i=hit.objectId;\n    ObjectFrame pose=FILM_OBJECT(i);")
    b=source.index("\nfloat3 miss(",a)
    source=source[:a]+"    return true;\n}\n"+source[b:]
    a=source.index("float3 miss(")
    b=source.index("float3 sceneSample(",a)
    source=source[:a]+"""float3 miss(float3 ray) { return MISS_RADIANCE; }
float3 direct(FILM_OBJECT_PARAM Hit hit,float3 ray,uint t,uint stateBase) {
    SurfaceSpec s=surfaceSpec(hit.objectId);
    float3 base=materialAt(hit.objectId).base;
    if(s.flat)return base;
    bool tinted=false;
    if(s.masked)surfaceCoverage(hit.position,actionAt(t),tinted);
    if(tinted)base=SURFACE_TINT;
    float3 response=SURFACE_AMBIENT;
"""+"\n".join(lights)+"\n    return saturate(base*response);\n}\n"+source[b:]
    if f["controls"]:
        source=source.replace("if(s.masked)surfaceCoverage(hit.position,actionAt(t),tinted);","tinted=(hit.sliceTint!=0u);")
    if config["fog"] is not None:
        source=_replace(source,"if(s.flat)return base;",
                        "if(s.flat)return surfaceFog(base,length(hit.position-readPreparedCamera(stateBase).eye));")
        source=_replace(source,"return saturate(base*response);",
                        "return surfaceFog(base*response,length(hit.position-readPreparedCamera(stateBase).eye));")
    if config["layer_blend"]:
        source=source.replace("float3 direct(FILM_OBJECT_PARAM Hit hit,float3 ray,uint t,uint stateBase)",
                              "float3 singleSurface(FILM_OBJECT_PARAM Hit hit,float3 ray,uint t,uint stateBase)")
        layers=Path(__file__).resolve().parents[1].joinpath("shaders/nw13/film_surface_layers.hlsl").read_text()
        blend=config["layer_blend"]
        if isinstance(blend,dict):
            ids=list(config["objects"])
            order=",".join(str(ids.index(name))+"u" for name in blend["order"])
            prefix=f"static const uint drawOrder[{len(ids)}]={{{order}}};\n"
            prefix+="\n".join(curves.shader("layer_"+k,blend[k],literal) for k in ("alpha","diffuse","gain"))
            layers=prefix+"\n"+layers.replace("uint id=0;id<SURFACE_LAYER_OBJECTS;id++","uint slot=0;slot<SURFACE_LAYER_OBJECTS;slot++")
            layers=layers.replace("ObjectFrame frame=","uint id=drawOrder[slot];ObjectFrame frame=")
            layers=layers.replace("accumulated+=pixel*(1-accumulated);","accumulated=pixel*layer_diffuse(actionAt(t))+accumulated*(1-layer_alpha(actionAt(t)));")
            layers=layers.replace("return accumulated;","return accumulated*layer_gain(actionAt(t));")
        source=source.replace("float3 sceneSample(",f"#define SURFACE_LAYER_OBJECTS {len(config['objects'])}u\n"+layers+"\nfloat3 sceneSample(")
    if config["camera_reference"]=="right":
        # Reinterpret the packed axis only after evaluating the actual
        # interpolated camera pose, before prepare or the quarter-depth pass.
        source=_replace(source,
            "c.eye=lerp(prev.eye,c.eye,w);c.target=lerp(prev.target,c.target,w);\n    } return c;",
            "c.eye=lerp(prev.eye,c.eye,w);c.target=lerp(prev.target,c.target,w);\n    }\n"
            "    c.up=normalize(cross(c.up,normalize(c.target-c.eye)));\n    return c;")
    if config["screen"] is not None:
        from film_surface_screen import specialize as screen_specialize
        return screen_specialize(source,config["screen"],literal,entry_point)
    return source
