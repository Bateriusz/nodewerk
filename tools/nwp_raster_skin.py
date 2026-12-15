"""Checked immutable input to the frame-owned RPT8 skeletal cage.

Uses the source-ordered topology rules attributed in nw06_raster_mesh.py.
The native package reader independently reconstructs these same invariants.
"""

from collections import defaultdict, deque
from dataclasses import dataclass
from itertools import accumulate
from math import isqrt
import struct

import nw06_indexed_cage as cage
from nw06_raster_projection import read_windows
from nwp_raster import require

MAGIC = 0x314E4B53
RECIPE = "raster_skin_v1"
INDICES = "raster_skin_indices_v1"
LIMITS = {RECIPE: 4 * 87000, INDICES: 24 * 4096}
Q = 65536


@dataclass(frozen=True)
class Layout:
    bones: int
    controls: int
    faces: int
    fans: int
    corners: int

    def __post_init__(self):
        b, c, f, a, h = self.counts
        require(1 <= b <= 128 and 4 <= c <= 2048 and c <= a <= 2048
                and f > 0 and 3*f <= h <= min(8*f, 4096) and h % 2 == 0
                and 3 <= self.vertices <= 4096, "skin count domain exceeded")

    @property
    def counts(self):
        return self.bones, self.controls, self.faces, self.fans, self.corners

    @property
    def vertices(self):
        return self.faces + self.fans + self.corners // 2

    @property
    def scratch(self):
        return 24*self.bones + 4*(self.controls + self.vertices)

    @property
    def offsets(self):
        b, c, f, a, h = self.counts
        # Include the terminal size so no attacker-supplied offset sizes an array.
        return tuple(accumulate((32, 28*b, 5*c, f+1, 4*h, 3*a, h, 3*self.vertices+1, 8*h)))

    @property
    def immutable_bytes(self):
        return 4*self.offsets[-1] + 24*self.corners


@dataclass(frozen=True)
class Window:
    master: int
    duration: int

    def occurrence(self, begin, end, local):
        require(begin - local == self.master and 0 <= local < local+end-begin <= self.duration,
                "skin occurrence has a foreign clock origin or local extent")


def clock(words):
    n, d, s, m, duration, lo, hi = words
    try:
        read_windows(dict(numerator=n, denominator=d, samples_per_beat=s),
                     [dict(local_begin=0, local_end=duration, master_begin=m,
                           cut_begin_q16=lo, cut_end_q16=hi)], duration, "skin")
    except ValueError as error:
        require(False, str(error))
    return Window(m, duration)


def _signed(word):
    return word - (1 << 32) if word >> 31 else word


def _ceil(n, d):
    return (n+d-1)//d


def _mul(a, b):
    return _ceil(a*b, Q)


def _guard(value):
    return _ceil(101*value, 100) + 1


def _norm(vector):
    squared = sum(x*x for x in vector)
    root = isqrt(squared)
    return root + (root*root < squared)


def _upper(bits, bound):
    """Absolute Q16 ceiling from the serialized binary32 bits."""
    if bits == 0:
        return 0
    exponent = (bits >> 23) & 255
    require(0 < exponent < 255, "skin noncanonical zero, subnormal or nonfinite word")
    mantissa = (1 << 23) | (bits & 0x7fffff)
    shift = exponent - 134
    result = mantissa << shift if shift >= 0 else _ceil(mantissa, 1 << -shift)
    require(result <= bound*Q, "skin component outside domain")
    return result


def _affine(gain, shift):
    require(max(gain, shift) <= 512*Q, "skin affine envelope exceeds 512")
    return gain, shift


def _compose(left, right):
    g, h = left
    j, k = right
    return _affine(_guard(_mul(g, j)), _guard(_mul(h, j)+k))


def _srt(row):
    require(all(0x3f000000 <= word <= 0x40000000 for word in row[:3]),
            "skin scale outside [1/2,2]")
    for word in row[3:6]:
        _upper(word, 256)
    return tuple(_upper(x, 2) for x in row[:3]), tuple(_upper(x, 64) for x in row[6:])


def validate_envelope(bones, controls, transform):
    scale, x, y, z, reflect = transform
    shift = tuple(_signed(t) for t in (x, y, z))
    require(0 < scale <= 4*Q and max(map(abs, shift)) <= 64*Q and reflect in (0, 1),
            "skin mesh transform outside domain")
    depths, worlds, palette = [], [], []
    for i, row in enumerate(bones):
        parent = _signed(row[0])
        require(parent == -1 if i == 0 else 0 <= parent < i, "skin requires one ordered root")
        depth = depths[parent]+1 if i else 0
        require(depth <= 32, "skin ancestor path too deep")
        depths.append(depth)
        _, bind_t = _srt(row[1:10])
        a, t = _srt(row[10:19])
        b, u = _srt(row[19:28])
        local = _affine(_guard(max(*a, *b)), _guard(_norm(map(max, zip(t, u)))))
        world = _compose(local, worlds[parent]) if i else local
        worlds.append(world)
        # Bind scale is positive. Use its Q16 floor for the reciprocal.
        least = min(row[1:4])
        floor = ((1 << 23) | (least & 0x7fffff)) >> (134 - (least >> 23))
        gain = _guard(_ceil(Q*Q, floor))
        inverse = _affine(gain, _guard(_mul(gain, _norm(bind_t))))
        palette.append(_compose(inverse, world))
    maximum = 0
    for px, py, pz, ids, weights in controls:
        radius = _norm(_upper(t, 64) for t in (px, py, pz))
        weighted = total = 0
        used = set()
        for lane in range(4):
            joint, weight = (ids >> (8*lane)) & 255, (weights >> (8*lane)) & 255
            if weight == 0:
                require(joint == 0, "skin slot padding differs")
                continue
            require(lane == len(used) and joint < len(palette) and joint not in used,
                    "skin influence slot, joint or ordering invalid")
            used.add(joint)
            g, h = palette[joint]
            weighted += weight*_guard(_mul(g, radius)+h)
            total += weight
        require(total == 255, "skin weights must sum to 255")
        transformed = _guard(_mul(scale, _guard(_ceil(weighted, 255))) + _norm(shift))
        maximum = max(maximum, transformed)
    require(_guard(_guard(maximum)) <= 64*Q, "skin control or refinement exceeds radius 64")


def pair_ranks(faces):
    """Each stored first corner was the last edge visited by the source."""
    pending = defaultdict(deque)
    ranks = [-1]*sum(map(len, faces))
    twin = [-1]*len(ranks)
    start = rank = 0
    for face in faces:
        for i in (*range(1, len(face)), 0):
            h = start+i
            a, b = face[i], face[(i+1) % len(face)]
            if pending[b, a]:
                other = pending[b, a].popleft()
                ranks[h] = ranks[other]+1
                twin[h], twin[other] = other, h
            else:
                pending[a, b].append(h)
                ranks[h] = rank
                rank += 2
        start += len(face)
    require(all(i >= 0 for i in twin), "skin requires closed reciprocal edges")
    return tuple(twin), tuple(ranks)


@dataclass(frozen=True)
class Connectivity:
    corners: tuple
    fans: tuple
    members: tuple
    starts: tuple
    neighbors: tuple
    indices: tuple


def derive(layout, faces):
    """Reconstruct all derived rows from directed, anchored control rings."""
    count = layout.corners
    controls = tuple(v for face in faces for v in face)
    require(len(controls) == count and set(controls) == set(range(layout.controls)),
            "skin requires exactly the declared control IDs")
    twins, ranks = pair_ranks(faces)
    topology = cage.Topology.from_faces(faces, twins, (0,)*count)
    try:
        fans, membership = topology.fans()
    except ValueError as error:
        require(False, str(error))
    require(len(fans) == layout.fans, "skin fan count differs")
    for ring in topology.faces:
        runs = max(1, sum(membership[h] != membership[topology.previous[h]] for h in ring))
        require(runs == len({membership[h] for h in ring}), "skin face repeats a disconnected fan run")
    fan_rows, members = [], []
    for fan, _ in fans:
        fan_rows.extend((controls[fan[0]], len(members), len(fan)))
        members.extend(fan)
    corners = tuple(word for row in zip(controls, twins, ranks, membership, strict=True) for word in row)
    order = cage._refine_source_order(topology, cage.SourceOrder(ranks, tuple(range(layout.faces))))
    edges = [0]*count
    edge = layout.faces+layout.fans
    for h, other in enumerate(twins):
        if h < other:
            edges[h] = edges[other] = edge
            edge += 1
    quads = [(layout.faces+membership[h], edges[h], topology.face_of[h], edges[topology.previous[h]])
             for h in range(count)]
    indices = []
    for h in sorted(range(count), key=order.faces.__getitem__):
        shift = order.anchors[h]
        a, b, c, d = quads[h][shift:] + quads[h][:shift]
        require(len({a,b,c}) == len({a,c,d}) == 3, "skin triangle repeats a vertex")
        indices.extend((a,b,c, a,c,d))
    # Reverse the previous edge by its source rank. The largest outgoing
    # rank wins the source's final assignment of the start of the fan.
    at_rank = [0]*(4*count)
    seeds = [-1]*layout.vertices
    for corner, rank in enumerate(order.halfedges):
        at_rank[rank] = corner
        vertex = quads[corner//4][corner % 4]
        seeds[vertex] = max(seeds[vertex], rank)
    starts, neighbors, seen = [], [], set()
    for vertex, seed in enumerate(seeds):
        require(seed >= 0, "skin has an unused refined vertex")
        starts.append(len(neighbors)//2)
        rank = seed
        while rank not in seen:
            seen.add(rank)
            face, i = divmod(at_rank[rank], 4)
            quad = quads[face]
            require(quad[i] == vertex, "skin normal walk changed fan")
            neighbors.extend((quad[(i+1)%4], quad[i-1]))
            rank = order.halfedges[4*face+(i-1)%4] ^ 1
        require(rank == seed and 2 <= len(neighbors)//2-starts[-1] <= 32,
                "skin normal cycle is open or exceeds valence")
    require(len(seen) == 4*count, "skin normal incidence is incomplete")
    return Connectivity(corners, tuple(fan_rows), tuple(members), tuple(starts),
                        tuple(neighbors), tuple(indices))


def decode(data, indices, layout):
    """Verify every source-independent invariant before exposing the clock."""
    offsets = layout.offsets
    require(type(data) is bytes and type(indices) is bytes and
            len(data) == 4*offsets[-1] <= LIMITS[RECIPE] and
            len(indices) == 24*layout.corners <= LIMITS[INDICES], "skin payload size differs")
    words = struct.unpack(f"<{offsets[-1]}I", data)
    require(words[:17] == (MAGIC, 1, len(data), *layout.counts, layout.vertices, *offsets[:-1])
            and words[29:32] == (0,0,0), "skin header, offsets or reserves differ")
    window = clock(words[22:29])
    def rows(i, stride):
        return (words[j:j+stride] for j in range(offsets[i], offsets[i+1], stride))
    validate_envelope(rows(0, 28), rows(1, 5), words[17:22])
    prefix = words[offsets[2]:offsets[3]]
    require(prefix[0] == 0 and prefix[-1] == layout.corners
            and all(3 <= b-a <= 8 for a,b in zip(prefix, prefix[1:])), "skin face prefix invalid")
    controls = words[offsets[3]:offsets[4]:4]
    derived = derive(layout, tuple(controls[a:b] for a,b in zip(prefix, prefix[1:])))
    require(words[offsets[3]:offsets[4]] == derived.corners, "skin source corners or ranks differ")
    require(words[offsets[4]:offsets[5]] == derived.fans and words[offsets[5]:offsets[6]] == derived.members,
            "skin fan start, owner or order differs")
    for i, start in enumerate(derived.starts):
        j = offsets[6]+3*i
        _upper(words[j], 32)
        _upper(words[j+1], 32)
        require(words[j+2] == start, "skin normal start differs")
    require(words[offsets[7]-1] == 4*layout.corners and words[offsets[7]:] == derived.neighbors,
            "skin normal incidences differ")
    require(struct.unpack(f"<{6*layout.corners}I", indices) == derived.indices,
            "skin canonical triangle order differs")
    return window


TABLE = "raster_parts_v8"
IDENTITY = (0x38545052, 1)
HEADER_BYTES, TABLE_LIMIT = 208, 6736
BINDINGS = (("time", "cbv", 0), ("skin_recipe", "srv", 25),
            ("skin_scratch", "uav", 1), ("skin_vertices", "uav", 2))
ENTRIES = ("SkinPaletteCS", "SkinControlsCS", "SkinCentresCS", "SkinEdgesEvenCS", "SkinNormalsCS")
PREFIX_COUNT = 16


def descriptor_shape(r):
    from nwp_raster import FLOAT4, SKIN, UINT
    if (r.pass_family, r.kind, r.usage, r.width, r.height, r.depth, r.array_size,
            r.mip_levels, r.binding_space, r.flags) != (SKIN, "buffer", "uav", 0, 0, 0, 1, 1, 0, 0):
        return False
    if (r.name, r.format, r.binding_slot) == ("skin_scratch", UINT, 1):
        return 0 < r.size_bytes <= 4*(24*128 + 4*(2048+4096)) and r.size_bytes % 16 == 0
    return ((r.name, r.format, r.binding_slot) == ("skin_vertices", FLOAT4, 2)
            and 96 <= r.size_bytes <= 32*4096 and r.size_bytes % 32 == 0)


def admission(table, payloads, resources):
    h = table.header
    layout = Layout(*h[45:50])
    vertex, index = table.prototypes[h[36]][1:3]
    for rid, slot, size in ((vertex, 2, 32*layout.vertices), (h[38], 1, 4*layout.scratch)):
        resource = resources.get(rid)
        require(resource is not None and descriptor_shape(resource)
                and resource.binding_slot == slot and resource.size_bytes == size,
                "skin mutable allocation, slot or exact size differs")
    data, indices = payloads.get(h[37]), payloads.get(index)
    require(data is not None and data.type == RECIPE and indices is not None and indices.type == INDICES,
            "skin immutable data pair differs")
    return decode(data.value, indices.value, layout)


def program(layout):
    counts = (1, layout.controls, layout.faces, layout.fans+layout.corners//2, layout.vertices)
    return tuple((name, (count+63)//64, (1 if i == 0 else 64, 1, 1))
                 for i, (name, count) in enumerate(zip(ENTRIES, counts, strict=True)))


def frame(body, table, roots, shaders, bindings):
    from nwp_raster import SKIN, _exact, _root, _shader
    h = table.header
    root, recipe, scratch, vertex = h[44], h[37], h[38], table.prototypes[h[36]][1]
    require(root in roots and len(body) >= 3 + PREFIX_COUNT, "skin missing root or command prefix")
    _root(roots[root], SKIN, BINDINGS)
    _exact(body[3], "frame.set_root_signature", ("root_signature_ref", root))
    _exact(body[4], "frame.set_root_constants", ("u32", 0), ("resource_ref", 1), ("u32", 1))
    bindings.add((root, 0, 1))
    for i, rid in enumerate((recipe, scratch, vertex), 1):
        _exact(body[4+i], "frame.set_descriptor_table", ("u32", i), ("string", "cbv_srv_uav"),
               ("resource_ref", rid))
        bindings.add((root, i, rid))
    for at, rid in enumerate((scratch, vertex), 8):
        _exact(body[at], "frame.barrier", ("u32", 4), ("resource_ref", rid))
    for i, (entry, x, group) in enumerate(program(Layout(*h[45:50]))):
        sid = h[39+i]
        require(sid in shaders, "skin missing compute pipeline")
        _shader(shaders[sid], SKIN, root, entry, "cs_6_0", group)
        if i:
            _exact(body[9+2*i], "frame.barrier", ("u32", 4), ("resource_ref", scratch))
        _exact(body[10+2*i], "frame.dispatch", ("u32", x), ("u32", 1), ("u32", 1), ("shader_ref", sid))


def standalone(parameters, window):
    rows = [p for p in parameters if p.name == "nw06.timeline.duration_ticks"]
    require(len(rows) == 1, "skin requires a unique standalone duration")
    p = rows[0]
    require((p.type, p.phase, p.component_count, p.value, p.timeline_start_frame, p.timeline_end_frame,
             p.timeline_step, p.timeline_interpolation) ==
            ("uint", "frame", 1, struct.pack("<I", window.duration), 0, 0, 0, "none"),
            "skin standalone duration differs")
