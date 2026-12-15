"""One exact-Common-bound editable Cube DXR comparison payload."""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from hashlib import sha256
import json
from math import isfinite
from pathlib import Path
import re
import shutil
import struct
import subprocess
import sys
import tempfile

import nw03_compiler as compiler
import nw13_film
import nw20_composition as composition
import nw20_whole_film as whole
import nw21_whole_uhd_batch as evidence
import nw21_whole_uhd_promotion as prior
import nw23_ray_sources as rays
import nw23_warp_fixture as warp
import nwp_package as nwp

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"tools/ci"))
import cube_delivery
import payload
import product_plan
import nw21_uhd_production_identity as production_identity

SCHEMA="nw23.dxr.comparison.v1"
SIDE="nw23-dxr.bin"
MANIFEST="nw23-dxr-manifest.json"
PLAYER="the-cube-nw23-dxr.exe"
COLLECTOR="run-nw23-dxr.ps1"
RAY_ENTRIES={"CSMain","FilmSurfaceDofDepth"}
PE_TYPE,PE_ID=257,101
ROOT_SERIALIZER="NW23_ROOT_SERIALIZER=verified parameters:6 cost:11 hardware:not_run"
WARP_SMOKE_SWITCH="--nw23-verify-fallback-smoke"
WARP_UHD_READBACK_BYTES=3840*2160*16
WARP_SMOKE_FRAME=f"NW23_WARP_FRAME=role:native-smoke width:{warp.WIDTH} height:{warp.HEIGHT} tick:0 frames:1 dxr_dispatches:0"
WARP_SMOKE_RETIRED="NW23_WARP_RETIRED=role:native-smoke exit:0"
WARP_SMOKE_READBACK=f"NW23_WARP_READBACK=role:native-smoke bytes:{warp.OUTPUT_BYTES} sha256:{warp.ORACLE_SHA256}"
WARP_SMOKE_ASSET=re.compile(
    rf"NW23_WARP_FIXTURE=role:native-smoke width:{warp.WIDTH} height:{warp.HEIGHT} "
    r"package_sha256:[a-f0-9]{64} bytes:[1-9][0-9]{0,4}"
)
WARP_FORCED_CAPABILITY=re.compile(r"NW23_DXR_CAPABILITY=sm65:([01]) tier11:([01]) device5:([01]) actual:([01]) forced_mask:1")
WARP_SMOKE_FIXED=frozenset((WARP_SMOKE_FRAME,WARP_SMOKE_RETIRED,WARP_SMOKE_READBACK))
PROOF_INPUT_ROLE="nw23-dxr-windows-input.v1"
PROOF_OUTPUT_ROLE="nw23-dxr-verified-comparison.v1"
PRODUCTION_PROOF="nw23-production-proof.json"
# D3D_SHADER_REQUIRES_RAYTRACING_TIER_1_1 is the retail SFI0 bit.
# Microsoft GetRequiresFlags, not the legacy Common-only validator label.
RAY_TIER_1_1=0x00100000
SIDE_MAX=16*1024*1024
MAX_CUES=64
MAX_BOXES=32768
MAX_PARENT_WORDS=32768
MAX_VARIANTS=2*MAX_CUES
HEADER=struct.Struct("<4s7I32s")
CUE=struct.Struct("<6I")
ROW=struct.Struct("<4I")
BOX=struct.Struct("<6f")
WORD=struct.Struct("<I")


class ComparisonContractError(ValueError):
    """Fixed source-defined contract language; no external values."""


def require(ok,why):
    if not ok:
        raise ComparisonContractError("NW-23: "+why)


def digest(data):
    return sha256(data).hexdigest()


def values(operation):
    return tuple(value.value for value in operation.operands)


def graph(path):
    document,issues=compiler.parse_graph_text(path.read_text(encoding="utf-8"),source_name=str(path.resolve()))
    require(document is not None and not issues,"invalid editable graph")
    return document,composition.read(document)


def choose_routes(cases):
    """Match the native reader: reserve all world AABBs, then admit eligible
    fine cut tables greedily in exact ordinary cue order. A bound exceeded by
    one cue never invalidates its ordinary world path or later small cues.
    """
    boxes=MAX_BOXES-sum(c["as_world_bounds"] for c in cases)
    words=MAX_PARENT_WORDS
    require(boxes>=0,"world acceleration bounds exceed the comparison sidecar limit")
    for c in cases:
        part=c["partition"]
        if part is None:
            c["ray_route"]="world"
        elif not rays.fine_partition_eligible(part):
            c["ray_route"]="partition-broad"
        else:
            n=len(part.planes)
            if n>boxes or n>words:
                c["ray_route"]="partition-broad"
            else:
                c["ray_route"]="partition-fine"
                boxes-=n;words-=n
        cut,parent=rays.fine_cut_boxes(part) if c["ray_route"]=="partition-fine" else ((),())
        require(len(cut)==len(parent) and
                len(cut)==(len(part.planes) if c["ray_route"]=="partition-fine" else 0),
                "partition acceleration layout drift")
        c["as_partition_cut_bounds"]=len(cut)
        c["boxes"]+=cut
        c["parents"]=parent


def ordinary_sources(document,film,model,extent,*,generic=False,optimization="O2"):
    """Reuse the actual ordinary exporter lowering and bind its exact source plan."""
    require(1<=len(film.clips)<=MAX_CUES and film.end==film.score_end,
            "DXR needs a contiguous native film within the comparison bounds")
    reference=whole.uses_reference_lowering(document)
    params={p.name:p.value for p in model.parameters}
    require(model.audio_song==film.score and
            params["nw.buffer.init.8"]==whole.overlay_atlas(film,extent) and
            tuple(int.from_bytes(params[f"nw05.present.{axis}"],"little") for axis in ("width","height"))==extent,
            "different score, titles or native extent in ordinary export")
    start=[i for i,op in enumerate(model.frame) if op.opcode=="frame.select_cue"]
    require(len(start)==len(film.clips),"ordinary package cue schedule differs from the graph")
    end=start[1:]+[len(model.frame)]
    sources=[]; cases=[]
    depth_end="FilmSurfaceDofDepth"
    for i,(clip,a,b) in enumerate(zip(film.clips,start,end,strict=True)):
        first=len(sources)+1
        data,_scratch,entries,block=whole.scene_program(clip,i,16+i,first,extent,partition_stack=reference,
                    near_first=reference,height_cache=reference,pre_height_cache=reference,portable_scene=not reference)
        require(tuple(block)==tuple(model.frame[a:a+len(block)]) and
                data==params[f"nw.buffer.init.{16+i}"],"ordinary scene or frame program drift")
        sources.extend(entries)
        dispatches=[dict(instruction=j,shader=values(op)[-1],
                        entry=model.shaders[values(op)[-1]-1].entry_point,groups=list(values(op)[:3]))
                    for j,op in enumerate(model.frame[a:b],a) if op.opcode=="frame.dispatch"]
        present,=[j for j,op in enumerate(model.frame[a:b],a) if op.opcode=="frame.present"]
        child,errors=compiler.parse_graph_text(clip.graph,source_name=clip.target)
        require(child is not None and not errors,"linked clip could not be re-admitted")
        root,=compiler._reachable_shader_roots(child)
        (_script,_recipes,bounds,scene,settings,_particles),_,_=nw13_film.admit_film(
            child,root,composition_extent=None if extent==(1920,1080) else extent,portable_scene=not reference)
        if scene.film_projected_surfaces:
            raise ValueError("projected_surface fields require Common, not inline DXR")
        for feature in nw13_film.common_keys(settings):
            if feature in settings:
                raise ValueError(f"{feature} requires the ordinary Common renderer without inline DXR")
        if scene.film_solid_surfaces:
            raise ValueError("solid-surface fields require Common, not inline DXR")
        if scene.film_screen_layers:
            raise ValueError("screen_layers requires Common, not inline DXR")
        surface=scene.film_surfaces or {}
        part=surface.get("partition")
        world=tuple(tuple((*lo,*hi)) for lo,hi in nw13_film._swept_candidate_bounds(
                    scene,bounds,settings["rendering"]["epsilon"]))
        kinds=sorted({spec["kind"] for spec in surface.get("objects",{}).values()}) or ["implicit"]
        if surface.get("layer_blend") is not None:
            kinds.append("ordered_layers")
        points=evidence.PROBES[i] if not generic and len(film.clips)==15 else ()
        points=tuple((tick,n) for tick,n in points if clip.start<=tick<clip.end)
        if not points:
            points=((clip.start+(clip.end-clip.start)//2,3),)
        parity=[*([clip.start-1] if clip.start>0 else []),clip.start,
                *(t for t,_ in points),clip.end-1,
                *([clip.end] if clip.end<film.end else []),points[0][0]]
        ray_slots=[d["shader"] for d in dispatches if d["entry"] in RAY_ENTRIES]
        require(ray_slots and len(ray_slots)<=2 and dispatches[-1]["entry"]=="FilmCompose",
                "unexpected ray or output program")
        expected_depth=bool(surface.get("screen") and surface["screen"]["depth_of_field"])
        require(expected_depth==any(d["entry"]==depth_end for d in dispatches),"DoF depth is not represented")
        cases.append(dict(index=i,name="c_outro" if not generic and i==len(film.clips)-1 and clip.label=="; outro" else clip.label,
                         begin=clip.start,end=clip.end,local_begin=clip.local_start,
                         points=[dict(tick=t,repeats=9) for t,_ in points],parity=parity,
                         schedule=dispatches,present=present,ray_slots=ray_slots,geometry=kinds,
                         as_world_bounds=len(world),boxes=world,partition=part))
    choose_routes(cases)
    # Identical local cut layouts share the same static BLAS even when their
    # authored world animates differently. The world prefix is a broad-phase
    # hint; unioning it can only add work, never remove a correct hit.
    sharing={}
    for c in cases:
        k=c["as_world_bounds"]
        if c["as_partition_cut_bounds"]:
            sharing.setdefault((k,c["boxes"][k:],c["parents"]),[]).append(c)
    for (count,local,_), peers in sharing.items():
        union=tuple(tuple((min if j<3 else max)(c["boxes"][i][j] for c in peers) for j in range(6))
                    for i in range(count))
        for c in peers:
            c["boxes"]=union+local
    # Emit a receipt of actual identical static bytes, not a per-frame GPU
    # refit claim. The runtime confirms allocation/reuse on its own device.
    groups={}
    for c in cases:
        key=(tuple(BOX.pack(*box) for box in c["boxes"]),c["parents"])
        c["as_static_group"]=groups.setdefault(key,len(groups))
    sources.append(whole.linked_overlay(film,extent,reference))
    key=lambda ss:[(s.hlsl_sha256,s.entry_point,s.target) for s in ss]
    fingerprint={"graph":document.semantic_identity().digest,"dxil":model.capability.toolchain_dxc_version,
                 "optimization":optimization,"scenes":[c.sources for c in film.clips],
                 "shaders":key(sources),"overlay_sha256":digest(params["nw.buffer.init.8"]),
                 "score_sha256":digest(film.score)}
    if reference and extent==(3840,2160) and optimization=="O2":
        sources,changed=prior.specialize(sources,fingerprint,model.frame,model.resources,model.parameters)
        if changed:
            fingerprint["shaders"]=key(sources)
    require(model.capability.compiler_fingerprint=="sha256:v1:"+digest(nwp.canonical_json_bytes(fingerprint)),
            "editable graph source does not rebind the ordinary Common export exactly")
    require([(r.shader_id,r.entry_point,r.target) for r in model.shaders]==
            [(i,s.entry_point,s.target) for i,s in enumerate(sources,1)],
            "sidecar entries differ from the ordinary shader schedule")
    return sources,cases


def pack_sidecar(common,cases,shaders):
    """Canonical little-endian resource, independent of host C++ layout."""
    cue_rows=bytearray();box_data=bytearray();shader_rows=bytearray();payload=bytearray();parent_data=bytearray()
    shaders_by_id={slot:(cue,data) for slot,cue,data in shaders}
    require(len(shaders_by_id)==len(shaders),"duplicate ray slot")
    for case in cases:
        b=case["boxes"]
        parents=case.get("parents",())
        cue_rows+=CUE.pack(case["begin"],case["end"],len(box_data)//BOX.size,len(b),
                           len(parent_data)//WORD.size,len(parents))
        for value in parents:
            parent_data.extend(WORD.pack(value))
        for coords in b:
            require(len(coords)==6 and all(isfinite(f) for f in coords)
                    and all(coords[i]<coords[i+3] for i in range(3)),"invalid finite acceleration bounds")
            packed=BOX.pack(*coords)
            r=BOX.unpack(packed)
            require(all(isfinite(f) for f in r) and all(r[i]<r[i+3] for i in range(3)),
                    "packed acceleration box collapsed")
            box_data.extend(packed)
        for slot in case["ray_slots"]:
            i,data=shaders_by_id.pop(slot)
            require(i==case["index"] and len(data)%4==0 and data[:4]==b"DXBC","invalid DXIL payload order")
            shader_rows+=ROW.pack(slot,i,len(payload),len(data))
            payload.extend(data)
    require(not shaders_by_id,"unbound optional shader payload")
    header=HEADER.pack(b"NWD2",2,len(cue_rows)//CUE.size,len(shader_rows)//ROW.size,
                       len(box_data)//BOX.size,len(parent_data)//WORD.size,len(payload),0,sha256(common).digest())
    raw=bytes(header+cue_rows+shader_rows+box_data+parent_data+payload)
    inspect_sidecar(raw,common)
    return raw


def inspect_sidecar(raw,common):
    require(HEADER.size<=len(raw)<=SIDE_MAX,"bounded sidecar extent")
    magic,version,nc,ns,nb,nw,payload,reserved,sha=HEADER.unpack_from(raw)
    require(magic==b"NWD2" and version==2 and reserved==0 and 1<=nc<=MAX_CUES and nc<=ns<=MAX_VARIANTS
            and nc<=nb<=MAX_BOXES and nw<=MAX_PARENT_WORDS and sha==sha256(common).digest(),
            "sidecar header or Common SHA mismatch")
    shader_start=HEADER.size+nc*CUE.size
    box_start=shader_start+ns*ROW.size
    word_start=box_start+nb*BOX.size
    begin=word_start+nw*WORD.size
    require(begin+payload==len(raw),"sidecar byte inventory drift")
    cues=list(CUE.iter_unpack(raw[HEADER.size:shader_start]))
    variants=list(ROW.iter_unpack(raw[shader_start:box_start]))
    boxes=list(BOX.iter_unpack(raw[box_start:word_start]))
    parent=[n for n, in WORD.iter_unpack(raw[word_start:begin])]
    cursor=words=end=0
    for start,stop,first,count,w,n in cues:
        require(start==end and stop>start and first==cursor and 0<count<=nb-cursor
                and w==words and 0<=n<=min(nw-words,4096,count-1),"invalid sidecar half-open cue order")
        if n:
            require(parent[w]&0xffff==0xffff and all(((v&0xffff)>>1)<i for i,v in enumerate(parent[w+1:w+n],1))
                    and all(i<=v>>16<n for i,v in enumerate(parent[w:w+n])),
                    "noncanonical forward partition ancestry or subtree range")
        cursor+=count;words+=n;end=stop
    require(cursor==nb and words==nw and
            all(all(isfinite(x) for x in b) and all(b[i]<b[i+3] for i in range(3)) for b in boxes),
            "sidecar box order or finite extent drift")
    previous=(-1,0);at=0;counts=[0]*nc
    out=[]
    for slot,i,offset,size in variants:
        require(0<=i<nc and slot>0 and (i,slot)>previous and offset==at and size%4==0
                and 0<size<=payload-at,"invalid ordered shader table")
        blob=raw[begin+at:begin+at+size]
        v=compiler.validate_dxil_container(blob,reject_debug_reflection=True,qualified_shader_model="cs_6_5")
        require(v["shader_model"]=="cs_6_5" and not v["is_test_container"]
                and (v["feature_flags"] & RAY_TIER_1_1)!=0,"nonqualified DXIL ray program")
        counts[i]+=1;at+=size;previous=i,slot
        out.append(dict(id=slot,cue=i,dxil_sha256=digest(blob),bytes=size))
    require(at==payload and all(1<=n<=2 for n in counts) and len({r["id"] for r in out})==ns,
            "sidecar shader coverage mismatch")
    return cues,out


def write_resource_script(path,output):
    # Match the ordinary exporter: the pragma selects UTF-8 for both
    # absolute resource paths, even from a localized source or build folder.
    path.write_text('#pragma code_page(65001)\n'
        +f'100 RCDATA "{(output/"the_cube.nwp").resolve().as_posix()}"\n'
        +f'{PE_ID} {PE_TYPE} "{(output/SIDE).resolve().as_posix()}"\n'
        +f'{warp.RESOURCE_ID} {warp.RESOURCE_TYPE} "{(output/warp.NAME).resolve().as_posix()}"\n',encoding="utf-8",newline="\n")


def compile_bound_sidecar(raw,cases,sources,temp,binary,pin,dev,optimization="O2"):
    jobs=[(slot,c) for c in cases for slot in c["ray_slots"]]
    def compile_one(pair):
        slot,c=pair
        original=sources[slot-1]
        hlsl=rays.specialize_fine_trace(original.hlsl,c["partition"],c["parents"])
        shader=replace(original,target="cs_6_5",hlsl=hlsl)
        compiled=compiler.compile_generated_shader(shader,temp/f"{slot}.dxil",dxc_executable=binary,
                     optimization=optimization,pinned_dxc_version=pin,allow_unpinned_dxc=dev,
                     qualified_shader_model="cs_6_5")
        return slot,c["index"],compiled["blob"]
    with ThreadPoolExecutor(max_workers=2) as pool:
        compiled=list(pool.map(compile_one,jobs))
    return pack_sidecar(raw,cases,compiled)


def prepare(graph_path,assets,output,dxc,dev=False):
    ordinary=json.loads(cube_delivery._load(assets/"composition.json",1024*1024))
    # A relocated edited graph has used neutral filenames since NW-29. The
    # legacy release proof still accepts only its independently sealed Cube.
    filename=ordinary.get("package_file","the_cube.nwp")
    require(filename=="the_cube.nwp" or (dev and filename=="film.nwp"),"unexpected ordinary package name")
    header="cube_assets.h" if filename=="the_cube.nwp" else "film_assets.h"
    raw=cube_delivery._load(assets/filename,nwp.MAX_PACKAGE_BYTES)
    profile,extent=ordinary["render_profile"],tuple(ordinary["render_extent"])
    require(whole.RENDER_PROFILES.get(profile)==extent and ordinary["package_sha256"]==digest(raw),
            "ordinary export metadata mismatch")
    document,film=graph(graph_path)
    package=nwp.decode_package(raw,allow_dev=dev)
    sources,cases=ordinary_sources(document,film,package,extent)
    binary=compiler.resolve_dxc(dxc)
    require(binary is not None,"offline DXC is required")
    version=compiler.query_dxc_version(binary)
    pin=compiler.load_pinned_dxc_version(ROOT)
    require(version==package.capability.toolchain_dxc_version and (dev or pin in version),
            "ordinary and DXR must use the same pinned build of DXC")
    require(output!=assets and not output.exists() and not output.is_symlink() and
            not any(c in output.resolve().as_posix() for c in '"\r\n'),"output must be a distinct fresh directory")
    output.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".nw23-",dir=output.parent) as tmp:
        temp=Path(tmp)
        stage=temp/"assets";stage.mkdir()
        side=compile_bound_sidecar(raw,cases,sources,temp,binary,pin,dev)
        cue_rows,shader_rows=inspect_sidecar(side,raw)
        (stage/"the_cube.nwp").write_bytes(raw)
        (stage/SIDE).write_bytes(side)
        (stage/"cube_assets.h").write_bytes(cube_delivery._load(assets/header,128*1024))
        fixture,fixture_info=warp.build(binary,version,dev=dev)
        (stage/warp.NAME).write_bytes(fixture)
        with (stage/"nw23_warp_fixture_info.h").open("w",encoding="ascii",newline="\n") as header:
            print("#pragma once",file=header)
            print(f'inline constexpr char kNw23WarpSmokePackageSha256[]="{fixture_info["package_sha256"]}";',file=header)
            print(f'inline constexpr std::size_t kNw23WarpSmokePackageBytes={len(fixture)}u;',file=header)
        write_resource_script(stage/"cube_assets.rc",output)
        data=dict(schema=SCHEMA,release=not dev,package=digest(raw),sidecar_sha256=digest(side),
                  score=digest(film.score),extent=list(extent),dxc=version,shader_slots=shader_rows,
                  warp_fixture=fixture_info,
                  cases=[{k:v for k,v in c.items() if k not in {"boxes","partition","parents"}} for c in cases])
        require(len(cue_rows)==len(data["cases"]),"sidecar cue rows missing")
        (stage/MANIFEST).write_text(json.dumps(data,sort_keys=True,indent=2)+"\n",encoding="utf-8",newline="\n")
        stage.rename(output)
    print(f"NW23_DXR_PREPARE=ok cues:{len(cases)} shaders:{len(shader_rows)} sidecar_sha256:{digest(side)}")


# Keep the seal failure actionable without printing captured paths, raw driver
# strings, arbitrary process output or unfiltered diagnostics in public CI.
PROBE_RECORD=re.compile(
    r"NW23_(?:WARP_PHASE=(?:initialize|frame|readback|retire)"
    r"|DXR_CAPABILITY=sm65:[01] tier11:[01] device5:[01] actual:[01] forced_mask:[01]"
    r"|FALLBACK=requested:auto reason:optional_capability_unsupported exit:[0-9]{1,3}"
    r"|BACKEND=requested:(?:auto|common|dxr) actual:(?:common|dxr)"
    r"|FALLBACK_CONTROL=software gate:forced_unsupported actual:common frames:1"
    r"|DXR_FALLBACK=verified hardware:not_run"
    r"|CUE_ROUTE=cue:[0-9]{1,2} route:(?:world|partition-fine|partition-broad))"
)
STARTUP_RECORD=re.compile(
    r"NW23_STARTUP_FAILURE=phase:(?:root|pso|display_root|display_pso|capability|as_(?:setup|query|query_readback|aabb_upload|"
    r"parent_upload|parent_table|blas|instance_upload|tlas|scratch|submit)) "
    r"op:(?:layout|serialize|serialized_blob|create|object|create_compute_pipeline|check_shader_model|"
    r"check_options5|query_device5|query_list4|reset_allocator|reset_list|close_list|signal|retire|"
    r"timestamp_frequency|create_query_heap|extent|allocation_info|create_resource|map_upload|prebuild|"
    r"gpu_address|mapped_pointer|map_readback|timestamp_order) id:[0-9]{1,10} "
    r"exit:(?:22|24|33|34|41|42|50|51|52|60|61) hr:(?:na|0x[0-9A-F]{8}) removed:(?:na|0x[0-9A-F]{8})"
)
PROBE_FAILURE=re.compile(
    r'NW20_GRAPHICS_FAILURE=cue:(?:[0-9]{1,2}|whole_film)(?: name:"[^"\r\n]*")? '
    r'resource:[0-9]{1,4} phase:(nw23_warp_[a-z_]{1,40}) tick:[0-9]{1,10} '
    r'(?:cue_start:[0-9]{1,10} )?exit:([0-9]{1,3}\([A-Za-z]{1,50}\))'
)
WARP_FENCE_PREFIX="NW23_WARP_FENCE="
WARP_FENCE_RECORD=re.compile(
    r"NW23_WARP_FENCE=phase:frame outcome:(?P<outcome>invalid|removed_before|event_failed|timeout|wait_failed|unexpected) "
    r"requested:(?P<requested>[1-9][0-9]{0,19}) "
    r"before:(?P<before>[0-9]{1,20}|na) after:(?P<after>[0-9]{1,20}|na) deadline_ms:5000 "
    r"wait:(?P<wait>0x[0-9A-F]{8}|na) elapsed_us:(?P<elapsed>[0-9]{1,20}|na) "
    r"event_hr:(?P<event>0x[0-9A-F]{8}|na) win32:(?P<win32>0x[0-9A-F]{8}|na) "
    r"removed:(?:0x[0-9A-F]{8}|na) vendor:[0-9A-F]{8} device:[0-9A-F]{8} build:(?P<build>[0-9]{1,10}) "
    r"driver:(?P<driver>(?:[0-9]{1,5}\.){3}[0-9]{1,5}|na)"
)


def warp_fence_record(row):
    match=WARP_FENCE_RECORD.fullmatch(row)
    if not match:
        return False
    r=match.groupdict()
    ints={k:None if r[k]=="na" else int(r[k]) for k in ("requested","before","after","elapsed")}
    maximum=(1<<64)-1
    if (any(v is not None and v>maximum for v in ints.values()) or int(r["build"])>=1<<32
            or (r["driver"]!="na" and any(int(part)>65535 for part in r["driver"].split(".")))):
        return False
    outcome=r["outcome"]
    if outcome in {"invalid","removed_before","event_failed"}:
        if r["wait"]!="na" or r["win32"]!="na" or ints["elapsed"] is not None:
            return False
        if outcome=="invalid":
            return ints["before"] is None and r["event"]=="na"
        if outcome=="removed_before":
            return ints["before"]==maximum and r["event"]=="na"
        return (ints["before"] is not None and ints["before"]<ints["requested"]
                and r["event"]!="na" and int(r["event"],16)>=1<<31)
    if (ints["before"] is None or ints["before"]>=ints["requested"] or r["event"]=="na"
            or int(r["event"],16)>=1<<31):
        return False
    if outcome=="timeout":
        return r["wait"]=="0x00000102" and r["win32"]=="na"
    if outcome=="wait_failed":
        return r["wait"]=="0xFFFFFFFF" and r["win32"]!="na"
    return r["wait"] not in {"na","0x00000000","0x00000102","0xFFFFFFFF"} and r["win32"]=="na"



WARP_OBSERVATION_PREFIX="NW23_WARP_OBSERVATION="
WARP_LATE_IO_PREFIX="NW23_WARP_LATE_IO="
WARP_TERMINAL_PREFIX="NW23_WARP_TERMINAL="
WARP_TERMINAL_UNRESOLVED=WARP_TERMINAL_PREFIX+"policy:process_exit reason:unresolved_frame exit:50"
WARP_TERMINAL_READBACK=WARP_TERMINAL_PREFIX+"policy:process_exit reason:unverified_readback exit:50"
WARP_TERMINAL_PROBE_READBACK=WARP_TERMINAL_PREFIX+"policy:process_exit reason:unverified_probe_readback exit:"
WARP_TERMINAL_PROBE_FRAME=WARP_TERMINAL_PREFIX+"policy:process_exit reason:unverified_probe_frame exit:"
WARP_COPY_FAILURES={"50(ExecutionFenceTimeout)":"50","51(DeviceRemoved)":"51","52(GpuSubmissionFailed)":"52"}
WARP_OBSERVATION_SKIPPED=WARP_OBSERVATION_PREFIX+"skipped reason:no_failed_frame_fence"
WARP_OBSERVATION_RECORD=re.compile(
    r"NW23_WARP_OBSERVATION=outcome:(?P<outcome>completed|early_event|complete_without_event|not_completed|"
    r"wait_failed|device_removed) requested:(?P<target>[1-9][0-9]{0,19}) "
    r"before:(?P<before>[0-9]{1,20}) after:(?P<after>[0-9]{1,20}) deadline_ms:30000 "
    r"wait:(?P<wait>0x[0-9A-F]{8}|na) elapsed_us:(?P<elapsed>[0-9]{1,20}|na) "
    r"win32:(?P<win32>0x[0-9A-F]{8}|na) removed:0x(?P<removed>[0-9A-F]{8})"
)
WARP_LATE_READBACK=re.compile(
    r"NW23_WARP_LATE_IO=stage:readback exit:(0|10|33|34|50|51|52|60|61) "
    r"bytes:([0-9]{1,20}) rgba32f_sha256:([a-f0-9]{64}|na)"
)
WARP_LATE_RETIRE=re.compile(r"NW23_WARP_LATE_IO=stage:retire exit:(0|50|51|52|61)")
WARP_FAILURE_PREFIXES=(WARP_FENCE_PREFIX,WARP_OBSERVATION_PREFIX,WARP_LATE_IO_PREFIX,WARP_TERMINAL_PREFIX)


def warp_observation(row, target):
    match=WARP_OBSERVATION_RECORD.fullmatch(row)
    if not match:
        return None
    r=match.groupdict()
    before,after,requested=(int(r[x]) for x in ("before","after","target"))
    maximum=(1<<64)-1
    elapsed=r["elapsed"]
    if (requested!=target or max(before,after,requested)>maximum
            or (elapsed!="na" and int(elapsed)>maximum)):
        return None
    wait=r["wait"]
    removed=before==maximum or after==maximum or int(r["removed"],16)>=1<<31
    if wait=="na" and (not removed or elapsed!="na"):
        return None
    if (wait=="0xFFFFFFFF")!=(r["win32"]!="na"):
        return None
    if removed:
        expected="device_removed"
    elif wait=="0x00000000":
        expected="completed" if after>=requested else "early_event"
    elif wait=="0x00000102":
        expected="complete_without_event" if after>=requested else "not_completed"
    else:
        expected="wait_failed"
    return expected if r["outcome"]==expected else None


def warp_late_readback(row, expected_bytes):
    match=WARP_LATE_READBACK.fullmatch(row)
    if not match:
        return False
    status,size,image_hash=match.groups()
    if status=="0":
        return int(size)==expected_bytes and image_hash!="na"
    return int(size)<1<<64 and image_hash=="na"


def probe_excerpt(output,*,expected_bytes=WARP_UHD_READBACK_BYTES):
    if isinstance(output,bytes):
        output=output.decode("utf-8",errors="replace")
    output=output or ""
    rows=output[-16384:].splitlines()
    known=[]
    observed_fence=None
    observation=None
    late_io=0
    readback_failed=False
    probe_copy_failure=None
    probe_frame_failure=None
    terminal=False
    for row in rows[-64:]:
        if row.startswith(WARP_FENCE_PREFIX):
            if observed_fence is None and warp_fence_record(row):
                known.append(row)
                observed_fence=WARP_FENCE_RECORD.fullmatch(row)
        elif row.startswith(WARP_OBSERVATION_PREFIX):
            if observation is None and row==WARP_OBSERVATION_SKIPPED:
                observation="skipped"
                known.append(row)
            elif observation is None and observed_fence and observed_fence["outcome"]=="timeout":
                observation=warp_observation(row,int(observed_fence["requested"]))
                if observation:
                    known.append(row)
        elif row.startswith(WARP_LATE_IO_PREFIX):
            if observation=="completed" and not terminal and late_io==0 and warp_late_readback(row,expected_bytes):
                known.append(row)
                late_io=1
                readback_failed=WARP_LATE_READBACK.fullmatch(row)[1]!="0"
            elif observation=="completed" and not terminal and late_io==1 and WARP_LATE_RETIRE.fullmatch(row):
                known.append(row)
                late_io=2
        elif row.startswith(WARP_TERMINAL_PREFIX):
            if not terminal and (
                (row==WARP_TERMINAL_UNRESOLVED and observation not in {None,"completed"})
                or (row==WARP_TERMINAL_READBACK and observation=="completed" and late_io==1 and readback_failed)
                or (probe_copy_failure and row==WARP_TERMINAL_PROBE_READBACK+probe_copy_failure)
                or (probe_frame_failure and row==WARP_TERMINAL_PROBE_FRAME+probe_frame_failure)
            ):
                known.append(row)
                terminal=True
        elif (PROBE_RECORD.fullmatch(row) or STARTUP_RECORD.fullmatch(row) or row==ROOT_SERIALIZER
              or row in WARP_SMOKE_FIXED or WARP_SMOKE_ASSET.fullmatch(row)
              or re.fullmatch(r"NW23_WARP_ORACLE_MISMATCH=bytes:65536 sha256:[0-9a-f]{64}",row)):
            known.append(row)
        elif failed:=PROBE_FAILURE.fullmatch(row):
            if failed[1]=="nw23_warp_common_readback":
                probe_copy_failure=WARP_COPY_FAILURES.get(failed[2])
            if failed[1]=="nw23_warp_common_frame":
                probe_frame_failure=WARP_COPY_FAILURES.get(failed[2])
            known.append(f"NW20_GRAPHICS_FAILURE=phase:{failed[1]} exit:{failed[2]}")
        elif row.startswith("NW_PLAYER_DIAGNOSTICS=") and len(row)<=4096:
            try:
                entries=json.loads(row.split("=",1)[1])
            except (ValueError,RecursionError):
                continue
            if not isinstance(entries,list):
                continue
            for entry in entries[:4]:
                if not isinstance(entry,dict):
                    continue
                keys=("category","code","stage")
                values=[entry.get(key) for key in keys]
                if all(isinstance(v,str) and re.fullmatch(r"[A-Za-z][A-Za-z0-9_.-]{0,79}",v) for v in values):
                    known.append("NW_PLAYER_DIAGNOSTICS="+" ".join(f"{k}:{v}" for k,v in zip(keys,values,strict=True)))
    if len(known)>24:
        known=known[-24:]
    return "\n".join(known) if known else ("[no recognized records]" if output else "[empty]")


class LinkedProbeFailure(ValueError):
    """Closed, sanitized action and child receipt lines only."""


def fail_linked_probe(switch,reason,stdout=None,stderr=None):
    expected_bytes=warp.OUTPUT_BYTES if switch==WARP_SMOKE_SWITCH else WARP_UHD_READBACK_BYTES
    excerpt=lambda stream:probe_excerpt(stream,expected_bytes=expected_bytes)
    raise LinkedProbeFailure(f"{switch}: {reason}\nchild stdout:\n{excerpt(stdout)}"
                     f"\nchild stderr:\n{excerpt(stderr)}") from None


def linked_probe(exe,switch,timeout,*,cwd=None):
    try:
        result=subprocess.run([str(exe.resolve()),switch],capture_output=True,encoding="utf-8",
                              errors="replace",check=False,timeout=timeout,cwd=cwd)
    except subprocess.TimeoutExpired as e:
        fail_linked_probe(switch,f"process deadline exceeded ({timeout}s)",e.stdout,e.stderr)
    except OSError as e:
        fail_linked_probe(switch,f"process start failed (errno {e.errno})")
    if result.returncode!=0:
        fail_linked_probe(switch,f"child returned exit {result.returncode}",result.stdout,result.stderr)
    return result


def native_asset_record(fixture):
    return (f"NW23_WARP_FIXTURE=role:native-smoke width:{warp.WIDTH} height:{warp.HEIGHT} "
            f"package_sha256:{fixture['package_sha256']} bytes:{fixture['package_bytes']}")


def smoke_receipt(fixture):
    return {"role":warp.ROLE,"render_extent":[warp.WIDTH,warp.HEIGHT],"tick":0,
            "package_sha256":fixture["package_sha256"],"package_bytes":fixture["package_bytes"],
            "readback_bytes":warp.OUTPUT_BYTES,"readback_sha256":warp.ORACLE_SHA256,
            "requested":"auto","actual":"common","forced_optional_exit":24,"frames":1,"retire_exit":0}


def verify_warp_fallback(exe,fixture):
    # Both actual native waits retain their 5 s contracts. This dedicated
    # headless mode has no failure-only continuation or hardware claims.
    switch=WARP_SMOKE_SWITCH
    result=linked_probe(exe,switch,30)
    expected=(native_asset_record(fixture),"NW23_WARP_PHASE=initialize","NW23_DXR_CAPABILITY=REQUIRED_FORCED",
              "NW23_FALLBACK=requested:auto reason:optional_capability_unsupported exit:24",
              "NW23_BACKEND=requested:auto actual:common","NW23_WARP_PHASE=frame",WARP_SMOKE_FRAME,
              "NW23_WARP_PHASE=readback",WARP_SMOKE_READBACK,
              "NW23_WARP_PHASE=retire",WARP_SMOKE_RETIRED,
              "NW23_FALLBACK_CONTROL=software gate:forced_unsupported actual:common frames:1",
              "NW23_DXR_FALLBACK=verified hardware:not_run")
    prefixes={row.split("=",1)[0]+"=" for row in expected}
    found=[]
    for row in result.stdout.splitlines():
        if not row.startswith(tuple(prefixes)):
            continue
        if cap:=WARP_FORCED_CAPABILITY.fullmatch(row):
            sm65,tier11,device5,actual=(item=="1" for item in cap.groups())
            if actual==(sm65 and tier11 and device5):
                row="NW23_DXR_CAPABILITY=REQUIRED_FORCED"
        elif row=="NW23_DXR_CAPABILITY=REQUIRED_FORCED":
            row="" # Internal token cannot be supplied by the child.
        found.append(row)
    if (tuple(found)!=expected or
            any(line.startswith((*WARP_FAILURE_PREFIXES,"NW20_GRAPHICS_FAILURE=","NW23_WARP_ORACLE_MISMATCH="))
                for output in (result.stdout,result.stderr) for line in output.splitlines())):
        fail_linked_probe(switch,"missing or inconsistent headless WARP Common fallback evidence",
                          result.stdout,result.stderr)
    return smoke_receipt(fixture)


def comparison_plan(plan):
    selected=plan.get("nw23_comparison")
    require(isinstance(selected,dict) and plan.get("jobs",{}).get("windows-nw23-proof") is True
            and selected.get("role")==product_plan.NW23_PLAN_ROLE
            and re.fullmatch(r"[a-f0-9]{40}",selected.get("head","")),
            "the independent plan did not select this scoped comparison")
    return selected["head"],plan["revision"],plan["tree"]


def production_proof(record,revision):
    controls={**production_identity.CAPTIONED_CONTROLS,"2160p":prior.PROMOTED_NWP}
    profiles=record.get("profiles")
    require(record.get("revision")==revision and record.get("score_sha256")==evidence.SCORE
            and type(profiles) is dict and set(profiles)==set(controls),"missing exact ordinary Windows production proof")
    for profile,sha in controls.items():
        row=profiles[profile]
        name=cube_delivery.PLAYER if profile=="1080p" else f"the-cube-{profile}.exe"
        require(row.get("package_sha256")==sha and row.get("render_extent")==list(cube_delivery.CUBE_EXTENTS[profile])
                and row.get("file")==name and re.fullmatch(r"[a-f0-9]{64}",row.get("executable_sha256","")),
                "stale or foreign ordinary Windows production proof")
    return record


def emit_json(file,data):
    file.write_text(json.dumps(data,sort_keys=True,indent=2)+"\n",encoding="utf-8",newline="\n")


def stage_proof(build,output,plan):
    head,revision,tree=comparison_plan(plan)
    production=production_proof(production_identity.verify(build,revision),revision)
    assets=build/"cube-assets-2160p"
    emit_files={name:cube_delivery._load(assets/name,limit) for name,limit in
                 (("composition.json",1024*1024),(cube_delivery.PACKAGE,nwp.MAX_PACKAGE_BYTES),
                  ("cube_assets.h",128*1024))}
    output.mkdir(parents=True,exist_ok=False)
    for name,value in emit_files.items():
        (output/name).write_bytes(value)
    emit_json(output/PRODUCTION_PROOF,{"head":head,"revision":revision,"tree":tree,"ordinary":production})


def verify_producer_proof(inputs,plan):
    head,revision,tree=comparison_plan(plan)
    proof=json.loads(cube_delivery._load(inputs/PRODUCTION_PROOF,64*1024))
    require((proof.get("head"),proof.get("revision"),proof.get("tree"))==(head,revision,tree),
            "stale or foreign production proof source binding")
    ordinary=production_proof(proof["ordinary"],revision)
    raw=cube_delivery._load(inputs/cube_delivery.PACKAGE,nwp.MAX_PACKAGE_BYTES)
    require(digest(raw)==ordinary["profiles"]["2160p"]["package_sha256"],
            "comparison input differs from qualified production bytes")
    return ordinary


def validate_assets(data,raw,side,fixture,image):
    require(data["schema"]==SCHEMA and data["release"] is True and data["package"]==digest(raw)==prior.PROMOTED_NWP
            and tuple(data["extent"])==(3840,2160) and data["score"]==evidence.SCORE
            and data["sidecar_sha256"]==digest(side) and cube_delivery.embedded_package(image)==raw
            and cube_delivery.embedded_resource(image,PE_TYPE,PE_ID,SIDE_MAX)==side
            and cube_delivery.embedded_resource(image,warp.RESOURCE_TYPE,warp.RESOURCE_ID,warp.MAX_BYTES)==fixture,
            "comparison link differs from authorized UHD release assets or native smoke resource")
    package=nwp.decode_package(raw)
    require(package.capability.toolchain_dxc_version==data["dxc"] and digest(package.audio_song)==evidence.SCORE,
            "comparison toolchain or accepted score changed")
    rows,shaders=inspect_sidecar(side,raw)
    require(len(rows)==15 and len(shaders)==19 and shaders==data["shader_slots"],"incomplete sealed ray coverage")
    info=warp.inspect(fixture,data["dxc"])
    require(data["warp_fixture"]==info,"different native WARP smoke fixture identity")
    return info


def seal(inputs,assets,exe,bundle,plan):
    head,revision,tree=comparison_plan(plan)
    ordinary=verify_producer_proof(inputs,plan)
    data=json.loads(cube_delivery._load(assets/MANIFEST,1024*1024))
    raw=cube_delivery._load(assets/cube_delivery.PACKAGE,nwp.MAX_PACKAGE_BYTES)
    side=cube_delivery._load(assets/SIDE,SIDE_MAX)
    fixture=cube_delivery._load(assets/warp.NAME,warp.MAX_BYTES)
    image=cube_delivery._load(exe,cube_delivery.IMAGE_MAX)
    fixture_info=validate_assets(data,raw,side,fixture,image)
    checked=linked_probe(exe,"--verify-dxr-assets",60)
    expected=f"NW23_DXR_ASSETS=verified hardware:not_run package_sha256:{digest(raw)} sidecar_sha256:{digest(side)} cues:15 shaders:19"
    lines=checked.stdout.splitlines()
    if any(lines.count(row)!=1 for row in (expected,ROOT_SERIALIZER,native_asset_record(fixture_info))):
        fail_linked_probe("--verify-dxr-assets","linked native comparison assets or root serializer did not verify",
                          checked.stdout,checked.stderr)
    routes=[f"NW23_CUE_ROUTE=cue:{c['index']} route:{c['ray_route']}" for c in data["cases"]]
    require([line for line in lines if line.startswith("NW23_CUE_ROUTE=")]==routes,
            "linked native route differs from the exported scene plan")
    warp_receipt=verify_warp_fallback(exe,fixture_info)
    print(expected);print(ROOT_SERIALIZER);print("NW23_DXR_FALLBACK=verified hardware:not_run")
    print("NW23_WARP_SMOKE_RECEIPT="+json.dumps(warp_receipt,sort_keys=True,separators=(",",":")))
    bundle.mkdir(parents=True,exist_ok=False)
    (bundle/PLAYER).write_bytes(image)
    shutil.copyfile(ROOT/"tools"/COLLECTOR,bundle/COLLECTOR)
    shutil.copyfile(ROOT/"docs/nw20/nw23-dxr-comparison.md",bundle/"README.md")
    data.update(head=head,revision=revision,tree=tree,exe_sha256=digest(image),
                collector_sha256=digest((bundle/COLLECTOR).read_bytes()),hosted_warp_fallback=warp_receipt,
                ordinary_profiles=ordinary["profiles"],plans={"id":plan["id"],"role":PROOF_OUTPUT_ROLE},
                hosted_root_serializer=ROOT_SERIALIZER)
    emit_json(bundle/MANIFEST,data)
    print(f"NW23_DXR_SEAL=ok head:{head} revision:{revision} exe_sha256:{digest(image)}")


def bundle_receipt(bundle,plan,expected=None,ordinary=None):
    head,revision,tree=comparison_plan(plan)
    require(set(p.name for p in bundle.iterdir())=={PLAYER,MANIFEST,COLLECTOR,"README.md"}
            and all(p.is_file() and not p.is_symlink() for p in bundle.iterdir()),
            "comparison ZIP must contain only the exact physical handoff members")
    identity=product_plan.digest(payload.bind(bundle,plan,PROOF_OUTPUT_ROLE))
    require(expected is None or expected==identity,"stale or foreign comparison bundle receipt")
    data=json.loads(cube_delivery._load(bundle/MANIFEST,1024*1024))
    image=cube_delivery._load(bundle/PLAYER,cube_delivery.IMAGE_MAX)
    raw=cube_delivery.embedded_package(image)
    side=cube_delivery.embedded_resource(image,PE_TYPE,PE_ID,SIDE_MAX)
    fixture=cube_delivery.embedded_resource(image,warp.RESOURCE_TYPE,warp.RESOURCE_ID,warp.MAX_BYTES)
    info=validate_assets(data,raw,side,fixture,image)
    collector=cube_delivery._load(bundle/COLLECTOR,256*1024)
    require((data["head"],data["revision"],data["tree"])==(head,revision,tree)
            and data["plans"]=={"id":plan["id"],"role":PROOF_OUTPUT_ROLE}
            and data["exe_sha256"]==digest(image)
            and data["collector_sha256"]==digest(collector)==digest((ROOT/"tools"/COLLECTOR).read_bytes())
            and data["hosted_root_serializer"]==ROOT_SERIALIZER
            and data["hosted_warp_fallback"]==smoke_receipt(info),
            "mismatched comparison, collector or mandatory native WARP evidence")
    production_proof({"revision":revision,"score_sha256":data["score"],"profiles":data["ordinary_profiles"]},revision)
    if ordinary is not None:
        for profile in cube_delivery.CUBE_EXTENTS:
            row=data["ordinary_profiles"][profile]
            exe=cube_delivery._load(ordinary/profile/row["file"],cube_delivery.IMAGE_MAX)
            require(digest(exe)==row["executable_sha256"] and digest(cube_delivery.embedded_package(exe))==row["package_sha256"],
                    "comparison attests different ordinary profile bytes than the verified product")
    return identity


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    sub=parser.add_subparsers(dest="command",required=True)
    build=sub.add_parser("prepare")
    for key in ("graph","assets","output","dxc"):
        build.add_argument("--"+key,type=Path,required=True)
    build.add_argument("--dev",action="store_true",help="local-only; rejected by seal")
    stage=sub.add_parser("stage-proof")
    for key in ("build","output"):
        stage.add_argument("--"+key,type=Path,required=True)
    verify_input=sub.add_parser("verify-input")
    verify_input.add_argument("--inputs",type=Path,required=True)
    final=sub.add_parser("seal")
    for key in ("inputs","assets","exe","bundle","failure-report"):
        final.add_argument("--"+key,type=Path,required=True)
    receipt=sub.add_parser("bundle-receipt")
    receipt.add_argument("--bundle",type=Path,required=True)
    receipt.add_argument("--expected")
    receipt.add_argument("--ordinary",type=Path)
    args=parser.parse_args()
    if args.command=="prepare":
        prepare(args.graph,args.assets,args.output,args.dxc,args.dev)
        return
    import os
    plan=json.loads(os.environ["PLAN"])
    product_plan.check(plan)
    if args.command=="stage-proof":
        stage_proof(args.build,args.output,plan)
    elif args.command=="verify-input":
        verify_producer_proof(args.inputs,plan)
    elif args.command=="seal":
        try:
            seal(args.inputs,args.assets,args.exe,args.bundle,plan)
        except Exception as error:
            args.failure_report.parent.mkdir(parents=True,exist_ok=True)
            reason=str(error) if isinstance(error,(LinkedProbeFailure,ComparisonContractError)) else "sealed input or native verification contract rejected"
            args.failure_report.write_text(reason+"\n",encoding="utf-8",newline="\n")
            raise SystemExit(reason) from None
    else:
        identity=bundle_receipt(args.bundle,plan,args.expected,args.ordinary)
        if args.expected is None:
            with open(os.environ["GITHUB_OUTPUT"],"a",encoding="utf-8") as file:
                print("digest="+identity,file=file)


if __name__=="__main__":
    main()
