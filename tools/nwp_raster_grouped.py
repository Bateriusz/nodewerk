"""RPT3 table and two-group surface ownership for the ordinary package."""

from dataclasses import dataclass
import struct

from nwp_raster import FLOAT4, INIT, SURFACE, UINT, _exact, _root, _shader, require

TYPE = "raster_parts_v3"
PREFIX = "nw.buffer.init."
MAGIC = 0x33545052
HEADER = struct.Struct("<4I")
ROW = struct.Struct("<16I")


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


def decode(payload):
    require(len(payload) >= HEADER.size, "truncated RPT3 header")
    magic, version, count, table = HEADER.unpack_from(payload)
    require(magic == MAGIC and version == 1 and 2 <= count <= 4 and table
            and len(payload) == HEADER.size + ROW.size * count, "invalid RPT3 identity or extent")
    draws = tuple(Draw(*row) for row in ROW.iter_unpack(payload[HEADER.size:]))
    groups = tuple(row.group for row in draws)
    require(groups in ((0, 1), (0, 0, 1), (0, 1, 1), (0, 0, 1, 1)), "invalid RPT3 group order")
    return table, draws


def relocate(payload, resource_ids, root_ids, shader_ids):
    table, draws = decode(payload)
    local = resource_ids[table]
    result = bytearray(HEADER.pack(MAGIC, 1, len(draws), local))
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


def storage(resources, rid, slot=None):
    r = resources.get(rid)
    require(r is not None and r.pass_family == INIT and r.kind == "buffer" and storage_shape(r)
            and (slot is None or r.binding_slot == slot)
            and (r.width, r.height, r.depth, r.array_size, r.mip_levels, r.binding_space, r.flags) == (0, 0, 0, 1, 1, 0, 0),
            "foreign RPT3 resource")
    return r


def tables(parameters, resources):
    result, root_index = {}, {}
    for parameter in parameters:
        if parameter.type != TYPE:
            continue
        table, draws = decode(parameter.value)
        require(parameter.parameter_id == table and parameter.name == PREFIX + str(table)
                and parameter.phase == "initialization" and parameter.component_count * 4 == len(parameter.value)
                and (parameter.timeline_start_frame, parameter.timeline_end_frame,
                     parameter.timeline_step, parameter.timeline_interpolation) == (0, 0, 0, "none")
                and sum(p.name == parameter.name for p in parameters) == 1
                and storage(resources, table, 8).size_bytes == len(parameter.value) and table not in result,
                "RPT3 parameter does not own its exact storage")
        result[table] = draws
        for draw in draws:
            require(draw.root not in root_index, "duplicate RPT3 graphics root")
            root_index[draw.root] = table
    return result, root_index


def frame_prefix(body, draws, color, depth, vertex, index, resources, roots, pipelines, bindings):
    primary, auxiliary = draws[0], next(row for row in draws if row.group == 1)
    vertex_capacity = storage(resources, vertex, 3).size_bytes // 32
    index_capacity = storage(resources, index, 4).size_bytes // 4
    require((auxiliary.first_vertex, auxiliary.first_index) == (0, 0)
            and (primary.first_vertex, primary.first_index) == (auxiliary.vertex_count, auxiliary.index_count)
            and primary.first_vertex + primary.vertex_count == vertex_capacity
            and primary.first_index + primary.index_count == index_capacity,
            "RPT3 groups do not partition the shared bank")
    require(len(body) >= 4 + 6*len(draws) + 6, "truncated RPT3 frame")
    draw_shaders = set()
    for i, draw in enumerate(draws):
        owner = (primary, auxiliary)[draw.group]
        require(draw.draw_id == i and draw.geometry == owner.geometry and (draw.vertex, draw.index) == (vertex, index)
                and draw.first_instance == 0 and draw.instance_count == 1 and draw.vertex_count and draw.index_count
                and draw.first_index % 3 == draw.index_count % 3 == 0,
                "RPT3 pass replaces its group's owned ranges")
        storage(resources, draw.instance, 9 + draw.group)
        storage(resources, draw.arguments, 17 + draw.group)
        storage(resources, draw.material, 25 + i)
        require(draw.vs in pipelines and pipelines[draw.vs][:4] == (draw.ps, draw.root, color, depth)
                and draw.vs not in draw_shaders and draw.ps not in draw_shaders,
                "RPT3 pass uses a foreign graphics pipeline")
        require(draw.group == 0 or pipelines[draw.vs][4] & 3 != 2, "legacy auxiliary material cannot use smooth blending")
        draw_shaders.update((draw.vs, draw.ps))
        require(draw.root in roots, "missing RPT3 graphics root")
        _root(roots[draw.root], SURFACE, [("time", "cbv", 0), ("material", "srv", 0), ("instance", "srv", 2)], version=3)
        at = 4 + 6*i
        _exact(body[at], "frame.set_graphics_root_signature", ("root_signature_ref", draw.root))
        _exact(body[at+1], "frame.set_graphics_root_constants", ("u32", 0), ("resource_ref", 1), ("u32", 1))
        _exact(body[at+2], "frame.set_graphics_descriptor_table", ("u32", 1), ("string", "cbv_srv_uav"), ("resource_ref", draw.material))
        _exact(body[at+3], "frame.set_graphics_descriptor_table", ("u32", 2), ("string", "cbv_srv_uav"), ("resource_ref", draw.instance))
        _exact(body[at+4], "frame.set_graphics_pipeline", ("shader_ref", draw.vs))
        _exact(body[at+5], "frame.execute_indirect", ("resource_ref", draw.arguments), ("u32", 1))
        bindings.update(((draw.root, 0, 1), (draw.root, 1, draw.material), (draw.root, 2, draw.instance)))
    return 4 + 6*len(draws), draw_shaders, primary, auxiliary


def prove_initialization(table, upload, draws, init_blocks, resources, roots, shaders, bindings):
    primary, auxiliary = draws[0], next(row for row in draws if row.group == 1)
    vertex, index = primary.vertex, primary.index
    used_resources, used_roots, used_shaders, used_blocks = set(), set(), set(), set()
    order = []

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
            r = storage(resources, rid, slot)
            descriptors.append((r.name, "srv" if slot == 8 else "uav", slot))
            bindings.add((root, parameter, rid))
        _root(roots[root], INIT, descriptors, version=3)
        _shader(shaders[shader], INIT, root, role, "cs_6_0", (64, 1, 1))
        require(shader not in used_shaders, "one RPT3 initializer owns multiple roles")
        used_resources.update(bound)
        used_roots.add(root)
        used_shaders.add(shader)
        used_blocks.add(start)
        order.append(start)

    final = single("RasterMeshCS", lambda bound: len(bound) == 3 and bound[1:] == (vertex, index))
    position = storage(resources, final[2][0])
    level = position.binding_slot
    require(0 <= level <= 2 and auxiliary.vertex_count == auxiliary.index_count // 6 + 2
            and auxiliary.index_count % 6 == 0 and position.size_bytes == auxiliary.vertex_count*12,
            "RPT3 box topology differs from its final range")
    subdivisions = []
    for slot in range(level, 0, -1):
        block = single("RasterSubdivideCS", lambda bound: len(bound) == 2 and bound[1] == position.resource_id)
        prior = storage(resources, block[2][0], slot-1)
        current_count = position.size_bytes // 12
        require(current_count == 4*(prior.size_bytes//12-2)+2, "RPT3 box subdivision recurrence differs")
        subdivisions.append((block, slot, current_count))
        position = prior
    seed_count = position.size_bytes // 12
    require(any(2*(a*b+a*c+b*c)+2 == seed_count for a in range(1,17) for b in range(1,17) for c in range(1,17)),
            "RPT3 seed is not an admitted box tessellation")
    consume(single("RasterSeedCS", lambda bound: bound == (position.resource_id,)), "RasterSeedCS", (0,), seed_count)
    for block, slot, count in reversed(subdivisions):
        consume(block, "RasterSubdivideCS", (slot-1, slot), count)
    consume(final, "RasterMeshCS", (level, 3, 4), max(auxiliary.vertex_count, auxiliary.index_count))
    for owner in (auxiliary, primary):
        if owner.group == 0:
            consume(single("RasterSectionCS", lambda bound: bound == (vertex, index)),
                    "RasterSectionCS", (3, 4), max(primary.vertex_count, primary.index_count))
        private = (table, owner.instance, owner.arguments)
        consume(single("RasterInstanceCS", lambda bound: bound == private),
                "RasterInstanceCS", (8, 9+owner.group, 17+owner.group), 20)
    for slot, draw in enumerate(draws, 25):
        image = draw.material
        blocks = [block for block in init_blocks if block[2] == (image,)]
        require(2 <= len(blocks) <= 9 and len({block[1] for block in blocks}) == 1,
                "RPT3 material lacks one complete private mip chain")
        counts = mip_counts(storage(resources, image, slot).size_bytes, tuple(block[4] for block in blocks))
        for level, (block, count) in enumerate(zip(blocks, counts, strict=True)):
            consume(block, "RasterImageCS" if level == 0 else "RasterMipCS", (slot,), count)
    require(order == sorted(order) and upload is not None and upload < order[0],
            "RPT3 upload and INIT dependency order differs")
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
