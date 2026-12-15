"""Source-free reconstruction of the NQF3 directed grid and immutable bind.

Crease and split order adapt werkkzeug3/genmesh.cpp and genminmesh.cpp,
fr_public 8c8f82c2ae01133370e649bbc05916e7aceecadd.

Copyright (c) 2002-2012, Dierk Ohlerich, Fabian Giesen, Christoph Muetze,
Tammo Hinrichs. All rights reserved.
Redistribution and use in source and binary forms, with or without
modification, are permitted provided that the following conditions are met:
1. Redistributions of source code must retain the above copyright notice,
   this list of conditions and the following disclaimer.
2. Redistributions in binary form must reproduce the above copyright notice,
   this list of conditions and the following disclaimer in the documentation
   and/or other materials provided with the distribution.
THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS AND CONTRIBUTORS "AS IS"
AND ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT LIMITED TO, THE
IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS FOR A PARTICULAR PURPOSE
ARE DISCLAIMED. IN NO EVENT SHALL THE COPYRIGHT OWNER OR CONTRIBUTORS BE
LIABLE FOR ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY, OR
CONSEQUENTIAL DAMAGES (INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF
SUBSTITUTE GOODS OR SERVICES; LOSS OF USE, DATA, OR PROFITS; OR BUSINESS
INTERRUPTION) HOWEVER CAUSED AND ON ANY THEORY OF LIABILITY, WHETHER IN
CONTRACT, STRICT LIABILITY, OR TORT (INCLUDING NEGLIGENCE OR OTHERWISE)
ARISING IN ANY WAY OUT OF THE USE OF THIS SOFTWARE, EVEN IF ADVISED OF THE
POSSIBILITY OF SUCH DAMAGE.
"""
import math
import struct

from film_quad_wire import (BIND, DOMAIN, GROUP, HEADER, NONE, PLACEMENT, PREPARED_VERSION,
                            RADIAL_VERSION, RANK, RELEASE, TOPOLOGY_WORK_LIMIT, fail,
                            _valid_wire_chart)
from film_quad_radial_math import (F, TAU, ZERO, add, sub, mul, minus, plus, scale, cross, dot, unit,
                                  euler, vector, srt, transform, pivot, release, sweep, certify_angles)
from nw06_raster_mesh import QuadMesh


# The four quarter-spaced ring points are immutable. Never use platform
# trigonometry to recover position and UV authority from the wire.
RING = ((0x3f000000, 0xbeffffff), (0x3f000000, 0x3f000000),
        (0xbf000001, 0x3efffffd), (0xbf000001, 0xbefffffd))


def div(x, y):
    return F(x / y)


class SourceGrid(QuadMesh):
    """Reuse the verified face split and keep GenMesh crease vertex aliases."""

    def __init__(self, x, z):
        super().__init__()
        self.x, self.z = x, z
        self.vertex_limit = 2*(x+1)*(z+1)
        ring = tuple((*struct.unpack("<2f", struct.pack("<2I", *pair)), 0.) for pair in RING)
        initial = euler((mul(.25, TAU), 0., 0.))
        self.positions = [vector(initial, point) for point in ring]
        self.uv = [(add(x, .5), add(-y, .5)) for x, y, _ in ring]
        self.lattice = [(x, 0), (x, z), (0, z), (0, 0)]
        self.first = list(range(4))
        self.normal_y = [0.] * 4
        for edge in self.edges:
            edge['crease'] = False
        self._crease_ring()
        # With one planar polygon on each creased side, GenMesh's weighted
        # normal uses the next/previous edges and a positive scalar weight.
        for face in range(2):
            ring = self.corners(face)
            for corner, vert in enumerate(ring):
                point = self.positions[vert]
                following = minus(self.positions[ring[(corner + 1) % 4]], point)
                previous = minus(self.positions[ring[corner - 1]], point)
                normal = cross(following, previous)
                weight = div(1., mul(dot(following, following), dot(previous, previous)))
                weighted = scale(normal, weight)
                y = mul(weighted[1], F(1 / math.sqrt(dot(weighted, weighted))))
                if abs(y) <= 2**-23:
                    raise ValueError('unresolved initial grid side')
                self.normal_y[vert] = y
                if y < 0:
                    u, v = self.uv[vert]
                    self.uv[vert] = (sub(1., u), v)

    def _append_vertex(self, position, uv, lattice, normal_y, first=None):
        index = len(self.positions)
        if index >= self.vertex_limit:
            raise ValueError('raw crease vertex ceiling')
        self.positions.append(position)
        self.uv.append(uv)
        self.lattice.append(lattice)
        self.normal_y.append(normal_y)
        self.first.append(index if first is None else first)
        return index

    def _copy_vertex(self, source):
        return self._append_vertex(self.positions[source], self.uv[source], self.lattice[source],
                                   self.normal_y[source], self.first[source])

    def _vertex_loop(self, start):
        h = start
        for _ in range(8):
            yield h
            h = self.next_vertex(h)
            if h == start:
                return
        raise ValueError('unterminated GenMesh vertex cycle')

    def _crease_ring(self):
        for h in range(8):
            edge = self.edges[h // 2]
            if self.get(h, 'f') != 0 or self.get(h ^ 1, 'f') == 0:
                continue
            if not edge['crease']:
                for k in (h, h ^ 1):
                    if any(self.edges[e // 2]['crease'] for e in self._vertex_loop(k)):
                        old = self.get(k, 'v')
                        new = self._copy_vertex(old)
                        for e in self._vertex_loop(k):
                            self.put(e, 'v', new)
                            if self.edges[self.next_vertex(e) // 2]['crease']:
                                break
            edge['crease'] = True

    def _fix_source_cycle(self, start):
        current = first = self.get(start, 'v')
        self.first[current] = first
        for h in self._vertex_loop(start):
            self.put(h, 'v', current)
            following = self.next_vertex(h)
            if self.edges[following // 2]['crease']:
                new = self.get(following, 'v')
                if new != current and new != first:
                    self.first[new] = first
                current = new

    def _source_bridge(self, a, d, new):
        a ^= 1
        p0, n1 = self.get(d, 'p'), self.get(a, 'n')
        v1 = self.get(n1, 'v')
        if self.first[v1] != self.first[self.get(d, 'v')]:
            raise ValueError('GenMesh bridge crosses position aliases')
        h = len(self.edges) * 2
        crease = None
        if n1 == d:
            p0, n1 = h + 1, h
        else:
            e = n1
            for _ in range(8):
                if e == d:
                    break
                if self.edges[e // 2]['crease']:
                    crease = e
                e = self.previous_vertex(e)
            else:
                raise ValueError('GenMesh bridge vertex cycle did not reach end')
        if h >= 8*self.x*self.z:
            fail('radial edge count exceeds topology')
        self.edges.append(dict(v=[new, v1], f=[self.get(d, 'f'), self.get(a, 'f')],
                               n=[d, n1], p=[p0, a], t=[-1, -1], crease=crease is not None,
                               selected=self.edges[a // 2].get('selected', False)))
        self.put(d, 'p', h)
        self.put(p0, 'n', h)
        self.put(n1, 'p', h + 1)
        self.put(a, 'n', h + 1)
        if crease is not None:
            copied = self._copy_vertex(self.get(self.previous_vertex(crease) ^ 1, 'v'))
            self.put(crease, 'v', copied)
        self._fix_source_cycle(h)
        self._fix_source_cycle(h + 1)
        return self.get(h, 'v'), self.get(n1, 'v')

    def _split(self, i0, i1):
        if len(self.edges) >= 4*self.x*self.z or len(self.faces) >= 2*self.x*self.z:
            fail('radial split count exceeds topology')
        super()._split(i0, i1)
        self.edges[-1]['crease'] = False

    def loop(self, h):
        # The newly split face and each final face must have exactly four sides.
        result = []
        for _ in range(4):
            if h in result:
                fail("short radial face")
            result.append(h)
            h = self.get(h, "n")
        if h != result[0]:
            fail("open radial face")
        return result

    def _source_multi_split(self, e, splits):
        vertices = (self.get(e, 'v'), self.get(self.get(e, 'n'), 'v'),
                    self.get(self.get(e ^ 1, 'n'), 'v'), self.get(e ^ 1, 'v'))
        # Copy endpoints once. Source mutates only newly split vertices.
        columns = tuple(tuple(values[i] for i in vertices) for values in
                        (self.positions, self.uv, self.lattice, self.normal_y))
        for i in range(splits):
            t = div(i + 1, splits + 1)
            new = self._append_vertex(ZERO, (0., 0.), (0., 0.), 0.)
            a, b = self._source_bridge(self.next_vertex(e ^ 1), self.previous_vertex(e ^ 1), new)
            for destination, offset in ((a, 0), (b, 2)):
                p, uv, lattice = (lin4(values[offset], values[offset + 1], t) for values in columns[:3])
                y = lerp(columns[3][offset], columns[3][offset + 1], t)
                self.positions[destination] = p
                self.uv[destination] = uv
                self.lattice[destination] = lattice
                self.normal_y[destination] = y
            e = self.get(e, 'n')
            self.edges[e // 2]['selected'] = True

    def divide_faces(self):
        # This is the GenMesh QuadSplit traversal. The crease-aware bridge
        # owns the paired surface attributes and vertex creation order.
        for face, direction in ((0, 0), (1, 2)):
            self._source_quad_split(self.faces[face]['e'], self.z - 1, 0, direction)
        for edge in self.edges:
            edge['selected'] = False
        for face in range(2*self.z):
            self._source_quad_split(self.faces[face]['e'], self.x - 1, -1, 1)

    def _source_quad_split(self, h, splits, offs, offt):
        def skip(edge, count):
            for _ in range(abs(count)):
                edge = self.get(edge, 'n' if count >= 0 else 'p')
            return edge

        first = skip(h, offs)
        for edge in (first, skip(first, 2)):
            if not self.edges[edge // 2].get('selected', False):
                self.edges[edge // 2]['selected'] = True
                self._source_multi_split(edge, splits)
        for _ in range(splits):
            opposite = skip(h, offt + 1)
            self._split(opposite, skip(opposite, -3))
            h = skip(opposite, -offt)


def lerp(a, b, t):
    return add(a, mul(sub(b, a), t))


def lin4(a, b, t):
    return tuple(lerp(x, y, t) for x, y in zip(a, b, strict=True))


def counts(x, z):
    if not (2 <= x <= 32 and 2 <= z <= 32 and x*z <= 512):
        fail("radial grid dimensions")
    return x*z, (x+1)*(z+1)


def size(g, r, v):
    if not (1 <= g <= 8 and 4*g <= r <= 768 and r < v <= min(4*r, 1056)):
        fail("radial group, rank or compact vertex count")
    return HEADER.size + (GROUP.size+PLACEMENT.size)*g + (RANK.size+RELEASE.size)*r + BIND.size*v


def layout(data, start, objects, prepared, first, g, p, r, v):
    if (prepared != PREPARED_VERSION or not 0 < first < objects or r != objects-first
            or p != g or size(g, r, v) != len(data)-start
            or 1024*(g+r) > TOPOLOGY_WORK_LIMIT):
        fail("radial extent or work limit")
    # Read only fixed placement headers before allocating any topology.
    total = vertices = 0
    for i in range(g):
        at = start + HEADER.size + GROUP.size*g + PLACEMENT.size*i
        row = struct.unpack_from("<12I", data, at)
        x, z = row[4], row[6]
        count, binds = counts(x, z)
        if row != (i, total, count, 0, x, 1, z, 1, 0, row[9], RADIAL_VERSION, vertices):
            fail("radial placement partition")
        total += count
        vertices += binds
    if (total, vertices) != (r, v):
        fail("radial rank or bind totals")
    return g, p, r


def _positive_zero(values):
    return tuple(x or 0. for x in values)


def valid_controls(group, place, duration):
    _, count, _, ticks, *m, mode = group
    controls = place[12:]
    if any(not math.isfinite(x) or abs(x) > 65536 or (x and abs(x) < 2**-126)
           or (not x and math.copysign(1., x) < 0) for x in (*m, *controls)):
        fail("noncanonical radial control")
    if (mode != RADIAL_VERSION or count != 1 or ticks != duration or not 1 <= ticks <= 2**24
            or m[:2] != [0., 1.] or not 1/16 <= m[2] <= 1 or not 0 <= m[3] <= .5
            or max(map(abs, m[4:7])) > 64 or not 1/16 <= m[7] <= 2 or not -1 <= m[8] <= .25
            or not 2**-10 <= m[9] <= 1 or not .125 <= m[10] <= 1
            or max(map(abs, m[11:14])) > 2 or not 0 <= m[14] <= 8 or m[14:17] != [m[14]]*3
            or m[17] or abs(m[18]) > 96):
        fail("radial clock or motion controls")
    if (not 1 <= place[12] <= 64 or not 1 <= place[14] <= 64 or place[13] != 1
            or place[15:18] != (.5, 0., 0.) or max(map(abs, place[18:21])) > 32
            or not all(1 <= x <= 16 for x in place[21:24]) or any(place[24:120])
            or place[132] != 1 or any(place[133:]) or not _valid_wire_chart(controls, False)
            or any(abs(place[k]) > DOMAIN for k in (123, 127, 131))):
        fail("radial placement controls or chart")


def _site(grid, index):
    point = grid.lattice[index]
    x, z = map(round, point)
    if (not 0 <= x <= grid.x or not 0 <= z <= grid.z
            or max(abs(point[0]-x), abs(point[1]-z)) > 2**-16):
        fail("ambiguous radial lattice site")
    return x, z


def _grid(x, z):
    count, vertices = counts(x, z)
    mesh = SourceGrid(x, z)
    mesh.divide_faces()
    if (len(mesh.faces), len(mesh.edges), len(mesh.positions)) != (2*count, 4*count, 2*vertices):
        fail("radial raw topology inventory")
    active, cells, faces = set(), set(), []
    for i in range(2*count):
        ids = mesh.corners(i)
        y = mesh.normal_y[ids[0]]
        if abs(y) <= 2**-23 or any(mesh.normal_y[v]*y <= 0 for v in ids):
            fail("ambiguous radial stored side")
        if y > 0:
            continue
        coords = {_site(mesh, v) for v in ids}
        a, b = min(coords)
        if (a, b) in cells or coords != {(a,b), (a+1,b), (a+1,b+1), (a,b+1)}:
            fail("radial cell coverage")
        cells.add((a, b))
        active.update(ids)
        faces.append((i, ids))
    if len(cells) != count or len(active) != vertices or len({_site(mesh, i) for i in active}) != vertices:
        fail("radial compact vertex inventory")
    return mesh, sorted(active), faces


def build(group, place, *, author=False):
    """Reconstruct canonical words from bounded controls, never packed corners."""
    certify_angles()
    mesh, active, faces = _grid(place[4], place[6])
    before, texture = srt(place[12:21]), srt(place[21:30])
    outer = tuple(place[i:i+4] for i in (120, 124, 128))
    source = {v: mesh.positions[mesh.first[v]] for v in active}
    points = {v: transform(before, source[v]) for v in active}
    aliases = {v: [] for v in active}
    sums = dict.fromkeys(active, ZERO)
    for rank, (_, ids) in enumerate(faces, place[1]):
        def area(vertices):
            a, b, c = (vertices[v] for v in ids[:3])
            return cross(minus(b, a), minus(c, a))
        n = area(points)
        if area(source)[1] >= 0 or n[1] <= 0:
            fail("radial front winding")
        normal = unit(n)
        for v in ids:
            sums[v] = plus(sums[v], normal)
            aliases[v].append(rank)
    fan = {v: unit(sums[v]) for v in active}
    if (len({p[1] for p in points.values()}) != 1 or
            any(a or c or abs(b-1.) > 2**-18 for a,b,c in fan.values())):
        fail("radial front must be planar")
    bind = []
    for v in active:
        if not 1 <= len(aliases[v]) <= 4:
            fail("radial adjacency count")
        uv = transform(texture, (*mesh.uv[v], 0.))[:2]
        bind.append((v, mesh.first[v], *_positive_zero((*points[v], *uv, fan[v][1]))))
    indices = {v: i for i, v in enumerate(active, place[11])}
    ranks, releases, boxes = [], [], []
    motion = group[4:23]
    for ordinal, (header, ids) in enumerate(faces):
        links = tuple(r for v in ids for r in (*aliases[v], *([NONE]*(4-len(aliases[v])))))
        ranks.append((place[0], ordinal, 0, header, *(indices[v] for v in ids), *links))
        front = tuple(points[v] for v in ids)
        center = pivot(front)
        offset = release(center, motion, author=author)
        releases.append((1, offset))
        boxes.append(sweep(front, tuple(fan[v] for v in ids), center, motion, offset, outer))
    return ranks, releases, bind, boxes


def reconstruct(data, start, g, r, materials, duration):
    """Return one certified sweep per rank after exact byte comparisons."""
    groups = start + HEADER.size
    placements = groups + g*GROUP.size
    ranks = placements + g*PLACEMENT.size
    releases = ranks + r*RANK.size
    binds = releases + r*RELEASE.size
    boxes, material_ids = [], []
    for i in range(g):
        group = GROUP.unpack_from(data, groups + i*GROUP.size)
        place = PLACEMENT.unpack_from(data, placements + i*PLACEMENT.size)
        if group[0] != i or place[9] >= materials:
            fail("radial group or material owner")
        valid_controls(group, place, duration)
        rows, offsets, vertices, bounds = build(group, place)
        for table, fmt, index, entries in ((ranks, RANK, place[1], rows),
                                           (releases, RELEASE, place[1], offsets),
                                           (binds, BIND, place[11], vertices)):
            for j, entry in enumerate(entries, index):
                at = table + j*fmt.size
                if data[at:at+fmt.size] != fmt.pack(*entry):
                    fail("noncanonical radial rank, release or compact vertex")
        boxes.extend(bounds)
        material_ids.extend([place[9]]*len(rows))
    return boxes, material_ids
