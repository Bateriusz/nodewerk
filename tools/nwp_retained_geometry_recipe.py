"""Independent bounded reader for the RGR1 retained geometry sidecar."""

from collections import defaultdict
from dataclasses import dataclass
import math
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
    families = {2: abi.V2_INIT, 4: abi.V4_INIT, 6: abi.V6_INIT, 7: abi.V7_INIT}
    family = resource.pass_family if owner_version is None else families.get(owner_version)
    return (family in families.values() and (resource.pass_family, resource.binding_slot, resource.binding_space, resource.name,
             resource.kind, resource.usage, resource.format, resource.width, resource.height,
             resource.depth, resource.array_size, resource.mip_levels, resource.flags) ==
            (family, wire.SLOT, 0, wire.RESOURCE_NAME, "buffer", "srv", abi.UINT, 0, 0, 0, 1, 1, 0)
            and wire.HEADER.size + len(wire.SECTIONS[wire.PRODUCER])*wire.DIRECTORY_ENTRY.size <= resource.size_bytes <= wire.MAX_BYTES
            and resource.size_bytes % 4 == 0)


def decode(parameter, *, static_group=False):
    payload = parameter.value
    require((parameter.type, parameter.name, parameter.phase, parameter.timeline_start_frame,
             parameter.timeline_end_frame, parameter.timeline_step, parameter.timeline_interpolation) ==
            (wire.TYPE, f"nw.buffer.init.{parameter.parameter_id}", "initialization", 0, 0, 0, "none")
            and parameter.parameter_id > 0 and wire.HEADER.size <= len(payload) <= wire.MAX_BYTES
            and parameter.component_count * 4 == len(payload), "retained geometry recipe parameter shape")
    magic, version, role, ordinal, owner, size, count, zero = wire.HEADER.unpack_from(payload)
    roles = (wire.STATIC_GROUP,) if static_group else (wire.PRODUCER, wire.RECEIVER)
    require(magic == wire.MAGIC and version == wire.VERSION and role in roles and owner
            and not zero and size == len(payload) and ordinal <= (0 if role == wire.RECEIVER else 1),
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
    recipe = Recipe(owner, role, ordinal, parameter.parameter_id, size, tables)
    if static_group:
        _validate_static_group(tables)
    return recipe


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


def _static_cylinder_keys(sides, face):
    corner = face % sides
    following = (corner + 1) % sides
    if face < sides:
        return ((following, 1, 0, 0), (following, 0, 0, 0), (corner, 0, 0, 0), (corner, 1, 0, 0))
    top = face < 2 * sides
    y, cap = (1, 1) if top else (0, 2)
    a, b = (following, corner) if top else (corner, following)
    center = (0, y, 1, cap)
    return center, (a, y, 0, cap), (b, y, 0, cap), center


def _static_box_cell(tessellation, keys):
    require(_valid_keys(0, tessellation, None, keys), "static-group box corner")
    side = keys[0][3]
    u, v = (side // 2 + 1) % 3, (side // 2 + 2) % 3
    points = tuple((key[u], key[v]) for key in keys)
    for (x0, y0), (x1, y1) in zip(points, (*points[1:], points[0]), strict=True):
        require(abs(x1 - x0) + abs(y1 - y0) == 1, "static-group box unit edges")
    a, b, c = points[:3]
    cross = (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])
    require(cross == (1 if side & 1 else -1), "static-group box orientation")
    return side, min(p[0] for p in points), min(p[1] for p in points)


def _static_group_faces(tables, srt_use):
    faces, corners, ring = (tables[key] for key in ("FaceIndex", "Corner", "Ring"))
    face_cursor = ring_cursor = 0
    for i, (kind, first, flags, srt) in enumerate(tables["Primitive"]):
        require(srt < len(srt_use) and first == face_cursor, "static-group primitive SRT or face span")
        srt_use[srt] |= 1
        x, y, z = tessellation = tables["Tessellation"][i]
        if kind == 0:
            require(flags <= 15 and all(1 <= n <= 32 for n in tessellation), "static-group box tessellation or flags")
            count, expected_ring = 2 * (x*y + x*z + y*z), ()
        else:
            require(kind == 3 and flags in (0, 2) and 3 <= x <= 32 and y == z == 1,
                    "static-group cylinder tessellation or flags")
            count, expected_ring = 3 * x, wire.cylinder_ring(x)
        require(tables["RingIndex"][i] == (ring_cursor, len(expected_ring))
                and len(expected_ring) <= len(ring) - ring_cursor, "static-group ring span")
        require(all(ring[ring_cursor + j] == pair for j, pair in enumerate(expected_ring)),
                "static-group ring does not match canonical bits")
        ring_cursor += len(expected_ring)
        require(count <= len(faces) - first, "static-group primitive face count")
        cells = set()
        for ordinal in range(count):
            face = first + ordinal
            corner = 4 * face
            lanes = 3 if kind == 3 and ordinal >= x else 4
            require(faces[face] == (corner, lanes, ordinal), "static-group face order")
            keys = tuple(corners[corner + j] for j in range(4))
            if kind == 3:
                require(keys == _static_cylinder_keys(x, ordinal), "static-group cylinder corner order")
            else:
                cell = _static_box_cell(tessellation, keys)
                require(cell not in cells, "static-group duplicate box cell")
                cells.add(cell)
        face_cursor += count
    require(face_cursor == len(faces) and ring_cursor == len(ring), "static-group face or ring tail")


def _static_group_placements(tables, srt_use):
    placements, steps = tables["Placement"], tables["Step"]
    work, lanes = tables["TriangleFace"], tables["TriangleCorners"]
    step_cursor = triangle = 0
    live = set()
    for i, (primitive, first, count) in enumerate(placements):
        require(primitive < len(tables["Primitive"]) and first == step_cursor
                and count <= 48 and count <= len(steps) - first, "static-group placement or step span")
        live.add(primitive)
        for j in range(first, first + count):
            op, mask, srt, reserved = steps[j]
            require(op in (0, 1, 5) and mask == reserved == 0 and srt < len(srt_use), "static-group step")
            srt_use[srt] |= 1 if op == 0 else 2
        step_cursor += count
        begin, end = _face_span(tables, primitive)
        for face in range(begin, end):
            for corner in range(2, tables["FaceIndex"][face][1]):
                require(triangle < len(work) and work[triangle] == (i, face)
                        and lanes[triangle] == (0, corner - 1, corner), "static-group triangle order or fan")
                triangle += 1
    require(len(live) == len(tables["Primitive"]) and triangle == len(work), "static-group unused primitive or triangle tail")
    require(len(steps) == step_cursor if step_cursor else len(steps) == 1 and steps[0] == (3, 0, 0, 0),
            "static-group step tail")


def _static_group_rotation(words):
    # A generated Euler basis is a proper rotation, rounded once per
    # coefficient. Each unit row's rounding error has norm <= 2^-24.
    # A 2^-22 bound covers both the row dot and the oriented cross product.
    if 0x80000000 in words or not _values(words, -1, 1):
        return False
    a, b, c = (tuple(map(_float, words[i:i+3])) for i in (0, 3, 6))
    rows = (a, b, c)
    for i, left in enumerate(rows):
        for j in range(i + 1):
            right = rows[j]
            dot = (left[0]*right[0] + left[1]*right[1]) + left[2]*right[2]
            if abs(dot - (i == j)) > 2**-22:
                return False
    return all(abs(a[(i+1)%3]*b[(i+2)%3] - a[(i+2)%3]*b[(i+1)%3] - c[i]) <= 2**-22
               for i in range(3))


def _static_group_srt(scale, rotation, translation, *, geometry):
    minimum = 2**-16 if geometry else -4096
    return (_values(scale, minimum, 4096) and _static_group_rotation(rotation)
            and _values(translation, -4096, 4096))


_F32 = struct.Struct("<f")


def _stage(value):
    """Round a role-3 shader operation to binary32, with signed FTZ."""
    try:
        value, = _F32.unpack(_F32.pack(value))
    except OverflowError as exc:
        raise ValueError("static-group binary32 overflow") from exc
    if not math.isfinite(value):
        raise ValueError("static-group nonfinite geometry")
    return math.copysign(0., value) if abs(value) < 2**-126 else value


def _transform(p, srt, normal=False):
    r = _stage
    x, y, z = (r(p[j]/srt[j] if normal else p[j]*srt[j]) for j in range(3))
    rotated = tuple(r(r(r(x*srt[3+i]) + r(y*srt[6+i])) + r(z*srt[9+i])) for i in range(3))
    return rotated if normal else tuple(r(rotated[i]+srt[12+i]) for i in range(3))


def _face_cross(points, lane):
    r = _stage
    a, b = (tuple(r(points[k][i]-points[0][i]) for i in range(3)) for k in (lane-1, lane))
    return tuple(r(r(a[j]*b[k])-r(a[k]*b[j])) for j, k in ((1, 2), (2, 0), (0, 1)))


def _nondegenerate(v):
    r = _stage
    a, b, c = (r(x*x) for x in v)
    require(r(r(a+b)+c) > r(1e-20), "degenerate static-group triangle or normal")


def _static_corner(tables, proto, flags, kind, key, ordinal, lane, srt):
    tess = tables["Tessellation"][proto]
    r = _stage
    if kind:
        index, top, center, cap = key
        base, _ = tables["RingIndex"][proto]
        x, z = (0., 0.) if center else map(_float, tables["Ring"][base+index])
        point = (x, float(top) if flags & 2 else top-.5, z)
        if cap:
            sign = 1. if top else -1.
            return point, (0., sign, 0.), (r(x+.5), r(.5-sign*z), 0.)
        return point, (2*x, 0., 2*z), (r((ordinal+(lane < 2))/tess[0]), 1.-top, 0.)
    p = [r(r(key[i]/tess[i])-.5) for i in range(3)]
    scale = srt[:3] if flags & 8 else (1., 1., 1.)
    side = key[3]
    sign = 1. if side & 1 else -1.
    normal = tuple(sign if i == side//2 else 0. for i in range(3))
    (u, a), (v, b) = (((2, sign), (1, -1.)), ((0, 1.), (2, -sign)), ((0, -sign), (1, -1.)))[side//2]
    x = r(r(a*p[u]*scale[u])+r(.5*scale[u]))
    y = r(r(b*p[v]*scale[v])+r(.5*scale[v]))
    if flags & 2:
        x = r(x + {4: scale[2], 1: r(scale[2]+scale[0]), 5: r(2*scale[2]+scale[0])}.get(side, 0.))
    if flags & 4:
        p[1] = r(p[1]+.5)
    return p, normal, (x, y, 0.)


def _static_group_geometry(tables):
    """Stream only the four live lanes of each already bounded face."""
    srts = [tuple(map(_float, s + r + t)) for s, r, t in
            zip(tables["Scale"], tables["Rotation"], tables["Translation"], strict=True)]
    assembly = tuple(map(_float, tables["Assembly"][0]))
    for proto, first, count in tables["Placement"]:
        kind, _, flags, index = tables["Primitive"][proto]
        for face in range(*_face_span(tables, proto)):
            corner, lanes, ordinal = tables["FaceIndex"][face]
            basis = [_static_corner(tables, proto, flags, kind, tables["Corner"][corner+i],
                                    ordinal, i, srts[index]) for i in range(lanes)]
            points, normals, uv = zip(*basis, strict=True)
            for step in range(first-1, first+count+1):
                if step == first-1:
                    op, transform = 0, srts[index]
                elif step == first+count:
                    op, transform = 0, assembly
                else:
                    op, _, ref, _ = tables["Step"][step]
                    transform = srts[ref]
                if op == 0:
                    points = [_transform(v, transform) for v in points]
                    normals = [_transform(v, transform, True) for v in normals]
                elif op == 1:
                    uv = [_transform(v, transform) for v in uv]
                else:
                    cross = _face_cross(points, 2)
                    axis = max(range(3), key=lambda i: abs(cross[i]))
                    sign = 1. if cross[axis] > 0 else -1.
                    uv = [((sign*z, -y, 0.), (x, -sign*z, 0.), (-sign*x, -y, 0.))[axis]
                          for x, y, z in (_transform(p, transform) for p in points)]
            require(all(abs(x) <= 128 for p in points for x in p)
                    and all(abs(x) <= 4096 for tex in uv for x in tex), "static-group position or UV bounds")
            for normal in normals:
                _nondegenerate(normal)
            for lane in range(2, lanes):
                _nondegenerate(_face_cross(points, lane))


def _validate_static_group(tables):
    p, q, srts = (len(tables[k]) for k in ("Primitive", "Placement", "Scale"))
    work = len(tables["TriangleFace"])
    require(0 < p <= 64 and 0 < q <= min(2048, work) and 0 < work <= 16384
            and 0 < srts <= p + 48*q and srts == len(tables["Rotation"]) == len(tables["Translation"])
            and p == len(tables["Tessellation"]) == len(tables["RingIndex"])
            and 0 < len(tables["FaceIndex"]) <= work and len(tables["Corner"]) == 4*len(tables["FaceIndex"])
            and len(tables["TriangleCorners"]) == work and len(tables["Assembly"]) == len(tables["Extra"]) == 1
            and tables["Extra"][0] == (0, 0, 0), "static-group section counts or sentinel")
    srt_use = [0] * srts
    _static_group_faces(tables, srt_use)
    _static_group_placements(tables, srt_use)
    for use, scale, rotation, translation in zip(srt_use, tables["Scale"], tables["Rotation"], tables["Translation"], strict=True):
        require(use and _static_group_srt(scale, rotation, translation, geometry=bool(use & 1)), "static-group SRT or use")
    scale_rotation_translation = tables["Assembly"][0]
    require(_static_group_srt(scale_rotation_translation[:3], scale_rotation_translation[3:12],
                              scale_rotation_translation[12:], geometry=True), "static-group assembly SRT")
    _static_group_geometry(tables)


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
