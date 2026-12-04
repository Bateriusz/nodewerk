"""NW-21 c_pre_c/c_pre_f height cache and its exact original-program proof."""
from dataclasses import dataclass, replace
from pathlib import Path
import re
import subprocess
import tempfile

import film_scene_table
import nw03_compiler as compiler
import nw20_composition as composition
import nw20_whole_film as whole
import nw21_break_cache as known
from nw21_primary_diagnostic import Delta, digest, one, write_header
import nwp_package as nwp


ROOT=Path(__file__).resolve().parents[1]
BASE_SHA="31fbbcd6358c46eae18104d9e17651e8900bc5d2dd2e712402529c16f12c639c"
BASE_HEAD="26e3b1e082f6eaaeb0359a5c729214c751dcfd74"
MODES=("pre-height-baseline","pre-c-cache","pre-f-cache","pre-c-vertices","pre-f-vertices")
FOUR="""            float h00=heightAt(cell,basis,gain),h10=heightAt(cell+int2(1,0),basis,gain);
            float h01=heightAt(cell+int2(0,1),basis,gain),h11=heightAt(cell+1,basis,gain);"""


@dataclass(frozen=True)
class Cue:
    key:str
    ordinal:int
    begin:int
    end:int
    slow:int
    mid:int
    program_begin:int
    primary:int
    stride:int
    refit_x:int
    gain:str
    source_sha:str
    primary_sha:str
    prepare_sha:str

    @property
    def sequence(self):
        return self.begin-1,self.begin,self.slow,self.mid,self.end-1,self.end,self.slow


CUES=(
    Cue("pre-c",4,1974862,2633149,2400906,2304005,216,57,688,7,"facing*HEIGHT_GAIN*time*time",
        "f8bc5637324540e6b42e53adcc3ef9691ea36f2cd41318814a0c2a7149925a5f",
        "61141a6342dd896e8a1ca65735af67c6036315bff769940859a3c7651f222e98",
        "d3e5c57827d126912536b60c9c90d476f54582bece665774307cb6f67c761f4b"),
    Cue("pre-f",7,3949723,4608011,4090983,4278867,420,113,528,5,"facing*HEIGHT_GAIN*(1.0-time*time)",
        "783ce199dc0a8350da2c98c82eab4ec278e905505d4255387baa7f03946f122d",
        "84115950b14ea580b8a603f24c253c90f0f5a5816cf308462852aa52f2cc1d3b",
        "319d2d330eda53c43344f49a4db3302c85618d149864d7c52c36e78880226b9a"),
)
SOURCE_PEERS={
    "pre-c":("20d20ecc84f591c9ad546b99e31487a2bb61bd0c25081d8f57a350d870dda264",
             "3286eae3c34c94f51cbe6fafab3aaa5bf206e9a6cd0657104eb5271941094bdd"),
    "pre-f":("bc92f467e1856f8768405fac173d94384436e37a8508c6959e90e6e813fec215",
             "bcc2ffbe55c8dc122e1cb057bdc0fe9db491a40b7338a63aa4ce3745fcb76acf"),
}


def require(value,message):
    if not value:
        raise ValueError(f"pre-height probe: {message}")


def signed(cue,sign):
    return cue.gain.replace("facing",f"({sign}.0)")


def cache_basis(cue):
    if cue.key=="pre-f":
        # The falling-square program produced identical stand-alone height
        # words but still diverged in the native-coordinate ray. Make only
        # the basis itself an explicit precision sink. Pinning the entire
        # clock/gain DAG instead changes the nearly flat last frame.
        return one(known.TIME_BASIS,"    float4 basis=","    precise float4 basis=")
    return known.TIME_BASIS


def candidate(source,cue):
    require("#define HEIGHT_CELLS 64" in source and
            "float heightAt(int2 cell,float4 basis,float gain)" in source,
            "unexpected grid, sampler or deformation family")
    src=one(source,known.TIME_BASIS,"    const uint cache=heightCacheBase();")
    src=one(src,f"        float gain={cue.gain};\n","")
    src=one(src,FOUR,known.LOOKUP)
    # Positive and negative heights must use this cue's existing FP32
    # association. Do not move gain computation through the facing factor.
    fragment="""
uint heightCacheBase(){return preparedStride()+12u*FRAME_WIDTH*FRAME_HEIGHT;}
float cacheHeight(uint base,int2 cell,int side){
    uint i=uint(cell.x)+uint(cell.y)*(HEIGHT_CELLS+1u);
    return asfloat(preparedScene.Load(base+8u*i+4u*uint(side)));
}
void prepareHeightCache(uint lane,uint tick){
"""+cache_basis(cue)+f"""
    const uint stride=HEIGHT_CELLS+1u;
    const uint base=heightCacheBase();
    const float positive={signed(cue,1)};
    const float negative={signed(cue,-1)};
    [loop] for(uint i=lane;i<stride*stride;i+=GROUP_X*GROUP_Y){{
        int2 cell=int2(i%stride,i/stride);
        precise float2 heights=float2(heightAt(cell,basis,positive),heightAt(cell,basis,negative));
        preparedScene.Store2(base+8u*i,asuint(heights));
    }}
}}
"""
    src=one(src,known.ANCHOR,fragment+known.ANCHOR)
    anchor="void FilmPrepare(uint3 group:SV_GroupID,uint lane:SV_GroupIndex){"
    entry=src.index(anchor)
    src=src[:entry]+one(src[entry:],"    uint action=actionAt(t);",
                         "    uint action=actionAt(t);\n    prepareHeightCache(lane,action);")
    signature="[numthreads(GROUP_X,GROUP_Y,1)]\n"+anchor
    return one(src,signature,"void prepareHeightCache(uint lane,uint tick);\n"+signature)


def witness(source,cue):
    src=candidate(source,cue)
    entry=src.index('void CSMain(')
    start=src.index('{',entry)
    depth=0
    for i,c in enumerate(src[start:],start):
        if c=='{':
            depth+=1
        elif c=='}':
            depth-=1
            if depth==0:
                break
    require(depth==0,"could not isolate CSMain body")
    return src[:entry]+"""
void CSMain(uint3 p:SV_DispatchThreadID){
    if(p.y!=0 || p.x>=HEIGHT_CELLS+1)return;
    const uint tick=actionAt(min(presentationTick,(uint)FILM_DURATION_TICKS));
"""+cache_basis(cue)+f"""
    const uint stride=HEIGHT_CELLS+1u;
    const uint base=heightCacheBase();
    for(uint y=0;y<stride;y++){{
        const int2 cell=int2(p.x,y);
        precise float2 want=float2(heightAt(cell,basis,{signed(cue,1)}),
                                   heightAt(cell,basis,{signed(cue,-1)}));
        outputImage.Store4((p.x+y*stride)*16u,
            uint4(asuint(want),asuint(float2(cacheHeight(base,cell,0),cacheHeight(base,cell,1)))));
    }}
}}
"""+src[i+1:]


def admitted_cue(clip,ordinal,resource,primary):
    for cue in CUES:
        geom,scene=SOURCE_PEERS[cue.key]
        if ((ordinal,resource,primary)==(cue.ordinal,cue.ordinal+16,cue.primary) and
            (clip.label,clip.start,clip.end,clip.local_start)==
            ("c_"+cue.key.replace("-","_"),cue.begin,cue.end,0) and
            clip.sources=={"geometry":geom,"production":cue.source_sha,"scene":scene}):
            return cue
    return None


def program(film,cue):
    clip=film.clips[cue.ordinal]
    require(admitted_cue(clip,cue.ordinal,cue.ordinal+16,cue.primary)==cue,
            "authored cue, action clock or scene does not match approved scope")
    return whole.scene_program(clip,cue.ordinal,cue.ordinal+16,cue.primary,known.EXTENT,
                               pre_height_cache=False)


def check_local_schedule(cue,data,scratch,frame):
    def values(i):
        return frame[i].opcode,tuple(x.value for x in frame[i].operands)
    sid=cue.primary
    expected=[('frame.barrier',(4,7)),('frame.dispatch',(1,1,1,sid+1)),('frame.barrier',(4,7)),
      ('frame.dispatch',(cue.refit_x,1,1,sid+2)),('frame.barrier',(4,7)),
      ('frame.dispatch',(480,270,1,sid)),('frame.barrier',(4,2)),('frame.barrier',(4,7)),
      ('frame.dispatch',(480,270,1,sid+3)),('frame.barrier',(4,2)),('frame.barrier',(4,7)),
      ('frame.dispatch',(480,270,1,sid+4))]
    require(len(frame)>=19 and [values(i) for i in range(7,19)]==expected,
            "unsafe preparation/refit/primary/AO order")
    stride,groups=film_scene_table.prepared_layout_from_blob(data,False)
    pixels=known.EXTENT[0]*known.EXTENT[1]
    start=stride+12*pixels
    require(stride==cue.stride and tuple(groups)==(1,1,1) and
            start+known.HEIGHT_BYTES<=stride+16*pixels<=scratch,
            "cache must fit wholly in the current cue's future full-overwrite AO plane")
    return [start,start+known.HEIGHT_BYTES]


def check_schedule(package,cue,data,scratch,frame):
    at=cue.program_begin
    require(tuple(package.frame[at:at+len(frame)])==tuple(frame),"ordinary cue program changed")
    params={p.name:p.value for p in package.parameters}
    require(params.get(f"nw.buffer.init.{cue.ordinal+16}")==data and
            params.get('nw05.present.width')==known.EXTENT[0].to_bytes(4,'little') and
            params.get('nw05.present.height')==known.EXTENT[1].to_bytes(4,'little'),
            "requires the admitted native UHD scene table")
    resource=next((r for r in package.resources if r.resource_id==7),None)
    require(resource is not None and scratch<=resource.size_bytes,
            "cache scratch exceeds the real UHD resource")
    return check_local_schedule(cue,data,scratch,frame)


def compile_arm(dxc,package,cue,shaders,directory,dev):
    def blob(shader,source,label):
        path=directory/f'{cue.key}-{shader.entry_point}-{label}.dxil'
        out=compiler.compile_generated_shader(replace(shader,hlsl=source),
            path,dxc_executable=str(dxc),optimization='O2',pinned_dxc_version=compiler.load_pinned_dxc_version(ROOT),
            allow_unpinned_dxc=dev)['blob']
        return path,out
    slots=(cue.primary,cue.primary+1)
    records={s.shader_id:s for s in package.shaders}
    changes=[]; assemblies={}
    for i,slot in enumerate(slots):
        shader=shaders[i];base=records[slot]
        require(shader.entry_point==base.entry_point,"shader entry mismatch")
        ordinary,old=blob(shader,shader.hlsl,"ordinary")
        require(old==base.blob and (dev or digest(old)==(cue.primary_sha,cue.prepare_sha)[i]),
                "generated shader did not match the exact measured ordinary package")
        updated,new=blob(shader,candidate(shader.hlsl,cue),"cache")
        require(old!=new,"cache did not change DXIL")
        changes.append(Delta(cue.key+"-cache",slot,digest(old),new))
        if i==0:
            _,test=blob(shader,witness(shader.hlsl,cue),"witness")
            require(test!=new and test!=old,"witness must have a distinct diagnostic primary")
            changes.append(Delta(cue.key+"-vertices",slot,digest(old),test))
            assemblies["direct"]=subprocess.check_output([str(dxc),'-dumpbin',str(ordinary)],text=True)
        else:
            changes.append(Delta(cue.key+"-vertices",slot,digest(old),new))
            assemblies["cache"]=subprocess.check_output([str(dxc),'-dumpbin',str(updated)],text=True)
    direct,basis=known.numeric_trace(assemblies["direct"])
    calculated,calc_basis=known.numeric_trace(assemblies["cache"])
    require(direct==calculated and basis==calc_basis and len(basis)==6 and
            all("fdiv " in row for row in direct),"pinned action tick/angle/basis did not retain FP32 evaluation")
    for asm in assemblies.values():
        require(asm.count('3.276700e+04')>=4 and len(re.findall(r'fdiv float .*?, 3\.276700e\+04',asm))>=4,
                "pinned DXIL lost per-texel normalization")
    return changes


def prepare(assets,header,dxc,*,dev=False):
    raw=(assets/'the_cube.nwp').read_bytes()
    require(dev or digest(raw)==BASE_SHA,"ordinary NWP must match the exact physically played base")
    package=nwp.decode_package(raw,allow_dev=dev)
    film=composition.read(compiler.load_graph(ROOT/composition.GRAPH))
    require(package.audio_song==film.score,"ordinary score changed")
    info={}; changes=[]
    with tempfile.TemporaryDirectory() as tmp:
        for cue in CUES:
            data,scratch,shaders,frame=program(film,cue)
            addr=check_schedule(package,cue,data,scratch,frame)
            result=compile_arm(dxc,package,cue,shaders,Path(tmp),dev)
            changes+=result
            # Include the shared compositor after the cue-specific passes.
            end=next(i for i in range(cue.program_begin+1,len(package.frame))
                     if package.frame[i].opcode=="frame.select_cue")
            dispatches=[{"instruction":i,"shader":package.frame[i].operands[-1].value}
                        for i in range(cue.program_begin,end) if package.frame[i].opcode=="frame.dispatch"]
            info[cue.key]={"slow":cue.slow,"other":cue.mid,"sequence":cue.sequence,
              "prepared_prefix_bytes":cue.stride,"alias_bytes":addr,"dispatches":dispatches,
              "primary":{"instruction":cue.program_begin+12,"shader":cue.primary},
              "prepare":{"instruction":cue.program_begin+8,"shader":cue.primary+1},
              "refit":{"instruction":cue.program_begin+10,"shader":cue.primary+2},
              "variants":{d.mode+':'+str(d.id):{"ordinary":d.original,"replacement":digest(d.blob)} for d in result}}
    for cue in CUES:
        replaced={x.id:x.blob for x in changes if x.mode==cue.key+"-cache"}
        mutant=replace(package,shaders=[replace(s,blob=replaced[s.shader_id]) if s.shader_id in replaced else s
                                        for s in package.shaders])
        nwp.decode_package(nwp.encode_package(mutant),allow_dev=dev)
    write_header(header,digest(raw),MODES,changes)
    return {"ordinary_head":BASE_HEAD,"ordinary_package_sha256":digest(raw),"cues":info,
            "added_dispatches":0,"added_barriers":0}
