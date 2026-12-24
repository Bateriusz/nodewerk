"""Deterministic bounded cage subdivision for the ordinary grouped raster path."""

from dataclasses import dataclass
from decimal import Decimal
from functools import lru_cache
import json
from math import isqrt
import struct

OPERATOR = "nw.mesh.indexed_cage"
Q = 1 << 40
VERTEX_STRIDE = 32
MAX_RECIPE_BYTES = 512 * 1024
MAX_POSITIONS = 2048
MAX_CORNERS = 4096
MAX_VERTICES = 16 * MAX_CORNERS
MAX_INDICES = 24 * MAX_CORNERS
MAX_FAN = 32
POSITION_CREASE, UV_CREASE, NORMAL_CREASE = 1, 2, 4


def require(condition, reason):
    if not condition:
        raise ValueError(f"indexed cage: {reason}")


def integer(value, low, high):
    require(type(value) is int and low <= value <= high, "integer outside its declared range")
    return value


def round_ratio(numerator, denominator):
    """Nearest integer, with ties to even and no signed-zero representation."""
    require(denominator > 0 and max(numerator.bit_length(), denominator.bit_length()) <= 384,
            "division outside the bounded integer domain")
    quotient, remainder = divmod(abs(numerator), denominator)
    if 2 * remainder > denominator or (2 * remainder == denominator and quotient & 1):
        quotient += 1
    return -quotient if numerator < 0 else quotient


def fixed(value, bound):
    require(type(value) in (int, Decimal) and -bound <= value <= bound, "invalid finite coordinate")
    if type(value) is Decimal:
        raw = value.as_tuple()
        require(len(raw.digits) <= 18 and -24 <= raw.exponent <= 24, "coordinate spelling exceeds the decimal domain")
    numerator, denominator = value.as_integer_ratio()
    return round_ratio(numerator * Q, denominator)


def binary32(value):
    if value == 0:
        return 0
    magnitude = abs(value)
    width = magnitude.bit_length()
    exponent = width - 1 - 40
    carry = max(width - 24, 0)
    significand = round_ratio(magnitude, 1 << carry) << max(24 - width, 0)
    if significand == 1 << 24:
        significand >>= 1
        exponent += 1
    require(-126 <= exponent <= 127, "vertex cannot be encoded as normal binary32")
    return ((value < 0) << 31) | ((exponent + 127) << 23) | (significand & 0x7fffff)


def float_fixed(value):
    """Decode the already admitted binary32 raster constants at the Q40 boundary."""
    numerator, denominator = value.as_integer_ratio()
    return round_ratio(numerator * Q, denominator)


def squared(vector):
    return sum(value * value for value in vector)


def length_nearest(square):
    root = isqrt(square)
    return root + (4 * square > (2 * root + 1)**2)


def length_upper(vector):
    square = squared(vector)
    root = isqrt(square)
    return root + (root * root < square)


def rounded_vector(terms, denominator):
    return tuple(round_ratio(sum(lane), denominator) for lane in zip(*terms, strict=True))


@dataclass(frozen=True)
class Topology:
    faces: tuple
    corners: tuple
    next: tuple
    previous: tuple
    face_of: tuple
    twin: tuple
    crease: tuple

    @classmethod
    def from_faces(cls, faces, twin, crease):
        corners, after, before, owners, rings = [], [], [], [], []
        for face, polygon in enumerate(faces):
            cycle = tuple(range(len(corners), len(corners) + len(polygon)))
            rings.append(cycle)
            corners.extend(polygon)
            after.extend(cycle[1:] + cycle[:1])
            before.extend(cycle[-1:] + cycle[:-1])
            owners.extend((face,) * len(polygon))
        return cls(tuple(rings), tuple(corners), tuple(after), tuple(before), tuple(owners), tuple(twin), tuple(crease))

    def fans(self, crease_bit=0):
        walk = tuple(self.twin[previous] for previous in self.previous)
        starts = {walk[h] for h, previous in enumerate(self.previous) if self.crease[previous] & crease_bit}
        membership = [-1] * len(walk)
        fans = []
        # Sectors start at a crease. Closed cycles start at their lowest ID.
        for start in (*sorted(starts), *range(len(walk))):
            if membership[start] != -1:
                continue
            sector, corner = [], start
            while membership[corner] == -1:
                membership[corner] = len(fans)
                sector.append(corner)
                corner = walk[corner]
                if corner in starts:
                    break
            closed = start not in starts
            require(len(sector) <= MAX_FAN and (not closed or (corner == start and len(sector) >= 2)),
                    "closed fans must have valence 2–32 and crease sectors at most 32 corners")
            fans.append((tuple(sector), closed))
        return tuple(fans), tuple(membership)


@dataclass(frozen=True)
class SourceOrder:
    halfedges: tuple
    faces: tuple
    anchors: tuple = ()


@dataclass(frozen=True)
class Cage:
    positions: tuple
    uv: tuple
    topology: Topology
    passes: int
    source_order: SourceOrder | None = None
    post_scale_q16: tuple | None = None


@dataclass(frozen=True)
class BakedCage:
    vertex_bytes: bytes
    index_bytes: bytes
    radius: int
    uv_radius: int

    @property
    def vertices(self):
        return len(self.vertex_bytes) // VERTEX_STRIDE

    @property
    def index_count(self):
        return len(self.index_bytes) // 4


def _object(pairs):
    result = dict(pairs)
    require(len(result) == len(pairs), "duplicate object key")
    return result


def _nonfinite(token):
    raise ValueError(f"indexed cage: nonfinite coordinate {token}")


def _rows(value, maximum, width, bound):
    require(type(value) is list and 1 <= len(value) <= maximum, "coordinate table exceeds its bound")
    rows = []
    for row in value:
        require(type(row) is list and len(row) == width, "coordinate row has the wrong width")
        rows.append(tuple(fixed(lane, bound) for lane in row))
    return tuple(rows)


def read(text, *, version=1):
    require(type(text) is str and len(text) <= MAX_RECIPE_BYTES and len(text.encode()) <= MAX_RECIPE_BYTES,
            "recipe exceeds its byte bound")
    try:
        raw = json.loads(text, parse_float=Decimal, parse_constant=_nonfinite, object_pairs_hook=_object)
    except (RecursionError, ArithmeticError, ValueError) as error:
        raise ValueError(f"indexed cage: invalid recipe: {error}") from error
    return read_fields(raw, version=version)


def read_fields(raw, *, version):
    """Read an already size-bounded, duplicate-free object with Decimal coordinates."""
    fields = {"version", "subdivisions", "positions", "uv0", "faces", "twins", "creases"}
    if version >= 2:
        fields.add("source_halfedges")
    if version == 3:
        fields.add("post_scale_q16")
    require(type(raw) is dict and set(raw) == fields,
            "unexpected recipe fields")
    integer(version, 1, 3)
    integer(raw["version"], version, version)
    passes = integer(raw["subdivisions"], int(version >= 2), 2)
    post_scale = None
    if version == 3:
        values = raw["post_scale_q16"]
        require(type(values) is list and len(values) == 3, "post scale requires three signed Q16 integers")
        post_scale = tuple(integer(value, -64 * 65536, 64 * 65536) for value in values)
        require(all(post_scale), "post scale must not contain zero")
    positions = _rows(raw["positions"], MAX_POSITIONS, 3, 64)
    uv = _rows(raw["uv0"], MAX_CORNERS, 2, 32)
    require(type(raw["faces"]) is list and 1 <= len(raw["faces"]) <= MAX_CORNERS // 3, "invalid face table size")
    faces = []
    for face in raw["faces"]:
        require(type(face) is list and 3 <= len(face) <= 8, "face degree outside 3–8")
        ring = []
        for corner in face:
            require(type(corner) is list and len(corner) == 2, "expected position and UV indices")
            ring.append((integer(corner[0], 0, len(positions) - 1), integer(corner[1], 0, len(uv) - 1)))
        faces.append(tuple(ring))
    count = sum(map(len, faces))
    require(count <= MAX_CORNERS and all(type(raw[name]) is list and len(raw[name]) == count
                                        for name in ("twins", "creases")), "invalid corner table size")
    twin = tuple(integer(value, 0, count - 1) for value in raw["twins"])
    crease = tuple(integer(value, 0, 7) for value in raw["creases"])
    topology = Topology.from_faces(faces, twin, crease)
    require({p for p, _ in topology.corners} == set(range(len(positions)))
            and {uv_id for _, uv_id in topology.corners} == set(range(len(uv))), "unused position or UV record")
    for h, other in enumerate(twin):
        a, b = topology.corners[h], topology.corners[topology.next[h]]
        c, d = topology.corners[other], topology.corners[topology.next[other]]
        require(other != h and twin[other] == h and crease[h] == crease[other], "invalid reciprocal twin or crease")
        require(a[0] == d[0] and b[0] == c[0], "twin does not reverse position identities")
        require(crease[h] & UV_CREASE or (a[1] == d[1] and b[1] == c[1]), "uncreased edge changes UV identity")
    _, unsplit_fans = topology.fans()
    for face_id, face in enumerate(topology.faces):
        fans = [unsplit_fans[corner] for corner in face]
        # Count transitions around the entire ring, including its closing edge.
        # A ring with a single fan has one run and no transitions.
        runs = max(1, sum(fan != fans[i - 1] for i, fan in enumerate(fans)))
        require(runs == len(set(fans)), f"face {face_id} repeats a topological fan in disjoint cyclic runs")
    source_order = None
    if version >= 2:
        ranks = raw["source_halfedges"]
        require(type(ranks) is list and len(ranks) == count, "source half-edge rank count differs from the cage")
        halfedges = tuple(integer(value, 0, count - 1) for value in ranks)
        require(len(set(halfedges)) == count, "source half-edge ranks must be a dense permutation")
        require(all(halfedges[other] == (halfedges[h] ^ 1) for h, other in enumerate(twin)),
                "source half-edge ranks disagree with the reciprocal cage twins")
        source_order = SourceOrder(halfedges, tuple(range(len(faces))))
    return Cage(positions, uv, topology, passes, source_order, post_scale)


def _refine_channel(topology, records, lane, bit):
    corner_values = tuple(records[corner[lane]] for corner in topology.corners)
    center = [rounded_vector([corner_values[h] for h in face], len(face)) for face in topology.faces]
    refined = list(center)
    even = [-1] * len(corner_values)
    edge = [-1] * len(corner_values)
    fans, _ = topology.fans(bit)
    position_fans = topology.fans()[1] if lane == 0 else ()
    even_position = {}
    for corners, closed in fans:
        original = corner_values[corners[0]]
        if closed:
            # k is twice the valence: one opposite endpoint and one face center per edge.
            k = 2 * len(corners)
            offsets = [corner_values[topology.next[h]] for h in corners]
            offsets.extend(center[topology.face_of[h]] for h in corners)
            value = tuple(round_ratio(4 * sum(axis) + (k*k - 4*k) * initial, k*k)
                          for axis, initial in zip(zip(*offsets, strict=True), original, strict=True))
        else:
            value = original
        index = len(refined)
        if lane == 0:
            index = even_position.setdefault(position_fans[corners[0]], index)
        if index == len(refined):
            refined.append(value)
        for h in corners:
            even[h] = index
    for h, twin in enumerate(topology.twin):
        if edge[h] != -1:
            continue
        endpoints = [corner_values[h], corner_values[topology.next[h]]]
        split = bool(topology.crease[h] & bit)
        if not split:
            endpoints.extend((center[topology.face_of[h]], center[topology.face_of[twin]]))
        edge[h] = len(refined)
        refined.append(rounded_vector(endpoints, len(endpoints)))
        if lane == 0 or not split:
            edge[twin] = edge[h]
    quads = tuple((even[h], edge[h], topology.face_of[h], edge[topology.previous[h]]) for h in range(len(even)))
    return tuple(refined), quads


def _refine_source_order(topology, source):
    """Follow source edge splitting, then source face order and spoke insertion."""
    corner_count = len(topology.corners)
    face_count = len(topology.faces)
    halfedges = [0] * (4 * corner_count)
    faces = [0] * corner_count
    anchors = [0] * corner_count
    next_face = face_count
    next_spoke = 2 * corner_count
    for face in sorted(range(face_count), key=source.faces.__getitem__):
        corners = topology.faces[face]
        ranks = tuple(source.halfedges[h] for h in corners)
        cut = max(range(len(corners)), key=lambda i: ranks[i] // 2)
        for i, h in enumerate(corners):
            slot = (i - cut - 1) % len(corners)
            outgoing, incoming = ranks[i], ranks[i - 1]
            first = outgoing + corner_count * (outgoing & 1)
            last = incoming + corner_count * (1 - (incoming & 1))
            next_edge = next_spoke + (2 * (slot + 1) if slot < len(corners) - 1 else 1)
            previous_edge = next_spoke + (2 * slot + 1 if slot else 0)
            halfedges[4 * h:4 * h + 4] = first, next_edge, previous_edge, last
            faces[h] = next_face + slot - 1 if slot else source.faces[face]
            anchors[h] = 3 if slot == len(corners) - 1 else 2
        next_face += len(corners) - 1
        next_spoke += 2 * len(corners)
    return SourceOrder(tuple(halfedges), tuple(faces), tuple(anchors))


def _subdivide(cage):
    old = cage.topology
    require(4 * len(old.corners) <= MAX_VERTICES, "subdivision exceeds the corner bound")
    pos, position_faces = _refine_channel(old, cage.positions, 0, POSITION_CREASE)
    uv, uv_faces = _refine_channel(old, cage.uv, 1, UV_CREASE)
    faces = tuple(tuple(zip(a, b, strict=True)) for a, b in zip(position_faces, uv_faces, strict=True))
    twins, creases = [], []
    for h, before in enumerate(old.previous):
        twins.extend((4 * old.next[old.twin[h]] + 3, 4 * old.next[h] + 2, 4 * before + 1, 4 * old.twin[before]))
        creases.extend((old.crease[h], 0, 0, old.crease[before]))
    order = _refine_source_order(old, cage.source_order) if cage.source_order else None
    return Cage(pos, uv, Topology.from_faces(faces, twins, creases), cage.passes - 1, order,
                cage.post_scale_q16)


def _turn(point, after, before):
    a = tuple(x - y for x, y in zip(after, point, strict=True))
    b = tuple(x - y for x, y in zip(before, point, strict=True))
    a2, b2 = squared(a), squared(b)
    checked = a2 * b2 * 10**40
    require(checked.bit_length() <= 384, "normal comparison exceeds the integer domain")
    if checked <= Q**4:
        return (0, 0, 0)
    denominator = length_nearest(a2) * length_nearest(b2)
    return tuple(round_ratio((a[i] * b[j] - a[j] * b[i]) * Q, denominator) for i, j in ((1, 2), (2, 0), (0, 1)))


def _normal(terms):
    summed = tuple(map(sum, zip(*terms, strict=True)))
    square = squared(summed)
    if square * 10**6 <= Q**2:
        return Q, 0, 0
    length = length_nearest(square)
    return tuple(round_ratio(value * Q, length) for value in summed)


def _scale_position_word(word, scale_q16):
    """One exact binary32-position × signed-Q16 product, rounded once to binary32.

    Multiplication is on the already emitted bits, not on a re-quantized Q40
    position. Normals, UVs and index order never enter this operation.
    """
    integer(word, 0, 0xffffffff)
    integer(scale_q16, -64 * 65536, 64 * 65536)
    require(scale_q16 != 0, "post scale must not contain zero")
    if word & 0x7fffffff == 0:
        return 0
    exponent = (word >> 23) & 255
    require(0 < exponent < 255, "post scale input must be finite normal binary32")
    product = ((word & 0x7fffff) | (1 << 23)) * abs(scale_q16)
    width = product.bit_length()
    shift = max(width - 24, 0)
    significand = round_ratio(product, 1 << shift) << max(24 - width, 0)
    result_exponent = exponent - 127 - 23 - 16 + width - 1
    if significand == 1 << 24:
        significand >>= 1
        result_exponent += 1
    require(-126 <= result_exponent <= 127, "post scale result must be finite normal binary32")
    magnitude = ((result_exponent + 127) << 23) | (significand & 0x7fffff)
    require(magnitude <= 0x42800000, "post scale position exceeds the signed 64-unit domain")
    return (((word >> 31) ^ (scale_q16 < 0)) << 31) | magnitude


def _position_upper_fixed(value):
    """Outward Q40 component bound from the final stored binary32 value."""
    numerator, denominator = value.as_integer_ratio()
    return (abs(numerator) * Q + denominator - 1) // denominator


@lru_cache(maxsize=4)
def bake(text, *, version=1):
    cage = read(text, version=version)
    for _ in range(cage.passes):
        cage = _subdivide(cage)
    topology = cage.topology
    _, position_fans = topology.fans(POSITION_CREASE)
    _, uv_fans = topology.fans(UV_CREASE)
    fans, normals_of = topology.fans(NORMAL_CREASE)
    points = tuple(cage.positions[p] for p, _ in topology.corners)
    turns = tuple(_turn(points[h], points[topology.next[h]], points[topology.previous[h]]) for h in range(len(points)))
    normals = tuple(_normal([turns[h] for h in fan]) for fan, _ in fans)
    ring_indices, vertices, indices = {}, bytearray(), bytearray()
    radius = uv_radius = 0
    rings = []
    for face in topology.faces:
        ring = []
        for h in face:
            key = position_fans[h], uv_fans[h], normals_of[h]
            index = ring_indices.setdefault(key, len(ring_indices))
            if index * VERTEX_STRIDE == len(vertices):
                uv = cage.uv[topology.corners[h][1]]
                values = points[h] + normals[key[2]] + uv
                words = [binary32(x) for x in values]
                if cage.post_scale_q16 is not None:
                    words[:3] = (_scale_position_word(word, scale)
                                 for word, scale in zip(words[:3], cage.post_scale_q16, strict=True))
                packed = struct.pack("<8I", *words)
                vertices.extend(packed)
                stored = struct.unpack("<8f", packed)
                encoded = tuple(float_fixed(x) for x in stored)
                position_bound = (tuple(_position_upper_fixed(x) for x in stored[:3])
                                  if cage.post_scale_q16 is not None else encoded[:3])
                radius = max(radius, length_upper(position_bound))
                uv_radius = max(uv_radius, length_upper(encoded[6:]))
            ring.append(index)
        rings.append(ring)
    order = cage.source_order
    for face in sorted(range(len(rings)), key=order.faces.__getitem__) if order else range(len(rings)):
        ring = rings[face]
        if order:
            start = order.anchors[face]
            ring = ring[start:] + ring[:start]
        for i in range(1, len(ring) - 1):
            triangle = ring[0], ring[i], ring[i + 1]
            require(len(set(triangle)) == 3, "repeated topological corner in an emitted triangle")
            indices.extend(struct.pack("<3I", *triangle))
    require(len(vertices) <= MAX_VERTICES * VERTEX_STRIDE and len(indices) <= MAX_INDICES * 4,
            "baked buffers exceed their bounds")
    return BakedCage(bytes(vertices), bytes(indices), radius, uv_radius)
