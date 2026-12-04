"""Opt-in native UHD traversal/material-lighting split of the ordinary c_post shaders."""
from __future__ import annotations

import argparse
from dataclasses import dataclass, replace
from pathlib import Path
import re
import tempfile

import film_scene_table
import nw03_compiler as compiler
import nw20_composition as composition
import nw20_whole_film as whole
from nw21_primary_diagnostic import Delta, digest, one, write_header
import nwp_package as nwp

ROOT=Path(__file__).resolve().parents[1]
ORDINARY_HEAD="f3460653852e5fad7210c51aca106b279f3c3a84"
ORDINARY_NWP="cc817454a96c624244ea9fd55f4e0a567cac49e9e699032343630ab05ce2f1af"
EXTENT=(3840,2160)
PIXELS=EXTENT[0]*EXTENT[1]
SPARE=1
SPARE_DXIL="adc0339d4b74201a5d8aa6a814a67969a951622167b01bec433de815aa931588"
MODES=("post-baseline","post-aa-split","post-ab-split")
PREVIOUS_ORDINARY={
    "head":"4647482c0603bcc59b5104fd304b7ca99f00f32e","package_sha256":ORDINARY_NWP,
    "artifact_id":15784927861,"gpu":{"vendor":"10DE","device":"2C05","driver":"32.0.16.1088"},
    "cues":{
        "post-aa":{"tick":6888904,"frame_ms":58.70592,"primary_ms":49.309152,"share":0.840,"primary_shader":148},
        "post-ab":{"tick":7273384,"frame_ms":55.650144,"primary_ms":51.426048,"share":0.924,"primary_shader":169},
    },
}
PRIMARY_START="    Hit hit;float3 color=miss(ray),normal=0;\n"
TRACE="    if(trace(FILM_OBJECT_ARG cam.eye,ray,cam.lens.z/projection,cam.lens.w/projection,0xffffffffu,stateBase,false,hit)){\n"
DEPTH="        depth=hit.distance*projection;\n"
SHADE="        color=direct(FILM_OBJECT_ARG hit,ray,t,stateBase);\n"
NORMAL="        normal=float3(dot(hit.normal,right),dot(hit.normal,up),dot(hit.normal,forward));\n"
OUTPUT="    outputImage.Store4(screenIndex(pixel.xy)*16,asuint(float4(color,depth)));\n"
NORMAL_STORE="    preparedScene.Store3(normalAddress(pixel.xy),asuint(normal));\n"
PRIMARY=PRIMARY_START+TRACE+DEPTH+SHADE+NORMAL+"    }\n"+OUTPUT+NORMAL_STORE
TRACE_BODY=(
    "    Hit hit;float3 position=0,normal=0;uint packet=0xffffffffu;\n"+
    TRACE+DEPTH+"        position=hit.position;normal=hit.normal;\n"
    "        packet=(hit.objectId<<1)|(hit.sliceTint&1u);\n"
    "    }\n"
    "    outputImage.Store4(screenIndex(pixel.xy)*16,asuint(float4(position,depth)));\n"+
    NORMAL_STORE+
    "    preparedScene.Store(aoAddress(pixel.xy),packet);\n"
)
SHADE_BODY=(
    "    const float4 transported=screenRead(pixel.xy);\n"
    "    const uint packet=preparedScene.Load(aoAddress(pixel.xy));\n"
    "    depth=transported.w;float3 color=miss(ray),normal=0;\n"
    "    if(packet!=0xffffffffu){\n"
    "        Hit hit=(Hit)0;hit.position=transported.rgb;hit.normal=normalRead(pixel.xy);\n"
    "        hit.objectId=packet>>1;hit.sliceTint=packet&1u;\n"+
    SHADE+NORMAL+"    }\n"+OUTPUT+NORMAL_STORE
)


@dataclass(frozen=True)
class Cue:
    key:str
    index:int
    begin:int
    end:int
    tick:int
    start_op:int
    primary:int
    scene_sources:dict
    scene_sha:str
    primary_sha:str

    @property
    def instruction(self):
        return self.start_op+12

    @property
    def sequence(self):
        return (self.begin-1,self.begin,self.tick,self.end-1,self.end,self.tick)


GEOMETRY="dc594ccdfff9ae6c52fc81b4d9149ddb7e8f6f5acaaef69a6e30c4a5fa158b58"
CUES=(
    Cue("post-aa",9,6418300,7076587,6888904,549,148,
        {"production":"8e5165877323f40aba0b1d9bbe0e2478d50410b8d566f63c6a421dc209139214",
         "scene":"9434f761209133a33772556574f5ac4e6361d2c55db64a2ab6a577fe2b083955","geometry":GEOMETRY},
        "cc52f17a994f976b3312a4bf8f50e85de8a091a5fb928b2512b1bbb18f32c1f5",
        "945e0129bcb745ff2741928edca6198b24fdd3809114dd05e3d2b980b5064223"),
    Cue("post-ab",10,7076587,7734875,7273384,624,169,
        {"production":"f86987562adb738862a5e2475fa9b62d90d77fda75e143b5952d9ef76eedb9f2",
         "scene":"deaea446ff3c820200a2050d63cac41036dca519a287546591aa71b7f0d7bbb8","geometry":GEOMETRY},
        "3a369ae3a804b39c1e61cb0bd7e8403a4812ec6c0bc72afa5fc57b7b0a262381",
        "91ae516a0ce67441837192810fd970711f6cf704a8194d3957da7b4c94b32264"),
)


def require(ok,message):
    if not ok:
        raise ValueError("post split: "+message)


def sources(source):
    """Change only CSMain's terminal dataflow, retaining both real call graphs."""
    require(all(s in source for s in ("#define SHADOWS 0\n","#define REFLECTIONS 0\n",
            "#define OBJECT_COUNT 2u\n","uint sliceTint;","bool tracePartition(")),
            "requires the authored two-object no-shadow/no-reflection partition")
    a=source.index("float3 direct(")
    b=source.index("#define ANALYTIC_SURFACE_SCREEN",a)
    direct=source[source.index("{",a):b]
    require(set(re.findall(r"\bhit\.(\w+)",direct))=={"position","normal","objectId","sliceTint"} and
            not re.search(r"\b(?:trace|tracePartition|ray)\b",direct),
            "direct shading requires untransported values or additional tracing")
    require(source.index("void CSMain(")<source.index(PRIMARY),"not a CSMain terminal body")
    return one(source,PRIMARY,TRACE_BODY),one(source,PRIMARY,SHADE_BODY)


def program(film,cue):
    clip=film.clips[cue.index]
    require((clip.label,clip.start,clip.end,clip.local_start,clip.sources)==
            ("c_"+cue.key.replace("-","_"),cue.begin,cue.end,0,cue.scene_sources),
            "clock or authored input hashes changed")
    return whole.scene_program(clip,cue.index,cue.index+16,cue.primary,EXTENT)


def witness_stages(dispatches,records,cue,resources):
    """Only storage initialized by the exact registered primary or later dispatch."""
    w,h=EXTENT
    half,quarter=PIXELS//4,PIXELS//16
    mask=368+16*PIXELS
    dof_half=mask+8*half
    dof_quarter=dof_half+32*half
    dof_depth=dof_quarter+32*quarter
    def bank(key,rid,off,extent,channels):
        width,height=extent
        require(off>=0 and off+4*width*height*len(channels)<=resources[rid].size_bytes,
                "diagnostic stage range is outside its actual UAV")
        return dict(key=key,resource=rid,offset=off,width=width,height=height,components=list(channels))
    image=bank("image",2,0,EXTENT,"rgbw")
    normal=bank("normal",7,368,EXTENT,"xyz")
    ao=bank("ao",7,368+12*PIXELS,EXTENT,("ao",))
    masks=[bank(f"mask_{i}",7,mask+4*i*half,(w//2,h//2),("mask",)) for i in range(2)]
    specs={
        "CSMain":("primary",image,normal),
        "FilmSurfaceAO":("ao",ao),"FilmSurfaceAOFilter":("ao_filter",image),
        "FilmSurfaceMask":("mask",masks[0]),"FilmSurfaceBlurFirst":("blur_first",masks[1]),
        "FilmSurfaceComposite":("composite",image),"FilmCompose":("compose",image),
    }
    for j in (1,2,3):
        specs[f"FilmSurfaceBlurX{j}"]=(f"blur_x{j}",masks[0])
        specs[f"FilmSurfaceBlurY{j}"]=(f"blur_y{j}",masks[1])
    if cue.index==9:
        halves=[bank(f"half_{i}",7,dof_half+16*i*half,(w//2,h//2),("r","g","b","coc")) for i in range(2)]
        quarters=[bank(f"quarter_{i}",7,dof_quarter+16*i*quarter,(w//4,h//4),("r","g","b","coc")) for i in range(2)]
        depths=[bank(f"depth_{i}",7,dof_depth+4*i*quarter,(w//4,h//4),("depth",)) for i in range(2)]
        specs.update({
            "FilmSurfaceDofDepth":("dof_depth",depths[0]),
            "FilmSurfaceDofSeed":("dof_seed",bank("seed_rgb",7,368,EXTENT,"rgb"),halves[0]),
            "FilmSurfaceDofMedium":("dof_medium",halves[1]),
            "FilmSurfaceDofQuarter":("dof_quarter",quarters[0]),
            "FilmSurfaceDofBlur":("dof_blur",quarters[1],depths[1]),
            "FilmSurfaceDofComposite":("dof_composite",image),
            "FilmSurfaceFinalize":("finalize",image),
        })
    plan=[]
    for dispatch in dispatches:
        if dispatch["instruction"]<cue.instruction:
            continue
        entry=records[dispatch["shader"]].entry_point
        require(entry in specs,"unknown output in diagnostic stage ladder")
        name,*banks=specs[entry]
        plan.append(dict(stage=name,instruction=dispatch["instruction"],banks=banks))
    require(len(plan)==len(specs) and len({stage["stage"] for stage in plan})==len(specs) and
            plan[0]["stage"]=="primary" and plan[-1]["stage"]=="compose",
            "unbound captured pass inventory")
    return plan


def check_schedule(package,cue,data,scratch,frame):
    require(digest(data)==cue.scene_sha and
            tuple(package.frame[cue.start_op:cue.start_op+len(frame)])==tuple(frame),
            "ordinary cue schedule / exact scene bytes changed")
    params={p.name:p.value for p in package.parameters}
    require(params.get(f"nw.buffer.init.{cue.index+16}")==data and
            params.get("nw05.present.width")==EXTENT[0].to_bytes(4,"little") and
            params.get("nw05.present.height")==EXTENT[1].to_bytes(4,"little"),
            "exact native UHD resource inputs are required")
    values=lambda i:(frame[i].opcode,tuple(a.value for a in frame[i].operands))
    sid=cue.primary
    expected=[
        ("frame.barrier",(4,7)),("frame.dispatch",(1,1,1,sid+1)),("frame.barrier",(4,7)),
        ("frame.dispatch",(3,1,1,sid+2)),("frame.barrier",(4,7)),
        ("frame.dispatch",(480,270,1,sid)),("frame.barrier",(4,2)),("frame.barrier",(4,7)),
        ("frame.dispatch",(480,270,1,sid+3)),
    ]
    require(len(frame)>=16 and [values(i) for i in range(7,16)]==expected,
            "prepare, refit, primary and first AO dispatch order changed")
    resources={r.resource_id:r for r in package.resources}
    output,prepared=resources[2],resources[7]
    require(output.usage==prepared.usage=="uav" and output.format==prepared.format=="DXGI_FORMAT_R32_UINT" and
            output.size_bytes==16*PIXELS,"expected exact pre-existing UHD UAVs")
    stride,groups=film_scene_table.prepared_layout_from_blob(data,False)
    require(stride==368 and groups==(1,1,1) and stride+16*PIXELS<=scratch<=prepared.size_bytes,
            "normal and future AO scratch ranges do not fit")
    starts=[i for i,x in enumerate(package.frame) if x.opcode=="frame.select_cue"]
    require(starts[cue.index]==cue.start_op and
            [i for i,x in enumerate(package.frame) if x.opcode=="frame.dispatch"
             and x.operands[-1].value==SPARE]==[12] and
            all(package.frame[starts[0]].operands[1].value<=t for t in cue.sequence),
            "spare diagnostic shader is no longer confined to an unvisited cue")
    records={s.shader_id:s for s in package.shaders}
    require(records[SPARE].entry_point==records[sid].entry_point=="CSMain" and
            (records[SPARE].root_signature_id,records[SPARE].family,records[SPARE].thread_group_x,
            records[SPARE].thread_group_y,records[SPARE].thread_group_z)==
            (records[sid].root_signature_id,records[sid].family,8,8,1) and
            (records[sid].thread_group_x,records[sid].thread_group_y,records[sid].thread_group_z)==(8,8,1)
            and records[sid+3].entry_point=="FilmSurfaceAO","changed primary, shade or AO ABI")
    dispatches=[{"instruction":i,"shader":x.operands[-1].value}
                for i,x in enumerate(package.frame[cue.start_op:starts[cue.index+1]],cue.start_op)
                if x.opcode=="frame.dispatch"]
    present,=[i for i in range(cue.start_op,starts[cue.index+1])
              if package.frame[i].opcode=="frame.present"]
    return {
        "tick":cue.tick,"sequence":list(cue.sequence),
        "primary":{"instruction":cue.instruction,"shader":sid},
        "spare_shader":SPARE,"dispatches":dispatches,"present":present,
        "witness_stages":witness_stages(dispatches,records,cue,resources),
        "handoff_bytes":{"output":[0,16*PIXELS],"normal":[stride,stride+12*PIXELS],
                         "future_ao":[stride+12*PIXELS,stride+16*PIXELS]},
    }


def prepare(assets,header,dxc,*,dev=False,primary_taps=False):
    assets,header=Path(assets),Path(header)
    raw=(assets/"the_cube.nwp").read_bytes()
    sha=digest(raw)
    require(dev or sha==ORDINARY_NWP,"input is not the exact released f346065 ordinary UHD package")
    package=nwp.decode_package(raw,allow_dev=dev)
    film=composition.read(compiler.load_graph(ROOT/composition.GRAPH))
    require(package.audio_song==film.score,"ordinary B score or transport changed")
    slots={s.shader_id:s for s in package.shaders}
    require(dev or digest(slots[SPARE].blob)==SPARE_DXIL,"spare slot does not match released Windows DXIL")
    prior={}
    all_changes=[]
    modes=MODES
    if primary_taps:
        import nw21_post_primary_taps as taps
        modes+=taps.MODES
    with tempfile.TemporaryDirectory(prefix="nw21-post-split-") as temp:
        stage=Path(temp)
        for cue in CUES:
            data,scratch,shaders,frame=program(film,cue)
            receipt=check_schedule(package,cue,data,scratch,frame)
            main=shaders[0]
            def compile(label,source):
                return compiler.compile_generated_shader(replace(main,hlsl=source),
                    stage/f"{cue.key}-{label}.dxil",dxc_executable=str(dxc),optimization="O2",
                    pinned_dxc_version=compiler.load_pinned_dxc_version(ROOT),
                    allow_unpinned_dxc=dev)["blob"]
            original=compile("ordinary",main.hlsl)
            require(original==slots[cue.primary].blob and
                    (dev or digest(original)==cue.primary_sha),"ordinary near-first HLSL does not recreate shipped DXIL")
            trace,shade=sources(main.hlsl)
            deltas={cue.primary:compile("trace",trace),SPARE:compile("shade",shade)}
            require(len({deltas[cue.primary],deltas[SPARE],original,slots[SPARE].blob})==4,
                    "split shaders do not have distinct workload identities")
            variants={cue.key+"-split":deltas}
            if primary_taps:
                require(dev or {i:digest(b) for i,b in deltas.items()}==taps.PINNED[cue.key],
                        "native reference split no longer matches the witnessed Windows DXIL")
                receipt["tap"]=taps.inventory(cue,receipt)
                for mode,arm in taps.variants(cue,main.hlsl).items():
                    new={i:compile(f"{mode}-{i}",source) for i,source in arm.items()}
                    require(all(b!=slots[i].blob and b!=deltas[i] for i,b in new.items()),
                            "instrumentation did not add a distinct diagnostic container")
                    variants[mode]=new
            receipt["variants"]={}
            for mode,variant in variants.items():
                changes=[Delta(mode,i,digest(slots[i].blob),b) for i,b in variant.items()]
                all_changes.extend(changes)
                receipt["variants"].update(
                    {f"{mode}:{d.id}":{"ordinary":d.original,"replacement":digest(d.blob)} for d in changes})
                model=replace(package,shaders=[replace(s,blob=variant[s.shader_id])
                                                if s.shader_id in variant else s for s in package.shaders])
                nwp.decode_package(nwp.encode_package(model),allow_dev=dev)
            prior[cue.key]=receipt
    write_header(header,sha,modes,all_changes)
    return {"ordinary_head":ORDINARY_HEAD,"ordinary_package_sha256":sha,"cues":prior,
            "diagnostic_only":True,"extra_dispatches_per_split_frame":1,
            "extra_uav_barriers_per_split_frame":2,"additional_working_buffer_bytes":0}


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--assets",type=Path,required=True)
    parser.add_argument("--header",type=Path,required=True)
    parser.add_argument("--dxc",type=Path,required=True)
    parser.add_argument("--dev",action="store_true")
    parser.add_argument("--primary-taps",action="store_true")
    options=parser.parse_args()
    import json
    print(json.dumps(prepare(options.assets,options.header,options.dxc,dev=options.dev,
                             primary_taps=options.primary_taps),indent=2))
