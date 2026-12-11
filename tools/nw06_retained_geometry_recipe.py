"""Source-derived typed data for the legacy and RGR1 retained geometry kernels."""

from dataclasses import dataclass
from hashlib import sha256
import struct

import nw06_retained_mesh as mesh
from nw06_raster import rotation

TYPE = "retained_geometry_recipe_v1"
FINGERPRINT_KEY = "retained_geometry_recipes_v1"
RESOURCE_NAME = "geometry_recipe"
SLOT = 14
PRODUCER_IDS = (150, 151)
RECEIVER_ID = 152
MAGIC = 0x31524752
VERSION = 1
PRODUCER = 1
RECEIVER = 2
MAX_BYTES = 8 * 1024 * 1024
HEADER = struct.Struct("<8I")
DIRECTORY_ENTRY = struct.Struct("<2I")

COMMON = (
    ("Scale", "float3", 3), ("Rotation", "float3x3", 9), ("Translation", "float3", 3),
    ("Extra", "float3", 3), ("Primitive", "uint4", 4), ("Tessellation", "uint3", 3),
    ("FaceIndex", "uint3", 3), ("Corner", "uint4", 4), ("Step", "uint4", 4),
    ("Placement", "uint3", 3),
)
SECTIONS = {
    PRODUCER: COMMON + (
        ("TriangleFace", "uint2", 2), ("TriangleCorners", "uint3", 3), ("Assembly", None, 15),
    ),
    RECEIVER: COMMON + (
        ("FragmentFace", "uint2", 2), ("NormalStart", "uint", 1), ("NormalFace", "uint", 1),
        ("ReceiverFirst", "uint", 1), ("Shape", "float2", 2), ("MotionCenter", "float3", 3),
        ("Delay", "float4", 4), ("RotationRate", "float3", 3), ("Branch", None, 46),
        ("Permutation", "uint", 1), ("Gradients", "float3", 3),
    ),
}


def topology(primitive):
    """Integer lattice/side coordinates, preserving source Face.Edge order."""
    kind, tess = primitive["kind"], primitive["tessellation"]
    rows = []
    if kind in ("box", "grid"):
        source = mesh.box(tess) if kind == "box" else mesh.grid(tess[0], tess[1])
        for face in range(len(source.faces)):
            points = [source.positions[i] for i in source.corners(face)]
            if kind == "box":
                side = next(j for j in range(6)
                            if all(abs(p[j//2] - (-.5 if j%2 == 0 else .5)) < 1e-7 for p in points))
                keys = [tuple(round((p[k]+.5)*tess[k]) for k in range(3)) + (side,) for p in points]
            else:
                front = mesh.cross(mesh.sub(points[1], points[0]), mesh.sub(points[2], points[0]))[1] < 0
                keys = [(round((p[0]+.5)*tess[0]), 0, round((p[2]+.5)*tess[1]), 0 if front else 1)
                        for p in points]
            rows.append((tuple(keys), 4))
    else:
        for i in range(8):
            j = (i+1)%8
            rows.append((((i,1,0,0), (i,0,0,0), (j,0,0,0), (j,1,0,0)), 4))
        for cap in range(2):
            for i in range(8):
                keys = [(0,1-cap,1,cap+1), (i,1-cap,0,cap+1), ((i+1)%8,1-cap,0,cap+1)]
                if cap == 0:
                    keys[1], keys[2] = keys[2], keys[1]
                rows.append((tuple(keys + [keys[0]]), 3))
    return rows


@dataclass(frozen=True)
class SourceGeometry:
    srts: tuple
    extras: tuple
    primitives: tuple
    steps: tuple
    placements: tuple


def source_geometry(prototypes, placements):
    """Assign the existing first-use IDs before removing any unreachable rows."""
    srts, srt_ids, extras, steps, instances = [], {}, [], [], []

    def srt_id(value):
        value = tuple(value)
        if value not in srt_ids:
            srt_ids[value] = len(srts)
            srts.append(value)
        return srt_ids[value]

    def extra(value):
        idx = len(extras)
        extras.append(tuple(value))
        return idx

    proto_index = {p["id"]: i for i, p in enumerate(prototypes)}
    kinds = {"box": 0, "grid": 1, "cylinder8": 2}
    primitives = [(kinds[p["kind"]], p["flags"], srt_id(p["srt"])) for p in prototypes]
    for row in placements:
        start = len(steps)
        for step in row["steps"]:
            op = step["op"]
            if op in ("position_srt", "uv_srt"):
                steps.append((0 if op == "position_srt" else 1, step["mask"], srt_id(step["srt"]), 0))
            elif op == "select_box":
                steps.append((2, step["bit"], extra(step["center"]), extra(step["size"])))
            elif op == "drop_faces":
                steps.append((3, step["mask"], 0, 0))
            elif op == "invert":
                steps.append((4, 0, 0, 0))
            elif op == "uv_project":
                steps.append((5, 0, srt_id(step["srt"]), 0))
            elif op == "bend":
                steps.append((6, srt_id(step["a"]), srt_id(step["b"]), extra((*step["range"], 0))))
            else:
                raise ValueError(f"unknown retained geometry step {op}")
        instances.append((proto_index[row["prototype"]], start, len(steps)-start))
    return SourceGeometry(tuple(srts), tuple(extras), tuple(primitives), tuple(steps), tuple(instances))


def legacy_topology(prototypes, geometry):
    """Keep the old literal table order and two-word face records."""
    primitives, faces, corners = [], [], []
    for prototype, (kind, flags, srt) in zip(prototypes, geometry.primitives, strict=True):
        primitives.append((kind, len(faces), flags, srt))
        for keys, count in topology(prototype):
            faces.append((len(corners), count))
            corners.extend(keys)
    return primitives, faces, corners


def _words(floats):
    floats = tuple(floats)
    return struct.unpack(f"<{len(floats)}I", struct.pack(f"<{len(floats)}f", *floats))


def _transform(value):
    return _words(value[:3]) + _words(x for row in rotation(value[3:6]) for x in row) + _words(value[6:])


def _compact_geometry(prototypes, placements, ordered, *, receiver):
    source = source_geometry(prototypes, placements)
    live_places = list(range(len(placements))) if receiver else sorted({place for place, _ in ordered})
    live_protos = sorted({source.placements[place][0] for place in live_places})
    place_map = {old: new for new, old in enumerate(live_places)}
    proto_map = {old: new for new, old in enumerate(live_protos)}
    live_faces = {old: set() for old in live_protos}
    for place, face in ordered:
        live_faces[source.placements[place][0]].add(face)
    step_spans = [(start, start+count) for _, start, count in (source.placements[i] for i in live_places)]
    selected_steps = [source.steps[start:end] for start, end in step_spans]
    used_srts = {source.primitives[i][2] for i in live_protos}
    used_extras = set()
    for group in selected_steps:
        for op, y, z, w in group:
            if op in (0, 1, 5):
                used_srts.add(z)
            if op == 2:
                used_extras.update((z, w))
            if op == 6:
                used_srts.update((y, z))
                used_extras.add(w)
    srt_map = {old: new for new, old in enumerate(sorted(used_srts))}
    extra_map = {old: new for new, old in enumerate(sorted(used_extras))}
    transforms = [_transform(source.srts[i]) for i in srt_map]
    tables = {
        "Scale": [row[:3] for row in transforms],
        "Rotation": [row[3:12] for row in transforms],
        "Translation": [row[12:] for row in transforms],
        "Extra": [_words(source.extras[i]) for i in extra_map] or [(0, 0, 0)],
        "Primitive": [], "Tessellation": [], "FaceIndex": [], "Corner": [], "Step": [], "Placement": [],
    }
    absolute_faces = {}
    for proto in live_protos:
        kind, flags, srt = source.primitives[proto]
        tables["Primitive"].append((kind, len(tables["FaceIndex"]), flags, srt_map[srt]))
        tables["Tessellation"].append(prototypes[proto]["tessellation"])
        if live_faces[proto]:
            face_data = topology(prototypes[proto])
            for face in sorted(live_faces[proto]):
                keys, count = face_data[face]
                absolute_faces[proto, face] = len(tables["FaceIndex"])
                tables["FaceIndex"].append((len(tables["Corner"]), count, face))
                tables["Corner"].extend(keys)
    for place, group in zip(live_places, selected_steps, strict=True):
        old_proto = source.placements[place][0]
        tables["Placement"].append((proto_map[old_proto], len(tables["Step"]), len(group)))
        for op, y, z, w in group:
            if op in (0, 1, 5):
                z = srt_map[z]
            elif op == 2:
                z, w = extra_map[z], extra_map[w]
            elif op == 6:
                y, z, w = srt_map[y], srt_map[z], extra_map[w]
            tables["Step"].append((op, y, z, w))
    if not tables["Step"]:
        tables["Step"].append((3, 0, 0, 0))
    refs = [(place_map[place], absolute_faces[source.placements[place][0], face]) for place, face in ordered]
    return tables, refs


def producer_tables(producer):
    assembly = producer.assembly
    ordered = [(place, face) for place, face, _ in producer.triangles]
    tables, tables_face = _compact_geometry(assembly["prototypes"], assembly["placements"], ordered, receiver=False)
    tables["TriangleFace"] = tables_face
    tables["TriangleCorners"] = [corner for _, _, corner in producer.triangles]
    tables["Assembly"] = [_transform(assembly["transform"])]
    return tables


def _branch_words(branch, owner):
    noise = branch["displacement"]
    flags = int(noise is not None) | (int(branch["uv_source"] == "position") << 1) | 4 | (owner << 3)
    displacement = (_words(x for field in ("center", "size", "domain", "amplitude") for x in noise[field])
                    if noise else (0,)*12)
    return (flags, *displacement, *_transform(branch["uv_srt"]), 0, 0, 0, *_transform(branch["post_transform"]))


def receiver_tables(scene):
    branches, prototypes, placements, ordered, firsts = [], [], [], [], []
    for owner, receiver in enumerate(scene.receivers):
        firsts.append((len(ordered),))
        branch_map = {}
        for branch in receiver.recipe["branches"]:
            slot = len(prototypes)
            prototypes.append(dict(branch["primitive"], id=slot))
            placements.append(dict(prototype=slot, steps=branch["steps"]))
            branches.append(_branch_words(branch, owner))
            branch_map[branch["id"]] = slot
        ordered.extend((branch_map[branch], face.source_face) for branch, face in receiver.faces)
    tables, tables_face = _compact_geometry(prototypes, placements, ordered, receiver=True)
    tables["FragmentFace"] = tables_face
    keys_by_fragment, by_vertex = [], {}
    for fragment, (branch, face) in enumerate(tables_face):
        corner, count, _ = tables["FaceIndex"][face]
        if count != 4:
            raise ValueError("retained geometry recipe receiver requires quad topology")
        keys = [(branch, key) for key in tables["Corner"][corner:corner+4]]
        keys_by_fragment.append(keys)
        for key in keys:
            by_vertex.setdefault(key, []).append(fragment)
    offsets, neighbors = [(0,)], []
    for keys in keys_by_fragment:
        for key in keys:
            neighbors.extend((x,) for x in by_vertex[key])
            offsets.append((len(neighbors),))
    motions = [receiver.recipe["motion"] for receiver in scene.receivers]
    tables.update(
        NormalStart=offsets, NormalFace=neighbors, ReceiverFirst=firsts, Branch=branches,
        Shape=[_words((1-r.recipe["flatness"], r.recipe["extrude"])) for r in scene.receivers],
        MotionCenter=[_words(m["center"]) for m in motions],
        Delay=[_words((m["delay_constant"], m["delay_distance"], m["delay_power"], m["delay_random"])) for m in motions],
        RotationRate=[_words(m["rotation_rate"]) for m in motions],
        Permutation=[(x,) for x in mesh.permutation()], Gradients=[_words(g) for g in mesh.GRADIENTS],
    )
    return tables


def pack(role, ordinal, owner, tables):
    inventory = SECTIONS[role]
    offset = HEADER.size + DIRECTORY_ENTRY.size * len(inventory)
    directory, data = bytearray(), bytearray()
    for name, _, width in inventory:
        rows = tables[name]
        row_format = struct.Struct(f"<{width}I")
        end = offset + len(rows) * row_format.size
        if end > MAX_BYTES:
            raise ValueError(f"retained geometry recipe role {role}/{ordinal} section {name} requires "
                             f"{end} bytes, above the NWP parameter payload bound {MAX_BYTES}")
        directory.extend(DIRECTORY_ENTRY.pack(offset, len(rows)))
        for row in rows:
            data.extend(row_format.pack(*row))
        offset = end
    return HEADER.pack(MAGIC, VERSION, role, ordinal, owner, offset, len(inventory), 0) + directory + data



def relocate(data, resource_ids):
    owner = HEADER.unpack_from(data)[4]
    result = bytearray(data)
    struct.pack_into("<I", result, 16, resource_ids[owner])
    return bytes(result)


def fingerprint_entries(parameters, roots, initialization):
    """Record authored data and its exact INIT kernel/root, not a cache key."""
    payloads = {p.parameter_id: p.value for p in parameters if p.type == TYPE}
    if not payloads:
        return []
    roots_by_id = {root.root_signature_id: root for root in roots}
    pipeline_roots = {op.operands[0].value: op.operands[1].value for op in initialization
                      if op.opcode == "init.create_pipeline"}
    pairs = zip(initialization, initialization[1:])
    entries = []
    for bind, dispatch in pairs:
        if bind.opcode != "init.set_descriptor_table" or dispatch.opcode != "init.dispatch":
            continue
        rid = bind.operands[2].value
        if rid not in payloads:
            continue
        data = payloads[rid]
        _, _, role, ordinal, owner, _, _, _ = HEADER.unpack_from(data)
        shader_id = dispatch.operands[-1].value
        root = roots_by_id[pipeline_roots[shader_id]]
        entries.append(dict(owner_table_id=owner, role=role, ordinal=ordinal, resource_id=rid,
                            recipe_sha256=sha256(data).hexdigest(), shader_id=shader_id,
                            root_id=root.root_signature_id, root_sha256=sha256(root.blob).hexdigest(),
                            root_bindings=[[b.name, b.usage, b.slot, b.space, b.root_parameter] for b in root.bindings]))
    if len(entries) != len(payloads) or {e["resource_id"] for e in entries} != set(payloads):
        raise ValueError("retained geometry recipe fingerprint requires one owned INIT dispatch per payload")
    return sorted(entries, key=lambda e: (e["owner_table_id"], e["role"], e["ordinal"], e["resource_id"]))
