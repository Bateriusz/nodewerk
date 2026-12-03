"""Opt-in c_break height-cache arm; no ordinary export or wire changes."""
from dataclasses import replace
from pathlib import Path
import re
import subprocess
import tempfile

import film_scene_table
import nw03_compiler as compiler
import nw20_composition as composition
import nw20_whole_film as whole
from nw21_primary_diagnostic import Delta, digest, one, write_header
import nwp_package as nwp


MODES=('break-baseline','break-height-cache','break-vertices-fast','break-vertices-precise')
EXTENT=(3840,2160)
FIRST,END=4_608_011,6_418_300
CELLS=64
HEIGHT_BYTES=2*(CELLS+1)**2*4
ROOT=Path(__file__).resolve().parents[1]
TIME_BASIS="""    float time=lerp(HEIGHT_TIME.x,HEIGHT_TIME.y,saturate(float(tick)/FILM_DURATION_TICKS));
    float2 angle=HEIGHT_TURNS*(6.283185307179586*time);
    float sz,cz;sincos(angle.y,sz,cz);
    float4 basis=HEIGHT_UV_SCALE*float4(cz*cos(angle.x),-sz,sz*cos(angle.x),cz);"""
GAIN="        float gain=facing*heightGain(tick);\n"
FOUR="""            float h00=heightAt(cell,basis,gain,time*0.25),h10=heightAt(cell+int2(1,0),basis,gain,time*0.25);
            float h01=heightAt(cell+int2(0,1),basis,gain,time*0.25),h11=heightAt(cell+1,basis,gain,time*0.25);"""
LOOKUP="""            float h00=cacheHeight(cache,cell,side),h10=cacheHeight(cache,cell+int2(1,0),side);
            float h01=cacheHeight(cache,cell+int2(0,1),side),h11=cacheHeight(cache,cell+1,side);"""
ANCHOR="bool traceHeight(ObjectFrame pose,SurfaceSpec s,uint id,uint tick,float3 origin,float3 ray,"


def require(ok,message):
    if not ok:
        raise ValueError(f'c_break cache: {message}')


def candidate_hlsl(source, *, precise=True):
    require("#define HEIGHT_CELLS 64" in source and "float heightAt(" in source,
            "expected the shared 64-cell height grid")
    # Same camera/action clamp and same scalar sampler, basis, signed gain
    # order and FP32 value as the old per-ray heightAt path. Store both signs.
    source=one(source,TIME_BASIS,"    const uint cache=heightCacheBase();")
    source=one(source,GAIN,"")
    source=one(source,FOUR,LOOKUP)
    calculate="""
uint heightCacheBase(){return preparedStride()+12u*FRAME_WIDTH*FRAME_HEIGHT;}
float cacheHeight(uint base,int2 cell,int side){
    uint i=uint(cell.x)+uint(cell.y)*(HEIGHT_CELLS+1u);
    return asfloat(preparedScene.Load(base+8u*i+4u*uint(side)));
}
void prepareHeightCache(uint lane,uint tick){
"""+TIME_BASIS+"""
    const uint stride=HEIGHT_CELLS+1u;
    const uint base=heightCacheBase();
    const float positive=(1.0)*heightGain(tick);
    const float negative=(-1.0)*heightGain(tick);
    [loop] for(uint i=lane;i<stride*stride;i+=GROUP_X*GROUP_Y){
        int2 cell=int2(i%stride,i/stride);
        preparedScene.Store2(base+8u*i,asuint(float2(heightAt(cell,basis,positive,time*0.25),
                                                    heightAt(cell,basis,negative,time*0.25))));
    }
}
"""
    if precise:
        # The original height values feed precise intercept/t in CSMain.
        # Without a new precise sink, DXC is free to fold divisions,
        # reassociate the basis and postpone texel normalization.
        calculate=one(calculate,"""        preparedScene.Store2(base+8u*i,asuint(float2(heightAt(cell,basis,positive,time*0.25),
                                                    heightAt(cell,basis,negative,time*0.25))));""",
          """        precise float2 heights=float2(heightAt(cell,basis,positive,time*0.25),
                                      heightAt(cell,basis,negative,time*0.25));
        preparedScene.Store2(base+8u*i,asuint(heights));""")
    source=one(source,ANCHOR,calculate+ANCHOR)
    prepare="void FilmPrepare(uint3 group:SV_GroupID,uint lane:SV_GroupIndex){"
    at=source.index(prepare)
    signature="[numthreads(GROUP_X,GROUP_Y,1)]\n"+prepare
    source=one(source,signature,"void prepareHeightCache(uint lane,uint tick);\n"+signature)
    return source[:at]+one(source[at:],"    uint action=actionAt(t);",
         "    uint action=actionAt(t);\n    prepareHeightCache(lane,action);")


def witness_hlsl(source):
    source=candidate_hlsl(source)
    entry=source.index('void CSMain(')
    start=source.index('{',entry)
    depth=0
    close=None
    for i,c in enumerate(source[start:],start):
        if c=='{':
            depth+=1
        elif c=='}':
            depth-=1
            if depth==0:
                close=i+1
                break
    require(close is not None,'could not find native primary body')
    # A tiny authoring-only entry: retain the exact original evaluator in
    # a precise direct consumer, compare both signs to prepared cache words.
    return source[:entry]+"""
void CSMain(uint3 p:SV_DispatchThreadID) {
    if(p.y!=0 || p.x>=HEIGHT_CELLS+1)return;
    const uint tick=actionAt(min(presentationTick,(uint)FILM_DURATION_TICKS));
"""+TIME_BASIS+"""
    const uint side=HEIGHT_CELLS+1u;
    const uint base=heightCacheBase();
    for(uint y=0;y<side;y++){
        const int2 c=int2(p.x,y);
        precise float2 expected=float2(heightAt(c,basis, 1.0*heightGain(tick),time*0.25),
                                        heightAt(c,basis,-1.0*heightGain(tick),time*0.25));
        outputImage.Store4((p.x+y*side)*16u,
          uint4(asuint(expected),asuint(float2(cacheHeight(base,c,0),cacheHeight(base,c,1)))));
    }
}
"""+source[close:]


def numeric_trace(disassembly):
    """Compare the actual DXIL expression feeding the first three height trigs."""
    methods={}
    for line in disassembly.splitlines():
        m=re.match(r" +(%[0-9]+) = (.*?)(?:  ;.*)?$",line)
        if m:
            methods[m[1]]=m[2].strip()
    def expansion(name,level=0):
        require(level<32 and name in methods,"unrecognizable height DXIL")
        statement=methods[name]
        if statement.startswith("uitofp i32 "):
            return "ACTION_F32"
        statement=re.sub(r"!dx.precise ![0-9]+","!dx.precise",statement)
        return re.sub(r"%[0-9]+",lambda m:"("+expansion(m[0],level+1)+")",statement)
    sin=next((k for k,v in methods.items() if "@dx.op.unary.f32(i32 13," in v),None)
    require(sin is not None,"missing first height sine")
    at=list(methods).index(sin)
    keys=list(methods)[at:at+9]
    expr=[expansion(k) for k in keys[:3]]
    basis=[expansion(k) for k in keys[3:] if methods[k].startswith('fmul float ')]
    return expr,basis


def verify_numeric_dag(shipping,candidate,fast):
    old,old_basis=numeric_trace(shipping)
    new,new_basis=numeric_trace(candidate)
    old_fast,_=numeric_trace(fast)
    require(old==new and old!=old_fast and all("fdiv " in x for x in new),
            "candidate did not recover the precise action-normalization/rotation DAG")
    require(len(old_basis)==6 and old_basis==new_basis,"ordered height basis differs")
    for name,dis in (("ordinary",shipping),("cache",candidate)):
        actual=dis.count('3.276700e+04')
        require(actual>=4 and len(re.findall(r'fdiv float .*?, 3\.276700e\+04',dis))>=4,
                f"{name} lost per-texel normalization")
    return {"precise_clock_rotation":"match","per_texel_division":"retained","r1_fast_rotation":"different"}


def program():
    doc=compiler.load_graph(ROOT/composition.GRAPH)
    film=composition.read(doc)
    clip=film.clips[8]
    require((clip.label,clip.start,clip.end,clip.local_start)==('c_break',FIRST,END,0),
            "unexpected authored cue or action clock")
    data,scratch,shaders,frame=whole.scene_program(clip,8,24,127,EXTENT)
    # Restrict the prototype to the currently authored animation/map/axes.
    require(clip.sources['production']=='8ccb2f8c54e1857e334150cf964ffd3c6a37f3f5cf6402d5ad27be4876657ac5',
            "heightfield, prepared aliases and action clock must be re-audited after an authoring edit")
    return film,clip,data,scratch,shaders,frame


def check_schedule(package,data,scratch,frame):
    require(tuple(package.frame[474:474+len(frame)])==tuple(frame),"ordinary cue program changed")
    values=lambda i: (package.frame[i].opcode,tuple(o.value for o in package.frame[i].operands))
    before=[('frame.barrier',(4,7)),('frame.dispatch',(1,1,1,128)),('frame.barrier',(4,7)),
            ('frame.dispatch',(7,1,1,129)),('frame.barrier',(4,7)),('frame.dispatch',(480,270,1,127)),
            ('frame.barrier',(4,2)),('frame.barrier',(4,7)),('frame.dispatch',(480,270,1,130)),
            ('frame.barrier',(4,2)),('frame.barrier',(4,7)),('frame.dispatch',(480,270,1,131))]
    require([values(i) for i in range(481,493)]==before,"unsafe prepare/refit/primary/AO barriers")
    params={p.name:p.value for p in package.parameters}
    require(params.get('nw.buffer.init.24')==data and
            params.get('nw05.present.width')==EXTENT[0].to_bytes(4,'little') and
            params.get('nw05.present.height')==EXTENT[1].to_bytes(4,'little'),
            "prototype requires the admitted native UHD cue table")
    stride,groups=film_scene_table.prepared_layout_from_blob(data,False)
    resource=next((r for r in package.resources if r.resource_id==7),None)
    pixels=EXTENT[0]*EXTENT[1]
    require(stride==688 and tuple(groups)==(1,1,1) and resource is not None and
            stride+12*pixels+HEIGHT_BYTES<=stride+16*pixels<=scratch<=resource.size_bytes,
            "height cache must fit fully within the dead-before-AO live interval")
    return stride+12*pixels


def prepare(assets, header, dxc, *, dev=False):
    """Compile and bind the two diagnostic changes to exact ordinary blobs."""
    raw=(assets/'the_cube.nwp').read_bytes()
    package=nwp.decode_package(raw,allow_dev=dev)
    film,_,data,scratch,shaders,frame=program()
    require(package.audio_song==film.score,"production score changed")
    address=check_schedule(package,data,scratch,frame)
    records={s.shader_id:s for s in package.shaders}
    changes=[]
    with tempfile.TemporaryDirectory() as name:
        def compile_(shader,source,arm):
            path=Path(name)/f'{shader.entry_point}-{arm}.dxil'
            blob=compiler.compile_generated_shader(replace(shader,hlsl=source),
                path,dxc_executable=str(dxc),optimization='O2',
                pinned_dxc_version=compiler.load_pinned_dxc_version(ROOT),
                allow_unpinned_dxc=dev)['blob']
            return path,blob
        assemblies={}
        for i,entry in ((127,'CSMain'),(128,'FilmPrepare')):
            shader=shaders[i-127]
            base=records[i]
            require(shader.entry_point==base.entry_point==entry,"unexpected shader binding")
            original_path,original=compile_(shader,shader.hlsl,'baseline')
            require(original==base.blob,f"shader {i} does not match ordinary DXIL")
            precise_path,precise=compile_(shader,candidate_hlsl(shader.hlsl),'precise-cache')
            require(precise!=base.blob,f"shader {i} did not implement the override")
            changes.append(Delta(MODES[1],i,digest(base.blob),precise))
            print(f'c_break {entry} {i}: {digest(base.blob)} -> {digest(precise)}',flush=True)
            if i==127:
                _,witness=compile_(shader,witness_hlsl(shader.hlsl),'height-witness')
                for m in MODES[2:]:
                    changes.append(Delta(m,i,digest(base.blob),witness))
                assemblies['ordinary']=subprocess.check_output([str(dxc),'-dumpbin',str(original_path)],text=True)
            else:
                r1_path,r1=compile_(shader,candidate_hlsl(shader.hlsl,precise=False),'r1-cache')
                if not dev:
                    require(digest(r1)=='a5e3a41f9ca66d77af010844d246cd55e8af9dd329b5abfd46021e71a605e2bd',
                            'fast WARP witness did not reproduce exact measured R1 prepare DXIL')
                changes.append(Delta(MODES[2],i,digest(base.blob),r1))
                changes.append(Delta(MODES[3],i,digest(base.blob),precise))
                for label,path in (('precise',precise_path),('fast',r1_path)):
                    assemblies[label]=subprocess.check_output([str(dxc),'-dumpbin',str(path)],text=True)
        proof=verify_numeric_dag(assemblies['ordinary'],assemblies['precise'],assemblies['fast'])
    # Round-trip the candidate under the ordinary Python wire contract.
    # No altered package is shipped: the player applies these exact deltas
    # to its verified ordinary package and runs the normal C++ player gate.
    by_id={x.id:x.blob for x in changes if x.mode==MODES[1]}
    mutant=replace(package,shaders=[replace(s,blob=by_id[s.shader_id]) if s.shader_id in by_id else s
                                    for s in package.shaders])
    nwp.decode_package(nwp.encode_package(mutant),allow_dev=dev)
    write_header(header,digest(raw),MODES,changes)
    return {"package_sha256":digest(raw),"alias_byte_range":[address,address+HEIGHT_BYTES],
            "shader_replacements":{str(x.id):{'original':x.original,'candidate':digest(x.blob)} for x in changes if x.mode==MODES[1]},
            'numeric_dxil_proof':proof,
            'witness_shader_replacements':{x.mode+':'+str(x.id):digest(x.blob) for x in changes if x.mode in MODES[2:]},
            "added_dispatches":0,"added_barriers":0}
