"""Production-only finite front-facing rectangles on ordinary box proxies."""
from dataclasses import dataclass
import math
import struct
from pathlib import Path
from collections.abc import Mapping

import film_surface_mask as mask
import film_ray_intervals as interval

MISS,HIT,UNKNOWN=0,1,2
ALL=(-math.inf,math.inf)
# Worst-case logical scalar work and table constants, not device timing.
# The selector is charged separately against every candidate/refit leaf.
INTERSECTION_WORK=512
MASK_CLASSIFICATION_WORK=256
MASK_SOURCE_WORK=1024
CONSTANT_BYTES=64
TEMPLATE=Path(__file__).resolve().parents[1]/"shaders/nw13/film_front_panel.hlsl"


@dataclass(frozen=True)
class Selection:
    axis:int
    sign:int


def parse(doc):
    if (not isinstance(doc,Mapping) or set(doc)!={"axis","sign"}
            or doc["axis"] not in ("x","y","z")
            or type(doc["sign"]) is not int or doc["sign"] not in (-1,1)):
        raise ValueError("analytic_panel requires axis x/y/z and integer sign -1 or 1")
    return Selection("xyz".index(doc["axis"]),doc["sign"])



@dataclass(frozen=True)
class Panel:
    axis:int
    sign:int
    plane:float
    low:tuple[float,float,float]
    high:tuple[float,float,float]


def panel(axis,sign,position,scale,extent):
    # The independent static box proxy uses ordinary positive diagonal transforms.
    if (type(axis) is not int or not 0<=axis<3 or type(sign) is not int or sign not in (-1,1)
        or any(len(v)!=3 for v in (position,scale,extent)) or any(
         type(x) not in (int,float) or not math.isfinite(x)
         for vec in (position,scale,extent) for x in vec)
        or any(x<=0 for x in (*scale,*extent))):
        raise ValueError("unsupported or degenerate panel record")
    o=tuple(map(mask._f32,position));s=tuple(map(mask._f32,scale));h=tuple(map(mask._f32,extent))
    lo,hi=zip(*[(mask._f32(c-a*b),mask._f32(c+a*b)) for c,a,b in zip(o,s,h)])
    if any(not (-mask.LIMIT<=a<b<=mask.LIMIT) for a,b in zip(lo,hi)):
        raise ValueError("panel proxy collapses or exceeds canonical scene envelope")
    return Panel(axis,sign,o[axis],lo,hi)


def exact_sub(a,b):
    # Sterbenz (with explicit FTZ check on the actual result).
    return a==b or a==0 or b==0 or a*b>0 and max(abs(a),abs(b))<=2*min(abs(a),abs(b))


def pow2(x):
    b,=struct.unpack('<I',struct.pack('<f',x))
    return 0< (b&0x7f800000)<0x7f800000 and not (b&0x007fffff)


def division(nom,den):
    if den==1:return nom
    v=mask._f32(1/den)
    if not (math.isfinite(v) and v>=mask.MIN_NORMAL):return ALL
    if nom[0]==nom[1] and pow2(den):
        value=mask._f32(nom[0]*v)
        if math.isfinite(value) and value!=0:return value,value
    # Direct3D reciprocal can err by up to 1 ULP; guard both sides twice, then
    # separately guard the subsequent multiply like existing field intervals.
    return interval._mul(nom, (interval._out(interval._out(v,False),False),
                                interval._out(interval._out(v,True),True)))


def at(o,d,t):
    if d==0 or t==(0.,0.):return o,o
    if o==0 and t[0]==t[1] and (pow2(d) or pow2(t[0])):
        p=mask._f32(d*t[0])
        if p and math.isfinite(p):return p,p
    return interval._add((o,o),interval._mul((d,d),t))


def classify(p,origin,direction,begin,end):
    origin=tuple(map(mask._f32,origin));d=tuple(map(mask._f32,direction))
    near,far=map(mask._f32,(begin,end))
    safe=near if math.isfinite(near) and near>=0 else 0.
    bad=lambda:(UNKNOWN,safe,safe)
    miss=(MISS,0.,0.)
    if not all(map(math.isfinite,(*origin,*d,near,far))) or not any(d) or near<0:
        return bad()
    if near>=far:return miss
    axis,sign=p.axis,p.sign;w=origin[axis];da=d[axis]
    den=-sign*da
    if den<=0 or (w<p.plane if sign>0 else w>p.plane):return miss
    if w==p.plane:
        t=(0.,0.)
    else:
        num=mask._f32(sign*(w-p.plane))
        if not math.isfinite(num):return bad()
        r=(num,num) if num and exact_sub(w,p.plane) else (interval._out(num,False),interval._out(num,True))
        t=division(r,den)
    if t[1]<near or t[0]>=far:return miss
    if not all(map(math.isfinite,t)):return bad()
    lower=max(near,t[0])
    certain= t[0]>=near and t[1]<far
    for i in range(3):
        if i==axis:continue
        l,h=at(origin[i],d[i],t)
        if h<p.low[i] or l>p.high[i]:return miss
        certain = certain and l>=p.low[i] and h<=p.high[i]
    return (HIT if certain else UNKNOWN, lower, min(t[1],far))


def normal(p):
    return tuple(p.sign if i==p.axis else 0. for i in range(3))


def admit(scene,recipes,*,profile,feedback):
    """Resolve the opt-in before lowering; never interpret a bad panel as a box."""
    result={}
    for obj in scene.objects.values():
        if obj.analytic_panel is None:
            continue
        if profile!="production-v1" or feedback:
            raise ValueError("analytic_panel requires production-v1 without temporal feedback")
        if obj.parent is not None or obj.tracks or any(obj.rotation) or min(obj.scale)<=0:
            raise ValueError(f"{obj.id}: analytic_panel requires an independent static world-aligned positive transform")
        node=recipes[obj.geometry]
        material=scene.materials[obj.material]
        if node["operator"]!="nw.geom.box" or node["children"] or material.base_color[3]!=1:
            raise ValueError(f"{obj.id}: analytic_panel requires one direct opaque box proxy")
        if material.surface_mask is None or material.surface_mask.mode not in ("linear","repeat"):
            raise ValueError(f"{obj.id}: analytic_panel requires a linear or repeat surface mask")
        select=obj.analytic_panel
        result[obj.id]=panel(select.axis,select.sign,obj.position,obj.scale,node["parameters"]["half_extents"])
    return result


def require_candidate_bounds(rectangles,object_ids,swept):
    """The exact f32 rectangle must be covered by both emitted swept providers."""
    for object_id,(low,high) in zip(object_ids,swept,strict=True):
        if (p:=rectangles.get(object_id)) is None:
            continue
        low,high=tuple(map(mask._f32,low)),tuple(map(mask._f32,high))
        # Strict containment leaves the candidate providers' padding in
        # force, including at plane/edge ties and on the negative side.
        if not all(l<a<b<h for l,a,b,h in zip(low,p.low,p.high,high,strict=True)):
            raise ValueError(f"{object_id}: analytic_panel exceeds the swept proxy's f32 support")


def contact(p,origin,ray,bounds,surface_mask,tick):
    """Decide coverage using the entire certified world contact enclosure."""
    origin=tuple(map(mask._f32,origin))
    ray=tuple(map(mask._f32,ray))
    xyz=tuple((p.plane,p.plane) if i==p.axis else at(origin[i],ray[i],bounds)
              for i in range(3))
    return interval._mask_disposition(surface_mask,xyz,tick)


def midpoint(bounds):
    a,b=bounds
    return mask._f32(a+mask._f32(mask._f32(b-a)*.5))


def point(p,o,d,t):
    o=tuple(map(mask._f32,o))
    d=tuple(map(mask._f32,d))
    return tuple(p.plane if i==p.axis else mask._f32(o[i]+mask._f32(d[i]*t))
                 for i in range(3))


def _literal(x):
    # Bind the exact offline scene value rather than decimal-rounding twice.
    bits,=struct.unpack("<I",struct.pack("<f",x))
    return f"asfloat(0x{bits:08x}u)"


def _vec(v):
    return "float3("+",".join(map(_literal,v))+")"


def general_shader(rectangles,object_ids):
    lines=["bool readFrontPanel(uint i,out uint axis,out float orientation,out float plane,out float3 low,out float3 high){",
           "switch(i){"]
    for i,name in enumerate(object_ids):
        if (p:=rectangles.get(name)) is not None:
            lines.append(f"case {i}u:axis={p.axis}u;orientation={_literal(p.sign)};"
                         f"plane={_literal(p.plane)};low={_vec(p.low)};high={_vec(p.high)};return true;")
    lines.extend(("default:axis=0u;orientation=0.0;plane=0.0;low=0.0;high=0.0;return false;","}}"))
    return TEMPLATE.read_text(encoding="utf-8")+"\n"+"\n".join(lines)+"\n"


def specialize(main,preparation,rectangles,object_ids,replace_once):
    if not rectangles:
        return main,preparation
    # Common falls through to the exact same production trace function as
    # the Inline RayQuery candidates. Specialize only for real opt-ins.
    head="    float3 localOrigin=mul(pose.inverse,float4(origin,1)).xyz;"
    branch="""    // Panel bounds and contact are certified in world space. The ordinary
    // inverse SDF proxy can lose a closed edge after a large translation.
    float proofLower=0.0,proofUpper=0.0;
    float candidate;
    float3 localHit=0.0; // A panel's authored normal does not use local SDF data.
    uint panelAxis;float panelSign,panelPlane;float3 panelLow,panelHigh;
    bool finitePanel=readFrontPanel(i,panelAxis,panelSign,panelPlane,panelLow,panelHigh);
    if(finitePanel){
        float3 v=panelTrace(panelAxis,panelSign,panelPlane,panelLow,panelHigh,origin,ray,begin,rayEnd);
        if(v.x==0.0)return false;
        if(v.x==2.0){hit.incompleteFrom=min(hit.incompleteFrom,v.y);return false;}
        float3 po=panelCanonical3(origin),pd=panelCanonical3(ray);
        float2 xx=panelAxis==0u?panelPlane.xx:panelTangent(po.x,pd.x,v.yz);
        float2 yy=panelAxis==1u?panelPlane.xx:panelTangent(po.y,pd.y,v.yz);
        float2 zz=panelAxis==2u?panelPlane.xx:panelTangent(po.z,pd.z,v.yz);
        uint maskMaterial=word(sceneObject(i)+8);
        int maskDecision=proofMaskDisposition(maskMaterial,action,xx,yy,zz);
        if(maskDecision<0)return false;
        if(maskDecision==0){hit.incompleteFrom=min(hit.incompleteFrom,v.y);return false;}
        proofLower=v.y;proofUpper=v.z;
        precise float panelCandidate=v.y+(v.z-v.y)*.5;
        candidate=panelCandidate;
    }else{
"""
    main=replace_once(main,"    float proofLower=0.0,proofUpper=0.0;\n","")
    main=replace_once(main,head,branch+head)
    main=replace_once(main,"    float candidate=worldRayDistance(t,scale);",
                      """    candidate=worldRayDistance(t,scale);
    localHit=localOrigin+dir*t;
    }""")
    main=replace_once(main,"    float3 p=localOrigin+dir*t;\n    hit.localHit=p;",
                      "    hit.localHit=localHit;")
    main=replace_once(main,"    hit.position=origin+ray*hit.distance;",
                      """    hit.position=origin+ray*hit.distance;
    if(finitePanel)hit.position=panelPosition(panelAxis,panelPlane,origin,ray,hit.distance);""")
    main=replace_once(main,"    float3 p=hit.localHit;\n    float3 normal=0;",
                      """    uint panelAxis;float panelSign,panelPlane;float3 panelLow,panelHigh;
    if(readFrontPanel(i,panelAxis,panelSign,panelPlane,panelLow,panelHigh)){
        hit.normal=0.0;hit.normal[panelAxis]=panelSign;return true;
    }
    float3 p=hit.localHit;
    float3 normal=0;""")
    first="    if(REFIT_COORD_LIMIT<=0.0)return swept;"
    preparation=replace_once(preparation,first,
                      """    uint panelAxis;float panelSign,panelPlane;float3 panelLow,panelHigh;
    if(readFrontPanel(swept.leaf,panelAxis,panelSign,panelPlane,panelLow,panelHigh))return swept;
"""+first)
    # FILM_DATA precedes FilmPrepare so both entrypoints share this table
    # and scalar implementation without an extra scene or resource binding.
    main=replace_once(main,"/* FILM_PREPARATION */",
                     general_shader(rectangles,object_ids)+"/* FILM_PREPARATION */")
    return main,preparation
