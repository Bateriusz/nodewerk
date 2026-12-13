"""Disposable neutral source, independent box faces, and diagnostic views.

No authored production and no compiler plane extractor supplies the geometry
oracle. Ordinary color packages remain unmodified. Diagnostic packages change
only CSMain and carry a separate fingerprint; they are observations, not
ordinary exports. Remove this module after preserving exact hosted evidence.
"""
from __future__ import annotations

from copy import deepcopy
from dataclasses import replace
from hashlib import sha256
import json
import math
from pathlib import Path
import struct
import sys
from types import MethodType

ROOT = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(ROOT/"tools"), str(ROOT/"tools/ci"), str(ROOT/"tests")]
import nw03_compiler as compiler
import nw13_film as film
import nw13_render as render
import nw13_scene as scenes
import nwp_package as nwp
from test_film_convex_integration import document, edit, node

FIXTURE = "fixtures/release-samples/point-shadow/neutral-stock.nwgraph"
EXTRA_INPUTS = (FIXTURE, "tests/test_film_convex_integration.py",
                "tests/pr_focused/test_convex_fields_native.py")
EXTENT = (65,49)
CENTER = (32,24)
CASES = ("mixed","shallow","legacy","face","inside")
ARMS = tuple(("mixed-"+view,"mixed",view,(0,1200)) for view in ("color","geometry","normal","domain")) + (
    ("shallow-color","shallow","color",(0,)), ("legacy-color","legacy","color",(0,)),
    ("shallow-geometry","shallow","geometry",(0,)), ("legacy-geometry","legacy","geometry",(0,)),
    ("face-color","face","color",(0,)), ("face-geometry","face","geometry",(0,)),
    ("face-normal","face","normal",(0,)), ("inside-geometry","inside","geometry",(0,)))
FRAME_COUNT = sum(len(ticks) for _,_,_,ticks in ARMS)
RGB_TOLERANCE = .004
DISTANCE_TOLERANCE = .0035
NORMAL_TOLERANCE = .002
NORM_SQUARED_ERROR = 2*(32*2**-24)+(32*2**-24)**2


def need(condition, reason):
    if not condition:
        raise ValueError("convex native witness: "+reason)


def encoded(value):
    return (json.dumps(value,sort_keys=True,indent=2,allow_nan=False)+"\n").encode()


def sources():
    mixed = document()
    def animate(scene):
        scene["objects"][0]["tracks"] = [
            {"channel":"transform.position","value_type":"vec3","keys":[
                {"tick":0,"value":[0,0,0]}, {"tick":2400,"value":[.2,.1,-.15]}]},
            {"channel":"transform.scale","value_type":"vec3","keys":[
                {"tick":0,"value":[.8,1.3,.55]}, {"tick":2400,"value":[.95,1.1,.7]}]}]
    edit(mixed,"scene",animate)
    shallow = document(simple=True,single=True)
    edit(shallow,"scene",lambda s:s["cameras"][0]["shots"][0].update(
        position=[-2,1.01,0],target=[0,1,0],up=[0,0,1]))
    legacy = deepcopy(shallow)
    edit(legacy,"production",lambda p:p.pop("convex_fields"))
    box = node("box","box",{"half_extents":[1,1,1]})
    left = node("left","translate",{"offset":[-1,0,0]},box)
    right = node("right","translate",{"offset":[1,0,0]},box)
    face = document(single=True,geometry=node("solid","intersection",{},left,right))
    edit(face,"scene",lambda s:s["cameras"][0]["shots"][0].update(
        position=[-3,0,0],target=[0,0,0],up=[0,1,0]))
    inside = document(simple=True,single=True)
    edit(inside,"scene",lambda s:s["cameras"][0]["shots"][0].update(
        position=[0,0,0],target=[0,0,1],up=[0,1,0]))
    result = {}
    for name,doc in zip(CASES,(mixed,shallow,legacy,face,inside),strict=True):
        doc.settings.update(nw05_output_width=str(EXTENT[0]),nw05_output_height=str(EXTENT[1]))
        edit(doc,"production",lambda p:p["rendering"].update(width=EXTENT[0],height=EXTENT[1]))
        edit(doc,"scene",lambda s:s["cameras"][0]["shots"][0]["projection"].update(aspect=EXTENT[0]/EXTENT[1]))
        result[name] = compiler.emit_semantic_graph_text(doc).encode()
    return result


def parsed(raw):
    doc,errors = compiler.parse_graph_text(raw.decode(),source_name="neutral-convex.nwgraph")
    need(doc is not None and not errors,"invalid neutral source")
    return doc


def dot(a,b):
    return sum(x*y for x,y in zip(a,b,strict=True))


def add(a,b):
    return tuple(x+y for x,y in zip(a,b,strict=True))


def mul(v,k):
    return tuple(x*k for x in v)


def unit(v):
    length = math.sqrt(dot(v,v))
    return mul(v,1/length) if length else (0.,0.,0.)


def faces(half,center=(0,0,0),angle=0):
    """Independent ideal box faces, without canonical coefficient APIs."""
    s,c = math.sin(math.radians(angle)),math.cos(math.radians(angle))
    rows = ((c,s,0),(-s,c,0),(0,0,1))
    return tuple((*mul(row,sign),h+sign*dot(row,center))
                 for row,h in zip(rows,half,strict=True) for sign in (-1,1))


def half_lines(planes,origin,ray,limit):
    lo,hi = -math.inf,math.inf
    outside = on = False
    for *normal,offset in planes:
        a,b = dot(normal,origin)-offset,dot(normal,ray)
        outside |= a>0
        on |= a==0
        if not b:
            if a>0:
                return None
        elif b>0:
            hi=min(hi,-a/b)
        else:
            lo=max(lo,-a/b)
    if lo>hi:
        return None
    distance = max(0.,lo) if outside else 0. if on else hi
    return distance if 0<=distance<=hi and distance<limit else None


def box_sdf(point,half):
    q=tuple(abs(x)-h for x,h in zip(point,half,strict=True))
    return math.sqrt(sum(max(x,0)**2 for x in q))+min(max(q),0)


def solid_sdf(case,point):
    if case=="mixed":
        x,y,z=point
        s,c=math.sin(math.radians(29)),math.cos(math.radians(29))
        cut=(c*(x-.16)+s*y,-s*(x-.16)+c*y,z)
        return max(box_sdf(point,(1,.9,.7)),box_sdf(cut,(.82,1.7,.9)))
    if case=="face":
        return max(box_sdf(add(point,(1,0,0)),(1,1,1)),box_sdf(add(point,(-1,0,0)),(1,1,1)))
    return box_sdf(point,(1,1,1))


def independent_renderer(case,doc,tick):
    renderer=film.FrameOracle(doc,doc.nodes["film"]).renderer
    renderer.presentation_tick=renderer.action_tick=tick
    rows=[]
    for obj in renderer.scene.objects.values():
        matrix=scenes.world_matrix(renderer.scene,obj.id,tick)
        rows.append((obj,render.invert_matrix(matrix)))
    selected_faces=(faces((1,.9,.7))+faces((.82,1.7,.9),(.16,0,0),29) if case=="mixed" else
                    faces((1,1,1),(-1,0,0))+faces((1,1,1),(1,0,0)) if case=="face" else faces((1,1,1)))
    def trace(self,origin,direction,*,ignore=None,max_distance=None,point_occlusion=False):
        ray=unit(direction);limit=min(self.max_distance,max_distance or self.max_distance)
        best=None;key=(limit,-1)
        for obj,inverse in rows:
            if obj.id==ignore:
                continue
            local=scenes.transform_point(inverse,origin)
            velocity=render.transform_direction(inverse,ray)
            if obj.id=="peer":
                a,b,c=dot(velocity,velocity),2*dot(local,velocity),dot(local,local)-.65**2
                discriminant=b*b-4*a*c
                if discriminant<0:
                    continue
                choices=((-b-math.sqrt(discriminant))/(2*a),(-b+math.sqrt(discriminant))/(2*a))
                distance=next((x for x in choices if 0<=x<limit),None)
                sdf=lambda p:math.sqrt(dot(p,p))-.65
            else:
                planes=faces((4,.1,3)) if obj.id=="floor" else selected_faces
                distance=half_lines(planes,local,velocity,limit)
                sdf=(lambda p:box_sdf(p,(4,.1,3))) if obj.id=="floor" else lambda p:solid_sdf(case,p)
            candidate=(distance,self.object_indices[obj.id]) if distance is not None else (limit,-1)
            if distance is None or candidate>=key:
                continue
            point=add(local,mul(velocity,distance))
            gradient=[]
            for axis in range(3):
                offset=tuple(2*self.epsilon if i==axis else 0 for i in range(3))
                gradient.append(sdf(add(point,offset))-sdf(add(point,mul(offset,-1))))
            transpose=tuple(zip(*inverse[:3]))
            normal=unit(render.transform_direction(transpose,gradient))
            best=render.Hit(distance,add(origin,mul(ray,distance)),normal,obj.id,obj.material,point,unit(gradient))
            key=candidate
        return best
    renderer.trace=MethodType(trace,renderer)
    return renderer


def pixel_ray(renderer,tick,pixel):
    camera=scenes.camera_state(renderer.scene,tick)
    forward=unit(camera.forward);right=unit(render._cross(forward,camera.up));up=unit(render._cross(right,forward))
    tangent=math.tan(math.radians(camera.fov_degrees)/2)
    qx=(2*(pixel[0]+.5)/EXTENT[0]-1)*tangent*camera.aspect
    qy=(1-2*(pixel[1]+.5)/EXTENT[1])*tangent
    ray=unit(add(forward,add(mul(right,qx),mul(up,qy))))
    projection=dot(ray,forward)
    near=camera.near/projection
    return camera.position,ray,near,min(camera.far/projection,renderer.max_distance)


def reference_pixel(case,doc,tick,pixel):
    renderer=independent_renderer(case,doc,tick)
    eye,ray,near,limit=pixel_ray(renderer,tick,pixel)
    hit=renderer.trace(add(eye,mul(ray,near)),ray,max_distance=limit-near)
    color=renderer.shade(hit,ray) if hit else renderer._miss(ray)
    # The ordinary CPU color is a second comparison arm; it never supplies
    # the independently constructed face/normal reference.
    ordinary=film.FrameOracle(doc,doc.nodes["film"]).sample(tick,(*pixel,pixel[0]+1,pixel[1]+1))[0][:3]
    if case=="legacy":
        stock=film.FrameOracle(doc,doc.nodes["film"]).renderer
        stock.action_tick=tick
        hit=stock.trace(add(eye,mul(ray,near)),ray,max_distance=limit-near)
        color=ordinary
    else:
        need(max(abs(a-b) for a,b in zip(color,ordinary,strict=True))<RGB_TOLERANCE,
             f"source CPU/independent color differs at {case}/{tick}/{pixel}")
    shadows=[]
    if hit:
        for light in renderer.scene.lights.values():
            delta=render._sub(light.position,hit.position);distance=math.sqrt(dot(delta,delta))
            toward=unit(delta)
            if light.intensity and renderer.epsilon<distance<light.range and dot(hit.normal,toward)>0:
                blocker=renderer.trace(add(hit.position,mul(toward,4*renderer.epsilon)),toward,
                    max_distance=distance-2*renderer.epsilon,ignore=hit.object_id,point_occlusion=True)
                shadows.append(blocker.object_id if blocker else None)
    rounding=lambda values:[round(float(x),12) for x in values]
    return dict(pixel=list(pixel),color=rounding(color),distance=round(hit.distance+near,12) if hit else 0.,
        object=(renderer.object_indices[hit.object_id]+1) if hit else 0,
        object_name=hit.object_id if hit else None,normal=rounding(hit.normal if hit else (0,0,0)),
        selected_shadow_blockers=shadows.count("selected"))


# Frozen locations will be checked against the independent source before any
# native submission. These include selected material, unchanged peer/floor,
# selected occlusion and a sky control, at both animated preparations.
MIXED_PIXELS=((32,24),(20,30),(47,29),(39,31),(5,5))


def reference():
    raw=sources();docs={name:parsed(data) for name,data in raw.items()}
    controls={}
    for case in CASES:
        controls[case]={str(tick):[reference_pixel(case,docs[case],tick,pixel)
                                  for pixel in (MIXED_PIXELS if case=="mixed" else (CENTER,))]
                        for tick in ((0,1200) if case=="mixed" else (0,))}
    shallow=controls["shallow"]["0"][0];legacy=controls["legacy"]["0"][0]
    need(shallow["object"]==1 and legacy["object"]==0,"stable old shallow miss control disappeared")
    need(max(abs(a-b) for a,b in zip(shallow["color"],legacy["color"],strict=True))>2*RGB_TOLERANCE,
         "old/selected shallow color intervals overlap")
    face=controls["face"]["0"][0];inside=controls["inside"]["0"][0]
    need(face["distance"]==3 and face["normal"]==[0,0,0] and inside["distance"]==1,"inside/contact oracle changed")
    for rows in controls["mixed"].values():
        need({row["object_name"] for row in rows}>={"selected","peer","floor",None},"mixed anchor coverage incomplete")
        need(any(row["selected_shadow_blockers"] for row in rows),"missing ordinary selected shadow witness")
    return dict(format="nodewerk.convex-neutral.v1",extent=list(EXTENT),frames=FRAME_COUNT,
        source_sha256={k:sha256(v).hexdigest() for k,v in raw.items()},controls=controls,
        tolerance=dict(rgb=RGB_TOLERANCE,distance=DISTANCE_TOLERANCE,normal=NORMAL_TOLERANCE,
                       norm_squared_error=NORM_SQUARED_ERROR))


def once(source,old,new):
    need(source.count(old)==1,"diagnostic anchor changed")
    return source.replace(old,new)


def instrument(source,view):
    need(view in ("geometry","normal","domain"),"unknown observation view")
    selected="#define NW_CONVEX_FIELDS_V1 1" in source
    source=once(source,"struct Camera {", "static float observationWorldError=0,observationLocalError=0;\n"
        "static uint observationQueries=0,observationBlocks=0,observationBad=0;\n"
        "static bool observationOcclusion=false;\nstruct Camera {")
    source=once(source,"    float scale=length(raw);\n    float3 dir=raw/scale;",
        "    float scale=length(raw);\n    float3 dir=raw/scale;\n"+
        ("    if(convexFieldSelected(pose.fieldId)){\n"
         "        observationWorldError=max(observationWorldError,abs(dot(ray,ray)-1.0));\n"
         "        observationLocalError=max(observationLocalError,abs(dot(dir,dir)-1.0));\n"
         "        observationBad+=!(all(isfinite(localOrigin))&&all(isfinite(raw))&&all(isfinite(dir))&&isfinite(scale));\n"
         "        observationQueries+=observationOcclusion;\n    }" if selected else ""))
    source=once(source,"    hit.objectId=i;\n    return true;",
        "    hit.objectId=i;\n"+("    if(observationOcclusion&&convexFieldSelected(pose.fieldId))++observationBlocks;\n" if selected else "")+
        "    return true;")
    source=once(source,"    hit=(Hit)0;", "    observationOcclusion=occlusion;\n    hit=(Hit)0;")
    if selected:
        source=once(source,"    if(convexFieldSelected(pose.fieldId))hit.normal=convexNormal(mul(normal,(float3x3)pose.inverse));",
            "    if(convexFieldSelected(pose.fieldId)){\n"
            "        float3 observedGradient=mul(normal,(float3x3)pose.inverse);\n"
            "        float observedMagnitude=max(abs(observedGradient.x),max(abs(observedGradient.y),abs(observedGradient.z)));\n"
            "        observationBad+=!all(isfinite(observedGradient))||observedMagnitude<asfloat(0x00800000u)||observedMagnitude>asfloat(0x7b800000u);\n"
            "        hit.normal=convexNormal(observedGradient);\n    }")
    source=once(source,"    float3 color=miss(ray);", "    observationWorldError=0;observationLocalError=0;\n"
        "    observationQueries=0;observationBlocks=0;observationBad=0;\n"
        "    float observedDistance=0;uint observedObject=0;float3 observedNormal=0;\n    float3 color=miss(ray);")
    source=once(source,"        color=direct(FILM_OBJECT_ARG hit,ray,t,stateBase);",
        "        observedDistance=hit.distance;observedObject=hit.objectId+1u;observedNormal=hit.normal;\n"
        "        color=direct(FILM_OBJECT_ARG hit,ray,t,stateBase);")
    result={"geometry":"float3(observedDistance,observedObject,dot(observedNormal,observedNormal))",
            "normal":"observedObject==0u?float3(0,0,0):0.5+0.5*observedNormal",
            "domain":"float3(observationWorldError,observationLocalError,observationQueries+16u*observationBlocks+256u*observationBad)"}[view]
    return once(source,"    return color;\n}\nfloat3 scenePixel(","    return "+result+";\n}\nfloat3 scenePixel(")


def roles(raw,view="color"):
    doc=parsed(raw)
    generated,errors=compiler.lower_to_fused_hlsl(doc,point_shadow_primary=False)
    need(not errors and len(generated)==1,"neutral primary source inventory changed")
    primary=generated[0]
    return tuple(replace(primary,entry_point=entry,
        hlsl=instrument(primary.hlsl,view) if entry=="CSMain" and view!="color" else primary.hlsl)
        for entry in ("CSMain","FilmPrepare","FilmRefit"))


def diagnostic(base,blob,hlsl,view):
    need(view!="color" and len(base.shaders)==3,"diagnostic requires one ordinary three-role source")
    fingerprint="sha256:v1:"+sha256((base.capability.compiler_fingerprint+view+hlsl).encode()).hexdigest()
    return replace(base,capability=replace(base.capability,compiler_fingerprint=fingerprint,profile_fingerprint=""),
        shaders=tuple(replace(shader,blob=blob) if shader.entry_point=="CSMain" else shader for shader in base.shaders))


def compare(raw,case,view,tick,oracle):
    need(len(raw)==EXTENT[0]*EXTENT[1]*16,"incomplete native frame")
    records=list(struct.iter_unpack("<4f",raw))
    need(all(all(math.isfinite(x) and x>=0 for x in row) and row[3]==1 for row in records),"invalid presented values")
    rows=oracle["controls"][case][str(tick)]
    maximum=0.
    for row in rows:
        x,y=row["pixel"];actual=records[y*EXTENT[0]+x][:3]
        if view=="color":
            expected=row["color"];tolerance=(RGB_TOLERANCE,)*3
        elif view=="geometry":
            expected=(row["distance"],row["object"],dot(row["normal"],row["normal"]))
            tolerance=(DISTANCE_TOLERANCE,0.,NORM_SQUARED_ERROR)
        elif view=="normal":
            expected=[.5+.5*x for x in row["normal"]] if row["object"] else (0,0,0)
            tolerance=(NORMAL_TOLERANCE,)*3
        else:
            need(actual[0]<=NORM_SQUARED_ERROR and actual[1]<=NORM_SQUARED_ERROR,"prepared incoming/local norm premise failed")
            packed=int(actual[2]);need(actual[2]==packed and packed<256,"regular selected defensive fallback or invalid query")
            if row["selected_shadow_blockers"]:
                need(packed//16>=row["selected_shadow_blockers"] and packed%16>0,"selected ordinary shadow path was not exercised")
            continue
        errors=[abs(a-b) for a,b in zip(actual,expected,strict=True)]
        need(all(e<=t for e,t in zip(errors,tolerance,strict=True)),f"{case}/{view}/{tick} anchor {row['pixel']} differs: {actual} vs {expected}")
        maximum=max(maximum,*errors)
    if view=="domain":
        need(all(r[0]<=NORM_SQUARED_ERROR and r[1]<=NORM_SQUARED_ERROR and 0<=r[2]<256 for r in records),
             "prepared frame contains an invalid selected numeric domain")
    return dict(sha256=sha256(raw).hexdigest(),anchors=len(rows),max_absolute_error=maximum)
