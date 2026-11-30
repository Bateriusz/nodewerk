#!/usr/bin/env python3
"""Offline, non-production diagnostic export of the actual film ray path.

Each strip row records one native-coordinate ray sample. RGB words contain
intermediate quantities rather than colors; alpha is always one. The ordinary
prepared buffers, traversal, field evaluators, normals, lighting and reflection
code are retained. The diagnostic substitution is local to this process and
must not be treated as an image/performance qualification.
"""
from __future__ import annotations

import argparse
from dataclasses import asdict
import hashlib
import json
import math
from pathlib import Path
import shutil
import struct
import subprocess
from unittest.mock import patch

import nw03_compiler as compiler
import nw13_artifact_measure as measure
import nw13_film as film
import nw13_geometry as geometry
import nwp_package as nwp

FIELDS = (
    "ray", "eye", "primary_hit", "primary_position", "primary_normal",
    "primary_local", "primary_direct", "reflected_ray", "reflection_hit",
    "reflection_position", "reflection_normal", "reflection_local",
    "reflection_direct", "sample_color",
)


def _once(source, old, new):
    if source.count(old) != 1:
        raise ValueError("film probe injection anchor changed: " + old[:90])
    return source.replace(old, new)


def instrument(source, x, y, radius):
    """Instrument only the emitted stateless production film main pass."""
    if not all(type(v) is int and v >= 0 for v in (x, y, radius)):
        raise ValueError("invalid native probe coordinates")
    if radius > 4:
        raise ValueError("probe neighborhood too large for diagnostic strip")
    if "#define RAY_SAMPLES " not in source or "#define FILM_CAPTURE_DEPTH 0" not in source:
        raise ValueError("probe requires stateless production film")
    def replace(old, new):
        nonlocal source
        source = _once(source, old, new)

    # A selected light records distance/cosine and occluder index + 1
    # (0 unshadowed, -1 not contributing, -2 out of range; absent = -3).
    replace("float3 direct(FILM_OBJECT_PARAM Hit hit,float3 ray,uint t,uint stateBase) {",
            "float3 direct(FILM_OBJECT_PARAM Hit hit,float3 ray,uint t,uint stateBase,"
            "uint probeLight,inout float3 probeValue) {")
    replace("        if (light.intensity==0 || d>=light.range || d<EPS) continue;",
            "        if (light.intensity==0 || d>=light.range || d<EPS) {"
            "if(i==probeLight)probeValue=float3(d,0,-2);continue;}")
    replace("        if (cosine<=0) continue;",
            "        if (cosine<=0) {if(i==probeLight)probeValue=float3(d,cosine,-1);continue;}")
    replace("        if (SHADOWS && trace(FILM_OBJECT_ARG hit.position+toward*4*EPS,toward,0,d-2*EPS,hit.objectId,stateBase,true,occluder)) continue;",
            "        bool blocked=SHADOWS && trace(FILM_OBJECT_ARG hit.position+toward*4*EPS,toward,0,d-2*EPS,hit.objectId,stateBase,true,occluder);"
            "\n        if(i==probeLight){float flag=0; if(blocked)flag=float(occluder.objectId+1u);"
            "probeValue=float3(d,cosine,flag);}\n        if(blocked)continue;")
    replace("float3 sceneSample(int2 pixel,float2 jitter,Camera cam,uint t,uint stateBase,FILM_OBJECT_PARAM out float depth) {",
            "float3 sceneSample(int2 pixel,float2 jitter,Camera cam,uint t,uint stateBase,FILM_OBJECT_PARAM out float depth,"
            "uint probeSlot,out float3 probeValue) {\n"
            "    probeValue=float3(-3,-3,-3);\n"
            "    uint primaryLight=(probeSlot>=14u && probeSlot<14u+LIGHT_COUNT)?probeSlot-14u:0xffffffffu;\n"
            "    uint reflectionLight=(probeSlot>=14u+LIGHT_COUNT && probeSlot<14u+2u*LIGHT_COUNT)?"
            "probeSlot-14u-LIGHT_COUNT:0xffffffffu;")
    replace("    float projection=dot(ray,forward);",
            "    float projection=dot(ray,forward);\n"
            "    if(probeSlot==0u)probeValue=ray;\n"
            "    if(probeSlot==1u)probeValue=cam.eye;")
    replace("        color=direct(FILM_OBJECT_ARG hit,ray,t,stateBase);",
            "        if(probeSlot==2u)probeValue=float3(float(hit.objectId),hit.distance,projection);\n"
            "        if(probeSlot==3u)probeValue=hit.position;\n"
            "        if(probeSlot==4u)probeValue=hit.normal;\n"
            "        if(probeSlot==5u)probeValue=hit.localHit;\n"
            "        color=direct(FILM_OBJECT_ARG hit,ray,t,stateBase,primaryLight,probeValue);\n"
            "        if(probeSlot==6u)probeValue=color;")
    replace("            ray=reflect(ray,hit.normal);",
            "            ray=reflect(ray,hit.normal);\n"
            "            if(level==0u && probeSlot==7u)probeValue=ray;")
    replace("                color=miss(ray);break;",
            "                color=miss(ray);\n"
            "                if(level==0u && probeSlot==12u)probeValue=color;\n"
            "                break;")
    replace("            hit=nextHit;color=direct(FILM_OBJECT_ARG hit,ray,t,stateBase);",
            "            hit=nextHit;\n"
            "            if(level==0u){\n"
            "                if(probeSlot==8u)probeValue=float3(float(hit.objectId),hit.distance,0);\n"
            "                if(probeSlot==9u)probeValue=hit.position;\n"
            "                if(probeSlot==10u)probeValue=hit.normal;\n"
            "                if(probeSlot==11u)probeValue=hit.localHit;\n"
            "            }\n"
            "            color=direct(FILM_OBJECT_ARG hit,ray,t,stateBase,"
            "level==0u?reflectionLight:0xffffffffu,probeValue);\n"
            "            if(level==0u && probeSlot==12u)probeValue=color;")
    replace("    return color;\n}\nfloat3 scenePixel(",
            "    if(probeSlot==13u)probeValue=color;\n    return color;\n}\nfloat3 scenePixel(")
    replace("        float d;color+=sceneSample(pixel,jitter,cam,t,stateBase,FILM_OBJECT_ARG d);depth=min(depth,d);",
            "        float d;float3 unused;color+=sceneSample(pixel,jitter,cam,t,stateBase,FILM_OBJECT_ARG d,"
            "0xffffffffu,unused);depth=min(depth,d);")

    # All lanes reach the ordinary cache publication barrier first. The
    # diagnostic strip then uses the real camera ray at its original raster
    # coordinate, without the compositor/tonemap or any later group barriers.
    marker = "    int2 corner=int2(group.xy)*int2(GROUP_X,GROUP_Y)-BLOOM_RADIUS;"
    if source.count(marker) != 1 or not source.rstrip().endswith("}"):
        raise ValueError("film probe entry point changed")
    side = 2 * radius + 1
    return source[:source.index(marker)] + (
        "    if(pixel.x>=FRAME_WIDTH || pixel.y>=FRAME_HEIGHT)return;\n"
        "    float3 diagnostic=float3(-3,-3,-3);\n"
        f"    if(pixel.x<14u+2u*LIGHT_COUNT && pixel.y<{side*side}u*RAY_SAMPLES){{\n"
        "        uint s=pixel.y%RAY_SAMPLES, p=pixel.y/RAY_SAMPLES;\n"
        f"        int2 coord=int2({x},{y})+int2(int(p%{side}u)-{radius},int(p/{side}u)-{radius});\n"
        "        float2 jitter=RAY_SAMPLES==1?float2(.5,.5):"
        "float2((s+.5)/RAY_SAMPLES,frac(.5+s*.61803398875));\n"
        "        float depth;sceneSample(coord,jitter,cam,t,stateBase,FILM_OBJECT_ARG depth,pixel.x,diagnostic);\n"
        "    }\n"
        "    outputImage.Store4((pixel.x+FRAME_WIDTH*pixel.y)*16,asuint(float4(diagnostic,1)));\n"
        "}\n")


def cpu_probe(oracle, tick, x, y, radius=0):
    """Trace the real CPU reference, without replacing its ray marcher."""
    r = oracle.renderer
    rect = (x-radius, y-radius, x+radius+1, y+radius+1)
    if not (0 <= rect[0] < rect[2] <= oracle.width and 0 <= rect[1] < rect[3] <= oracle.height):
        raise ValueError("probe neighborhood outside native raster")
    action = oracle.timing.at(tick)["action_tick"]
    final = oracle.render_crop(tick, rect)
    original_trace, original_march = r.trace, r._march_node
    original_direct, original_shadow, original_shade = r._direct, r._shadowed, r.shade
    rows = []
    for py in range(rect[1], rect[3]):
        for px in range(rect[0], rect[2]):
            events = []
            active = []
            sample = -1
            shadows = []

            def trace(origin, direction, *, ignore=None, max_distance=None):
                nonlocal sample
                if ignore is None:
                    sample += 1
                event = {"sample":sample, "kind":"shadow" if shadows else "primary" if ignore is None else "reflection",
                         "origin":origin, "ray":direction, "ignore":ignore, "limit":max_distance, "marches":[]}
                if shadows:
                    event["light_position"] = shadows[-1]
                events.append(event)
                active.append(event)
                try:
                    hit = original_trace(origin, direction, ignore=ignore, max_distance=max_distance)
                    event["hit"] = asdict(hit) if hit else None
                    return hit
                finally:
                    active.pop()

            def march(node, origin, direction, max_distance):
                hit = original_march(node, origin, direction, max_distance)
                if active:
                    row = {"geometry":node["id"], "origin":origin, "ray":direction, "limit":max_distance,
                           "interval":geometry.ray_interval(r.field_domains[node["id"]],origin,direction,0.0,max_distance),
                           "hit":hit}
                    if hit:
                        row["field_at_hit"] = geometry.evaluate_node(node,hit[1])
                    active[-1]["marches"].append(row)
                return hit

            def shadow(point, light_position, ignore):
                shadows.append(light_position)
                try:
                    return original_shadow(point,light_position,ignore)
                finally:
                    shadows.pop()

            def direct(hit, ray):
                color = original_direct(hit,ray)
                events.append({"kind":"direct","sample":sample,"object":hit.object_id,"color":color})
                return color

            def shade(hit, ray, bounce=0):
                color = original_shade(hit,ray,bounce)
                events.append({"kind":"sample_color","sample":sample,"color":color})
                return color

            with patch.object(r,"trace",trace), patch.object(r,"_march_node",march), \
                    patch.object(r,"_direct",direct), patch.object(r,"_shadowed",shadow), patch.object(r,"shade",shade):
                raw, depth = r.render_region(tick,(px,py,px+1,py+1),action_tick=action,light_gain=oracle.light_gains(tick))
            if sample+1 != r.samples:
                raise ValueError("CPU trace did not record every native ray sample")
            at = ((py-rect[1])*(rect[2]-rect[0])+px-rect[0])*4
            rows.append({"pixel":[px,py],"linear_rgba":raw,"final_rgba":final[at:at+4],
                         "depth":depth[0] if math.isfinite(depth[0]) else None,"events":events})
    return {"tick":tick,"action_tick":action,"rows":rows}


def decode_strip(path, width, height, samples, lights, x, y, radius):
    path = Path(path)
    if path.stat().st_size != width*height*16:
        raise ValueError("wrong native diagnostic capture size")
    names = (*FIELDS, *(f"primary_light:{light}" for light in lights),
             *(f"reflection_light:{light}" for light in lights))
    side = 2*radius+1
    count = side*side*samples
    if len(names)>width or count>height or samples<1 or radius<0:
        raise ValueError("diagnostic strip does not fit native raster")
    if not (radius<=x<width-radius and radius<=y<height-radius):
        raise ValueError("probe neighborhood outside native raster")
    rows = []
    with path.open("rb") as f:
        for i in range(count):
            f.seek(i*width*16)
            values = list(struct.iter_unpack("<4f",f.read(len(names)*16)))
            if len(values)!=len(names) or any(v[3]!=1.0 or not all(math.isfinite(c) for c in v) for v in values):
                raise ValueError("nonfinite or incomplete GPU diagnostic record")
            p,s=divmod(i,samples)
            rows.append({"pixel":[x-radius+p%side,y-radius+p//side],"sample":s,
                         "fields":{k:list(v[:3]) for k,v in zip(names,values,strict=True)}})
    return rows


def build(repo, source, out, template, dxc, revision, x, y, radius, ticks):
    if revision != subprocess.check_output(["git","rev-parse","HEAD"],cwd=repo,text=True).strip():
        raise ValueError("diagnostic revision mismatch")
    _, raw = measure._tracked_source(repo, str(source.relative_to(repo)), revision)
    doc = json.loads(raw)
    name, graph_bytes, inputs = measure._derived_graph_source(repo,doc,revision)
    out.mkdir(parents=True,exist_ok=False)
    graph_path = out/"source.nwgraph"
    graph_path.write_bytes(graph_bytes)
    graph = compiler.load_graph(graph_path)
    root = compiler._reachable_shader_roots(graph)[0]
    oracle = film.FrameOracle(graph,root)
    if oracle.feedback or oracle.emitter or doc["rendering"]["work_profile"]!="production-v1":
        raise ValueError("probe requires stateless non-particle production")
    if any(not 0<=t<=oracle.scene.duration_ticks for t in ticks):
        raise ValueError("diagnostic tick outside film")
    lights=list(oracle.scene.lights)
    objects=list(oracle.scene.objects)
    w,h=oracle.width,oracle.height
    samples=oracle.renderer.samples
    if len(objects)>=2**24:
        raise ValueError("object ID is not exactly representable in diagnostic float records")
    if (2*radius+1)**2*samples>h or len(FIELDS)+2*len(lights)>w:
        raise ValueError("diagnostic strip exceeds native output")
    cpu = [cpu_probe(oracle,t,x,y,radius) for t in ticks]
    handoff=out/"handoff"
    handoff.mkdir()
    def save(name,data):
        (handoff/name).write_text(json.dumps(data,indent=2,allow_nan=False)+"\n",encoding="utf-8",newline="\n")
    save("cpu.json",cpu)
    emit=film.emit
    generated=set()
    def emit_probe(*args,**kwargs):
        original=emit(*args,**kwargs)
        modified=instrument(original,x,y,radius)
        generated.add(hashlib.sha256(modified.encode("utf-8")).hexdigest())
        return modified
    # The normal compiler calls emit during both lowering and integrity
    # verification. No source on disk or global product defaults are changed.
    with patch.object(film,"emit",emit_probe):
        result=measure._export(graph_path,out/"export",out/"build",template,dxc)
    a=result.artifacts[nwp.COMMON_PROFILE_ID]
    exe=out/"export"/a.executable_name
    if not generated or not exe.is_file():
        raise ValueError("instrumented native export absent")
    target=handoff/"probe.exe"
    shutil.copyfile(exe,target)
    save("probe.json",{"format":"film-pixel-probe-v1","diagnostic_only":True,
        "revision":revision,"tree":subprocess.check_output(["git","rev-parse","HEAD^{tree}"],cwd=repo,text=True).strip(),
        "production":doc["id"],"source_sha256":hashlib.sha256(raw).hexdigest(),
        "graph_source":name,"graph_sha256":hashlib.sha256(graph_bytes).hexdigest(),"derivation":inputs,
        "executable_sha256":hashlib.sha256(target.read_bytes()).hexdigest(),
        "package_sha256":hashlib.sha256(a.package_bytes).hexdigest(),
        "instrumented_source_sha256":sorted(generated),"width":w,"height":h,"samples":samples,
        "pixel":[x,y],"radius":radius,"ticks":ticks,"objects":objects,"lights":lights,"fields":list(FIELDS),
        "interpretation":{"miss_or_unvisited":-3,"light_inactive":-2,"light_backface":-1,
                          "light_unshadowed":0,"light_occluder":"object index plus one",
                          "primary_hit":"object index, distance from eye, view projection",
                          "reflection_hit":"object index, distance from reflected origin, zero"}})
    # This hosted run is only a diagnostic; its result must never replace
    # physical Ada evidence or the ordinary CPU/GPU agreement gate.
    gpu=[]
    import nw13_evidence
    for tick in ticks:
        capture=out/f"probe-{tick}.rgba32f"
        obs=nw13_evidence.smoke_observation(str(target.resolve()),
            ["--headless","--allow-software-adapter","--tick",str(tick),"--film-capture",str(capture.resolve())],
            timeout=90,failure_trace=True)
        if obs["status"]!="pass":
            save("hosted.json",{"status":"execution_failed","tick":tick,"observation":obs})
            raise ValueError("hosted diagnostic readback failed")
        rows=decode_strip(capture,w,h,samples,lights,x,y,radius)
        gpu.append({"tick":tick,"observation":obs,"rows":rows})
        capture.unlink()
        save("hosted.json",{"status":"diagnostic_only","runs":gpu})
    # An intentional sky ray is valid, including the frame just before a
    # cut. Require a real surface somewhere in this diagnostic session.
    if not any(row["fields"]["primary_hit"][0]>=0 for run in gpu for row in run["rows"]):
        raise ValueError("diagnostic did not observe an actual surface")


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--production",type=Path,required=True)
    parser.add_argument("--out",type=Path,required=True)
    parser.add_argument("--template",type=Path,required=True)
    parser.add_argument("--dxc",type=Path,required=True)
    parser.add_argument("--revision",required=True)
    parser.add_argument("--pixel",type=int,nargs=2,required=True)
    parser.add_argument("--radius",type=int,default=1)
    parser.add_argument("--tick",type=int,action="append",required=True)
    a=parser.parse_args()
    if not 0<=a.radius<=4 or len(set(a.tick))!=len(a.tick):
        parser.error("invalid diagnostic neighborhood or duplicate ticks")
    repo=Path(__file__).resolve().parents[1]
    build(repo,(repo/a.production).resolve(),a.out.resolve(),a.template.resolve(),a.dxc.resolve(),
          a.revision,*a.pixel,a.radius,a.tick)


if __name__=="__main__":
    main()
