"""Wire metadata and closed validation for multipart raster version 2."""
from dataclasses import dataclass
import struct

from nw06_multipart_layout import ARGUMENT_SLOT, IMAGE_SLOT, INSTANCE_SLOT, buffer_role
from nwp_raster import (
    INIT, OUTPUT, SURFACE, FLOAT4, UINT, _args, _exact, _root, _shader, require,
)

TYPE = "raster_parts_v2"
PREFIX = "nw.buffer.init."
MAGIC = 0x32545052
HEADER = struct.Struct("<4I")
ROW = struct.Struct("<16I")
MAX_VERTICES = 8192
MAX_INDICES = 65536
MAX_INSTANCES = 32
MAX_IMAGE_SIDE = 1024


@dataclass(frozen=True)
class Part:
    part_id: int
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
    reserved: int


def decode(payload):
    require(len(payload) >= HEADER.size, "truncated raster part table")
    magic, version, count, table = HEADER.unpack_from(payload)
    require(magic == MAGIC and version == 1 and 1 <= count <= 8 and table
            and len(payload) == HEADER.size + ROW.size * count, "invalid raster part table header or size")
    parts = tuple(Part(*ROW.unpack_from(payload, HEADER.size + i * ROW.size)) for i in range(count))
    return table, parts


def relocate(payload, resource_ids, root_ids, shader_ids):
    """Relocate actual ID fields, preserving order, ranges and row identity."""
    table, parts = decode(payload)
    local = resource_ids[table]
    result = bytearray(HEADER.pack(MAGIC, 1, len(parts), local))
    for p in parts:
        result.extend(ROW.pack(p.part_id, resource_ids[p.arguments], resource_ids[p.vertex], resource_ids[p.index],
                               p.first_index, p.index_count, p.first_vertex, p.vertex_count,
                               resource_ids[p.instance], p.first_instance, p.instance_count,
                               shader_ids[p.vs], shader_ids[p.ps], root_ids[p.root],
                               resource_ids[p.material], p.reserved))
    return local, bytes(result)


def storage_shape(r):
    """Admissible descriptor sizes; exact sizes are checked within the bank."""
    slot, size = r.binding_slot, r.size_bytes
    try:
        name, usage = buffer_role(slot)
    except ValueError:
        return False
    if r.name != name or r.usage != usage or r.format != (FLOAT4 if slot == 3 else UINT):
        return False
    if slot in (0, 1, 2, 3, 4):
        unit, count = ((12, MAX_VERTICES), (24, MAX_VERTICES // 64), (24, 1),
                       (32, MAX_VERTICES), (4, MAX_INDICES))[slot]
    elif slot in (5, 6, 7):
        unit, count = (4 if slot == 5 else 8), MAX_IMAGE_SIDE ** 2
    elif slot == 8:
        return HEADER.size + ROW.size <= size <= HEADER.size + ROW.size * 8 and (size - HEADER.size) % ROW.size == 0
    elif INSTANCE_SLOT <= slot < ARGUMENT_SLOT:
        unit, count = 80, MAX_INSTANCES
    elif ARGUMENT_SLOT <= slot < IMAGE_SLOT:
        return size == 20
    else:
        unit, count = 4, (4 * MAX_IMAGE_SIDE ** 2 - 1) // 3
    return unit <= size <= unit * count and size % unit == 0


def tables(parameters, resources):
    result, root_to_table = {}, {}
    names = [p.name for p in parameters]
    for p in parameters:
        if p.type != TYPE:
            continue
        table, parts = decode(p.value)
        r = resources.get(table)
        require(r is not None and r.pass_family == INIT and r.binding_slot == 8 and storage_shape(r)
                and r.size_bytes == len(p.value) and table not in result, "foreign or repeated raster part table")
        require(names.count(p.name) == 1 and p.name == PREFIX + str(table) and p.phase == "initialization" and p.component_count * 4 == len(p.value)
                and (p.timeline_start_frame, p.timeline_end_frame, p.timeline_step, p.timeline_interpolation) == (0, 0, 0, "none"),
                "invalid raster part parameter association or phase")
        result[table] = parts
        for row in parts:
            require(row.root not in root_to_table, "two raster parts use the same graphics root")
            root_to_table[row.root] = table
    return result, root_to_table


def graphics_root(root, bindings):
    _root(root, SURFACE, bindings, version=2)


def _table(op, parameter, resource, graphics=False):
    opcode = "frame.set_graphics_descriptor_table" if graphics else "frame.set_descriptor_table"
    _exact(op, opcode, ("u32", parameter), ("string", "cbv_srv_uav"), ("resource_ref", resource))


def _resource(resources, rid, slot=None):
    r = resources.get(rid)
    require(r is not None and r.pass_family == INIT and storage_shape(r)
            and (slot is None or r.binding_slot == slot), "foreign multipart storage resource")
    return r


def _partition(ranges, start, count, capacity):
    end = start + count
    require(count and end <= capacity and all(end <= lo or start >= hi for lo, hi in ranges),
            "overlapping, empty or out-of-range raster part")
    ranges.append((start, end))


@dataclass(frozen=True)
class FrameBank:
    table: int
    vertex: int
    index: int
    color: int
    depth: int
    parts: tuple
    masks: tuple
    output_root: int
    output_shader: int
    width: int
    height: int
    body: tuple


def frame_bank(body, table, parts, color, depth, width, height, vertex, index,
               resources, roots, shaders, pipelines, bindings):
    require(len(body) == 13 + 6 * len(parts), "unexpected multipart frame operation count")
    vertex_capacity = _resource(resources, vertex, 3).size_bytes // 32
    index_capacity = _resource(resources, index, 4).size_bytes // 4
    index_ranges, vertex_ranges = [], []
    for part, row in enumerate(parts):
        require(row.part_id == part and row.reserved == 0 and (row.vertex, row.index) == (vertex, index)
                and row.first_index % 3 == row.index_count % 3 == 0, "invalid raster part ID, mesh or index alignment")
        _partition(index_ranges, row.first_index, row.index_count, index_capacity)
        _partition(vertex_ranges, row.first_vertex, row.vertex_count, vertex_capacity)
        _resource(resources, row.arguments, ARGUMENT_SLOT + part)
        instance = _resource(resources, row.instance)
        image = _resource(resources, row.material)
        require(INSTANCE_SLOT <= instance.binding_slot < ARGUMENT_SLOT and row.first_instance == 0
                and 0 < row.instance_count <= instance.size_bytes // 80 <= MAX_INSTANCES
                and IMAGE_SLOT <= image.binding_slot < IMAGE_SLOT + 8, "invalid raster part instance range or material")
        require(pipelines.get(row.vs) in ((row.ps, row.root, color, depth, state) for state in (5, 0x15, 0x25)),
                "raster part requires its own additive depth-read pipeline")
        graphics_root(roots[row.root], [("time", "cbv", 0), ("material", "srv", 0), ("instance", "srv", 1)])
        at = 4 + 6 * part
        _exact(body[at], "frame.set_graphics_root_signature", ("root_signature_ref", row.root))
        _exact(body[at + 1], "frame.set_graphics_root_constants", ("u32", 0), ("resource_ref", 1), ("u32", 1))
        _table(body[at + 2], 1, row.material, graphics=True)
        _table(body[at + 3], 2, row.instance, graphics=True)
        _exact(body[at + 4], "frame.set_graphics_pipeline", ("shader_ref", row.vs))
        _exact(body[at + 5], "frame.execute_indirect", ("resource_ref", row.arguments), ("u32", 1))
        bindings.update(((row.root, 0, 1), (row.root, 1, row.material), (row.root, 2, row.instance)))
    at = 4 + 6 * len(parts)
    out, = _args(body[at], "frame.set_root_signature", ("root_signature_ref",))
    _root(roots[out], OUTPUT, [("time", "cbv", 0), ("color", "srv", 0), ("mask0", "srv", 1),
          ("mask1", "srv", 2), ("checker", "srv", 3), ("output", "uav", 0)], version=2)
    _exact(body[at + 1], "frame.set_root_constants", ("u32", 0), ("resource_ref", 1), ("u32", 1))
    _table(body[at + 2], 1, color)
    masks = []
    for j in range(3):
        _, _, rid = _args(body[at + 3 + j], "frame.set_descriptor_table", ("u32", "string", "resource_ref"))
        require(IMAGE_SLOT <= _resource(resources, rid).binding_slot < IMAGE_SLOT + 8, "invalid raster output image")
        _table(body[at + 3 + j], 2 + j, rid)
        masks.append(rid)
    _table(body[at + 6], 5, 2)
    _exact(body[at + 7], "frame.barrier", ("u32", 4), ("resource_ref", 2))
    x, y, z, shader = _args(body[at + 8], "frame.dispatch", ("u32", "u32", "u32", "shader_ref"))
    require((x, y, z) == ((width + 7) // 8, (height + 7) // 8, 1), "wrong multipart output dispatch")
    _shader(shaders[shader], OUTPUT, out, "RasterOutputCS", "cs_6_0", (8, 8, 1))
    bindings.update((out, j, rid) for j, rid in enumerate((1, color, *masks, 2)))
    return FrameBank(table, vertex, index, color, depth, parts, tuple(masks), out, shader, width, height, body)


def _mip_pixels(size, groups):
    for wx in range(1, MAX_IMAGE_SIDE.bit_length()):
        for hy in range(1, MAX_IMAGE_SIDE.bit_length()):
            width, height = 1 << wx, 1 << hy
            pixels = [width * height]
            while width != 1 or height != 1:
                width, height = max(1, width // 2), max(1, height // 2)
                pixels.append(width * height)
            if 4 * sum(pixels) == size and tuple(_groups(n, 64) for n in pixels) == groups:
                return pixels[0]
    require(False, "multipart display size and mip chain disagree")


def _groups(count, threads):
    return (count + threads - 1) // threads


def prove_initialization(bank, upload, blocks, resources, roots, shaders, bindings):
    """Find the bank's private producer graph from owned frame and table references."""
    def entry(block):
        return shaders[block[3]].entry_point

    def producer(role, match):
        matches = [b for b in blocks if entry(b) == role and match(b[2])]
        require(len(matches) == 1, f"multipart bank requires one {role} producer for this role")
        return matches[0]

    mesh = producer("RasterMeshCS", lambda b: len(b) == 4 and b[2:] == (bank.vertex, bank.index))
    positions, reduced = mesh[2][:2]
    displace = producer("RasterDisplaceCS", lambda b: len(b) == 2 and b[1] == positions)
    height, _ = displace[2]
    bounds = producer("RasterBoundsCS", lambda b: len(b) == 2 and b[0] == positions)
    _, partial = bounds[2]
    center = producer("RasterCenterCS", lambda b: b == (partial, reduced))
    height_store = producer("RasterStoreCS", lambda b: len(b) == 2 and b[1] == height)
    work_final, _ = height_store[2]
    pair_count = _resource(resources, positions, 0).size_bytes // 12
    vertices = _resource(resources, bank.vertex, 3).size_bytes // 32
    indices = _resource(resources, bank.index, 4).size_bytes // 4
    require(pair_count <= vertices and _resource(resources, partial, 1).size_bytes == 24 * _groups(pair_count, 64)
            and _resource(resources, reduced, 2).size_bytes == 24, "multipart pair bounds storage disagrees with mesh capacity")
    height_pixels = _resource(resources, height, 5).size_bytes // 4
    require(height_pixels >= 4 and height_pixels & (height_pixels - 1) == 0, "invalid multipart height extent")
    work_slot = _resource(resources, work_final).binding_slot
    require(work_slot in (6, 7), "height is not written from packed image work storage")

    # The first image branch begins with work A. Follow the contiguous blocks
    # through their height Store, then through each retained image and mips.
    height_at = blocks.index(height_store)
    first = height_at
    while first > 0 and entry(blocks[first - 1]) in ("RasterWorkCS", "RasterFilterCS"):
        first -= 1
    require(first < height_at and (upload is not None and upload < blocks[first][0]),
            "multipart table upload must precede initialization producers")
    work_a, = blocks[first][2]
    _resource(resources, work_a, 6)
    images = sorted({*bank.masks, *(p.material for p in bank.parts)}, key=lambda rid: resources[rid].binding_slot)
    instances = sorted({p.instance for p in bank.parts}, key=lambda rid: resources[rid].binding_slot)
    require([resources[r].binding_slot for r in images] == list(range(IMAGE_SLOT, IMAGE_SLOT + len(images)))
            and [resources[r].binding_slot for r in instances] == list(range(INSTANCE_SLOT, INSTANCE_SLOT + len(instances))),
            "multipart image or instance allocation has repeated or non-dense slots")

    used_resources = {bank.color, bank.depth, bank.table}
    used_roots = {bank.output_root, *(p.root for p in bank.parts)}
    used_shaders = {bank.output_shader, *(p.vs for p in bank.parts), *(p.ps for p in bank.parts)}
    used_blocks = set()
    slot_ids = {}

    def consume(block, role, slots, count, threads=64):
        start, root, bound, shader, groups = block
        require(len(bound) == len(slots) and start not in used_blocks and groups == _groups(count, threads),
                "multipart initializer has the wrong resources, dispatch size or execution count")
        declared = []
        for parameter, (rid, slot) in enumerate(zip(bound, slots)):
            r = _resource(resources, rid, slot)
            require(slot_ids.setdefault(slot, rid) == rid, "multipart initialization substituted a foreign storage slot")
            declared.append((r.name, "srv" if slot == 8 else "uav", slot))
            bindings.add((root, parameter, rid))
        _root(roots[root], INIT, declared, version=2)
        _shader(shaders[shader], INIT, root, role, "cs_6_0", (threads, 1, 1))
        require(shader not in used_shaders, "one raster shader record runs in multiple roles")
        used_blocks.add(start)
        used_roots.add(root)
        used_shaders.add(shader)
        used_resources.update(bound)

    at = first
    max_pixels = 0
    for destination in (height, *images):
        store = producer("RasterStoreCS", lambda b: len(b) == 2 and b[1] == destination)
        stop = blocks.index(store)
        require(at < stop, "multipart image lacks an ordered work stream")
        mip_end = stop + 1
        while mip_end < len(blocks) and entry(blocks[mip_end]) == "RasterMipCS" and blocks[mip_end][2] == (destination,):
            mip_end += 1
        if destination == height:
            require(mip_end == stop + 1, "displacement height must be base-level only")
            pixels = height_pixels
        else:
            pixels = _mip_pixels(resources[destination].size_bytes, tuple(b[4] for b in blocks[stop:mip_end]))
        initialized, branch_count = set(), 0
        for block in blocks[at:stop]:
            role, bound = entry(block), block[2]
            if role == "RasterWorkCS":
                require(bound == (work_a,) and branch_count < 2, "inconsistent multipart image branch")
                branch_count += 1
                consume(block, role, (6,), pixels)
            else:
                require(role == "RasterFilterCS" and len(bound) == 2 and bound[0] in initialized,
                        "multipart image filter reads uninitialized or foreign work storage")
                src = _resource(resources, bound[0]).binding_slot
                consume(block, role, (src, 13 - src), pixels)
            initialized.add(bound[-1])
        max_pixels = max(max_pixels, pixels * branch_count)
        src = _resource(resources, store[2][0]).binding_slot
        require(branch_count and store[2][0] in initialized and src in (6, 7), "multipart store reads uninitialized image work")
        slot = resources[destination].binding_slot
        consume(store, "RasterStoreCS", (src, slot), pixels)
        for block in blocks[stop + 1:mip_end]:
            # Exact per-level group counts were checked together against the
            # byte capacity above. No mip stage may target another resource.
            consume(block, "RasterMipCS", (slot,), block[4] * 64)
        at = mip_end
    require(all(resources[slot_ids[slot]].size_bytes == 8 * max_pixels for slot in (6, 7) if slot in slot_ids),
            "multipart image work allocation disagrees with the largest image")

    ordered = [(displace, "RasterDisplaceCS", (5, 0), pair_count, 64),
               (bounds, "RasterBoundsCS", (0, 1), pair_count, 64),
               (center, "RasterCenterCS", (1, 2), 1, 64),
               (mesh, "RasterMeshCS", (0, 2, 3, 4), max(vertices, indices), 64)]
    for instance in instances:
        ordered.append((producer("RasterInstanceCS", lambda b: b == (instance,)), "RasterInstanceCS",
                        (resources[instance].binding_slot,), resources[instance].size_bytes // 80, 64))
    for p in bank.parts:
        ordered.append((producer("RasterArgsCS", lambda b: b == (bank.table, p.arguments)), "RasterArgsCS",
                        (8, resources[p.arguments].binding_slot), 5, 64))
    for block, role, slots, count, threads in ordered:
        require(at < len(blocks) and blocks[at] == block, "multipart mesh and draw producers are out of sequence")
        consume(block, role, slots, count, threads)
        at += 1
    return used_resources, used_roots, used_shaders, used_blocks
