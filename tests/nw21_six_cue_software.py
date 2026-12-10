"""Optional real DXC/llvmpipe proof for four candidates. Does not run in CI."""
import argparse
import ctypes as C
from dataclasses import replace
from functools import cache
from hashlib import sha256
import json
from pathlib import Path
import struct,subprocess,sys,tempfile

import nw20_composition as c
import nw20_whole_film as w
import nw03_compiler as k
import nwp_package as n
import nw21_post_ab_row_software as sw
import nw21_six_cue_probe as s

ROOT=Path.cwd()
SLOTS={5:('pre-d',2808896,71),6:('pre-e',3410332,92),9:('post-aa',6888904,148),10:('post-ab',7273384,169)}
N=sw.SIDE**2
DY=sw.SIDE//8
OUT=16*N
NOR=12*N

from nw21_partition import one

def crop_source(source):
    source=one(source,"Buffer<uint> sceneWords : register(t0);",
               "StructuredBuffer<uint> sceneWords : register(t0);")
    dimensions="uint count;sceneWords.GetDimensions(count);"
    if source.count(dimensions) not in (1,2):
        raise ValueError("missing original scalar-map/partition resources")
    source=source.replace(dimensions,"uint count,stride;sceneWords.GetDimensions(count,stride);")
    source=one(source,"uint presentationTick; }","uint presentationTick; uint probeX,probeY; }")
    start=source.index("void CSMain(")
    block=source[start:]
    block=one(block,"    if(!inFull(pixel.xy))return;",
        f"    uint dst=pixel.x+{sw.SIDE}u*pixel.y;pixel.xy+=uint2(probeX,probeY);\n    if(!inFull(pixel.xy))return;")
    block=one(block,"outputImage.Store4(screenIndex(pixel.xy)*16,","outputImage.Store4(dst*16u,")
    block=one(block,"preparedScene.Store3(normalAddress(pixel.xy),","preparedScene.Store3(preparedStride()+12u*dst,")
    return source[:start]+block


def count(source,tail=False,crop=64):
    start=source.index('bool tracePartition(')
    end=source.index('bool traceObject(',start)
    body=source[start:end]
    if tail:
        body=one(body,'if(next<0){--pending;', 'if(next<0){nw15Pops++;--pending;')
        body=one(body,'int node=next;float', 'nw15Visits++;int node=next;float')
        body=one(body,'                if(links.y>=0){todo[pending]', '                if(links.y>=0){nw15Pushes++;todo[pending]')
    else:
        body=one(body,'todo[0]=0;', 'nw15Pushes++;todo[0]=0;')
        body=one(body,'--pending;int node=todo[pending]', 'nw15Visits++;nw15Pops++;--pending;int node=todo[pending]')
        body=one(body,'            if(links.y>=0){todo[pending]', '            if(links.y>=0){nw15Pushes++;todo[pending]')
        body=one(body,'            if(links.x>=0){todo[pending]', '            if(links.x>=0){nw15Pushes++;todo[pending]')
    body=one(body,'            uint record=records+6u*uint(node);',
                  '            nw15Loads++;uint record=records+6u*uint(node);')
    source=source[:start]+'static uint nw15Visits,nw15Pops,nw15Pushes,nw15Loads;\n'+body+source[end:]
    source=one(source,'    uint dst=', '    nw15Visits=0u;nw15Pops=0u;nw15Pushes=0u;nw15Loads=0u;\n    uint dst=')
    mark='    preparedScene.Store3(preparedStride()+12u*dst,asuint(normal));'
    return one(source,mark,mark+f'\n    outputImage.Store4({crop*crop*16}u+16u*dst,uint4(nw15Visits,nw15Pops,nw15Pushes,nw15Loads));')


def test(dxc,tmp,selected,package,dev):
    failures=0
    ctx=sw.LlvmPipe()
    raw=package.read_bytes()
    assert dev or sha256(raw).hexdigest()==s.ORDINARY_NWP
    model=n.decode_package(raw,allow_dev=dev)
    film=c.read(k.load_graph(c.GRAPH))
    start=[i for i,a in enumerate(model.frame) if a.opcode=='frame.select_cue']
    data_by_name={p.name:p.value for p in model.parameters}
    @cache
    def shader(text,entry):
        name=sha256(text.encode()).hexdigest()[:24]+'-'+entry
        p=tmp/(name+'.hlsl')
        p.write_text(text,encoding='utf-8',newline='\n')
        spv=p.with_suffix('.spv')
        subprocess.run([dxc,'-T','cs_6_0','-E',entry,'-HV','2021','-Ges','-WX','-O2','-spirv',
            '-fvk-use-gl-layout','-fvk-t-shift','1','0','-fvk-u-shift','2','0','-Fo',str(spv),str(p)],check=True)
        return ctx.shader(spv,entry)
    for i,(key,tick,slot) in SLOTS.items():
        if selected and key not in selected:
            continue
        try:
            clip=film.clips[i]
            data,_,shaders,frame=w.scene_program(clip,i,i+16,slot,(3840,2160))
            assert data==data_by_name[f'nw.buffer.init.{i+16}']
            assert list(model.frame[start[i]:start[i]+len(frame)])==frame
            original=shaders[0].hlsl
            variant=s.candidate(original)
            dp=tmp/(key+'-ordinary.dxil')
            ds=tmp/(key+'-stack.dxil')
            for h,p in ((original,dp),(variant,ds)):
                k.compile_generated_shader(replace(shaders[0],hlsl=h),p,
                    dxc_executable=dxc,optimization='O2',pinned_dxc_version=k.load_pinned_dxc_version(ROOT),allow_unpinned_dxc=True)
            source=crop_source(original)
            row=crop_source(variant)
            programs=[shader(x,'CSMain') for x in (source,row,count(source),count(row,True))]
            dims={op.operands[-1].value:tuple(p.value for p in op.operands[:3]) for op in frame if op.opcode=='frame.dispatch'}
            prep,refit=shader(source,'FilmPrepare'),shader(source,'FilmRefit')
            base,_=w.film_scene_table.prepared_layout_from_blob(data,False)
            buf=[ctx.buffer(sw.UBO,0,bytes(16)),ctx.buffer(sw.SSBO,1,data),
                 ctx.buffer(sw.SSBO,2,bytes(OUT*2)),ctx.buffer(sw.SSBO,3,bytes(base+NOR))]
            def bind(target,j):
                ctx.gl('glBindBuffer',None,sw.U,sw.U)(target,buf[j].value)
            def read(j,offset,count):
                out=C.create_string_buffer(count)
                bind(sw.SSBO,j)
                ctx.gl('glGetBufferSubData',None,sw.U,sw.Z,sw.Z,sw.P)(sw.SSBO,offset,count,out)
                return out.raw
            results={}
            tests=(tick,clip.start,clip.end-1,tick)
            for t in tests:
                for x,y in sw.POSITIONS:
                    bind(sw.UBO,0)
                    args=C.create_string_buffer(struct.pack('<4I',t-clip.start+clip.local_start,x,y,0))
                    ctx.gl('glBufferSubData',None,sw.U,sw.Z,sw.Z,sw.P)(sw.UBO,0,16,args)
                    raw=[]; counters=[]
                    for arm,program in enumerate(programs):
                        ctx.dispatch(prep,dims[slot+1]);ctx.dispatch(refit,dims[slot+2]);ctx.dispatch(program,(DY,DY,1))
                        raw.append((read(2,0,OUT),read(3,base,NOR)))
                        if arm>=2:
                            counters.append(tuple(struct.iter_unpack('<4I',read(2,OUT,OUT))))
                    if any(r!=raw[0] for r in raw[1:]):
                        print(json.dumps(dict(cue=key,tick=t,xy=[x,y],status='parity_rejected',mismatch=[
                            [sum(x!=y for x,y in zip(raw[0][0],r[0])),sum(x!=y for x,y in zip(raw[0][1],r[1]))] for r in raw[1:]])),flush=True)
                        raise ValueError('ordinary/candidate/counter output did not match')
                    a,b=counters
                    for z,v in zip(a,b,strict=True):
                        assert z[0]==v[0] and z[3]==v[3] and z[1]==z[2]==z[0] and v[1]==v[2] and v[1]<=z[1],(z,v)
                    counts=[list(map(sum,zip(*z))) for z in counters]
                    assert counts[0][0]>0 and counts[1][1]<counts[0][1],(key,t,x,y,counts)
                    result=[list(map(lambda r:sha256(r).hexdigest(),raw[0])),counts]
                    if (t,x,y) in results:
                        assert results[t,x,y]==result,('re-entry',key,t,x,y)
                    results[t,x,y]=result
                    print(json.dumps(dict(cue=key,tick=t,xy=[x,y],sha=result[0],counts=counts)),flush=True)
            total=lambda k: [sum(v[1][j][k] for v in results.values()) for j in (0,1)]
            print(json.dumps(dict(cue=key,qualifies=True,unique_pixels=len(results)*N,visits=total(0),pops=total(1),pushes=total(2),
                                  plane_loads=total(3),local_dxc_bytes=[dp.stat().st_size,ds.stat().st_size])),flush=True)
        except Exception as e:
            print(json.dumps(dict(cue=key,qualifies=False,error=str(e))),flush=True)
            failures+=1
    return failures

if __name__=='__main__':
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--dxc',type=Path,required=True)
    cli.add_argument('--package',type=Path,required=True)
    cli.add_argument('--cue',action='append',default=[])
    cli.add_argument('--dev',action='store_true')
    opt=cli.parse_args()
    with tempfile.TemporaryDirectory(prefix='batch-stack-') as x:
        raise SystemExit(int(bool(test(str(opt.dxc.resolve()),Path(x),opt.cue,opt.package,opt.dev))))
