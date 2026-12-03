"""Opt-in llvmpipe execution of primary variants on actual UHD native crop rays.

This is NOT physical UHD timing. Keep native world coordinates, shader inputs
and dispatch math; compact just the selected crop's final color/depth/normal
stores. Test multiple viewpoints against the unmodified tile-order algorithm.
"""
import argparse, ctypes as C, hashlib, json, statistics, struct, subprocess, sys, tempfile, time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'tools'))
import nw03_compiler as k
import nw20_composition as c
import nw20_whole_film as w
import nw21_primary_diagnostic as probe
from nw17_film_software import LlvmPipe,SSBO,UBO,I,U,Z,P

SIDE=96
MODES=('baseline','near-first','trace-witness')
CLIPS={5:[2_798_143,2_962_292,3_126_438],6:[3_620_240],9:[6_747_444],10:[7_405_731],14:[10_121_165]}


def edge_cases(ctx,dxc,tmp):
    # Reuse actual generated partition and masked field with a controlled
    # two-replica NFS3 fixture. Distances and tie normals are known a priori.
    from test_nw13_film_partition import shot
    import nw13_film as film
    doc,node=shot()
    admitted,_,_=film.admit_film(doc,node)
    _,recipes,bounds,scene,settings,_=admitted
    packed=film.packed_scene(scene,recipes,bounds,settings['rendering']['epsilon'])
    src=film.emit(doc,node,entry_point='CSMain')
    src=probe.one(src,'Buffer<uint> sceneWords : register(t0);',
                  'StructuredBuffer<uint> sceneWords : register(t0);')
    src=probe.one(src,'uint count;sceneWords.GetDimensions(count);',
                  'uint count,stride;sceneWords.GetDimensions(count,stride);')
    src+='''
[numthreads(8,1,1)]
void EdgeCases(uint3 ix:SV_DispatchThreadID) {
    uint i=ix.x;
    float3 o=float3(.25,-.75,0),d=float3(-1,1,0);
    float begin=0,end=4;
    SurfaceSpec spec=(SurfaceSpec)0;
    if(i==1)o.z=.5;                              // exact slab boundary
    if(i==2)o.z=asfloat(0x3f000001u);            // just outside the slab
    if(i==3 || i==4){o=float3(-2,0,0);d=float3(1,0,0);spec.masked=i==3;}
    if(i==5){o=float3(2,0,0);d=float3(-1,0,0);}
    if(i==6)end=.25;                             // exclusive ray end
    if(i==7)begin=.25;                           // inclusive first hit
    ObjectFrame pose=(ObjectFrame)0;
    pose.inverse=float4x4(1,0,0,0, 0,1,0,0, 0,0,1,0, 0,0,0,1);
    Hit hit=(Hit)0;
    hit.distance=end;hit.objectId=0xffffffffu;
    bool found=tracePartition(pose,spec,7,0,o,d,o,d,begin,end,hit);
    outputImage.Store4(i*32,asuint(float4(found?hit.distance:-1,hit.normal)));
    outputImage.Store4(i*32+16,uint4(hit.objectId,asuint(hit.localHit)));
}
'''
    near=probe.variant_source(src,'near-first')
    # The seam case must exercise an actual equal-distance replacement on the GPU.
    # Dropping ties from the early slab rejection changes the winning normal.
    broken=probe.one(near,'low>hit.distance','low>=hit.distance')
    bas=[ctx.buffer(SSBO,1,packed),ctx.buffer(SSBO,2,bytes(8*32))]
    def run_one(shader,label):
        p=tmp/(label+'.hlsl');q=tmp/(label+'.spv')
        p.write_text(shader)
        subprocess.run([dxc,'-T','cs_6_0','-E','EdgeCases','-HV','2021','-Ges','-WX','-O2',
           '-spirv','-fvk-use-gl-layout','-fvk-t-shift','1','0','-fvk-u-shift','2','0',
           '-Fo',str(q),str(p)],check=True)
        pr=ctx.shader(q,'EdgeCases');ctx.dispatch(pr,(1,1,1))
        values=C.create_string_buffer(8*32)
        ctx.gl('glBindBuffer',None,U,U)(SSBO,bas[1].value)
        ctx.gl('glGetBufferSubData',None,U,Z,Z,P)(SSBO,0,len(values),values)
        ctx.gl('glDeleteProgram',None,U)(pr)
        return values.raw
    reference=run_one(src,'edge-baseline')
    candidate=run_one(near,'edge-near-first')
    negative=run_one(broken,'edge-drop-tie')
    actual=[struct.unpack_from('<4f',reference,offset) for offset in range(0,len(reference),32)]
    broken_hit=struct.unpack_from('<4f',negative)
    want=[(.25,1,0,0),(.25,1,0,0),(-1,0,0,0),(1.5,-1,0,0),(1,-1,0,0),
          (1,1,0,0),(-1,0,0,0),(.25,1,0,0)]
    assert actual==want,actual
    assert reference==candidate,(reference,candidate)
    assert broken_hit[0]==.25 and broken_hit[1:]!=(1,0,0),broken_hit
    print(json.dumps({'edge_cases':8,'distances_normals':actual,'negative_tie':broken_hit}),flush=True)
    ids=(U*len(bas))(*(o.value for o in bas));ctx.gl('glDeleteBuffers',None,I,P)(len(bas),ids)


def run(dxc,tmp):
    ctx=LlvmPipe()
    edge_cases(ctx,dxc,tmp)
    f=c.read(k.load_graph(ROOT/c.GRAPH)); records=[]
    for i,ticks in CLIPS.items():
        clip=f.clips[i]
        raw,_,shaders,seq=w.scene_program(clip,i,16+i,1,(3840,2160),near_first=False)
        first=shaders[0].hlsl
        # The emulation uses the identical 32-bit NFS3 words as GL SSBO t0.
        first=first.replace('Buffer<uint> sceneWords : register(t0);','StructuredBuffer<uint> sceneWords : register(t0);')
        first=first.replace('uint count;sceneWords.GetDimensions(count);','uint count,stride;sceneWords.GetDimensions(count,stride);')
        first=probe.one(first,'uint presentationTick; }','uint presentationTick; uint probeX,probeY; }')
        block=first.index('void CSMain(')
        head,body=first[:block],first[block:]
        body=probe.one(body,'    if(!inFull(pixel.xy))return;',f'    uint dst=pixel.x+{SIDE}u*pixel.y;pixel.xy+=uint2(probeX,probeY);\n    if(!inFull(pixel.xy))return;')
        body=probe.one(body,'outputImage.Store4(screenIndex(pixel.xy)*16,','outputImage.Store4(dst*16u,')
        body=probe.one(body,'preparedScene.Store3(normalAddress(pixel.xy),','preparedScene.Store3(preparedStride()+12u*dst,')
        src=head+body
        def program(src,entry):
            path=tmp/f'{i}-{entry}.hlsl'; spv=path.with_suffix('.spv'); path.write_text(src)
            subprocess.run([dxc,'-T','cs_6_0','-E',entry,'-HV','2021','-Ges','-WX','-O2','-spirv','-fvk-use-gl-layout',
                '-fvk-t-shift','1','0','-fvk-u-shift','2','0','-Fo',str(spv),str(path)],check=True)
            return ctx.shader(spv,entry)
        prepare=program(src,'FilmPrepare'); refit=program(src,'FilmRefit')
        modes=MODES if i!=14 else ('baseline',)
        programs={mode:program(src if mode=='baseline' else probe.variant_source(src,mode),'CSMain') for mode in modes}
        base,_=w.film_scene_table.prepared_layout_from_blob(raw,False)
        bufs=[ctx.buffer(UBO,0,bytes(16)),ctx.buffer(SSBO,1,raw),ctx.buffer(SSBO,2,bytes(SIDE*SIDE*16)),ctx.buffer(SSBO,3,bytes(base+SIDE*SIDE*12))]
        dims={op.operands[-1].value:tuple(p.value for p in op.operands[:3]) for op in seq if op.opcode=='frame.dispatch'}
        def read(id,offset,size):
            out=C.create_string_buffer(size); ctx.gl('glBindBuffer',None,U,U)(SSBO,id.value)
            ctx.gl('glGetBufferSubData',None,U,Z,Z,P)(SSBO,offset,size,out); return out.raw
        for g in ticks:
            for x,y in [(504,212),(1792,1008),(2520,1560)]:
                t=g-clip.start+clip.local_start
                vals=struct.pack('<4I',t,x,y,0)
                ctx.gl('glBindBuffer',None,U,U)(UBO,bufs[0].value)
                ctx.gl('glBufferSubData',None,U,Z,Z,P)(UBO,0,16,C.create_string_buffer(vals))
                ctx.dispatch(prepare,dims[2]);ctx.dispatch(refit,dims[3])
                timings={m:[] for m in modes}; colors={}; depths={}; normals={}
                for order in [modes,modes[::-1],modes,modes[::-1]]:
                    for mode in order:
                        then=time.perf_counter_ns()
                        ctx.dispatch(programs[mode],(SIDE//8,SIDE//8,1))
                        timings[mode].append((time.perf_counter_ns()-then)/1e6)
                        if mode in colors: continue
                        rb=read(bufs[2],0,SIDE*SIDE*16)
                        depths[mode]=hashlib.sha256(b''.join(rb[i+12:i+16] for i in range(0,len(rb),16))).hexdigest()
                        colors[mode]=hashlib.sha256(rb).hexdigest()
                        normals[mode]=hashlib.sha256(read(bufs[3],base,SIDE*SIDE*12)).hexdigest()
                # Per-pixel exact image agreement + retained witness geometry.
                assert len(set(depths.values()))==1 and len(set(normals.values()))==1,(i,g,x,y,depths,normals)
                assert i==14 or colors['near-first']==colors['baseline'],(i,g,x,y,colors)
                rec=dict(clip=clip.label,tick=g,xy=[x,y],size=SIDE,rgba32f=colors,depth=depths['baseline'],
                         normal=normals['baseline'],software_ms={m:round(statistics.median(v[1:]),4) for m,v in timings.items()})
                print(json.dumps(rec),flush=True); records.append(rec)
        ids=(U*len(bufs))(*(o.value for o in bufs)); ctx.gl('glDeleteBuffers',None,I,P)(len(bufs),ids)
        for prog in {*programs.values(),prepare,refit}:ctx.gl('glDeleteProgram',None,U)(prog)
    return records


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--dxc',required=True);p.add_argument('--json',type=Path)
    a=p.parse_args()
    with tempfile.TemporaryDirectory() as d:r=run(a.dxc,Path(d))
    if a.json:a.json.write_text(json.dumps(r,indent=2)+'\n')
