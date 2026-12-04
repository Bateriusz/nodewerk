"""Optional c_break exact vertex, hit-record and native-coordinate FP32 parity."""
import argparse
import ctypes as C
from hashlib import sha256
import json
from pathlib import Path
import struct
import subprocess
import sys
import tempfile

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'tools'))
import nw20_whole_film as whole
import nw21_break_cache as cache
from nw17_film_software import LlvmPipe,SSBO,UBO,U,I,Z,P


SIDE=96
TICKS=(4608010,4608011,4917546,5513701,6418299,6418300,4917546)
CROPS=((504,212),(1792,1008),(2520,1560))
HEIGHT_CHECK="""
[numthreads(64,1,1)]
void CheckVertices(uint3 ix:SV_DispatchThreadID) {
    const uint stride=HEIGHT_CELLS+1u;
    if(ix.x>=stride*stride)return;
    const uint tick=actionAt(min(presentationTick,(uint)FILM_DURATION_TICKS));
"""+cache.TIME_BASIS+"""
    int2 cell=int2(ix.x%stride,ix.x/stride);
    precise float h=heightAt(cell,basis,1.0*heightGain(tick),time*0.25);
    precise float n=heightAt(cell,basis,-1.0*heightGain(tick),time*0.25);
    outputImage.Store4(ix.x*16u,asuint(float4(h,cacheHeight(heightCacheBase(),cell,0),
                                             n,cacheHeight(heightCacheBase(),cell,1))));
}
"""
RAYS="""
float3 fromHeight(float3 p,uint axis){
    if(axis==1)return float3(-p.x,p.y,p.z);
    if(axis==2)return float3(-p.x,-p.z,p.y);
    return p.yxz;
}
[numthreads(64,1,1)]
void CheckHeightHits(uint3 ix:SV_DispatchThreadID){
    uint axis=(ix.x/64u)%3u, n=ix.x%64u;
    float sign=ix.x<192u?1.0:-1.0;
    float x=n==0?16.0:n==1?asfloat(0x41800001u):n>=60?0.25:float(n%8u)*3.25-12.5;
    float z=n>=60?0.125:float(n/8u)*3.25-12.5;
    float3 o=fromHeight(float3(x,30.0*sign,z),axis),d=fromHeight(float3(0,-sign,0),axis);
    uint tick=actionAt(min(presentationTick,(uint)FILM_DURATION_TICKS));
    ObjectFrame pose=(ObjectFrame)0;
    pose.inverse=float4x4(1,0,0,0,0,1,0,0,0,0,1,0,0,0,0,1);
    SurfaceSpec s=(SurfaceSpec)0;
    s.axis=axis;s.count=32u;s.spacing=1.0;
    Hit nearest=(Hit)0;nearest.distance=64;nearest.objectId=0xffffffffu;
    bool unmasked=traceHeight(pose,s,17u,tick,o,d,o,d,0,64,nearest);
    Hit hit=(Hit)0;hit.distance=64;hit.objectId=0xffffffffu;
    s.masked=n<60u;
    if(n>=60u){
        hit.distance=nearest.distance;
        hit.objectId=n%2u?18u:16u;
    }
    bool found=traceHeight(pose,s,17u,tick,o,d,o,d,0,64,hit);
    outputImage.Store4(ix.x*48u,uint4(uint(unmasked),uint(found),asuint(nearest.distance),asuint(hit.distance)));
    outputImage.Store4(ix.x*48u+16u,uint4(hit.objectId,hit.sliceTint,asuint(hit.normal.xy)));
    outputImage.Store4(ix.x*48u+32u,asuint(float4(hit.normal.z,hit.localHit)));
}
"""


def compact(source):
    source=cache.one(source,'Buffer<uint> sceneWords : register(t0);',
                     'StructuredBuffer<uint> sceneWords : register(t0);')
    source=source.replace('uint count;sceneWords.GetDimensions(count);',
                          'uint count,stride;sceneWords.GetDimensions(count,stride);')
    source=cache.one(source,'uint presentationTick; }','uint presentationTick; uint probeX,probeY; }')
    at=source.index('void CSMain(')
    head,body=source[:at],source[at:]
    body=cache.one(body,'    if(!inFull(pixel.xy))return;',
                  f'    uint dst=pixel.x+{SIDE}u*pixel.y;pixel.xy+=uint2(probeX,probeY);\n    if(!inFull(pixel.xy))return;')
    body=cache.one(body,'outputImage.Store4(screenIndex(pixel.xy)*16,','outputImage.Store4(dst*16u,')
    body=cache.one(body,'preparedScene.Store3(normalAddress(pixel.xy),','preparedScene.Store3(preparedStride()+12u*dst,')
    return head+body


def run(dxc,tmp):
    ctx=LlvmPipe()
    f,_,_,_,_,_=cache.program()
    prog={}
    buffers={}
    def compile_(source,entry):
        key=sha256(source.encode()).hexdigest()[:12]+'-'+entry
        if key in prog:return prog[key]
        p,q=tmp/(key+'.hlsl'),tmp/(key+'.spv')
        p.write_text(source)
        subprocess.run([dxc,'-T','cs_6_0','-E',entry,'-HV','2021','-Ges','-WX','-O2',
           '-spirv','-fvk-use-gl-layout','-fvk-t-shift','1','0','-fvk-u-shift','2','0',
           '-Fo',str(q),str(p)],check=True)
        prog[key]=ctx.shader(q,entry)
        return prog[key]
    w,h=cache.EXTENT
    alias=688+12*w*h
    ubo=ctx.buffer(UBO,0,bytes(16))
    out=ctx.buffer(SSBO,2,bytes(SIDE*SIDE*16))
    scratch=ctx.buffer(SSBO,3,bytes(alias+cache.HEIGHT_BYTES))
    def read(buffer,offset,size):
        val=C.create_string_buffer(size)
        ctx.gl('glBindBuffer',None,U,U)(SSBO,buffer.value)
        ctx.gl('glGetBufferSubData',None,U,Z,Z,P)(SSBO,offset,size,val)
        return val.raw
    def write(target,buffer,offset,data):
        ctx.gl('glBindBuffer',None,U,U)(target,buffer.value)
        ctx.gl('glBufferSubData',None,U,Z,Z,P)(target,offset,len(data),C.create_string_buffer(data))
    witness=[]
    for tick in TICKS:
        i=7 if tick<cache.FIRST else 8 if tick<cache.END else 9
        if i not in buffers:
            clip=f.clips[i]
            raw,_,shaders,seq=whole.scene_program(clip,i,16+i,127,cache.EXTENT)
            stride,_=whole.film_scene_table.prepared_layout_from_blob(raw,False)
            programs=(compact(shaders[0].hlsl),compact(cache.candidate_hlsl(shaders[0].hlsl)) if i==8 else compact(shaders[0].hlsl))
            dims={op.operands[-1].value:tuple(p.value for p in op.operands[:3]) for op in seq if op.opcode=='frame.dispatch'}
            buffers[i]=(ctx.buffer(SSBO,1,raw),stride,programs,dims)
        table,stride,sources,dims=buffers[i]
        ctx.gl('glBindBufferBase',None,U,U,U)(SSBO,1,table.value)
        local=tick-f.clips[i].start+f.clips[i].local_start
        arms=[]
        for s in sources:
            write(UBO,ubo,0,struct.pack('<4I',local,0,0,0))
            # The next frame must renew all cache bytes even if AO or a
            # different cue has overwritten the alias after the last frame.
            write(SSBO,scratch,alias,b'\x5a'*cache.HEIGHT_BYTES)
            ctx.dispatch(compile_(s,'FilmPrepare'),dims[128])
            ctx.dispatch(compile_(s,'FilmRefit'),dims[129])
            fields=[]
            if i==8:
                if s==sources[1]:
                    ctx.dispatch(compile_(s+HEIGHT_CHECK,'CheckVertices'),(67,1,1))
                    data=read(out,0,4225*16)
                    assert all(p==cp and n==cn for p,cp,n,cn in struct.iter_unpack('<4I',data)),tick
                ctx.dispatch(compile_(s+RAYS,'CheckHeightHits'),(6,1,1))
                data=read(out,0,384*48)
                rows=[struct.unpack_from('<4I',data,j*48) for j in range(384)]
                assert all(rows[64*j][0] and not rows[64*j+1][0] for j in range(6))
                assert all(rows[64*j+60][0:2]==(1,0) and rows[64*j+61][0:2]==(1,1) for j in range(6))
                masked=sum(1 for j,(u,v,t,z) in enumerate(rows) if j%64<60 and u and (not v or z!=t))
                assert masked, 'test did not see authored coverage reject the nearest candidate'
                fields.append(sha256(data).hexdigest())
            for x,y in CROPS:
                write(UBO,ubo,0,struct.pack('<4I',local,x,y,0))
                ctx.dispatch(compile_(s,'CSMain'),(12,12,1))
                fields.append(sha256(read(out,0,SIDE*SIDE*16)+read(scratch,stride,SIDE*SIDE*12)).hexdigest())
            arms.append(fields)
        assert arms[0]==arms[1],(tick,arms)
        row={'tick':tick,'cue':f.clips[i].label,'hashes':arms[0]}
        witness.append(row)
        print(json.dumps(row),flush=True)
    assert witness[2]==witness[-1], 'stale scratch following cross-cue re-entry'
    return witness


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--dxc',required=True);p.add_argument('--json',type=Path)
    a=p.parse_args()
    with tempfile.TemporaryDirectory() as d:r=run(a.dxc,Path(d))
    if a.json:a.json.write_text(json.dumps(r,indent=2)+'\n')
