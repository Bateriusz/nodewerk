"""Independent bounded RDL7 owner, role and complete-command reader."""
from dataclasses import astuple, dataclass
import struct

import nw06_retained_layout as abi
import nw06_retained_surface_layout as layout
import nw06_retained_prototype as prototype
import nwp_retained_geometry_recipe as geometry
from nwp_raster import require


@dataclass(frozen=True)
class PrototypeBinding:
    packet: prototype.Packet
    resource: int

    @property
    def size(self):
        return len(self.packet.data)


def read_prototype(parameter):
    require((parameter.type, parameter.name, parameter.phase, parameter.timeline_start_frame,
             parameter.timeline_end_frame, parameter.timeline_step, parameter.timeline_interpolation) ==
            (prototype.TYPE, f"nw.buffer.init.{parameter.parameter_id}", "initialization", 0, 0, 0, "none")
            and parameter.parameter_id > 0 and parameter.component_count*4 == len(parameter.value),
            "retained prototype parameter shape")
    return PrototypeBinding(prototype.decode(parameter.value), parameter.parameter_id)


def read_header(payload):
    require(len(payload) >= 128, "truncated RDL7 header")
    words = struct.unpack_from("<32I", payload)
    magic, version, draws, table, groups, batches, lights, shadow = words[:8]
    triangles, caster, instances, stored, charged = words[20:24], *words[24:28]
    require(magic == abi.V7_DRAW_MAGIC and version == 7 and table and groups == 2
            and 1 <= batches <= 12 and 1 <= lights <= 8 and shadow < 1 << lights
            and shadow.bit_count() <= 4 and caster <= 3
            and draws == 6*shadow.bit_count()*caster.bit_count()+2*lights+4+batches
            and draws <= abi.MAX_DRAWS and len(payload) == 128+128*draws
            and all(triangles) and stored == sum(triangles) <= 16384
            and batches <= instances <= 2048 and charged <= 262144 and not any(words[28:]),
            "RDL7 header inventory or capacity")
    dimensions = tuple(words[8+3*i:11+3*i] for i in range(4))
    size = 0
    for width, height, branches in dimensions:
        require(2 <= width <= 1024 and width == height and not width & (width-1) and branches == 1,
                "RDL7 square one-branch image contract")
        size += 16*width*height + 4*sum(w*h for _, w, h in abi.static_mip_layout(width, height))
    require(size <= 64*1024*1024, "RDL7 aggregate image capacity")
    return words


def descriptor_shape(resource):
    r = resource
    if r.pass_family == abi.V7_INIT and r.binding_slot == geometry.wire.SLOT:
        return geometry.descriptor_shape(r, owner_version=7)
    if r.pass_family == abi.V7_INIT and r.binding_slot == prototype.SLOT:
        return ((r.name, r.kind, r.usage, r.format, r.binding_space, r.width, r.height, r.depth,
                 r.array_size, r.mip_levels, r.flags) ==
                (prototype.RESOURCE_NAME, "buffer", "srv", abi.UINT, 0, 0, 0, 0, 1, 1, 0)
                and 168 <= r.size_bytes <= 8*1024*1024 and r.size_bytes % 4 == 0)
    if r.binding_space or r.flags or r.array_size != 1 or r.mip_levels != 1:
        return False
    slot = r.binding_slot
    if r.pass_family == abi.V7_INIT:
        if (r.kind != "buffer" or r.width or r.height or r.depth or not 0 <= slot < 8
                or (r.name, r.usage, r.format) != abi.V3_BUFFER_ROLES[slot]):
            return False
        if slot == 0:
            return 256 <= r.size_bytes <= 10368 and (r.size_bytes-128) % 128 == 0
        low, high, unit = ((0, 0, 1), (131072, 131072, 131072), (96, 96*16384, 96),
                          (12, 12*16384, 12), (20, 5592404, 4), (32, 8388608, 8),
                          (32, 8388608, 8), (20, 20, 20))[slot]
        return low <= r.size_bytes <= high and r.size_bytes % unit == 0
    return (r.pass_family == abi.V7_SURFACE and r.kind == "texture2d" and not r.depth and 0 <= slot < 4
            and (r.name, r.usage, r.format) == abi.V3_TARGET_ROLES[slot]
            and r.size_bytes == 4*r.width*r.height
            and ((2 <= r.width <= 8192 and 2 <= r.height <= 8192) if slot < 2 else (r.width, r.height) == (512, 512)))


def validate_bank(package, table, actual_rows, resources, roots, shaders, created, uploads, bodies, header, recipes):
    from nwp_retained import Program, RetainedBank, _check_creation, _reference
    from nwp_retained_v3 import _image_chain
    p = Program(resources, roots, shaders, 7)
    p.bind("resource_ref", abi.TABLE, table)
    _, _, _, _, _, batch_count, light_count, shadow_mask = header[:8]
    triangles = header[20:24]
    caster_mask = header[24]
    first = 6*shadow_mask.bit_count()*caster_mask.bit_count()
    ranges = tuple((row.index_count, row.material, row.reserved[1]) for row in actual_rows[first:first+2])
    require(len(ranges) == 2 and tuple(count for count, _, _ in ranges) == tuple(3*t for t in triangles[:2])
            and ranges[0][1] != ranges[1][1]
            and all(material <= 65535 and source <= 65535 for _, material, source in ranges),
            "RDL7 lit ranges or material roles")
    batches, materials, ordered_roles = [], [ranges[0][1], ranges[1][1]], []
    category_materials = {}
    for row in actual_rows[-batch_count:]:
        proto, source = row.reserved[:2]
        category = 0 if proto == 2 else source+1
        require((proto == 2 and row.role == layout.OPAQUE_ROLE and row.instance_count == 1 and source == 0)
                or (proto == 3 and row.role == layout.ADDITIVE_ROLE and 1 <= row.instance_count <= 32 and source <= 1),
                "RDL7 surface kind, instances or pass")
        require(row.material <= 65535 and category_materials.setdefault(category, row.material) == row.material,
                "RDL7 surface material differs within a role")
        ordered_roles.append(category)
        batches.append((proto, row.material, row.instance_count, source))
    require(set(category_materials) == {0, 1, 2} and ordered_roles == sorted(ordered_roles)
            and len(set(materials+list(category_materials.values()))) == 5,
            "RDL7 requires five distinct materials in opaque/additive0/additive1 order")
    rows = layout.draw_rows(ranges, triangles, batches, light_count, shadow_mask, caster_mask)
    require(sum(row[2] for row in batches) == header[25]
            and sum(triangles[:2])+sum(triangles[b[0]]*b[2] for b in batches) <= 131072
            and sum(row[abi.INDEX_COUNT]//3*row[abi.INSTANCE_COUNT] for row in rows) == header[27],
            "RDL7 charged surface or frame work differs")
    require(recipes and set(recipes) == {(3, 0), (3, 1), (4, 2), (4, 3)},
            "RDL7 requires its four exact typed geometry owners")
    sidecars = {}
    for i, local in enumerate(layout.RECIPES):
        sidecar = recipes[(3, i) if i < 2 else (4, i)]
        count = len(sidecar.tables["TriangleFace"]) if i < 2 else sidecar.packet.triangles
        require(count == triangles[i], "RDL7 prototype count differs from the canonical packet")
        p.bind("resource_ref", local, sidecar.resource)
        sidecars[local] = sidecar
    require(sum(len(sidecars[rid].tables["Primitive"]) for rid in layout.RECIPES[:2])+2 <= 64
            and sum(len(sidecars[rid].tables["Placement"]) for rid in layout.RECIPES[:2])+header[25] <= 2048,
            "RDL7 aggregate prototype or placement capacity")
    p.rootspec = {root.id: root for root in layout.roots(light_count, shadow_mask, caster_mask)}
    for expected, actual in zip(rows, actual_rows, strict=True):
        for i, (requested, supplied) in enumerate(zip(expected, astuple(actual)[:27]+actual.reserved, strict=True)):
            kind = ("resource_ref" if i in abi.RESOURCE_WORDS else "shader_ref" if i in abi.SHADER_WORDS
                    else "root_signature_ref" if i in abi.ROOT_WORDS else "u32")
            p.bind(kind, requested, supplied)
    color = resources[p.ids["resource_ref"][abi.COLOR]]
    extent = (color.width, color.height)
    require(min(extent) >= 2 and resources[abi.PRESENTED].size_bytes == 16*extent[0]*extent[1], "RDL7 output extent")
    computes = layout.computes(rows, triangles, (), extent)
    init = package.initialization
    reference = ("u32", 0), ("string", "cbv_srv_uav"), _reference("resource", table)
    anchors = [i-1 for i, op in enumerate(init) if i > 0 and op.opcode == "init.set_descriptor_table"
               and tuple((a.type, a.value) for a in op.operands) == reference]
    require(anchors and table in uploads and created["resource_ref"][table] < uploads[table] < anchors[0],
            "RDL7 table must be created and uploaded before arguments")
    begin = anchors[0]
    cursor = p.cursor(init, begin, len(init))
    for role in computes[:-1]:
        cursor.dispatch(role)
    dimensions = tuple(header[8+3*i:11+3*i] for i in range(4))
    for i, shape in enumerate(dimensions):
        _image_chain(cursor, init, shaders, 7, i, *shape)
    init_span = set(range(begin, cursor.pos)) | {uploads[table]}
    for sidecar in sidecars.values():
        resource = sidecar.resource
        require(resource in uploads and created["resource_ref"][resource] < uploads[resource] < begin,
                "RDL7 recipe must be created and uploaded before arguments")
        init_span.add(uploads[resource])
    require(bodies and all(body == bodies[0][2] for _, _, body in bodies),
            "RDL7 has no reachable body or incompatible bank re-entry")
    body = bodies[0][2]
    cursor = p.cursor(body, 0, len(body))
    cursor.take("frame.set_timeline", ("u32", 1), ("u64", 0))
    at, casters = 0, caster_mask.bit_count()
    depths = layout.shadow_depths(shadow_mask)
    for depth in depths:
        cursor.targets("frame", {abi.TARGET_COLOR: abi.SHADOW_COLOR, abi.TARGET_DEPTH: depth,
                                 abi.VERTEX: abi.VERTICES, abi.INDEX: abi.INDICES}, (0, 0, 512, 512))
        for row in rows[at:at+casters]:
            cursor.set_root("frame", row[abi.ROOT], graphics=True)
            cursor.draw("frame", row)
        at += casters
    for depth in depths:
        cursor.barrier(8, depth)
    cursor.targets("frame", rows[at])
    sampled = set()
    for row in rows[at:]:
        image = row[abi.IMAGE]
        if image and image not in sampled:
            cursor.barrier(8, image); sampled.add(image)
        cursor.set_root("frame", row[abi.ROOT], graphics=True)
        cursor.draw("frame", row)
    cursor.dispatch(computes[-1], barrier=(4, abi.PRESENTED))
    require(cursor.pos == len(body), "unexpected command after RDL7 output")
    vertices = 3*sum(triangles)
    specs = {abi.TABLE: (abi.V7_INIT, 0, 128+128*len(rows)), abi.ATTENUATION: (abi.V7_INIT, 1, 131072),
             abi.VERTICES: (abi.V7_INIT, 2, 32*vertices), abi.INDICES: (abi.V7_INIT, 3, 4*vertices),
             abi.COLOR: (abi.V7_SURFACE, 0, 4*extent[0]*extent[1]), abi.DEPTH: (abi.V7_SURFACE, 1, 4*extent[0]*extent[1])}
    for image, (width, height, branches) in zip(layout.IMAGES, dimensions, strict=True):
        specs[image] = (abi.V7_INIT, 4, 4*sum(w*h for _, w, h in abi.static_mip_layout(width, height)))
        specs[image+1] = (abi.V7_INIT, 5, 8*width*height*branches)
        specs[image+2] = (abi.V7_INIT, 6, 8*width*height*branches)
    if depths:
        specs[abi.SHADOW_COLOR] = (abi.V7_SURFACE, 2, 4*512**2)
        specs.update((depth, (abi.V7_SURFACE, 3, 4*512**2)) for depth in depths)
    specs.update((row[abi.ARGUMENT], (abi.V7_INIT, 7, 20)) for row in rows)
    specs.update((local, (abi.V7_INIT, geometry.wire.SLOT if local < 152 else prototype.SLOT, sidecar.size))
                 for local, sidecar in sidecars.items())
    require(set(p.ids["resource_ref"]) == {1, 2, *specs}, "incomplete RDL7 owned resources")
    for local, (family, slot, size) in specs.items():
        r = resources[p.ids["resource_ref"][local]]
        require(descriptor_shape(r) and (r.pass_family, r.binding_slot, r.size_bytes) == (family, slot, size),
                "RDL7 descriptor role or checked byte capacity differs")
        if family == abi.V7_SURFACE and slot < 2:
            require((r.width, r.height) == extent, "RDL7 camera attachment extents differ")
    _check_creation(p, package, created, rows, begin)
    used = {kind: frozenset(mapping.values()) for kind, mapping in p.ids.items()}
    used["resource_ref"] -= {1, 2}
    for kind, ids in used.items():
        init_span.update(created[kind][ident] for ident in ids)
    return (RetainedBank(table, actual_rows, used["resource_ref"], used["root_signature_ref"],
                         used["shader_ref"], body, *extent, 7), init_span, p.bindings)
