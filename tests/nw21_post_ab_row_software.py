"""Strict software AB raw crop comparison at native UHD pixel centers.

Run explicitly with DXC, EGL/llvmpipe; no hosted CPU crops are added by this tool.
"""
from __future__ import annotations

import argparse
import ctypes as C
from functools import cache
from hashlib import sha256
import json
from pathlib import Path
import struct
import subprocess
import sys
import tempfile

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"tools"))
from nw17_film_software import LlvmPipe,SSBO,UBO,U,Z,P
import nw21_post_ab_row as row
from nw21_partition import one

SIDE=64
POSITIONS=((0,0),(1219,101),(1760,1008),(2560,1536),(3776,2096))


def crop_source(source):
    source=one(source,"Buffer<uint> sceneWords : register(t0);",
               "StructuredBuffer<uint> sceneWords : register(t0);")
    dimensions="uint count;sceneWords.GetDimensions(count);"
    if source.count(dimensions)!=2:
        raise ValueError("missing original scalar-map/partition resources")
    source=source.replace(dimensions,"uint count,stride;sceneWords.GetDimensions(count,stride);")
    source=one(source,"uint presentationTick; }","uint presentationTick; uint probeX,probeY; }")
    start=source.index("void CSMain(")
    block=source[start:]
    block=one(block,"    if(!inFull(pixel.xy))return;",
        f"    uint dst=pixel.x+{SIDE}u*pixel.y;pixel.xy+=uint2(probeX,probeY);\n    if(!inFull(pixel.xy))return;")
    block=one(block,"outputImage.Store4(screenIndex(pixel.xy)*16,","outputImage.Store4(dst*16u,")
    block=one(block,"preparedScene.Store3(normalAddress(pixel.xy),","preparedScene.Store3(preparedStride()+12u*dst,")
    return source[:start]+block


def track_slab_work(source,candidate):
    # Separate test-only shader. Instrumentation is not evidence unless its
    # original seven output channels still equal the uninstrumented shader.
    start=source.index("bool tracePartition(")
    end=source.index("bool traceObject(",start)
    body=source[start:end]
    body=one(body,"            if(d[axis]==0.0){",
             ("            if(axis==1)nw21TestAxes++;\n" if candidate
              else "            nw21TestAxes++;\n")+"            if(d[axis]==0.0){")
    if candidate:
        body=one(body,"        const float2 slabX=", "        nw21TestAxes+=2u;\n        const float2 slabX=")
    source=source[:start]+"static uint nw21TestAxes;\n"+body+source[end:]
    source=one(source,"    uint dst=", "    nw21TestAxes=0u;\n    uint dst=")
    return one(source,"    preparedScene.Store3(preparedStride()+12u*dst,asuint(normal));",
               "    preparedScene.Store3(preparedStride()+12u*dst,asuint(normal));\n"
               f"    outputImage.Store({SIDE*SIDE*16}u+4u*dst,nw21TestAxes);")


def run(dxc,work):
    ctx=LlvmPipe()
    film=row.composition.read(row.compiler.load_graph(row.ROOT/row.composition.GRAPH))
    packed,_,entries,frame=row.post.program(film,row.CUE)
    base,_=row.post.film_scene_table.prepared_layout_from_blob(packed,False)
    source=entries[0].hlsl
    programs=[crop_source(source),crop_source(row.candidate(source))]
    @cache
    def shader(src,entry):
        key=sha256(src.encode()).hexdigest()[:20]+"-"+entry
        hlsl=work/(key+".hlsl")
        hlsl.write_text(src,encoding="utf-8",newline="\n")
        spv=hlsl.with_suffix(".spv")
        subprocess.run([dxc,"-T","cs_6_0","-E",entry,"-HV","2021","-Ges","-WX","-O2",
            "-spirv","-fvk-use-gl-layout","-fvk-t-shift","1","0","-fvk-u-shift","2","0",
            "-Fo",str(spv),str(hlsl)],check=True)
        return ctx.shader(spv,entry)
    dims={op.operands[-1].value:tuple(p.value for p in op.operands[:3])
          for op in frame if op.opcode=="frame.dispatch"}
    prep=shader(programs[0],"FilmPrepare")
    refit=shader(programs[0],"FilmRefit")
    primary=[shader(s,"CSMain") for s in programs]
    counts=[shader(track_slab_work(s,bool(i)),"CSMain") for i,s in enumerate(programs)]
    output_bytes=SIDE*SIDE*16
    normal_bytes=SIDE*SIDE*12
    buf=[ctx.buffer(UBO,0,bytes(16)),ctx.buffer(SSBO,1,packed),
         ctx.buffer(SSBO,2,bytes(output_bytes+SIDE*SIDE*4)),ctx.buffer(SSBO,3,bytes(base+normal_bytes))]

    def bind(target,idx):
        ctx.gl("glBindBuffer",None,U,U)(target,buf[idx].value)

    def read(idx,offset,size):
        result=C.create_string_buffer(size)
        bind(SSBO,idx)
        ctx.gl("glGetBufferSubData",None,U,Z,Z,P)(SSBO,offset,size,result)
        return result.raw

    results={}
    slab_stats={}
    for tick in (row.CUE.begin,row.CUE.tick,row.CUE.end-1,row.CUE.tick):
        for x,y in POSITIONS:
            bind(UBO,0)
            values=C.create_string_buffer(struct.pack("<4I",tick-row.CUE.begin,x,y,0))
            ctx.gl("glBufferSubData",None,U,Z,Z,P)(UBO,0,16,values)
            raw=[]
            for core in primary:
                ctx.dispatch(prep,dims[row.CUE.primary+1])
                ctx.dispatch(refit,dims[row.CUE.primary+2])
                ctx.dispatch(core,(SIDE//8,SIDE//8,1))
                raw.append((read(2,0,output_bytes),read(3,base,normal_bytes)))
            assert raw[0]==raw[1],(tick,x,y,[(sha256(a).hexdigest(),sha256(b).hexdigest()) for a,b in raw],
                 [sum(m!=n for m,n in zip(raw[0][i],raw[1][i],strict=True)) for i in range(2)])
            work=[]
            for i,core in enumerate(counts):
                ctx.dispatch(prep,dims[row.CUE.primary+1])
                ctx.dispatch(refit,dims[row.CUE.primary+2])
                ctx.dispatch(core,(SIDE//8,SIDE//8,1))
                assert (read(2,0,output_bytes),read(3,base,normal_bytes))==raw[i],(
                    tick,x,y,"slab instrumentation changed the observed output")
                work.append(struct.unpack(f"<{SIDE*SIDE}I",read(2,output_bytes,SIDE*SIDE*4)))
            assert all((a==b==0) or (a==24 and 8<=b<=16) for a,b in zip(*work,strict=True)),(tick,x,y)
            key=tick,x,y
            stats=tuple(map(sum,work))
            assert stats[0]>0 and stats[1]<stats[0],(key,"no observed slab-work reduction",stats)
            if key in slab_stats:
                assert slab_stats[key]==stats,(key,"slab work changed on re-entry")
            slab_stats[key]=stats
            hashes=[sha256(b).hexdigest() for b in raw[0]]
            if key in results:
                assert results[key]==hashes,(key,"re-entry")
            results[key]=hashes
            print(json.dumps(dict(tick=tick,xy=[x,y],extent=[SIDE,SIDE],rgba_depth=hashes[0],normals=hashes[1],slab_axes=list(stats))),flush=True)
    assert len(set(map(tuple,results.values())))>1,"vacuous result"
    print(json.dumps(dict(unique_pixels=len(results)*SIDE*SIDE,
                          ordinary_slab_axes=sum(item[0] for item in slab_stats.values()),
                          candidate_slab_axes=sum(item[1] for item in slab_stats.values()))),flush=True)


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--dxc",required=True,type=Path)
    a=p.parse_args()
    with tempfile.TemporaryDirectory(prefix="nw21-ab-row-") as work:
        run(str(a.dxc.resolve()),Path(work))
