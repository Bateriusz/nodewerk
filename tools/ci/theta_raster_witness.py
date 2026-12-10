"""Real source, in-place reload, cold edited and isolated diagnostic frames.

All four use the same stock PackagePlayer. The diagnostic redirects only selected
triangles, exposes real generated attributes and defines the three flat title
inputs for the numeric control. It does not enter the ordinary release ZIP.
"""
from copy import deepcopy
from dataclasses import replace
import hashlib
import json
from pathlib import Path
import struct
import sys
import time

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/"tools"))
import nw03_compiler as compiler
import nw06_multipart_surface as surface
import nw06_raster as raster
import nwp_package as nwp
import theta_raster_reference as reference

WIDTH,HEIGHT=320,180
TICK=146086  # first sampled beat 23
GROUPS=((0,8,128,777),(0,128,777,2053))
SPECIAL=(256,80)
CHECK_X=(270,271,272)


def need(condition,message):
    if not condition:raise ValueError("Theta raster witness: "+message)


def sub(source,old,new):
    need(source.count(old)==1,"source marker is no longer unique: "+old)
    return source.replace(old,new)


def control_scene(document):
    doc=deepcopy(document)
    recipe=dict(width=2,height=2,branches=[dict(rectangles=[[.5,.5,0,0,1,1,1,0]],transforms=[])],
                blur=[0,0],transforms=[])
    for node in ("neutral_theta","neutral_fr","checker"):
        doc.nodes[node].params["recipe"]=[json.dumps(recipe,separators=(",",":"))]
    render=doc.nodes["raster"]
    layers=json.loads(render.params["layers"][0])
    for layer,gain in zip(layers,(153/255,77/255),strict=True):
        layer.update(center_size=[.5,.5,1,1],gain=[[0,gain],[1000000,gain]])
    render.params["layers"]=[json.dumps(layers,separators=(",",":"))]
    render.params["checker_motion"]=["[0,0,0,0]"]
    return doc


def mesh_probe(source,scene):
    nv,ni=scene.band_counts
    sets=[]
    for part,ids in enumerate(GROUPS):
        bases=(*ids,192)
        cases="".join(f"case {j}:b={i};break;" for j,i in enumerate(bases))
        sets.append(f"""if(id>={part*ni}u&&id<{(part+1)*ni}u){{
            uint j=id-{part*ni}u,b=0;switch(j/3){{{cases}}}
            Indices[id]={part*nv}u+b+(j<{len(bases)*3}u?j%3:0);
        }}""")
    # Keep one visible forward-facing flash triangle for the single instance.
    code=''.join(sets)+f"""if(id>={2*ni}u&&id<{2*ni+6}u)Indices[id]={2*nv}u+(id<{2*ni+3}u?id-{2*ni}u:0);
    """
    s=sub(source,f"if(id>={2*nv+4}u)return;",code+f"if(id>={2*nv+4}u)return;")
    return sub(s,"normal=float3(0,0,-1);",
               "normal=.5*(asfloat(uint3(Bounds[0],Bounds[1],Bounds[2]))+asfloat(uint3(Bounds[3],Bounds[4],Bounds[5])));")


def varying(source):
    return sub(source,surface.VARY,'''struct Vary{float4 pos:SV_Position;float2 uv:TEXCOORD0;
        nointerpolation float3 local:TEXCOORD1;nointerpolation float3 world:TEXCOORD2;
        nointerpolation float2 authoredUV:TEXCOORD3;nointerpolation float3 normal:TEXCOORD4;
        nointerpolation uint group:TEXCOORD5;};\n''')


def vertex_probe(source,scene,part):
    nv,_=scene.band_counts
    source=varying(source)
    source=sub(source,"uint id:SV_InstanceID;","uint id:SV_InstanceID;uint vertex:SV_VertexID;")
    source=sub(source,"precise float scale=ScaleRoot","float3 afterInstance=world;precise float scale=ScaleRoot")
    cases=[]
    if part<2:
        for j,base in enumerate(GROUPS[part]):
            cases.append(f"if(localID>={base}u&&localID<{base+3}u){{group={part*4+j}u;corner=localID-{base}u;}}")
        cases.append("if(localID>=192u&&localID<195u){group=8u;corner=localID-192u;}")
    else:cases.append("group=8u;corner=min(localID,2u);")
    return sub(source,"return outv;",f"""uint localID=input.vertex-{part*nv}u,group=99u,corner=0;
    {''.join(cases)}
    uint2 origin=group==8u?uint2(256,80):uint2(8u+32u*group,8);
    float size=group==8u?56.0:28.0;
    float2 pos=float2(origin)+(corner==1u?float2(size,0):corner==2u?float2(0,size):float2(0,0));
    outv.pos=float4(pos.x/{WIDTH/2}-1.0,1.0-pos.y/{HEIGHT/2},{(.25,.5,.75)[part]},1);
    if(input.id!={(0,25,0)[part]}u||group==99u)outv.pos=float4(-2,-2,0,1);
    outv.local=input.position;outv.world=afterInstance;outv.authoredUV=input.uv;outv.normal=input.normal;
    outv.group=group;return outv;""")


def pixel_probe(part):
    return varying(surface.VARY)+f"""float4 RasterPS(Vary input):SV_Target{{
    uint2 p=uint2(input.pos.xy);
    if(input.group==8&&p.y==84&&p.x>=270&&p.x<=272)return float4({(51,77,76)[part]}.0/255.0,{(51,77,76)[part]}.0/255.0,{(51,77,76)[part]}.0/255.0,1);
    if(input.group==8&&{part}!=2)discard;
    uint2 origin=input.group==8?uint2(256,80):uint2(8+32*input.group,8);
    uint lane=p.x-origin.x;
    if(p.y!=origin.y+1||lane>=11)discard;
    float fields[11]={{input.local.x,input.local.y,input.local.z,input.authoredUV.x,input.authoredUV.y,
       input.world.x,input.world.y,input.world.z,input.normal.x,input.normal.y,input.normal.z}};
    uint code=uint(round((fields[lane]+512.0)*8192.0));
    return float4(float3(uint3(code,code>>8,code>>16)&255u)/255.0,1);
}}
"""


def output_probe(scene):
    ordinary=surface.output(scene)
    reverse=surface.output(replace(scene,layers=tuple(reversed(scene.layers))))
    def rows(src):
        start=src.index("float beat=Beat(tick);")+len("float beat=Beat(tick);")
        return src[start:src.index("Output.Store4",start)]
    # Swap the names back to the masks' event identities in the second
    # source-generated body. Only row order changes at the adjacent pixels.
    swapped=rows(reverse).replace("Gain0(tick)","TEMP(tick)").replace("Gain1(tick)","Gain0(tick)").replace("TEMP(tick)","Gain1(tick)")
    return sub(ordinary,rows(ordinary),f"if(all(pixel==uint2(271,84))){{{rows(ordinary)}}}else if(all(pixel==uint2(272,84))){{{swapped}}}\n")


def build_diagnostic(doc,original,folder,dxc,allow_unpinned=False):
    """Reuse unchanged genuine DXIL from the ordinary package by HLSL key."""
    source_program=raster.lower_program(doc)
    need(len(original.shaders)==len(source_program.shaders),"source package role count differs")
    source_by_hash={(role.generated.hlsl_sha256,role.generated.entry_point,role.generated.target):record.blob
                    for role,record in zip(source_program.shaders,original.shaders,strict=True)}
    diagnostic=control_scene(doc)
    scene=raster.read(diagnostic)
    program=raster.lower_program(diagnostic)
    need((scene.width,scene.height)==(WIDTH,HEIGHT),"unexpected diagnostic size")
    version=original.capability.toolchain_dxc_version
    records=[];rows=[];hashes=[];parts={"RasterVS":0,"RasterPS":0}
    def compile_role(shader):
        cache_key=(shader.hlsl_sha256,shader.entry_point,shader.target)
        if cache_key not in source_by_hash:
            binary=compiler.compile_generated_shader(shader,folder/"dxc"/(shader.hlsl_sha256+".dxil"),
                dxc_executable=dxc,optimization="O2",allow_unpinned_dxc=allow_unpinned)
            need(binary["measured_dxc_version"]==version,"diagnostic/source DXC identities differ")
            source_by_hash[cache_key]=binary["blob"]
        return source_by_hash[cache_key]
    for r in program.shaders:
        gen=r.generated
        blob=compile_role(gen)
        rows.append(dict(shader_id=r.shader_id,entry_point=gen.entry_point,target=gen.target,family=gen.family,
                         hlsl_sha256=gen.hlsl_sha256,blob=blob,measured_dxc_version=version))
        src=gen.hlsl
        if gen.entry_point=="RasterMeshCS":src=mesh_probe(src,scene)
        elif gen.entry_point in parts:
            part=parts[gen.entry_point];parts[gen.entry_point]+=1
            src=vertex_probe(src,scene,part) if gen.entry_point=="RasterVS" else pixel_probe(part)
        elif gen.entry_point=="RasterOutputCS":src=output_probe(scene)
        measured=replace(gen,hlsl=src)
        records.append(nwp.ShaderRecord(r.shader_id,gen.entry_point,gen.target,compile_role(measured),r.root_signature_id,
                                        gen.family,*gen.thread_group))
        hashes.append(measured.hlsl_sha256)
    base=raster.build_package(diagnostic,rows,(WIDTH,HEIGHT),semantic_digest=diagnostic.semantic_digest(),allow_test_payloads=allow_unpinned)
    fingerprint={"diagnostic":"multipart attributes and order","source":doc.semantic_digest(),"tick":TICK,"hlsl":hashes}
    cap=replace(base.capability,compiler_fingerprint="sha256:v1:"+hashlib.sha256(nwp.canonical_json_bytes(fingerprint)).hexdigest())
    cap=replace(cap,profile_fingerprint=cap.computed_profile_fingerprint())
    payload=nwp.encode_package(replace(base,capability=cap,shaders=records))
    nwp.decode_package(payload,allow_dev=allow_unpinned)
    destination=folder/"attributes-and-order.nwp";destination.write_bytes(payload)
    return destination


def readings(raw):
    need(len(raw)==WIDTH*HEIGHT*16,"incomplete diagnostic frame")
    def rgb(x,y):
        rgba=struct.unpack_from("<4f",raw,16*(x+WIDTH*y))
        need(rgba[3]==1 and all(0<=c<=1 for c in rgba[:3]),"invalid diagnostic pixel")
        return tuple(round(c*255) for c in rgba[:3])
    def number(x,y):
        red,green,blue=rgb(x,y)
        return (red+256*green+65536*blue)/8192-512
    samples=[]
    for part,ids in enumerate(GROUPS):
        for j,index in enumerate(ids):
            pos,uv,_=reference.vertex(part,index)
            cs,sn,z=reference.instance(25 if part else 0)
            scale=(cs*cs+sn*sn)**.5
            inst=(cs*pos[0]-sn*pos[1],sn*pos[0]+cs*pos[1],scale*pos[2]+z)
            expected=(*pos,*uv,*inst,*reference.normal(part,index))
            measured=[number(8+32*(4*part+j)+k,9) for k in range(11)]
            need(all(abs(a-b)<=.006 for a,b in zip(measured,expected)),f"generated vertex/UV/instance/normal mismatch at {part}/{index}: {measured} vs {expected}")
            samples.append(measured)
    flash=[number(256+k,81) for k in range(11)]
    expected=(-128,128,11.75,1,1,-128,128,11.75,*reference.center())
    need(all(abs(a-b)<=.002 for a,b in zip(flash,expected)),f"flash UV or computed pair bounds mismatch: {flash}")
    codes=[rgb(x,84) for x in CHECK_X]
    need(codes==[(204,)*3,(178,)*3,(255,)*3],f"additive no-write or ordered RGB control differs: {codes}")
    return dict(vertices_and_instances=samples,flash_and_actual_bounds_center=flash,base_order_reverse=codes)


def height_edit(raw):
    old=b"0.5270000100135803"
    need(raw.count(old)==1,"height affine translation marker differs")
    return raw.replace(old,b"0.530",1)


def check_height_edit(original,edited):
    """The source edit changes DXIL in exactly one scratch-dependent INIT role."""
    need(original.resources==edited.resources and original.parameters==edited.parameters and
         original.root_signatures==edited.root_signatures and original.initialization==edited.initialization and
         original.frame==edited.frame and len(original.shaders)==len(edited.shaders),
         "height edit must preserve the allocation, immutable table and dispatch program")
    changed=[]
    for before,after in zip(original.shaders,edited.shaders,strict=True):
        need(replace(after,blob=before.blob)==before,"height edit changed shader binding metadata")
        if after.blob!=before.blob:
            changed.append((after.shader_id,after.entry_point))
    need(changed==[(6,"RasterFilterCS")],"height edit must replace the actual affine shader")
    dispatches=sum(op.opcode=="init.dispatch" for op in edited.initialization)
    need(dispatches>6,"missing multipart initialization")
    return dispatches


def check_reload_pixels(before,reloaded,cold):
    need(before!=cold,"height edit produced the original presented image")
    need(reloaded==cold,"in-place edited reload differs from cold edited load")


def eligible_reader(receipt_path,revision,tree,dxc):
    import bunt_raster_native as host
    info=json.loads(receipt_path.read_bytes())
    # build_reader checks the fresh CMake build and the active compiler, linker
    # and Ninja before execute records the executable and enters offline-packages.
    need(info.get("format")=="nodewerk.bunt-raster-native" and info.get("version")==1 and
         info.get("revision")==revision and info.get("tree")==tree,"reader provenance differs from checkout")
    need(info.get("phase") in ("offline-packages","native-capture","independent-witness","complete") and
         info.get("status") in ("stopped","passed"),"shared reader build did not complete")
    reader=Path(info["reader"]["path"])
    need(host.digest(reader)==info["reader"]["sha256"] and info["reader"]["observer"]=="PackagePlayer.readbackPresentedOutput",
         "reader observer or bytes differ")
    tools_file=receipt_path.parent/"toolchain.json"
    need(host.digest(tools_file)==info["toolchain_sha256"],"reader toolchain receipt changed")
    tooling=json.loads(tools_file.read_bytes())
    need(host.digest(receipt_path.parent/"bootstrap-provenance.json")==tooling["bootstrap_sha256"],
         "reader bootstrap provenance changed")
    need(host.digest(dxc)==tooling["files"]["dxc.exe"]["sha256"],"offline compiler differs from the reader toolchain")
    return reader,info


def run(args,receipt):
    import bunt_raster_native as host
    from bunt_film_native import derive_png
    import tempfile
    import shutil
    need(sys.platform=="win32","requires the Windows D3D12 observer")
    revision=host.git(ROOT,"rev-parse","HEAD")
    tree=host.git(ROOT,"rev-parse","HEAD^{tree}")
    need(args.revision==revision,"requested revision differs from checkout")
    reader,info=eligible_reader(args.reader_receipt,revision,tree,args.dxc)
    source=ROOT/"samples/theta/wormhole.nwgraph"
    need(not host.git(ROOT,"diff","--name-only","HEAD","--","tools","src","samples/theta/wormhole.nwgraph"),
         "worktree differs from the qualified source")
    if "adapter" in info:
        receipt["adapter"]=info["adapter"]
    receipt.update(revision=revision,tree=tree,shared_raster_status=info["status"],reader_sha256=host.digest(reader),
                   dxc_sha256=host.digest(args.dxc),parent_source_sha256=host.digest(source))
    raw=source.read_bytes()
    for key,old,new in (("width",1920,WIDTH),("height",1080,HEIGHT)):
        a=f"setting nw06_output_{key} {old}".encode()
        need(raw.count(a)==1,"source extent marker differs")
        raw=raw.replace(a,f"setting nw06_output_{key} {new}".encode())
    reduced=args.out/"wormhole-320x180.nwgraph";reduced.write_bytes(raw)
    receipt.update(source_sha256=host.digest(reduced),phase="ordinary compile")
    def compile_source(graph):
        output=graph.with_suffix(".nwp")
        host.command([sys.executable,ROOT/"tools/nodewerkc.py","compile-package",graph,output,"--dxc",args.dxc],
                     cwd=ROOT,log=args.out/(graph.stem+"-compile.log"),timeout=180)
        return output,nwp.decode_package(output.read_bytes(),allow_dev=False)
    package,original=compile_source(reduced)
    altered=args.out/"wormhole-height-edit.nwgraph"
    altered.write_bytes(height_edit(raw))
    edited,edited_model=compile_source(altered)
    dispatches=check_height_edit(original,edited_model)
    doc=compiler.load_graph(reduced)
    receipt.update(ordinary_sha256=host.digest(package),edited_source_sha256=host.digest(altered),
                   edited_package_sha256=host.digest(edited),expected_reload_dispatches=dispatches,
                   phase="ordinary and in-place edited frames")
    deadline=time.monotonic()+360
    def capture(path,name,*,reload_after_first=None):
        folder=args.out/name
        ticks=(TICK,TICK) if reload_after_first else (TICK,)
        host.capture_session(reader,path,ticks,folder,receipt,deadline,extent=(WIDTH,HEIGHT),frame_budget=4,
                             reload_after_first=reload_after_first)
        return folder/f"tick_{TICK}.rgba32f"
    reloaded=capture(package,"source",reload_after_first=(edited,dispatches))
    frame=reloaded.with_name("before-edit.rgba32f")
    receipt["phase"]="cold edited comparison"
    cold=capture(edited,"cold-edit")
    check_reload_pixels(frame.read_bytes(),reloaded.read_bytes(),cold.read_bytes())
    receipt["edited_comparison"]={"bytes_compared":cold.stat().st_size,"cold_sha256":host.digest(cold),
                                  "reloaded_sha256":host.digest(reloaded),"original_sha256":host.digest(frame)}
    rgb=tuple(struct.iter_unpack("<4f",frame.read_bytes()))
    colored=sum(max(p[:3])-min(p[:3])>1/255 for p in rgb)
    need(colored>20 and len(set(rgb))>25,"ordinary source did not produce colored band detail")
    receipt["source_colored_pixels"]=colored
    receipt["source_image"]=derive_png(frame,args.out/"wormhole.png",width=WIDTH,height=HEIGHT)
    receipt["phase"]="diagnostic compile"
    with tempfile.TemporaryDirectory(prefix="theta-diag-") as temp:
        variant=build_diagnostic(doc,original,Path(temp),args.dxc)
        saved=args.out/variant.name
        shutil.copyfile(variant,saved)
        receipt["diagnostic_sha256"]=host.digest(saved)
        receipt["phase"]="diagnostic native frame"
        observed=capture(saved,"diagnostic")
    receipt["controls"]=readings(observed.read_bytes())
    need(receipt["frames_submitted"]==receipt["frames_captured"]==4,"incomplete four-frame capture")
    receipt["phase"]="complete"


def main():
    import argparse
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reader-receipt",type=Path,required=True)
    parser.add_argument("--revision",required=True)
    parser.add_argument("--dxc",type=Path,required=True)
    parser.add_argument("--out",type=Path,required=True)
    args=parser.parse_args()
    args.out.mkdir(parents=True,exist_ok=False)
    receipt=dict(format="nodewerk.multipart-raster-witness.v1",extent=[WIDTH,HEIGHT],tick=TICK,frame_budget=4,
                 phase="reader eligibility",sessions=[],frames_submitted=0,frames_captured=0,status="stopped")
    try:
        run(args,receipt)
        receipt["status"]="passed"
    except Exception as exc:
        receipt["reason"]=str(exc)
    finally:
        (args.out/"receipt.json").write_text(json.dumps(receipt,indent=2,sort_keys=True)+"\n",encoding="utf-8")
    print(json.dumps({k:receipt.get(k) for k in ("status","phase","reason","frames_submitted","frames_captured")}))
    return int(receipt["status"]!="passed")


if __name__=="__main__":
    raise SystemExit(main())
