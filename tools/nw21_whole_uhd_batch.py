"""Prepare and seal one opt-in 3840 Cube diagnostic build, not production."""
from __future__ import annotations

import argparse
from dataclasses import replace
from hashlib import sha256
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

import nwp_package as nwp
import nw03_compiler as compiler
import nw20_composition as composition
import nw20_whole_film as whole
import nw21_break_cache as height
from nw21_partition import one, stack_tail_source
from nw21_primary_diagnostic import Delta, write_header

ROOT=Path(__file__).resolve().parents[1]
BASE="788da6324579b1a2b2302035d207c83425f4bb6e06fa99bab7d0352464d15417"
SCORE="edd6009fd53fa826f48143808e52626f2d1480f871bd7c46fb34a46a55b4c53d"
EXTENT=(3840,2160)
END=10_368_023
GROUPS=("partition_dof_tail","break_dof_cache","ao_filter_halo")
SCHEMA="nw21.uhd.batch.v1"
DOF={5:85,6:106,9:153}
AO={1:19,2:33,3:47,4:61,5:84,6:96,7:117,8:131,9:152,10:173,11:187,13:204}
# Keep exact previous D15 points and nearby actual ordinary slow/fast end
# ticks separately. An app-return interval is not a GPU time.
PROBES=(
    ((328741,3),), ((824584,3),), ((1120271,3),), ((1529709,3),),
    ((2304005,3),(2400906,3)),
    ((2808896,7),(2885222,3),(2985540,7)),
    ((3410332,7),(3570181,7),(3930184,3)),
    ((4090983,7),(4278664,3)),
    ((4917546,7),(5563132,7),(6402184,3)),
    ((6453542,3),(6466984,7),(6481384,3),(6888904,3),(6906181,7),(6922020,3)),
    ((7273384,7),(7432265,3),(7547941,7)),
    ((7819624,7),(7988581,7),(8226182,3)),
    ((8699945,3),), ((9429541,3),), ((10121165,3),),
)
HEIGHT_BASE="uint heightCacheBase(){return preparedStride()+12u*FRAME_WIDTH*FRAME_HEIGHT;}"
BREAK_ALIAS="preparedStride()+16u*FRAME_WIDTH*FRAME_HEIGHT+8u*((FRAME_WIDTH+1u)/2u)*((FRAME_HEIGHT+1u)/2u)"


def require(ok,why):
    if not ok:
        raise ValueError("whole UHD batch: "+why)


def digest(data):
    return sha256(data).hexdigest()


def fields(op):
    return tuple(v.value for v in op.operands)


def parity_sequence(begin,end,points):
    ticks=[t for t,_ in points]
    return [*([begin-1] if begin else []),begin,*ticks,end-1,*([end] if end<END else []),ticks[0]]


def shader_halo(source):
    """Exact integer grid at 3840 only; preserve ordered FP32 operations."""
    head="void FilmSurfaceAOFilter(uint3 pixel:SV_DispatchThreadID){"
    require("#define SCREEN_REFERENCE_SCALE 2.0\n" in source and "#define SURFACE_AO_DISABLED" not in source
            and "#define GROUP_X 8\n" in source and "#define GROUP_Y 8\n" in source,"unsupported AO grid")
    a=source.index("[numthreads(GROUP_X,GROUP_Y,1)]\n"+head)
    b=source.index("void FilmSurfaceMask(",a)
    dst="groupshared uint4 ssaoHalo[400];\n"+one(source[a:b],head,
        "void FilmSurfaceAOFilter(uint3 pixel:SV_DispatchThreadID,uint3 group:SV_GroupID,uint lane:SV_GroupIndex){")
    dst=one(dst,"    uint2 p=pixel.xy;if(!inFull(p))return;", """    [loop] for(uint j=lane;j<400u;j+=64u){
        int2 halo=int2(j%20u,j/20u)-6;
        uint2 q=uint2(clamp(int2(group.xy*8u)+halo,int2(0,0),int2(FRAME_WIDTH-1,FRAME_HEIGHT-1)));
        ssaoHalo[j]=uint4(preparedScene.Load3(normalAddress(q)),preparedScene.Load(aoAddress(q)));
    }
    GroupMemoryBarrierWithGroupSync();
    uint2 p=pixel.xy;if(!inFull(p))return;
    int center=int(lane%8u)+6+20*(int(lane/8u)+6);""")
    for old,new in (
        ("float3 n=normalRead(p);","float3 n=asfloat(ssaoHalo[center].xyz);"),
        ("        uint2 q=uint2(clamp(int2(p)+int2(round(float2(dx,dy)*SCREEN_REFERENCE_SCALE)),int2(0,0),int2(FRAME_WIDTH-1,FRAME_HEIGHT-1)));",
         "        uint4 tap=ssaoHalo[center+2*dx+40*dy];"),
        ("dot(n,normalRead(q))","dot(n,asfloat(tap.xyz))"),
        ("total+=k*aoRead(q);","total+=k*asfloat(tap.w);"),
        ("weight>0?total/weight:aoRead(p)","weight>0?total/weight:asfloat(ssaoHalo[center].w)"),
    ):
        dst=one(dst,old,new)
    return source[:a]+dst+source[b:]


def break_sources(prepare,depth):
    require(height.candidate_hlsl(depth)==prepare,"unmatched signed height evaluators")
    two=one(prepare,HEIGHT_BASE,HEIGHT_BASE+"\nuint nw21DofHeightBase(){return "+BREAK_ALIAS+";}")
    two=one(two,"    const uint base=heightCacheBase();",
            "    const uint base=heightCacheBase();\n    const uint depthBase=nw21DofHeightBase();")
    two=one(two,"        preparedScene.Store2(base+8u*i,asuint(heights));",
            "        preparedScene.Store2(base+8u*i,asuint(heights));\n        preparedScene.Store2(depthBase+8u*i,asuint(heights));")
    return two,one(height.candidate_hlsl(depth),HEIGHT_BASE,
                   "uint heightCacheBase(){return "+BREAK_ALIAS+";}")


def break_footprint(package,clip,data,scratch,dispatches):
    require(height.canonical_cue(clip),"foreign c_break cue")
    stride,groups=whole.film_scene_table.prepared_layout_from_blob(data,False)
    p=EXTENT[0]*EXTENT[1]
    h,q=p//4,p//16
    old=stride+12*p
    tail=stride+16*p+8*h
    depth=tail+32*h+32*q
    resource=next(r for r in package.resources if r.resource_id==7)
    require(groups==(1,1,1) and stride==688 and all(x%8==0 for x in (old,tail,height.HEIGHT_BYTES))
            and old+height.HEIGHT_BYTES<=stride+16*p<tail
            and tail+height.HEIGHT_BYTES<=tail+16*h<=depth
            and depth+8*q==scratch<=resource.size_bytes,
            "unsafe c_break scratch lifetime")
    order=("FilmPrepare","FilmRefit","CSMain","FilmSurfaceAO","FilmSurfaceAOFilter",
           "FilmSurfaceMask","FilmSurfaceBlurFirst","FilmSurfaceBlurX1","FilmSurfaceBlurY1",
           "FilmSurfaceBlurX2","FilmSurfaceBlurY2","FilmSurfaceBlurX3","FilmSurfaceBlurY3",
           "FilmSurfaceComposite","FilmSurfaceDofDepth","FilmSurfaceDofSeed")
    require(tuple(d["entry"] for d in dispatches[:16])==order
            and dispatches[0]["shader"]==128 and dispatches[0]["groups"]==[1,1,1]
            and dispatches[14]["shader"]==141 and dispatches[14]["groups"]==[120,68,1],
            "c_break producer/consumer schedule changed")
    for d in dispatches[:16]:
        j=d["instruction"]
        require(package.frame[j-1].opcode=="frame.barrier" and fields(package.frame[j-1])==(4,7),
                "c_break PREPARED UAV barrier missing")
        if d["entry"].startswith("FilmSurface"):
            require(package.frame[j-2].opcode=="frame.barrier" and fields(package.frame[j-2])==(4,2),
                    "c_break OUTPUT UAV barrier missing")
    return {"old":[old,old+height.HEIGHT_BYTES],"duplicate":[tail,tail+height.HEIGHT_BYTES],
            "quarter_depth":[depth,depth+8*q]}


def inventory(package,film):
    require(len(film.clips)==len(PROBES)==15 and film.end==film.score_end==END
            and len(film.titles)==9 and package.audio_song==film.score and digest(film.score)==SCORE,
            "noncanonical whole player")
    params={p.name:p.value for p in package.parameters}
    require(tuple(int.from_bytes(params[f"nw05.present.{dim}"],"little") for dim in ("width","height"))==EXTENT,
            "not an exact 3840 package")
    blocks=[i for i,op in enumerate(package.frame) if op.opcode=="frame.select_cue"]
    require(len(blocks)==15,"expected 15 actual cue markers")
    records={s.shader_id:s for s in package.shaders}
    cases,proposed=[],{}
    for index,clip in enumerate(film.clips):
        begin,end=(blocks+[len(package.frame)])[index:index+2]
        require(fields(package.frame[begin])==(clip.start,clip.end,clip.local_start) and clip.local_start==0,
                "unexpected cue clock")
        dispatches=[dict(instruction=i,shader=fields(op)[-1],entry=records[fields(op)[-1]].entry_point,groups=list(fields(op)[:3]))
                    for i,op in enumerate(package.frame[begin:end],begin) if op.opcode=="frame.dispatch"]
        present,=[i for i,op in enumerate(package.frame[begin:end],begin) if op.opcode=="frame.present"]
        first,=[d["shader"] for d in dispatches if d["entry"]=="CSMain"]
        require(dispatches[-1]["entry"]=="FilmCompose","unexpected native output schedule")
        data,scratch,sources,frame=whole.scene_program(clip,index,16+index,first,EXTENT,partition_stack=True)
        require(tuple(frame)==tuple(package.frame[begin:begin+len(frame)])
                and params[f"nw.buffer.init.{16+index}"]==data,"packed scene or ordinary program changed")
        points=PROBES[index]
        require(all(clip.start<=tick<clip.end and count in (3,7) for tick,count in points),
                "profiling point outside its cue")
        cases.append(dict(index=index,name=clip.label,begin=clip.start,end=clip.end,
            points=[dict(tick=t,repeats=r+2) for t,r in points],
            parity=parity_sequence(clip.start,clip.end,points),schedule=dispatches,present=present))
        source={first+i:s for i,s in enumerate(sources)}
        if index in DOF:
            slot=DOF[index]
            a=source[slot]
            require(data[4]==3 and a.entry_point==records[slot].entry_point=="FilmSurfaceDofDepth",
                    "unexpected partition depth")
            proposed[slot]=(0,index,a,stack_tail_source(a.hlsl))
        if index==8:
            cases[-1]["alias"]=break_footprint(package,clip,data,scratch,dispatches)
            a,b=source[128],source[141]
            p,d=break_sources(a.hlsl,b.hlsl)
            proposed[128]=(1,index,a,p)
            proposed[141]=(1,index,b,d)
        if index in AO:
            slot=AO[index]
            a=source[slot]
            require(a.entry_point==records[slot].entry_point=="FilmSurfaceAOFilter","unexpected AO binding")
            proposed[slot]=(2,index,a,shader_halo(a.hlsl))
    require(set(proposed)==set(DOF.values())|set(AO.values())|{128,141},"unintended slots")
    return records,cases,proposed


def mode_table(proposed,records,outputs):
    modes,deltas=[],[]
    for mask in range(8):
        mode=f"whole-{mask}"
        chosen=[(s,i) for s,(group,i,_,_) in sorted(proposed.items()) if mask&(1<<group)]
        deltas.extend(Delta(mode,s,digest(records[s].blob),outputs[s]) for s,_ in chosen)
        modes.append(dict(mode=mode,mask=mask,cues=sum(1<<i for i in {i for _,i in chosen}),
            slots=[dict(id=s,original=digest(records[s].blob),replacement=digest(outputs[s])) for s,_ in chosen]))
    return modes,deltas


def prepare(assets,output,dxc,dev=False):
    raw=(assets/"the_cube.nwp").read_bytes()
    name=digest(raw)
    require(dev or name==BASE,"not the accepted release NWP")
    package=nwp.decode_package(raw,allow_dev=dev)
    film=composition.read(compiler.load_graph(ROOT/composition.GRAPH))
    records,cases,changes=inventory(package,film)
    pin=compiler.load_pinned_dxc_version(ROOT)
    outputs,compiled={},{}
    with tempfile.TemporaryDirectory(prefix="nw21-whole-") as tmp:
        for slot,(_,_,shader,variant) in sorted(changes.items()):
            pair=[]
            for src in (shader.hlsl,variant):
                key=(digest(src.encode()),shader.entry_point)
                if key not in compiled:
                    compiled[key]=compiler.compile_generated_shader(replace(shader,hlsl=src),
                        Path(tmp)/f"{len(compiled)}.dxil",dxc_executable=str(dxc),
                        optimization="O2",pinned_dxc_version=pin,allow_unpinned_dxc=dev)["blob"]
                pair.append(compiled[key])
            require(pair[0]==records[slot].blob and pair[1]!=pair[0],f"shader {slot} baseline/variant identity")
            outputs[slot]=pair[1]
    modes,deltas=mode_table(changes,records,outputs)
    for mode in modes[1:]:
        patch={s["id"]:outputs[s["id"]] for s in mode["slots"]}
        result=replace(package,shaders=[replace(x,blob=patch[x.shader_id]) if x.shader_id in patch else x
                                       for x in package.shaders])
        nwp.decode_package(nwp.encode_package(result),allow_dev=dev)
    output.mkdir(parents=True,exist_ok=False)
    for name_ in ("the_cube.nwp","cube_assets.h"):
        shutil.copyfile(assets/name_,output/name_)
    path=(output/"the_cube.nwp").resolve().as_posix()
    require(not any(c in path for c in '"\n\r'),"invalid resource path")
    (output/"cube_assets.rc").write_text(f'#pragma code_page(65001)\n100 RCDATA "{path}"\n',
                                        encoding="utf-8",newline="\n")
    header=output/"nw21_probe_variants.h"
    write_header(header,name,[m["mode"] for m in modes],deltas)
    with header.open("a",encoding="ascii",newline="\n") as out:
        out.write("#define NW21_WHOLE_UHD_BATCH 1\nnamespace nw21whole {\n")
        out.write("struct Point {std::uint32_t tick,repeats;};\n")
        out.write("struct Case {std::uint32_t begin,end,count;std::array<Point,6> points;};\n")
        out.write("inline constexpr std::array<Case,15> cases{{\n")
        for c in cases:
            points=",".join("{"+f"{p['tick']}u,{p['repeats']}u"+"}" for p in c["points"])
            out.write("{"+f"{c['begin']}u,{c['end']}u,{len(c['points'])}u,"+"{{"+points+"}}},\n")
        out.write("}};\ninline constexpr std::array<std::uint32_t,8> affected{"+
                  ",".join(str(x["cues"])+"u" for x in modes)+"};\n}\n")
    receipt=dict(schema=SCHEMA,release=not dev,package=name,score=SCORE,extent=list(EXTENT),
                 total_cues=15,groups=list(GROUPS),modes=modes,cases=cases)
    (output/"whole-uhd-manifest.json").write_text(json.dumps(receipt,sort_keys=True,indent=2)+"\n",
                                                 encoding="utf-8",newline="\n")
    return receipt


def seal(assets,exe,bundle,revision):
    require(len(revision)==40 and all(c in "0123456789abcdef" for c in revision),"invalid checkout revision")
    sys.path.insert(0,str(ROOT/"tools/ci"))
    from cube_delivery import embedded_package

    data=json.loads((assets/"whole-uhd-manifest.json").read_bytes())
    require(data.get("schema")==SCHEMA and data.get("release") is True and data.get("package")==BASE,
            "refuse to seal non-release assets")
    image=exe.read_bytes()
    raw=embedded_package(image)
    require(raw==(assets/"the_cube.nwp").read_bytes() and digest(raw)==BASE,"linked package bytes changed")
    verified=subprocess.run([str(exe.resolve()),"--verify-probe-assets"],capture_output=True,text=True,check=True,timeout=30)
    require(verified.stdout.count("NW21_PROBE_ASSETS=verified hardware:not_run")==1,"compiled variants not verified")
    expected=[]
    for mode in data["modes"]:
        expected.extend(f"NW21_SHADER_DELTA=id:{slot['id']} from:{slot['original']} to:{slot['replacement']}"
                        for slot in mode["slots"])
        expected.append(f"NW21_DIAGNOSTIC_VARIANT={mode['mode']} baseline_package_sha256:{BASE} "
                        f"modified_shaders:{len(mode['slots'])}")
    receipt=[line for line in verified.stdout.splitlines()
             if line.startswith(("NW21_SHADER_DELTA=","NW21_DIAGNOSTIC_VARIANT="))]
    require(receipt==expected,"incomplete or mismatched native shader table inventory")
    bundle.mkdir(parents=True,exist_ok=False)
    script=bundle/"run-nw21-whole-uhd.ps1"
    (bundle/"the-cube-whole-uhd.exe").write_bytes(image)
    shutil.copyfile(ROOT/"tools"/script.name,script)
    shutil.copyfile(ROOT/"docs/nw20/nw21-whole-uhd-batch.md",bundle/"README.md")
    data.update(revision=revision,exe_sha256=digest(image),collector_sha256=digest(script.read_bytes()))
    (bundle/"whole-uhd-manifest.json").write_text(json.dumps(data,sort_keys=True,indent=2)+"\n",
                                                 encoding="utf-8",newline="\n")
    print(f"NW21_WHOLE_UHD_SEAL={revision} package:{BASE} modes:{len(data['modes'])} exe:{data['exe_sha256']}")


def main():
    p=argparse.ArgumentParser(description=__doc__)
    sub=p.add_subparsers(dest="cmd",required=True)
    q=sub.add_parser("prepare")
    q.add_argument("--assets",required=True,type=Path)
    q.add_argument("--output",required=True,type=Path)
    q.add_argument("--dxc",required=True,type=Path)
    q.add_argument("--dev",action="store_true")
    q=sub.add_parser("seal")
    q.add_argument("--assets",required=True,type=Path)
    q.add_argument("--exe",required=True,type=Path)
    q.add_argument("--bundle",required=True,type=Path)
    q.add_argument("--revision",required=True)
    a=p.parse_args()
    if a.cmd=="prepare":
        result=prepare(a.assets,a.output,a.dxc,a.dev)
        print(f"NW21_WHOLE_UHD_PREPARED={result['package']} modes:{len(result['modes'])} cases:{len(result['cases'])}")
    else:
        seal(a.assets,a.exe,a.bundle,a.revision)


if __name__=="__main__":
    main()
