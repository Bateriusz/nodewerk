"""Closed authored input for the non-shipping filtered-sphere F2 witness.

No compiler/export/Studio route invokes this module. The portable tests own
the only positive consumer; ordinary film admission rejects this version.
"""
from dataclasses import dataclass
from fractions import Fraction
import json
import math
import struct

import film_projected_surface as authored
import film_quad_fracture as quad
import film_quad_radial_math as numeric
import film_quad_runtime as runtime
import nw03_compiler as compiler
import nw13_film as film
from nw06_retained_geometry_wire import Random


_VERSION = 4


@dataclass(frozen=True)
class _SphereControls:
    group: str
    material: str
    center: tuple[float, float, float]
    width: tuple[float, float, float]
    bind_y: float


def _fixed(value, expected):
    if isinstance(expected, tuple):
        return (type(value) is list and len(value) == len(expected)
                and all(_fixed(v, e) for v, e in zip(value, expected, strict=True)))
    return type(value) in (float, int) and quad.scalar(value) == expected


def _vector(value, maximum, minimum):
    if type(value) is not list:
        quad.fail("filtered sphere expects a JSON vector")
    return quad.vector(value, maximum=maximum, minimum=minimum)


def _one(value):
    if type(value) is not list or len(value) != 1:
        quad.fail("filtered sphere expects exactly one group or placement")
    return value[0]


def _parse_neutral_graph(graph_text, *, _inputs=False):
    """Read the real reachable film token without invoking an export route."""
    document, issues = compiler.parse_graph_text(graph_text, source_name="filtered-sphere-f2.nwgraph")
    if document is None or issues:
        quad.fail("filtered sphere requires a valid editable graph")
    roots = compiler._reachable_shader_roots(document)
    if len(roots) != 1 or roots[0].operator_id != film.OPERATOR:
        quad.fail("filtered sphere requires one reachable film shader")
    if film.history.read_feedback(document) is not None:
        quad.fail("filtered sphere does not admit film history")
    root = roots[0]
    raw = root.params["production"][0]
    options = authored.strict_production(raw, extra_keys=(quad.KEY,))
    options = authored.authored_production(raw, options, key=quad.KEY)
    if set(options) - {quad.KEY, "rendering", "geometry_budget"} or quad.KEY not in options:
        quad.fail("filtered sphere requires the isolated stock film route")
    rendering = options["rendering"]
    samples = rendering.get("samples")
    bounces = rendering.get("reflection_bounces")
    if (rendering.get("work_profile") != "production-v1" or rendering.get("shadows") is not False
            or type(samples) is not int or samples != 1
            or type(bounces) is not int or bounces != 0):
        quad.fail("filtered sphere requires one stateless Common primary")
    sphere = quad.record(options[quad.KEY], ("version", "groups"))
    if type(sphere["version"]) is not int or sphere["version"] != _VERSION:
        quad.fail("unsupported filtered sphere version")
    group = quad.record(_one(sphere["groups"]), ("id", "motion", "release", "placements"))
    name = group["id"]
    if type(name) is not str or not name or ":" in name:
        quad.fail("invalid filtered sphere group id")
    motion = quad.record(group["motion"], ("seed", "clock", "clock_stages", "center",
                                          "extrusion", "shrink", "random_speed", "gravity", "rates"))
    fixed = {"seed": 1, "clock": (0, 1, 4), "clock_stages": ((1, 0),), "center": (0, 0, 0),
             "extrusion": .0625, "shrink": 0, "random_speed": 0, "gravity": 0, "rates": (0, 0, .25)}
    if (type(motion["seed"]) is not int or any(not _fixed(motion[k], v) for k, v in fixed.items())
            or type(motion["clock"][2]) is not int):
        quad.fail("filtered sphere motion is outside the neutral profile")
    release = quad.record(group["release"], ("kind", "distance", "power"))
    if (release["kind"] != "radial" or not _fixed(release["distance"], .125)
            or not _fixed(release["power"], 1)):
        quad.fail("filtered sphere release is outside the neutral profile")
    row = quad.record(_one(group["placements"]), ("kind", "tessellation", "material",
                      "center", "width", "pre_scale", "bind_translation", "uv", "outer"))
    identity = ((1, 1, 1, 0, 0, 0, 0, 0, 0),)
    ts = row["tessellation"]
    if (row["kind"] != "filtered_sphere" or ts != [5, 3] or any(type(v) is not int for v in ts)
            or not _fixed(row["pre_scale"], 2) or not _fixed(row["uv"], identity)
            or not _fixed(row["outer"], identity)):
        quad.fail("filtered sphere placement is outside the neutral profile")
    if not (_fixed(row["bind_translation"], (0, 0, 0))
            or _fixed(row["bind_translation"], (0, .5, 0))):
        quad.fail("invalid filtered sphere bind translation")

    scene_token = root.params["scene"][0]
    quad.check_source_json(scene_token)
    scene = json.loads(scene_token)
    if type(scene.get("duration_ticks")) is not int or scene["duration_ticks"] != 4:
        quad.fail("filtered sphere requires a four-tick neutral scene")
    material = row["material"]
    owners = [entry["id"] for entry in scene["materials"]]
    if type(material) is not str or owners.count(material) != 1:
        quad.fail("filtered sphere requires one existing stock material owner")
    if any(entry["id"].partition(":")[0] == name for entry in scene["objects"]):
        quad.fail("filtered sphere group collides with authored stock objects")
    controls = _SphereControls(name, material, _vector(row["center"], 1, -1),
                               _vector(row["width"], 2, 0), float(row["bind_translation"][1] or 0))
    return (controls, document, root, scene, options) if _inputs else controls



# Only the separately reviewed neutral witness reaches these tables. They are
# RNE words of the exact 5x3 turn model, not calls to the host's libm.
def _word(bits):
    return struct.unpack("<f", struct.pack("<I", bits))[0]


_S1, _S3, _S36, _S72, _C36, _C72 = map(
    _word, (0x3ec3ef15, 0x3f6c835e, 0x3f167918, 0x3f737871, 0x3f4f1bbd, 0x3e9e377a))
_LATITUDE = ((_S1, -_S3), (_S3, -_S1), (_S3, _S1), (_S1, _S3))
_LONGITUDE = ((0., 1.), (-_S72, _C72), (-_S36, -_C36), (_S36, -_C36), (_S72, _C72))
_MOTION = (0., 1., .0625, 0., 0., 0., 0., 1., 0., .125, 1., 0., 0., .25, 0., 0., 0., 0., 0.)
_SEED = Random(1).seed
_RESERVE = (29, 26, 25, 540, 260)
_ZERO = (0., 0., 0.)


@dataclass(frozen=True)
class _Corner:
    raw_id: int
    position_alias: int
    position: tuple
    uv: tuple
    fan: tuple


@dataclass(frozen=True)
class _Rank:
    owner: str
    source_header: int
    ordinal: int
    corners: tuple
    pivot: tuple
    release: float


@dataclass(frozen=True)
class FilteredSphereNeutralF2:
    """Immutable nonserializable result of the isolated CPU witness."""
    controls: _SphereControls
    corner_rows: tuple
    rank_rows: tuple
    shifted_normals: tuple
    prepared: tuple


def _scalar32(value):
    rounded = struct.unpack("<f", struct.pack("<f", value))[0]
    if not math.isfinite(rounded) or value and abs(rounded) < 2**-126:
        quad.fail("nonrepresentable filtered sphere arithmetic")
    return rounded or 0.


def _add(a, b):
    return _scalar32(a+b)


def _sub(a, b):
    return _scalar32(a-b)


def _mul(a, b):
    return _scalar32(a*b)


def _plus(a, b):
    return tuple(map(_add, a, b))


def _minus(a, b):
    return tuple(map(_sub, a, b))


def _scale(a, k):
    return tuple(_mul(v, k) for v in a)


def _dot(a, b):
    x, y, z = map(_mul, a, b)
    return _add(_add(x, y), z)


def _unit(values):
    q = _dot(values, values)
    if q < 2**-32:
        quad.fail("degenerate filtered sphere normal")
    q = Fraction(q)
    result = []
    for value in values:
        if not value:
            result.append(0.)
            continue
        target = Fraction(value)**2
        # The normalized component lies below 2. Compare the exact dyadic
        # square of each candidate and use the exact square of the midpoint
        # for the final ties-to-even decision. No sqrt controls the result.
        lo, hi = 0, 0x40000000
        while hi-lo > 1:
            mid = (lo+hi)//2
            if q*Fraction(_word(mid))**2 <= target:
                lo = mid
            else:
                hi = mid
        midpoint = (Fraction(_word(lo))+Fraction(_word(hi)))/2
        relation = target-q*midpoint**2
        rounded = _word(hi if relation > 0 or relation == 0 and lo & 1 else lo)
        if rounded < 2**-126:
            quad.fail("nonrepresentable filtered sphere unit component")
        result.append(-rounded if value < 0 else rounded)
    return tuple(result)


def _cross(a, b):
    return tuple(_sub(_mul(a[j], b[k]), _mul(a[k], b[j])) for j, k in ((1, 2), (2, 0), (0, 1)))


def _face(points, indices):
    a, b, c = (points[i] for i in indices[:3])
    return _unit(_cross(_minus(b, a), _minus(c, a)))


def _positive_determinant(matrix):
    if any(not math.isfinite(x) or abs(x) > 2.0625 for row in matrix for x in row):
        quad.fail("uncertified filtered sphere pose coefficients")
    # Check the ordered binary32 reduction and independently the exact
    # determinant of those *already rounded*, signed matrix entries. Neither
    # can be inferred from the interval bound on coefficient magnitudes.
    a, b, c = matrix
    rows = tuple(tuple(map(Fraction, row)) for row in matrix)
    x, y, z = rows
    exact = sum(x[i]*(y[j]*z[k]-y[k]*z[j]) for i, j, k in ((0, 1, 2), (1, 2, 0), (2, 0, 1)))
    if exact <= 0 or _dot(a, _cross(b, c)) <= 0:
        quad.fail("nonpositive filtered sphere pose determinant")


def _topology(controls):
    points, uv, faces = [], [], []
    for y, (sy, cy) in enumerate(_LATITUDE):
        for x in range(6):
            sx, cx = _LONGITUDE[x%5]
            points.append((_mul(-.5, _mul(sy, sx)), _mul(.5, cy), _mul(-.5, _mul(sy, cx))))
            uv.append((_scalar32(x/5), _sub(1., _scalar32(y/3))))
            i = 6*y+x
            if y < 3 and x < 5:
                faces.append((i, i+6, i+7, i+1))
    for k in (0, 1):
        base = 18*k
        points.append((0., points[base][1], 0.))
        uv.append((1., 1.-k))
        faces.extend((24+k, base+x+k, base+x+1-k) for x in range(5))
    faces.extend((i, i+5) for i in range(0, 24, 6))

    plane = _scale(controls.width, .5)
    inside = tuple(all(abs(_sub(v, c)) <= w for v, c, w in zip(row, controls.center, plane, strict=True))
                   for row in points)
    scaled = tuple(_scale(p, 2.) for p in points)
    sums, live = [_ZERO]*len(points), []
    for header, corners in enumerate(faces):
        if len(corners) == 2:
            a, b = corners
            sums[a] = sums[b] = _plus(sums[a], sums[b])
            continue
        normal = _face(scaled, corners)
        for i in corners:
            sums[i] = _plus(sums[i], normal)
        if not all(inside[i] for i in corners):
            live.append((header, corners))

    rows = tuple(_Corner(i, i-5 if i < 24 and i%6 == 5 else i, p, uv[i], _unit(sums[i]))
                 for i, p in enumerate(points))
    ranks = []
    for ordinal, (header, corners) in enumerate(live):
        center = _ZERO
        for i in corners:
            center = _plus(center, scaled[i])
        center = _scale(center, _scalar32(1/len(corners)))
        q = _dot(center, center)
        if q <= 0.:
            quad.fail("uncertified filtered sphere release")
        ranks.append(_Rank(controls.group, header, ordinal, corners, center, _mul(-.125, q)))
    # Preparation only accepts rank objects issued by this topology. The
    # caller has no row/table parameter: same-label independent topologies
    # cannot exchange either rank handles or the compact rows they own.
    issued = tuple(ranks)
    corner_seals = tuple(_corner_fields(row) for row in rows)
    rank_seals = tuple(_rank_fields(rank) for rank in issued)

    def prepare_rank(rank, tick):
        if (type(rank) is not _Rank or type(rank.ordinal) is not int
                or not 0 <= rank.ordinal < len(issued) or rank is not issued[rank.ordinal]
                or _rank_fields(rank) != rank_seals[rank.ordinal]):
            quad.fail("foreign or changed filtered sphere rank")
        if any(_corner_fields(rows[i]) != corner_seals[i] for i in rank.corners):
            quad.fail("foreign or changed filtered sphere corner row")
        return _prepared(controls, rows, rank, scaled, tick)

    return rows, issued, prepare_rank


def _corner_fields(row):
    return row.raw_id, row.position_alias, row.position, row.uv, row.fan


def _rank_fields(rank):
    return rank.owner, rank.source_header, rank.ordinal, rank.corners, rank.pivot, rank.release


def _normals(points, n, sides):
    caps = ((0, 1, 2), (0, 2, 3), (6, 5, 4), (7, 6, 4)) if n == 4 else ((0, 1, 2), (5, 4, 3))
    sums = [_ZERO]*(2*n)
    for indices in caps:
        normal = _face(points, indices)
        for v in indices:
            sums[v] = _plus(sums[v], normal)
    result = [_unit(v) for v in sums]
    for face in sides:
        normal = _face(points, face)
        other = _face(points, (face[0], face[2], face[3]))
        if _dot(normal, other) <= 0.:
            quad.fail("invalid filtered sphere hard side winding")
        result.extend((normal,)*4)
    return tuple(result)


def _prepared(controls, rows, rank, scaled, tick):
    n = len(rank.corners)
    if (rank.owner != controls.group or n not in (3, 4) or len(set(rank.corners)) != n
            or any(type(i) is not int or not 0 <= i < len(rows) for i in rank.corners)):
        quad.fail("invalid filtered sphere rank owner or corners")
    front = tuple(scaled[i] for i in rank.corners)
    fan = tuple(rows[i].fan for i in rank.corners)
    back = tuple(_plus(_plus(_minus(p, rank.pivot), rank.pivot), _scale(v, -.0625))
                 for p, v in zip(front, fan, strict=True))
    points = tuple(_plus(p, (0., controls.bind_y, 0.)) for p in front+back)
    _prove_bounds(front, back, points, rank.pivot)
    sides = tuple((n+i, n+(i+1)%n, (i+1)%n, i) for i in range(n))
    normals = _normals(points, n, sides)
    phase = _scalar32(min(tick, 4)/4)
    elapsed, axes, bone = runtime.radial_pose(rank.pivot, _MOTION, phase, rank.release, _SEED, rank.ordinal)
    _positive_determinant(bone[0])
    _positive_determinant(axes)
    posed = tuple(tuple(_scalar32(x) for x in numeric.transform(bone, p)) for p in points)
    ids = (*range(2*n), *(i for row in sides for i in row))
    vertices = tuple(runtime.Vertex(posed[i], tuple(_scalar32(x) for x in numeric.vector(axes, normal)),
                                    rows[rank.corners[i%n]].uv)
                     for i, normal in zip(ids, normals, strict=True))
    return normals, runtime.PreparedRank(False, vertices, elapsed)


def _prove_bounds(front, back, shifted, pivot):
    if (any(abs(v) > 1. for p in (*front, pivot) for v in p)
            or any(abs(v) > 17/16 for p in back for v in p)
            or any(abs(v) > 25/16 for p in shifted for v in p)):
        quad.fail("uncertified filtered sphere bind domain")
    # After the certified Euler coefficient bound, charge the two separate
    # matrix terms and bias of transform(bone, shifted). The GPU-style
    # outward intervals here are conservative for the CPU, not GPU evidence.
    a = numeric.GPU(0., 2.0625)
    p = sum((numeric.GPU(abs(v)) for v in pivot), numeric.GPU(0.))
    spread = max(sum((numeric.GPU(abs(v)) for v in v3), numeric.GPU(0.)).hi for v3 in shifted)
    bound = a*numeric.GPU(0., spread) + a*p + numeric.GPU(max(map(abs, pivot))) + numeric.GPU(2**-6)
    if bound.hi > 16. or quad.accepted_hit_slab_reserve() <= 0.:
        quad.fail("uncertified filtered sphere swept bound")


def _precharge(scene, prepared, settings):
    from film_resources import policy
    import nwp_package
    # One neutral input/prepare plus a complete both-mode triangle witness.
    headers, points, ranks, vertices, tris = _RESERVE
    trace = 2*tris*tris
    visits = 1+22*ranks+points+trace
    scratch = 10240*ranks
    typed = 80*headers+64*points+96*ranks+32*vertices+16*tris+16
    limit = min(policy(settings["rendering"])["max_scene_bytes"], nwp_package.MAX_BLOB_BYTES)
    if (1024*(1+ranks)+trace+prepared.stats["evaluation_steps"] > prepared.budget.max_evaluation_steps
            or visits > limit//20 or scratch+typed+prepared.stats["memory_bytes"] > min(limit, prepared.budget.max_memory_bytes)
            or prepared.stats["generated_primitives"]+tris > prepared.budget.max_generated_primitives):
        quad.fail("filtered sphere exceeds the isolated current scene budget")
    if (any(a > -16. for a in scene["bounds"]["minimum"])
            or any(b < 16. for b in scene["bounds"]["maximum"])):
        quad.fail("filtered sphere exceeds its declared scene or ray domain")


def prepare_neutral_graph(graph_text, tick):
    """Test-only source-to-prepared route. It cannot emit a package or shader."""
    if type(tick) is not int or tick < 0:
        quad.fail("filtered sphere requires nonnegative integer ticks")
    controls, document, root, source_scene, settings = _parse_neutral_graph(graph_text, _inputs=True)
    reach = settings["rendering"].get("max_distance")
    if (type(reach) not in (int, float) or not 0 < reach <= quad.MAX_REACH
            or not math.isfinite(reach) or not _scalar32(reach) > 0.):
        quad.fail("filtered sphere requires finite positive numeric ray reach")
    tree, recipes = film.graph_geometry(document, root)
    from geometry_dag import prepare
    stock = prepare(tree, recipes.values(), settings.get("geometry_budget", {}))
    bounds = {key: film.geometry.bounds_node(value) for key, value in recipes.items()
              if value["operator"] != film.LIBRARY}
    film.scenes.compile_scene(source_scene, geometry_bounds={
        key: (value.minimum, value.maximum) for key, value in bounds.items()})
    _precharge(source_scene, stock, settings)
    numeric.certify_angles()
    corners, ranks, prepare = _topology(controls)
    out = tuple(prepare(rank, tick) for rank in ranks)
    return FilteredSphereNeutralF2(controls, corners, ranks, tuple(x[0] for x in out), tuple(x[1] for x in out))
