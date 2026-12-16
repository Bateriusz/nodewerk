"""Closed RDL4 sampled-INIT ownership using the existing retained cursor.

Header material/pass values are scalars. Resource, shader and root references
are learned injectively from the complete initialization and frame schedule.
"""
from dataclasses import astuple, replace
import struct
from types import SimpleNamespace

import nw06_retained_layout as abi
from nwp_raster import _args, require


def read_header(payload):
    require(len(payload) >= 64, "truncated RDL4 header")
    header = struct.unpack_from("<16I", payload)
    magic, version, count, table, producers, mask = header[:6]
    require(magic == abi.V4_DRAW_MAGIC and version == 4 and table and
            17 <= count <= abi.MAX_DRAWS and len(payload) == 64+128*count and
            producers in (1,2) and 0 < mask < 1 << producers and not any(header[14:]),
            "invalid RDL4 header, map mask or table size")
    maps = []
    for bank in range(2):
        width, height, branches, material = header[6+4*bank:10+4*bank]
        if mask & (1 << bank):
            require(2 <= width <= 1024 and 2 <= height <= 1024 and
                    not width & (width-1) and not height & (height-1) and
                    branches in (1,2) and width*height*branches <= 1024**2 and material <= 65535,
                    "invalid RDL4 mapped dimensions, work planes or material")
            maps.append((width,height,branches,material))
        else:
            require(not (width or height or branches or material), "unmapped RDL4 bank has map metadata")
            if bank < producers:
                maps.append(None)
    return tuple(maps)


def descriptor_shape(resource):
    from nwp_retained import descriptor_shape as older_shape
    r = resource
    if r.binding_space or r.flags or r.array_size != 1 or r.mip_levels != 1:
        return False
    slot = r.binding_slot
    if r.pass_family == abi.V4_INIT:
        import nwp_retained_geometry_recipe as geometry
        if slot == geometry.wire.SLOT:
            return geometry.descriptor_shape(r, owner_version=4)
        if r.kind != "buffer" or r.width or r.height or r.depth or not 0 <= slot < len(abi.V4_BUFFER_ROLES):
            return False
        if (r.name,r.usage,r.format) != abi.V4_BUFFER_ROLES[slot]:
            return False
        if slot == 0:
            return 64+17*128 <= r.size_bytes <= 64+abi.MAX_DRAWS*128 and (r.size_bytes-64)%128 == 0
        if slot >= 11:
            low, high, unit = ((20,5592404,4),(32,8388608,8),(32,8388608,8))[slot-11]
            return low <= r.size_bytes <= high and r.size_bytes % unit == 0
        return older_shape(replace(r,pass_family=abi.V2_INIT))
    return r.pass_family == abi.V4_SURFACE and older_shape(replace(r,pass_family=abi.V2_SURFACE))


def _bind_table(program, actual_rows, maps):
    """Derive finite source partitions, then compare every canonical row word."""
    first_frame = next((i for i,row in enumerate(actual_rows) if row.phase != 0),len(actual_rows))
    producer_rows = actual_rows[:first_frame]
    counts, producers, position = [], [], 0
    states = {ident:name for name,ident in abi.MATERIAL_STATES.items()}
    states[abi.SAMPLED_MULTIPLY2] = "multiply2"
    for bank, image in enumerate(maps):
        ranges, palette, pairs, vertices, phase_order, sampled_rows = [], {}, set(), 0, 0, 0
        while position < len(producer_rows) and producer_rows[position].image == bank:
            row = producer_rows[position]
            source_pass = row.reserved[1]
            require(row.first_index == row.first_vertex == vertices and
                    row.index_count == row.vertex_count and row.index_count > 0 and row.index_count%3 == 0,
                    "RDL4 producer ranges do not partition its expanded mesh")
            require(row.material <= 65535 and source_pass <= 65535 and row.state in states and
                    (row.material,source_pass) not in pairs and
                    (row.material not in palette or palette[row.material]["state"] == states[row.state]),
                    "RDL4 material/source-pass range is repeated or inconsistent")
            sampled = row.state == abi.SAMPLED_MULTIPLY2
            require(sampled == (image is not None and row.material == image[3]),
                    "RDL4 sampled row does not match its mapped material")
            order = 1 if sampled else 2 if row.state == abi.DARKEN else 0
            require(order >= phase_order, "RDL4 opaque/sampled/darken range order differs")
            phase_order = order
            sampled_rows += sampled
            palette[row.material] = dict(id=row.material,state=states[row.state])
            pairs.add((row.material,source_pass))
            ranges.append(dict(material=row.material,source_pass=source_pass,first_index=row.first_index,
                               index_count=row.index_count,first_vertex=row.first_vertex,vertex_count=row.vertex_count))
            vertices += row.index_count
            position += 1
        require(ranges and len(palette) <= 32 and vertices <= 3*abi.MAX_V2_PRODUCER_TRIANGLES and
                (sampled_rows > 0) == (image is not None), "RDL4 producer or sampled material is empty or over capacity")
        counts.append(vertices)
        source_image = None if image is None else dict(width=image[0],height=image[1],branches=(None,)*image[2])
        producers.append(SimpleNamespace(ranges=ranges,palette=tuple(palette.values()),image=source_image,
                                         sampled_material=None if image is None else image[3]))
    require(position == len(producer_rows) and len(actual_rows) == first_frame+12+4*len(maps) and
            sum(counts) <= 3*abi.MAX_V2_PRODUCER_TRIANGLES, "RDL4 producer/frame aggregate differs")
    receivers, fragments, materials = [], 0, set()
    for index in range(len(maps)):
        row = actual_rows[first_frame+12+index]
        size, remainder = divmod(row.vertex_count,24)
        require(size > 0 and not remainder and size <= abi.MAX_V2_FRAGMENTS-fragments and
                row.first_vertex == 24*fragments and row.first_index == 36*fragments and row.index_count == 36*size and
                row.material <= 65535 and row.material not in materials, "RDL4 receiver partition or material differs")
        receivers.append(SimpleNamespace(faces=range(size),material=row.material))
        materials.add(row.material)
        fragments += size
    plan = abi.draw_plan_v4(producers,receivers,0)
    require(plan.maps == maps, "RDL4 source-derived map metadata differs")
    for expected, actual in zip(plan.rows,actual_rows,strict=True):
        flat = astuple(actual)[:27]+actual.reserved
        for index,(requested,supplied) in enumerate(zip(expected,flat,strict=True)):
            kind = ("resource_ref" if index in abi.RESOURCE_WORDS else "shader_ref" if index in abi.SHADER_WORDS
                    else "root_signature_ref" if index in abi.ROOT_WORDS else "u32")
            program.bind(kind,requested,supplied)
    return plan,counts,fragments,producers,receivers


def _image_stages(cursor, bank, image):
    """Consume exactly the source15 Work/transform/blur/Store/mip grammar."""
    width,height,branches,_ = image
    packed,work_a,work_b = abi.sampled_resources(bank)
    root,_ = abi.sampled_roots(bank)
    ordinal = 0

    def next_entry():
        if cursor.pos+4 >= cursor.end:
            return None
        op = cursor.ops[cursor.pos+4]
        if op.opcode != "init.dispatch" or len(op.operands) != 4:
            return None
        ref = op.operands[-1]
        return (cursor.program.shaders[ref.value].entry_point
                if ref.type == "shader_ref" and ref.value in cursor.program.shaders else None)

    def stage(entry,count):
        nonlocal ordinal
        require(ordinal < 29, "RDL4 image stage capacity")
        role = abi.ComputeRole(700+128*bank+ordinal,root,entry,"init",(64,1,1),
                               ((count+63)//64,1,1),(work_a,work_b,packed),"sampled_image",bank,ordinal)
        cursor.dispatch(role)
        ordinal += 1

    parity = []
    for _ in range(branches):
        stage("RetainedImageWorkCS",width*height)
        transforms = 0
        while next_entry() == "RetainedImageBranchAffineCS" and transforms < 4:
            stage("RetainedImageBranchAffineCS",width*height)
            transforms += 1
        parity.append(transforms%2)
    require(len(set(parity)) == 1, "RDL4 image branch transform parity differs")
    if branches == 2:
        stage("RetainedImageMergeCS",width*height)
    for axis in ("X","Y"):
        entry = f"RetainedImageBlur{axis}CS"
        if next_entry() == entry:
            stage(entry,width*height)
            stage(entry,width*height)
    transforms = 0
    while next_entry() == "RetainedImageTransformCS" and transforms < 4:
        stage("RetainedImageTransformCS",width*height)
        transforms += 1
    stage("RetainedImageStore15CS",width*height)
    for _,w,h in abi.static_mip_layout(width,height)[1:]:
        stage("RetainedImageMip15CS",w*h)


def resource_spec(counts, fragments, rows, extent, maps):
    from nwp_retained import resource_spec as older_spec
    families = {abi.V2_INIT:abi.V4_INIT,abi.V2_SURFACE:abi.V4_SURFACE}
    result = {rid:(families[family],slot,size) for rid,(family,slot,size) in
              older_spec(counts,fragments,rows,extent,2).items()}
    result[abi.TABLE] = (abi.V4_INIT,0,64+128*len(rows))
    for bank,image in enumerate(maps):
        if image is None:
            continue
        width,height,branches,_ = image
        texels = sum(w*h for _,w,h in abi.static_mip_layout(width,height))
        sizes = (4*texels,8*width*height*branches,8*width*height*branches)
        result.update((rid,(abi.V4_INIT,slot,size)) for rid,slot,size in
                      zip(abi.sampled_resources(bank),(11,12,13),sizes,strict=True))
    return result


def validate_bank(package, table, actual_rows, resources, roots, shaders, created, uploads, bodies, maps, recipes=None):
    from nwp_retained import (Program, RetainedBank, _check_creation, _reference,
                              _bind_geometry, _check_geometry_uploads)
    if recipes:
        require(sum(image is not None for image in maps) == 1, "raw RDL4 needs exactly one mapped producer")
    p = Program(resources,roots,shaders,4)
    p.bind("resource_ref",abi.TABLE,table)
    plan,counts,fragments,producers,receivers = _bind_table(p,actual_rows,maps)
    rows = plan.rows
    color = resources[p.ids["resource_ref"][abi.COLOR]]
    extent = (color.width,color.height)
    require(min(extent) >= 2 and resources[abi.PRESENTED].size_bytes == 16*extent[0]*extent[1], "RDL4 output extent")
    roles, compute, recipe_specs = _bind_geometry(
        p, recipes, counts, actual_rows, plan.roots, abi.compute_roles(counts,fragments,rows,extent), abi.V4_INIT)
    p.rootspec = {role.id:role for role in roles}
    init = package.initialization
    table_ref = ("u32",0),("string","cbv_srv_uav"),_reference("resource",table)
    anchors = [i-1 for i,op in enumerate(init) if i > 0 and op.opcode == "init.set_descriptor_table" and
               tuple((arg.type,arg.value) for arg in op.operands) == table_ref]
    require(table in uploads and anchors and created["resource_ref"][table] < uploads[table] < anchors[0],
            "RDL4 table must be created and uploaded before argument generation")
    first = anchors[0]
    cursor = p.cursor(init,first,len(init))
    stage = len(rows)+1
    for role in compute[:stage]:
        cursor.dispatch(role)
    for bank,image in enumerate(maps):
        if image is not None:
            _image_stages(cursor,bank,image)
        cursor.dispatch(compute[stage])
        stage += 1
        group = [row for row in rows if row[abi.PHASE] == 0 and row[abi.IMAGE_INDEX] == bank]
        cursor.targets("init",group[0],(0,0,512,512))
        for row in group:
            cursor.set_root("init",row[abi.ROOT],graphics=True)
            cursor.draw("init",row)
        for role in compute[stage:stage+10]:
            cursor.dispatch(role)
        stage += 10
    cursor.dispatch(compute[stage])
    init_span = set(range(first,cursor.pos)) | {uploads[table]}
    _check_geometry_uploads(p, recipe_specs, created, uploads, first, init_span)

    require(bodies and all(body == bodies[0][2] for _,_,body in bodies),
            "RDL4 bank has no reachable body or incompatible re-entry")
    body = bodies[0][2]
    require(len(body) >= 7, "truncated RDL4 output suffix")
    _,_,observed = _args(body[-4],"frame.set_descriptor_table",("u32","string","resource_ref"))
    image_ids = [p.ids["resource_ref"][abi.producer_resources(bank)[4]] for bank in range(len(maps))]
    require(observed in image_ids, "RDL4 output names an unowned retained image")
    observed_index = image_ids.index(observed)
    p.rootspec = {role.id:role for role in abi.draw_plan_v4(producers,receivers,observed_index).roots}
    output = abi.compute_roles(counts,fragments,rows,extent,observed_index)[-1]
    cursor = p.cursor(body,0,len(body))
    cursor.take("frame.set_timeline",("u32",1),("u64",0))
    cursor.dispatch(compute[-2])
    cursor.barrier(4,abi.POSES)
    cursor.barrier(7,abi.POSES)
    shadows = [row for row in rows if row[abi.ROLE] == abi.SHADOW_ROLE]
    camera = [row for row in rows if row[abi.PHASE] and row[abi.ROLE] >= abi.AMBIENT_ROLE]
    for row in shadows:
        cursor.targets("frame",row,(0,0,512,512))
        cursor.set_root("frame",row[abi.ROOT],graphics=True)
        cursor.draw("frame",row)
    for row in shadows:
        cursor.barrier(8,row[abi.TARGET_DEPTH])
    cursor.targets("frame",camera[0])
    for row in camera:
        if row[abi.ROLE] == abi.POST_ROLE:
            cursor.barrier(8,row[abi.IMAGE])
        cursor.set_root("frame",row[abi.ROOT],graphics=True)
        cursor.draw("frame",row)
    cursor.dispatch(output,barrier=(4,abi.PRESENTED))
    require(cursor.pos == len(body), "unexpected command after RDL4 output")

    specs = resource_spec(counts,fragments,rows,extent,maps)
    specs.update(recipe_specs)
    require(set(p.ids["resource_ref"]) == {1,2,*specs}, "incomplete RDL4 storage roles")
    for local,(family,slot,size) in specs.items():
        resource = resources[p.ids["resource_ref"][local]]
        require(descriptor_shape(resource) and
                (resource.pass_family,resource.binding_slot,resource.size_bytes) == (family,slot,size),
                "RDL4 resource role or checked capacity differs")
        if family == abi.V4_SURFACE and slot in (2,3):
            require((resource.width,resource.height) == extent, "RDL4 camera attachment extent differs")
    _check_creation(p,package,created,rows,first)
    used = {kind:frozenset(mapping.values()) for kind,mapping in p.ids.items()}
    used["resource_ref"] -= {1,2}
    for kind,ids in used.items():
        init_span.update(created[kind][rid] for rid in ids)
    bank = RetainedBank(table,actual_rows,used["resource_ref"],used["root_signature_ref"],used["shader_ref"],body,*extent,4)
    return bank,init_span,p.bindings
