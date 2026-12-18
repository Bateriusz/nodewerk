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
    deformed: bool = False


@dataclass(frozen=True)
class CompositionOwner:
    """Context constructed after authenticating the typed RDL8 directory."""
    table: int
    geometries: int


def descriptor_shape(resource, *, owner_version=None):
    # Shape can be checked early. Once an owner is known its exact INIT
    # family is compulsory, including after whole-film relocation.
    families = {2: abi.V2_INIT, 4: abi.V4_INIT, 6: abi.V6_INIT, 7: abi.V7_INIT, 8: abi.V8_INIT, 9: abi.V9_INIT, 10: abi.V10_INIT}
    family = resource.pass_family if owner_version is None else families.get(owner_version)
    return (family in families.values() and (resource.pass_family, resource.binding_slot, resource.binding_space, resource.name,
             resource.kind, resource.usage, resource.format, resource.width, resource.height,
             resource.depth, resource.array_size, resource.mip_levels, resource.flags) ==
            (family, wire.SLOT, 0, wire.RESOURCE_NAME, "buffer", "srv", abi.UINT, 0, 0, 0, 1, 1, 0)
            and wire.HEADER.size + len(wire.SECTIONS[wire.PRODUCER])*wire.DIRECTORY_ENTRY.size <= resource.size_bytes <= wire.MAX_BYTES
            and resource.size_bytes % 4 == 0)


def decode(parameter, *, static_group=False, composition_owner=None):
    payload = parameter.value
    deformed = parameter.type == wire.DEFORMED_TYPE
    require(not deformed or static_group, "deformed recipe requires a grouped owner")
    require((parameter.type, parameter.name, parameter.phase, parameter.timeline_start_frame,
             parameter.timeline_end_frame, parameter.timeline_step, parameter.timeline_interpolation) ==
            (wire.DEFORMED_TYPE if deformed else wire.TYPE, f"nw.buffer.init.{parameter.parameter_id}", "initialization", 0, 0, 0, "none")
            and parameter.parameter_id > 0 and wire.HEADER.size <= len(payload) <= wire.MAX_BYTES
            and parameter.component_count * 4 == len(payload), "retained geometry recipe parameter shape")
    magic, version, role, ordinal, owner, size, count, zero = wire.HEADER.unpack_from(payload)
    roles = (wire.STATIC_GROUP,) if static_group else (wire.PRODUCER, wire.RECEIVER)
    expected = (wire.DEFORMED_MAGIC, wire.DEFORMED_VERSION) if deformed else (wire.MAGIC, wire.VERSION)
    require((magic, version) == expected and role in roles and owner and not zero and size == len(payload),
            "retained geometry recipe header")
    if composition_owner is None:
        require(ordinal <= (0 if role == wire.RECEIVER else 1), "retained geometry recipe header ordinal")
    else:
        require(type(composition_owner) is CompositionOwner and static_group
                and type(composition_owner.table) is int and composition_owner.table == owner
                and type(composition_owner.geometries) is int and 1 <= composition_owner.geometries <= 4
                and ordinal < composition_owner.geometries, "retained geometry recipe RDL8 owner context")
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
    recipe = Recipe(owner, role, ordinal, parameter.parameter_id, size, tables, deformed)
    if static_group:
        _validate_static_group(tables, deformed=deformed)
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


def _static_group_placements(tables, srt_use, *, deformed=False):
    placements, steps = tables["Placement"], tables["Step"]
    work, lanes = tables["TriangleFace"], tables["TriangleCorners"]
    step_cursor = triangle = 0
    extra = 1
    live = set()
    for i, (primitive, first, count) in enumerate(placements):
        require(primitive < len(tables["Primitive"]) and first == step_cursor
                and count <= (12 if deformed else 48) and count <= len(steps) - first, "static-group placement or step span")
        live.add(primitive)
        nonlinear = False
        for j in range(first, first + count):
            op, a, b, c = steps[j]
            if deformed and op in (6, 7):
                require(not nonlinear, "one nonlinear step per static-group placement")
                nonlinear = True
                if op == 6:
                    require(max(a, b) < len(srt_use) and c == extra < len(tables["Extra"])
                            and _values(tables["Extra"][c], -128, 128) and tables["Extra"][c][2] == 0,
                            "static-group Bend endpoints or extent")
                    srt_use[a] |= 1
                    srt_use[b] |= 1
                    extra += 1
                else:
                    require(a == extra and b == extra+1 < len(tables["Extra"]) and c == 0
                            and _values(tables["Extra"][a], .25, 8)
                            and _values(tables["Extra"][b], -1/64, 1/64), "static-group Perlin operands")
                    extra += 2
            else:
                require(op in (0, 1, 5) and (op != 5 or not nonlinear) and a == c == 0
                        and b < len(srt_use), "static-group step")
                srt_use[b] |= 1 if op == 0 else 2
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
    require(extra == len(tables["Extra"]), "static-group extra tail")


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


def _validate_static_group(tables, *, deformed=False):
    p, q, srts = (len(tables[k]) for k in ("Primitive", "Placement", "Scale"))
    work = len(tables["TriangleFace"])
    require(0 < p <= 64 and 0 < q <= min(2048, work) and 0 < work <= 16384
            and 0 < srts <= p + 48*q and srts == len(tables["Rotation"]) == len(tables["Translation"])
            and p == len(tables["Tessellation"]) == len(tables["RingIndex"])
            and 0 < len(tables["FaceIndex"]) <= work and len(tables["Corner"]) == 4*len(tables["FaceIndex"])
            and len(tables["TriangleCorners"]) == work and len(tables["Assembly"]) == 1
            and 1 <= len(tables["Extra"]) <= (1+2*q if deformed else 1)
            and tables["Extra"][0] == (0, 0, 0), "static-group section counts or sentinel")
    srt_use = [0] * srts
    _static_group_faces(tables, srt_use)
    if deformed:
        require(all(kind == 0 and flags & 1 for kind, _, flags, _ in tables["Primitive"]),
                "deformed groups require creased boxes")
    _static_group_placements(tables, srt_use, deformed=deformed)
    for use, scale, rotation, translation in zip(srt_use, tables["Scale"], tables["Rotation"], tables["Translation"], strict=True):
        require(use and _static_group_srt(scale, rotation, translation, geometry=bool(use & 1)), "static-group SRT or use")
    scale_rotation_translation = tables["Assembly"][0]
    require(_static_group_srt(scale_rotation_translation[:3], scale_rotation_translation[3:12],
                              scale_rotation_translation[12:], geometry=True), "static-group assembly SRT")
    if deformed:
        evaluate_deformed_group(tables)
    else:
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


def _deformed_floats(words):
    return struct.unpack(f"<{len(words)}f", struct.pack(f"<{len(words)}I", *words))


def _deformed_error(message):
    raise ValueError(f"retained assembly5: {message}")


def _deformed_sub(a, b):
    return tuple(_stage(x-y) for x, y in zip(a, b, strict=True))


def _deformed_cross(a, b):
    return tuple(_stage(_stage(a[j]*b[k])-_stage(a[k]*b[j]))
                 for j, k in ((1, 2), (2, 0), (0, 1)))


def _deformed_dot(a, b):
    x, y, z = (_stage(u*v) for u, v in zip(a, b, strict=True))
    return _stage(_stage(x+y)+z)


def _deformed_bend_bounds(points):
    values = [p[1] for p in points.values()]
    lo = min(values, key=lambda y: (y, math.copysign(1, y)))
    hi = max(values, key=lambda y: (y, math.copysign(1, y)))
    if _stage(hi-lo) < 2**-10:
        _deformed_error("measured Bend extent below 2^-10")
    return lo, hi, 0.


def _deformed_perlin(p):
    if max(map(abs, p)) > 1024:
        _deformed_error("Perlin sample outside [-1024,1024]")
    base = tuple(math.floor(x) for x in p)
    frac = tuple(_stage(x-i) for x, i in zip(p, base, strict=True))
    weights = tuple(_stage(_stage(_stage(t*t)*t)*_stage(10+_stage(t*_stage(_stage(6*t)-15)))) for t in frac)
    x, y, z = (i & 255 for i in base)
    perm = wire.permutation()
    result = [0., 0., 0.]
    for dz in range(2):
        for dy in range(2):
            for dx in range(2):
                a, b, c = tuple(t if i else _stage(1-t) for i, t in zip((dx, dy, dz), weights, strict=True))
                w = _stage(_stage(a*b)*c)
                g = wire.GRADIENTS[perm[perm[perm[x+dx]+y+dy]+z+dz] & 15]
                for i in range(3):
                    result[i] = _stage(result[i]+_stage(w*g[i]))
    return tuple(result)


def _deformed_step(p, op, values):
    if op == 6:
        a, b, interval = values
        t = min(1., max(0., _stage(_stage(p[1]-interval[0])/_stage(interval[1]-interval[0]))))
        return tuple(_stage(x+_stage(_stage(y-x)*t)) for x, y in zip(_transform(p, a), _transform(p, b), strict=True))
    domain, amplitude = values
    noise = _deformed_perlin(tuple(_stage(x*y) for x, y in zip(p, domain, strict=True)))
    return tuple(_stage(x+_stage(y*n)) for x, y, n in zip(p, amplitude, noise, strict=True))


def _deformed_basis(key, tess, flags, matrix):
    p = tuple(_stage(_stage(k/n)-.5) for k, n in zip(key[:3], tess, strict=True))
    x, y, z = p
    side = key[3]
    sign = 1 if side & 1 else -1
    sx, sy, sz = matrix[:3] if flags & 8 else (1., 1., 1.)
    if side//2 == 0:
        u, v = _stage(_stage(sign*z*sz)+_stage(sz*.5)), _stage(_stage(-y*sy)+_stage(sy*.5))
    elif side//2 == 1:
        u, v = _stage(_stage(x*sx)+_stage(sx*.5)), _stage(_stage(-sign*z*sz)+_stage(sz*.5))
    else:
        u, v = _stage(_stage(-sign*x*sx)+_stage(sx*.5)), _stage(_stage(-y*sy)+_stage(sy*.5))
    if flags & 2 and side in (1, 4, 5):
        offset = {1: _stage(sz+sx), 4: sz, 5: _stage(_stage(2*sz)+sx)}
        u = _stage(u + offset[side])
    if flags & 4:
        p = (x, _stage(y+.5), z)
    return _transform(p, matrix), (u, v, 0.)


def evaluate_deformed_group(tables, measure=False):
    """Evaluate live placements once per unique side alias; return radius and frames."""
    srts = tuple(_deformed_floats(a+b+c) for a, b, c in zip(tables["Scale"], tables["Rotation"], tables["Translation"], strict=True))
    outer = _deformed_floats(tables["Assembly"][0])
    extra = list(tables["Extra"])
    radius = 0.
    evaluated = []
    for proto, start, count in tables["Placement"]:
        _, first, flags, srt_id = tables["Primitive"][proto]
        end = (tables["Primitive"][proto+1][1] if proto+1 < len(tables["Primitive"]) else len(tables["FaceIndex"]))
        faces = [tuple(tables["Corner"][i+j] for j in range(4)) for i, _, _ in
                 (tables["FaceIndex"][row] for row in range(first, end))]
        values = {key: _deformed_basis(key, tables["Tessellation"][proto], flags, srts[srt_id]) for face in faces for key in face}
        points = {key: value[0] for key, value in values.items()}
        uv = {key: value[1] for key, value in values.items()}
        bypass = points
        for op, a, b, c in (tables["Step"][i] for i in range(start, start+count)):
            if op == 0:
                points = {key: _transform(p, srts[b]) for key, p in points.items()}
                bypass = {key: _transform(p, srts[b]) for key, p in bypass.items()}
            elif op == 1:
                uv = {key: _transform(p, srts[b]) for key, p in uv.items()}
            elif op == 5:
                assigned = {}
                for face in faces:
                    p0, p1, p2 = (points[k] for k in face[:3])
                    n = _deformed_cross(_deformed_sub(p1, p0), _deformed_sub(p2, p0))
                    axis = max(range(3), key=lambda k: abs(n[k]))
                    sign = 1 if n[axis] > 0 else -1
                    for key in face:
                        x, y, z = _transform(points[key], srts[b])
                        projected = ((sign*z, -y, 0.), (x, -sign*z, 0.), (-sign*x, -y, 0.))[axis]
                        bits = struct.pack("<3f", *projected)
                        if assigned.setdefault(key, bits) != bits:
                            _deformed_error("cubic projection disagrees across a crease-side alias")
                        uv[key] = projected
            else:
                if op == 6:
                    actual = _deformed_bend_bounds(points)
                    words = struct.unpack("<3I", struct.pack("<3f", *actual))
                    if measure:
                        extra[c] = words
                    elif extra[c] != words:
                        _deformed_error("stale measured Bend extent")
                    operands = srts[a], srts[b], actual
                elif op == 7:
                    operands = _deformed_floats(extra[a]), _deformed_floats(extra[b])
                else:
                    _deformed_error("foreign step")
                points = {key: _deformed_step(p, op, operands) for key, p in points.items()}
        points = {key: _transform(p, outer) for key, p in points.items()}
        bypass = {key: _transform(p, outer) for key, p in bypass.items()}
        radius = max(radius, *(math.hypot(*p) for p in points.values()))
        if any(max(map(abs, p)) > 128 for p in points.values()) or any(max(map(abs, p)) > 4096 for p in uv.values()):
            _deformed_error("executed position or UV out of bounds")
        normals = _deformed_normals(faces, points, bypass)
        evaluated.append((points, uv, normals))
    if measure:
        tables["Extra"][:] = extra
    return math.nextafter(radius, math.inf), evaluated


def _deformed_normals(faces, points, bypass):
    normal = defaultdict(lambda: (0., 0., 0.))
    for face in sorted(faces, key=lambda f: (f[0][3], min(f))):
        for lane, key in enumerate(face):
            a = _deformed_sub(points[face[(lane+1)%4]], points[key])
            b = _deformed_sub(points[face[(lane-1)%4]], points[key])
            aa, bb = _deformed_dot(a, a), _deformed_dot(b, b)
            if min(aa, bb) < 2**-24:
                _deformed_error("edge below squared length bound")
            weight = _stage(1/_stage(aa*bb))
            n = _deformed_cross(a, b)
            normal[key] = tuple(_stage(s+_stage(x*weight)) for s, x in zip(normal[key], n, strict=True))
        for j in (1, 2):
            fan = (face[0], face[j], face[j+1])
            a, b = (_deformed_cross(_deformed_sub(state[fan[1]], state[fan[0]]), _deformed_sub(state[fan[2]], state[fan[0]]))
                    for state in (points, bypass))
            if _deformed_dot(a, b) <= 0:
                _deformed_error("triangle collapses or reverses during deformation")
    for key, n in normal.items():
        square = _deformed_dot(n, n)
        if square < 2**-20:
            _deformed_error("corner normal below squared length bound")
        inverse = _stage(1/_stage(math.sqrt(square)))
        normal[key] = tuple(_stage(x*inverse) for x in n)
    return normal
