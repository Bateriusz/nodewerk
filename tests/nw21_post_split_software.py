"""Opt-in LLVMPipe execution of the two true native UHD split primary shaders."""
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
from nw17_film_software import LlvmPipe,SSBO,UBO,U,Z,P,I
import nw21_post_split_probe as probe


def run(dxc,assets,work):
    ctx=LlvmPipe()
    raw=(assets/"the_cube.nwp").read_bytes()
    package=probe.nwp.decode_package(raw,allow_dev=True)
    film=probe.composition.read(probe.compiler.load_graph(probe.composition.GRAPH))
    output_bytes=16*probe.PIXELS
    buf=[ctx.buffer(UBO,0,bytes(16)),ctx.buffer(SSBO,2,bytes(output_bytes)),
         ctx.buffer(SSBO,3,bytes(next(r.size_bytes for r in package.resources if r.resource_id==7)))]
    normal_bytes=12*probe.PIXELS
    ao_bytes=4*probe.PIXELS

    @cache
    def shader(source,entry):
        # t0 reads the exact same 32-bit scene words using the GL storage view.
        gl=probe.one(source,"Buffer<uint> sceneWords : register(t0);",
                     "StructuredBuffer<uint> sceneWords : register(t0);")
        dimensions="uint count;sceneWords.GetDimensions(count);"
        # The authored cues carry both scalar-mask and partition SRV tables.
        assert gl.count(dimensions)==2
        gl=gl.replace(dimensions,"uint count,stride;sceneWords.GetDimensions(count,stride);")
        key=sha256(gl.encode()).hexdigest()[:20]+"-"+entry
        p=work/(key+".hlsl")
        p.write_text(gl,encoding="utf-8",newline="\n")
        spv=p.with_suffix(".spv")
        subprocess.run([dxc,"-T","cs_6_0","-E",entry,"-HV","2021","-Ges","-WX","-O2",
            "-spirv","-fvk-use-gl-layout","-fvk-t-shift","1","0","-fvk-u-shift","2","0",
            "-Fo",str(spv),str(p)],check=True)
        return ctx.shader(spv,entry)

    def bind(target,b):
        ctx.gl("glBindBuffer",None,U,U)(target,b.value)

    def checksum(b,offset,size):
        result=C.create_string_buffer(size)
        bind(SSBO,b)
        ctx.gl("glGetBufferSubData",None,U,Z,Z,P)(SSBO,offset,size,result)
        return sha256(memoryview(result)).hexdigest()

    def tick(t):
        values=C.create_string_buffer(struct.pack("<4I",t,0,0,0))
        bind(UBO,buf[0])
        ctx.gl("glBufferSubData",None,U,Z,Z,P)(UBO,0,16,values)

    def run_cue(cue):
        packed,scratch,entries,frame=probe.program(film,cue)
        proof=probe.check_schedule(package,cue,packed,scratch,frame)
        src=entries[0].hlsl
        trace,shade=probe.sources(src)
        table=ctx.buffer(SSBO,1,packed)
        prepare=shader(src,"FilmPrepare")
        refit=shader(src,"FilmRefit")
        ordinary=shader(src,"CSMain")
        traversal=shader(trace,"CSMain")
        shading=shader(shade,"CSMain")
        stride=proof["handoff_bytes"]["normal"][0]
        report={}
        dims=(480,270,1)
        try:
            for sample in (cue.begin,cue.tick,cue.end-1,cue.tick):
                tick(sample-cue.begin)
                arms=[]
                for split in (False,True):
                    ctx.dispatch(prepare,(1,1,1))
                    ctx.dispatch(refit,(3,1,1))
                    if split:
                        # Refill the future AO bank with a nonidentity pattern
                        # so sampling uninitialized packet words cannot match.
                        bind(SSBO,buf[2])
                        dest=C.byref(U(0xDEADC0DE))
                        ctx.gl("glClearBufferSubData",None,U,U,Z,Z,U,U,P)(
                            SSBO,0x8236,stride+normal_bytes,ao_bytes,0x8D94,0x1405,dest)
                        ctx.dispatch(traversal,dims)
                        assert checksum(buf[2],stride+normal_bytes,ao_bytes)!=sha256(
                            struct.pack("<I",0xDEADC0DE)*probe.PIXELS).hexdigest()
                        ctx.dispatch(shading,dims)
                    else:
                        ctx.dispatch(ordinary,dims)
                    arms.append((checksum(buf[1],0,output_bytes),checksum(buf[2],stride,normal_bytes)))
                assert arms[0]==arms[1],(cue.key,sample,arms)
                if sample in report:
                    assert report[sample]==arms[0],(cue.key,"re-entry",sample,arms)
                report[sample]=arms[0]
                print(cue.key,sample,*arms[0],flush=True)
        finally:
            ctx.gl("glDeleteBuffers",None,I,P)(1,C.byref(table))
        assert len(set(report.values()))>1
        return report

    return {cue.key:run_cue(cue) for cue in probe.CUES}


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--dxc",required=True,type=Path)
    p.add_argument("--assets",required=True,type=Path)
    p.add_argument("--json",type=Path)
    a=p.parse_args()
    with tempfile.TemporaryDirectory(prefix="nw21-post-") as work:
        result=run(str(a.dxc.resolve()),a.assets,Path(work))
    if a.json:
        a.json.write_text(json.dumps(result,indent=2)+"\n",encoding="utf-8",newline="\n")
