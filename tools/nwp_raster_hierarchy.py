"""Closed RPT7 revision-2 directories, aspect authority and typed relocation."""

from dataclasses import dataclass
from math import gcd
import struct

import nwp_raster_skin as skin
from nwp_raster import INIT, SURFACE, UINT, _exact, _root, _shader, require
from nwp_raster_grouped import Draw as GroupedDraw

TYPE = "raster_parts_v7"
PREFIX = "nw.buffer.init."
MAGIC, REVISION = 0x37545052, 2
ROOT_VERSION, OUTPUT_VERSION = 5, 4
HEADER_WORDS, HEADER_BYTES = 36, 144
MAX_TABLE_BYTES = 6672
BANK_SLOT, ARGUMENT_SLOT, IMAGE_SLOT = 9, 17, 32
COUNTS = ((1, 4), (1, 12), (1, 8), (1, 8), (1, 8), (1, 4), (1, 64))


@dataclass(frozen=True)
class Draw(GroupedDraw):
    prototype: int
    material_id: int
    scene: int
    pass_ordinal: int


@dataclass(frozen=True)
class Table:
    header: tuple
    prototypes: tuple
    scenes: tuple
    groups: tuple
    materials: tuple
    images: tuple
    lights: tuple
    draws: tuple
    viewport: tuple
    denominator: tuple

    @property
    def table_id(self):
        return self.header[3]

    @property
    def skinned(self):
        return self.header[0] == skin.IDENTITY[0]

    @property
    def upload_ids(self):
        return (self.table_id, *(r for p in self.prototypes
                                 for r in ((self.header[37], p[2]) if p[5] == 1 else p[1:3])))

    @property
    def resource_ids(self):
        return frozenset((self.table_id, *self.header[19:25], *self.header[37:39],
                          *(r for p in self.prototypes for r in p[1:3]),
                          *(g[7] for g in self.groups), *(i[1] for i in self.images),
                          *(d.arguments for d in self.draws)))


def output_domain(width, height, aspect, pool):
    """Reconstruct the presentation domain from its independent wire operands."""
    a, b = aspect
    pw, ph = pool
    require(all(type(n) is int for n in (width, height, a, b, pw, ph)),
            "RPT7 dimensions and aspect must be integers")
    require(2 <= width <= 8192 and 2 <= height <= 8192
            and 1 <= a <= 65535 and 1 <= b <= 65535 and gcd(a, b) == 1,
            "RPT7 output dimensions or canonical aspect are invalid")
    require(all(2 <= n <= 512 and n & (n - 1) == 0 for n in pool),
            "RPT7 pool axes must be powers of two in 2..512")
    w, h = min(width, height * a // b), min(height, width * b // a)
    require(w > 0 and h > 0, "RPT7 aspect produces an empty viewport")
    gx, gy = gcd(w, 1024, pw), gcd(h, 1024, ph)
    dx, dy = 2 * w // gx, 2 * h // gy
    require(1 <= dx * dy <= 1 << 24, "RPT7 reduced presentation denominator exceeds 2^24")
    return ((width - w) // 2, (height - h) // 2, w, h), (dx, dy, dx * dy)


def _image_extent(width, height):
    require(all(2 <= n <= 256 and n & (n - 1) == 0 for n in (width, height)),
            "RPT7 image dimensions are not admitted powers of two")
    levels, texels = 1, width * height
    while width > 1 or height > 1:
        width, height = max(1, width // 2), max(1, height // 2)
        levels += 1
        texels += width * height
    return levels, texels


def decode(payload, *, skinned=False):
    header = skin.HEADER_BYTES if skinned else HEADER_BYTES
    maximum = skin.TABLE_LIMIT if skinned else MAX_TABLE_BYTES
    identity = skin.IDENTITY if skinned else (MAGIC, REVISION)
    require(type(payload) is bytes and header <= len(payload) <= maximum
            and len(payload) % 4 == 0, "RPT7 table byte extent is invalid")
    h = struct.unpack_from(f"<{header//4}I", payload)
    require(h[:3] == (*identity, len(payload)) and h[3] != 0
            and h[15:17] == (1024, 1024) and h[34:36] == (0, 0),
            "RPT7 identity, fixed scene or reserved words differ")
    require(all(lo <= count <= hi for count, (lo, hi) in zip(h[4:11], COUNTS, strict=True))
            and h[4] <= h[7] <= 2 * h[4] and h[8] <= h[7]
            and 1 <= h[11] <= 8 and 0 <= h[12] <= 2,
            "RPT7 directory counts exceed the closed contract")
    require(all(h[i] for i in (3, *range(19, 25)))
            and len({h[i] for i in (3, *range(19, 25))}) == 7,
            "RPT7 header resource owners alias or are zero")
    viewport, denominator = output_domain(h[13], h[14], h[32:34], h[17:19])
    cursor, directories = header, []
    for i, count in enumerate(h[4:11]):
        stride = 80 if i == 6 else 32
        require(h[25 + i] == cursor and cursor + stride * count <= len(payload),
                "RPT7 directory offsets are not canonical")
        rows = tuple(struct.unpack_from("<20I" if i == 6 else "<8I", payload, cursor + stride * j)
                     for j in range(count))
        require(tuple(row[0] for row in rows) == tuple(range(count)), "RPT7 row IDs must be dense")
        directories.append(rows)
        cursor += stride * count
    require(cursor == len(payload), "RPT7 table has trailing data")
    prototypes, scenes, groups, materials, images, lights, draw_rows = directories
    if skinned:
        layout = skin.Layout(*h[45:50])
        require(h[36] < len(prototypes) and h[50:] == (layout.scratch, 0)
                and prototypes[h[36]][3:6] == (layout.vertices, 6*layout.corners, 1)
                and all(row[1] == 1 for row in lights), "RPT8 actor, scratch or light differs")
    require(all(3 <= p[3] <= 65536 and 3 <= p[4] <= 98304 and p[4] % 3 == 0
                and (p[5] in (2, 3) or (skinned and p[0] == h[36])) and p[6:] == (0, 0) for p in prototypes),
            "RPT7 prototype shape/version is invalid")
    mesh_ids = tuple(r for p in prototypes for r in p[1:3])
    require(all(mesh_ids) and len(set(mesh_ids)) == len(mesh_ids), "RPT7 prototype allocations alias")
    stage_paths = []
    for i, row in enumerate(scenes):
        _, parent, stages, flags, bank, count, depth, zero = row
        require(parent <= i and 1 <= stages <= 3 and flags <= 3 and zero == 0
                and depth == (scenes[parent - 1][6] + 1 if parent else 1) and depth <= 4
                and ((bank == count == 0) or (bank != 0 and 1 <= count <= 32)),
                "RPT7 scene parent, stages, depth or bank is invalid")
        require(not parent or scenes[parent - 1][4:6] == (0, 0), "RPT7 parent may not own a bank")
        stage_paths.append(stages + (stage_paths[parent - 1] if parent else 0))
        require(stage_paths[-1] <= 8, "RPT7 expanded stage path exceeds eight")
    require(sum(s[2] for s in scenes) <= 24, "RPT7 authored stage count exceeds 24")
    prototype_materials = []
    material_at = 0
    for proto in range(len(prototypes)):
        rows = tuple(row for row in materials if row[3] == proto)
        require(1 <= len(rows) <= 2 and rows == materials[material_at:material_at + len(rows)]
                and tuple(row[4] for row in rows) == tuple(range(len(rows))),
                "RPT7 material rows must follow prototype/pass order")
        prototype_materials.append((material_at, len(rows)))
        material_at += len(rows)
    require(material_at == len(materials), "RPT7 has an unowned material")
    for row in materials:
        _, image, rid, _, _, state, policy, mask = row
        require(image < len(images) and rid == images[image][1] and policy in (0, 1)
                and 0 <= mask <= 0xffffff and state <= 0x3f and state & 3 <= 2
                and (state >> 4) <= 2 and (state & 12) in (0, 4, 12),
                "RPT7 material image, state, normal policy or mask differs")
    require({row[1] for row in materials} == set(range(len(images))), "RPT7 has an unused image")
    for row in images:
        _, _, width, height, levels, texels, recipe, signed = row
        require((levels, texels) == _image_extent(width, height)
                and 1 <= recipe <= 4 and signed == int(recipe != 1), "RPT7 image mip or recipe metadata differs")
    require(all(row[1] in (1, 2) and 1 <= row[2] <= 0xffffff and row[3:] == (0,) * 5 for row in lights),
            "RPT7 light kind, mask or reserved words differ")
    used_scenes, used_prototypes, arguments = set(), set(), set()
    expected_draws, placements = 0, 0
    for row in groups:
        group, proto, scene, first_material, count, first_draw, draw_count, bank = row
        require(proto < len(prototypes) and scene < len(scenes)
                and (first_material, count) == prototype_materials[proto]
                and first_draw == expected_draws and bank != 0 and bank == scenes[scene][4]
                and draw_count == count * scenes[scene][5], "RPT7 group directories disagree")
        used_prototypes.add(proto)
        at = scene
        while True:
            used_scenes.add(at)
            if not scenes[at][1]:
                break
            at = scenes[at][1] - 1
        p = prototypes[proto]
        for instance in range(scenes[scene][5]):
            require(expected_draws + count <= len(draw_rows), "RPT7 draw group exceeds its directory")
            argument = draw_rows[expected_draws][1]
            require(argument != 0 and argument not in arguments, "RPT7 placements alias argument storage")
            arguments.add(argument)
            for ordinal in range(count):
                d = draw_rows[expected_draws]
                m = materials[first_material + ordinal]
                require(d[:11] == (expected_draws, argument, p[1], p[2], 0, p[4], 0, p[3], bank, instance, 1)
                        and d[14:] == (m[2], group, proto, m[0], scene, ordinal),
                        "RPT7 draw changes complete mesh, placement or material order")
                expected_draws += 1
            placements += 1
    require(expected_draws == len(draw_rows) and placements <= 32
            and used_prototypes == set(range(len(prototypes))) and used_scenes == set(range(len(scenes)))
            and len({g[2] for g in groups}) == len(groups), "RPT7 has unused rows or reused leaf ownership")
    require({s[4] for s in scenes if s[4]} == {g[7] for g in groups}, "RPT7 has an unowned scene bank")
    resource_owners = (*[h[i] for i in (3, *range(19, 25))], *mesh_ids, *h[37:39],
                       *(g[7] for g in groups), *(i[1] for i in images), *arguments)
    require(all(resource_owners) and len(set(resource_owners)) == len(resource_owners),
            "RPT7 distinct resource owners alias")
    shader_ids = (*h[39:44], *(value for d in draw_rows for value in d[11:13]))
    root_ids = (*h[44:45], *(d[13] for d in draw_rows))
    require(all(shader_ids) and len(set(shader_ids)) == len(shader_ids)
            and all(root_ids) and len(set(root_ids)) == len(root_ids), "RPT7 draw role identities alias")
    return Table(h, prototypes, scenes, groups, materials, images, lights,
                 tuple(Draw(*d) for d in draw_rows), viewport, denominator)


def relocate(payload, resource_ids, root_ids, shader_ids, *, skinned=False):
    table = decode(payload, skinned=skinned)
    words = list(struct.unpack(f"<{len(payload) // 4}I", payload))

    def remap(index, mapping):
        old = words[index]
        require(old in mapping and type(mapping[old]) is int and 0 < mapping[old] <= 0xffffffff,
                "RPT7 relocation has an unresolved typed reference")
        words[index] = mapping[old]

    if skinned:
        remap(37, resource_ids)
        remap(38, resource_ids)
        for index in range(39, 44):
            remap(index, shader_ids)
        remap(44, root_ids)
    for index in (3, *range(19, 25)):
        remap(index, resource_ids)
    for kind, columns in ((0, (1, 2)), (1, (4,)), (2, (7,)), (3, (2,)), (4, (1,))):
        offset = table.header[25 + kind] // 4
        for row in range(table.header[4 + kind]):
            for col in columns:
                at = offset + 8 * row + col
                if kind != 1 or words[at]:
                    remap(at, resource_ids)
    offset = table.header[31] // 4
    for row in range(len(table.draws)):
        for col in (1, 2, 3, 8, 14):
            remap(offset + 20 * row + col, resource_ids)
        for col in (11, 12):
            remap(offset + 20 * row + col, shader_ids)
        remap(offset + 20 * row + 13, root_ids)
    relocated = struct.pack(f"<{len(words)}I", *words)
    decode(relocated, skinned=skinned)  # Reject typed maps that alias separate owners.
    return words[3], relocated


def descriptor_shape(r):
    if (r.pass_family, r.kind, r.format, r.width, r.height, r.depth, r.array_size,
            r.mip_levels, r.binding_space, r.flags) != (INIT, "buffer", UINT, 0, 0, 0, 1, 1, 0, 0):
        return False
    slot, size = r.binding_slot, r.size_bytes
    if slot == 8:
        return (r.name, r.usage) == ("parts", "srv") and 416 <= size <= skin.TABLE_LIMIT and size % 16 == 0
    if BANK_SLOT <= slot < BANK_SLOT + 8:
        return ((r.name, r.usage) == (f"instance_bank{slot - BANK_SLOT}", "uav_srv")
                and 80 <= size <= 32 * 80 and size % 80 == 0)
    if slot == ARGUMENT_SLOT:
        return r.name in {f"draw_args{i}" for i in range(32)} and r.usage == "uav" and size == 20
    return (IMAGE_SLOT <= slot < IMAGE_SLOT + 8 and (r.name, r.usage) == (f"image{slot - IMAGE_SLOT}", "uav_srv")
            and 20 <= size <= 87381 * 4 and size % 4 == 0)


def tables(parameters, resources):
    result, roots = {}, {}
    for p in parameters:
        if p.type not in (TYPE, skin.TABLE):
            continue
        table = decode(p.value, skinned=p.type == skin.TABLE)
        rid, r = table.table_id, resources.get(table.table_id)
        require(r is not None and descriptor_shape(r) and r.binding_slot == 8 and r.size_bytes == len(p.value)
                and p.parameter_id == rid and p.name == f"nw.buffer.init.{rid}" and p.phase == "initialization"
                and p.component_count * 4 == len(p.value) and rid not in result
                and (p.timeline_start_frame, p.timeline_end_frame, p.timeline_step, p.timeline_interpolation) == (0, 0, 0, "none")
                and sum(other.name == p.name for other in parameters) == 1,
                "RPT7 table does not own its exact initialization storage")
        result[rid] = table
        for draw in table.draws:
            require(draw.root not in roots, "RPT7 tables share a graphics root")
            roots[draw.root] = rid
    return result, roots


def _storage(resources, rid, slot, size):
    r = resources.get(rid)
    require(r is not None and descriptor_shape(r) and r.binding_slot == slot and r.size_bytes == size,
            "RPT7 storage has a foreign owner, slot or exact size")
    return r


def frame_prefix(body, table, color, depth, resources, roots, pipelines, bindings):
    from nwp_raster_cage import VERTEX_SLOT, INDEX_SLOT, descriptor_shape as cage_shape

    h = table.header
    require(h[19:23] == (1, 2, color, depth), "RPT7 header has foreign clock/output/attachments")
    for p in table.prototypes:
        if p[5] == 1:
            continue
        for rid, slot, size in ((p[1], VERTEX_SLOT, 32 * p[3]), (p[2], INDEX_SLOT, 4 * p[4])):
            r = resources.get(rid)
            require(r is not None and cage_shape(r) and r.binding_slot == slot and r.size_bytes == size,
                    "RPT7 prototype has foreign typed immutable storage")
    for group in table.groups:
        _storage(resources, group[7], BANK_SLOT + group[0], 80 * table.scenes[group[2]][5])
    for i, rid in enumerate(dict.fromkeys(draw.arguments for draw in table.draws)):
        require(_storage(resources, rid, ARGUMENT_SLOT, 20).name == f"draw_args{i}",
                "RPT7 placement argument order differs")
    for row in table.images:
        _storage(resources, row[1], IMAGE_SLOT + row[0], 4 * row[5])
    at, previous_mesh, shaders = 3 + (skin.PREFIX_COUNT if table.skinned else 0), None, set(h[39:44])
    for draw in table.draws:
        require(draw.vs in pipelines and pipelines[draw.vs] ==
                (draw.ps, draw.root, color, depth, table.materials[draw.material_id][5])
                and draw.root in roots, "RPT7 graphics pipeline state or ownership differs")
        _root(roots[draw.root], SURFACE, [("time", "cbv", 0), ("material", "srv", 0), ("instance", "srv", 2)],
              version=ROOT_VERSION)
        mesh = draw.vertex, draw.index
        require(len(body) >= at + 6 + int(mesh != previous_mesh), "truncated RPT7 frame")
        if mesh != previous_mesh:
            _exact(body[at], "frame.set_indexed_mesh", ("resource_ref", draw.vertex), ("resource_ref", draw.index))
            previous_mesh = mesh
            at += 1
        _exact(body[at], "frame.set_graphics_root_signature", ("root_signature_ref", draw.root))
        _exact(body[at + 1], "frame.set_graphics_root_constants", ("u32", 0), ("resource_ref", 1), ("u32", 1))
        _exact(body[at + 2], "frame.set_graphics_descriptor_table", ("u32", 1), ("string", "cbv_srv_uav"),
               ("resource_ref", draw.material))
        _exact(body[at + 3], "frame.set_graphics_descriptor_table", ("u32", 2), ("string", "cbv_srv_uav"),
               ("resource_ref", draw.instance))
        _exact(body[at + 4], "frame.set_graphics_pipeline", ("shader_ref", draw.vs))
        _exact(body[at + 5], "frame.execute_indirect", ("resource_ref", draw.arguments), ("u32", 1))
        bindings.update(((draw.root, 0, 1), (draw.root, 1, draw.material), (draw.root, 2, draw.instance)))
        shaders.update((draw.vs, draw.ps))
        at += 6
    independent = table.resource_ids - {table.table_id, *h[19:25]}
    return at, shaders, tuple(row[1] for row in table.images), independent


def prove_initialization(table, uploads, init_blocks, resources, roots, shaders, bindings):
    used_resources, used_roots, used_shaders, used_blocks, order = set(), set(), set(), set(), []

    def consume(bound, entry, count, *, root=None):
        matches = [block for block in init_blocks if block[2] == bound and shaders[block[3]].entry_point == entry]
        require(len(matches) == 1, "RPT7 requires one initializer for each declared role")
        start, rid, actual, sid, groups = matches[0]
        require(start not in used_blocks and sid not in used_shaders and groups == (count + 63) // 64
                and (rid == root if root is not None else rid not in used_roots),
                "RPT7 initializer has duplicate ownership or invalid dispatch")
        _root(roots[rid], INIT, [(resources[r].name, "srv" if r == table.table_id else "uav", resources[r].binding_slot)
                               for r in actual], version=ROOT_VERSION)
        _shader(shaders[sid], INIT, rid, entry, "cs_6_0", (64, 1, 1))
        used_resources.update(actual)
        used_roots.add(rid)
        used_shaders.add(sid)
        used_blocks.add(start)
        order.append(start)
        bindings.update((rid, index, r) for index, r in enumerate(actual))
        return rid

    for group in table.groups:
        consume((group[7],), "RasterInstanceBankCS", table.scenes[group[2]][5])
    for rid in dict.fromkeys(draw.arguments for draw in table.draws):
        consume((table.table_id, rid), "RasterArgumentsCS", 5)
    for row in table.images:
        _, rid, width, height, levels, _, _, _ = row
        root = consume((rid,), "RasterImageCS", width * height)
        # Mip roles share their image root, but every level has its own shader.
        mips = [block for block in init_blocks if block[2] == (rid,) and shaders[block[3]].entry_point == "RasterMipCS"]
        require(len(mips) == levels - 1, "RPT7 image has an incomplete mip chain")
        for block in mips:
            width, height = max(1, width // 2), max(1, height // 2)
            start, mip_root, bound, sid, groups = block
            require(mip_root == root and start not in used_blocks and sid not in used_shaders
                    and groups == (width * height + 63) // 64, "RPT7 mip dispatch or private root differs")
            _shader(shaders[sid], INIT, root, "RasterMipCS", "cs_6_0", (64, 1, 1))
            used_shaders.add(sid)
            used_blocks.add(start)
            order.append(start)
    upload_order = tuple(uploads.get(rid) for rid in table.upload_ids)
    dependency_order = (*upload_order, order[0])
    require(all(at is not None for at in upload_order) and order == sorted(order)
            and all(a < b for a, b in zip(dependency_order, dependency_order[1:])),
            "RPT7 upload and initialization dependency order differs")
    return used_resources, used_roots, used_shaders, used_blocks
