"""Versioned indexed draw tables and ordinary raster surface ownership."""

from dataclasses import dataclass
import struct

from nwp_raster import FLOAT4, INIT, SURFACE, UINT, _exact, _root, _shader, require

import nwp_raster_source as source

TYPE = "raster_parts_v3"
CAGE_TYPE = "raster_parts_v4"
GENERATED_TYPE = "raster_parts_v5"
TYPES = frozenset((TYPE, CAGE_TYPE, GENERATED_TYPE, source.TYPE))
PREFIX = "nw.buffer.init."
MAGIC = 0x33545052
CAGE_MAGIC = 0x34545052
GENERATED_MAGIC = 0x35545052
HEADER = struct.Struct("<4I")
ROW = struct.Struct("<16I")
STENCIL_TYPE = "raster_subdivision_stencils_v1"
STENCIL_NAME = "subdivision_stencils3"
STENCIL_ENTRY = "RasterSubdivideStencilsCS"
STENCIL_MAGIC = 0x3154534E
STENCIL_MAX_BYTES = 376 * 1024 + 44
STENCIL_OWNER = struct.Struct("<4I")


STENCIL_FINGERPRINT = "raster_subdivision_stencils_v1"


def stencil_fingerprints(parameters, roots, initialization):
    """Derive exact owner/binding records from the independently lowered INIT."""
    from hashlib import sha256

    rows = {p.parameter_id: p for p in parameters if p.type == STENCIL_TYPE}
    selected = {r.root_signature_id for r in roots if any(b.name == STENCIL_NAME for b in r.bindings)}
    if not rows and not selected:
        return []
    entries, used = {}, set()
    for at, op in enumerate(initialization):
        if op.opcode != "init.set_root_signature" or len(op.operands) != 1 or op.operands[0].value not in selected:
            continue
        root = op.operands[0].value
        require(root not in used and at+4 < len(initialization), "duplicate or incomplete stencil initialization")
        bound = []
        for number, item in enumerate(initialization[at+1:at+4]):
            require(item.opcode == "init.set_descriptor_table" and
                    tuple((a.type, a.value) for a in item.operands[:2]) ==
                    (("u32", number), ("string", "cbv_srv_uav")) and len(item.operands) == 3
                    and item.operands[2].type == "resource_ref", "stencil fingerprint binding differs")
            bound.append(item.operands[2].value)
        previous, current, owner = bound
        p = rows.get(owner)
        dispatch = initialization[at+4]
        require(p is not None and owner not in entries and dispatch.opcode == "init.dispatch" and
                tuple(a.type for a in dispatch.operands) == ("u32","u32","u32","shader_ref") and
                tuple(a.value for a in dispatch.operands[1:3]) == (1,1) and len(p.value) >= STENCIL_OWNER.size and
                STENCIL_OWNER.unpack_from(p.value, len(p.value)-STENCIL_OWNER.size) ==
                (STENCIL_MAGIC, owner, previous, current), "stencil fingerprint role, owner or dispatch differs")
        used.add(root)
        entries[owner] = {"owner": owner, "previous": previous, "position": current, "root": root,
                          "shader": dispatch.operands[3].value, "init": at,
                          "groups": dispatch.operands[0].value, "parameter_sha256": sha256(p.value).hexdigest(),
                          "table_sha256": sha256(p.value[:-STENCIL_OWNER.size]).hexdigest()}
    require(set(entries) == set(rows) and used == selected, "unclosed stencil fingerprint inventory")
    return [entries[owner] for owner in sorted(entries)]


def stencil_shape(r):
    return ((r.name, r.kind, r.usage, r.format, r.pass_family, r.binding_slot, r.binding_space,
             r.width, r.height, r.depth, r.array_size, r.mip_levels, r.flags)
            == (STENCIL_NAME, "buffer", "srv", UINT, INIT, 0, 0, 0, 0, 0, 1, 1, 0)
            and 44 < r.size_bytes <= STENCIL_MAX_BYTES and r.size_bytes % 4 == 0)


def stencil_parameter(parameter, resource):
    require(resource is not None and stencil_shape(resource)
            and parameter.name == PREFIX + str(resource.resource_id)
            and (parameter.parameter_id, parameter.type, parameter.phase, parameter.component_count * 4,
                 parameter.timeline_start_frame, parameter.timeline_end_frame, parameter.timeline_step,
                 parameter.timeline_interpolation)
            == (resource.resource_id, STENCIL_TYPE, "initialization", resource.size_bytes, 0, 0, 0, "none")
            and len(parameter.value) == resource.size_bytes, "invalid subdivision stencil parameter or descriptor")


def relocate_stencil(parameter, resources):
    magic, owner, previous, current = STENCIL_OWNER.unpack_from(parameter.value, len(parameter.value) - STENCIL_OWNER.size)
    require(magic == STENCIL_MAGIC and owner == parameter.parameter_id
            and all(key in resources for key in (owner, previous, current)), "unowned subdivision stencil relocation")
    return parameter.value[:-STENCIL_OWNER.size] + STENCIL_OWNER.pack(
        magic, resources[owner], resources[previous], resources[current])


def prove_stencil(parameter, resource, previous, current):
    stencil_parameter(parameter, resource)
    prior_count, count = previous.size_bytes // 12, current.size_bytes // 12
    faces = prior_count - 2
    require(0 < faces <= 1024 and count == 4 * faces + 2
            and resource.size_bytes == 376 * faces + 44, "subdivision stencil size or topology differs")
    raw = parameter.value
    require(STENCIL_OWNER.unpack_from(raw, len(raw) - STENCIL_OWNER.size)
            == (STENCIL_MAGIC, resource.resource_id, previous.resource_id, current.resource_id),
            "subdivision stencil names the wrong position owner")
    offsets = struct.unpack_from(f"<{count + 1}I", raw)
    terms = 45 * faces + 2
    require(offsets[0] == 0 and offsets[-1] == terms, "subdivision stencil offset endpoints differ")
    for row, (lo, hi) in enumerate(zip(offsets[:-1], offsets[1:], strict=True)):
        spans = (16, 21) if row < prior_count else (4,) if row < prior_count + faces else (10,)
        require(hi <= terms and hi - lo in spans, "subdivision stencil row shape differs")
    for index, weight in struct.iter_unpack("<2I", raw[4 * (count + 1):-STENCIL_OWNER.size]):
        require(index < prior_count and (weight <= 0x3f800000 or weight == 0x80000000),
                "subdivision stencil index or weight is out of domain")


@dataclass(frozen=True)
class Draw:
    draw_id: int
    arguments: int
    vertex: int
    index: int
    first_index: int
    index_count: int
    first_vertex: int
    vertex_count: int
    instance: int
    first_instance: int
    instance_count: int
    vs: int
    ps: int
    root: int
    material: int
    group: int

    @property
    def geometry(self):
        return (self.arguments, self.vertex, self.index, self.first_index, self.index_count,
                self.first_vertex, self.vertex_count, self.instance, self.first_instance, self.instance_count)


def decode(payload, table_type=TYPE):
    require(len(payload) >= HEADER.size, "truncated RPT3 header")
    magic, version, count, table = HEADER.unpack_from(payload)
    expected_magic = {TYPE: MAGIC, CAGE_TYPE: CAGE_MAGIC, GENERATED_TYPE: GENERATED_MAGIC, source.TYPE: source.MAGIC}[table_type]
    minimum, maximum = {GENERATED_TYPE: (3, 6), source.TYPE: (16, 16)}.get(table_type, (2, 4))
    require(magic == expected_magic and version == 1 and minimum <= count <= maximum and table
            and len(payload) == HEADER.size + ROW.size * count, "invalid RPT3 identity or extent")
    draws = tuple(Draw(*row) for row in ROW.iter_unpack(payload[HEADER.size:]))
    groups = tuple(row.group for row in draws)
    if table_type == source.TYPE:
        require(groups == tuple(row[0] for row in source.DRAW_LAYOUT), "invalid ordered source raster draw order")
    elif table_type == GENERATED_TYPE:
        require(groups == tuple(sorted(groups)) and set(groups) == {0, 1, 2}
                and all(groups.count(g) <= 2 for g in range(3)), "invalid generated raster draw order")
    else:
        require(groups in ((0, 1), (0, 0, 1), (0, 1, 1), (0, 0, 1, 1)), "invalid RPT3 group order")
    return table, draws


def relocate(payload, resource_ids, root_ids, shader_ids, table_type=TYPE):
    table, draws = decode(payload, table_type)
    local = resource_ids[table]
    result = bytearray(HEADER.pack(HEADER.unpack_from(payload)[0], 1, len(draws), local))
    for row in draws:
        result.extend(ROW.pack(row.draw_id, resource_ids[row.arguments], resource_ids[row.vertex], resource_ids[row.index],
                               row.first_index, row.index_count, row.first_vertex, row.vertex_count,
                               resource_ids[row.instance], row.first_instance, row.instance_count, shader_ids[row.vs],
                               shader_ids[row.ps], root_ids[row.root], resource_ids[row.material], row.group))
    return local, bytes(result)


def storage_shape(r):
    slot, size = r.binding_slot, r.size_bytes
    if slot in (0, 1, 2):
        return (r.name, r.usage, r.format) == (f"position{slot}", "uav_srv", UINT) and 8*12 <= size <= 4098*12 and size % 12 == 0
    if slot == 3:
        return (r.name, r.usage, r.format) == ("vertices", "uav", FLOAT4) and 8*32 <= size <= 4098*32 and size % 32 == 0
    if slot == 4:
        return (r.name, r.usage, r.format) == ("indices", "uav", UINT) and 36*4 <= size <= 24576*4 and size % 12 == 0
    if r.format != UINT:
        return False
    if slot == 8:
        return (r.name, r.usage) == ("parts", "srv") and size in (144, 208, 272)
    if slot in (9, 10):
        return (r.name, r.usage, size) == (f"instance{slot-9}", "uav_srv", 80)
    if slot in (17, 18):
        return (r.name, r.usage, size) == (f"args{slot-17}", "uav", 20)
    return (25 <= slot <= 28 and (r.name, r.usage) == (f"image{slot-25}", "uav_srv")
            and 20 <= size <= 87381*4 and size % 4 == 0)


def generated_shape(r):
    slot, size = r.binding_slot, r.size_bytes
    if slot == 3:
        return (r.name, r.usage, r.format) == ("vertices", "uav", FLOAT4) and 8*32 <= size <= 16384*32 and size % 32 == 0
    if slot == 7:
        return (r.name, r.usage, r.format) == ("position3", "uav_srv", UINT) and 8*12 <= size <= 4098*12 and size%12 == 0
    if slot == 8:
        return (r.name, r.usage, r.format) == ("parts", "srv", UINT) and 208 <= size <= 400 and (size-16)%64 == 0
    if slot in (9, 10):
        return (r.name, r.usage, r.format) == (f"instance_bank{slot-9}", "uav_srv", UINT) and 80 <= size <= 64*1024**2 and size%80 == 0
    if 17 <= slot <= 19:
        return (r.name, r.usage, r.format, size) == (f"draw_args{slot-17}", "uav", UINT, 20)
    return storage_shape(r)


def storage(resources, rid, slot=None, generated=False, ordered=False):
    r = resources.get(rid)
    require(r is not None and r.pass_family == INIT and r.kind == "buffer" and
            ((generated_shape(r) if generated else storage_shape(r)) or ordered and source.descriptor_shape(r))
            and (slot is None or r.binding_slot == slot)
            and (r.width, r.height, r.depth, r.array_size, r.mip_levels, r.binding_space, r.flags) == (0, 0, 0, 1, 1, 0, 0),
            "foreign RPT3 resource")
    return r


def tables(parameters, resources):
    result, root_index = {}, {}
    for parameter in parameters:
        if parameter.type not in TYPES:
            continue
        table, draws = decode(parameter.value, parameter.type)
        require(parameter.parameter_id == table and parameter.name == PREFIX + str(table)
                and parameter.phase == "initialization" and parameter.component_count * 4 == len(parameter.value)
                and (parameter.timeline_start_frame, parameter.timeline_end_frame,
                     parameter.timeline_step, parameter.timeline_interpolation) == (0, 0, 0, "none")
                and sum(p.name == parameter.name for p in parameters) == 1
                and storage(resources, table, 8, parameter.type == GENERATED_TYPE, parameter.type == source.TYPE).size_bytes == len(parameter.value) and table not in result,
                "RPT3 parameter does not own its exact storage")
        result[table] = draws
        for draw in draws:
            require(draw.root not in root_index, "duplicate RPT3 graphics root")
            root_index[draw.root] = table
    return result, root_index


def frame_prefix(body, draws, color, depth, vertex, index, resources, roots, pipelines, bindings, *, cage=False, generated=False):
    primary, auxiliary = draws[0], next(row for row in draws if row.group == 1)
    if generated:
        owners = tuple(next(row for row in draws if row.group == i) for i in range(3))
        carrier, repeat, room = owners
        require((vertex, index) == (carrier.vertex, carrier.index)
                and (carrier.vertex, carrier.index, carrier.instance) == (repeat.vertex, repeat.index, repeat.instance)
                and len({carrier.vertex, carrier.index, room.vertex, room.index}) == 4
                and len({row.arguments for row in owners}) == 3
                and carrier.instance != room.instance
                and carrier.instance_count == repeat.instance_count > 1 and room.instance_count == 1,
                "generated raster has foreign prototype, arguments or repeated bank ownership")
        for owner in owners:
            require(not (owner.first_index or owner.first_vertex or owner.first_instance)
                    and storage(resources, owner.vertex, 3, True).size_bytes == 32*owner.vertex_count
                    and storage(resources, owner.index, 4, True).size_bytes == 4*owner.index_count,
                    "generated raster draw must own its complete indexed prototype")
            slot = 10 if owner.group == 2 else 9
            require(storage(resources, owner.instance, slot, True).size_bytes == 80*owner.instance_count,
                    "generated raster draw exceeds its instance bank")
        require(tuple(row.material for row in draws if row.group == 0) ==
                tuple(row.material for row in draws if row.group == 1),
                "generated carrier owners disagree on the immutable materials")
    elif cage:
        from nwp_raster_cage import VERTEX_SLOT, INDEX_SLOT, descriptor_shape

        for rid, slot in ((vertex, VERTEX_SLOT), (index, INDEX_SLOT)):
            record = resources.get(rid)
            require(record is not None and record.binding_slot == slot and descriptor_shape(record),
                    "RPT4 cage draw has foreign IA storage")
        room_v = storage(resources, auxiliary.vertex, 3)
        room_i = storage(resources, auxiliary.index, 4)
        require((primary.vertex, primary.index) == (vertex, index)
                and (primary.first_vertex, primary.first_index, auxiliary.first_vertex, auxiliary.first_index) == (0, 0, 0, 0)
                and resources[vertex].size_bytes == primary.vertex_count * 32
                and resources[index].size_bytes == primary.index_count * 4
                and room_v.size_bytes == auxiliary.vertex_count * 32 and room_i.size_bytes == auxiliary.index_count * 4,
                "RPT4 groups must draw their complete private mesh banks")
    else:
        vertex_capacity = storage(resources, vertex, 3).size_bytes // 32
        index_capacity = storage(resources, index, 4).size_bytes // 4
        require((auxiliary.first_vertex, auxiliary.first_index) == (0, 0)
                and (primary.first_vertex, primary.first_index) == (auxiliary.vertex_count, auxiliary.index_count)
                and primary.first_vertex + primary.vertex_count == vertex_capacity
                and primary.first_index + primary.index_count == index_capacity,
                "RPT3 groups do not partition the shared bank")
    require(len(body) >= 4 + int(cage or generated) + 6*len(draws) + 6, "truncated grouped raster frame")
    draw_shaders = set()
    at = 3 if cage else 4
    previous_group = None
    previous_pair = (vertex, index)
    for i, draw in enumerate(draws):
        owner = owners[draw.group] if generated else (primary, auxiliary)[draw.group]
        mesh = (owner.vertex, owner.index) if cage or generated else (vertex, index)
        require(draw.draw_id == i and draw.geometry == owner.geometry and (draw.vertex, draw.index) == mesh
                and draw.first_instance == 0 and (generated or draw.instance_count == 1) and draw.vertex_count and draw.index_count
                and draw.first_index % 3 == draw.index_count % 3 == 0,
                "grouped raster pass replaces its group's owned ranges")
        if cage and previous_group != draw.group:
            _exact(body[at], "frame.set_indexed_mesh", ("resource_ref", mesh[0]), ("resource_ref", mesh[1]))
            previous_group = draw.group
            at += 1
        if generated and (draw.vertex, draw.index) != previous_pair:
            _exact(body[at], "frame.set_indexed_mesh", ("resource_ref", draw.vertex), ("resource_ref", draw.index))
            at += 1
            previous_pair = (draw.vertex, draw.index)
        if generated:
            storage(resources, draw.arguments, 17 + draw.group, True)
            image = storage(resources, draw.material, generated=True)
            require(25 <= image.binding_slot <= 28, "generated draw uses a foreign material image")
        else:
            storage(resources, draw.instance, 9 + draw.group)
            storage(resources, draw.arguments, 17 + draw.group)
            storage(resources, draw.material, 25 + i)
        require(draw.vs in pipelines and pipelines[draw.vs][:4] == (draw.ps, draw.root, color, depth)
                and draw.vs not in draw_shaders and draw.ps not in draw_shaders,
                "RPT3 pass uses a foreign graphics pipeline")
        require(generated or draw.group == 0 or pipelines[draw.vs][4] & 3 != 2, "legacy auxiliary material cannot use smooth blending")
        draw_shaders.update((draw.vs, draw.ps))
        require(draw.root in roots, "missing RPT3 graphics root")
        _root(roots[draw.root], SURFACE, [("time", "cbv", 0), ("material", "srv", 0), ("instance", "srv", 2)], version=3)
        _exact(body[at], "frame.set_graphics_root_signature", ("root_signature_ref", draw.root))
        _exact(body[at+1], "frame.set_graphics_root_constants", ("u32", 0), ("resource_ref", 1), ("u32", 1))
        _exact(body[at+2], "frame.set_graphics_descriptor_table", ("u32", 1), ("string", "cbv_srv_uav"), ("resource_ref", draw.material))
        _exact(body[at+3], "frame.set_graphics_descriptor_table", ("u32", 2), ("string", "cbv_srv_uav"), ("resource_ref", draw.instance))
        _exact(body[at+4], "frame.set_graphics_pipeline", ("shader_ref", draw.vs))
        _exact(body[at+5], "frame.execute_indirect", ("resource_ref", draw.arguments), ("u32", 1))
        bindings.update(((draw.root, 0, 1), (draw.root, 1, draw.material), (draw.root, 2, draw.instance)))
        at += 6
    return at, draw_shaders, primary, auxiliary


def prove_initialization(table, upload, draws, init_blocks, resources, roots, shaders, bindings, *, cage_uploads=(), generated=False, ordered=False,
                         stencil_payloads=None, topology_payloads=None, uploads=None):
    import nwp_raster_mesh_topology as topology
    primary, auxiliary = draws[0], next(row for row in draws if row.group == 1)
    generated = generated or ordered
    vertex, index = (auxiliary.vertex, auxiliary.index) if cage_uploads else (primary.vertex, primary.index)
    used_resources, used_roots, used_shaders, used_blocks = set(), set(), set(), set()
    order, stencil_uploads, topology_uploads, l3_storage = [], [], [], set()
    stencil_payloads = stencil_payloads or {}
    topology_payloads = topology_payloads or {}
    uploads = uploads or {}

    def entry(block):
        return shaders[block[3]].entry_point

    def single(role, predicate):
        selected = [block for block in init_blocks if entry(block) == role and predicate(block[2])]
        require(len(selected) == 1, f"RPT3 requires one {role} initializer")
        return selected[0]

    def consume(block, role, slots, count):
        start, root, bound, shader, groups = block
        require(len(bound) == len(slots) and start not in used_blocks and groups == (count + 63) // 64,
                "RPT3 initializer size or dispatch count differs")
        descriptors = []
        for parameter, (rid, slot) in enumerate(zip(bound, slots, strict=True)):
            raw = (role == STENCIL_ENTRY and parameter == 2 or role == topology.ENTRY and parameter == 3)
            r = resources[rid] if raw else storage(resources, rid, slot, generated, ordered)
            descriptors.append((r.name, "srv" if slot == 8 or raw else "uav", slot))
            bindings.add((root, parameter, rid))
        _root(roots[root], INIT, descriptors, version=source.ROOT_VERSION if ordered else 3)
        if role == STENCIL_ENTRY:
            require(root not in used_roots, "subdivision stencil root is shared within its bank")
            from nwp_package import _decode_root_signature_blob
            diagnostics, flags, version = [], [], []
            serialized = _decode_root_signature_blob(roots[root].blob, diagnostics, flags, version)
            wanted = (tuple((0, 0, index, 1, 0) for index in range(3)),
                      ((1, 1, 2, 0, 0), (1, 1, 7, 0, 0), (0, 1, 0, 0, 0)))
            require(serialized == wanted and version == [1] and flags == [0] and not diagnostics,
                    "subdivision stencil root must serialize only two UAVs and one SRV")
        if role == topology.ENTRY:
            require(root not in used_roots, "mesh topology root is shared within its bank")
            from nwp_package import _decode_root_signature_blob
            diagnostics, flags, version = [], [], []
            serialized = _decode_root_signature_blob(roots[root].blob, diagnostics, flags, version)
            wanted = (tuple((0, 0, index, 1, 0) for index in range(4)),
                      tuple((int(i < 3), 1, slot, 0, 0) for i,slot in enumerate(slots)))
            require(serialized == wanted and version == [1] and flags == [0] and not diagnostics,
                    "mesh topology root must serialize only three UAVs and one SRV")
        _shader(shaders[shader], INIT, root, role, "cs_6_0", (64, 1, 1))
        require(shader not in used_shaders, "one RPT3 initializer owns multiple roles")
        used_resources.update(bound)
        used_roots.add(root)
        used_shaders.add(shader)
        used_blocks.add(start)
        order.append(start)

    def mesh_bank(vertex, index, vertices, indices):
        finals = [b for b in init_blocks if b[2][1:3] == (vertex, index) and
                  ((entry(b) == "RasterMeshCS" and len(b[2]) == 3) or
                   (entry(b) == topology.ENTRY and len(b[2]) == 4))]
        require(len(finals) == 1, "RPT3 requires one final mesh initializer")
        final = finals[0]
        role = entry(final)
        position = storage(resources, final[2][0], generated=generated)
        if role == topology.ENTRY:
            rid = final[2][3]
            require(generated and not ordered and rid in topology_payloads and rid in uploads,
                    "missing or foreign immutable mesh topology upload")
            topology.prove(topology_payloads[rid], resources[rid], position, resources[vertex], resources[index])
            topology_uploads.append(uploads[rid])
        slots = (0, 1, 2, 7) if generated else (0, 1, 2)
        require(position.binding_slot in slots and indices % 6 == 0, "box topology uses a foreign position level")
        welded = indices // 6 + 2
        require((welded <= vertices <= 4*(indices//6) if generated else vertices == welded)
                and position.size_bytes == welded*12, "box topology differs from its final range")
        subdivisions = []
        level = slots.index(position.binding_slot)
        for i in range(level, 0, -1):
            matches = [block for block in init_blocks if len(block[2]) in (2, 3)
                       and block[2][1] == position.resource_id and entry(block) in ("RasterSubdivideCS", STENCIL_ENTRY)]
            require(len(matches) == 1, "RPT3 requires one subdivision initializer")
            block = matches[0]
            role = entry(block)
            binding_slots = (slots[i-1], slots[i])
            prior = storage(resources, block[2][0], slots[i-1], generated)
            current_count = position.size_bytes // 12
            require(current_count == 4*(prior.size_bytes//12-2)+2, "box subdivision recurrence differs")
            data_backed = role == STENCIL_ENTRY
            require(len(block[2]) == 2 + data_backed and
                    (not data_backed or generated and not ordered and i == 3),
                    "subdivision stencil role is limited to generated-group level 3")
            if i == 3:
                l3_storage.add(data_backed)
            if data_backed:
                rid = block[2][2]
                require(rid in stencil_payloads and rid in uploads, "missing immutable subdivision stencil upload")
                prove_stencil(stencil_payloads[rid], resources[rid], prior, position)
                stencil_uploads.append(uploads[rid])
                binding_slots += (0,)
            subdivisions.append((block, role, binding_slots, current_count))
            position = prior
        seed_count = position.size_bytes // 12
        require(any(2*(a*b+a*c+b*c)+2 == seed_count for a in range(1,17) for b in range(1,17) for c in range(1,17)),
                "seed is not an admitted box tessellation")
        consume(single("RasterSeedCS", lambda bound: bound == (position.resource_id,)), "RasterSeedCS", (0,), seed_count)
        for block, role, bindings_for_level, count in reversed(subdivisions):
            consume(block, role, bindings_for_level, count)
        final_slots = (slots[level], 3, 4, 0) if entry(final) == topology.ENTRY else (slots[level], 3, 4)
        consume(final, entry(final), final_slots, max(vertices, indices))

    if ordered:
        owners = tuple(next(row for row in draws if row.group == i) for i in range(5))
        for owner in (owners[2], owners[4]):
            mesh_bank(owner.vertex, owner.index, owner.vertex_count, owner.index_count)
        for i, owner in enumerate((owners[0], owners[2], owners[4])):
            consume(single("RasterInstanceBankCS", lambda bound: bound == (owner.instance,)),
                    "RasterInstanceBankCS", (source.BANK_SLOT+i,), source.BANK_COUNTS[i])
        for i, first_row in enumerate(source.FIRST_ROWS):
            arguments = draws[first_row].arguments
            consume(single("RasterArgumentsCS", lambda bound: bound == (table, arguments)),
                    "RasterArgumentsCS", (8, source.ARGUMENT_SLOT+i), 5)
        images = tuple(next(draw.material for draw in draws if resources[draw.material].binding_slot == source.IMAGE_SLOT+i)
                       for i in range(7))
    elif generated:
        room = next(draw for draw in draws if draw.group == 2)
        for owner in (primary, room):
            mesh_bank(owner.vertex, owner.index, owner.vertex_count, owner.index_count)
        for slot, owner in enumerate((primary, room), 9):
            consume(single("RasterInstanceBankCS", lambda bound: bound == (owner.instance,)),
                    "RasterInstanceBankCS", (slot,), owner.instance_count)
        for owner in (primary, auxiliary, room):
            consume(single("RasterArgumentsCS", lambda bound: bound == (table, owner.arguments)),
                    "RasterArgumentsCS", (8, 17+owner.group), 5)
        images = tuple(dict.fromkeys(draw.material for draw in draws))
    else:
        mesh_bank(vertex, index, auxiliary.vertex_count, auxiliary.index_count)
        for owner in (auxiliary, primary):
            if owner.group == 0 and not cage_uploads:
                consume(single("RasterSectionCS", lambda bound: bound == (vertex, index)),
                        "RasterSectionCS", (3, 4), max(primary.vertex_count, primary.index_count))
            private = (table, owner.instance, owner.arguments)
            consume(single("RasterInstanceCS", lambda bound: bound == private),
                    "RasterInstanceCS", (8, 9+owner.group, 17+owner.group), 20)
        images = tuple(draw.material for draw in draws)
    for slot, image in enumerate(images, source.IMAGE_SLOT if ordered else 25):
        blocks = [block for block in init_blocks if block[2] == (image,)]
        require(2 <= len(blocks) <= 9 and len({block[1] for block in blocks}) == 1,
                "RPT3 material lacks one complete private mip chain")
        counts = mip_counts(storage(resources, image, slot, generated, ordered).size_bytes, tuple(block[4] for block in blocks))
        for level, (block, count) in enumerate(zip(blocks, counts, strict=True)):
            consume(block, "RasterImageCS" if level == 0 else "RasterMipCS", (slot,), count)
    require(len(l3_storage) <= 1, "one RPT5 bank mixes legacy and immutable level 3")
    uploads = (upload, *cage_uploads, *stencil_uploads, *topology_uploads, order[0])
    require(order == sorted(order) and all(t is not None for t in uploads)
            and all(a < b for a, b in zip(uploads, uploads[1:])),
            "grouped raster upload and INIT dependency order differs")
    return used_resources, used_roots, used_shaders, used_blocks


def mip_counts(size, groups):
    for wx in range(1, 9):
        for hy in range(1, 9):
            width, height = 1 << wx, 1 << hy
            counts = [width * height]
            while width != 1 or height != 1:
                width, height = max(1, width // 2), max(1, height // 2)
                counts.append(width * height)
            if 4 * sum(counts) == size and tuple((n + 63) // 64 for n in counts) == groups:
                return counts
    require(False, "RPT3 material dimensions and mip chain differ")
