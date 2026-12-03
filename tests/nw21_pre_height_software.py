"""Optional exact LLVMPipe check on both real native-coordinate cue programs."""
import argparse
import ctypes as C
from hashlib import sha256
import json
from pathlib import Path
import struct
import subprocess
import sys
import tempfile

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
from nw17_film_software import LlvmPipe,SSBO,UBO,U,Z,P
from nw21_break_software import compact,SIDE
import nw21_pre_height_probe as probe


def run(dxc,tmp):
    ctx=LlvmPipe()
    film=probe.composition.read(probe.compiler.load_graph(probe.ROOT/probe.composition.GRAPH))
    w,h=probe.known.EXTENT
    ubo=ctx.buffer(UBO,0,bytes(16))
    out=ctx.buffer(SSBO,2,bytes(SIDE*SIDE*16))
    scratch=ctx.buffer(SSBO,3,bytes(688+12*w*h+probe.known.HEIGHT_BYTES))
    prog={}
    def compile_(source,entry):
        key=sha256(source.encode()).hexdigest()[:20]+'-'+entry
        if key not in prog:
            p,q=tmp/(key+'.hlsl'),tmp/(key+'.spv')
            p.write_text(source)
            subprocess.run([dxc,'-T','cs_6_0','-E',entry,'-HV','2021','-Ges','-WX','-O2',
                '-spirv','-fvk-use-gl-layout','-fvk-t-shift','1','0','-fvk-u-shift','2','0',
                '-Fo',str(q),str(p)],check=True)
            prog[key]=ctx.shader(q,entry)
        return prog[key]
    def read(buffer,offset,size):
        dest=C.create_string_buffer(size)
        ctx.gl('glBindBuffer',None,U,U)(SSBO,buffer.value)
        ctx.gl('glGetBufferSubData',None,U,Z,Z,P)(SSBO,offset,size,dest)
        return dest.raw
    def write(target,buffer,offset,data):
        ctx.gl('glBindBuffer',None,U,U)(target,buffer.value)
        ctx.gl('glBufferSubData',None,U,Z,Z,P)(target,offset,len(data),C.create_string_buffer(data))
    result={}
    for cue in probe.CUES:
        raw,_,shaders,_=probe.program(film,cue)
        table=ctx.buffer(SSBO,1,raw)
        ctx.gl('glBindBufferBase',None,U,U,U)(SSBO,1,table.value)
        alias=cue.stride+12*w*h
        ordinary=shaders[0].hlsl
        candidate=probe.candidate(ordinary,cue)
        witness=probe.witness(ordinary,cue)
        # SPIR-V tooling must expose t0 as an SSBO for our software GPU.
        witness=witness.replace('Buffer<uint> sceneWords : register(t0);','StructuredBuffer<uint> sceneWords : register(t0);')
        witness=witness.replace('uint count;sceneWords.GetDimensions(count);',
                                'uint count,stride;sceneWords.GetDimensions(count,stride);')
        checked=[];vertices=0
        for t in cue.sequence:
            if not cue.begin<=t<cue.end: continue
            local=t-cue.begin
            arms=[]
            for i,raw_source in enumerate((ordinary,candidate)):
                source=compact(raw_source)
                write(UBO,ubo,0,struct.pack('<4I',local,0,0,0))
                # Make the reuse proof non-vacuous even without dispatching
                # the unrelated screen passes on the software GPU.
                write(SSBO,scratch,alias,bytes([0xa5 if vertices%2==0 else 0x5a])*probe.known.HEIGHT_BYTES)
                ctx.dispatch(compile_(source,'FilmPrepare'),(1,1,1))
                ctx.dispatch(compile_(source,'FilmRefit'),(cue.refit_x,1,1))
                if i==1:
                    ctx.dispatch(compile_(witness,'CSMain'),(9,1,1))
                    data=read(out,0,4225*16)
                    assert all(a==c and b==d for a,b,c,d in struct.iter_unpack('<4I',data)),(cue.key,t)
                    vertices+=4225
                rendered=[]
                for x,y in ((504,212),(1792,1008),(2520,1560)):
                    write(UBO,ubo,0,struct.pack('<4I',local,x,y,0))
                    ctx.dispatch(compile_(source,'CSMain'),(12,12,1))
                    pixels=read(out,0,SIDE*SIDE*16)
                    normals=read(scratch,cue.stride,SIDE*SIDE*12)
                    rendered.append(sha256(pixels+normals).hexdigest())
                arms.append(rendered)
            assert arms[0]==arms[1],(cue.key,t,arms)
            checked.append({'tick':t,'fp32_pixel_depth_normals':arms[0]})
        assert checked[1]==checked[-1]
        assert len({x["fp32_pixel_depth_normals"][1] for x in checked})>1
        result[cue.key]={'auxiliary_signed_vertices':vertices,'frames':checked,
                         'pixels':len(checked)*3*SIDE*SIDE}
        print(cue.key,vertices,len(checked)*3*SIDE*SIDE,flush=True)
    return result


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--dxc',required=True);p.add_argument('--json',type=Path)
    a=p.parse_args()
    with tempfile.TemporaryDirectory() as d:
        r=run(a.dxc,Path(d))
    if a.json:
        a.json.write_text(json.dumps(r,indent=2)+'\n')
