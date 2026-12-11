"""Finite RDL3/RDL5 ownership with explicit versioned families and one layout."""
from dataclasses import astuple, replace

import nw06_retained_layout as abi
from nwp_raster import _args, require


def _families(version):
    require(version in (3, 5), "unsupported static retained bank version")
    return ((abi.V5_INIT, abi.V5_SURFACE, abi.V5_OUTPUT) if version == 5 else
            (abi.V3_INIT, abi.V3_SURFACE, abi.V3_OUTPUT))


def descriptor_shape(r, *, version=3):
    init, surface, _ = _families(version)
    if r.binding_space or r.flags or r.array_size != 1 or r.mip_levels != 1:
        return False
    slot = r.binding_slot
    if r.pass_family == init:
        if r.kind != "buffer" or r.width or r.height or r.depth or not 0 <= slot < len(abi.V3_BUFFER_ROLES):
            return False
        if (r.name, r.usage, r.format) != abi.V3_BUFFER_ROLES[slot]:
            return False
        low, high, unit = ((2080,2080,2080), (131072,131072,131072),
                          (96,96*16384,96), (12,12*16384,12), (20,5592404,4),
                          (32,8388608,8), (32,8388608,8), (20,20,20))[slot]
        return low <= r.size_bytes <= high and r.size_bytes % unit == 0
    if r.pass_family != surface or r.kind != "texture2d" or r.depth or not 0 <= slot < 4:
        return False
    if (r.name, r.usage, r.format) != abi.V3_TARGET_ROLES[slot] or r.size_bytes != 4*r.width*r.height:
        return False
    return (2 <= r.width <= 8192 and 2 <= r.height <= 8192) if slot < 2 else (r.width,r.height) == (512,512)


def resource_spec(vertices, width, height, branches, extent, *, version=3):
    init, surface, _ = _families(version)
    texels = sum(w*h for _,w,h in abi.static_mip_layout(width, height))
    result = {
        abi.TABLE: (abi.V3_INIT,0,2080), abi.ATTENUATION: (abi.V3_INIT,1,131072),
        abi.VERTICES: (abi.V3_INIT,2,vertices*32), abi.INDICES: (abi.V3_INIT,3,vertices*4),
        abi.V3_IMAGE: (abi.V3_INIT,4,texels*4), abi.V3_WORK_A: (abi.V3_INIT,5,width*height*branches*8),
        abi.V3_WORK_B: (abi.V3_INIT,6,width*height*branches*8),
        abi.COLOR: (abi.V3_SURFACE,0,4*extent[0]*extent[1]),
        abi.DEPTH: (abi.V3_SURFACE,1,4*extent[0]*extent[1]),
        abi.SHADOW_COLOR: (abi.V3_SURFACE,2,4*512**2),
    }
    result.update((rid,(abi.V3_SURFACE,3,4*512**2)) for rid in abi.SHADOW_DEPTHS)
    result.update((abi.ARGUMENT_BASE+i,(abi.V3_INIT,7,20)) for i in range(16))
    families = {abi.V3_INIT: init, abi.V3_SURFACE: surface}
    return {rid: (families[family], slot, size) for rid, (family, slot, size) in result.items()}


def validate_bank(package, table, actual_rows, resources, roots, shaders, created, uploads, bodies, dimensions, *, version=3):
    from nwp_retained import Program, RetainedBank, _check_creation, _reference
    families = dict(zip(_families(3), _families(version), strict=True))
    width, height, branches = dimensions
    p = Program(resources, roots, shaders, version)
    p.bind("resource_ref", abi.TABLE, table)
    vertices, material, source_pass = actual_rows[12].vertex_count, actual_rows[12].material, actual_rows[12].reserved[1]
    require(3 <= vertices <= 3*16384 and vertices % 3 == 0 and material <= 65535 and source_pass <= 65535,
            f"RDL{version} static mesh capacity or material/source pass")
    rows = abi.static_draw_rows(vertices, material, source_pass)
    for expected, actual in zip(rows, actual_rows, strict=True):
        flat = astuple(actual)[:27] + actual.reserved
        for i, (requested, supplied) in enumerate(zip(expected, flat, strict=True)):
            kind = ("resource_ref" if i in abi.RESOURCE_WORDS else "shader_ref" if i in abi.SHADER_WORDS
                    else "root_signature_ref" if i in abi.ROOT_WORDS else "u32")
            p.bind(kind, requested, supplied)
    color = resources[p.ids["resource_ref"][abi.COLOR]]
    extent = (color.width, color.height)
    require(min(extent) >= 2 and resources[abi.PRESENTED].size_bytes == 16*extent[0]*extent[1], f"RDL{version} output extent")
    p.rootspec = {role.id: replace(role, family=families[role.family]) for role in abi.static_roots()}
    compute = abi.static_computes(rows, vertices, (), extent)
    init = package.initialization
    table_ref = ("u32",0), ("string","cbv_srv_uav"), _reference("resource",table)
    anchors = [i-1 for i,op in enumerate(init) if i > 0 and op.opcode == "init.set_descriptor_table" and
               tuple((a.type,a.value) for a in op.operands) == table_ref]
    require(table in uploads and anchors and created["resource_ref"][table] < uploads[table] < anchors[0],
            f"RDL{version} table must be created and uploaded before argument generation")
    first = anchors[0]
    cursor = p.cursor(init, first, len(init))
    for role in compute[:-1]:
        cursor.dispatch(role)
    ordinal = 0

    def next_entry():
        # Every image stage has the same owned dense root and three descriptors.
        # This lookahead only chooses the finite role; dispatch validates all
        # operands, actual root, family, shader ID, group and exact work count.
        if cursor.pos+4 >= cursor.end:
            return None
        op = init[cursor.pos+4]
        if op.opcode != "init.dispatch" or len(op.operands) != 4:
            return None
        ref = op.operands[-1]
        if ref.type != "shader_ref" or ref.value not in shaders:
            return None
        return shaders[ref.value].entry_point

    def stage(entry, count):
        nonlocal ordinal
        require(ordinal < 29, f"RDL{version} image stage capacity")
        role = abi.ComputeRole(100+ordinal, abi.V3_IMAGE_ROOT, entry, "init", (64,1,1),
                               ((count+63)//64,1,1), (abi.V3_WORK_A,abi.V3_WORK_B,abi.V3_IMAGE), "image", ordinal)
        cursor.dispatch(role)
        ordinal += 1

    parities = []
    for _ in range(branches):
        stage("RetainedImageWorkCS", width*height)
        transforms = 0
        while next_entry() == "RetainedImageBranchAffineCS" and transforms < 4:
            stage("RetainedImageBranchAffineCS", width*height); transforms += 1
        parities.append(transforms % 2)
    require(len(set(parities)) == 1, f"RDL{version} branch transform parity differs")
    if branches == 2:
        stage("RetainedImageMergeCS", width*height)
    for axis in ("X", "Y"):
        entry = f"RetainedImageBlur{axis}CS"
        if next_entry() == entry:
            stage(entry, width*height); stage(entry, width*height)
    transforms = 0
    while next_entry() == "RetainedImageTransformCS" and transforms < 4:
        stage("RetainedImageTransformCS", width*height); transforms += 1
    stage("RetainedImageStore15CS", width*height)
    for _,w,h in abi.static_mip_layout(width, height)[1:]:
        stage("RetainedImageMip15CS", w*h)
    init_span = set(range(first, cursor.pos)) | {uploads[table]}
    require(bodies and all(body == bodies[0][2] for _,_,body in bodies),
            f"RDL{version} bank has no reachable body or incompatible re-entry")
    body = bodies[0][2]
    cursor = p.cursor(body,0,len(body))
    cursor.take("frame.set_timeline", ("u32",1), ("u64",0))
    for row in rows[:12]:
        cursor.targets("frame",row,(0,0,512,512))
        cursor.set_root("frame",row[abi.ROOT],graphics=True)
        cursor.draw("frame",row)
    for row in rows[:12]:
        cursor.barrier(8,row[abi.TARGET_DEPTH])
    cursor.targets("frame",rows[12])
    for row in rows[12:]:
        if row[abi.ROLE] == abi.POST_ROLE:
            cursor.barrier(8,abi.V3_IMAGE)
        cursor.set_root("frame",row[abi.ROOT],graphics=True)
        cursor.draw("frame",row)
    cursor.dispatch(compute[-1],barrier=(4,abi.PRESENTED))
    require(cursor.pos == len(body), f"unexpected command after RDL{version} output")
    specs = resource_spec(vertices,width,height,branches,extent,version=version)
    require(set(p.ids["resource_ref"]) == {1,2,*specs}, f"incomplete RDL{version} storage roles")
    for local,(family,slot,size) in specs.items():
        r = resources[p.ids["resource_ref"][local]]
        require(descriptor_shape(r,version=version) and (r.pass_family,r.binding_slot,r.size_bytes) == (family,slot,size),
                f"RDL{version} resource role or checked capacity differs")
        if family == p.surface_family and slot < 2:
            require((r.width,r.height) == extent,f"RDL{version} camera attachment extent differs")
    _check_creation(p,package,created,rows,first)
    used = {kind:frozenset(mapping.values()) for kind,mapping in p.ids.items()}
    used["resource_ref"] -= {1,2}
    for kind,ids in used.items():
        init_span.update(created[kind][rid] for rid in ids)
    bank = RetainedBank(table,actual_rows,used["resource_ref"],used["root_signature_ref"],used["shader_ref"],body,*extent,version)
    return bank,init_span,p.bindings
