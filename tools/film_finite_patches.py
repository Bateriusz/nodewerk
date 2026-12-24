"""Closed opt-in analytic triangle/convex-quad exterior prototypes.

The selected ordinary box is an enclosure only. Materials, caster identity,
affine motion, BVH rows and prepared resources stay ordinary NFS1 data.
"""
from dataclasses import dataclass, field
from fractions import Fraction as Q
import math

from film_convex_fields import canonical, word
from film_projected_surface import _scalar
import film_patch_runtime as fp

KEY = "finite_patches"
MARKER = "#define NW_FINITE_PATCHES_V1 1"
DOMAIN = 512
FACE_WORK = 512
OBJECT_WORK = 64
MAX_CONSTRUCTION_BYTES = 64*1024*1024


def fail(reason):
    raise ValueError(f"{KEY}: {reason}")


def record(raw, fields):
    if type(raw) is not dict or set(raw) != set(fields.split()):
        fail(f"expected exactly {fields}")
    return raw


def vector(raw, size, *, bounded=True):
    if type(raw) is not list or len(raw) != size:
        fail(f"expected {size} original numeric components")
    result = tuple(_scalar(x, KEY) for x in raw)
    if bounded and max(map(abs, result)) > DOMAIN:
        fail("local origin/basis exceeds the finite chart")
    return result


def selectors(settings):
    """Only a carrier exclusion; full closed declaration admission is later."""
    if KEY not in settings:
        return ()
    raw = record(settings[KEY], "version prototypes")
    if type(raw["prototypes"]) is not list:
        fail("prototypes must be an array")
    names = tuple(record(row, "geometry faces")["geometry"] for row in raw["prototypes"])
    if any(type(name) is not str or not name for name in names):
        fail("geometry selectors must be nonempty strings")
    return names


def cross(a, b):
    return tuple(a[j]*b[k]-a[k]*b[j] for j, k in ((1, 2), (2, 0), (0, 1)))


def dot(a, b):
    return sum(x*y for x, y in zip(a, b, strict=True))


@dataclass(frozen=True)
class Face:
    origin: tuple
    normal: tuple
    dual_u: tuple
    dual_v: tuple
    corners: int
    both: bool
    offsets: tuple
    edges: tuple
    points: tuple

    def words(self):
        return (*map(word, self.origin), self.corners, *map(word, self.normal), int(self.both),
                *map(word, self.dual_u), word(self.offsets[0]), *map(word, self.dual_v), word(self.offsets[1]),
                *map(word, self.edges))


@dataclass(frozen=True)
class Prototype:
    geometry: str
    faces: tuple
    low: tuple
    high: tuple

    @property
    def work(self):
        return OBJECT_WORK+FACE_WORK*len(self.faces)


@dataclass
class Profile:
    prototypes: dict
    construction_bytes: int
    construction_work: int
    parity: tuple = ()
    certificate: dict = field(default_factory=dict)

    @property
    def face_count(self):
        return sum(len(p.faces) for p in self.prototypes.values())


def face(raw, low, high):
    count = raw.get("corners") if type(raw) is dict else None
    if type(count) is not int or count not in (3, 4):
        fail("corners must be the original integer 3 or 4")
    record(raw, "origin u v corners sides"+(" corner2" if count == 4 else ""))
    if type(raw["sides"]) is not str or raw["sides"] not in ("front", "both"):
        fail("sides must be front or both")
    origin, u, v = (vector(raw[key], 3) for key in ("origin", "u", "v"))
    uq, vq = tuple(map(Q, u)), tuple(map(Q, v))
    uu, vv, uv = dot(uq, uq), dot(vq, vq), dot(uq, vq)
    gram = uu*vv-uv*uv
    if min(uu, vv) < Q(1, 2**20) or gram <= uu*vv/Q(2**16):
        fail("collapsed or ill-conditioned local basis/Gram determinant")
    dual_u = tuple(canonical((vv*x-uv*y)/gram) for x, y in zip(uq, vq, strict=True))
    dual_v = tuple(canonical((uu*y-uv*x)/gram) for x, y in zip(uq, vq, strict=True))
    n = cross(uq, vq)
    # A positive dyadic rescaling keeps the plane orientation exact and its
    # largest stored coefficient in [.25,.5], so its length is below1. It
    # needs no host square root and fits the ordinary inverse-norm domain.
    scale = math.frexp(float(max(map(abs, n))))[1]+1
    normal = tuple(canonical(x/Q(2)**scale) for x in n)
    if (not all(math.isfinite(x) and (x == 0 or abs(x) >= 2**-126)
                for x in (*normal, *dual_u, *dual_v)) or not any(normal)):
        fail("plane or dual coefficients do not survive finite binary32 storage")
    a, b = vector(raw["corner2"], 2, bounded=False) if count == 4 else (1., 1.)
    if count == 4:
        reserve = max(Q(1), Q(abs(a)), Q(abs(b)))/Q(2**18)
        if min(Q(a), Q(b), Q(a)+Q(b)-1) <= reserve:
            fail("convex quad requires positive corner/turn rounding reserve")
    coordinates = ((0., 0.), (1., 0.), (a, b), (0., 1.)) if count == 4 else ((0., 0.), (1., 0.), (0., 1.))
    points = tuple(tuple(fp.add(fp.add(o, fp.mul(x, du)), fp.mul(y, dv))
                         for o, du, dv in zip(origin, u, v, strict=True)) for x, y in coordinates)
    margin = max(1., *(abs(x) for p in points for x in p))*2**-20
    for p, expected in zip(points, coordinates, strict=True):
        if (not all(math.isfinite(x) and abs(x) <= DOMAIN and lo+margin < x < hi-margin
                    for x, lo, hi in zip(p, low, high, strict=True))):
            fail("complete canonical corner needs positive finite envelope reserve")
        delta = tuple(fp.sub(x, y) for x, y in zip(p, origin, strict=True))
        if abs(fp.dot(delta,normal)) > margin*sum(map(abs,normal)):
            fail("stored plane loses the complete canonical corner support")
        got = fp.dot(delta, dual_u), fp.dot(delta, dual_v)
        if max(abs(x-y) for x, y in zip(got, expected, strict=True)) > 2**-10*max(1., a, b):
            fail("stored Gram inverse loses the complete canonical support")
    for i, p in enumerate(points):
        e = tuple(Q(x)-Q(y) for x, y in zip(points[(i+1) % count], p, strict=True))
        f = tuple(Q(x)-Q(y) for x, y in zip(points[(i+2) % count], points[(i+1) % count], strict=True))
        if dot(cross(e, f), tuple(map(Q, normal))) <= 0:
            fail("rounded canonical corners collapse or reverse an edge turn")
    edges = (-b, fp.sub(a, 1.), fp.sub(b, 1.), -a) if count == 4 else (-1., -1., 0., 0.)
    offsets = (b, a) if count == 4 else (1., 0.)
    return Face(origin, normal, dual_u, dual_v, count, raw["sides"] == "both", offsets, edges, points)


def admit(settings, scene, dispatch, feedback, emitter, recipes, bounds, graph_settings, budget):
    if KEY not in settings:
        return None
    if (dispatch.profile != "production-v1" or feedback is not None or emitter is not None
            or settings["rendering"]["reflection_bounces"]
            or settings["rendering"]["samples"] != 1
            or any(k in settings for k in ("analytic_surfaces", "projected_surface", "media"))):
        fail("requires stateless single-sample Common without reflections")
    if "screen_layers" in settings:
        # The overlay is a final RGB pass after ordinary closest-hit shading.
        # Admit ONLY this new two-feature combination: never silently opt in
        # a further material, transport, post-effect or geometry declaration.
        allowed = {KEY, "rendering", "geometry_budget", "screen_layers"}
        if settings.keys() - allowed or settings["rendering"]["shadows"]:
            fail("ordered screen layers require shadow-free ordinary finite geometry only")
    effects = settings.get("effects", {})
    if effects and (type(effects) is not dict or set(effects)-{"bloom", "tonemap"}):
        fail("only ordinary bloom and Reinhard effects can coexist")
    # The CPU shadow dispatch selects finite two-sided occlusion through the
    # admitted policy. Keep the legacy finite-only route unchanged; new
    # material/effects combinations must select that explicit shared contract.
    if (("solid_surface" in settings or effects) and settings["rendering"]["shadows"]
            and scene.film_point_shadow_casters is None):
        fail("shadows with solid_surface or effects require explicit point_shadow_casters")
    compile_options(graph_settings.get("optimization", "O2"), "cs_"+graph_settings.get("shader_model", "6_0"))
    raw = record(settings[KEY], "version prototypes")
    if type(raw["version"]) is not int or raw["version"] != 1:
        fail("version must be the original integer 1")
    rows = raw["prototypes"]
    if type(rows) is not list or not rows:
        fail("prototypes must be a nonempty array")
    used = {o.geometry for o in scene.objects.values()}
    conflicting = set(scene.film_convex_fields)
    conflicting.update(scene.objects[k].geometry for k in scene.film_finite_receivers)
    if scene.film_unlit_uv:
        conflicting.update(o.geometry for o in scene.objects.values() if o.material in scene.film_unlit_uv.materials)
    if scene.film_quad_fracture:
        conflicting.update(scene.objects[k].geometry for k in scene.film_quad_fracture.boxes)
    surfaces = scene.film_solid_surfaces or {}
    postlight = {o.geometry for o in scene.objects.values()
                 if o.material in surfaces and surfaces[o.material].postlight is not None}
    names, total = set(), 0
    for row in rows:
        record(row, "geometry faces")
        name, faces = row["geometry"], row["faces"]
        if type(name) is not str or name in names or name not in used or name not in recipes:
            fail("each unique geometry selector must name a used ordinary field")
        if name in conflicting or recipes[name]["operator"] != "nw.geom.box":
            fail("selected geometry must be a disjoint ordinary box enclosure")
        if name in postlight:
            fail("selected finite objects cannot use postlight; retain it on disjoint ordinary peers")
        if type(faces) is not list or not faces:
            fail("prototype requires a nonempty face array")
        total += len(faces)
        names.add(name)
    metadata = 16*len(used)+128*len(scene.objects)+4*((len(scene.objects)+31)//32)
    memory = 4096*total+1024*len(rows)+metadata
    work = 4096*total+1024*len(rows)+len(scene.objects)
    prior_memory = sum(f.construction_bytes for f in scene.film_convex_fields.values())
    prior_work = sum(f.rational_work for f in scene.film_convex_fields.values())
    if (memory+prior_memory > min(budget.max_memory_bytes, MAX_CONSTRUCTION_BYTES)
            or work+prior_work > budget.max_evaluation_steps or total > 0xffffffff//20):
        fail("prospective patch construction exceeds the existing geometry memory/evaluation budget")
    result = {}
    epsilon = settings["rendering"]["epsilon"]
    for row in sorted(rows, key=lambda x: x["geometry"]):
        name = row["geometry"]
        envelope = bounds[name].expanded(4*epsilon)
        low, high = tuple(map(fp.f32, envelope.minimum)), tuple(map(fp.f32, envelope.maximum))
        # Both the independent CPU broad sphere and the packed padded field
        # enclose the surface. The box is never a selected visible solid.
        own_low, own_high = tuple(map(fp.f32,bounds[name].minimum)), tuple(map(fp.f32,bounds[name].maximum))
        result[name] = Prototype(name, tuple(face(f, own_low, own_high) for f in row["faces"]), low, high)
    return Profile(result, memory, work)


def compile_options(optimization, target):
    if optimization not in ("O2", "O3") or target != "cs_6_0":
        fail("requires Common cs_6_0 with O2/O3")


def require_shader(shader, optimization):
    if MARKER not in shader.hlsl:
        return
    compile_options(optimization, shader.target)
    if shader.entry_point != "CSMain" or shader.hlsl.count(MARKER) != 1:
        fail("selected consumer must own exactly one Common primary marker")


def certify_packed(profile, objects, object_at):
    from film_patch_orientation import after_affine_certificate
    profile.parity = after_affine_certificate(len(objects), object_at)
    profile.certificate = dict(packed_objects=len(objects), reflected_objects=sum(p < 0 for p in profile.parity),
        orientation_key_visits=0,
        orientation="exact signed-FTZ cached determinant; all-interval affine error homotopy; positive animated-scale keys",
        construction_bytes=profile.construction_bytes, construction_work=profile.construction_work)


def specialize(source, scene, entry, shaders):
    profile = scene.film_finite_patches
    if profile is None or entry in ("FilmPrepare", "FilmRefit"):
        return source
    if entry != "CSMain" or len(profile.parity) != len(scene.objects):
        fail("primary source requires the exact packed orientation certificate")
    from nw13_film import _field_ids, _specialize_once as change
    from film_resources import require
    from nwp_package import MAX_BLOB_BYTES
    fields = _field_ids(scene)
    records, ranges, selectors = [], [], [0]*len(fields)
    for index, (name, p) in enumerate(profile.prototypes.items(), 1):
        selectors[fields[name]] = index
        ranges.extend((len(records)//20, len(p.faces), 0, 0))
        for f in p.faces:
            records.extend(f.words())
    parity = [0]*((len(profile.parity)+31)//32)
    for i, sign in enumerate(profile.parity):
        if sign < 0:
            parity[i//32] |= 1 << (i % 32)
    def array(name, words):
        return f"static const uint {name}[{len(words)}]={{"+",".join(f"0x{x:08x}u" for x in words)+"};\n"
    constants = MARKER+"\n"+array("finitePatchWords", records)+array("finitePatchRanges", ranges)
    constants += array("finitePatchFields", selectors)+array("finitePatchParity", parity)
    helper = (shaders/"film_finite_patch.hlsl").read_text(encoding="utf-8")
    source = change(source, "struct Hit { float distance;", "struct Hit { uint finitePatch; float distance;")
    # Existing surface consumers retain their own tags. Clear the patch tag
    # when any nearer ordinary, receiver or fracture wins.
    source = change(source, "    hit.localHit=p;", "    hit.localHit=p;\n    hit.finitePatch=0u;")
    if scene.film_finite_receivers:
        helper = helper.replace("hit.finitePatch=1u;", "hit.finitePatch=1u;hit.finiteReceiver=0u;")
        source = change(source, "hit.finiteReceiver=1u;", "hit.finiteReceiver=1u;hit.finitePatch=0u;")
    if scene.film_quad_fracture:
        source = change(source, "hit.distance=best;hit.objectId=i;hit.position=world;",
                        "hit.distance=best;hit.objectId=i;hit.position=world;hit.finitePatch=0u;")
    source = change(source, "bool trace(FILM_OBJECT_PARAM float3 origin,float3 ray,",
                    constants+helper+"\nbool trace(FILM_OBJECT_PARAM float3 origin,float3 ray,")
    for index in ("i", "leaf"):
        source = change(source, f"traceObject(FILM_OBJECT({index}),{index},origin,ray,begin,rayEnd,hit)",
                        f"traceFinitePatchObject(FILM_OBJECT({index}),{index},origin,ray,begin,rayEnd,occlusion,hit)")
    source = change(source, "if (hit.objectId==0xffffffffu) return false;",
                    "if (hit.objectId==0xffffffffu) return false;\n    if(hit.finitePatch!=0u)return true;")
    require("finite patch full generated shader source bytes", len(source.encode("utf-8")), MAX_BLOB_BYTES,
            "share source prototypes or partition the film")
    return source
