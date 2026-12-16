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


@dataclass(frozen=True)
class Corner:
    position: tuple
    uv: tuple
    fan: tuple


@dataclass(frozen=True)
class Prism:
    header: int
    arity: int
    ids: tuple
    pivot: tuple
    release: float


@dataclass(frozen=True)
class Recipe:
    corners: tuple
    ranks: tuple
    shift: tuple


# Neutral motion retains the previous -0.125 * distance² release.
MOTION = (0, 0, .0625, 0, 0, 0, 0, 1, 0, .125, 1, .5, .5, .5, 0, 0, 0, 0, 0)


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
    headers = lons * bands + 2*lons + bands + 1
    vertices = (lons + 1)*(bands + 1) + 2
    if headers > 89 or vertices > 83 or 24*lons*bands + 36*lons > 1824:
        raise ValueError("neutral recipe budget")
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
    for header, face in enumerate(faces):
        normal = radial._polygon_normal(points, face, False)
        for i in face:
            sums[i] = rt.vadd(sums[i], normal)
        if not all(map(inside, face)):
            live.append((header, face))
    for i in range(0, count, w):
        sums[i] = sums[i+lons] = rt.vadd(sums[i], sums[i+lons])
    corners = tuple(Corner(p, tex, radial.unit(total))
                    for p, tex, total in zip(points, uv, sums, strict=True))
    ranks = []
    for header, ids in live:
        n = len(ids)
        if n not in (3, 4) or len(set(ids)) != n:
            raise ValueError("invalid prism")
        pivot = radial.ZERO
        for i in ids:
            pivot = rt.vadd(pivot, corners[i].position)
        pivot = rt.scale(pivot, rt.f32(1/n))
        ranks.append(Prism(header, n, ids, pivot, radial.release(pivot, MOTION, author=True)))
    return Recipe(corners, tuple(ranks), tuple(map(rt.f32, source.shift)))


def prepare(recipe, phase):
    """Prepare only the internal neutral recipe. No mesh import or wire format."""
    if not 0 <= phase <= 1:
        raise ValueError("phase")
    seed = Random(1).seed
    output = []
    for rank, prism in enumerate(recipe.ranks):
        n, pivot, offset = prism.arity, prism.pivot, prism.release
        records = tuple(recipe.corners[i] for i in prism.ids)
        front = tuple(r.position for r in records)
        fan = tuple(r.fan for r in records)
        bind = front + radial.back_points(front, fan, pivot, MOTION)
        _, elapsed = rt.radial_clock(phase, MOTION, offset)
        *_, rz, ry, rx = rt.draws(seed, rank)
        angles = tuple(rt.mul(rt.mul(rt.sub(r, .5), rt.TAU), elapsed) for r in (rx, ry, rz))
        axes = radial.euler(angles)
        bone = radial.compose((radial.IDENTITY, tuple(-x for x in pivot)), (axes, pivot))
        posed = [radial.transform(bone, rt.vadd(p, recipe.shift)) for p in bind]
        sides = [(n+i, n+(i+1)%n, (i+1)%n, i) for i in range(n)]
        if n == 4:
            normals = radial.normals(bind)
        else:
            normals = []
            for ids, copies in [((0, 1, 2), 3), ((5, 4, 3), 3), *((s, 4) for s in sides)]:
                normals.extend([radial.unit(radial._polygon_normal(bind, ids, False))] * copies)
        indices = [*range(2*n), *(i for side in sides for i in side)]
        vertices = tuple(rt.Vertex(posed[i], radial.vector(axes, normal), records[i % n].uv)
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
    recipe = lower(source)
    assert [r.header for r in recipe.ranks] == [*range(5, 15), *range(20, 25)]
    assert [r.arity for r in recipe.ranks] == [4]*10 + [3]*5
    assert sum(4*r.arity - 4 for r in recipe.ranks) == 160
    for row in recipe.ranks:
        assert len(row.ids) == row.arity == len(set(row.ids))
        assert row.release == rt.mul(-.125, rt.dot(row.pivot, row.pivot))
    ranks = prepare(recipe, .75)
    for row, rank in zip(recipe.ranks, ranks, strict=True):
        n = row.arity
        ids = [*range(n), *range(n)]
        for i in range(n):
            ids.extend((i, (i+1)%n, (i+1)%n, i))
        assert [v.uv for v in rank.vertices] == [recipe.corners[row.ids[i]].uv for i in ids]
        assert all(abs(rt.dot(v.normal, v.normal)-1) < 1e-5 for v in rank.vertices)
    unshifted_recipe = lower(replace(source, shift=(0, 0, 0)))
    assert recipe.ranks == unshifted_recipe.ranks
    assert not prepare(lower(replace(source, width=(2, 2, 2))), .75)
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
        ranks = prepare(recipe, phase)
        baseline = prepare(unshifted_recipe, phase)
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
