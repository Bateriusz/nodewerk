"""Source-ordered quad topology and authoring geometry reference.

Half-edge mutations adapt GenThree at fr_public 8c8f82c2ae01133370e649bbc05916e7aceecadd.
Only topology metadata is shipped; authored positions remain GPU generated.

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
from copy import deepcopy
from dataclasses import dataclass
from functools import lru_cache
import math


def add(a, b): return tuple(x+y for x, y in zip(a, b, strict=True))
def sub(a, b): return tuple(x-y for x, y in zip(a, b, strict=True))
def mul(a, b): return tuple(x*b for x in a)
def dot(a, b): return sum(x*y for x, y in zip(a, b, strict=True))
def cross(a, b):
    return (a[1]*b[2]-a[2]*b[1], a[2]*b[0]-a[0]*b[2], a[0]*b[1]-a[1]*b[0])


class QuadMesh:
    def __init__(self):
        self.positions = [(.5, -.5, 0), (.5, .5, 0), (-.5, .5, 0), (-.5, -.5, 0)]
        self.edges = [dict(v=[i, (i+1) % 4], f=[0, 1],
                           n=[2*((i+1) % 4), 2*((i-1) % 4)+1],
                           p=[2*((i-1) % 4), 2*((i+1) % 4)+1], t=[-1, -1])
                      for i in range(4)]
        self.faces = [dict(e=0, selected=True), dict(e=1, selected=False)]

    def get(self, h, field): return self.edges[h//2][field][h % 2]
    def put(self, h, field, value): self.edges[h//2][field][h % 2] = value
    def next_vertex(self, h): return self.get(h, "p") ^ 1
    def previous_vertex(self, h): return self.get(h ^ 1, "n")

    def loop(self, h):
        result = [h]
        while (h := self.get(h, "n")) != result[0]:
            if h in result or len(result) > len(self.edges)*2:
                raise ValueError("raster mesh: malformed half-edge cycle")
            result.append(h)
        return result

    def corners(self, face):
        return tuple(self.get(h, "v") for h in self.loop(self.faces[face]["e"]))

    def _fix(self, h):
        start, v = h, self.get(h, "v")
        while True:
            self.put(h, "v", v)
            h = self.next_vertex(h)
            if h == start: return

    def _bridge(self, a, d, va):
        v1 = self.get(a, "v")
        if self.get(d, "v") != v1: raise ValueError("raster mesh: invalid bridge")
        a ^= 1
        p0, n1, eid = self.get(d, "p"), self.get(a, "n"), len(self.edges)
        if n1 == d: p0, n1 = 2*eid+1, 2*eid
        edge = deepcopy(self.edges[a//2])
        edge.update(v=[va, v1], f=[self.get(d, "f"), self.get(a, "f")],
                    n=[d, n1], p=[p0, a], t=[-1, -1])
        self.edges.append(edge)
        self.put(d, "p", 2*eid); self.put(p0, "n", 2*eid)
        self.put(n1, "p", 2*eid+1); self.put(a, "n", 2*eid+1)
        self._fix(2*eid); self._fix(d)

    def _split(self, i0, i1):
        f0 = self.get(i0, "f")
        if f0 != self.get(i1, "f") or i0 == i1: raise ValueError("raster mesh: invalid split")
        p0, p1 = self.get(i0, "p"), self.get(i1, "p")
        eid, f1 = len(self.edges), len(self.faces)
        edge = deepcopy(self.edges[i0//2])
        edge.update(v=[self.get(i1, "v"), self.get(i0, "v")], f=[f0, f0],
                    n=[i0, i1], p=[p1, p0], t=[-1, -1])
        self.edges.append(edge)
        self.put(i0, "p", 2*eid); self.put(p0, "n", 2*eid+1)
        self.put(i1, "p", 2*eid+1); self.put(p1, "n", 2*eid)
        self.faces.append(deepcopy(self.faces[f0]))
        self.faces[f0]["e"], self.faces[f1]["e"] = i0, i1
        for h in self.loop(i1): self.put(h, "f", f1)

    def _border(self, h):
        return self.faces[self.get(h, "f")]["selected"] and not self.faces[self.get(h ^ 1, "f")]["selected"]

    def extrude(self):
        ec, created = len(self.edges), []
        for h in range(ec*2):
            self.put(h, "t", -1)
            if self._border(h):
                self.put(h, "t", 0)
                q = h
                while True:
                    q = self.next_vertex(q)
                    if self._border(q ^ 1): break
                va = len(self.positions)
                self.positions.append(self.positions[self.get(h, "v")])
                created.append(va)
                self._bridge(q, h, va)
        for h in range(ec*2):
            if self.get(h, "t") == 0:
                i0 = self.get(h, "p")
                i1 = self.get(self.get(h, "n"), "n")
                f1 = len(self.faces)
                self._split(i1, i0)
                self.faces[f1]["selected"] = False
        return created

    def verify(self):
        for fi, face in enumerate(self.faces):
            hs = self.loop(face["e"])
            if len(hs) != 4: raise ValueError("raster mesh: only closed quads are admitted")
            for h in hs:
                if (self.get(h, "f") != fi or self.get(self.get(h, "n"), "p") != h
                        or self.get(h ^ 1, "v") != self.get(self.get(h, "n"), "v")):
                    raise ValueError("raster mesh: inconsistent half-edge topology")

    def subdivide(self, alpha):
        """Return old-level stencils; preserve source Face.Edge mutation."""
        self.verify()
        old = tuple(self.positions)
        vc, ec, fc = len(old), len(self.edges), len(self.faces)
        faces = [self.corners(i) for i in range(fc)]
        centers = [tuple(sum(old[v][k] for v in f)/4 for k in range(3)) for f in faces]
        stencils = []
        for v in range(vc):
            ring = [h for h in range(ec*2) if self.get(h, "v") == v]
            n = len(ring)
            terms = [(v, 1-2*alpha/n)]
            for h in ring:
                terms.append((self.get(h ^ 1, "v"), alpha/(n*n)))
                terms.extend((q, alpha/(4*n*n)) for q in faces[self.get(h, "f")])
            stencils.append(tuple(terms))
        for fi in range(fc):
            self.faces[fi].update(t=-1, c=len(self.positions))
            uvs = self.faces[fi].get("uvs")
            if uvs is not None:
                uvs[len(self.positions)] = tuple(sum(uvs[v][axis] for v in faces[fi]) / 4 for axis in (0, 1))
            self.positions.append(centers[fi])
            stencils.append(tuple((v, .25) for v in faces[fi]))
        for h in range(0, ec*2, 2):
            a, b = self.get(h, "v"), self.get(h ^ 1, "v")
            f0, f1 = self.get(h, "f"), self.get(h ^ 1, "f")
            va = len(self.positions)
            for f in (f0, f1):
                uvs = self.faces[f].get("uvs")
                if uvs is not None:
                    uvs[va] = tuple((uvs[a][axis] + uvs[b][axis]) / 2 for axis in (0, 1))
            terms = [(a, .5-alpha/4), (b, .5-alpha/4)]
            terms.extend((v, alpha/16) for f in (f0, f1) for v in faces[f])
            stencils.append(tuple(terms))
            self.positions.append((0., 0., 0.))
            self._bridge(self.next_vertex(h ^ 1), self.previous_vertex(h ^ 1), va)
            self.faces[self.get(h, "f")]["t"] = h
            self.faces[self.get(h ^ 1, "f")]["t"] = self.get(h ^ 1, "p")
        for fi in range(fc):
            e = self.faces[fi]["t"]
            end, temp = e, []
            while True:
                e = self.get(e, "n"); temp.append(e); e = self.get(e, "n")
                if e == end: break
            self._bridge(self.next_vertex(temp[0]), temp[0], self.faces[fi]["c"])
            for h in temp[1:]: self._split(self.get(self.get(self.get(h, "p"), "p"), "p"), h)
        self.positions[:] = [tuple(sum(old[v][k]*w for v, w in terms) for k in range(3)) for terms in stencils]
        for fi, face in enumerate(self.faces):
            uvs = face.get("uvs")
            if uvs is not None:
                face["uvs"] = {v: uvs[v] for v in self.corners(fi)}
        self.verify()
        return tuple(stencils)


def box(tessellation):
    mesh = QuadMesh()
    for v in mesh.extrude(): mesh.positions[v] = add(mesh.positions[v], (0, 0, 1))
    mesh.positions[:] = [add(p, (.5, .5, 0)) for p in mesh.positions]
    for axis, tess in enumerate(tessellation):
        for face in mesh.faces:
            face["selected"] = all(abs(mesh.positions[mesh.get(h, "v")][axis]-1) <= .1 for h in mesh.loop(face["e"]))
        for _ in range(1, tess):
            mesh.extrude()
            selected = {mesh.get(h, "v") for f in mesh.faces if f["selected"] for h in mesh.loop(f["e"])}
            for v in selected:
                p = list(mesh.positions[v]); p[axis] += 1; mesh.positions[v] = tuple(p)
    mesh.positions[:] = [tuple(p[k]/tessellation[k]-.5 for k in range(3)) for p in mesh.positions]
    mesh.verify()
    return mesh


@dataclass(frozen=True)
class MeshLevel:
    positions: tuple
    faces: tuple
    stencils: tuple
    corner_uvs: tuple = ()

    def normal_pairs(self):
        pairs = [[] for _ in self.positions]
        for face in self.faces:
            for k, v in enumerate(face): pairs[v].append((face[(k+1)%4], face[(k-1)%4]))
        return tuple(tuple(p) for p in pairs)

    def normals(self):
        result, min_edge, min_normal = [], math.inf, math.inf
        for v, pairs in enumerate(self.normal_pairs()):
            accum = (0., 0., 0.)
            for a, b in pairs:
                da, db = sub(self.positions[a], self.positions[v]), sub(self.positions[b], self.positions[v])
                aa, bb = dot(da, da), dot(db, db)
                min_edge = min(min_edge, aa, bb)
                if min(aa, bb) < 2**-24: raise ValueError("raster mesh: edge squared length below 2^-24")
                accum = add(accum, mul(cross(da, db), 1/math.sqrt(aa*bb)))
            nn = dot(accum, accum); min_normal = min(min_normal, nn)
            if nn < 2**-12: raise ValueError("raster mesh: smooth normal squared length below 2^-12")
            result.append(mul(accum, 1/math.sqrt(nn)))
        return tuple(result), min_edge, min_normal


def _cube_uvs(mesh):
    """Source Cube maps UV independently of its welded position topology."""
    for face_id, face in enumerate(mesh.faces):
        vertices = mesh.corners(face_id)
        axis, = [a for a in range(3) if abs(mesh.positions[vertices[0]][a]) == .5
                 and all(mesh.positions[i][a] == mesh.positions[vertices[0]][a] for i in vertices)]
        side = 2 * mesh.positions[vertices[0]][axis]
        face["uvs"] = {
            i: (.5 + side*z, .5-y) if axis == 0 else
               (.5+x, .5-side*z) if axis == 1 else (.5-side*x, .5-y)
            for i in vertices for x, y, z in (mesh.positions[i],)
        }


def derive(tessellation, scale, translation, iterations, alpha, *, uv_layout=None):
    expected = 2*(tessellation[0]*tessellation[1]+tessellation[0]*tessellation[2]+tessellation[1]*tessellation[2]) * 4**iterations
    if expected > 4096: raise ValueError("raster mesh: final quad count exceeds 4096")
    mesh = box(tessellation)
    grid = tuple(tuple(round((p[k]+.5)*tessellation[k]) for k in range(3)) for p in mesh.positions)
    if uv_layout == "cube_faces":
        _cube_uvs(mesh)
    position_uvs = tuple(p[:2] for p in mesh.positions) if uv_layout == "position" else ()
    mesh.positions[:] = [tuple(p[k]*scale[k]+translation[k] for k in range(3)) for p in mesh.positions]
    levels, stencil = [], ()
    for i in range(iterations+1):
        faces = tuple(mesh.corners(f) for f in range(len(mesh.faces)))
        if position_uvs:
            corner_uvs = tuple(tuple(position_uvs[v] for v in corners) for corners in faces)
        elif uv_layout == "cube_faces":
            corner_uvs = tuple(tuple(face["uvs"][v] for v in corners)
                               for face, corners in zip(mesh.faces, faces, strict=True))
        else:
            corner_uvs = ()
        level = MeshLevel(tuple(mesh.positions), faces, stencil, corner_uvs)
        if max(abs(x) for p in level.positions for x in p) > 8: raise ValueError("raster mesh: position outside [-8,8]")
        level.normals()
        levels.append(level)
        if i < iterations:
            stencil = mesh.subdivide(alpha)
            if position_uvs:
                position_uvs = tuple(tuple(sum(position_uvs[v][axis]*weight for v, weight in terms)
                                           for axis in (0, 1)) for terms in stencil)
    return grid, tuple(levels)


def _skip(m, h, count):
    for _ in range(abs(count)): h = m.get(h, "n" if count >= 0 else "p")
    return h


def _multi_split(m, e, splits, interpolate=None):
    a = m.positions[m.get(e, "v")]
    b = m.positions[m.get(m.get(e, "n"), "v")]
    for i in range(splits):
        v = len(m.positions); t = (i+1)/(splits+1)
        m.positions.append(add(a, mul(sub(b, a), t)) if interpolate is None else interpolate(a, b, t))
        m._bridge(m.next_vertex(e ^ 1), m.previous_vertex(e ^ 1), v)
        e = m.get(e, "n"); m.edges[e//2]["selected"] = True


def _quad_split(m, e, splits, offs, offt, interpolate=None):
    if not splits: return
    e1 = _skip(m, e, offs); e2 = _skip(m, e1, 2)
    for q in (e1, e2):
        if not m.edges[q//2].get("selected", False):
            m.edges[q//2]["selected"] = True
            if interpolate is None:
                _multi_split(m, q, splits)
            else:
                _multi_split(m, q, splits, interpolate)
    for _ in range(splits):
        e2 = _skip(m, e, offt+1)
        m._split(e2, _skip(m, e2, -3)); e = _skip(m, e2, -offt)


@lru_cache(maxsize=64)
def grid(u, v, *, corners=None, interpolate=None):
    """Old GenMesh Grid face/Face.Edge order, both sides before deletion."""
    m = QuadMesh()
    m.positions = [(x, 0., y) for x, y, _ in m.positions] if corners is None else list(corners)
    _quad_split(m, m.faces[0]["e"], v-1, 0, 0, interpolate)
    _quad_split(m, m.faces[1]["e"], v-1, 0, 2, interpolate)
    for e in m.edges: e["selected"] = False
    for i in range(v*2):
        _quad_split(m, m.faces[i]["e"], u-1, -1, 1, interpolate)
    m.verify()
    return m
