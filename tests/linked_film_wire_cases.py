"""Neutral NWP section ceilings with real NFS records, without a renderer.

Three one-object scenes vary only their finite material/field tables. This
isolates the actual encoded PARM boundary without production geometry, shader
compilation, huge object preparation or a native device.
"""
from dataclasses import replace
from hashlib import sha256
import struct

import audio_song
import film_scene_table as scene
import nw20_whole_film as whole
import nwp_package as wire
from test_nw03_package_contract import make_dxil_container


def scene_bytes(materials=1, fields=1):
    identity=(1.,0.,0.,0.,0.,1.,0.,0.,0.,0.,1.,0.,0.,0.,0.,1.)
    obj=scene.OBJECT.pack(scene.NONE,0,0,0,0,0,0,0,0,1,1,1,0,0,0,0,0,0,scene.NONE,*identity)
    field=scene.FIELD.pack(-1,-1,-1,1,1,1,.95)*fields
    colors=scene.MATERIAL.pack(.25,.5,.75,0,0,0,.5,0,.5)*materials
    branch=scene.BRANCH.pack(-1,-1,-1,1,1,1,1,0)
    shot=scene.SHOT.pack(0,30,0,0,0,0,-4,0,0,0,0,1,0,60,16/9,.125,16,0,0,0,0)
    tables=(obj,field,colors,branch,b"",b"",b"",b"",b"",shot,b"",b"",b"",b"")
    offsets=[];cursor=scene.HEADER.size
    for data in tables:
        offsets.append(cursor);cursor+=len(data)
    header=scene.HEADER.pack(0x3153464e,1,1,fields,materials,1,0,*offsets[:5],
        *(v for offset,count in zip(offsets[5:],(0,0,0,0,1,0,0,0,0),strict=True) for v in (offset,count)))
    return header+b"".join(tables)


def boundary_model(size):
    """Complete valid model with exactly size encoded parameter bytes."""
    atlas=whole.ATLAS_HEADER.pack(whole.ATLAS_MAGIC,0,30,30,0,1920,1080)
    base=[whole.param(1,"time","uint",bytes(4),"frame"),
          whole.param(2,"nw05.present.width","uint",struct.pack("<I",1920)),
          whole.param(3,"nw05.present.height","uint",struct.pack("<I",1080)),
          whole.param(4,"nw13.film.duration_ticks","uint",struct.pack("<I",30)),
          whole.param(8,"nw.buffer.init.8","film_overlay_v1",atlas)]
    # A legitimate numeric resource ID makes the UTF-8 envelope cost divisible
    # by four. No unexplained padding or arbitrary record name is admitted.
    small=scene_bytes()
    for first in (16,100,1000,10000):
        ids=(first,17,18)
        params=base+[whole.param(rid,f"nw.buffer.init.{rid}","film_scene_v1",small) for rid in ids]
        remainder=size-wire.parameter_section_bytes(params)
        if remainder>=0 and remainder%4==0:
            break
    else:
        raise AssertionError("boundary cannot use the declared NFS record widths")
    extra_fields=next(n for n in range(9) if remainder>=28*n and (remainder-28*n)%36==0)
    extra_materials=(remainder-28*extra_fields)//36
    params=base+[whole.param(rid,f"nw.buffer.init.{rid}","film_scene_v1",
                scene_bytes(1+extra_materials//3+int(i<extra_materials%3),1+(extra_fields if i==0 else 0)))
                for i,rid in enumerate(ids)]
    assert wire.parameter_section_bytes(params)==size
    assert all(len(p.value)<=wire.MAX_BLOB_BYTES for p in params)
    prepared,groups=scene.prepared_layout(1,0,False)
    resources=[whole.gpu_buffer(1,"params","DXGI_FORMAT_R32G32B32A32_FLOAT","cbv",64),
               whole.gpu_buffer(2,"output","DXGI_FORMAT_R32_UINT","uav",16*1920*1080),
               whole.gpu_buffer(7,"film_prepared","DXGI_FORMAT_R32_UINT","uav",prepared,1),
               whole.gpu_buffer(8,"input","DXGI_FORMAT_R32_UINT","srv",len(atlas)),
               *(whole.gpu_buffer(p.parameter_id,"input","DXGI_FORMAT_R32_UINT","srv",len(p.value)) for p in params[5:])]
    roots=[wire.RootSignatureRecord(1,whole.FAMILY,"compute.math_noise.v1",7,
           wire.make_root_signature_blob(whole.FAMILY,whole.BINDINGS),whole.BINDINGS)]
    shaders=[wire.ShaderRecord(i,name,"cs_6_0",make_dxil_container(),1,whole.FAMILY,8,8,1)
             for i,name in enumerate(("FilmPrepare","FilmRefit","CSMain","FilmCompose"),1)]
    init=[whole.ins("init.create_resource",("resource_ref",r.resource_id)) for r in resources]
    init.append(whole.ins("init.create_root_signature",("root_signature_ref",1)))
    init.extend(whole.ins("init.upload_resource",("resource_ref",r.resource_id)) for r in resources if r.resource_id not in (2,7))
    init.extend(whole.ins("init.create_pipeline",("shader_ref",s.shader_id),("root_signature_ref",1)) for s in shaders)
    frame=[]
    for i,rid in enumerate(ids):
        frame.extend([whole.select(i*10,(i+1)*10,0),whole.ins("frame.set_timeline",("u32",1),("u64",0)),
            whole.root(),whole.constants(),whole.table(1,2),whole.table(2,rid),whole.table(3,7),whole.barrier(7),
            whole.dispatch(groups,1),whole.barrier(7),whole.dispatch((1,1,1),2),whole.barrier(7),
            whole.dispatch((240,135,1),3),whole.ins("frame.global_clock"),whole.root(),whole.constants(),
            whole.table(1,2),whole.table(2,8),whole.barrier(2),whole.dispatch((240,135,1),4),
            whole.ins("frame.present",("resource_ref",2))])
    cap=wire.CapabilityRecord(**wire.derive_capability_requirements(resources,init,frame,shaders,roots),
        compiler_fingerprint="sha256:v1:"+sha256(b"neutral linked section ceiling").hexdigest(),
        emitted_shader_targets=("cs_6_0",),required_init_instructions=tuple(sorted({op.opcode for op in init})),
        required_frame_instructions=tuple(sorted({op.opcode for op in frame})))
    cap=replace(cap,profile_fingerprint=cap.computed_profile_fingerprint())
    score=audio_song.compile_song(dict(version=1,duration_ticks=30,
        events=[dict(tick=0,duration=30,frequency_millihz=440000,gain=1)]))
    return wire.NwpPackage(capability=cap,resources=resources,initialization=init,frame=frame,parameters=params,
        shaders=shaders,root_signatures=roots,audio_song=score,flags=wire.linked_film_flags(params))


def replace_section(data,name,payload):
    """Rebuild only the canonical directory/extent/checksum of a hostile file."""
    rows=[]
    for i in range(struct.unpack_from("<I",data,40)[0]):
        fourcc,flags,count,offset,size,reserved=struct.unpack_from("<4sIIQQI",data,64+32*i)
        rows.append((fourcc,flags,count,payload if fourcc.decode()==name else data[offset:offset+size],reserved))
    head=bytearray(data[:64]);cursor=64+32*len(rows);directory=bytearray();body=bytearray()
    for fourcc,flags,count,blob,reserved in rows:
        directory.extend(struct.pack("<4sIIQQI",fourcc,flags,count,cursor,len(blob),reserved))
        cursor+=len(blob);body.extend(blob)
    struct.pack_into("<Q",head,32,cursor+32);struct.pack_into("<Q",head,48,cursor)
    result=head+directory+body
    return bytes(result)+sha256(result).digest()


def header(data,minor,flags):
    result=bytearray(data);struct.pack_into("<H",result,10,minor);struct.pack_into("<I",result,16,flags)
    result[-32:]=sha256(result[:-32]).digest()
    return bytes(result)


def wire_cases():
    legacy_model=boundary_model(wire.MAX_SECTION_BYTES)
    legacy=wire.encode_package(legacy_model)
    assert legacy_model.version_minor==2
    yield "linked-legacy-16MiB",legacy,None
    yield "linked-legacy-over",replace_section(legacy,"PARM",wire._encode_parameters(legacy_model.parameters)+b"\0"),"package_decode_limit"
    large_model=boundary_model(wire.MAX_LINKED_FILM_PARAMETER_BYTES)
    large=wire.encode_package(large_model)
    assert large_model.version_minor==3 and large_model.flags==12
    import nw10_compact as compact
    delivery=compact.encode_compact(large)
    valid,report=compact.validate_compact(delivery.bytes)
    assert valid,report
    assert compact.decode_compact(delivery.bytes)==large
    yield "linked-24MiB",large,None
    yield "linked-caller-16MiB",large,"package_decode_limit@16777216"
    yield "linked-caller-8MiB",large,"package_decode_limit@8388608"
    yield "linked-24MiB-legacy",header(large,2,4),"package_decode_limit"
    over=replace_section(large,"PARM",wire._encode_parameters(large_model.parameters)+b"\0")
    yield "linked-over",over,"package_decode_limit"
    yield "linked-caller-cannot-lift-format",over,"package_decode_limit@67108864"
    yield "linked-other-section",replace_section(legacy,"SHDR",bytes(wire.MAX_SECTION_BYTES+1)),"package_decode_limit"
    yield "linked-without-feature",header(legacy,3,12),"package_linked_film_extension_mismatch"
    yield "linked-stateful-bit",header(legacy,3,14),"package_linked_film_extension_mismatch"
    yield "linked-missing-audio-bit",header(legacy,3,8),"package_linked_film_extension_mismatch"

