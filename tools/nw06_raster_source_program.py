"""Lower source draw owners into an ordinary owned raster leaf and fixed post branch."""

from dataclasses import replace
import struct

import nw03_compiler as compiler
import nw06_raster_contract as contract
import nw06_raster_generated as generated
import nw06_raster_shaders as shaders
import nw06_raster_source_surface as surface
import nw06_raster_spatial as spatial
import nwp_package as nwp
import nwp_raster_cage as cage_wire
import nwp_raster_source as wire
from nw06_export import _root_signature
from nw06_raster import RasterLeafProgram, RasterShader, fail, mip_layout, vector


def _ins(opcode, *operands):
    return nwp.Instruction(opcode, tuple(nwp.InstructionOperand(kind, value) for kind, value in operands))


def _descriptor(phase, index, resource, *, graphics=False):
    opcode = ".set_graphics_descriptor_table" if graphics else ".set_descriptor_table"
    return _ins(phase + opcode, ("u32", index), ("string", "cbv_srv_uav"),
                ("resource_ref", resource))


def _buffer(rid, name, size, slot, usage="uav_srv", family=contract.INIT_FAMILY, kind="DXGI_FORMAT_R32_UINT"):
    return nwp.ResourceDescriptor(rid, name, "buffer", kind, usage, family, slot, 0, size_bytes=size)


def _texture(rid, name, width, height, usage, family, slot=0, kind="DXGI_FORMAT_R8G8B8A8_UNORM"):
    return nwp.ResourceDescriptor(rid, name, "texture2d", kind, usage, family, slot, 0,
                                  width=width, height=height, size_bytes=4*width*height)


def _parameter(rid, kind, value):
    return nwp.ParameterRecord(rid, f"nw.buffer.init.{rid}", kind, "initialization", len(value)//4, value)


def _arguments(slice_id, first_row):
    row = 4 + 16 * first_row
    return shaders._HEADER + f"""
Buffer<uint> Parts:register(t8);
RWBuffer<uint> Args:register(u{wire.ARGUMENT_SLOT+slice_id});
""" + shaders._THREAD + f"""
void RasterArgumentsCS(uint3 id:SV_DispatchThreadID){{
    uint i=id.x;
    if(i<5u)Args[i]=i==0u?Parts[{row+5}u]:i==1u?Parts[{row+10}u]:
        i==2u?Parts[{row+4}u]:i==3u?Parts[{row+6}u]:0u;
}}
"""


def lower(scene, document, extent):
    if extent is not None:
        width, height = vector(extent, 2, 2, 8192, "output extent", True)
        scene = replace(scene, width=width, height=height)
    if min(scene.viewport[2:]) < 1:
        fail("viewport", "aspect produces an empty viewport")
    w,h=scene.width,scene.height
    sw,sh=spatial.SOURCE_EXTENT
    pw,ph=spatial.SOURCE_POOL
    resources=[_buffer(1,"params",compiler.PARAMETER_BUFFER_BYTES,0,"cbv",compiler.PASS_FAMILY,"DXGI_FORMAT_R32G32B32A32_FLOAT"),
               _buffer(2,"output",16*w*h,0,"uav",compiler.PASS_FAMILY),
               _texture(20,"color",sw,sh,"rtv_srv",contract.SURFACE_FAMILY),
               _texture(21,"depth",sw,sh,"dsv",contract.SURFACE_FAMILY,kind="DXGI_FORMAT_D32_FLOAT"),
               _texture(22,"spatial_a",pw,ph,"uav_srv",contract.SPATIAL_FAMILY),
               _texture(23,"spatial_b",pw,ph,"uav_srv",contract.SPATIAL_FAMILY,1),
               _buffer(24,"parts",16+64*len(wire.DRAW_LAYOUT),8,"srv")]
    settings=compiler.normalise_nw06_settings(document.settings)
    metadata=(('time',0,'frame'),('nw05.present.width',w,'initialization'),('nw05.present.height',h,'initialization'),
              ('nw06.timeline.ticks_per_second',48000,'frame'),('nw06.timeline.duration_ticks',scene.duration,'frame'),
              ('nw06.timeline.frame_step_numerator',int(settings['nw06_frame_step_numerator']),'frame'),
              ('nw06.timeline.frame_step_denominator',int(settings['nw06_frame_step_denominator']),'frame'),
              ('nw06.timeline.stateless_scene',1,'frame'))
    parameters=[nwp.ParameterRecord(i+1, name, "uint", phase, 1, struct.pack("<I", value))
                for i,(name,value,phase) in enumerate(metadata)]
    roots, roles, dispatches, pipelines, frame = [], [], [], [], []

    def root(family, bindings, version=1, *, graphics=False):
        rid=len(roots)+1
        record=_root_signature(rid,family,tuple((name,usage,slot,0,i) for i,(name,usage,slot) in enumerate(bindings)),
                               constant_dwords={"time":1},flags=int(graphics))
        roots.append(replace(record,convention=f"{family}.v{version}"))
        return rid

    def role(root_id,entry,target,family,source,group=(64,1,1)):
        sid=len(roles)+1
        generated_shader=compiler.GeneratedShader(specialization_id=f"{scene.node_id}.raster.{sid}",entry_point=entry,target=target,
            family=family,hlsl=source,source_map=(),root_expression=scene.node_id,root_node_ids=scene.source_nodes,
            thread_group=group,execution_root=scene.node_id,execution_order=sid-1,unfused=True)
        roles.append(RasterShader(sid,root_id,generated_shader))
        return sid

    def generate(bindings, entry, source, count, root_id=None):
        if root_id is None:
            root_id=root(contract.INIT_FAMILY,[(name,"srv" if rid==24 else "uav",slot) for name,slot,rid in bindings],wire.ROOT_VERSION)
        sid=role(root_id,entry,"cs_6_0",contract.INIT_FAMILY,source)
        dispatches.append(_ins("init.set_root_signature",("root_signature_ref",root_id)))
        dispatches.extend(_descriptor("init",i,rid) for i,(_,_,rid) in enumerate(bindings))
        dispatches.append(_ins("init.dispatch",("u32",(count+63)//64),("u32",1),("u32",1),("shader_ref",sid)))
        return root_id

    mesh_ids, mesh_counts = [], []
    for i, proto in enumerate(scene.prototypes[:2]):
        vertex,index=60+2*i,61+2*i
        mesh_ids.append((vertex,index)); mesh_counts.append((proto.vertices,proto.index_count))
        for rid,name,slot,kind,data,fmt in ((vertex,cage_wire.VERTEX_NAME,cage_wire.VERTEX_SLOT,cage_wire.VERTEX_TYPE,proto.vertex_bytes,"DXGI_FORMAT_R32G32B32A32_FLOAT"),
                                           (index,cage_wire.INDEX_NAME,cage_wire.INDEX_SLOT,cage_wire.INDEX_TYPE,proto.index_bytes,"DXGI_FORMAT_R32_UINT")):
            resources.append(_buffer(rid, name, len(data), slot, "srv", kind=fmt))
            parameters.append(_parameter(rid, kind, data))
    for i, box in enumerate(scene.prototypes[2:]):
        first=100+10*i
        levels=tuple((f"position{j}",generated.POSITION_SLOTS[j],first+j) for j in range(len(box.levels)))
        vs,ix=("vertices",3,first+4),("indices",4,first+5)
        mesh_ids.append((vs[2],ix[2])); mesh_counts.append((len(box.vertices),len(box.indices)))
        resources.extend(_buffer(rid,name,12*len(level.positions),slot)
                         for (name,slot,rid),level in zip(levels,box.levels,strict=True))
        resources.extend((_buffer(vs[2],vs[0],32*len(box.vertices),vs[1],"uav",kind="DXGI_FORMAT_R32G32B32A32_FLOAT"),
                          _buffer(ix[2],ix[0],4*len(box.indices),ix[1],"uav")))
        generate(levels[:1],"RasterSeedCS",shaders.seed(box),len(box.grid))
        for level in range(1,len(levels)):
            generate(levels[level-1:level+1],"RasterSubdivideCS",
                     shaders.subdivide(box,level,slots=generated.POSITION_SLOTS),len(box.levels[level].positions))
        generate((levels[-1],vs,ix),"RasterMeshCS",shaders.final_mesh(box,position_slot=levels[-1][1],
                 mapped_vertices=box.vertices,mapped_indices=box.indices,zero_normals=box.normals=="zero"),
                 max(len(box.vertices),len(box.indices)))
    for i, bank in enumerate(scene.banks):
        rid, slot, name=30+i,wire.BANK_SLOT+i,f"instance_bank{i}"
        resources.append(_buffer(rid,name,80*bank.count,slot))
        generate(((name,slot,rid),),"RasterInstanceBankCS",generated.instance_hlsl(bank,slot),bank.count)
    for slice_id, first_row in enumerate(wire.FIRST_ROWS):
        rid,slot,name=40+slice_id,wire.ARGUMENT_SLOT+slice_id,f"draw_args{slice_id}"
        resources.append(_buffer(rid,name,20,slot,"uav"))
        generate((("parts",8,24),(name,slot,rid)),"RasterArgumentsCS",_arguments(slice_id,first_row),5)
    for i,texture in enumerate(scene.textures):
        rid,slot,name=50+i,wire.IMAGE_SLOT+i,f"image{i}"
        layout=mip_layout(texture)
        offset,width,height=layout[-1]
        resources.append(_buffer(rid,name,4*(offset+width*height),slot))
        bindings=((name,slot,rid),)
        image_root=generate(bindings,"RasterImageCS",shaders.image(scene,i,image_slot=wire.IMAGE_SLOT),texture["width"]*texture["height"])
        for level,(_,mw,mh) in enumerate(layout[1:],1):
            generate(bindings,"RasterMipCS",shaders.mip(scene,i,level,image_slot=wire.IMAGE_SLOT),mw*mh,image_root)

    frame.extend((_ins("frame.set_timeline",("u32",1),("u64",0)),
                  _ins("frame.set_render_targets",("resource_ref",20),("resource_ref",21)),
                  _ins("frame.set_viewport_scissor",("u32",0),("u32",0),("u32",sw),("u32",sh))))
    table_rows=[]
    old_mesh=None
    for draw_id,(owner_id,pass_id,slice_id,first_instance,instances) in enumerate(wire.DRAW_LAYOUT):
        owner=scene.owners[owner_id]
        material=owner.materials[pass_id]
        texture=owner.images[pass_id]
        vr,ir=mesh_ids[owner.mesh]
        vertices,indices=mesh_counts[owner.mesh]
        graphics=root(contract.SURFACE_FAMILY,(("time","cbv",0),("material","srv",0),("instance","srv",2)),
                      wire.ROOT_VERSION,graphics=True)
        vs=role(graphics,"RasterVS","vs_6_0",contract.SURFACE_FAMILY,surface.vertex(scene,owner_id,pass_id,first_instance),(1,1,1))
        ps=role(graphics,"RasterPS","ps_6_0",contract.SURFACE_FAMILY,shaders.pixel(scene,texture,grouped=True),(1,1,1))
        state=({"replace":0,"add":1,"smooth":2}[material["blend"]] | {"off":0,"read":4,"read_write":12}[material["depth"]]
               | {"back":0,"front":16,"none":32}[material["cull"]])
        pipelines.append(_ins("init.create_graphics_pipeline_state",("shader_ref",vs),("shader_ref",ps),
                              ("root_signature_ref",graphics),("resource_ref",20),("resource_ref",21),("u32",state)))
        table_rows.append((draw_id,40+slice_id,vr,ir,0,indices,0,vertices,30+owner.bank,first_instance,instances,
                           vs,ps,graphics,50+texture,owner_id))
        if old_mesh != (vr,ir):
            frame.append(_ins("frame.set_indexed_mesh",("resource_ref",vr),("resource_ref",ir)))
            old_mesh=(vr,ir)
        frame.extend((_ins("frame.set_graphics_root_signature",("root_signature_ref",graphics)),
                      _ins("frame.set_graphics_root_constants",("u32",0),("resource_ref",1),("u32",1)),
                      _descriptor("frame",1,50+texture,graphics=True),_descriptor("frame",2,30+owner.bank,graphics=True),
                      _ins("frame.set_graphics_pipeline",("shader_ref",vs)),
                      _ins("frame.execute_indirect",("resource_ref",40+slice_id),("u32",1))))
    words=(wire.MAGIC,1,len(table_rows),24,*(value for row in table_rows for value in row))
    parameters.append(_parameter(24,wire.TYPE,struct.pack(f"<{len(words)}I",*words)))
    nwp.check_cage_parameter_budget(parameters)

    post=root(contract.SPATIAL_FAMILY,(("source","srv",0),("destination","uav",0)))
    effects=[("RasterSpatialSeedCS",spatial.source_seed(scene.post))] + [
        ("RasterSpatialTapCS",spatial.source_tap(scene.post,i)) for i in range(len(scene.post.spatial.passes))]
    effects.append(("RasterSpatialTintCS",spatial.source_tint(scene.post)))
    previous=20
    for i,(entry,source) in enumerate(effects):
        dest=22+i%2
        sid=role(post,entry,"cs_6_0",contract.SPATIAL_FAMILY,source,(8,8,1))
        frame.extend((_ins("frame.set_root_signature",("root_signature_ref",post)),_descriptor("frame",0,previous),
                      _descriptor("frame",1,dest),_ins("frame.barrier",("u32",4),("resource_ref",dest)),
                      _ins("frame.dispatch",("u32",(pw+7)//8),("u32",(ph+7)//8),("u32",1),("shader_ref",sid))))
        previous=dest
    final=root(contract.OUTPUT_FAMILY,(("time","cbv",0),("color","srv",0),("filtered","srv",1),("output","uav",0)),
               wire.OUTPUT_VERSION)
    sid=role(final,"RasterOutputCS","cs_6_0",contract.OUTPUT_FAMILY,spatial.source_output(scene),(8,8,1))
    frame.extend((_ins("frame.set_root_signature",("root_signature_ref",final)),
                  _ins("frame.set_root_constants",("u32",0),("resource_ref",1),("u32",1)),
                  _descriptor("frame",1,20),_descriptor("frame",2,previous),_descriptor("frame",3,2),
                  _ins("frame.barrier",("u32",4),("resource_ref",2)),
                  _ins("frame.dispatch",("u32",(w+7)//8),("u32",(h+7)//8),("u32",1),("shader_ref",sid))))
    init=[_ins("init.create_resource",("resource_ref",r.resource_id)) for r in resources]
    init.extend(_ins("init.create_root_signature",("root_signature_ref",r.root_signature_id)) for r in roots)
    init.extend(_ins("init.create_pipeline",("shader_ref",r.shader_id),("root_signature_ref",r.root_signature_id))
                for r in roles if r.generated.target=="cs_6_0")
    init.extend(pipelines)
    init.extend(_ins("init.upload_resource",("resource_ref",rid)) for rid in (24,60,61,62,63))
    init.extend(dispatches)
    return RasterLeafProgram(tuple(resources),tuple(parameters),tuple(roots),tuple(roles),tuple(init),tuple(frame),scene.duration,
                             projection_windows=scene.camera["source_euler"].windows)
