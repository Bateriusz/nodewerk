"""Bounded procedural geometry/reference for the retained raster bank.

Source-derived formulas and old GenMesh topology are adapted from fr_public
8c8f82c2ae01133370e649bbc05916e7aceecadd. The authoring input contains primitive
recipes and placements, never final mesh vertices. CPU evaluation checks
bounds/topology; runtime vertices are emitted by generated initialization HLSL.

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
from collections import defaultdict
from copy import deepcopy
from dataclasses import dataclass
from functools import lru_cache
import math

from nw06_raster_mesh import QuadMesh, box, add, sub, mul, dot, cross
from nw06_raster import rotation


def unit(v):
    n = dot(v, v)
    return mul(v, 1/math.sqrt(n)) if n > 1e-20 else (0., 0., 0.)


def srt(p, values):
    r = rotation(values[3:6])
    return tuple(values[6+k] + sum(p[j]*values[j]*r[j][k] for j in range(3)) for k in range(3))


IDENTITY = (1., 1., 1., 0., 0., 0., 0., 0., 0.)


def _skip(m, h, count):
    for _ in range(abs(count)): h = m.get(h, "n" if count >= 0 else "p")
    return h


def _multi_split(m, e, splits):
    a = m.positions[m.get(e, "v")]
    b = m.positions[m.get(m.get(e, "n"), "v")]
    for i in range(splits):
        v = len(m.positions); t = (i+1)/(splits+1)
        m.positions.append(add(a, mul(sub(b, a), t)))
        m._bridge(m.next_vertex(e ^ 1), m.previous_vertex(e ^ 1), v)
        e = m.get(e, "n"); m.edges[e//2]["selected"] = True


def _quad_split(m, e, splits, offs, offt):
    if not splits: return
    e1 = _skip(m, e, offs); e2 = _skip(m, e1, 2)
    for q in (e1, e2):
        if not m.edges[q//2].get("selected", False):
            m.edges[q//2]["selected"] = True; _multi_split(m, q, splits)
    for _ in range(splits):
        e2 = _skip(m, e, offt+1)
        m._split(e2, _skip(m, e2, -3)); e = _skip(m, e2, -offt)


@lru_cache(maxsize=64)
def grid(u, v):
    """Old GenMesh Grid face/Face.Edge order, both sides before deletion."""
    m = QuadMesh()
    m.positions = [(x, 0., y) for x, y, _ in m.positions]
    _quad_split(m, m.faces[0]["e"], v-1, 0, 0)
    _quad_split(m, m.faces[1]["e"], v-1, 0, 2)
    for e in m.edges: e["selected"] = False
    for i in range(v*2): _quad_split(m, m.faces[i]["e"], u-1, -1, 1)
    m.verify()
    return m


@dataclass(frozen=True)
class Face:
    positions: tuple
    uv: tuple
    masks: tuple
    mask: int
    source_face: int
    active: bool = True


def _cube_uv(p, side, scale, wrap):
    bm = -1 if side % 2 == 0 else 1
    if side//2 == 0: u, v = bm*p[2]*scale[2]+scale[2]*.5, -p[1]*scale[1]+scale[1]*.5
    elif side//2 == 1: u, v = p[0]*scale[0]+scale[0]*.5, -bm*p[2]*scale[2]+scale[2]*.5
    else: u, v = -bm*p[0]*scale[0]+scale[0]*.5, -p[1]*scale[1]+scale[1]*.5
    if wrap:
        u += {4: scale[2], 1: scale[2]+scale[0], 5: 2*scale[2]+scale[0]}.get(side, 0)
    return (u, v, 0.)


def primitive_faces(recipe):
    kind, tess, flags, transform = recipe["kind"], recipe["tessellation"], recipe["flags"], recipe["srt"]
    faces = []
    if kind == "box":
        m = box(tess)
        scale = transform[:3] if flags & 8 else (1., 1., 1.)
        for fi in range(len(m.faces)):
            points = tuple(m.positions[x] for x in m.corners(fi))
            side = next(j for j in range(6) if all(abs(p[j//2]-(-.5 if j%2 == 0 else .5)) < 1e-7 for p in points))
            uv = tuple(_cube_uv(p, side, scale, flags & 2) for p in points)
            positions = tuple(srt(add(p, (0., .5 if flags & 4 else 0., 0.)), transform) for p in points)
            faces.append(Face(positions, uv, (1 << side,)*4, 1 << side, fi))
    elif kind == "grid":
        m = grid(tess[0], tess[1])
        for fi in range(len(m.faces)):
            points = tuple(m.positions[x] for x in m.corners(fi))
            front = cross(sub(points[1], points[0]), sub(points[2], points[0]))[1] < 0
            uv = tuple((p[0]+.5 if front else .5-p[0], .5-p[2], 0.) for p in points)
            faces.append(Face(tuple(srt(p, transform) for p in points), uv, (1 if front else 2,)*4,
                              1 if front else 2, fi, front or bool(flags & 1)))
    elif kind == "cylinder8":
        ring = tuple((.5*math.sin(i*math.tau/8), -.5*math.cos(i*math.tau/8)) for i in range(8))
        for i in range(8):
            j = (i+1) % 8
            points = ((ring[i][0], .5, ring[i][1]), (ring[i][0], -.5, ring[i][1]),
                      (ring[j][0], -.5, ring[j][1]), (ring[j][0], .5, ring[j][1]))
            uv = ((i/8, 0., 0.), (i/8, 1., 0.), ((i+1)/8, 1., 0.), ((i+1)/8, 0., 0.))
            faces.append(Face(tuple(srt(p, transform) for p in points), uv, (0,)*4, 0, i))
        for cap in range(2):
            y = .5 if cap == 0 else -.5
            for i in range(8):
                a, b = ring[i], ring[(i+1) % 8]
                points = ((0., y, 0.), (a[0], y, a[1]), (b[0], y, b[1]))
                if cap == 0: points = (points[0], points[2], points[1])
                uv = tuple((p[0]+.5, .5-p[2]*(1 if cap == 0 else -1), 0.) for p in points)
                faces.append(Face(tuple(srt(p, transform) for p in points), uv, (1,)*3, 1, 8+cap*8+i))
    else: raise ValueError("retained primitive is not admitted")
    return tuple(faces)


def apply_steps(face, steps):
    p, uv, vm, fm, active = list(face.positions), list(face.uv), list(face.masks), face.mask, face.active
    for row in steps:
        kind = row["op"]
        if kind in ("position_srt", "uv_srt"):
            values = p if kind == "position_srt" else uv
            for k, point in enumerate(values):
                if not row["mask"] or vm[k] & row["mask"]: values[k] = srt(point, row["srt"])
        elif kind == "select_box":
            selected = [all(abs(point[k]-row["center"][k]) <= row["size"][k]/2 for k in range(3)) for point in p]
            bit = row["bit"]
            vm = [(v & ~bit) | (bit if s else 0) for v, s in zip(vm, selected, strict=True)]
            fm = (fm & ~bit) | (bit if all(selected) else 0)
        elif kind == "drop_faces": active = active and not bool(fm & row["mask"])
        elif kind == "invert":
            p.reverse(); uv.reverse(); vm.reverse()
        elif kind == "uv_project":
            n = cross(sub(p[1], p[0]), sub(p[2], p[0]))
            axis = max(range(3), key=lambda k: abs(n[k])); sign = 1 if n[axis] > 0 else -1
            for k, point in enumerate(p):
                q = srt(point, row["srt"])
                if axis == 0: uv[k] = (sign*q[2], -q[1], 0.)
                elif axis == 1: uv[k] = (q[0], -sign*q[2], 0.)
                else: uv[k] = (-sign*q[0], -q[1], 0.)
        elif kind == "bend":
            for k, point in enumerate(p):
                t = min(1., max(0., (point[1]-row["range"][0])/(row["range"][1]-row["range"][0])))
                a, b = srt(point, row["a"]), srt(point, row["b"])
                p[k] = add(a, mul(sub(b, a), t))
        else: raise ValueError("retained mesh step is not admitted")
    return Face(tuple(p), tuple(uv), tuple(vm), fm, face.source_face, active)


def assembly_faces(recipe, *, triangle_limit=None):
    prototypes = {p["id"]: primitive_faces(p) for p in recipe["prototypes"]}
    result = []
    triangles = 0
    for instance, placement in enumerate(recipe["placements"]):
        for face in prototypes[placement["prototype"]]:
            cooked = apply_steps(face, placement["steps"])
            if cooked.active:
                triangles += len(cooked.positions) - 2
                if triangle_limit is not None and triangles > triangle_limit:
                    raise ValueError("retained assembly: aggregate triangle count outside finite bank")
                result.append((placement["material"], instance, cooked))
    return tuple(result)


def assembly_ranges(recipe, material_order, active_faces=None):
    if active_faces is None:
        active_faces = assembly_faces(recipe)
    v2 = recipe.get("version") == 2
    grouped = defaultdict(list)
    for material, instance, face in active_faces:
        key = (material, recipe["placements"][instance]["source_pass"]) if v2 else material
        for j in range(2, len(face.positions)):
            grouped[key].append((instance, face.source_face, (0, j-1, j)))
    if v2:
        if set(material_order) != {material for material, _ in grouped}:
            raise ValueError("retained producer material coverage differs")
        default_order = tuple(key for material in material_order for key in sorted(grouped) if key[0] == material)
        order = recipe.get("range_order", default_order)
    else:
        order = material_order
    if set(grouped) != set(order) or len(grouped) != len(order):
        raise ValueError("retained producer material/range coverage differs")
    first, ranges, triangles = 0, [], []
    for key in order:
        rows = grouped[key]; count = 3*len(rows)
        span = dict(material=key[0] if v2 else key, first_index=first, index_count=count,
                    first_vertex=first, vertex_count=count)
        if v2:
            span["source_pass"] = key[1]
        ranges.append(span)
        triangles.extend(rows); first += count
    return tuple(ranges), tuple(triangles)


class Random:
    def __init__(self, seed=1):
        initial = (seed+17*seed+121*seed+(121*seed//17)) & 0xffffffff
        self.seed = initial
        for _ in range(3): self.next(); self.seed ^= initial
        self.next()

    def next(self):
        a = (self.seed*0x343fd+0x269ec3) & 0xffffffff
        self.seed = (a*0x343fd+0x269ec3) & 0xffffffff
        return ((self.seed >> 10) & 0xffff) | ((a << 6) & 0xffff0000)

    def uniform(self): return (self.next() & 0x3fffffff)/0x40000000


def perlin_permutation(rng):
    values = [rng.next() % 65536 for _ in range(256)]
    order = list(range(256))
    for i in range(255):
        for j in range(i+1, 256):
            if values[i] > values[j]:
                values[i], values[j] = values[j], values[i]; order[i], order[j] = order[j], order[i]
    return tuple(order * 2)


@lru_cache(maxsize=1)
def permutation():
    return perlin_permutation(Random())


GRADIENTS = ((1,1,0),(-1,1,0),(1,-1,0),(-1,-1,0),(1,0,1),(-1,0,1),(1,0,-1),(-1,0,-1),
             (0,1,1),(0,-1,1),(0,1,-1),(0,-1,-1),(1,1,0),(-1,1,0),(0,-1,1),(0,-1,-1))


def vector_perlin(point):
    cell = tuple(math.floor(x) for x in point)
    f = tuple(x-i for x, i in zip(point, cell, strict=True))
    f = tuple(x*x*x*(10+x*(6*x-15)) for x in f)
    x, y, z = (i & 255 for i in cell); p = permutation(); result = [0., 0., 0.]
    for dz in range(2):
        for dy in range(2):
            for dx in range(2):
                g = GRADIENTS[p[p[p[x+dx]+y+dy]+z+dz] & 15]
                w = math.prod(f[k] if side else 1-f[k] for k, side in enumerate((dx, dy, dz)))
                for k in range(3): result[k] += w*g[k]
    return tuple(result)


def receiver_faces(recipe):
    """Cook the four source-ordered branch polygons, preserving alias normals."""
    result = []
    for branch in recipe["branches"]:
        for face in primitive_faces(branch["primitive"]):
            f = apply_steps(face, branch["steps"])
            if not f.active: continue
            points = []
            noise = branch["displacement"]
            for p in f.positions:
                if noise and all(abs(p[k]-noise["center"][k]) <= noise["size"][k]/2 for k in range(3)):
                    v = vector_perlin(tuple(p[k]*noise["domain"][k] for k in range(3)))
                    p = add(p, tuple(v[k]*noise["amplitude"][k] for k in range(3)))
                points.append(p)
            uv = tuple(srt(p if branch["uv_source"] == "position" else u, branch["uv_srt"])
                       for p, u in zip(points, f.uv, strict=True))
            if "post_transform" in branch:
                points = tuple(srt(p, branch["post_transform"]) for p in points)
            else:
                points = tuple(add(p, branch["translation"]) for p in points)
            result.append((branch["id"], Face(points, uv, f.masks, f.mask, f.source_face)))
    return tuple(result)


def fragment_attributes(recipe):
    rng = Random(recipe["motion"]["seed"]); motion = recipe["motion"]; rows = []
    for _, face in receiver_faces(recipe):
        center = tuple(sum(p[k] for p in face.positions)/4 for k in range(3))
        for _ in range(3): rng.uniform()  # zero speed still consumes source draws
        distance = sub(center, motion["center"])
        delay = motion["delay_constant"]+motion["delay_distance"]*dot(distance, distance)**motion["delay_power"]+motion["delay_random"]*rng.uniform()
        rz, ry, rx = ((rng.uniform()*2-1)*motion["rotation_rate"][k] for k in (2,1,0))
        rows.append(dict(center=center, delay=delay, rate=(rx,ry,rz)))
    return tuple(rows)
