"""Opt-in c_break height-cache arm; no ordinary export or wire changes."""
from dataclasses import replace
from pathlib import Path
import tempfile

import film_scene_table
import nw03_compiler as compiler
import nw20_composition as composition
import nw20_whole_film as whole
from nw21_primary_diagnostic import Delta, digest, one, write_header
import nwp_package as nwp


MODES=('break-baseline','break-height-cache')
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


def candidate_hlsl(source):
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
    source=one(source,ANCHOR,calculate+ANCHOR)
    prepare="void FilmPrepare(uint3 group:SV_GroupID,uint lane:SV_GroupIndex){"
    at=source.index(prepare)
    signature="[numthreads(GROUP_X,GROUP_Y,1)]\n"+prepare
    source=one(source,signature,"void prepareHeightCache(uint lane,uint tick);\n"+signature)
    return source[:at]+one(source[at:],"    uint action=actionAt(t);",
         "    uint action=actionAt(t);\n    prepareHeightCache(lane,action);")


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
        for i,entry in ((127,'CSMain'),(128,'FilmPrepare')):
            shader=shaders[i-127]
            base=records[i]
            require(shader.entry_point==base.entry_point==entry,"unexpected shader binding")
            def compile_(source,arm):
                return compiler.compile_generated_shader(replace(shader,hlsl=source),
                    Path(name)/f'{entry}-{arm}.dxil',dxc_executable=str(dxc),optimization='O2',
                    pinned_dxc_version=compiler.load_pinned_dxc_version(ROOT),
                    allow_unpinned_dxc=dev)['blob']
            require(compile_(shader.hlsl,'baseline')==base.blob,f"shader {i} does not match ordinary DXIL")
            candidate=compile_(candidate_hlsl(shader.hlsl),'cache')
            require(candidate!=base.blob,f"shader {i} did not implement the override")
            changes.append(Delta(MODES[1],i,digest(base.blob),candidate))
            print(f'c_break {entry} {i}: {digest(base.blob)} -> {digest(candidate)}',flush=True)
    # Round-trip the candidate under the ordinary Python wire contract.
    # No altered package is shipped: the player applies these exact deltas
    # to its verified ordinary package and runs the normal C++ player gate.
    by_id={x.id:x.blob for x in changes}
    mutant=replace(package,shaders=[replace(s,blob=by_id[s.shader_id]) if s.shader_id in by_id else s
                                    for s in package.shaders])
    nwp.decode_package(nwp.encode_package(mutant),allow_dev=dev)
    write_header(header,digest(raw),MODES,changes)
    return {"package_sha256":digest(raw),"alias_byte_range":[address,address+HEIGHT_BYTES],
            "shader_replacements":{str(x.id):{'original':x.original,'candidate':digest(x.blob)} for x in changes},
            "added_dispatches":0,"added_barriers":0}
