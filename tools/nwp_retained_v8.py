"""Finite composition directories and complete owned initialization/frame schedule.

This reader has no graph, source compiler or production-template dependency.
Every table reference is typed; directory ordinals are never resource IDs.
"""
from dataclasses import astuple,dataclass
import struct

import nw06_retained_layout as abi
import nw06_retained_composition_layout as layout
from nw06_retained_aperture import Aperture
import nwp_retained_geometry_recipe as geometry
import nw06_retained_shell_wire as shell
import nw06_retained_dots as dots
import nwp_retained_spatial as spatial
from nwp_raster import require


def read_header(payload, version=8):
    """Return immutable actual u32 directories after bounded validation."""
    require(128 <= len(payload) <= 4*layout.MAX_WORDS and len(payload) % 4 == 0,
            "RDL8 table byte capacity")
    words = struct.unpack('<'+'I'*(len(payload)//4), payload)
    h = words[:32]
    magic, actual_version, total, owner, draws, g, images, materials, models, batches, instances, lights, shadow, caster = h[:14]
    require(version in (8,9,10,11) and (magic,actual_version) == (
                {8:abi.V8_DRAW_MAGIC,9:abi.V9_DRAW_MAGIC,10:abi.V10_DRAW_MAGIC,11:abi.V11_DRAW_MAGIC}[version], version)
            and owner and total == len(words)
            and 1 <= draws <= abi.MAX_DRAWS and 1 <= g <= 4 and 1 <= images <= 4 and 1 <= materials <= 4
            and 1 <= models <= 8 and 1 <= batches <= 12 and batches <= instances <= 32*batches
            and 1 <= lights <= 8 and shadow < 1 << lights and shadow.bit_count() <= 4 and caster < 1 << batches
            and 1 <= h[14] <= 16384 and 1 <= h[15] <= 2048 and 1 <= h[16] <= 131072
            and 1 <= h[17] <= 262144 and not any(h[31 if version == 11 else 30 if version >= 9 else 24:])
            and (version != 11 or h[30] not in (0,owner)),
            f"RDL{version} header inventory or capacity")
    if version >= 9:
        Aperture(h[24:26], h[26:28], h[28:30])
    offsets = (32,32+12*g,32+12*g+8*images,32+12*g+8*images+16*materials,
               32+12*g+8*images+16*materials+8*batches,
               32+12*g+8*images+16*materials+8*batches+instances)
    require(h[18:24] == offsets and total == offsets[-1]+32*draws, "RDL8 directory offsets or trailing words")
    sections = tuple(tuple(words[at+stride*i:at+stride*(i+1)] for i in range(count))
        for at,stride,count in zip(offsets,(12,8,16,8,1,32),(g,images,materials,batches,instances,draws),strict=True))
    geos, image_rows, material_rows, batch_rows, palette_rows, draw_rows = sections
    triangles = prototypes = image_bytes = 0
    for i,row in enumerate(geos):
        require(row[0] == i and row[1] and row[2] in ((1,2,3) if version>=10 else (1,2)) and row[3] == row[5] == 3*triangles
                and row[4] == row[6] and row[4] > 0 and row[4] % 3 == 0 and row[7] <= 65535 and row[8] <= 65535
                and 1 <= row[9] <= 64 and 1 <= row[10] <= 2048 and row[11] == 0,
                "RDL8 geometry directory span or producer kind")
        if row[2]==3:
            require(row[4] in (144,576,2304) and row[8:11]==(0,1,1),'RDL10 canonical shell directory')
        triangles += row[4]//3; prototypes += row[9]
    require(triangles == h[14] and prototypes <= 64, "RDL8 stored geometry or aggregate prototype capacity")
    for i,row in enumerate(image_rows):
        _,image,work_a,work_b,width,height,branches,mips = row
        require(row[0] == i and image and work_a and work_b and 2 <= width <= 1024 and width == height
                and not width & (width-1) and branches in ((1,2) if version>=10 else (1,)) and mips == width.bit_length(),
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
    plan = layout.plan(geos,dimensions,materials,batches,h[8],h[11],h[12],version=10 if shape.version>=10 else 8)
    return plan.with_aperture(shape.aperture) if shape.version >= 9 else plan


def relocate(payload, resource_ids, root_ids, shader_ids, version=8):
    shape = read_header(payload, version)
    words = list(struct.unpack('<'+'I'*(len(payload)//4),payload))
    h = shape.header
    words[3] = resource_ids[h[3]]
    if version == 11:
        words[30] = resource_ids[h[30]]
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
    v10=r.pass_family in abi.V10_FAMILIES
    v9 = r.pass_family in abi.V9_FAMILIES or v10
    init,surface=(abi.V10_INIT,abi.V10_SURFACE) if v10 else ((abi.V9_INIT,abi.V9_SURFACE) if v9 else (abi.V8_INIT,abi.V8_SURFACE))
    if r.pass_family == init and r.binding_slot == geometry.wire.SLOT:
        return geometry.descriptor_shape(r,owner_version=10 if v10 else (9 if v9 else 8))
    if r.binding_space or r.flags or r.array_size != 1 or r.mip_levels != 1 or r.depth:
        return False
    slot = r.binding_slot
    if r.pass_family == init:
        if r.kind != 'buffer' or r.width or r.height: return False
        if v10 and slot in (shell.SLOT,shell.WORK_A_SLOT,shell.WORK_B_SLOT,dots.SLOT):
            roles={shell.SLOT:(shell.RESOURCE_NAME,'srv',abi.UINT),dots.SLOT:(dots.RESOURCE_NAME,'srv',abi.UINT),
                   shell.WORK_A_SLOT:('shell_work_a','uav',abi.FLOAT4),shell.WORK_B_SLOT:('shell_work_b','uav',abi.FLOAT4)}
            valid_size=(r.size_bytes in (10848,40832,138784) if slot==shell.SLOT else
                        r.size_bytes==64 if slot==dots.SLOT else r.size_bytes in (32*54,32*150,32*486))
            return (r.name,r.usage,r.format)==roles[slot] and valid_size
        if v10 and slot == spatial.SLOT:
            return ((r.name,r.usage,r.format) == (spatial.RESOURCE_NAME,'srv',abi.UINT) and
                    spatial.HEADER.size + spatial.STAGE.size <= r.size_bytes <= spatial.MAX_BYTES and
                    r.size_bytes % spatial.ROW.size == 0)
        if slot == 8:
            return ((r.name,r.usage,r.format) == abi.V3_BUFFER_ROLES[0]
                    and 128 <= r.size_bytes <= 4*layout.MAX_WORDS and r.size_bytes % 4 == 0)
        if not 1 <= slot < 8 or (r.name,r.usage,r.format) != abi.V3_BUFFER_ROLES[slot]: return False
        low,high,unit = ((0,0,1),(131072,131072,131072),(96,96*16384,96),(12,12*16384,12),
                         (20,5592404,4),(32,8388608,8),(32,8388608,8),(20,20,20))[slot]
        return low <= r.size_bytes <= high and r.size_bytes % unit == 0
    camera = (2 <= r.width <= 1024 and 2 <= r.height <= 1024 and not r.width & (r.width-1)
              and not r.height & (r.height-1) and r.width*r.height <= 524288) if v9 else (
                  2 <= r.width <= 8192 and 2 <= r.height <= 8192)
    if v10 and r.name in {name for _,name in spatial.PLANES}:
        return (r.pass_family == surface and r.kind == 'texture2d' and slot == 1 and camera and
                (r.usage,r.format,r.size_bytes) == ('uav_srv',abi.RGBA8,4*r.width*r.height))
    return (r.pass_family == surface and r.kind == 'texture2d' and 0 <= slot < 4
            and (r.name,r.usage,r.format) == abi.V3_TARGET_ROLES[slot] and r.size_bytes == 4*r.width*r.height
            and (camera if slot < 2 else (r.width,r.height) == (512,512)))


@dataclass(frozen=True)
class Recipe:
    resource:int
    size:int
    owner:int
    ordinal:int
    role:int
    header:tuple


def read_recipe(parameter):
    require(parameter.type in (shell.TYPE,dots.TYPE),'RDL10 explicit typed recipe required')
    header=(shell.decode_payload if parameter.type==shell.TYPE else dots.decode_payload)(parameter.value)
    require((parameter.name,parameter.phase,parameter.component_count*4,parameter.timeline_start_frame,
             parameter.timeline_end_frame,parameter.timeline_step,parameter.timeline_interpolation)==
            (f'nw.buffer.init.{parameter.parameter_id}','initialization',len(parameter.value),0,0,0,'none'),
            'RDL10 typed recipe parameter association')
    return Recipe(parameter.parameter_id,len(parameter.value),header[2],header[3],5 if parameter.type==shell.TYPE else 6,header)


def relocate_recipe(payload,resource_ids,kind):
    header=(shell.decode_payload if kind==shell.TYPE else dots.decode_payload)(payload)
    data=bytearray(payload);struct.pack_into('<I',data,8,resource_ids[header[2]])
    return bytes(data)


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


def _computes(shape):
    rows = shape.draws
    prefix = f'RetainedV{shape.version}'
    result = [abi.ComputeRole(500+i,50,prefix+'ArgsCS','init',(1,1,1),(1,1,1),
                              (abi.TABLE,row[abi.ARGUMENT]),'arguments',i) for i,row in enumerate(rows)]
    result.append(abi.ComputeRole(600,52,'RetainedAttenuationCS','init',(64,1,1),(512,1,1),(abi.ATTENUATION,),'attenuation'))
    for i,row in enumerate(shape.geometries):
        if shape.version>=10 and row[2]==3:
            depth,aliases=layout.shell_shape(row)
            phases=[(610,prefix+'ShellSeedCS',2*aliases,shell.WORK_B,shell.WORK_A)]
            source,target=shell.WORK_A,shell.WORK_B
            for level in range(1,depth+1):
                phases.append((610+level,prefix+f'ShellStep{level}CS',12*((1<<level)+1)**2,source,target))
                source,target=target,source
            phases.append((614,prefix+'ShellEmitCS',row[4],source,target))
            result.extend(abi.ComputeRole(ident,shell.ROOT,entry,'init',(64,1,1),((count+63)//64,1,1),
                          (abi.VERTICES,abi.INDICES,a,b,abi.TABLE,150+i),'shell',i)
                          for ident,entry,count,a,b in phases)
            continue
        result.append(abi.ComputeRole(601+i,51,prefix+('StaticGroupCS' if row[2] == 1 else 'DeformedGroupCS'),
            'init',(64,1,1),((row[4]+63)//64,1,1),(abi.VERTICES,abi.INDICES,abi.TABLE,150+i),'group',i))
    return tuple(result)


def _dots_chain(cursor,bank,width,height):
    image=100+3*bank
    stages=[('RetainedV10DotsClear15CS',width*height,64),('RetainedV10DotsScatter15CS',1,1),
            ('RetainedImageStore15CS',width*height,64)]
    stages.extend(('RetainedImageMip15CS',w*h,64) for _,w,h in abi.static_mip_layout(width,height)[1:])
    for ordinal,(entry,count,group) in enumerate(stages):
        cursor.dispatch(abi.ComputeRole(700+32*bank+ordinal,60+bank,entry,'init',(group,1,1),
                        ((count+group-1)//group,1,1),(image+1,image+2,image,160+bank),'dots',bank,ordinal))


def validate_bank(package, table, actual_rows, resources, roots, shaders, created, uploads, bodies, shape, recipes):
    from nwp_retained import Program, RetainedBank, _check_creation, _reference
    from nwp_retained_v3 import _image_chain
    h = shape.header
    expected_recipes={(5 if row[2]==3 else 3,i) for i,row in enumerate(shape.geometries)}
    if shape.version>=10:expected_recipes|={(6,i) for i,row in enumerate(shape.images) if row[6]==2}
    post = recipes.get((7,0))
    if shape.version == 11:
        expected_recipes.add((7,0))
        require(post is not None and (post.resource,post.owner,post.storage,post.active) ==
                (h[30],table,shape.aperture.storage,shape.aperture.viewport[2:]), 'RDLB spatial post association')
    require(h[3] == table and recipes and set(recipes) == expected_recipes, "RDLA exact geometry/image owner set" if shape.version == 10 else "RDL8 exact geometry owner set")
    plan = _canonical(shape)
    rows = plan.draws
    p = Program(resources,roots,shaders,plan.version)
    p.shell_geometries=frozenset(i for i,row in enumerate(shape.geometries) if row[2]==3)
    p.bind('resource_ref',abi.TABLE,table)
    for i,row in enumerate(shape.geometries):
        recipe = recipes[5 if row[2]==3 else 3,i]
        require(recipe.owner==table and recipe.resource==row[1],'RDL8 geometry directory owner differs')
        if row[2]==3:
            require(recipe.header[3:7]==(i,layout.shell_shape(row)[0],row[7],0),
                    'RDL10 shell directory differs from canonical packet')
        else:
            require((2 if recipe.deformed else 1)==row[2] and 3*len(recipe.tables['TriangleFace'])==row[4] and
                    len(recipe.tables['Primitive'])==row[9] and len(recipe.tables['Placement'])==row[10],
                    'RDL8 geometry directory differs from canonical packet')
        p.bind('resource_ref',150+i,recipe.resource)
    for i,row in enumerate(shape.images):
        for offset in range(3): p.bind('resource_ref',100+3*i+offset,row[1+offset])
        if shape.version>=10 and row[6]==2:
            recipe=recipes[6,i]
            require(recipe.owner==table and recipe.ordinal==i and recipe.header[4:6]==row[4:6],
                    'RDL10 Dots directory differs from canonical packet')
            p.bind('resource_ref',160+i,recipe.resource)
    for expected,actual in zip(rows,actual_rows,strict=True):
        for i,(requested,supplied) in enumerate(zip(expected,astuple(actual)[:27]+actual.reserved,strict=True)):
            kind = ('resource_ref' if i in abi.RESOURCE_WORDS else 'shader_ref' if i in abi.SHADER_WORDS
                    else 'root_signature_ref' if i in abi.ROOT_WORDS else 'u32')
            p.bind(kind,requested,supplied)
    if post is not None:
        p.bind('resource_ref',spatial.RESOURCE,post.resource)
    p.rootspec = {role.id:role for role in layout.roots(plan,post)}
    color = resources[p.ids['resource_ref'][abi.COLOR]]
    aperture = plan.aperture
    storage = aperture.storage if aperture is not None else (color.width,color.height)
    extent = aperture.present if aperture is not None else storage
    require(min(extent) >= 2 and resources[abi.PRESENTED].size_bytes == 16*extent[0]*extent[1],
            f'RDL{plan.version} output extent')
    if aperture is not None:
        for axis, value in zip(('width', 'height'), extent, strict=True):
            records = [row for row in package.parameters if row.name == f'nw05.present.{axis}']
            require(len(records) == 1 and (records[0].type, records[0].phase, records[0].component_count,
                    records[0].value) == ('uint', 'initialization', 1, struct.pack('<I', value)),
                    'RDL9 present extent differs from the declared canvas')
    init = package.initialization
    reference = ('u32',0),('string','cbv_srv_uav'),_reference('resource',table)
    anchors = [i-1 for i,op in enumerate(init) if i > 0 and op.opcode == 'init.set_descriptor_table'
               and tuple((a.type,a.value) for a in op.operands) == reference]
    require(anchors and table in uploads and table in created['resource_ref']
            and created['resource_ref'][table] < uploads[table] < anchors[0], 'RDL8 table upload must precede arguments')
    begin = anchors[0]
    cursor = p.cursor(init,begin,len(init))
    for role in _computes(plan): cursor.dispatch(role)
    for i,row in enumerate(shape.images):
        if shape.version>=10 and row[6]==2:_dots_chain(cursor,i,*row[4:6])
        else:_image_chain(cursor,init,shaders,plan.version,i,*row[4:6],1 if shape.version>=10 else row[6])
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
    cursor.targets('frame',rows[at],aperture.viewport if aperture is not None else None)
    sampled = set()
    for row in rows[at:]:
        image = row[abi.IMAGE]
        if image and image not in sampled:
            cursor.barrier(8,image); sampled.add(image)
        cursor.set_root('frame',row[abi.ROOT],graphics=True); cursor.draw('frame',row)
    for role in layout.frame_computes(plan.version,extent,post):
        cursor.dispatch(role,barrier=(4,role.resources[-1]))
    require(cursor.pos == len(body), 'RDL8 extra command after output')
    init_family, surface_family, _ = plan.families
    specs = {abi.TABLE:(init_family,8,4*h[2]),abi.ATTENUATION:(init_family,1,131072),
        abi.VERTICES:(init_family,2,96*h[14]),abi.INDICES:(init_family,3,12*h[14]),
        abi.COLOR:(surface_family,0,4*storage[0]*storage[1]),abi.DEPTH:(surface_family,1,4*storage[0]*storage[1])}
    for i,row in enumerate(shape.images):
        width,height,branches = row[4:7]; image = 100+3*i
        if shape.version>=10:branches=1
        specs[image] = (init_family,4,4*sum(w*t for _,w,t in abi.static_mip_layout(width,height)))
        specs[image+1] = (init_family,5,8*width*height*branches)
        specs[image+2] = (init_family,6,8*width*height*branches)
    specs.update((150+i,(init_family,shell.SLOT if row[2]==3 else geometry.wire.SLOT,
                        recipes[5 if row[2]==3 else 3,i].size)) for i,row in enumerate(shape.geometries))
    if shape.version>=10:
        _,aliases=layout.shell_shape(next(row for row in shape.geometries if row[2]==3))
        specs.update({shell.WORK_A:(init_family,shell.WORK_A_SLOT,32*aliases),
                      shell.WORK_B:(init_family,shell.WORK_B_SLOT,32*aliases)})
        specs.update((160+i,(init_family,dots.SLOT,recipes[6,i].size)) for i,row in enumerate(shape.images) if row[6]==2)
    specs.update((row[abi.ARGUMENT],(init_family,7,20)) for row in rows)
    if depths:
        specs[abi.SHADOW_COLOR] = (surface_family,2,4*512**2)
        specs.update((depth,(surface_family,3,4*512**2)) for depth in depths)
    if post is not None:
        specs[spatial.RESOURCE] = (init_family,spatial.SLOT,post.size)
        for ident,name in spatial.PLANES:
            require(resources[p.ids['resource_ref'][ident]].name == name, 'RDLB exact spatial plane name')
            specs[ident] = (surface_family,1,4*storage[0]*storage[1])
    require(set(p.ids['resource_ref']) == {1,2,*specs}, 'RDL8 incomplete owned storage')
    for local,(family,slot,size) in specs.items():
        r = resources[p.ids['resource_ref'][local]]
        require(descriptor_shape(r) and (r.pass_family,r.binding_slot,r.size_bytes) == (family,slot,size),
                'RDL8 descriptor role or allocation size')
        if family == surface_family and slot < 2:
            require((r.width,r.height) == storage, f'RDL{plan.version} camera attachment extent differs')
    _check_creation(p,package,created,rows,begin)
    used = {kind:frozenset(mapping.values()) for kind,mapping in p.ids.items()}
    used['resource_ref'] -= {1,2}
    for kind,ids in used.items(): init_span.update(created[kind][ident] for ident in ids)
    return (RetainedBank(table,actual_rows,used['resource_ref'],used['root_signature_ref'],used['shader_ref'],body,*extent,shape.version),
            init_span,p.bindings)
