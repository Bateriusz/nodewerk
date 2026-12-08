"""Count exact partition node visits for 12 native-resolution crop ray groups.

The software driver supplies positive tight-box hints using the actual
compiled shader's prepared rays; it neither runs nor estimates DXR timing.
"""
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
sys.path.insert(0,str(ROOT/"tools"))
import nw23_dxr as dxr
import nw23_ray_sources as rays
from nw17_film_software import LlvmPipe,SSBO,UBO,I,U,Z,P
from nw21_partition import one


SIDE=16
PIXELS=SIDE*SIDE
TICKS={5:2798143,6:3410332,9:6888904,10:7273384}


def change_function(source,signature,body):
    a=source.index(signature)
    b=source.index("{",a)
    depth=1
    e=b+1
    while depth:
        depth+=int(source[e]=="{")-int(source[e]=="}")
        e+=1
    return source[:b+1]+body+source[e-1:]


def simulate_hints(src):
    src=one(src,"#define INLINE_RAY 1\n","")
    src=change_function(src,"uint nw23ObjectMask(","return 0u;")
    src=one(src,"ByteAddressBuffer nw23Parents : register(t2);",
          "StructuredBuffer<uint> nw23Parents : register(t6);\n"
          "StructuredBuffer<float4> nw23TestBoxes : register(t7);")
    src=one(src,"nw23Parents.Load(4u*node)","nw23Parents[node]")
    start=src.index("    RayQuery<",src.index("void nw23CutBins("))
    end=src.index("        if(primitive>=OBJECT_COUNT",start)
    return src[:start]+'''    [loop] for(uint j=0u;j<PARTITION_COUNT;++j){
        if(!boundHit(o,d,max(0,a-pad),b+pad,
                     nw23TestBoxes[2u*j].xyz,nw23TestBoxes[2u*j+1u].xyz))continue;
        uint primitive=OBJECT_COUNT+j;
'''+src[end:]


def cropped(s):
    s=one(s,"Buffer<uint> sceneWords : register(t0);","StructuredBuffer<uint> sceneWords : register(t0);")
    s=s.replace("uint count;sceneWords.GetDimensions(count);","uint count,stride;sceneWords.GetDimensions(count,stride);")
    s=one(s,"uint presentationTick; }","uint presentationTick;uint probeX,probeY; }")
    p=s.index("struct Hit {")
    e=s.index("};",p)
    s=s[:e]+"uint nw23Walk;uint nw23SeedChecks;"+s[e:]
    s=one(s,"            if(uint(node)>=PARTITION_COUNT)return false;",
          "            if(uint(node)>=PARTITION_COUNT)return false;\n            ++hit.nw23Walk;")
    if "bool nw23AnyCut(" in s:
        line="            ++hit.nw23Walk;"
        s=one(s,line,"")
        s=one(s,"if(qualified && !nw23AnyCut(uint(node),cutBins))continue;",
              "if(qualified){++hit.nw23SeedChecks;if(!nw23AnyCut(uint(node),cutBins))continue;}\n            ++hit.nw23Walk;")
    p=s.index("void CSMain(")
    t=s[p:]
    t=one(t,"    if(!inFull(pixel.xy))return;",f"    uint dst=pixel.x+{SIDE}u*pixel.y;"
          "pixel.xy+=uint2(probeX,probeY);\n    if(!inFull(pixel.xy))return;")
    t=one(t,"outputImage.Store4(screenIndex(pixel.xy)*16,","outputImage.Store4(dst*16u,")
    t=one(t,"preparedScene.Store3(normalAddress(pixel.xy),","preparedScene.Store3(preparedStride()+12u*dst,")
    t=one(t,"    preparedScene.Store3(preparedStride()+12u*dst,asuint(normal));",
          f"    outputImage.Store2({PIXELS*16}u+8u*dst,uint2(hit.nw23Walk,hit.nw23SeedChecks));\n"
          "    preparedScene.Store3(preparedStride()+12u*dst,asuint(normal));")
    return s[:p]+t


def run(dxc,assets,temp):
    ctx=LlvmPipe()
    document,film=dxr.graph(ROOT/"productions/nw20/the_cube.nwgraph")
    raw=(assets/"the_cube.nwp").read_bytes()
    model=dxr.nwp.decode_package(raw,allow_dev=True)
    sources,cases=dxr.ordinary_sources(document,film,model,(3840,2160))
    def build(src,entry,label):
        h=temp/(label+".hlsl");spv=h.with_suffix(".spv");h.write_text(src)
        subprocess.run([dxc,"-T","cs_6_0","-E",entry,"-HV","2021","-Ges","-WX","-O2","-spirv",
                        "-fvk-use-gl-layout","-fvk-t-shift","1","0","-fvk-u-shift","2","0",
                        "-Fo",str(spv),str(h)],check=True)
        return ctx.shader(spv,entry)
    def read(buffer,offset,size):
        out=C.create_string_buffer(size)
        ctx.gl("glBindBuffer",None,U,U)(SSBO,buffer.value)
        ctx.gl("glGetBufferSubData",None,U,Z,Z,P)(SSBO,offset,size,out)
        return out.raw
    for i,tick in TICKS.items():
        case=cases[i]
        baseline=sources[case["ray_slots"][0]-1].hlsl
        boxes,parents=rays.fine_cut_boxes(case["partition"])
        shader=simulate_hints(rays.specialize_fine_trace(baseline,case["partition"],parents))
        dispatch={d["entry"]:tuple(d["groups"]) for d in case["schedule"]}
        packed=next(p.value for p in model.parameters if p.name==f"nw.buffer.init.{16+i}")
        prepared,_=dxr.whole.film_scene_table.prepared_layout_from_blob(packed,False)
        programs=[build(cropped(baseline),e,e) for e in ("FilmPrepare","FilmRefit","CSMain")]
        programs.append(build(cropped(shader),"CSMain","CSMain-seeded"))
        ids=[ctx.buffer(UBO,0,bytes(16)),ctx.buffer(SSBO,1,packed),ctx.buffer(SSBO,2,bytes(PIXELS*24)),
             ctx.buffer(SSBO,3,bytes(prepared+PIXELS*12)),
             ctx.buffer(SSBO,7,b"".join(struct.pack("<I",p) for p in parents)),
             ctx.buffer(SSBO,8,b"".join(struct.pack("<8f",*v[:3],0.,*v[3:],0.) for v in boxes))]
        for x,y in ((504,212),(1792,1008),(2520,1560)):
            values=struct.pack("<4I",tick-case["begin"],x,y,0)
            ctx.gl("glBindBuffer",None,U,U)(UBO,ids[0].value)
            ctx.gl("glBufferSubData",None,U,Z,Z,P)(UBO,0,16,C.create_string_buffer(values))
            ctx.dispatch(programs[0],dispatch["FilmPrepare"])
            ctx.dispatch(programs[1],dispatch["FilmRefit"])
            run=[]
            for p in programs[2:]:
                ctx.dispatch(p,(SIDE//8,SIDE//8,1))
                rgba=read(ids[2],0,PIXELS*16)
                normal=read(ids[3],prepared,PIXELS*12)
                counts=list(struct.iter_unpack("<2I",read(ids[2],PIXELS*16,PIXELS*8)))
                run.append((rgba,normal,counts))
            assert run[0][:2]==run[1][:2],(i,tick,x,y)
            a,b=(r[2] for r in run)
            print(json.dumps(dict(cue=case["name"],tick=tick,xy=(x,y),samples=PIXELS,
                rgba=sha256(run[0][0]).hexdigest(),baseline=sum(n for n,_ in a),retained_plane_visits=sum(n for n,_ in b),
                bin_checks=sum(t for _,t in b),
                strictly_less=sum(y[0]<x[0] for x,y in zip(a,b,strict=True)),
                more=sum(y[0]>x[0] for x,y in zip(a,b,strict=True)),exact=True)),flush=True)
        held=(U*len(ids))(*(b.value for b in ids));ctx.gl("glDeleteBuffers",None,I,P)(len(ids),held)
        for p in programs:ctx.gl("glDeleteProgram",None,U)(p)


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--dxc",required=True);cli.add_argument("--assets",required=True,type=Path)
    args=cli.parse_args()
    with tempfile.TemporaryDirectory() as temp:
        run(args.dxc,args.assets,Path(temp))
