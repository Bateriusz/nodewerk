"""Opt-in real generated scene and SSAO shader experiment on Mesa llvmpipe.

Runs authored c_pre_d at the same native raster, time, and crop as the RTX
test. The SPIR-V storage-buffer view substitutes for the D3D typed uint
scene; this is not Windows, a physical driver, or presentation evidence.
"""
from __future__ import annotations

import argparse
import ctypes as C
from functools import cache
from hashlib import sha256
import json
import math
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import time

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"tools"))
from nw17_film_software import I,P,SSBO,U,UBO,Z,LlvmPipe  # noqa: E402
from nw21_ssao_probe import CLIP,EXPECTED,GRAPH,TICKS,WINDOWS,_periodic,_program,_rect  # noqa: E402
import film_surface_screen as screen  # noqa: E402
from film_scene_table import prepared_layout_from_blob  # noqa: E402
import nw03_compiler as compiler  # noqa: E402
import nw20_composition as composition  # noqa: E402
import nw20_whole_film as whole  # noqa: E402


def run(dxc,assets,profile,output,work):
    size=whole.RENDER_PROFILES[profile]
    width,height=size
    scale=height/1080
    raw=(assets/"the_cube.nwp").read_bytes()
    film=composition.read(compiler.load_graph(GRAPH))
    result,_ao_specs=_program(raw,film,size,True)
    index,clip=next((i,c) for i,c in enumerate(film.clips) if c.label==CLIP)
    resource=16+index
    assert all(not title.start<=t<title.end for title in film.titles for t in TICKS)
    ids=[i for i,s in enumerate(result.shaders) if s.entry_point=="CSMain"]
    # Resolve using the same cue schedule rather than counting other
    # specializations or assuming identical IDs across multiple films.
    cursor=next(i for i,op in enumerate(result.frame) if op==whole.select(clip.start,clip.end,clip.local_start))
    stop=next(i for i,op in enumerate(result.frame[cursor+1:],cursor+1) if op.opcode=="frame.select_cue")
    ops=[o for o in result.frame[cursor:stop] if o.opcode=="frame.dispatch"]
    first=min(o.operands[-1].value for o in ops)
    assert first-1 in ids
    packed,prepared,entries,_frame=whole.scene_program(clip,index,resource,first,size)
    normal_base,_groups=prepared_layout_from_blob(packed,False)
    ao_base=normal_base+12*width*height
    schedule=[(entries[o.operands[-1].value-first].entry_point,tuple(a.value for a in o.operands[:3]))
              for o in ops if o.operands[-1].value<first+len(entries)]
    source=entries[0].hlsl
    gl=LlvmPipe()

    @cache
    def program(entry,mode):
        source_text=screen.ao_probe_source(source,scale,mode)
        old="Buffer<uint> sceneWords : register(t0);"
        assert source_text.count(old)==1
        source_text=source_text.replace(old,"Structured"+old).replace(
            "uint count;sceneWords.GetDimensions(count);","uint count,stride;sceneWords.GetDimensions(count,stride);")
        hlsl=work/f"{entry}-{mode}.hlsl"
        spv=hlsl.with_suffix(".spv")
        hlsl.write_text(source_text,encoding="utf-8",newline="\n")
        subprocess.run([str(dxc),"-E",entry,"-T","cs_6_0","-HV","2021","-Ges","-WX","-O2",
                        "-spirv","-fvk-use-gl-layout","-fvk-b-shift","0","0",
                        "-fvk-t-shift","1","0","-fvk-u-shift","2","0","-Fo",str(spv),str(hlsl)],check=True)
        return gl.shader(spv,entry)

    buffers=[gl.buffer(UBO,0,bytes(16)),gl.buffer(SSBO,1,packed),
             gl.buffer(SSBO,2,bytes(16*width*height)),gl.buffer(SSBO,3,bytes(prepared))]
    output.mkdir(parents=True)
    rectangles={name:_rect(size,*spec) for name,*spec in WINDOWS}
    buf_update=gl.gl("glBufferSubData",None,U,Z,Z,P)
    buf_get=gl.gl("glGetBufferSubData",None,U,Z,Z,P)
    bind_buffer=gl.gl("glBindBuffer",None,U,U)
    centers={}
    report={"scope":"software shader native raster, not D3D or presentation",
            "profile":profile,"extent":size,"package_sha256":sha256(raw).hexdigest(),
            "ticks":{},"rectangles":rectangles}

    def crops(tick,mode,*,compare=True):
        bind_buffer(SSBO,buffers[2].value)
        receipt={}
        for name,(x,y,w,h) in rectangles.items():
            scan=C.create_string_buffer(16*w)
            rgb=bytearray()
            for yy in range(y,y+h):
                buf_get(SSBO,16*(yy*width+x),16*w,scan)
                for r,g,b,_out in struct.iter_unpack("<4f",scan.raw):
                    rgb.extend(round(min(1.,max(0.,v))*255) for v in (r,g,b))
            crop=bytes(rgb)
            path=output/f"{tick}-{name}-{mode}.ppm"
            path.write_bytes(f"P6\n{w} {h}\n255\n".encode()+crop)
            anchor=centers.setdefault(name,crop) if compare else crop
            receipt[name]={"sha256":sha256(crop).hexdigest(),
                           "rms_from_baseline":math.sqrt(sum((a-b)**2 for a,b in
                               zip(anchor,crop,strict=True))/len(crop))/255,
                           "periodic_xy":_periodic(crop,rectangles[name],profile)}
        return receipt

    def read_rows(buffer,base,stride,x,y,w,h,format_):
        size=struct.calcsize(format_)
        scan=C.create_string_buffer(size*w)
        bind_buffer(SSBO,buffer.value)
        out={}
        for yy in range(y,y+h):
            buf_get(SSBO,base+size*(yy*stride+x),size*w,scan)
            for dx,values in enumerate(struct.iter_unpack(format_,scan.raw)):
                out[x+dx,yy]=values
        return out

    def filter_oracle(mode):
        # Feed the exact shader's own input G-buffer to the independent
        # Python reference. This checks only SSAO filter parity (not tracer
        # parity) at both joins, including actual differing-normal texels.
        taps=screen._ao_taps(scale,mode)
        radius=max(max(abs(x),abs(y)) for x,y,_ in taps)
        reference={}
        changed_crease=0
        assert "#define AO_COLOR float3(0.0,0.0,0.0)" in source
        for name,(cx,cy,cw,ch) in rectangles.items():
            if name.endswith("context"):
                continue
            x,y=cx+cw//4,cy+ch//4
            w,h=cw//2,ch//2
            normals=read_rows(buffers[3],normal_base,width,x-radius,y-radius,
                              w+2*radius,h+2*radius,"<3f")
            ao=read_rows(buffers[3],ao_base,width,x-radius,y-radius,w+2*radius,h+2*radius,"<f")
            rgb=read_rows(buffers[2],0,width,x,y,w,h,"<4f")
            expected={}
            for (px,py),value in rgb.items():
                f=screen._ao_filter(px,py,size,0.8530000448226929,taps,
                                    lambda i,j:ao[i,j][0],lambda i,j:normals[i,j])
                expected[px,py]=(*(v*f for v in value[:3]),value[3])
                n=normals[px,py]
                if f<.99 and any(screen._dot(n,normals[i,j])<.853
                                 for i,j in ((px-1,py),(px+1,py),(px,py-1),(px,py+1))):
                    changed_crease+=1
            reference[x,y,w,h]=expected
        return reference,changed_crease

    def validate_filter(pending):
        reference,crease=pending
        largest=count=0
        for (x,y,w,h),expected in reference.items():
            got=read_rows(buffers[2],0,width,x,y,w,h,"<4f")
            for p,pixel in got.items():
                assert pixel[3]==expected[p][3]
                largest=max(largest,*(abs(a-b) for a,b in zip(pixel[:3],expected[p][:3],strict=True)))
                count+=1
        assert largest<5e-6 and count
        return {"samples":count,"maximum_linear_error":largest,"occluded_crease_neighbors":crease}

    for tick in TICKS:
        centers.clear()
        measures={}
        earliest={}
        local=tick-clip.start+clip.local_start
        bind_buffer(UBO,buffers[0].value)
        buf_update(UBO,0,4,C.byref(U(local)))
        for mode in EXPECTED:
            parity=None
            for entry,groups in schedule:
                used=mode if entry in EXPECTED[mode] else "baseline"
                t=time.perf_counter()
                before=(filter_oracle(mode) if entry=="FilmSurfaceAOFilter" and mode in ("baseline","taps")
                        else None)
                gl.dispatch(program(entry,used),groups)
                if before:
                    parity=validate_filter(before)
                if mode=="baseline":
                    print(f"{profile} {tick} {entry} {time.perf_counter()-t:.3f}s",flush=True)
                    if entry in ("CSMain","FilmSurfaceComposite","FilmSurfaceAOFilter"):
                        earliest[entry]=crops(tick,entry,compare=False)
            measures[mode]=crops(tick,mode)
            if parity:
                measures[mode]["ssao_cpu_oracle"]=parity
            print(f"{profile} {tick} {mode} crop complete",flush=True)
        report["ticks"][str(tick)]=measures
        report["ticks"][str(tick)]["baseline_intermediate"]=earliest
        (output/"software.json").write_text(json.dumps(report,indent=2)+"\n",encoding="utf-8",newline="\n")


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dxc",type=Path,required=True)
    parser.add_argument("--profile",choices=whole.RENDER_PROFILES,required=True)
    parser.add_argument("--assets",type=Path,required=True)
    parser.add_argument("--output",type=Path,required=True)
    args=parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="nw21-ssao-software-") as work:
        run(args.dxc.resolve(),args.assets,args.profile,args.output,Path(work))
