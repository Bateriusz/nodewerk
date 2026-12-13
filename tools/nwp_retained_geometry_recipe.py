"""Independent bounded reader for the RGR1 retained geometry sidecar."""

from collections import defaultdict
from dataclasses import dataclass
import struct

import nw06_retained_geometry_wire as wire
import nw06_retained_layout as abi
from nwp_raster import require


@dataclass(frozen=True)
class Rows:
    data: memoryview
    count: int
    layout: struct.Struct

    def __len__(self):
        return self.count

    def __getitem__(self, row):
        if not 0 <= row < self.count:
            raise IndexError("retained geometry recipe row outside its section")
        return self.layout.unpack_from(self.data, row*self.layout.size)

    def __iter__(self):
        return self.layout.iter_unpack(self.data)


@dataclass(frozen=True)
class Recipe:
    owner: int
    role: int
    ordinal: int
    resource: int
    size: int
    tables: dict


def descriptor_shape(resource, *, owner_version=None):
    # Shape can be checked early. Once an owner is known its exact INIT
    # family is compulsory, including after whole-film relocation.
    families = {2: abi.V2_INIT, 4: abi.V4_INIT}
    family = resource.pass_family if owner_version is None else families.get(owner_version)
    return (family in families.values() and (resource.pass_family, resource.binding_slot, resource.binding_space, resource.name,
             resource.kind, resource.usage, resource.format, resource.width, resource.height,
             resource.depth, resource.array_size, resource.mip_levels, resource.flags) ==
            (family, wire.SLOT, 0, wire.RESOURCE_NAME, "buffer", "srv", abi.UINT, 0, 0, 0, 1, 1, 0)
            and wire.HEADER.size + len(wire.SECTIONS[wire.PRODUCER])*wire.DIRECTORY_ENTRY.size <= resource.size_bytes <= wire.MAX_BYTES
            and resource.size_bytes % 4 == 0)


def decode(parameter):
    payload = parameter.value
    require((parameter.type, parameter.name, parameter.phase, parameter.timeline_start_frame,
             parameter.timeline_end_frame, parameter.timeline_step, parameter.timeline_interpolation) ==
            (wire.TYPE, f"nw.buffer.init.{parameter.parameter_id}", "initialization", 0, 0, 0, "none")
            and parameter.parameter_id > 0 and wire.HEADER.size <= len(payload) <= wire.MAX_BYTES
            and parameter.component_count * 4 == len(payload), "retained geometry recipe parameter shape")
    magic, version, role, ordinal, owner, size, count, zero = wire.HEADER.unpack_from(payload)
    require(magic == wire.MAGIC and version == wire.VERSION and role in wire.SECTIONS and owner
            and not zero and size == len(payload) and ordinal <= (1 if role == wire.PRODUCER else 0),
            "retained geometry recipe header")
    sections = wire.SECTIONS[role]
    cursor = wire.HEADER.size + wire.DIRECTORY_ENTRY.size * len(sections)
    require(count == len(sections) and cursor <= size, "retained geometry recipe directory length")
    tables = {}
    for i, (name, _, width) in enumerate(sections):
        layout = struct.Struct(f"<{width}I")
        offset, rows = wire.DIRECTORY_ENTRY.unpack_from(payload, wire.HEADER.size + i*wire.DIRECTORY_ENTRY.size)
        require(offset == cursor and rows <= (size-cursor)//layout.size, "retained geometry recipe directory bounds")
        end = cursor + rows*layout.size
        tables[name] = Rows(memoryview(payload)[cursor:end], rows, layout)
        cursor = end
    require(cursor == size, "retained geometry recipe contains trailing bytes")
    return Recipe(owner, role, ordinal, parameter.parameter_id, size, tables)


def _float(bits):
    return struct.unpack("<f", struct.pack("<I", bits))[0]


def _values(words, low, high):
    return all((bits & 0x7fffffff == 0 or bits & 0x7fffffff >= 0x00800000)
               and low <= _float(bits) <= high for bits in words)


def _scale(words):
    return _values(words, -4096, 4096) and all(bits & 0x7fffffff >= 0x37800000 for bits in words)


def _srt(words):
    return _scale(words[:3]) and _values(words[3:12], -1, 1) and _values(words[12:15], -4096, 4096)


def _face_span(tables, primitive):
    indices = tables["Primitive"]
    return indices[primitive][1], indices[primitive+1][1] if primitive+1 < len(indices) else len(tables["FaceIndex"])


def _valid_keys(kind, tessellation, ordinal, keys):
    if kind == 2:
        i = ordinal % 8
        nxt = (i+1) % 8
        if ordinal < 8:
            return keys == [(i,1,0,0), (i,0,0,0), (nxt,0,0,0), (nxt,1,0,0)]
        top = ordinal < 16
        y, side = (1, 1) if top else (0, 2)
        first, second = (nxt, i) if top else (i, nxt)
        center = (0, y, 1, side)
        return keys == [center, (first,y,0,side), (second,y,0,side), center]
    side = keys[0][3]
    if side >= (6 if kind == 0 else 2) or len(set(keys)) != 4:
        return False
    axis = side//2 if kind == 0 else 1
    plane = tessellation[axis] if kind == 0 and side & 1 else 0
    limits = tessellation if kind == 0 else (tessellation[0], 0, tessellation[1])
    return all(key[3] == side and key[axis] == plane and all(v <= n for v, n in zip(key[:3], limits, strict=True))
               for key in keys)


def _primitives(tables, producer, used_srts):
    faces, corners = tables["FaceIndex"], tables["Corner"]
    require(tables["Primitive"][0][1] == 0 and len(corners) == 4*len(faces), "geometry recipe face coverage")
    for i, (kind, first, flags, srt) in enumerate(tables["Primitive"]):
        require(kind <= (2 if producer else 1) and srt < len(tables["Scale"]), "geometry recipe primitive or SRT")
        used_srts.add(srt)
        tess = tables["Tessellation"][i]
        x, y, z = tess
        require(all(1 <= n <= 32 for n in tess) and (kind != 0 or flags <= 15)
                and (kind != 1 or (flags <= 3 and z == 1))
                and (kind != 2 or (flags == 0 and tess == (8,1,1))), "geometry recipe tessellation or flags")
        maximum = 2*(x*y + x*z + y*z) if kind == 0 else 2*x*y if kind == 1 else 24
        _, past = _face_span(tables, i)
        require(first <= past <= len(faces) and (not producer or first < past), "geometry recipe primitive face span")
        previous = -1
        for face in range(first, past):
            corner, count, ordinal = faces[face]
            require(previous < ordinal < maximum and corner == 4*face
                    and count == (3 if kind == 2 and ordinal >= 8 else 4)
                    and _valid_keys(kind, tess, ordinal, [corners[corner+j] for j in range(4)]),
                    "geometry recipe face/corner map")
            previous = ordinal


def _placement_steps(tables, producer, used_srts):
    steps, extras = tables["Step"], tables["Extra"]
    primitive_count = len(tables["Primitive"])
    expected_step = 0
    used_primitives = set()
    for i, (primitive, first, count) in enumerate(tables["Placement"]):
        require(primitive < primitive_count and (producer or primitive == i) and first == expected_step
                and count <= 48 and count <= len(steps) - first, "geometry recipe placement ownership or step span")
        expected_step += count
        used_primitives.add(primitive)
    require(len(used_primitives) == primitive_count, "geometry recipe unused primitive")
    require((len(steps) == expected_step if expected_step else len(steps) == 1 and steps[0] == (3,0,0,0)), "geometry recipe step tail")
    expected_extra = 0
    for i in range(expected_step):
        op, y, z, w = steps[i]
        if op in (0, 1, 5):
            require((y <= 255 if op != 5 else y == 0) and not w and z < len(tables["Scale"]), "geometry recipe SRT step")
            used_srts.add(z)
        elif op == 2:
            require(1 <= y <= 128 and not y & (y-1) and z == expected_extra and w == z+1 and w < len(extras)
                    and _values(extras[z], -128, 128) and _values(extras[w], 2**-16, 256), "geometry recipe selection step")
            expected_extra += 2
        elif op == 3:
            require(1 <= y <= 255 and not z and not w, "geometry recipe drop step")
        elif op == 4:
            require(not (y or z or w), "geometry recipe inversion step")
        elif op == 6:
            require(max(y,z) < len(tables["Scale"]) and w == expected_extra and w < len(extras), "geometry recipe bend operands")
            start, end, zero = extras[w]
            require(not zero and _values((start, end), -128, 128) and _float(end)-_float(start) >= 2**-16,
                    "geometry recipe bend interval")
            expected_extra += 1
            used_srts.update((y, z))
        else:
            raise ValueError("retained geometry recipe unknown step opcode")
    require((len(extras) == expected_extra if expected_extra else len(extras) == 1 and extras[0] == (0,0,0)), "geometry recipe extra tail")


def _geometry(recipe, work):
    tables = recipe.tables
    producer = recipe.role == wire.PRODUCER
    p, q, srts = (len(tables[k]) for k in ("Primitive", "Placement", "Scale"))
    work_name = "TriangleFace" if producer else "FragmentFace"
    require(work and len(tables[work_name]) == work and 0 < p <= (64 if producer else 8)
            and 0 < q <= (min(work, 2048) if producer else 8) and len(tables["FaceIndex"]) <= work
            and p == len(tables["Tessellation"]) and (producer or p == q)
            and 0 < srts <= p+96*q and srts == len(tables["Rotation"]) == len(tables["Translation"]),
            "geometry recipe common table counts")
    for scale, rotation, translation in zip(tables["Scale"], tables["Rotation"], tables["Translation"], strict=True):
        require(_scale(scale) and _values(rotation, -1, 1) and _values(translation, -4096, 4096), "geometry recipe SRT range")
    used_srts = set()
    _primitives(tables, producer, used_srts)
    _placement_steps(tables, producer, used_srts)
    require(len(used_srts) == srts, "geometry recipe unused SRT")
    return tables


def validate_producer(recipe, triangles):
    tables = _geometry(recipe, triangles)
    require(len(tables["TriangleCorners"]) == triangles and len(tables["Assembly"]) == 1
            and _srt(tables["Assembly"][0]), "geometry recipe producer assembly or triangles")
    used_placements, used_faces = set(), set()
    for (place, face), lanes in zip(tables["TriangleFace"], tables["TriangleCorners"], strict=True):
        require(place < len(tables["Placement"]), "geometry recipe triangle placement")
        first, past = _face_span(tables, tables["Placement"][place][0])
        require(first <= face < past and all(lane < tables["FaceIndex"][face][1] for lane in lanes),
                "geometry recipe triangle face or lane")
        used_placements.add(place)
        used_faces.add(face)
    require(len(used_placements) == len(tables["Placement"]) and len(used_faces) == len(tables["FaceIndex"]),
            "geometry recipe producer topology is not source-live")
    return len(used_placements)


def _branch(row):
    flags = row[0]
    require(flags <= 15 and flags & 4 and row[28:31] == (0,0,0) and _srt(row[13:28]) and _srt(row[31:46]),
            "geometry recipe receiver branch flags or SRT")
    if flags & 1:
        require(_values(row[1:4], -128, 128) and _values(row[4:7], 2**-16, 256)
                and _values(row[7:10], 2**-16, 16) and _values(row[10:13], -1, 1), "geometry recipe displacement bounds")
    else:
        require(row[1:13] == (0,)*12, "geometry recipe unselected displacement")


def _normals(tables, fragments):
    starts, neighbors = tables["NormalStart"], tables["NormalFace"]
    require(len(starts) == 4*fragments+1 and starts[0] == (0,) and len(neighbors) <= 16*fragments,
            "geometry recipe normal table counts")
    by_vertex, keys = defaultdict(list), []
    for fid, (branch, face) in enumerate(tables["FragmentFace"]):
        corner, _, _ = tables["FaceIndex"][face]
        for j in range(4):
            key = (branch, tables["Corner"][corner+j])
            by_vertex[key].append(fid)
            keys.append(key)
    tail = 0
    for i, key in enumerate(keys, 1):
        expected = by_vertex[key]
        end = tail + len(expected)
        require(len(expected) <= 4 and starts[i] == (end,) and end <= len(neighbors)
                and all(neighbors[j] == (expected[j-tail],) for j in range(tail, end)),
                "geometry recipe noncanonical or foreign normal adjacency")
        tail = end
    require(tail == len(neighbors), "geometry recipe normal adjacency tail")


def validate_receiver(recipe, counts):
    fragments = sum(counts)
    tables = _geometry(recipe, fragments)
    total_branches = len(tables["Branch"])
    require(total_branches == len(tables["Primitive"]) and len(tables["FaceIndex"]) == fragments
            and all(len(tables[name]) == len(counts) for name in
                    ("ReceiverFirst", "Shape", "MotionCenter", "Delay", "RotationRate")), "geometry recipe receiver table counts")
    branch, first = 0, 0
    for owner, count in enumerate(counts):
        delay = tables["Delay"][owner]
        shape = tables["Shape"][owner]
        require(tables["ReceiverFirst"][owner] == (first,) and _values(shape[:1], .5, 1)
                and _values(shape[1:], _float(0x3a83126f), 2) and _values(tables["MotionCenter"][owner], -128, 128)
                and all(_values((value,), low, high) for value, (low, high) in
                        zip(delay, ((0,16), (0,4), (.125,2), (0,4)), strict=True))
                and _values(tables["RotationRate"][owner], 0, 8), "geometry recipe receiver shape or motion data")
        begin_branch, fragment, past = branch, first, first+count
        while branch < total_branches and tables["Branch"][branch][0] >> 3 == owner:
            _branch(tables["Branch"][branch])
            begin, end = _face_span(tables, branch)
            require(branch-begin_branch < 4 and begin == fragment and end <= past
                    and all(tables["FragmentFace"][f] == (branch, f) for f in range(begin, end)),
                    "geometry recipe foreign receiver branch/primitive face span")
            fragment = end
            branch += 1
        require(branch > begin_branch and fragment == past, "geometry recipe receiver branch partition")
        first = past
    require(branch == total_branches, "geometry recipe unowned receiver branch")
    _normals(tables, fragments)
    expected_gradients = [struct.unpack("<3I", struct.pack("<3f", *row)) for row in wire.GRADIENTS]
    require(len(tables["Permutation"]) == 512 and len(tables["Gradients"]) == 16
            and list(tables["Permutation"]) == [(p,) for p in wire.permutation()]
            and list(tables["Gradients"]) == expected_gradients, "geometry recipe receiver noise constants")
