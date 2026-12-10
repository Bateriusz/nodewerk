"""Exactly seven diagnostic frames for the approved Bunt raster witness.

These are explicitly diagnostic packages, never source-replay replacements
for a shipping film. They keep the ordinary closed raster ABI and actual mesh
position/normal generation. Six frames test ordered LDR/depth state; one tests
the shipping packed sampler. The same seven frames expose finite source
attributes and image codes without a new reader API or an additional frame.
"""
from dataclasses import replace
from functools import lru_cache
import hashlib
import json
import math
from pathlib import Path
import struct
import sys

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/"tools"))
import nw03_compiler as compiler
import nw06_export as export
import nw06_raster as raster
import nw06_raster_shaders as shaders
import nwp_package as nwp
import bunt_raster_reference as reference

WIDTH,HEIGHT,TICK=64,48,40000
NAMES=("replace-add","reversed-order","ldr-saturation","depth-enabled","depth-read-disabled","depth-write-disabled","sampler")
STATES=((12,13),(13,12),(12,13),(12,12),(12,0),(4,12),(12,13))
COLORS=(((64,64,64),(96,96,96)),((96,96,96),(64,64,64)),((204,204,204),(153,153,153)),
        ((255,0,0),(0,255,0)),((255,0,0),(0,255,0)),((255,0,0),(0,255,0)),((0,0,0),(0,0,0)))
EXPECTED=((160,160,160),(64,64,64),(255,255,255),(255,0,0),(0,255,0),(0,255,0))
OFFSETS=(8,8,8,128,128,128,1,1,1,1024,1024,1024,1024,128)
SCALES=(2**19,)*3+(2**15,)*3+(2**22,)*3+(2**12,)*4+(2**15,)
TOLERANCES=(2**-15,)*3+(2**-10,)*3+(4e-5,)*3+(2**-10,)*5
ATTRIBUTE_NAMES=("local.x","local.y","local.z","world.x","world.y","world.z","normal.x","normal.y","normal.z",
                 "normal_uv.u","normal_uv.v","position_uv.u","position_uv.v","camera.z")
CELLS=((16,12),)+tuple((x,y) for y in range(0,HEIGHT,4) for x in range(0,WIDTH,4)
                       if not (16<=x<48 and 12<=y<36))[:85]
LANES=((0,0),(1,0),(2,0),(0,1),(1,1),(0,2))
# Final image indices. Every selected code has one RGB and one alpha-control
# pixel, including independent base, first, intermediate and final mip values.
TEXELS=((0,0,0,0),(0,0,128,128),(0,0,64,64),(0,0,64,128),(0,0,180,90),
        (0,1,64,64),(0,4,8,8),(0,8,0,0),(1,0,64,64),(1,0,0,0),(1,1,32,32),(1,8,0,0))


def need(condition,message):
    if not condition:raise ValueError("Bunt raster witness: "+message)


def _replace(source,old,new):
    need(source.count(old)==1,"diagnostic source marker changed")
    return source.replace(old,new)


def _structure():
    return shaders._INTERPOLANTS.replace("};","    nointerpolation uint2 evidence:TEXCOORD4;\n};")


def _cells():return shaders.array("uint2","EvidenceCells",(shaders.u(p) for p in CELLS))


def _mesh_source(scene):
    source=shaders.final_mesh(scene)
    # 86 groups of three real source vertices, three cyclic triangles/group.
    # The vertex attributes remain generated from the real source subdivision.
    return _replace(source,"if(i<1536u)Indices[i]=Fan[i];", """if(i<1536u){
        if(i<774u)Indices[i]=(i/9u)*3u+((i%3u)+(i%9u)/3u)%3u;else Indices[i]=0u;
    }""")


def _vertex_source(scene,case,pass_index):
    source=_replace(shaders.vertex(scene),shaders._INTERPOLANTS,_structure())
    source=_replace(source,"uint instance_id:SV_InstanceID;","uint instance_id:SV_InstanceID;uint vertex_id:SV_VertexID;")
    fields=("input.position.x","input.position.y","input.position.z","world.x","world.y","world.z",
            "normal.x","normal.y","normal.z","outv.uv0.x","outv.uv0.y","outv.uv1.x","outv.uv1.y","view.z")
    a,b=2*case,2*case+1
    depth=.75 if case in (3,4,5) and pass_index else .25
    proof=f"""uint vertex=input.vertex_id,group=vertex/3u,corner=vertex%3u;
    float2 origin=float2(EvidenceCells[group]);
    float2 size=group==0u?float2(32,24):float2(4,4);
    float2 pixelPosition=origin+(corner==1u?float2(size.x,0):(corner==2u?float2(0,size.y):float2(0,0)));
    outv.position=float4(pixelPosition.x/32.0-1.0,1.0-pixelPosition.y/24.0,{shaders.f(depth)},1);
    outv.evidence=uint2(round(({fields[a]}+{shaders.f(OFFSETS[a])})*{shaders.f(SCALES[a])}),
                       round(({fields[b]}+{shaders.f(OFFSETS[b])})*{shaders.f(SCALES[b])}));
    return outv;"""
    return _cells()+_replace(source,"return outv;",proof)


def _image_pattern(scene):
    return """// Diagnostic procedural pattern; never a shipping bitmap.
RWBuffer<uint> Image:register(u7);
[numthreads(64,1,1)]
void RasterImageCS(uint3 id:SV_DispatchThreadID){
    uint i=id.x;if(i>=65536u)return;uint x=i%256u,y=i/256u;
    Image[i]=((x%4u)*64u)|(((y%4u)*64u)<<8u)|((((x^y)&1u)*252u)<<16u)|(255u<<24u);
}
"""


def _pixel_source(scene,case,pass_index):
    source=(_cells()+_structure()+"Buffer<uint> Image0:register(t0);\nBuffer<uint> Image1:register(t1);\n")
    if case==6 and pass_index==0:
        sampler=shaders.pixel(scene,0)
        sampler=_replace(sampler,shaders._INTERPOLANTS,"")
        sampler=_replace(sampler,"float4 RasterPS(RasterVarying input):SV_Target", "float4 ShippingSampler(RasterVarying input)")
        source+=sampler
    addresses=[]
    for image,level,x,y in TEXELS:
        offset,w,h=raster.mip_layout(scene.textures[image])[level]
        addresses.append((image,offset+x+y*w))
    source+=shaders.array("uint2","TextureControls",(shaders.u(a) for a in addresses))
    source+="""float4 Encode24(uint value){return float4(float3(uint3(value,value>>8u,value>>16u)&255u)/255.0,1);}
uint EvidenceLane(uint2 p){
    if(p.y==0u&&p.x<=2u)return p.x;
    if(p.y==1u&&p.x<=1u)return 3u+p.x;
    if(p.y==2u&&p.x==0u)return 5u;
    return 0xffffffffu;
}
float4 RasterPS(RasterVarying input,uint primitive:SV_PrimitiveID):SV_Target{
    uint group=primitive/3u,rotation=primitive%3u;uint2 pixel=uint2(input.position.xy);
"""
    if case==6 and pass_index==0:
        # ShippingSampler differentiates shader-computed UVs. All quad lanes
        # must execute it before evidence lanes return or discard; otherwise
        # neighboring sampler pixels have undefined derivatives (D3D 16.8.2).
        source+=f"""    uint column=(pixel.x-16u)/4u;float2 local=float2((pixel.x-16u)%4u,pixel.y-12u);
    float2 uv=0;
    if(column==0u)uv=float2(1.5,1.5)/256.0;
    else if(column==1u)uv=float2(-0.125,-0.125)/256.0;
    else if(column==2u)uv=0;
    else if(column==3u)uv=(float2(1.5,1.5)+local)/256.0;
    else if(column==4u)uv=(float2(1.5,1.5)+local*2.0)/256.0;
    else if(column==5u)uv=(float2(1.5,1.5)+local*{shaders.f(2**7.5)})/256.0;
    else if(column==6u)uv=float2(-3.375,2.25)/256.0;
    else uv=asfloat(uint2(0x7fc00000u,0x7fc00000u));
    input.uv0=uv;input.color0=1;
    float4 sampled=ShippingSampler(input);
"""
    source+="    uint lane=EvidenceLane(pixel-EvidenceCells[group]);\n"
    if pass_index==0:
        source+="""    if(lane!=0xffffffffu){if(lane/2u!=rotation)discard;return Encode24(input.evidence[lane%2u]);}
"""
    else:source+="    if(lane!=0xffffffffu)discard;\n"
    source+="    if(group!=0u||rotation!=0u)discard;\n"
    if case!=6:
        source+="    if(pixel.y==12u&&pixel.x>=20u&&pixel.x<44u){\n"
        if pass_index==0:
            source+="""        uint q=pixel.x-20u;uint2 role=TextureControls[q/2u];
        uint packed=role.x==0u?Image0[role.y]:Image1[role.y];
        if((q&1u)!=0u)return float4(float(packed>>24u)/255.0,0,0,1);
        return Encode24(packed&0xffffffu);
"""
        else:source+="        discard;\n"
        source+="    }\n"
    if case!=6 or pass_index:
        color=COLORS[case][pass_index]
        return source+f"    return float4(float3({','.join(str(v) for v in color)})/255.0,1);\n}}\n"
    return source+"    return sampled;\n}\n"


def diagnostic_roles(scene,leaf,case):
    need(0<=case<7,"unknown diagnostic")
    need(len(scene.levels[-1].positions)==258 and len(scene.levels[-1].faces)==256
         and len(scene.textures)==2 and all((t["width"],t["height"])==(256,256) for t in scene.textures),
         "diagnostic requires the real 258-vertex/two-image Bunt source")
    edits={4:_mesh_source(scene),5:_replace(shaders.instance(scene),"1536u","774u"),
           24:_vertex_source(scene,case,0),25:_pixel_source(scene,case,0),
           26:_vertex_source(scene,case,1),27:_pixel_source(scene,case,1)}
    if case==6:edits[6]=_image_pattern(scene)
    return tuple(replace(role,generated=replace(role.generated,hlsl=edits.get(role.shader_id,role.generated.hlsl))) for role in leaf.shaders)


def build(source,output_dir,*,dxc,allow_unpinned_dxc=False,allow_test_payloads=False):
    source=Path(source).resolve();output_dir=Path(output_dir).resolve();output_dir.mkdir(parents=True,exist_ok=True)
    document=compiler.load_graph(source);scene=replace(raster.read(document),width=WIDTH,height=HEIGHT)
    need(scene.layers and scene.layers[0].codes(TICK)==(255,255,255),"diagnostics need the source's white late factor at40000")
    leaf=raster.lower_program(document,(WIDTH,HEIGHT));cache={};rows=[]
    binary=None if allow_test_payloads else compiler.resolve_dxc(dxc)
    need(allow_test_payloads or binary,"offline DXC is required")
    def compiled(role):
        gen=role.generated;key=(gen.hlsl_sha256,gen.target,gen.entry_point)
        if key not in cache:
            if allow_test_payloads:cache[key]=(export._test_dxil_container({"cs_6_0":5,"vs_6_0":1,"ps_6_0":0}[gen.target]),"test")
            else:
                result=compiler.compile_generated_shader(gen,output_dir/"shaders"/(gen.hlsl_sha256+".dxil"),
                    dxc_executable=binary,allow_unpinned_dxc=allow_unpinned_dxc)
                cache[key]=(result["blob"],result["measured_dxc_version"])
        blob,version=cache[key]
        return dict(shader_id=role.shader_id,entry_point=gen.entry_point,target=gen.target,family=gen.family,
                    hlsl_sha256=gen.hlsl_sha256,blob=blob,measured_dxc_version=version)
    original_rows=[compiled(role) for role in leaf.shaders]
    identity=document.semantic_digest()
    original=raster.build_package(document,original_rows,(WIDTH,HEIGHT),semantic_digest=identity,allow_test_payloads=allow_test_payloads)
    for case,name in enumerate(NAMES):
        roles=diagnostic_roles(scene,leaf,case);records=[]
        for role in roles:
            row=compiled(role);gen=role.generated
            records.append(nwp.ShaderRecord(role.shader_id,gen.entry_point,gen.target,row["blob"],role.root_signature_id,gen.family,*gen.thread_group))
        init=[];pipeline=0
        for op in original.initialization:
            if op.opcode=="init.create_graphics_pipeline_state":
                op=replace(op,operands=(*op.operands[:-1],nwp.InstructionOperand("u32",STATES[case][pipeline])));pipeline+=1
            init.append(op)
        fingerprint={"diagnostic":name,"source":identity,"tick":TICK,"states":STATES[case],
                     "roles":[r.generated.hlsl_sha256 for r in roles]}
        cap=replace(original.capability,compiler_fingerprint="sha256:v1:"+hashlib.sha256(nwp.canonical_json_bytes(fingerprint)).hexdigest())
        cap=replace(cap,profile_fingerprint=cap.computed_profile_fingerprint())
        model=replace(original,capability=cap,initialization=init,shaders=records)
        payload=nwp.encode_package(model);nwp.decode_package(payload,allow_dev=not bool(model.flags&1))
        path=output_dir/(name+".nwp");path.write_bytes(payload)
        rows.append(dict(name=name,package=path.name,sha256=hashlib.sha256(payload).hexdigest(),tick=TICK,
                         source_roles=[r.generated.hlsl_sha256 for r in roles]))
    source_copy=output_dir/"bunt-source.nwgraph";source_copy.write_bytes(source.read_bytes())
    manifest=dict(format="nw06.bunt-raster-diagnostics",version=1,width=WIDTH,height=HEIGHT,
        source=source_copy.name,source_sha256=hashlib.sha256(source_copy.read_bytes()).hexdigest(),
        source_semantic_digest=identity,diagnostic_only=True,cases=rows)
    path=output_dir/"manifest.json";path.write_text(json.dumps(manifest,indent=2)+"\n")
    return path


def attribute_values(row):return (*row["local"],*row["world"],*row["normal"],*row["uv"][0],*row["uv"][1],row["view"][2])


def proof_pixels(case):
    return {(origin[0]+x,origin[1]+y):(group*3+lane//2,case*2+lane%2)
            for group,origin in enumerate(CELLS) for lane,(x,y) in enumerate(LANES)}


def _pattern_levels():
    from array import array
    values=array("I",(reference.packed(((x%4)*64,(y%4)*64,((x^y)&1)*252,255)) for y in range(256) for x in range(256)))
    levels=[(256,256,values)];w=256
    while w>1:
        nw=w//2;values=array("I",(reference.packed(tuple(sum(reference.rgba(values[(2*y+dy)*w+2*x+dx])[c]//4
                 for dy in (0,1) for dx in (0,1)) for c in range(4))) for y in range(nw) for x in range(nw)))
        w=nw;levels.append((w,w,values))
    return tuple(levels)


def expected_color(case,x,y,levels,pattern):
    if not (x>=16 and y>=12 and 3*(x+.5-16)+4*(y+.5-12)<96):return (0,0,0)
    if case!=6:
        if y==12 and 20<=x<44:
            image,level,px,py=TEXELS[(x-20)//2];w,h,values=levels[image][level];code=reference.rgba(values[py*w+px])
            return (code[3],0,0) if (x-20)%2 else code[:3]
        return EXPECTED[case]
    column=(x-16)//4;local=((x-16)%4,y-12);lod=0
    if column==0:uv=(1.5/256,)*2
    elif column==1:uv=(-.125/256,)*2
    elif column==2:uv=(0.,0.)
    elif column in (3,4,5):
        lod={3:0,4:1,5:7.5}[column];uv=tuple((1.5+k*2**lod)/256 for k in local)
    elif column==6:uv=(-3.375/256,2.25/256)
    else:return (0,0,0)
    return tuple(round(c*255) for c in reference.sample(pattern,uv,lod)[:3])


@lru_cache(maxsize=2)
def _reference_readings(source_bytes):
    document,issues=compiler.parse_graph_text(source_bytes.decode("utf-8"))
    need(document is not None and not issues,"invalid reference source")
    scene=raster.read(document)
    return (tuple(attribute_values(row) for row in reference.vertex_attributes(scene,TICK)),
            tuple(reference.texture_levels(texture) for texture in scene.textures),_pattern_levels())


def verify(manifest_path,readbacks):
    manifest_path=Path(manifest_path);manifest=json.loads(manifest_path.read_bytes());folder=manifest_path.parent
    need(set(manifest)=={"format","version","width","height","source","source_sha256","source_semantic_digest","diagnostic_only","cases"}
         and manifest.get("format")=="nw06.bunt-raster-diagnostics" and manifest.get("version")==1
         and manifest.get("diagnostic_only") is True and manifest.get("source")=="bunt-source.nwgraph"
         and (manifest.get("width"),manifest.get("height"))==(WIDTH,HEIGHT),"unknown manifest")
    need([c["name"] for c in manifest["cases"]]==list(NAMES) and set(readbacks)==set(NAMES),"exactly seven diagnostic captures are required")
    source=folder/manifest["source"];need(hashlib.sha256(source.read_bytes()).hexdigest()==manifest["source_sha256"],"source bytes changed")
    expected,levels,pattern=_reference_readings(source.read_bytes())
    document=compiler.load_graph(source);scene=replace(raster.read(document),width=WIDTH,height=HEIGHT)
    leaf=raster.lower_program(document,(WIDTH,HEIGHT))
    captured=[[None]*14 for _ in range(258)];maximum=[0.]*14;reports=[]
    for case,name in enumerate(NAMES):
        entry=manifest["cases"][case]
        need(set(entry)=={"name","package","sha256","tick","source_roles"} and entry["package"]==name+".nwp",
             "unknown diagnostic input")
        need(entry["source_roles"]==[r.generated.hlsl_sha256 for r in diagnostic_roles(scene,leaf,case)],"diagnostic source roles changed")
        payload=(folder/entry["package"]).read_bytes()
        need(hashlib.sha256(payload).hexdigest()==entry["sha256"] and entry["tick"]==TICK,"diagnostic identity changed")
        model=nwp.decode_package(payload,allow_dev=True)
        need(tuple(model.resources)==leaf.resources and tuple(model.frame[:-1])==leaf.frame_body
             and [op.operands[-1].value for op in model.initialization if op.opcode=="init.create_graphics_pipeline_state"]==list(STATES[case]),
             "diagnostic closed program changed")
        raw=Path(readbacks[name]).read_bytes();need(len(raw)==WIDTH*HEIGHT*16,"incomplete RGBA32F capture: "+name)
        proof=proof_pixels(case)
        for index,color in enumerate(struct.iter_unpack("<4f",raw)):
            x,y=index%WIDTH,index//WIDTH
            need(all(math.isfinite(v) and 0<=v<=1 for v in color) and color[3]==1.,f"invalid/transparent pixel in {name}")
            codes=tuple(round(v*255) for v in color[:3])
            need(max(abs(color[k]-codes[k]/255) for k in range(3))<2**-22,f"non-code color in {name}")
            if (x,y) in proof:
                vertex,attr=proof[x,y];q=codes[0]+256*codes[1]+65536*codes[2]
                value=q/SCALES[attr]-OFFSETS[attr];error=abs(value-expected[vertex][attr]);maximum[attr]=max(maximum[attr],error)
                # One full code step covers rounding of the float32 offset
                # addition, power-of-two scale and nearest-integer conversion.
                need(error+1/SCALES[attr]<=TOLERANCES[attr],f"source attribute {attr} vertex{vertex} differs in {name}")
                captured[vertex][attr]=value
            else:need(codes==expected_color(case,x,y,levels,pattern),f"LDR/depth/sampler pixel({x},{y}) differs in {name}: {codes}")
        reports.append(dict(name=name,rgba32f_sha256=hashlib.sha256(raw).hexdigest(),pixels=WIDTH*HEIGHT))
    angle=0.
    for vertex,values in enumerate(captured):
        need(all(v is not None for v in values),"missing source attribute")
        a=values[6:9];b=expected[vertex][6:9];cross=(a[1]*b[2]-a[2]*b[1],a[2]*b[0]-a[0]*b[2],a[0]*b[1]-a[1]*b[0])
        angle=max(angle,math.atan2(math.sqrt(sum(v*v for v in cross)),sum(x*y for x,y in zip(a,b,strict=True))))
    need(angle+math.sqrt(3)/2**22<=1e-4,"unit-normal angular error exceeds declared margin")
    return dict(status="pass",scope="seven native diagnostic frames; no original-demo or physical playback claim",
                observation="instrumented vertex-shader transport of shared source computation",
                diagnostic_primitives=258,diagnostic_indices=774,vertices=258,
                frames=reports,maximum_attribute_absolute_error=dict(zip(ATTRIBUTE_NAMES,maximum,strict=True)),
                encoder_absolute_interval_radius=dict(zip(ATTRIBUTE_NAMES,(1/s for s in SCALES),strict=True)),
                maximum_normal_angle_radians=angle)


if __name__=="__main__":
    import argparse
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source",type=Path,required=True)
    parser.add_argument("--output",type=Path,required=True)
    parser.add_argument("--dxc",required=True)
    args=parser.parse_args()
    manifest=build(args.source,args.output,dxc=args.dxc)
    print(json.dumps({"manifest":str(manifest),"diagnostic_frames":7,"rendered":False}))
