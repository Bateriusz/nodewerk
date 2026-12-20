"""Typed, immutable source tables for a retained assembly6 INIT producer.

The compact RPG1 recipe remains the source authority. RGT1 carries only the
primitive seed and ordered topology inputs, never the evaluated V/I/A output.
"""
from dataclasses import dataclass
from hashlib import sha256
import struct

import nw06_retained_composition_v12_layout as layout
import nw06_retained_procedural as procedural
from nw06_retained_geometry_wire import cylinder_ring
import nwp_retained_procedural as recipe

TYPE = layout.PROCEDURAL_TABLES_TYPE
RESOURCE_NAME = layout.PROCEDURAL_TABLES_NAME
SLOT = layout.PROCEDURAL_TABLES_SLOT
MAGIC = 0x31544752  # RGT1
VERSION = 1
SECTIONS = (
    ("Ring", 2), ("Latitude", 2), ("Longitude", 2), ("Upper", 1),
    ("Lower", 1), ("Box", 3), ("Uv0", 3), ("Span", 2), ("Vertex", 1),
    ("Mask", 1), ("Edge", 2), ("Corner", 4), ("Face", 1),
)
HEADER_WORDS = 16
DIRECTORY_WORDS = 32
OWNER_WORD = 2
RECIPE_WORD = 4
MAX_BYTES = layout.PROCEDURAL_TABLES_MAX_BYTES
assert MAX_BYTES == 4 * (112 * procedural.MAX_TRIANGLES + HEADER_WORDS + DIRECTORY_WORDS * procedural.MAX_PARTS)
UINT_MAX = 0xffffffff


@dataclass(frozen=True)
class PartTables:
    kind: str
    points: int
    lanes: int
    sections: tuple

    def rows(self, name):
        return dict(zip((name for name, _ in SECTIONS), self.sections, strict=True))[name]


def _need(condition, reason):
    if not condition:
        raise ValueError(f"RGT1 {reason}")


def float_words(values):
    return tuple(struct.unpack("<" + "I" * len(values), struct.pack("<" + "f" * len(values), *values)))


def _primitive_tables(part, seed):
    if part.kind == "closed_torus":
        return {}
    if part.kind == "capped_cylinder":
        return {"Ring": cylinder_ring(part.controls[0])}
    if part.kind == "unit_box":
        return {"Box": tuple(map(float_words, seed.points))}
    if part.kind == "capped_sphere":
        from nw06_retained_prototype import PrototypeSpec, _tables

        n, m = part.controls
        tables, _, rings = _tables(PrototypeSpec("sphere", sectors=n, stacks=m, uv_scale=1.))
        return {"Latitude": tables["Latitude"], "Longitude": tables["Longitude"],
                "Upper": tuple((i,) for i in rings[1]), "Lower": tuple((i,) for i in rings[0])}
    raise ValueError("RGT1 stencil geometry requires its own compute contract")


def part_tables(part):
    """Build the same primitive, corner alias and edge fan order as legacy HLSL."""
    seed = procedural.seed(part)
    geometry, _ = procedural.prepare_part(part)
    polygons, fans = procedural.corner_fans(geometry)
    edges, corners, vertices, uvs, spans, masks, faces = [], [], [], [], [], [], []
    fan_offsets = {}

    def record(polygon, vertex, lookup):
        fan = fans[(polygon, vertex)]
        at = fan_offsets.get(fan)
        if at is None:
            at = fan_offsets[fan] = len(edges)
            edges.extend(fan)
        corners.append((vertex, lookup.get(vertex, UINT_MAX), at, len(fan)))

    polygon = 0
    for face, attributes in zip(seed.faces, geometry.faces, strict=True):
        ordinal = len(spans)
        start = len(vertices)
        vertices.extend((vertex,) for vertex in face.corners)
        uvs.extend(map(float_words, face.uv))
        spans.append((start, len(face.corners)))
        masks.append((face.mask,))
        lookup = {vertex: start + i for i, vertex in enumerate(face.corners)}
        for triangle in procedural.corners_of(attributes):
            for vertex, _ in triangle:
                record(polygon, vertex, lookup)
                faces.append((ordinal,))
            polygon += face.fan is not None
        polygon += face.fan is None
    _need(polygon == len(polygons), "polygon and fan roster")
    rows = {**_primitive_tables(part, seed), "Uv0": uvs, "Span": spans, "Vertex": vertices,
            "Mask": masks, "Edge": edges, "Corner": corners, "Face": faces}
    return PartTables(part.kind, len(seed.points), len(corners),
                      tuple(tuple(rows.get(name, ())) for name, _ in SECTIONS))


def collect(assembly):
    return tuple(part_tables(part) for part in assembly.parts)


def _ids(*ids):
    _need(all(type(i) is int and 0 < i <= UINT_MAX for i in ids) and len(ids) == len(set(ids)),
          "distinct nonzero owner/recipe IDs")


def _digest(rpg):
    # Only the linked draw owner word (word 2) is normalized.
    return sha256(rpg[:8] + bytes(4) + rpg[12:]).digest()


def _encode(parts, owner, ordinal, recipe_id, rpg):
    _ids(owner, recipe_id)
    _need(type(ordinal) is int and 0 <= ordinal <= 7, "geometry ordinal")
    _need(1 <= len(parts) <= procedural.MAX_PARTS, "part directory count")
    _need(0 < sum(p.lanes for p in parts) <= 3 * procedural.MAX_TRIANGLES, "base geometry bound")
    first = HEADER_WORDS + DIRECTORY_WORDS * len(parts)
    words = first + sum(len(rows) * width for p in parts
                        for rows, (_, width) in zip(p.sections, SECTIONS, strict=True))
    _need(words * 4 <= MAX_BYTES, "sidecar byte limit")
    body = bytearray(words * 4)
    struct.pack_into("<8I32s", body, 0, MAGIC, VERSION, owner, ordinal, recipe_id,
                     words, len(parts), DIRECTORY_WORDS, _digest(rpg))
    for part_idx, p in enumerate(parts):
        directory = HEADER_WORDS + part_idx * DIRECTORY_WORDS
        struct.pack_into("<6I", body, directory * 4, procedural.PRIMITIVES.index(p.kind),
                         p.points, p.lanes, 0, 0, 0)
        for j, (rows, (_, width)) in enumerate(zip(p.sections, SECTIONS, strict=True)):
            struct.pack_into("<2I", body, (directory + 6 + 2 * j) * 4, first if rows else 0, len(rows))
            for row in rows:
                struct.pack_into("<" + "I" * width, body, first * 4, *row)
                first += width
    _need(first == words, "exact encoded extent")
    return bytes(body)


def prepare(assembly, owner, ordinal, recipe_id):
    """Return one immutable source IR and its exact RGT1 bytes."""
    # Do not materialize topology for an invalid draw owner or recipe ID.
    _ids(owner, recipe_id)
    rpg = recipe.payload(assembly, owner, ordinal)
    parts = collect(assembly)
    return parts, _encode(parts, owner, ordinal, recipe_id, rpg)


def payload(assembly, owner, ordinal, recipe_id):
    return prepare(assembly, owner, ordinal, recipe_id)[1]


def _parse(raw):
    """Read fixed structure without allocating on any untrusted table count."""
    _need(type(raw) is bytes and HEADER_WORDS * 4 <= len(raw) <= MAX_BYTES and len(raw) % 4 == 0,
          "payload byte limit/alignment")
    magic, version, owner, ordinal, recipe_id, words, n, stride, digest = struct.unpack_from("<8I32s", raw)
    _ids(owner, recipe_id)
    _need((magic, version, words, stride) == (MAGIC, VERSION, len(raw) // 4, DIRECTORY_WORDS)
          and ordinal <= 7 and 1 <= n <= procedural.MAX_PARTS, "header")
    first = HEADER_WORDS + DIRECTORY_WORDS * n
    _need(first <= words, "truncated part directory")
    for p in range(n):
        pos = HEADER_WORDS + DIRECTORY_WORDS * p
        kind, points, lanes, *zero = struct.unpack_from("<6I", raw, pos * 4)
        _need(kind < len(procedural.PRIMITIVES) and procedural.PRIMITIVES[kind] != "subdivided_box"
              and 0 < points <= 3 * procedural.MAX_TRIANGLES and 0 < lanes <= 3 * procedural.MAX_TRIANGLES
              and lanes % 3 == 0 and not any(zero), "part directory")
        for j, (_, width) in enumerate(SECTIONS):
            offset, count = struct.unpack_from("<2I", raw, (pos + 6 + j * 2) * 4)
            if not count:
                _need(offset == 0, "absent section offset")
            else:
                _need(offset == first and count <= (words - first) // width, "section order or bounds")
                first += width * count
    _need(first == words, "unowned trailing words")
    return owner, ordinal, recipe_id, digest


def decode(raw, rpg, *, owner, ordinal, recipe_id):
    """Authenticate exact source-typed bytes, including every nested index.

    Both IDs and ordinal must come from the caller's separate owner directory,
    never from the untrusted sidecar. This portable decoder checks semantics
    by regenerating from the paired canonical RPG1, not by accepting
    in-bounds foreign values.
    """
    _ids(owner, recipe_id)
    _need(type(ordinal) is int and 0 <= ordinal <= 7, "geometry ordinal")
    _need(type(rpg) is bytes and recipe.HEADER.size <= len(rpg) <= recipe.MAX_BYTES,
          "paired recipe byte limit")
    _need(_parse(raw) == (owner, ordinal, recipe_id, _digest(rpg)), "owner, ordinal or recipe digest")
    rpg_owner, rpg_ordinal, assembly = recipe.decode(rpg)
    _need((rpg_owner, rpg_ordinal) == (owner, ordinal), "recipe owner or ordinal")
    parts = collect(assembly)
    _need(_encode(parts, owner, ordinal, recipe_id, rpg) == raw, "noncanonical source table words")
    return parts


def relocate(raw, rpg, resource_ids, *, owner, ordinal, recipe_id):
    decode(raw, rpg, owner=owner, ordinal=ordinal, recipe_id=recipe_id)
    new_owner, new_recipe = resource_ids[owner], resource_ids[recipe_id]
    _ids(new_owner, new_recipe)
    data = bytearray(raw)
    struct.pack_into("<I", data, OWNER_WORD * 4, new_owner)
    struct.pack_into("<I", data, RECIPE_WORD * 4, new_recipe)
    return bytes(data)
