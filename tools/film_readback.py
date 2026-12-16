"""Generated-player readback: bounded engine witness or explicit 2560x1440 qualification.
No desktop, Present, performance claim or GPU requirement.
"""
from pathlib import Path
import argparse
import array
import hashlib
import json
import math
import os
import subprocess
import time
import film_fragments as fragments
import nw03_compiler
import nw05_export
import nw13_artifact_measure as measure
import nw13_film as film
import nw13_physical_film as evidence
import nwp_package as nwp


HOSTED_EXTENT = (256, 144)
HOSTED_PARTICLE_HALO = 1


def make_graph(width=2560,height=1440,*,particles=False,particle_halo=0,history=False):
    object_=fragments.obj
    materials=[{"id":k,"base_color":[.01,.01,.01,1],"emission":emission,
                "metallic":1 if k=="silver" else 0,"roughness":0,"specular":0}
               for k,emission in (("silver",[0,0,0]),("ember",[1.05,.03,.01]),("lagoon",[.01,.83,.38]),("night",[.01,.01,.12]))]
    objects=[object_(f"copy_{i:03}","orb","night",([0,0,-2-i*.01] if i<34 else [80+i*4,0,0]),[.06]*3) for i in range(65)]
    def mirror(name,x,angle):
        m=object_(name,"sheet","silver",[x,0,0],[.42,.48,.016]);m["transform"]["rotation"]=[0,angle,0];return m
    objects += [mirror("mirror_65",0,45),mirror("mirror_66",2,-45),
                object_("ember_67","orb","ember",[2,0,1.27],[.31]*3),
                object_("occluded_68","orb","night",[-.9,0,-1],[.38]*3),
                object_("in_front_69","orb","lagoon",[-.68,0,.46],[.22]*3)]
    # The native 1440p oracle at tick 800 now exercises dynamic leaves:
    # moving foreground occluder and nonuniformly scaled rotating mirror.
    # Their target poses (and the independent expected pixels) are unchanged.
    green=next(o for o in objects if o["id"]=="in_front_69")
    green["tracks"]=[{"channel":"transform.position","value_type":"vec3","keys":[
        {"tick":0,"value":[-80,0,.46],"interpolation":"linear"},
        {"tick":800,"value":[-.68,0,.46],"interpolation":"linear"},
        {"tick":48000,"value":[80,0,.46],"interpolation":"linear"}]}]
    mirror=next(o for o in objects if o["id"]=="mirror_65")
    mirror["tracks"]=[{"channel":"transform.rotation","value_type":"vec3","keys":[
        {"tick":0,"value":[0,0,0],"interpolation":"linear"},
        {"tick":800,"value":[0,45,0],"interpolation":"linear"},
        {"tick":48000,"value":[0,-45,0],"interpolation":"linear"}]}]
    scene={"format":"nw13.scene","version":1,"tick_rate_hz":48000,"duration_ticks":48000,
       "bounds":{"minimum":[-700,-20,-20],"maximum":[700,20,20]},"lights":[],"materials":materials,"objects":objects,
       "cues":[],"cuts":[],"cameras":[{"id":"main","shots":[{"id":"mirrors","start_tick":0,"end_tick":48000,"position":[0,0,4],"target":[0,0,0],
                "projection":{"fov_degrees":58,"near":.01,"far":200,"aspect":width/height}}]}]}
    geo={"format":"nw13.geometry","schema_version":1,"root":{"id":"lib","operator":"nw.geom.union","children":[
       {"id":"orb","operator":"nw.geom.sphere","parameters":{"radius":1}},
       {"id":"sheet","operator":"nw.geom.box","parameters":{"half_extents":[1,1,1]}}]}}
    settings={"rendering":{"work_profile":"production-v1","width":width,"height":height,"max_distance":180,"epsilon":.0004,
                          "samples":2,"max_steps":160,"reflection_bounces":2,"shadows":False,"miss_radiance":[.025,.027,.042]},
              "effects":{}}
    if particles:
        # Distinct coverage, authored blend order, a partial block shared by
        # emitters, a depth-rejected sprite and a visible final velocity ID.
        for name,color in (("red_dust",[1,0,0,1]),("green_dust",[0,1,0,1]),
                           ("blue_dust",[0,0,1,1]),("hidden_dust",[1,0,1,1])):
            scene["materials"].append({"id":name,"base_color":color,"emission":[0,0,0],
                                       "metallic":0,"roughness":1,"specular":0})
        scene["cues"].append({"id":"dust_gate","kind":"flash","policy":"one-shot","tick":800})
        def dust(name,count,origin,**extra):
            return {"id":name,"material":name,"count":count,"seed":5,"origin":origin,
                    "direction":[0,1,0],"speed_min":0,"speed_max":0,"gravity":[0,0,0],
                    "lifetime_ticks":4800,"size_start":.04,"size_end":.04,**extra}
        settings["particles"]={"emitters":[
            dust("red_dust",65,[-.06,.65,2]),
            dust("green_dust",67,[.06,.65,2],active_cue={"cue":"dust_gate","duration_ticks":800}),
            dust("hidden_dust",1,[0,0,-1]),
            dust("blue_dust",1,[0,-.65,2])]}
        # Keep the expensive full-raster WARP proof at its existing shading
        # sample count; the small oracle and bin tests exercise padded halos.
        if particle_halo:
            settings["effects"]["bloom"]={"radius":particle_halo,"intensity":.1,"threshold":.5}
    if history:
        # A fixed surface with a presentation-cue flash makes stale raw
        # samples observable even when view-depth reprojection succeeds.
        scene["materials"].append({"id":"history_test","base_color":[.8,.4,.15,1],
            "emission":[0,0,0],"metallic":0,"roughness":1,"specular":0})
        objects.append(object_("history_surface","orb","history_test",[.85,0,1.3],[.25]*3))
        scene["lights"].append({"id":"history_flash","type":"point","position":[.85,0,3],
            "color":[1,.4,.2],"intensity":12,"range":4})
        scene["cues"].append({"id":"history_flash_on","kind":"flash","policy":"one-shot","tick":1200})
        scene["cuts"]=[2400]
        settings["transport_script"]={"freeze_at":3200,"resume_at":4000,
                                      "reverse_at":4800,"forward_at":5600}
        settings["flash"]={"cue":"history_flash_on","light":"history_flash","duration_ticks":1000}
        settings["effects"]["temporal_feedback"]={"weight":.3,"depth_tolerance":.04}
    return film.import_graph(geo,scene,settings,source_name="shard-reflection.nwgraph")


def controls(width=2560,height=1440,*,particles=False):
    # Native centre reaches two different mirrors then emissive object 67;
    # to its left ID 69 occludes a darker overlapping sphere (ID 68).
    v=width/2 - .68*height/(2*math.tan(math.radians(29))*(4-.46))
    result={"two-bounce-red":(width//2,height//2),"foreground-green":(round(v),height//2),"miss":(0,0)}
    if particles:
        factor=height/(4*math.tan(math.radians(29)))
        y=round(height/2-.65*factor)
        result.update({"red-bin":(round(width/2-.06*factor),y),
                       "green-bin":(round(width/2+.06*factor),y),
                       "overlap-left":(width//2-1,y),"overlap-right":(width//2,y),
                       "final-sprite":(width//2,round(height/2+.65*factor))})
    return result


def history_pixel(width,height):
    return round(width/2+.85*height/(2*math.tan(math.radians(29))*(4-1.3))),height//2


def history_cache_cases():
    # Deliberately test real varying ticks, rather than infer playback gains
    # from repeatedly rendering the same fixed-tick frame.
    return {
        "promote": ([800,1200], ["history_sample","history_reuse_current"]),
        "retain": ([800,1200,1200,1201], ["history_sample","history_reuse_current",
                                           "history_reuse_previous","history_reuse_previous"]),
        "cut": ([2000,2400], ["history_sample","history_reuse_current"]),
        "seek": ([800,1200,1201,2000,2400,800],
                 ["history_sample","history_reuse_current","history_reuse_previous",
                  "history_sample","history_reuse_current","history_sample"]),
        "zero": ([0,399,400,800], ["history_sample","history_reuse_previous",
                                  "history_reuse_previous","history_reuse_current"]),
        "transport": ([3200,3600,4000,4400,4800,5200,5600,6000],
                      ["history_sample"]+["history_reuse_current"]*7),
    }


def run_history_cache(root,template,dxc):
    """Native small-raster History reuse vs cold execution; no timing claim."""
    import struct
    import nw13_evidence
    width,height=96,64
    root.mkdir()
    graph=root/"history.nwgraph"
    graph.write_text(make_graph(width,height,particles=True,history=True),encoding="utf-8")
    result=measure._export(graph,root/"export",root/"build",template,dxc)
    a=result.artifacts[nwp.COMMON_PROFILE_ID]
    executable=str((root/"export"/a.executable_name).resolve())
    parsed=nw03_compiler.load_graph(graph)
    oracle=film.FrameOracle(parsed,nw03_compiler._reachable_shader_roots(parsed)[0])
    x,y=history_pixel(width,height)
    rect=(x,y,x+1,y+1)
    raw=oracle.sample(1200,rect)[0]
    blended=oracle.render_crop(1200,rect)
    if max(abs(raw[i]-blended[i]) for i in range(3))<.03:
        raise ValueError("History control must visibly blend at the flash onset")
    if oracle.render_crop(2400,rect)!=oracle.sample(2400,rect)[0]:
        raise ValueError("History control did not reset at its authored cut")
    expected_plan=[("dispatch" if op.opcode=="frame.dispatch" else "copy_buffer",index,
                    op.operands[3].value if op.opcode=="frame.dispatch" else 0)
                   for index,op in enumerate(a.package.frame)
                   if op.opcode in ("frame.dispatch","frame.copy_buffer")]
    proof={}
    for name,(ticks,wanted) in history_cache_cases().items():
        images={}
        modes={}
        for arm in ("reuse","cold"):
            capture=root/f"{name}-{arm}.rgba32f"
            args=["--headless","--allow-software-adapter","--gpu-stage-profile",
                  "--film-capture",str(capture.resolve())]
            for tick in ticks:args+=["--gpu-stage-tick",str(tick)]
            if arm=="cold":args+=["--gpu-stage-cold-history"]
            observation=nw13_evidence.smoke_observation(executable,args,timeout=120,failure_trace=True)
            if observation["status"]!="pass" or not capture.is_file() or capture.stat().st_size!=width*height*16:
                raise ValueError(f"{name}/{arm}: invalid native History readback: {observation}")
            rows=observation["gpu_stage_profile"]
            if any([(r["kind"],r["instruction"],r["shader"]) for r in g["stages"]
                    if not r["kind"].startswith("history_")]!=expected_plan for g in rows):
                raise ValueError(f"{name}/{arm}: non-History stages differ from the actual frame plan")
            history_rows=[[r for r in g["stages"] if r["kind"].startswith("history_")] for g in rows]
            expected=wanted if arm=="reuse" else ["history_sample"]*len(ticks)
            actual=[r[0]["kind"] if r else None for r in history_rows]
            if actual!=expected:
                raise ValueError(f"{name}/{arm}: wrong History source {actual} expected {expected}")
            for tick,rs in zip(ticks,history_rows,strict=True):
                past=max(0,tick//400-1)*400
                if any(r["stage_tick"]!=past for r in rs):
                    raise ValueError(f"{name}/{arm}: wrong absolute predecessor tick")
            images[arm]=capture.read_bytes()
            modes[arm]=actual
        if images["reuse"]!=images["cold"]:
            raise ValueError(f"{name}: cached and cold native images differ")
        actual=struct.unpack_from("<4f",images["reuse"],(y*width+x)*16)
        expected=oracle.render_crop(ticks[-1],rect)
        if not all(math.isfinite(c) for c in actual) or max(abs(a-b) for a,b in zip(actual,expected))>.02:
            raise ValueError(f"{name}: native History disagrees with independent reference {actual} vs {expected}")
        proof[name]={"ticks":ticks,"modes":modes,"image_sha256":hashlib.sha256(images["reuse"]).hexdigest(),
                     "pixel":[x,y],"actual":actual,"reference":expected}
    return {"dimensions":[width,height],"executable_sha256":evidence.sha(Path(executable)),
            "package_sha256":hashlib.sha256(a.package_bytes).hexdigest(),
            "flash_blend_reference_delta":max(abs(raw[i]-blended[i]) for i in range(3)),
            "cases":proof}



def make_tie_graph(width=96, height=64, *, native_uhd=False, sampled_uhd=False):
    """Two genuinely coincident faces with distinct materials and stable IDs."""
    if native_uhd and (width, height) != nwp.NATIVE_UHD_EXTENT:
        raise ValueError("the engine UHD fixture requires the exact admitted extent")
    scene={"format":"nw13.scene","version":1,"tick_rate_hz":48000,"duration_ticks":48000,
           "bounds":{"minimum":[-8,-8,-8],"maximum":[8,8,8]},
           "objects":[fragments.obj("first","sheet","red",[0,0,0],[1,1,1]),
                      fragments.obj("second","sheet","green",[0,0,0],[1,1,2])],
           "materials":[{"id":name,"base_color":[0,0,0,1],"emission":color,
                         "metallic":0,"roughness":1,"specular":0}
                        for name,color in (("red",[1,0,0]),("green",[0,1,0]))],
           "lights":[],"cuts":[],"cues":[],"cameras":[{"id":"main","shots":[
               {"id":"tie","start_tick":0,"end_tick":48000,"position":[0,0,4],"target":[0,0,0],
                "projection":{"fov_degrees":58,"near":.01,"far":8,"aspect":width/height}}]}]}
    geo={"format":"nw13.geometry","schema_version":1,
         "root":{"id":"sheet","operator":"nw.geom.box","parameters":{"half_extents":[1,1,1]}}}
    settings={"rendering":{"work_profile":"production-v1","width":width,"height":height,
                           "max_distance":4,"epsilon":.0004,"max_steps":32,"samples":1,
                           "reflection_bounces":0,"shadows":False,"miss_radiance":[.025,.027,.042]},
              "effects":{}}
    if native_uhd:
        settings["rendering"]["resource_budget"] = {"max_surface_bytes": nwp.NATIVE_UHD_SURFACE_BYTES}
    if sampled_uhd:
        if not native_uhd:
            raise ValueError("the sampled tie fixture is an offline native UHD proof only")
        settings["effects"]["temporal_feedback"] = {"weight": 0.25, "depth_tolerance": 0.05}
    return film.import_graph(geo,scene,settings,source_name="stable-hit-order.nwgraph")


# Explicit binary32 constants reproduce a positive tie for correctly rounded
# division and a reciprocal/multiply implementation of the normalized ray.
HIT_ORDER_CASES=(
    ("zero-mixed-scale",0,0.0,7,(1,0,0,1)),
    ("positive-mixed-scale",0,0.500370979309082,7,(1,0,0,1)),
    ("nearer-high-id",1,.25,3,(0,1,0,1)),
    ("exclusive-ray-end",-1,.5,0,(0,0,0,1)),
    ("closed-object-end",0,.25,7,(1,0,0,1)),
    ("last-float-before-ray-end",0,0.4999999701976776,1,(1,0,0,1)),
)


def hit_order_source(source):
    """Use actual emitted field and traceObject, forcing both permutations.

    Synthetic local slab subintervals on the real unit-box face let the
    test control the first local sample exactly (including a zero-width
    interval). They are not alternate broad-phase or authored scene data.
    The ordinary authored coincident faces are checked by the CPU tests;
    native Common/DXR integration is checked by physical production images.
    """
    marker="    int2 corner=int2(group.xy)*int2(GROUP_X,GROUP_Y)-BLOOM_RADIUS;"
    if (source.count(marker)!=1 or "#define RAY_SAMPLES " not in source
            or "#define FILM_CAPTURE_DEPTH 0" not in source
            or "#define OBJECT_COUNT 2u" not in source
            or source.count("bool traceObject(")!=1):
        raise ValueError("hit-order proof requires the expected stateless production shader")
    return source[:source.index(marker)]+r"""
    if(pixel.x>=FRAME_WIDTH || pixel.y>=FRAME_HEIGHT)return;
    float3 value=0;
    if(pixel.x<12u && pixel.y<2u){
        uint testCase=pixel.x/2u;
        bool reverse=(pixel.x&1u)!=0u;
        float scaleA=1.0, startA=.25, startB=.25, rayEnd=2.0;
        if(testCase==0u){scaleA=2.0;startA=0.0;startB=0.0;}
        if(testCase==1u){
            scaleA=asfloat(0x3dcdaec5u);
            startA=asfloat(0x3d4dd5d7u);
            startB=asfloat(0x3f001850u);
        }
        if(testCase==2u){startA=.75;startB=.25;}
        if(testCase==3u){startA=.5;startB=.5;rayEnd=.5;}
        if(testCase==5u){startA=asfloat(0x3effffffu);startB=.5;rayEnd=.5;}
        // Tangent ray on y=1: all samples inside these explicit
        // subintervals are on the actual emitted unit-box field.
        float3 origin=0,ray=float3(1,0,0);
        ObjectFrame a=(ObjectFrame)0;
        a.inverse=float4x4(scaleA,0,0,0, 0,1,0,1, 0,0,1,0, 0,0,0,1);
        a.low=float3(startA,-1,-1);
        a.high=float3(testCase==4u?startA:1.0,1,1);
        a.stepScale=.95;a.fieldId=0u;
        ObjectFrame b=a;
        b.inverse=float4x4(1,0,0,0, 0,1,0,1, 0,0,1,0, 0,0,0,1);
        b.low.x=startB;b.high.x=testCase==4u?startB:1.0;
        Hit initial=(Hit)0;initial.distance=rayEnd;initial.objectId=0xffffffffu;
        Hit onlyA=initial,onlyB=initial,chosen=initial;
        bool validA=traceObject(a,0u,origin,ray,0,rayEnd,onlyA);
        bool validB=traceObject(b,1u,origin,ray,0,rayEnd,onlyB);
        if(reverse){
            traceObject(b,1u,origin,ray,0,rayEnd,chosen);
            traceObject(a,0u,origin,ray,0,rayEnd,chosen);
        }else{
            traceObject(a,0u,origin,ray,0,rayEnd,chosen);
            traceObject(b,1u,origin,ray,0,rayEnd,chosen);
        }
        uint flags=(validA?1u:0u)+(validB?2u:0u);
        if(validA && validB && onlyA.distance==onlyB.distance)flags+=4u;
        if(pixel.y==0u){
            value=float3(chosen.objectId==0xffffffffu?-1.0:float(chosen.objectId),chosen.distance,float(flags));
        }else if(chosen.objectId!=0xffffffffu){
            value=materialAt(chosen.objectId).emission;
        }
    }
    outputImage.Store4((pixel.x+FRAME_WIDTH*pixel.y)*16,asuint(float4(value,1)));
}
"""


def run_hit_order(root,template,dxc):
    """Real native shader proof of exact distance/ID selection, not a timing test."""
    import struct
    from unittest.mock import patch
    root.mkdir()
    graph=root/"hit-order.nwgraph"
    graph.write_text(make_tie_graph(),encoding="utf-8",newline="\n")
    emit=film.emit
    generated=set()
    def proof_emit(*args,**kwargs):
        shader=hit_order_source(emit(*args,**kwargs))
        generated.add(hashlib.sha256(shader.encode("utf-8")).hexdigest())
        return shader
    with patch.object(film,"emit",proof_emit):
        result=measure._export(graph,root/"export",root/"build",template,dxc)
    a=result.artifacts[nwp.COMMON_PROFILE_ID]
    exe=root/"export"/a.executable_name
    if not generated:
        raise ValueError("native hit-order proof shader was not emitted")
    width,height=96,64
    capture=measure._capture(exe,root,(width,height),tick=0)
    if capture["status"]!="pass":
        raise ValueError("native hit-order proof failed execution")
    raw,_=measure._read_capture(root/capture["capture"],(width,height))
    observed={}
    for i,(name,winner,distance,flags,material) in enumerate(HIT_ORDER_CASES):
        expected=(float(winner),distance,float(flags),1.0)
        rows=[]
        for order in range(2):
            x=2*i+order
            actual=struct.unpack_from("<4f",raw,x*16)
            color=struct.unpack_from("<4f",raw,(width+x)*16)
            if actual!=expected or color!=material:
                raise ValueError(f"{name} order {order}: {actual}, {color} != {expected}, {material}")
            rows.append({"order":"reverse" if order else "forward","hit":actual,"material":color})
        observed[name]=rows
    return {"execution":"headless_instrumented_common_d3d12","dimensions":[width,height],
            "executable_sha256":evidence.sha(exe),"package_sha256":hashlib.sha256(a.package_bytes).hexdigest(),
            "instrumented_source_sha256":sorted(generated),"capture_sha256":hashlib.sha256(raw).hexdigest(),
            "cases":observed}


def run(root,template,dxc,revision,*,bounded=False):
    if bounded:
        with nw05_export.ci_functional_build():
            return _run(root,template,dxc,revision,bounded=True)
    return _run(root,template,dxc,revision,bounded=False)


def _run(root,template,dxc,revision,*,bounded):
    if os.name!="nt":raise RuntimeError("requires real Windows D3D12")
    config=nw05_export._template_build_configuration(template)
    fast=config["NW_CI_FAST_BUILD"].upper()=="ON"
    if fast and not bounded:raise ValueError("full raster qualification requires the production template")
    if revision!=subprocess.check_output(["git","rev-parse","HEAD"],text=True).strip():raise ValueError("readback revision mismatch")
    width,height=HOSTED_EXTENT if bounded else (2560,1440)
    root.mkdir(parents=True,exist_ok=False)
    graph=root/"shard-reflection.nwgraph"
    graph.write_text(make_graph(width,height,particles=True,particle_halo=HOSTED_PARTICLE_HALO if bounded else 0),encoding="utf-8")
    t=time.perf_counter();result=measure._export(graph,root/"export",root/"build",template,dxc)
    elapsed=time.perf_counter()-t;a=result.artifacts[nwp.COMMON_PROFILE_ID]
    parsed=nw03_compiler.load_graph(graph);oracle=film.FrameOracle(parsed,nw03_compiler._reachable_shader_roots(parsed)[0])
    # Avoid allocating millions of boxed Python floats just to verify a handful
    # of independent observables. The file length verifies a real native raster.
    output=root/"frame.rgba32f"
    import nw13_evidence
    obs=nw13_evidence.smoke_observation(str((root/"export"/a.executable_name).resolve()),
        ["--tick","800","--headless","--allow-software-adapter","--gpu-stage-profile",
         "--film-capture",str(output.resolve())],timeout=240,failure_trace=True)
    if obs["status"]!="pass" or not output.is_file() or output.stat().st_size!=width*height*16:
        raise ValueError(f"missing or failed exact-size headless readback: {obs}")
    # Exercise the actual native query heap/readback while preserving the
    # independent pixel oracle. WARP stage timings are never Ada evidence.
    profile=obs["gpu_stage_profile"]
    expected_sequence=[("dispatch" if op.opcode=="frame.dispatch" else "copy_buffer",index,
               op.operands[3].value if op.opcode=="frame.dispatch" else 0)
              for index,op in enumerate(a.package.frame)
              if op.opcode in ("frame.dispatch","frame.copy_buffer")]
    if (len(profile)!=1 or profile[0]["render_tick"]!=800 or
            [(r["kind"],r["instruction"],r["shader"]) for r in profile[0]["stages"]]!=expected_sequence):
        raise ValueError("native GPU stage profile does not match the emitted frame plan")
    import struct
    observations={}
    with output.open("rb") as f:
        for label,(x,y) in controls(width,height,particles=True).items():
            rect=(x,y,x+1,y+1);expected=oracle.render_crop(800,rect)
            f.seek((width*y+x)*16);actual=struct.unpack("<4f",f.read(16))
            if not all(math.isfinite(c) for c in actual) or max(abs(a-b) for a,b in zip(actual,expected))>.02:
                raise ValueError(f"{label} native readback disagrees at {(x,y)}: {actual} vs {expected}")
            observations[label]={"pixel":[x,y],"reference":expected,"actual":actual}
    # The independent oracle must actually exercise the particle controls.
    if not (observations["red-bin"]["actual"][0]>.7 and
            observations["green-bin"]["actual"][1]>.7 and
            observations["final-sprite"]["actual"][2]>.7 and
            observations["two-bounce-red"]["actual"][0]>1):
        raise ValueError("native particle control is not visible or depth rejection changed")
    verified={"revision":revision,"tree":subprocess.check_output(["git","rev-parse","HEAD^{tree}"],text=True).strip(),
              "dimensions":[width,height],"execution":"headless_common_d3d12_with_software_allowed","export_wall_s":elapsed,
              "manifest_sha256":a.manifest["manifest_sha256"],"capture_sha256":evidence.sha(output),"observed":observations,
              "gpu_stage_profile_schema":"NW_GPU_STAGE_V1","gpu_stage_sequence":expected_sequence,
              "executable_sha256":evidence.sha(root/"export"/a.executable_name),"package_sha256":hashlib.sha256(a.package_bytes).hexdigest()}
    if bounded:
        verified["scope"]="bounded-engine"
        verified["build_profile"]="ci-fast-no-lto" if fast else "release"
    verified["history_sample_reuse"]=run_history_cache(root/"history-cache",template,dxc)
    verified["stable_hit_order"]=run_hit_order(root/"hit-order",template,dxc)
    from film_media_proof import native as native_media
    verified["bounded_media"]=native_media(root/"bounded-media",template,dxc)
    (root/"evidence.json").write_text(json.dumps(verified,indent=2)+"\n",encoding="utf-8")


if __name__=="__main__":
    parser=argparse.ArgumentParser();parser.add_argument("--out",type=Path,required=True);parser.add_argument("--template",type=Path,required=True)
    parser.add_argument("--dxc",type=Path,required=True);parser.add_argument("--revision",required=True)
    parser.add_argument("--bounded",action="store_true",help="256x144 neutral engine witness, not full-raster qualification")
    args=parser.parse_args()
    run(args.out,args.template,args.dxc,args.revision,bounded=args.bounded)
