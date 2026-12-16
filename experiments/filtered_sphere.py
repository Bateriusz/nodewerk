"""Isolated filtered sphere candidate. Run with tools on PYTHONPATH.

Reference: farbrausch/fr_public 8c8f82c2, werkkzeug3/genminmesh.cpp
(MakeGrid, MinMesh_Sphere, SelectCube, DeleteFaces). Neutral inputs only.
The source chart, numeric certificate, package and shader remain out of scope.
"""
from dataclasses import dataclass, replace
from importlib.util import module_from_spec, spec_from_file_location
from math import cos, isfinite, pi, sin

import film_quad_radial_math as radial
import film_quad_runtime as rt
from nw06_retained_geometry_wire import Random


@dataclass(frozen=True)
class FilteredSphere:
    longitude: int = 5
    bands: int = 3
    center: tuple = (0, -.5, 0)
    width: tuple = (2, 1, 2)
    shift: tuple = (0, .5, 0)


def lower(source):
    """Lower an asymmetric neutral sphere with independent seam UVs."""
    lons, bands = source.longitude, source.bands
    if any(type(x) is not int or not 3 <= x <= 8 for x in (lons, bands)):
        raise ValueError("neutral tessellation")
    for vector in (source.center, source.width, source.shift):
        if (type(vector) is not tuple or len(vector) != 3 or
                any(type(x) not in (int, float) or not -2 <= x <= 2 or not isfinite(x)
                    for x in vector)):
            raise ValueError("neutral vector")
    if min(source.width) < 0:
        raise ValueError("negative box width")
    w = lons + 1
    count = w * (bands + 1)
    points, uv, faces = [], [], []
    for y in range(bands + 1):
        for x in range(w):
            u, v = x / lons, 1 - y / bands
            a = (1 - (x % lons) / lons) * 2 * pi
            b = (.5 + v * bands) * pi / (bands + 1)
            points.append(tuple(map(rt.f32, (-sin(b)*sin(a), cos(b), -sin(b)*cos(a)))))
            uv.append((rt.f32(u), rt.f32(v)))
            i = y*w + x
            if x < lons and y < bands:
                faces.append((i, i+w, i+w+1, i+1))
    for k in (0, 1):
        base = k*bands*w
        points.append((0, points[base][1], 0))
        uv.append((1, 1-k))
        for x in range(lons):
            faces.append((count+k, base+x+k, base+x+1-k))

    def inside(i):
        # The neutral pre-scale is 2. Select in primitive coordinates.
        return all(abs(rt.sub(p*.5, rt.f32(c))) <= rt.f32(d*.5)
                   for p, c, d in zip(points[i], source.center, source.width, strict=True))

    sums = [radial.ZERO] * len(points)
    live = []
    for face in faces:
        normal = radial._polygon_normal(points, face, False)
        for i in face:
            sums[i] = rt.vadd(sums[i], normal)
        if not all(map(inside, face)):
            live.append(face)
    for i in range(0, count, w):
        sums[i] = sums[i+lons] = rt.vadd(sums[i], sums[i+lons])
    return points, uv, tuple(map(radial.unit, sums)), live


def prepare(source, phase):
    """Use the portable radial clock, indexed random stream, extrusion and rigid transform."""
    if not 0 <= phase <= 1:
        raise ValueError("phase")
    points, uv, fans, live = lower(source)
    seed = Random(1).seed
    motion = (0, 0, .0625, 0, 0, 0, 0, 1, 0)
    output = []
    for rank, face in enumerate(live):
        n = len(face)
        front = tuple(points[i] for i in face)
        fan = tuple(fans[i] for i in face)
        pivot = radial.ZERO
        for p in front:
            pivot = rt.vadd(pivot, p)
        pivot = rt.scale(pivot, rt.f32(1/n))
        bind = front + radial.back_points(front, fan, pivot, motion)
        offset = rt.mul(-.125, rt.dot(pivot, pivot))
        _, elapsed = rt.radial_clock(phase, motion, offset)
        *_, rz, ry, rx = rt.draws(seed, rank)
        angles = tuple(rt.mul(rt.mul(rt.sub(r, .5), rt.TAU), elapsed) for r in (rx, ry, rz))
        axes = radial.euler(angles)
        bone = radial.compose((radial.IDENTITY, tuple(-x for x in pivot)), (axes, pivot))
        posed = [radial.transform(bone, rt.vadd(p, source.shift)) for p in bind]
        sides = [(n+i, n+(i+1)%n, (i+1)%n, i) for i in range(n)]
        if n == 4:
            normals = radial.normals(bind)
        else:
            normals = []
            for ids, copies in [((0, 1, 2), 3), ((5, 4, 3), 3), *((s, 4) for s in sides)]:
                normals.extend([radial.unit(radial._polygon_normal(bind, ids, False))] * copies)
        indices = [*range(2*n), *(i for side in sides for i in side)]
        vertices = tuple(rt.Vertex(posed[i], radial.vector(axes, normal), uv[face[i % n]])
                         for i, normal in zip(indices, normals, strict=True))
        output.append(rt.PreparedRank(False, vertices, elapsed))
    return output


def triangle_runtime():
    """Private instance of the unmodified hit kernel with an eight-triangle prism inventory."""
    spec = spec_from_file_location("sphere_probe_runtime", rt.__file__)
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    module.TRIANGLES = ((0, 1, 2), (5, 4, 3),
                        *((i, i+a, i+b) for i in (6, 10, 14) for a, b in ((1, 2), (2, 3))))
    return module


def check():
    source = FilteredSphere()
    ranks = prepare(source, .75)
    assert not prepare(replace(source, width=(2, 2, 2)), .75)
    assert [len(r.vertices) for r in ranks] == [24]*10 + [18]*5
    assert ranks[0].vertices[0].uv[0] == 0 and ranks[4].vertices[3].uv[0] == 1
    cap = triangle_runtime()
    assert len(rt.TRIANGLES) == 12
    for rank in ranks:
        kernel = cap if len(rank.vertices) == 18 else rt
        a, b, c = rank.vertices[:3]
        center = rt.scale(rt.vadd(rt.vadd(a.position, b.position), c.position), 1/3)
        normal = rt.face(a.position, b.position, c.position)
        origin = rt.vadd(center, rt.scale(normal, .125))
        ray = rt.scale(normal, -1)
        hit = kernel.intersect(rank, origin, ray, 0, .25)
        assert hit and hit.ordinal == 0 and abs(hit.distance - .125) < 1e-5
        for j in (0, 1):
            assert abs(hit.uv[j] - (a.uv[j]+b.uv[j]+c.uv[j])/3) < 1e-5
        assert kernel.intersect(rank, origin, ray, 0, .25, occlusion=True)
    for phase in (0, .75, 1):
        ranks = prepare(source, phase)
        baseline = prepare(replace(source, shift=(0, 0, 0)), phase)
        hits = 0
        for index, (rank, unshifted) in enumerate(zip(ranks, baseline, strict=True)):
            *_, rz, ry, rx = rt.draws(Random(1).seed, index)
            angles = tuple(rt.mul(rt.mul(rt.sub(r, .5), rt.TAU), unshifted.elapsed)
                           for r in (rx, ry, rz))
            expected = radial.vector(radial.euler(angles), source.shift)
            for vertex, ref in zip(rank.vertices, unshifted.vertices, strict=True):
                delta = rt.vsub(vertex.position, ref.position)
                assert max(map(abs, rt.vsub(delta, expected))) < 1e-5, (phase, index, delta, expected)
            kernel = cap if len(rank.vertices) == 18 else rt
            for ordinal, ids in enumerate(kernel.TRIANGLES):
                a, b, c = (rank.vertices[i].position for i in ids)
                center = rt.scale(rt.vadd(rt.vadd(a, b), c), 1/3)
                normal = rt.face(a, b, c)
                origin = rt.vadd(center, rt.scale(normal, .001))
                hit = kernel.intersect(rank, origin, rt.scale(normal, -1), 0, .002)
                assert hit and hit.ordinal == ordinal and abs(hit.distance - .001) < 1e-5, (
                    phase, index, ordinal, hit)
                hits += 1
        assert hits == 160
        print(f"Phase {phase}: bind shifts and {hits} triangle hits passed")
    print("Neutral sphere: 10 quads and 5 caps passed primary and occlusion checks")


if __name__ == "__main__":
    check()
