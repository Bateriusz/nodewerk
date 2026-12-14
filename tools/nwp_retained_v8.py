"""Finite RDL8 directories and complete owned initialization/frame schedule.

This reader has no graph, source compiler or production-template dependency.
Every table reference is typed; directory ordinals are never resource IDs.
"""
from dataclasses import astuple
import struct

import nw06_retained_layout as abi
import nw06_retained_composition_layout as layout
import nwp_retained_geometry_recipe as geometry
from nwp_raster import require


def read_header(payload):
    """Return immutable actual u32 directories after bounded validation."""
    require(128 <= len(payload) <= 4*layout.MAX_WORDS and len(payload) % 4 == 0,
            "RDL8 table byte capacity")
    words = struct.unpack('<'+'I'*(len(payload)//4), payload)
    h = words[:32]
    magic, version, total, owner, draws, g, images, materials, models, batches, instances, lights, shadow, caster = h[:14]
    require((magic,version) == (abi.V8_DRAW_MAGIC,8) and owner and total == len(words)
            and 1 <= draws <= abi.MAX_DRAWS and 1 <= g <= 4 and 1 <= images <= 4 and 1 <= materials <= 4
            and 1 <= models <= 8 and 1 <= batches <= 12 and batches <= instances <= 32*batches
            and 1 <= lights <= 8 and shadow < 1 << lights and shadow.bit_count() <= 4 and caster < 1 << batches
            and 1 <= h[14] <= 16384 and 1 <= h[15] <= 2048 and 1 <= h[16] <= 131072
            and 1 <= h[17] <= 262144 and not any(h[24:]), "RDL8 header inventory or capacity")
    offsets = (32,32+12*g,32+12*g+8*images,32+12*g+8*images+16*materials,
               32+12*g+8*images+16*materials+8*batches,
               32+12*g+8*images+16*materials+8*batches+instances)
    require(h[18:24] == offsets and total == offsets[-1]+32*draws, "RDL8 directory offsets or trailing words")
    sections = tuple(tuple(words[at+stride*i:at+stride*(i+1)] for i in range(count))
        for at,stride,count in zip(offsets,(12,8,16,8,1,32),(g,images,materials,batches,instances,draws),strict=True))
    geos, image_rows, material_rows, batch_rows, palette_rows, draw_rows = sections
    triangles = prototypes = image_bytes = 0
    for i,row in enumerate(geos):
        require(row[0] == i and row[1] and row[2] in (1,2) and row[3] == row[5] == 3*triangles
                and row[4] == row[6] and row[4] > 0 and row[4] % 3 == 0 and row[7] <= 65535 and row[8] <= 65535
                and 1 <= row[9] <= 64 and 1 <= row[10] <= 2048 and row[11] == 0,
                "RDL8 geometry directory span or producer kind")
        triangles += row[4]//3; prototypes += row[9]
    require(triangles == h[14] and prototypes <= 64, "RDL8 stored geometry or aggregate prototype capacity")
    for i,row in enumerate(image_rows):
        _,image,work_a,work_b,width,height,branches,mips = row
        require(row[0] == i and image and work_a and work_b and 2 <= width <= 1024 and width == height
                and not width & (width-1) and branches == 1 and mips == width.bit_length(),
                "RDL8 image directory shape or chain")
        image_bytes += 16*width*height + 4*sum(w*t for _,w,t in abi.static_mip_layout(width,height))
    require(image_bytes <= 64*1024*1024, "RDL8 aggregate image capacity")
    ids = set()
    for row in material_rows:
        ident,role,image,sampler,cull = row[:5]
        require(ident <= 65535 and ident not in ids and role in (0,1) and image < images
                and ((sampler in (0,1) and cull == 0) if role == 0 else (sampler == 2 and cull in (0,1)))
                and geometry._values(row[5:11],0,1) and not any(row[11:]), "RDL8 material role, RGB or sampler")
        ids.add(ident)
    used_geo, used_images, used_materials = set(), set(), set()
    first = actual_caster = lit_batches = caster_batches = placements = view = lit_work = caster_work = 0
    for i,row in enumerate(batch_rows):
        ordinal,geo,material,start,count,casts,zero0,zero1 = row
        require(ordinal == i and geo < g and material < materials and start == first and 1 <= count <= 32
                and casts in (0,1) and not zero0 and not zero1, "RDL8 batch directory or instance partition")
        source, surface = geos[geo], material_rows[material]
        require(source[7] == surface[0] and (surface[1] == 0 or casts == 0), "RDL8 batch material or unlit caster")
        first += count; used_geo.add(geo); used_materials.add(material); used_images.add(surface[2])
        work = source[4]//3*count
        placements += source[10]*count; view += work
        if surface[1] == 0:
            lit_work += work; lit_batches += 1
        if casts:
            caster_work += work; caster_batches += 1; actual_caster |= 1 << i
    palette = tuple(row[0] for row in palette_rows)
    require(first == instances and lit_batches and used_geo == set(range(g)) and used_images == set(range(images))
            and used_materials == set(range(materials)) and set(palette) == set(range(models)) and actual_caster == caster,
            "RDL8 live directory ownership or caster mask")
    require((placements,view,6*shadow.bit_count()*caster_work+2*view+lights*lit_work) == h[15:18]
            and draws == 6*shadow.bit_count()*caster_batches+2*batches+lights*lit_batches,
            "RDL8 weighted placements, view/submitted triangles or draws")
    require(all(row[31] == 0 for row in draw_rows), "RDL8 reserved draw word")
    return layout.TablePlan(h,geos,image_rows,material_rows,batch_rows,palette,draw_rows)


def _canonical(shape):
    h = shape.header
    geos = tuple(layout.Geometry(row[4]//3,row[7],row[8],row[9],row[10],row[2]) for row in shape.geometries)
    dimensions = tuple(row[4:7] for row in shape.images)
    materials = tuple(layout.Material(*row[:5],tuple(map(geometry._float,row[5:8])),
                                      tuple(map(geometry._float,row[8:11]))) for row in shape.materials)
    batches = tuple(layout.Batch(row[1],row[2],shape.instances[row[3]:row[3]+row[4]],bool(row[5])) for row in shape.batches)
    return layout.plan(geos,dimensions,materials,batches,h[8],h[11],h[12])


def relocate(payload, resource_ids, root_ids, shader_ids):
    shape = read_header(payload)
    words = list(struct.unpack('<'+'I'*(len(payload)//4),payload))
    h = shape.header
    words[3] = resource_ids[h[3]]
    for i in range(h[5]):
        at = h[18]+12*i+1
        words[at] = resource_ids[words[at]]
    for i in range(h[6]):
        for field in (1,2,3):
            at = h[19]+8*i+field
            words[at] = resource_ids[words[at]]
    for i in range(h[4]):
        at = h[23]+32*i
        for field in abi.RESOURCE_WORDS:
            if words[at+field]: words[at+field] = resource_ids[words[at+field]]
        for field in abi.SHADER_WORDS: words[at+field] = shader_ids[words[at+field]]
        words[at+abi.ROOT] = root_ids[words[at+abi.ROOT]]
    return words[3],struct.pack('<'+'I'*len(words),*words)


def descriptor_shape(r):
    if r.pass_family == abi.V8_INIT and r.binding_slot == geometry.wire.SLOT:
        return geometry.descriptor_shape(r,owner_version=8)
    if r.binding_space or r.flags or r.array_size != 1 or r.mip_levels != 1 or r.depth:
        return False
    slot = r.binding_slot
    if r.pass_family == abi.V8_INIT:
        if r.kind != 'buffer' or r.width or r.height: return False
        if slot == 8:
            return ((r.name,r.usage,r.format) == abi.V3_BUFFER_ROLES[0]
                    and 128 <= r.size_bytes <= 4*layout.MAX_WORDS and r.size_bytes % 4 == 0)
        if not 1 <= slot < 8 or (r.name,r.usage,r.format) != abi.V3_BUFFER_ROLES[slot]: return False
        low,high,unit = ((0,0,1),(131072,131072,131072),(96,96*16384,96),(12,12*16384,12),
                         (20,5592404,4),(32,8388608,8),(32,8388608,8),(20,20,20))[slot]
        return low <= r.size_bytes <= high and r.size_bytes % unit == 0
    return (r.pass_family == abi.V8_SURFACE and r.kind == 'texture2d' and 0 <= slot < 4
            and (r.name,r.usage,r.format) == abi.V3_TARGET_ROLES[slot] and r.size_bytes == 4*r.width*r.height
            and ((2 <= r.width <= 8192 and 2 <= r.height <= 8192) if slot < 2 else (r.width,r.height) == (512,512)))


def check_root(record, role):
    import nwp_package as nwp
    expected = tuple((name,usage,slot,0,i) for i,(name,usage,slot,_) in enumerate(role.bindings))
    actual = tuple((b.name,b.usage,b.slot,b.space,b.root_parameter) for b in record.bindings)
    require(record.family == role.family and record.convention == role.family+'.v1' and actual == expected
            and record.dword_cost == len(expected), "RDL8 exact root role bindings")
    diagnostics, flags = [], []
    decoded = nwp._decode_root_signature_blob(record.blob,diagnostics,flags)
    require(decoded is not None and not diagnostics and flags == [int(role.graphics)], "RDL8 serialized root flags or shape")
    # The common parser authenticates container offsets first and preserves old
    # version admission. Only this new family requires the frozen RTS0 v1.
    count, = struct.unpack_from('<I',record.blob,28)
    offsets = struct.unpack_from('<'+'I'*count,record.blob,32)
    versions = [struct.unpack_from('<I',record.blob,at+8)[0] for at in offsets if record.blob[at:at+4] == b'RTS0']
    require(versions == [1], "RDL8 root requires RTS0 version1")
    parameters, ranges = [], []
    for _,usage,slot,_ in role.bindings:
        if usage == 'cbv': parameters.append((1,0,slot,0,1))
        else:
            parameters.append((0,0,len(ranges),1,0))
            ranges.append((0 if usage == 'srv' else 1,1,slot,0,0))
    require(decoded == (tuple(parameters),tuple(ranges)), "RDL8 root kind, visibility, register, space or range")


def _computes(shape, extent):
    rows = shape.draws
    result = [abi.ComputeRole(500+i,50,'RetainedV8ArgsCS','init',(1,1,1),(1,1,1),
                              (abi.TABLE,row[abi.ARGUMENT]),'arguments',i) for i,row in enumerate(rows)]
    result.append(abi.ComputeRole(600,52,'RetainedAttenuationCS','init',(64,1,1),(512,1,1),(abi.ATTENUATION,),'attenuation'))
    for i,row in enumerate(shape.geometries):
        result.append(abi.ComputeRole(601+i,51,'RetainedV8StaticGroupCS' if row[2] == 1 else 'RetainedV8DeformedGroupCS',
            'init',(64,1,1),((row[4]+63)//64,1,1),(abi.VERTICES,abi.INDICES,abi.TABLE,150+i),'group',i))
    w,h = extent
    result.append(abi.ComputeRole(900,99,'RetainedV8OutputCS','frame',(8,8,1),((w+7)//8,(h+7)//8,1),
                                  (abi.CLOCK,abi.COLOR,abi.PRESENTED),'output'))
    return tuple(result)


def validate_bank(package, table, actual_rows, resources, roots, shaders, created, uploads, bodies, shape, recipes):
    from nwp_retained import Program, RetainedBank, _check_creation, _reference
    from nwp_retained_v3 import _image_chain
    h = shape.header
    require(h[3] == table and recipes and set(recipes) == {(3,i) for i in range(h[5])}, "RDL8 exact geometry owner set")
    plan = _canonical(shape)
    rows = plan.draws
    p = Program(resources,roots,shaders,8)
    p.bind('resource_ref',abi.TABLE,table)
    for i,row in enumerate(shape.geometries):
        recipe = recipes[3,i]
        require(recipe.owner == table and recipe.resource == row[1] and (2 if recipe.deformed else 1) == row[2]
                and 3*len(recipe.tables['TriangleFace']) == row[4] and len(recipe.tables['Primitive']) == row[9]
                and len(recipe.tables['Placement']) == row[10], "RDL8 geometry directory differs from canonical packet")
        p.bind('resource_ref',150+i,recipe.resource)
    for i,row in enumerate(shape.images):
        for offset in range(3): p.bind('resource_ref',100+3*i+offset,row[1+offset])
    for expected,actual in zip(rows,actual_rows,strict=True):
        for i,(requested,supplied) in enumerate(zip(expected,astuple(actual)[:27]+actual.reserved,strict=True)):
            kind = ('resource_ref' if i in abi.RESOURCE_WORDS else 'shader_ref' if i in abi.SHADER_WORDS
                    else 'root_signature_ref' if i in abi.ROOT_WORDS else 'u32')
            p.bind(kind,requested,supplied)
    p.rootspec = {role.id:role for role in layout.roots(plan)}
    color = resources[p.ids['resource_ref'][abi.COLOR]]
    extent = color.width,color.height
    require(min(extent) >= 2 and resources[abi.PRESENTED].size_bytes == 16*extent[0]*extent[1], 'RDL8 output extent')
    computes = _computes(plan,extent)
    init = package.initialization
    reference = ('u32',0),('string','cbv_srv_uav'),_reference('resource',table)
    anchors = [i-1 for i,op in enumerate(init) if i > 0 and op.opcode == 'init.set_descriptor_table'
               and tuple((a.type,a.value) for a in op.operands) == reference]
    require(anchors and table in uploads and table in created['resource_ref']
            and created['resource_ref'][table] < uploads[table] < anchors[0], 'RDL8 table upload must precede arguments')
    begin = anchors[0]
    cursor = p.cursor(init,begin,len(init))
    for role in computes[:-1]: cursor.dispatch(role)
    for i,row in enumerate(shape.images): _image_chain(cursor,init,shaders,8,i,*row[4:7])
    init_span = set(range(begin,cursor.pos)) | {uploads[table]}
    for recipe in recipes.values():
        rid = recipe.resource
        require(rid in uploads and rid in created['resource_ref'] and created['resource_ref'][rid] < uploads[rid] < begin,
                'RDL8 recipe upload must precede arguments')
        init_span.add(uploads[rid])
    require(bodies and all(body == bodies[0][2] for _,_,body in bodies), 'RDL8 missing body or incompatible re-entry')
    body = bodies[0][2]
    cursor = p.cursor(body,0,len(body))
    cursor.take('frame.set_timeline',('u32',1),('u64',0))
    cursor.barrier(14,abi.TABLE)
    at, casters = 0,h[13].bit_count()
    depths = layout.shadow_depths(h[12])
    for depth in depths:
        cursor.targets('frame',{abi.TARGET_COLOR:abi.SHADOW_COLOR,abi.TARGET_DEPTH:depth,
                                abi.VERTEX:abi.VERTICES,abi.INDEX:abi.INDICES},(0,0,512,512))
        for row in rows[at:at+casters]:
            cursor.set_root('frame',row[abi.ROOT],graphics=True); cursor.draw('frame',row)
        at += casters
    for depth in depths: cursor.barrier(8,depth)
    cursor.targets('frame',rows[at])
    sampled = set()
    for row in rows[at:]:
        image = row[abi.IMAGE]
        if image and image not in sampled:
            cursor.barrier(8,image); sampled.add(image)
        cursor.set_root('frame',row[abi.ROOT],graphics=True); cursor.draw('frame',row)
    cursor.dispatch(computes[-1],barrier=(4,abi.PRESENTED))
    require(cursor.pos == len(body), 'RDL8 extra command after output')
    specs = {abi.TABLE:(abi.V8_INIT,8,4*h[2]),abi.ATTENUATION:(abi.V8_INIT,1,131072),
        abi.VERTICES:(abi.V8_INIT,2,96*h[14]),abi.INDICES:(abi.V8_INIT,3,12*h[14]),
        abi.COLOR:(abi.V8_SURFACE,0,4*extent[0]*extent[1]),abi.DEPTH:(abi.V8_SURFACE,1,4*extent[0]*extent[1])}
    for i,row in enumerate(shape.images):
        width,height,branches = row[4:7]; image = 100+3*i
        specs[image] = (abi.V8_INIT,4,4*sum(w*t for _,w,t in abi.static_mip_layout(width,height)))
        specs[image+1] = (abi.V8_INIT,5,8*width*height*branches)
        specs[image+2] = (abi.V8_INIT,6,8*width*height*branches)
    specs.update((150+i,(abi.V8_INIT,geometry.wire.SLOT,recipes[3,i].size)) for i in range(h[5]))
    specs.update((row[abi.ARGUMENT],(abi.V8_INIT,7,20)) for row in rows)
    if depths:
        specs[abi.SHADOW_COLOR] = (abi.V8_SURFACE,2,4*512**2)
        specs.update((depth,(abi.V8_SURFACE,3,4*512**2)) for depth in depths)
    require(set(p.ids['resource_ref']) == {1,2,*specs}, 'RDL8 incomplete owned storage')
    for local,(family,slot,size) in specs.items():
        r = resources[p.ids['resource_ref'][local]]
        require(descriptor_shape(r) and (r.pass_family,r.binding_slot,r.size_bytes) == (family,slot,size),
                'RDL8 descriptor role or allocation size')
        if family == abi.V8_SURFACE and slot < 2:
            require((r.width,r.height) == extent, 'RDL8 camera attachment extent differs')
    _check_creation(p,package,created,rows,begin)
    used = {kind:frozenset(mapping.values()) for kind,mapping in p.ids.items()}
    used['resource_ref'] -= {1,2}
    for kind,ids in used.items(): init_span.update(created[kind][ident] for ident in ids)
    return (RetainedBank(table,actual_rows,used['resource_ref'],used['root_signature_ref'],used['shader_ref'],body,*extent,8),
            init_span,p.bindings)
