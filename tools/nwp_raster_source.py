"""Closed ownership for the ordered source-scene raster table."""

import struct

from nwp_raster import FLOAT4, UINT, INIT, SURFACE, _exact, _root, require

TYPE = "raster_parts_v6"
MAGIC = 0x36545052
ROOT_VERSION, OUTPUT_VERSION = 4, 3
BANK_SLOT, ARGUMENT_SLOT, IMAGE_SLOT = 9, 17, 32
SOURCE_EXTENT, POOL_EXTENT = (1024, 1024), (256, 256)
# Owner, material pass, argument slice, logical first instance, instance count.
DRAW_LAYOUT = tuple((owner, material, 2*rank+owner, rank, 1)
                    for rank in range(3) for owner in range(2) for material in range(2)) + (
                        (2, 0, 6, 0, 72), (3, 0, 7, 0, 72), (4, 0, 8, 0, 1), (4, 1, 8, 0, 1))
FIRST_ROWS = tuple(next(i for i,row in enumerate(DRAW_LAYOUT) if row[2] == index) for index in range(9))
IMAGE_LAYOUT = ((0, 1), (2, 3), (4,), (4,), (5, 6))
OWNER_BANKS = (0, 0, 1, 1, 2)
BANK_COUNTS = (3, 72, 1)


def descriptor_shape(r):
    if (r.pass_family, r.kind, r.width, r.height, r.depth, r.array_size, r.mip_levels, r.binding_space, r.flags) != (
            INIT, "buffer", 0, 0, 0, 1, 1, 0, 0):
        return False
    slot=r.binding_slot
    if slot == 8:
        return (r.name,r.usage,r.format,r.size_bytes) == ("parts","srv",UINT,16+64*len(DRAW_LAYOUT))
    if BANK_SLOT <= slot < BANK_SLOT+len(BANK_COUNTS):
        i=slot-BANK_SLOT
        return (r.name,r.usage,r.format,r.size_bytes) == (f"instance_bank{i}","uav_srv",UINT,80*BANK_COUNTS[i])
    if ARGUMENT_SLOT <= slot < ARGUMENT_SLOT+len(FIRST_ROWS):
        return (r.name,r.usage,r.format,r.size_bytes) == (f"draw_args{slot-ARGUMENT_SLOT}","uav",UINT,20)
    if IMAGE_SLOT <= slot < IMAGE_SLOT+7:
        return ((r.name,r.usage,r.format) == (f"image{slot-IMAGE_SLOT}","uav_srv",UINT)
                and 20 <= r.size_bytes <= 87381*4 and r.size_bytes%4 == 0)
    return False


def output_extent(parameters):
    values=[]
    for key in ("width","height"):
        rows=[p for p in parameters if p.name == "nw05.present."+key]
        require(len(rows) == 1, "ordered source raster requires one explicit output dimension")
        row=rows[0]
        require((row.type,row.phase,row.component_count,len(row.value),row.timeline_start_frame,row.timeline_end_frame,
                 row.timeline_step,row.timeline_interpolation) == ("uint","initialization",1,4,0,0,0,"none"),
                "ordered source raster requires a static output dimension")
        values.append(struct.unpack("<I",row.value)[0])
    require(all(2 <= n <= 8192 for n in values), "ordered source output dimensions exceed the ordinary limits")
    return tuple(values)


def frame_prefix(body, draws, color, depth, resources, roots, pipelines, bindings):
    from nwp_raster_cage import VERTEX_SLOT, INDEX_SLOT, descriptor_shape as cage_shape
    from nwp_raster_grouped import generated_shape

    def storage(rid, slot, kind=descriptor_shape):
        r=resources.get(rid)
        require(r is not None and r.binding_slot == slot and kind(r), "ordered source draw has foreign storage")
        return r

    owners={}
    arguments={}
    images={}
    banks={}
    draw_roots=set()
    draw_shaders=set()
    pair=None
    at=3
    for i,(draw,(owner,pass_id,slice_id,first,count)) in enumerate(zip(draws,DRAW_LAYOUT,strict=True)):
        shape=(draw.vertex,draw.index,draw.vertex_count,draw.index_count)
        mesh=(draw.vertex,draw.index)
        kind=OWNER_BANKS[owner]
        vertex_slot,index_slot,check=(VERTEX_SLOT,INDEX_SLOT,cage_shape) if owner < 2 else (3,4,generated_shape)
        require(draw.draw_id == i and draw.group == owner and draw.first_index == draw.first_vertex == 0
                and draw.first_instance == first and draw.instance_count == count
                and draw.vertex_count > 0 and draw.index_count > 0 and draw.index_count%3 == 0
                and storage(draw.vertex,vertex_slot,check).size_bytes == 32*draw.vertex_count
                and storage(draw.index,index_slot,check).size_bytes == 4*draw.index_count,
                "ordered source draw changes its complete mesh or instance slice")
        require(owners.setdefault(owner,shape) == shape, "ordered source passes disagree on the immutable mesh")
        require(arguments.setdefault(slice_id,draw.arguments) == draw.arguments,
                "ordered source passes disagree on their argument slice")
        require(banks.setdefault(kind,draw.instance) == draw.instance,
                "ordered source owner uses a foreign immutable bank")
        image=IMAGE_LAYOUT[owner][pass_id]
        require(images.setdefault(image,draw.material) == draw.material,
                "ordered source passes disagree on the immutable material image")
        storage(draw.instance,BANK_SLOT+kind)
        storage(draw.arguments,ARGUMENT_SLOT+slice_id)
        storage(draw.material,IMAGE_SLOT+image)
        require(draw.vs in pipelines and pipelines[draw.vs][:4] == (draw.ps,draw.root,color,depth)
                and draw.vs not in draw_shaders and draw.ps not in draw_shaders and draw.root not in draw_roots
                and draw.root in roots, "ordered source draw has foreign or shared pipeline roles")
        draw_shaders.update((draw.vs,draw.ps)); draw_roots.add(draw.root)
        _root(roots[draw.root],SURFACE,[("time","cbv",0),("material","srv",0),("instance","srv",2)],version=ROOT_VERSION)
        require(len(body) >= at+6+int(pair != mesh), "truncated ordered source frame")
        if pair != mesh:
            _exact(body[at],"frame.set_indexed_mesh",("resource_ref",draw.vertex),("resource_ref",draw.index))
            at+=1; pair=mesh
        _exact(body[at],"frame.set_graphics_root_signature",("root_signature_ref",draw.root))
        _exact(body[at+1],"frame.set_graphics_root_constants",("u32",0),("resource_ref",1),("u32",1))
        _exact(body[at+2],"frame.set_graphics_descriptor_table",("u32",1),("string","cbv_srv_uav"),("resource_ref",draw.material))
        _exact(body[at+3],"frame.set_graphics_descriptor_table",("u32",2),("string","cbv_srv_uav"),("resource_ref",draw.instance))
        _exact(body[at+4],"frame.set_graphics_pipeline",("shader_ref",draw.vs))
        _exact(body[at+5],"frame.execute_indirect",("resource_ref",draw.arguments),("u32",1))
        bindings.update(((draw.root,0,1),(draw.root,1,draw.material),(draw.root,2,draw.instance)))
        at+=6
    require(owners[2] == owners[3], "ordered source carriers must share their immutable mesh")
    owned = {rid for owner in (0,1,2,4) for rid in owners[owner][:2]}
    owned.update((*banks.values(),*arguments.values(),*images.values()))
    require(len(owned) == 27, "ordered source owners alias distinct resource lifetimes")
    return at,draw_shaders,tuple(images[i] for i in range(len(images))),owned
