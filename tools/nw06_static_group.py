"""Finite assembly3 admission and data for RGR1 static groups.

Topology and transforms are the only geometry input to INIT. The staged CPU
evaluation below is an admission check, never a source of runtime vertices.
"""
import json
import math
import struct

from nw06_raster import integer, object_exact, rotation, vector
from nw06_retained import _list, fail
from nw06_retained_contract import MAX_PROTOTYPES, MAX_V2_PLACEMENTS, MAX_V2_PRODUCER_TRIANGLES
import nw06_retained_geometry_recipe as recipe
import nw06_retained_geometry_wire as wire
from nw06_static_retained import _cross32, _primitive32, _rounded, _srt32, _sub32


def parse_assembly(text, at, *, deformed=False):
    def pairs(items):
        result = {}
        for key, value in items:
            if key in result:
                fail(at, "duplicate key " + key)
            result[key] = value
        return result

    # json's default integer conversion drops the sign of -0. This distinction
    # matters for authored SRT data, even when generated matrix zeros are +0.
    try:
        raw = json.loads(text, object_pairs_hook=pairs, parse_int=lambda s: -0.0 if s == "-0" else int(s),
                         parse_constant=lambda s: fail(at, "nonfinite " + s))
    except (RecursionError, json.JSONDecodeError) as err:
        fail(at, "invalid assembly JSON: " + str(err))
    return assembly(raw, at, deformed=deformed)


def _srt(values, at, *, uv=False):
    packed = vector(values, 9, -4096, 4096, at)
    if not uv and min(packed[:3]) < 2**-16:
        fail(at, "geometric scale must be positive and nonsingular")
    return tuple(math.copysign(x, source) if x == 0 else x for x, source in zip(packed, values, strict=True))


def _steps(raw, at):
    steps = []
    for row in _list(raw, 0, 48, at):
        if type(row) is not dict or row.get("op") not in ("position_srt", "uv_srt", "uv_project"):
            fail(at, "expected a position or UV step")
        op = row["op"]
        if op == "uv_project":
            object_exact(row, ("op", "srt"), at)
        else:
            object_exact(row, ("op", "mask", "srt"), at)
            integer(row["mask"], 0, 0, at + ".mask")
        steps.append(dict(op=op, srt=_srt(row["srt"], at, uv=op != "position_srt")))
    return tuple(steps)


def assembly(raw, at="assembly3", *, deformed=False):
    object_exact(raw, ("version", "prototypes", "placements", "transform"), at)
    version = 5 if deformed else 3
    integer(raw["version"], version, version, at + ".version")
    prototypes, costs = [], {}
    for row in _list(raw["prototypes"], 1, MAX_PROTOTYPES, at):
        object_exact(row, ("id", "kind", "tessellation", "flags", "srt"), at)
        ident = integer(row["id"], 0, 65535, at + ".id")
        if ident in costs:
            fail(at, "duplicate prototype ID")
        kind = row["kind"]
        tess = vector(row["tessellation"], 3, 1, 32, at + ".tessellation", True)
        x, y, z = tess
        flags = integer(row["flags"], 0, 15, at + ".flags")
        if deformed and (kind != "box" or not flags & 1):
            fail(at, "assembly5 requires creased boxes")
        if kind == "box":
            costs[ident] = 4 * (x*y + x*z + y*z)
        elif kind == "cylinder" and x >= 3 and y == z == 1 and flags in (0, 2):
            costs[ident] = 4 * x
        else:
            fail(at, "expected box or closed cylinder with [3..32,1,1] and flags 0/2")
        prototypes.append(dict(id=ident, kind=kind, tessellation=tess, flags=flags, srt=_srt(row["srt"], at)))

    placements, ranges, used = [], set(), set()
    count = 0
    for row in _list(raw["placements"], 1, MAX_V2_PLACEMENTS, at):
        object_exact(row, ("prototype", "steps", "material", "source_pass"), at)
        ref = integer(row["prototype"], 0, 65535, at + ".prototype")
        if ref not in costs:
            fail(at, "foreign prototype")
        count += costs[ref]
        if count > MAX_V2_PRODUCER_TRIANGLES:
            fail(at, "aggregate triangle limit")
        used.add(ref)
        material = integer(row["material"], 0, 65535, at + ".material")
        source_pass = integer(row["source_pass"], 0, 65535, at + ".source_pass")
        ranges.add((material, source_pass))
        if deformed:
            from nw06_static_deform import steps
            cooked = steps(row["steps"], at, _srt)
        else:
            cooked = _steps(row["steps"], at)
        placements.append(dict(prototype=ref, steps=cooked))
    if used != costs.keys() or len(ranges) != 1:
        fail(at, "all prototypes must be live in one material/source-pass range")
    material, source_pass = ranges.pop()
    return dict(prototypes=tuple(prototypes), placements=tuple(placements), transform=_srt(raw["transform"], at),
                material=material, source_pass=source_pass, triangles=count, **({"deformed": True} if deformed else {}))


def check_totals(groups):
    if (len(groups) != 2 or sum(len(g["prototypes"]) for g in groups) > MAX_PROTOTYPES
            or sum(len(g["placements"]) for g in groups) > MAX_V2_PLACEMENTS
            or sum(g["triangles"] for g in groups) > MAX_V2_PRODUCER_TRIANGLES):
        fail("assembly3", "two groups must fit the aggregate retained geometry budgets")


def topology(primitive):
    if primitive["kind"] == "box":
        yield from recipe.topology(primitive)
        return
    n = primitive["tessellation"][0]
    for i in range(n):
        j = (i + 1) % n
        yield ((j, 1, 0, 0), (j, 0, 0, 0), (i, 0, 0, 0), (i, 1, 0, 0)), 4
    for y, side in ((1, 1), (0, 2)):
        center = (0, y, 1, side)
        for i in range(n):
            j = (i + 1) % n
            a, b = (j, i) if y else (i, j)
            yield (center, (a, y, 0, side), (b, y, 0, side), center), 3


def tables_for_group(group):
    rows = {name: [] for name, _, _ in wire.SECTIONS[wire.STATIC_GROUP]}
    transforms = {}

    def srt_index(value):
        words = recipe._words(value)
        if words not in transforms:
            transforms[words] = len(transforms)
            packed = recipe._transform(value)
            rows["Scale"].append(packed[:3])
            rows["Rotation"].append(packed[3:12])
            rows["Translation"].append(packed[12:])
        return transforms[words]

    rows["Extra"].append((0, 0, 0))
    rows["Assembly"].append(recipe._transform(group["transform"]))
    prototypes = {}
    for proto, p in enumerate(group["prototypes"]):
        kind = 3 if p["kind"] == "cylinder" else 0
        ring = wire.cylinder_ring(p["tessellation"][0]) if kind else ()
        first = len(rows["FaceIndex"])
        rows["Primitive"].append((kind, first, p["flags"], srt_index(p["srt"])))
        rows["Tessellation"].append(p["tessellation"])
        rows["RingIndex"].append((len(rows["Ring"]), len(ring)))
        rows["Ring"].extend(ring)
        for face, (keys, count) in enumerate(topology(p)):
            rows["FaceIndex"].append((len(rows["Corner"]), count, face))
            rows["Corner"].extend(keys)
        prototypes[p["id"]] = proto, range(first, len(rows["FaceIndex"]))
    opcodes = {"position_srt": 0, "uv_srt": 1, "uv_project": 5}
    for instance, placement in enumerate(group["placements"]):
        proto, faces = prototypes[placement["prototype"]]
        rows["Placement"].append((proto, len(rows["Step"]), len(placement["steps"])))
        for step in placement["steps"]:
            kind = step["op"]
            if kind == "bend":
                extra = len(rows["Extra"])
                rows["Extra"].append((0, 0, 0))
                rows["Step"].append((6, srt_index(step["a"]), srt_index(step["b"]), extra))
            elif kind == "perlin_displace":
                extra = len(rows["Extra"])
                rows["Extra"].extend((recipe._words(step["domain_scale"]), recipe._words(step["amplitude"])))
                rows["Step"].append((7, extra, extra+1, 0))
            else:
                rows["Step"].append((opcodes[kind], 0, srt_index(step["srt"]), 0))
        for face in faces:
            for lane in range(2, rows["FaceIndex"][face][1]):
                rows["TriangleFace"].append((instance, face))
                rows["TriangleCorners"].append((0, lane-1, lane))
    if not rows["Step"]:
        rows["Step"].append((3, 0, 0, 0))
    return rows


def payload(group, ordinal, owner):
    """Emit every live prototype and fan in source order without a mesh bake."""
    rows = tables_for_group(group)
    deformed = group.get("deformed", False)
    if deformed:
        from nwp_retained_geometry_recipe import evaluate_deformed_group
        evaluate_deformed_group(rows, measure=True)
    return recipe.pack(wire.STATIC_GROUP, ordinal, owner, rows, deformed=deformed)


def _normal_srt(normal, transform):
    scaled = tuple(_rounded(x/s) for x, s in zip(normal, transform[:3], strict=True))
    matrix = rotation(transform[3:6])
    result = []
    for axis in range(3):
        a, b, c = (_rounded(scaled[j]*matrix[j][axis]) for j in range(3))
        result.append(_rounded(_rounded(a+b)+c))
    return tuple(result)


def _squared(normal):
    a, b, c = (_rounded(x*x) for x in normal)
    square = _rounded(_rounded(a+b)+c)
    if square <= _rounded(1e-20):
        fail("assembly3", "degenerate triangle or normal")
    return square


def _basis(p, face, keys, count):
    if p["kind"] == "box":
        points, uvs, _ = _primitive32(p, (keys, count))
        side = keys[0][3]
        normal = tuple((1. if side & 1 else -1.) if k == side//2 else 0. for k in range(3))
        return points, uvs, [normal]*count
    sides = p["tessellation"][0]
    ring = wire.cylinder_ring(sides)
    points, uvs, normals = [], [], []
    for lane, (corner, top, center, cap) in enumerate(keys[:count]):
        x, z = (0., 0.) if center else struct.unpack("<2f", struct.pack("<2I", *ring[corner]))
        y = float(top) if p["flags"] & 2 else top - .5
        points.append(_srt32((x, y, z), p["srt"]))
        if cap:
            sign = 1. if top else -1.
            uvs.append((_rounded(x+.5), _rounded(.5-sign*z), 0.))
            normals.append((0., sign, 0.))
        else:
            uvs.append((_rounded((face + int(lane < 2))/sides), 1.-top, 0.))
            normals.append((2*x, 0., 2*z))
    return points, uvs, normals


def evaluate_face(p, face, keys_and_count, steps, transform):
    points, uvs, normals = _basis(p, face, *keys_and_count)
    normals = [_normal_srt(n, p["srt"]) for n in normals]
    for step in steps:
        srt = step["srt"]
        if step["op"] == "position_srt":
            points = [_srt32(v, srt) for v in points]
            normals = [_normal_srt(n, srt) for n in normals]
        elif step["op"] == "uv_srt":
            uvs = [_srt32(v, srt) for v in uvs]
        else:
            cross = _cross32(_sub32(points[1], points[0]), _sub32(points[2], points[0]))
            axis = max(range(3), key=lambda k: abs(cross[k]))
            sign = 1 if cross[axis] > 0 else -1
            uvs = []
            for point in points:
                x, y, z = _srt32(point, srt)
                uvs.append(((sign*z, -y, 0.), (x, -sign*z, 0.), (-sign*x, -y, 0.))[axis])
    points = [_srt32(v, transform) for v in points]
    if any(abs(x) > 128 for p0 in points for x in p0) or any(abs(x) > 4096 for uv in uvs for x in uv):
        fail("assembly3", "executed position or UV out of bounds")
    for j in range(2, len(points)):
        _squared(_cross32(_sub32(points[j-1], points[0]), _sub32(points[j], points[0])))
    for i, normal in enumerate(normals):
        n = _normal_srt(normal, transform)
        length = _rounded(math.sqrt(_squared(n)))
        normals[i] = tuple(_rounded(value/length) for value in n)
    return points, uvs, normals


def checked_radius(group):
    if group.get("deformed"):
        from nwp_retained_geometry_recipe import evaluate_deformed_group
        return evaluate_deformed_group(tables_for_group(group), measure=True)[0]
    prototypes = {p["id"]: (p, tuple(topology(p))) for p in group["prototypes"]}
    radius = 0.
    for placement in group["placements"]:
        primitive, faces = prototypes[placement["prototype"]]
        for face, keys in enumerate(faces):
            points, _, _ = evaluate_face(primitive, face, keys, placement["steps"], group["transform"])
            radius = max(radius, *(math.hypot(*p) for p in points))
    return math.nextafter(radius, math.inf)
