"""Deterministic SSAO and screen bloom for the analytic film surface path."""
from __future__ import annotations

import math
import random
from functools import lru_cache
from pathlib import Path

ENTRIES=("FilmSurfaceAO","FilmSurfaceAOFilter","FilmSurfaceMask","FilmSurfaceBlurFirst",
         "FilmSurfaceBlurX1","FilmSurfaceBlurY1","FilmSurfaceBlurX2","FilmSurfaceBlurY2",
         "FilmSurfaceBlurX3","FilmSurfaceBlurY3","FilmSurfaceComposite")
BASE_ORDER=("ao","bloom")
DEPTH_ORDERS=(("bloom","ao","dof"),("ao","bloom","dof"),("ao","dof","bloom"))
DOF_ENTRIES=("FilmSurfaceDofDepth","FilmSurfaceDofSeed","FilmSurfaceDofMedium",
             "FilmSurfaceDofQuarter","FilmSurfaceDofBlur","FilmSurfaceDofComposite")
STAGE_ENTRIES={"ao":ENTRIES[:2],"bloom":ENTRIES[2:],"dof":DOF_ENTRIES}
AO_PROBES=("baseline","bypass","orientation","taps")


def _orientation(x,y,scale,probe):
    if probe!="orientation":
        return (int(x/scale)%4)+4*(int(y/scale)%4)
    # A stable native-pixel hash tests the tiled orientation alone. Reuse
    # the exact direction bank; no time-varying dithering or sample change.
    h=((x*0x9e3779b9)^(y*0x85ebca6b))&0xffffffff
    h=((h^(h>>16))*0x7feb352d)&0xffffffff
    h=((h^(h>>15))*0x846ca68b)&0xffffffff
    return (h^(h>>16))&15


@lru_cache(maxsize=8)
def _ao_taps(scale,probe):
    if probe not in ("taps","production") or float(scale).is_integer():
        return tuple((round(dx*scale),round(dy*scale),max(0.,4-math.hypot(dx,dy)))
                     for dy in range(-3,4) for dx in range(-3,4))
    # Scatter each original weight to the four native pixel centers rather
    # than round its position. Merge duplicates before normal-aware loads.
    # Each destination still gets its own normal test, not a blended normal
    # or unconditionally interpolated AO across a geometric edge.
    weights={}
    for dx,dy,k in _ao_taps(1,"baseline"):
        x,y=dx*scale,dy*scale
        ix,iy=math.floor(x),math.floor(y)
        fx,fy=x-ix,y-iy
        for ox,wx in enumerate((1.-fx,fx)):
            for oy,wy in enumerate((1.-fy,fy)):
                if weight:=k*wx*wy:
                    pixel=ix+ox,iy+oy
                    weights[pixel]=weights.get(pixel,0.)+weight
    return tuple((x,y,weights[x,y]) for x,y in sorted(weights,key=lambda p:(p[1],p[0])))


def _ao_filter(x,y,extent,threshold,taps,ao,normal):
    w,h=extent
    n=normal(x,y)
    weight=total=0.
    for dx,dy,kernel in taps:
        xx,yy=max(0,min(w-1,x+dx)),max(0,min(h-1,y+dy))
        normal_weight=_sat((_dot(n,normal(xx,yy))-threshold)/(1-threshold))
        k=kernel*normal_weight
        if k:
            total+=ao(xx,yy)*k
            weight+=k
    return total/weight if weight else ao(x,y)


def _fractional_tap_source(source,scale,*,enable):
    from film_surfaces import _replace
    if float(scale).is_integer():
        return source # Same tap grid, including the identical compiled control.
    start="void FilmSurfaceAOFilter(uint3 pixel:SV_DispatchThreadID){"
    begin=source.index(start)
    stop=source.index("void FilmSurfaceMask",begin)
    body=source[begin:stop]
    taps={(x,y):k for x,y,k in _ao_taps(scale,"taps")}
    radius=max(abs(x) for x,_ in taps)
    # The kernel is mirrored and clamped at the same per-pixel image bounds.
    # Reuse one quadrant of a small compile-time table instead of up to
    # four normal/AO reads per original authored tap.
    values=",".join(f"{taps.get((x,y),0.):.9f}" for y in range(radius+1) for x in range(radius+1))
    pairs=(
        ("[loop] for(int dy=-3;dy<=3;++dy)[loop] for(int dx=-3;dx<=3;++dx){",
         f"static const float nwAoWeights[{(radius+1)**2}]={{{values}}};\n"
         f"    [loop] for(int dy=-{radius};dy<={radius};++dy)"
         f"[loop] for(int dx=-{radius};dx<={radius};++dx){{"),
        ("int2(round(float2(dx,dy)*SCREEN_REFERENCE_SCALE))","int2(dx,dy)"),
        ("float k=max(0,4-length(float2(dx,dy)))*",
         f"float k=nwAoWeights[abs(dy)*{radius+1}+abs(dx)]*"),
    )
    for rounded,fractional in pairs:
        before,after=(rounded,fractional) if enable else (fractional,rounded)
        body=_replace(body,before,after)
    return source[:begin]+body+source[stop:]


def ao_probe_source(source,scale,probe):
    """Isolate an SSAO experiment without altering the normal compiler path."""
    from film_surfaces import _replace
    if probe not in AO_PROBES:
        raise ValueError("unrecognized SSAO probe")
    if "SURFACE_AO_DISABLED 1" in source:
        raise ValueError("an SSAO probe requires an enabled authored SSAO pass")
    if probe=="taps":
        return source # Normal export uses the fractional-tap correction.
    source=_fractional_tap_source(source,scale,enable=False)
    if probe=="baseline":
        return source
    if probe=="bypass":
        return _replace(source,"#define ANALYTIC_SURFACE_SCREEN 1\n",
                        "#define ANALYTIC_SURFACE_SCREEN 1\n#define SURFACE_AO_DISABLED 1\n")
    old=("uint2 authoredPixel=uint2(float2(p)/SCREEN_REFERENCE_SCALE);"
         "float3 rv=aoRandom[(authoredPixel.x%4)+4*(authoredPixel.y%4)];" if scale!=1 else
         "float3 rv=aoRandom[(p.x%4)+4*(p.y%4)];")
    return _replace(source,old, "uint h=(p.x*0x9e3779b9u)^(p.y*0x85ebca6bu);"
        "h=(h^(h>>16))*0x7feb352du;h=(h^(h>>15))*0x846ca68bu;"
        "float3 rv=aoRandom[(h^(h>>16))&15u];")


def ordered_entries(order=BASE_ORDER):
    base=tuple(name for stage in order for name in STAGE_ENTRIES[stage])
    return (*base,"FilmSurfaceFinalize") if "dof" in order else base


def known_sequence(names):
    if names==ENTRIES:
        return False
    if any(names==ordered_entries(order) for order in DEPTH_ORDERS):
        return True
    raise ValueError("unrecognized film surface sequence")


def scratch_bytes(width,height,depth_aware=False):
    half=((width+1)//2)*((height+1)//2)
    quarter=((width+3)//4)*((height+3)//4)
    return 16*width*height+8*half+(32*half+40*quarter if depth_aware else 0)


def entry_groups(entry,width,height):
    div=4 if entry in ("FilmSurfaceDofDepth","FilmSurfaceDofQuarter","FilmSurfaceDofBlur") else (
        2 if entry=="FilmSurfaceDofMedium" else 1)
    span=div*8
    return (width+span-1)//span,(height+span-1)//span,1


def compile_screen(raw):
    from film_surfaces import _keys,_number,_vec
    depth_aware=isinstance(raw,dict) and ("depth_of_field" in raw or "order" in raw)
    _keys(raw,"ssao bloom"+(" depth_of_field order" if depth_aware else ""))
    post_order=BASE_ORDER
    depth_of_field=None
    if depth_aware:
        from film_depth_of_field import parse
        if not isinstance(raw["order"],list) or tuple(raw["order"]) not in DEPTH_ORDERS:
            raise ValueError("depth-aware film requires an admitted ordered post path")
        post_order=tuple(raw["order"])
        depth_of_field=parse(raw["depth_of_field"])
    a,b=raw["ssao"],raw["bloom"]
    ao_enabled=a is not None
    if not ao_enabled:
        # Keep the existing package dispatch/scratch ABI. These are inert
        # internal values; null explicitly disables AO in both backends.
        a=dict(minimum=0,maximum=1,radius=0,normal_threshold=0,samples=4,intensity=0,color=[0,0,0])
    fade=a.get("minimum_fade_ticks")
    _keys(a,"minimum maximum radius normal_threshold samples intensity color"+(" minimum_fade_ticks" if fade is not None else ""))
    if fade is not None and (not isinstance(fade,list) or len(fade)!=2 or
            any(type(t) is not int for t in fade) or not 0<=fade[0]<fade[1]<=0xffffffff):
        raise ValueError("invalid AO minimum fade interval")
    optional=" composition" if isinstance(b,dict) and "composition" in b else ""
    _keys(b,"highlight mask mask_amplitude mask_bias blur_radius blur_amplitude color amplitude screen"+optional)
    composition=b.get("composition","screen")
    if composition not in ("screen","add"):
        raise ValueError("invalid analytic bloom composition")
    minimum,maximum=_number(a["minimum"],0,1e3),_number(a["maximum"],1e-6,1e3)
    if maximum<=minimum or type(a["samples"]) is not int or a["samples"] not in (4,8,16):
        raise ValueError("invalid analytic screen AO samples/range")
    ao=dict(minimum=minimum,maximum=maximum,radius=_number(a["radius"],0,10),
            normal_threshold=_number(a["normal_threshold"],-1,.999999),
            samples=a["samples"],intensity=_number(a["intensity"],0,1),color=_vec(a["color"],3,0,1))
    if fade is not None:ao["minimum_fade_ticks"]=tuple(fade)
    bloom=dict(highlight=_vec(b["highlight"],3,0,1),mask=_vec(b["mask"],3,0,1),
               mask_amplitude=_number(b["mask_amplitude"],0,128),mask_bias=_number(b["mask_bias"],-1,1),
               blur_radius=_number(b["blur_radius"],1e-6,1024),blur_amplitude=_number(b["blur_amplitude"],0,128),
               color=_vec(b["color"],3,0,1),amplitude=_number(b["amplitude"],0,1024),
               screen=_vec(b["screen"],3,0,1),composition=composition)
    # Independent deterministic sample bank; no claim of legacy RNG equivalence.
    rng=random.Random(1234)
    def vector(scale):
        z=rng.uniform(-1,1); phi=rng.uniform(0,2*math.pi); r=math.sqrt(max(0,1-z*z))
        return (scale*r*math.cos(phi),scale*r*math.sin(phi),scale*z)
    return dict(ssao=ao,ao_enabled=ao_enabled,bloom=bloom,order=post_order,depth_of_field=depth_of_field,
                randoms=tuple(vector(1) for _ in range(16)),
                samples=tuple(vector(.5+.5*rng.random()) for _ in range(ao["samples"])))


def _sat(x):
    return min(1.,max(0.,x))


def _q8(x):
    return math.floor(_sat(x)*255+.5)/255


def _dot(a,b):
    return sum(x*y for x,y in zip(a,b))


def _stages(radius,height):
    r=radius*height/1080
    return min(r,4),min(max(r-4,0),8),min(max(r-12,0),48),max(r-60,0)


def specialize(source,config,literal,entry_point):
    a,b=config["ssao"],config["bloom"]
    constants={
        "AO_MINIMUM":a["minimum"],"AO_MAXIMUM":a["maximum"],"AO_RADIUS":a["radius"],
        "AO_NORMAL_THRESHOLD":a["normal_threshold"],"AO_INTENSITY":a["intensity"],"AO_COLOR":a["color"],
        "MASK_HIGHLIGHT":b["highlight"],"MASK_COLOR":b["mask"],"MASK_AMPLITUDE":b["mask_amplitude"],
        "MASK_BIAS":b["mask_bias"],"BLUR_RADIUS":b["blur_radius"],"BLUR_AMPLITUDE":b["blur_amplitude"],
        "SCREEN_BLOOM_COLOR":b["color"],"SCREEN_BLOOM_GAIN":b["amplitude"],"SCREEN_COLOR":b["screen"],
    }
    defines="#define ANALYTIC_SURFACE_SCREEN 1\n"+"\n".join(f"#define {k} {literal(v)}" for k,v in constants.items())
    if fade:=a.get("minimum_fade_ticks"):
        defines+="\n#undef AO_MINIMUM\n#define AO_MINIMUM lerp("+literal(a["minimum"])+","+literal(a["maximum"])+f",smoothstep({fade[0]}.0,{fade[1]}.0,float(presentationTick)))\n"
    defines+=f"\n#define AO_SAMPLES {a['samples']}\n"
    if not config["ao_enabled"]:
        defines+="#define SURFACE_AO_DISABLED 1\n"
    if b["composition"]=="add":
        defines+="#define SURFACE_BLOOM_ADD 1\n"
    defines+="static const float3 aoRandom[16]={"+",".join(literal(v) for v in config["randoms"])+"};\n"
    defines+="static const float3 aoDirections[AO_SAMPLES]={"+",".join(literal(v) for v in config["samples"])+"};\n"
    templates=Path(__file__).resolve().parents[1]/"shaders/nw13"
    shader=(templates/"film_surface_screen.hlsl").read_text(encoding="utf-8")
    start=source.index("float3 sceneSample(")
    primary=source.index("[numthreads(GROUP_X,GROUP_Y,1)]\nvoid "+entry_point+"(",start)
    end=source.index("    int2 corner=",primary)
    # Preserve the group-local camera, BVH and object-cache setup/barriers.
    setup=source[primary:end]
    declarations,body=shader.split("// PRIMARY BODY\n")
    reference_scale=config.get("reference_scale",1)
    if reference_scale != 1:
        from film_surfaces import _replace
        defines+="#define SCREEN_REFERENCE_SCALE "+literal(reference_scale)+"\n"
        declarations=_replace(declarations, "float3 rv=aoRandom[(p.x%4)+4*(p.y%4)];",
            "uint2 authoredPixel=uint2(float2(p)/SCREEN_REFERENCE_SCALE);"
            "float3 rv=aoRandom[(authoredPixel.x%4)+4*(authoredPixel.y%4)];")
        declarations=_replace(declarations, "clamp(int2(p)+int2(dx,dy),",
            "clamp(int2(p)+int2(round(float2(dx,dy)*SCREEN_REFERENCE_SCALE)),")
        if config["ao_enabled"]:
            declarations=_fractional_tap_source(declarations,reference_scale,enable=True)
    depth_source=""
    if profile:=config["depth_of_field"]:
        from film_depth_of_field import kernel
        medium=kernel(profile.medium_radius*.5)
        large=kernel(profile.large_radius*.25)
        # Pad both arrays, since an optimized dynamic selector in the
        # shared sampler may be evaluated before selecting the tap bank.
        taps=max(len(medium),len(large))
        definitions={"DOF_FOCAL":literal(profile.focal_depth),"DOF_FOCUS":literal(profile.focus_range),
                     "DOF_UNFOCUS":literal(profile.unfocus_range),"DOF_MEDIUM_TAPS":str(len(medium))+"u",
                     "DOF_LARGE_TAPS":str(len(large))+"u"}
        defines+="".join("#define "+k+" "+v+"\n" for k,v in definitions.items())
        def array(name,values):
            vectors=[literal((x*reference_scale,y*reference_scale,w,float(c))) for x,y,w,c in values]
            vectors.extend(["float4(0,0,0,0)"]*(taps-len(vectors)))
            return f"static const float4 {name}[{taps}]={{"+",".join(vectors)+"};\n"
        defines+=array("dofMedium",medium)+array("dofLarge",large)
        # Depth remains live through ordered Bloom and AO until the
        # dedicated finalization pass writes the presentation alpha.
        from film_surfaces import _replace
        declarations=_replace(declarations,"float3 a=screenRead(p).rgb*SCREEN_COLOR,b=glow*SCREEN_BLOOM_COLOR*SCREEN_BLOOM_GAIN;",
                              "float4 source=screenRead(p);float3 a=source.rgb*SCREEN_COLOR,b=glow*SCREEN_BLOOM_COLOR*SCREEN_BLOOM_GAIN;")
        declarations=_replace(declarations,"float4(saturate(a+b),1)","float4(saturate(a+b),source.w)")
        declarations=_replace(declarations,"float4(saturate(a+b-a*b),1)","float4(saturate(a+b-a*b),source.w)")
        depth_filter=(templates/"film_surface_dof.hlsl").read_text(encoding="utf-8")
        if reference_scale != 1:
            for offset in ("float2(.5,-1.5)", "float2(-1.5,-.5)", "float2(-.5,1.5)", "float2(1.5,.5)"):
                depth_filter=_replace(depth_filter,offset,offset+"*SCREEN_REFERENCE_SCALE")
        declarations+=depth_filter+"\n"
        depth_source=setup.replace("void "+entry_point+"(","void FilmSurfaceDofDepth(",1)+(
            templates/"film_surface_dof_depth.hlsl").read_text(encoding="utf-8")
    return source[:start]+defines+declarations+setup+body+depth_source


def render(renderer, config, tick, action, camera, region,*,ao_probe="production"):
    """Sparse full-raster dependency evaluation; exact screen crop coordinates."""
    from nw13_render import _normalize,_cross
    if ao_probe not in (*AO_PROBES,"production"):
        raise ValueError("unrecognized SSAO probe")
    w,h=renderer.width,renderer.height
    hw,hh=(w+1)//2,(h+1)//2
    a,b=config["ssao"],config["bloom"]
    reference_scale=config.get("reference_scale",1)
    ao_enabled=config["ao_enabled"] and ao_probe!="bypass"
    taps=_ao_taps(reference_scale,ao_probe) if ao_enabled else ()
    renderer.presentation_tick=tick
    minimum=a["minimum"]
    if fade:=a.get("minimum_fade_ticks"):
        u=_sat((tick-fade[0])/(fade[1]-fade[0]))
        minimum+=(a["maximum"]-minimum)*u*u*(3-2*u)
    renderer.action_tick=action
    renderer.surface_camera_position=camera.position
    renderer.light_gain={}
    forward=_normalize(camera.forward)
    right=_normalize(_cross(forward,camera.up))
    up=_normalize(_cross(right,forward))
    tangent=math.tan(math.radians(camera.fov_degrees)*.5)
    tx,ty=tangent*camera.aspect,tangent
    def q(x,y,ew=w,eh=h):
        return ((2*(x+.5)/ew-1)*tx,(1-2*(y+.5)/eh)*ty)
    def clamp(x,n):
        return max(0,min(n-1,x))

    def trace_at(x,y,ew,eh):
        nx,ny=q(x,y,ew,eh)
        ray=_normalize(tuple(forward[i]+nx*right[i]+ny*up[i] for i in range(3)))
        projection=_dot(ray,forward)
        near=camera.near/projection
        origin=tuple(camera.position[i]+near*ray[i] for i in range(3))
        hit=renderer.trace(origin,ray,max_distance=min(camera.far/projection,renderer.max_distance)-near)
        if hit is None:
            return renderer._miss(ray),camera.far,(0.,0.,0.)
        normal=tuple(_dot(hit.normal,v) for v in (right,up,forward))
        return renderer.shade(hit,ray),(hit.distance+near)*projection,normal

    @lru_cache(None)
    def raw(x,y):
        return trace_at(x,y,w,h)

    @lru_cache(None)
    def ao(x,y):
        _,z,n=raw(x,y)
        if z>=camera.far or not any(n): return 1.
        nx,ny=q(x,y)
        pos=(nx*z,ny*z,z)
        radius=max(z,8)*a["radius"]/8
        rv=config["randoms"][_orientation(x,y,reference_scale,ao_probe)]
        total=0.
        for v in config["samples"]:
            d=tuple(rv[i]-2*_dot(rv,v)*v[i] for i in range(3))
            if _dot(d,n)<0: d=tuple(-k for k in d)
            sx,sy,sz=(pos[i]+radius*d[i] for i in range(3))
            if sz<=0: continue
            px=math.floor((sx/(sz*tx)*.5+.5)*w)
            py=math.floor((.5-sy/(sz*ty)*.5)*h)
            samplez=raw(px,py)[1] if 0<=px<w and 0<=py<h else camera.far
            dz=sz-samplez
            if dz>minimum:
                total+=_sat(1/(dz*dz)-1/(a["maximum"]**2))
        return _sat(1-a["intensity"]*total/a["samples"])

    @lru_cache(None)
    def ao_factor(x,y):
        return _ao_filter(x,y,(w,h),a["normal_threshold"],taps,ao,lambda xx,yy:raw(xx,yy)[2])

    def ambient(source):
        if not ao_enabled:
            return source
        @lru_cache(None)
        def result(x,y):
            color=source(x,y);factor=ao_factor(x,y)
            return tuple(a["color"][i]+(color[i]-a["color"][i])*factor for i in range(3))
        return result

    def bilinear(sample,x,y):
        ix,iy=math.floor(x),math.floor(y)
        fx,fy=x-ix,y-iy
        return sum(sample(clamp(ix+dx,hw),clamp(iy+dy,hh))*(fx if dx else 1-fx)*(fy if dy else 1-fy)
                   for dy in range(2) for dx in range(2))
    def line(sample,radius,axis):
        if radius==0:return sample
        @lru_cache(None)
        def result(x,y):
            return _q8(sum((5-abs(i))*bilinear(sample,x+i*radius/4 if axis==0 else x,
                                               y+i*radius/4 if axis==1 else y)
                           for i in range(-4,5))/25)
        return result
    def bloom(source):
        @lru_cache(None)
        def mask(x,y):
            colors=[source(clamp(x*2+dx,w),clamp(y*2+dy,h)) for dy in range(2) for dx in range(2)]
            rgb=tuple(sum(c[i] for c in colors)/4 for i in range(3))
            return _q8(_dot(tuple(rgb[i]-b["highlight"][i] for i in range(3)),b["mask"])*b["mask_amplitude"]/3+b["mask_bias"])
        r0,*radii=_stages(b["blur_radius"],h)
        weights=[(dx,dy,max(0.,r0-math.hypot(dx,dy))) for dy in range(-3,4) for dx in range(-3,4)]
        norm=sum(k for _,_,k in weights)
        @lru_cache(None)
        def first(x,y):
            return _q8(b["blur_amplitude"]*sum(k*mask(clamp(x+dx,hw),clamp(y+dy,hh))
                        for dx,dy,k in weights if k)/norm)
        blur=first
        for radius in radii:
            blur=line(line(blur,radius,0),radius,1)
        @lru_cache(None)
        def result(x,y):
            color=source(x,y)
            glow=bilinear(blur,(x+.5)*hw/w-.5,(y+.5)*hh/h-.5)
            shifted=zip((color[i]*b["screen"][i] for i in range(3)),
                        (glow*b["color"][i]*b["amplitude"] for i in range(3)),strict=True)
            return tuple(_sat(c+g if b["composition"]=="add" else c+g-c*g) for c,g in shifted)
        return result

    def depth_of_field(source):
        from film_depth_of_field import compose
        qw,qh=(w+3)//4,(h+3)//4
        return compose(config["depth_of_field"],w,h,source,lambda x,y:raw(x,y)[1],
                       lambda x,y:trace_at(x,y,qw,qh)[1], reference_scale=reference_scale)

    source=lambda x,y:raw(x,y)[0]
    operations={"ao":ambient,"bloom":bloom,"dof":depth_of_field}
    for stage in config["order"]:
        source=operations[stage](source)
    pixels,depth=[],[]
    x0,y0,x1,y1=region
    for y in range(y0,y1):
        for x in range(x0,x1):
            pixels.extend((*source(x,y),1.))
            depth.append(raw(x,y)[1])
    return pixels,depth,camera
