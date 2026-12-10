#!/usr/bin/env python3
"""Opt-in SSAO shader isolation in a real, ordinary whole-Cube package."""
from __future__ import annotations

import argparse
from dataclasses import replace
from hashlib import sha256
import json
import math
from pathlib import Path
import struct
import tempfile

import film_surface_screen as screen
import nw03_compiler as compiler
import nw20_composition as composition
import nw20_whole_film as whole
import nwp_package as nwp


ROOT=Path(__file__).resolve().parents[1]
GRAPH=ROOT/"productions/nw20/the_cube.nwgraph"
CLIP="c_pre_d"
TICKS=(2962292,2963092)
AO_ENTRIES=("FilmSurfaceAO","FilmSurfaceAOFilter")
EXPECTED={
    "baseline":(),
    "bypass":AO_ENTRIES,
    "orientation":AO_ENTRIES[:1],
    "taps":AO_ENTRIES[1:],
}
# Matched normalized centers from the owner's reported neighboring joins.
# Dimensions are in QHD reference pixels and scale for the two controls.
WINDOWS=(("left-join",59/1000,72/562,64,64),
         ("lower-join",473/1000,423/562,64,64),
         ("lower-join-context",473/1000,423/562,256,144))


def _must(condition,message):
    if not condition:
        raise ValueError(message)


def _bounded(path,limit):
    _must(path.is_file() and not path.is_symlink() and 0<path.stat().st_size<=limit,
          f"missing or out-of-bound probe input: {path.name}")
    return path.read_bytes()


def _program(raw,film,extent,allow_dev):
    package=nwp.decode_package(raw,allow_dev=allow_dev)
    _must(package.audio_song==film.score,"baseline package differs from the authored score")
    _must(next(r.size_bytes for r in package.resources if r.resource_id==whole.OUTPUT)
          ==16*math.prod(extent),"baseline native resource differs from the selected profile")
    dims={p.name: p.value for p in package.parameters}
    for axis,value in zip(("width","height"),extent,strict=True):
        _must(dims.get(f"nw05.present.{axis}")==struct.pack("<I",value),
              "baseline native presentation differs from the selected profile")
    index,clip=next((i,c) for i,c in enumerate(film.clips) if c.label==CLIP)
    _must(all(clip.start<=t<clip.end for t in TICKS),"probe ticks must stay in the authored clip")
    starts=[i for i,op in enumerate(package.frame) if op.opcode=="frame.select_cue"]
    _must(len(starts)==len(film.clips),"baseline cue schedule does not match the edited graph")
    for i,at in enumerate(starts):
        c=film.clips[i]
        _must(package.frame[at]==whole.select(c.start,c.end,c.local_start),
              "baseline cut or clock differs from the edited graph")
    block=package.frame[starts[index]:starts[index+1]]
    first=min(o.operands[-1].value for o in block if o.opcode=="frame.dispatch")
    resource=16+index
    data,_scratch,shaders,frame=whole.scene_program(clip,index,resource,first,extent)
    _must(tuple(block[:len(frame)])==tuple(frame) and
          dims.get(f"nw.buffer.init.{resource}")==data,
          "baseline clip program or geometry differs from ordinary export")
    _must(dims.get(f"nw.buffer.init.{whole.ATLAS}")==whole.overlay_atlas(film,extent),
          "baseline title atlas differs from ordinary export")
    by_id={s.shader_id:s for s in package.shaders}
    choices={}
    for shader_id,generated in enumerate(shaders,first):
        if generated.entry_point not in AO_ENTRIES:
            continue
        original=by_id[shader_id]
        _must((original.entry_point,original.target)==(generated.entry_point,generated.target),
              "baseline shader binding does not match ordinary export")
        choices[generated.entry_point]=(shader_id,generated,original.blob)
    _must(tuple(choices)==AO_ENTRIES,"expected exactly the two SSAO entry points")
    return package,choices


def prepare(assets,output,profile,dxc,modes,allow_dev=False):
    """Rebuild only the two diagnostic entrypoints using the real authored source."""
    assets,output=Path(assets),Path(output)
    _must(not output.exists() and not output.is_symlink(),
          "SSAO probe output must be a fresh directory")
    _must(profile in whole.RENDER_PROFILES and modes and len(set(modes))==len(modes)
          and set(modes)<=set(EXPECTED),"unsupported render profile or SSAO probes")
    raw=_bounded(assets/"the_cube.nwp",nwp.MAX_PACKAGE_BYTES)
    header=_bounded(assets/"cube_assets.h",64*1024)
    receipt=json.loads(_bounded(assets/"composition.json",256*1024))
    digest=sha256(raw).hexdigest()
    _must(receipt.get("package_sha256")==digest and receipt.get("render_profile")==profile,
          "the SSAO probe needs the matching ordinary export")
    film=composition.read(compiler.load_graph(GRAPH))
    extent=whole.RENDER_PROFILES[profile]
    package,specs=_program(raw,film,extent,allow_dev)
    binary=compiler.resolve_dxc(dxc)
    _must(binary and compiler.query_dxc_version(binary)==package.capability.toolchain_dxc_version,
          "probe DXC must exactly match the baseline export")
    pin=compiler.load_pinned_dxc_version(ROOT)
    scale=extent[1]/1080

    def compile_variant(shader,stage,name):
        return compiler.compile_generated_shader(shader,stage/f"{name}.dxil",
            dxc_executable=binary,optimization="O2",pinned_dxc_version=pin,
            allow_unpinned_dxc=allow_dev)["blob"]

    variants={}
    legacy={}
    production={i:original for i,_generated,original in specs.values()}
    with tempfile.TemporaryDirectory(prefix="nw21-ssao-") as work:
        stage=Path(work)
        # Fail closed if edits/optimization/DXC don't reproduce the exact
        # ordinary DXIL. Recreate only the c_pre_d rounded reference PSO.
        for entry,(i,generated,original) in specs.items():
            _must(compile_variant(generated,stage,f"production-{entry}")==original,
                  f"ordinary DXIL is not reproducible for {entry}")
            if entry=="FilmSurfaceAOFilter" and not scale.is_integer():
                code=screen.ao_probe_source(generated.hlsl,scale,"baseline")
                legacy[i]=compile_variant(replace(generated,hlsl=code),stage,f"baseline-{entry}")
                _must(legacy[i]!=original,"rounded reference filter did not change")
            else:
                legacy[i]=original
        for mode in modes:
            selected=dict(legacy)
            expected=EXPECTED[mode]
            if mode=="taps" and scale.is_integer():
                expected=()
            for entry in expected:
                i,generated,_original=specs[entry]
                if mode=="taps":
                    selected[i]=production[i]
                else:
                    code=screen.ao_probe_source(generated.hlsl,scale,mode)
                    selected[i]=compile_variant(replace(generated,hlsl=code),stage,f"{mode}-{entry}")
                _must(selected[i]!=legacy[i],f"probe did not change {entry}")
            variants[mode]=selected

    def package_bytes(mode,selected):
        if selected==production:
            return raw
        shaders=[replace(s,blob=selected[s.shader_id]) if s.shader_id in selected else s
                 for s in package.shaders]
        # Keep the conditions and contents of the verified package,
        # but do not label it as the original compiler fingerprint.
        key=nwp.canonical_json_bytes([package.capability.compiler_fingerprint,mode,
             {str(i):sha256(b).hexdigest() for i,b in selected.items()}])
        cap=replace(package.capability,compiler_fingerprint="sha256:v1:"+sha256(key).hexdigest())
        cap=replace(cap,profile_fingerprint=cap.computed_profile_fingerprint())
        data=nwp.encode_package(replace(package,capability=cap,shaders=shaders))
        nwp.decode_package(data,allow_dev=allow_dev)
        return data

    output.mkdir(parents=True)
    legacy_package=package_bytes("baseline",legacy)
    manifest={"format":"nodewerk.nw21.ssao-probe","version":1,"profile":profile,
              "extent":list(extent),"clip":CLIP,"ticks":list(TICKS),
              "production_package_sha256":digest,"baseline_package_sha256":sha256(legacy_package).hexdigest(),
              "score_sha256":sha256(film.score).hexdigest(),"dxc_version":package.capability.toolchain_dxc_version,
              "modes":{}}
    for mode,selected in variants.items():
        sources={}
        folder=output/mode
        folder.mkdir()
        for entry,(i,_generated,_original) in specs.items():
            before,blob=legacy[i],selected[i]
            if before==blob:
                continue
            path=folder/f"shader-{i}.dxil"
            path.write_bytes(blob)
            sources[str(i)]={"entry":entry,"original_sha256":sha256(before).hexdigest(),
                             "sha256":sha256(blob).hexdigest(),"path":f"{mode}/{path.name}"}
        data=legacy_package if mode=="baseline" else package_bytes(mode,selected)
        (folder/"the_cube.nwp").write_bytes(data)
        (folder/"cube_assets.h").write_bytes(header)
        resource=(folder/"the_cube.nwp").resolve().as_posix()
        _must(not any(c in resource for c in '"\r\n'),"invalid Windows resource path")
        (folder/"cube_assets.rc").write_text(f'#pragma code_page(65001)\n100 RCDATA "{resource}"\n',
                                               encoding="utf-8",newline="\n")
        manifest["modes"][mode]={"package_sha256":sha256(data).hexdigest(),"shaders":sources}
    (output/"probe.json").write_text(json.dumps(manifest,indent=2,sort_keys=True)+"\n",
                                    encoding="utf-8",newline="\n")
    return manifest


def _ppm(path,extent):
    w,h=extent
    header=f"P6\n{w} {h}\n255\n".encode("ascii")
    raw=_bounded(path,len(header)+3*w*h)
    _must(raw.startswith(header) and len(raw)==len(header)+3*w*h,
          f"invalid native PPM: {path.name}")
    return raw[len(header):]


def _rect(extent,cx,cy,rw,rh):
    w,h=extent
    cw,ch=(max(4,round(size*h/1440)) for size in (rw,rh))
    left,top=round(cx*w)-cw//2,round(cy*h)-ch//2
    _must(0<=left<=w-cw and 0<=top<=h-ch,"crop exceeds the native image")
    return left,top,cw,ch


def _crop(pixels,width,rect):
    x,y,w,h=rect
    return b"".join(pixels[3*(width*j+x):3*(width*j+x+w)] for j in range(y,y+h))


def _periodic(crop,rect,profile):
    # High-pass above local gradients, then measure spatially coherent
    # reference-grid phase. This is a relative diagnostic, not visual proof:
    # content edges can also contribute energy at those frequencies.
    x,y,w,h=rect
    cycles={"1080p":1/4,"1440p":3/16,"2160p":1/8}[profile]
    luma=[(.2126*r+.7152*g+.0722*b)/255
          for r,g,b in zip(crop[0::3],crop[1::3],crop[2::3],strict=True)]
    measurements=[]
    for axis in (0,1):
        real=imag=0.
        n=((w-2)*(h-2))
        for yy in range(1,h-1):
            for xx in range(1,w-1):
                p=yy*w+xx
                delta=1 if axis==0 else w
                v=luma[p]-(luma[p-delta]+luma[p+delta])*.5
                phase=math.tau*cycles*((x+xx) if axis==0 else (y+yy))
                real+=v*math.cos(phase)
                imag+=v*math.sin(phase)
        measurements.append(math.hypot(real,imag)/n)
    return measurements


def compare(captures,output,profile,modes):
    """Keep exact pixel crops and summaries, never replacing input evidence."""
    captures,output=Path(captures),Path(output)
    _must(not output.exists() and not output.is_symlink(),"crop output must be a fresh directory")
    _must(profile in whole.RENDER_PROFILES and "baseline" in modes
          and len(set(modes))==len(modes) and set(modes)<=set(EXPECTED),"comparison requires baseline evidence")
    extent=whole.RENDER_PROFILES[profile]
    output.mkdir(parents=True)
    report={"profile":profile,"extent":extent,"ticks":[]}
    for tick in TICKS:
        files={mode:_ppm(captures/mode/f"{tick}.ppm",extent) for mode in modes}
        results=[]
        for name,*window in WINDOWS:
            r=_rect(extent,*window)
            crops={mode:_crop(img,extent[0],r) for mode,img in files.items()}
            for mode,data in crops.items():
                (output/f"{tick}-{name}-{mode}.ppm").write_bytes(f"P6\n{r[2]} {r[3]}\n255\n".encode()+data)
            anchor=crops["baseline"]
            n=len(anchor)
            results.append({"name":name,"rect":r,"modes":{mode:{
                "crop_rgb_sha256":sha256(data).hexdigest(),
                "rms_rgb_difference_from_baseline":math.sqrt(sum((a-b)**2 for a,b in
                    zip(anchor,data,strict=True))/n)/255,
                "reference_grid_fundamental_highpass_xy":_periodic(data,r,profile),
                } for mode,data in crops.items()}})
        report["ticks"].append({"tick":tick,"native_rgb_sha256":{
            mode:sha256(data).hexdigest() for mode,data in files.items()},"crops":results})
    (output/"comparison.json").write_text(json.dumps(report,indent=2)+"\n",encoding="utf-8",newline="\n")
    return report


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    subs=parser.add_subparsers(dest="command",required=True)
    for command in ("prepare","compare"):
        sub=subs.add_parser(command)
        sub.add_argument("--profile",choices=whole.RENDER_PROFILES,required=True)
        sub.add_argument("--modes",nargs="+",choices=EXPECTED,default=list(EXPECTED))
        sub.add_argument("--output",type=Path,required=True)
        if command=="prepare":
            sub.add_argument("--assets",type=Path,required=True)
            sub.add_argument("--dxc",required=True)
            sub.add_argument("--allow-unpinned-dxc",action="store_true",help="local developer experiments only")
        else:
            sub.add_argument("--captures",type=Path,required=True)
    a=parser.parse_args(argv)
    if a.command=="prepare":
        prepare(a.assets,a.output,a.profile,a.dxc,a.modes,a.allow_unpinned_dxc)
    else:
        compare(a.captures,a.output,a.profile,a.modes)
    return 0


if __name__=="__main__":
    raise SystemExit(main())
