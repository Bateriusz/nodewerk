"""Versioned immutable topology for RPT5 generated-mesh initialization."""
import math
import struct
from hashlib import sha256

TYPE = "raster_mesh_topology_v1"
NAME = "mesh_topology"
ENTRY = "RasterMeshTopologyCS"
FINGERPRINT = TYPE
MAGIC = int.from_bytes(b"NMT1", "little")
TRAILER = struct.Struct("<6I")
INLINE_LIMIT = 65536
MAX_BYTES = 108 * 4096 + 12 + TRAILER.size
INIT = "compute.nw06.raster_init"
UINT = "DXGI_FORMAT_R32_UINT"
PREFIX = "nw.buffer.init."


def require(condition, reason):
    if not condition:
        # Import only on failure, after the package/raster modules have loaded.
        from nwp_raster import RasterError
        raise RasterError(reason)


def uses_table(byte_count):
    return byte_count > INLINE_LIMIT


def layout(positions, vertices, indices, zero):
    require(type(zero) is bool and indices % 6 == 0, "invalid mesh topology mode or face stride")
    faces = indices // 6
    require(0 < faces <= 4096 and positions == faces + 2 and positions <= vertices <= 4 * faces,
            "invalid generated mesh topology dimensions")
    fan = 0 if zero else 4 * (positions + 1)
    pairs = fan + 4 * indices
    corner = pairs if zero else pairs + 32 * faces
    return fan, pairs, corner, corner + 12 * vertices


def words(values):
    return b"".join(struct.pack("<I", value) for value in values)


def table_bytes(offsets, fan, pairs, corner, zero):
    return (b"" if zero else words(offsets)) + words(fan) + (
        b"" if zero else words(x for pair in pairs for x in pair)
    ) + words(x for record in corner for x in record)


def descriptor_shape(r):
    return ((r.name, r.kind, r.usage, r.format, r.pass_family, r.binding_slot, r.binding_space,
             r.width, r.height, r.depth, r.array_size, r.mip_levels, r.flags)
            == (NAME, "buffer", "srv", UINT, INIT, 0, 0, 0, 0, 0, 1, 1, 0)
            and INLINE_LIMIT + TRAILER.size < r.size_bytes <= MAX_BYTES and r.size_bytes % 4 == 0)


def parameter_shape(p, r):
    require(r is not None and descriptor_shape(r) and p.name == PREFIX + str(r.resource_id)
            and (p.parameter_id, p.type, p.phase, 4*p.component_count, p.timeline_start_frame,
                 p.timeline_end_frame, p.timeline_step, p.timeline_interpolation)
            == (r.resource_id, TYPE, "initialization", r.size_bytes, 0, 0, 0, "none")
            and len(p.value) == r.size_bytes, "invalid mesh topology parameter or descriptor")


def owner(value):
    require(len(value) >= TRAILER.size, "short mesh topology owner")
    magic, storage, position, vertex, index, mode = TRAILER.unpack_from(value, len(value) - TRAILER.size)
    require(magic == MAGIC and mode in (0, 1) and len({storage, position, vertex, index}) == 4
            and min(storage, position, vertex, index) > 0, "invalid mesh topology owner trailer")
    return storage, position, vertex, index, mode


def relocate(p, ids):
    storage, position, vertex, index, mode = owner(p.value)
    require(storage == p.parameter_id and all(r in ids for r in (storage, position, vertex, index)),
            "unowned mesh topology relocation")
    return p.value[:-TRAILER.size] + TRAILER.pack(MAGIC, ids[storage], ids[position], ids[vertex], ids[index], mode)


def prove(p, r, position, vertex, index):
    parameter_shape(p, r)
    storage, pos, vert, ind, mode = owner(p.value)
    require((storage, pos, vert, ind) == (r.resource_id, position.resource_id, vertex.resource_id, index.resource_id),
            "mesh topology names a foreign owner")
    require(position.size_bytes % 12 == vertex.size_bytes % 32 == index.size_bytes % 4 == 0,
            "misaligned mesh topology geometry")
    positions, vertices, indices = position.size_bytes // 12, vertex.size_bytes // 32, index.size_bytes // 4
    fan, pairs, corner, end = layout(positions, vertices, indices, bool(mode))
    require(uses_table(end) and len(p.value) == end + TRAILER.size, "mesh topology byte extent differs")
    values = memoryview(p.value)
    if mode == 0:
        terms = 4 * (indices // 6)
        offsets = tuple(x for x, in struct.iter_unpack("<I", values[:fan]))
        require(offsets[0] == 0 and offsets[-1] == terms
                and all(a <= b for a,b in zip(offsets, offsets[1:])), "invalid mesh topology offsets")
        require(all(a < positions and b < positions for a,b in struct.iter_unpack("<II", values[pairs:corner])),
                "mesh topology pair position is out of range")
    require(all(i < vertices for i, in struct.iter_unpack("<I", values[fan:pairs])),
            "mesh topology fan index is out of range")
    require(all(i < positions and math.isfinite(u) and math.isfinite(v)
                for i,u,v in struct.iter_unpack("<Iff", values[corner:end])),
            "mesh topology corner position or UV is out of range")


def fingerprints(parameters, roots, initialization):
    selected = {root.root_signature_id for root in roots if any(b.name == NAME for b in root.bindings)}
    params = {p.parameter_id:p for p in parameters if p.type == TYPE}
    seen, records = set(), {}
    for at, op in enumerate(initialization):
        if op.opcode != "init.set_root_signature" or len(op.operands) != 1 or op.operands[0].value not in selected:
            continue
        root = op.operands[0].value
        require(root not in seen and at + 5 < len(initialization), "duplicate or incomplete topology root")
        binding = []
        for number, item in enumerate(initialization[at+1:at+5]):
            require(item.opcode == "init.set_descriptor_table" and len(item.operands) == 3 and
                    tuple((a.type, a.value) for a in item.operands[:2]) ==
                    (("u32", number), ("string", "cbv_srv_uav")) and item.operands[2].type == "resource_ref",
                    "topology fingerprint binding differs")
            binding.append(item.operands[2].value)
        position, vertex, index, storage = binding
        p = params.get(storage)
        dispatch = initialization[at+5]
        require(p is not None and storage not in records and dispatch.opcode == "init.dispatch" and
                tuple(a.type for a in dispatch.operands) == ("u32","u32","u32","shader_ref") and
                tuple(a.value for a in dispatch.operands[1:3]) == (1,1), "topology fingerprint dispatch differs")
        bound = owner(p.value)
        require(bound[:4] == (storage, position, vertex, index), "topology fingerprint owner differs")
        seen.add(root)
        records[storage] = dict(owner=storage, position=position, vertex=vertex, index=index,
                                root=root, shader=dispatch.operands[3].value, init=at,
                                groups=dispatch.operands[0].value, normal_mode=bound[4],
                                parameter_sha256=sha256(p.value).hexdigest(),
                                table_sha256=sha256(p.value[:-TRAILER.size]).hexdigest())
    require(seen == selected and records.keys() == params.keys(), "unclosed topology fingerprint inventory")
    return [records[r] for r in sorted(records)]
