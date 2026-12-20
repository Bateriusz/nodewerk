"""Ordered procedural quad fracture for the stateless Common film path."""
from collections import defaultdict
from dataclasses import dataclass
import math

from film_convex_runtime import f32
from film_quad_wire import (
    COEFFICIENT_LIMIT, DOMAIN, FIXED_TABLE, GROUP, HEADER, HIT_PAD, KEY, LEAF_PAD, MAGIC, MAX_REACH,
    NONE, PLACEMENT, PREPARED_RANK_BYTES, PREPARED_TAIL_BYTES, PREPARED_VERSION, RANK, SCENE_VERSION,
    BIND, RADIAL_MAGIC, RADIAL_VERSION, RELEASE, SOURCE_MAGIC, SOURCE_VERSION, TABLE_BYTES, TOPOLOGY_WORK_LIMIT, VERSION,
    VERTICES, VERTEX_BYTES, WIRE_SWEEP_PAD,
    _expected_count, _lattice_word, _source_release_advance, _swept_box, _topology, _valid_placement_controls,
    affine_interval, fail, span, valid_tail,
)
from nw06_raster import rotation
from nw06_retained_geometry_wire import Random
from film_quad_source import BitmapGradient, Towards, source_affine, source_grid_positions, transform_point

RADIAL_MARKER = "// NQF3 radial grid."
MARKER = "// Ordered quad-fracture NQF1 / prepared layout 1."

# Integrated DXIL charges include scalar/control/address instructions and
# four read words per buffer load. The widest audited candidate/slab paths
# occupy 2838/172 units across the cache variants at O2/O3. Keep explicit
# headroom for caller joins and UV interpolation in the authored policy.
CANDIDATE_WORK = 4096
SLAB_WORK = 256
SELECTOR_WORK = 64
IDENTITY = (1, 1, 1, 0, 0, 0, 0, 0, 0)


def record(row, required, optional=()):
    if type(row) is not dict or not set(required) <= row.keys() <= set(required) | set(optional):
        fail("invalid recipe members")
    return row


def uint(value, maximum=NONE, minimum=0):
    if type(value) is not int or not minimum <= value <= maximum:
        fail(f"expected integer in [{minimum}, {maximum}]")
    return value


def scalar(value, maximum=512, minimum=-512):
    if type(value) not in (int, float) or not minimum <= value <= maximum:
        fail(f"expected finite scalar in [{minimum}, {maximum}]")
    rounded = f32(value)
    if value and not rounded:
        fail("nonzero scalar flushes to zero")
    return rounded or 0.0


def vector(values, size=3, maximum=512, minimum=-512):
    if not isinstance(values, (tuple, list)) or len(values) != size:
        fail(f"expected {size} components")
    return tuple(scalar(v, maximum, minimum) for v in values)


def affine(controls=IDENTITY):
    s = vector(controls, 9)
    r = rotation(s[3:6])
    return tuple(tuple(f32(r[j][i]*s[j]) for j in range(3))+(s[6+i],) for i in range(3))


def compose(a, b):
    return tuple(tuple(f32(sum(row[k]*b[k][axis] for k in range(3))+(row[3] if axis==3 else 0))
                       for axis in range(4)) for row in a)


def transform_sequence(raw, matrix=affine):
    if not isinstance(raw, list) or len(raw)>8:
        fail("expected at most eight ordered SRT controls per stage")
    result = affine()
    for control in raw:
        result = compose(matrix(control), result)
    return result


def _vectors(matrix):
    return tuple(x for row in matrix for x in row)


def _motion(row):
    record(row, ("seed", "clock", "center", "delay", "rates", "extrusion", "shrink"),
           ("random_speed", "normal_speed", "gravity"))
    clock = row["clock"]
    if not isinstance(clock,list) or len(clock)!=3:
        fail("clock requires offset, span and action tick denominator")
    start, span = vector(clock[:2], 2, 8, 0)
    ticks = uint(clock[2], 0xfffffffe, 1)
    center = vector(row["center"])
    constant, distance, power, random = vector(row["delay"],4,64,0)
    if not 0 <= power <= 2:
        fail("delay power exceeds the finite motion domain")
    controls = (start, span, scalar(row["extrusion"],4,0), scalar(row["shrink"],1,0),
                *center, distance, power, random, constant,
                *vector(row["rates"],3,8,-8), *vector(row.get("random_speed",[0]*3),3,16,0),
                scalar(row.get("normal_speed",0),16,-16), scalar(row.get("gravity",0),32,-32))
    return Random(uint(row["seed"])).seed, ticks, controls


def _source_clock(stages):
    if type(stages) is not list or not 1<=len(stages)<=2:
        fail("source clock requires one or two ordered scale/bias stages")
    controls = []
    for row in stages:
        scale,bias = vector(row,2,4,0)
        if scale<2**-4:
            fail("source clock stage must have positive bounded scale")
        controls.extend((scale,bias))
    if len(controls)==2:
        controls.extend((1.,0.))
    return tuple(controls)


def _read_release(raw, center):
    if type(raw) is not dict:
        fail("source release requires a closed bitmap_gradient or towards recipe")
    if raw.get("kind") == "bitmap_gradient":
        record(raw, ("kind", "extent", "colors", "distance"))
        extent = uint(raw["extent"], 1024, 128)
        if extent & (extent - 1):
            fail("gradient extent must be a power of two")
        colors = raw["colors"]
        if type(colors) is not list or len(colors) != 2:
            fail("gradient requires two ordered byte endpoints")
        return BitmapGradient(extent, *(uint(value, 255) for value in colors), scalar(raw["distance"], 8, 0))
    if raw.get("kind") == "towards":
        record(raw, ("kind", "target", "distance", "radius"))
        target = vector(raw["target"])
        if math.dist(center, target) < 2**-12:
            fail("towards endpoints must be distinct in the finite source chart")
        return Towards(center, target, scalar(raw["distance"], 64, 0), scalar(raw["radius"], 64, 2**-12))
    fail("unsupported source release recipe")


def _release_rows(release, topology, points, placement):
    before = [source_affine(vector(row, 9)) for row in placement.get("before", [])]
    matrices = placement.get("uv", []) if release.topology == 1 else placement.get("after", [])
    steps = [source_affine(vector(row, 9)) for row in matrices]
    if release.topology == 1 and (not steps or placement.get("uv_position", 0) != 1):
        fail("bitmap release requires source position projection into ordered UV stages")
    transformed = {}
    for lattice, point in points.items():
        for matrix in before:
            point = transform_point(point, matrix)
        for index, matrix in enumerate(steps):
            if index and release.topology == 1:
                point = (*point[:2], 0.)
            point = transform_point(point, matrix)
        transformed[lattice] = point
    return tuple(release.release(tuple(transformed[p] for p in corners)) for _, corners in topology)



def _placement_controls(row, repetition, source_order=False):
    matrix = (lambda controls: source_affine(vector(controls, 9))) if source_order else affine
    before = transform_sequence(row.get("before",[]), matrix)
    after = transform_sequence(row.get("after",[]), matrix)
    repeat = vector(row.get("repeat_step",[0,0,0]))
    after = compose(after, affine((*IDENTITY[:6],*(f32(v*repetition) for v in repeat))))
    n = record(row.get("noise",{}), (), ("center","half_size","frequency","amplitude"))
    center = vector(n.get("center",[0]*3))
    half = vector(n.get("half_size",[0]*3),3,512,0)
    frequency = vector(n.get("frequency",[0]*3),3,64,-64)
    amplitude = vector(n.get("amplitude",[0]*3),3,4,-4)
    uv_controls = row.get("uv",[])
    if not isinstance(uv_controls,list) or len(uv_controls)>8:
        fail("expected at most eight ordered UV controls")
    uv_steps = []
    for step in uv_controls:
        if isinstance(step,dict):
            record(step,("mask","srt"))
            uv_steps.append((uint(step["mask"],63),step["srt"]))
        else:
            uv_steps.append((0,step))
    uv = tuple(transform_sequence([srt for mask,srt in uv_steps if not mask or mask&(1<<side)], matrix)
               for side in range(6))
    reflect = uint(row.get("reflect_x",0),1)
    outer = vector(row.get("outer",IDENTITY),9)
    scale = outer[0]
    if not 2**-20<=scale<=512 or outer[:3] != (scale,)*3:
        fail("outer pose requires a positive uniform scale")
    normal = affine((1,1,1,*outer[3:6],0,0,0))
    if reflect:
        normal = (tuple(-v for v in normal[0]),*normal[1:])
    matrix = tuple(tuple(f32(v*scale) for v in axis[:3])+(outer[6+i],) for i,axis in enumerate(normal))
    return before, after, center, half, frequency, amplitude, uv, matrix, scale, reflect


@dataclass(frozen=True)
class Recipe:
    first_object: int
    duration: int
    groups: tuple
    placements: tuple
    ranks: tuple
    boxes: dict
    work: int
    visits: int
    scratch: int
    releases: tuple = ()
    binds: tuple = ()

    @property
    def version(self):
        if self.binds:
            return RADIAL_VERSION
        return SOURCE_VERSION if self.releases else VERSION

    @property
    def size(self):
        if self.version == RADIAL_VERSION:
            import film_quad_radial as radial
            return radial.size(len(self.groups), len(self.ranks), len(self.binds))
        return (HEADER.size+GROUP.size*len(self.groups)+PLACEMENT.size*len(self.placements)
                +RANK.size*len(self.ranks)+RELEASE.size*len(self.releases)+TABLE_BYTES)

    def frame_counts(self):
        if self.version == RADIAL_VERSION:
            n = len(self.ranks)
            return dict(quad_fracture_input_points=4*n, quad_fracture_alias_reads=4*n,
                        quad_fracture_gradient_corners=0, quad_fracture_rng_draws=7*n,
                        quad_fracture_rng_jump_bits=sum((14*r[1]).bit_length() for r in self.ranks),
                        quad_fracture_prepared_vertices=VERTICES*n)
        points = noisy_points = aliases = jumps = 0
        for rank,row in enumerate(self.ranks):
            neighbors = sum(a!=NONE and a!=rank for a in row[8:])
            evaluations = 4+3*neighbors
            points += evaluations
            aliases += neighbors+4
            jumps += (14*row[1]).bit_length()
            if any(self.placements[row[0]][45:48]):
                noisy_points += evaluations
        return dict(quad_fracture_input_points=points,quad_fracture_alias_reads=aliases,
                    quad_fracture_gradient_corners=8*noisy_points,quad_fracture_rng_jump_bits=jumps,
                    quad_fracture_rng_draws=7*len(self.ranks),
                    quad_fracture_prepared_vertices=VERTICES*len(self.ranks))

    def wire(self):
        version = self.version
        magic = {VERSION: MAGIC, SOURCE_VERSION: SOURCE_MAGIC, RADIAL_VERSION: RADIAL_MAGIC}[version]
        tail = (b"".join(BIND.pack(*row) for row in self.binds)
                if version == RADIAL_VERSION else FIXED_TABLE)
        return b"".join((HEADER.pack(magic,version,PREPARED_VERSION,self.first_object,
                                      len(self.groups),len(self.placements),len(self.ranks),len(self.binds)),
                        *(GROUP.pack(*row) for row in self.groups),
                        *(PLACEMENT.pack(*row) for row in self.placements),
                        *(RANK.pack(*row) for row in self.ranks),
                        *(RELEASE.pack(enabled,offset or 0.) for enabled,offset in self.releases),
                        tail))


def _radial_controls(raw, index, duration, materials, first, bind):
    import film_quad_radial as radial
    import film_quad_radial_math as numeric

    def one(rows):
        if type(rows) is not list or len(rows) != 1:
            fail("expected one radial placement or control stage")
        return rows[0]

    m = record(raw["motion"], ("seed", "clock", "clock_stages", "center", "rates",
                               "random_speed", "gravity", "extrusion", "shrink"))
    clock = m["clock"]
    if (type(clock) is not list or len(clock) != 3 or vector(clock[:2], 2) != (0., 1.)
            or uint(clock[2], 2**24, 1) != duration):
        fail("radial clock requires [0,1,local duration]")
    stage = vector(one(m["clock_stages"]), 2)
    release = record(raw["release"], ("kind", "distance", "power"))
    if release["kind"] != "radial":
        fail("expected radial release")
    group = (index, 1, Random(uint(m["seed"])).seed, duration, 0., 1.,
             scalar(m["extrusion"]), scalar(m["shrink"]), *vector(m["center"]), *stage,
             scalar(release["distance"]), scalar(release["power"]), *vector(m["rates"]),
             *((scalar(m["random_speed"]),)*3), 0., scalar(m["gravity"]), RADIAL_VERSION)

    row = record(one(raw["placements"]), ("kind", "tessellation", "material", "before", "uv", "outer"))
    if row["kind"] != "grid" or type(row["material"]) is not str or row["material"] not in materials:
        fail("expected radial grid and stock material")
    ts = row["tessellation"]
    if type(ts) is not list or len(ts) != 3 or uint(ts[1], 1, 1) != 1:
        fail("radial grid expects [X,1,Z]")
    x, z = uint(ts[0], 32, 2), uint(ts[2], 32, 2)
    count, vertices = radial.counts(x, z)
    before, texture = (vector(one(row[name]), 9) for name in ("before", "uv"))
    if type(row["outer"]) is not list or not 1 <= len(row["outer"]) <= 4:
        fail("radial chart requires one to four ordered occurrences")
    world = numeric.IDENTITY, numeric.ZERO
    for control in row["outer"]:
        values = vector(control, 9)
        if (values[:4] != (1., 1., 1., 0.) or values[5] != 0 or abs(values[4]) > .5
                or max(map(abs, values[6:])) > 128):
            fail("radial chart expects unit scale, Y turn and bounded translation")
        world = numeric.compose(numeric.srt(values), world)
    chart = tuple(v or 0. for axis in zip(*world[0], world[1], strict=True) for v in axis)
    place = (index, first, count, 0, x, 1, z, 1, 0, materials[row["material"]], RADIAL_VERSION, bind,
             *before, *texture, *((0.,)*90), *chart, 1., 0., 0., 0., 0., 0.)
    radial.valid_controls(group, place, duration)
    return group, place, vertices


def _radial(rows, scene_doc, carrier, budget, scene_limit):
    import film_quad_radial as radial
    if type(rows) is not list or not 1 <= len(rows) <= 8:
        fail("radial fracture requires 1–8 groups")
    duration = uint(scene_doc["duration_ticks"], 2**24, 1)
    objects = list(scene_doc["objects"])
    first = len(objects)
    if not first or objects[0].get("geometry") != carrier:
        fail("radial fracture requires the first stock field")
    names = {row["id"] for row in objects}
    materials = {row["id"]: i for i, row in enumerate(scene_doc["materials"])}
    seen, groups, placements = set(), [], []
    total = vertices = 0
    for i, row in enumerate(rows):
        record(row, ("id", "motion", "release", "placements"))
        name = row["id"]
        if type(name) is not str or not name or ":" in name or name in seen:
            fail("radial identifiers must be unique nonempty names without ':'")
        seen.add(name)
        group, place, binds = _radial_controls(row, i, duration, materials, total, vertices)
        groups.append(group)
        placements.append(place)
        total += place[2]
        vertices += binds
    # Charge all groups and both sides of each grid before creating any half-edge.
    size = radial.size(len(rows), total, vertices)
    work = 1024*(len(rows) + total)
    visits = len(rows) + 22*total + vertices
    scratch = 8192*max(p[2] for p in placements) + 2048*total
    if (work > min(TOPOLOGY_WORK_LIMIT, budget.max_evaluation_steps) or visits > scene_limit//20
            or size + scratch > min(scene_limit, budget.max_memory_bytes)):
        fail("radial topology exceeds existing scene/geometry budgets")
    boxes, ranks, offsets, binds = {}, [], [], []
    for row, group, place in zip(rows, groups, placements, strict=True):
        records, releases, inputs, sweeps = radial.build(group, place, author=True)
        for j, (low, high) in enumerate(sweeps):
            name = f"{row['id']}:{j}"
            if name in names:
                fail("radial rank collides with authored stock object")
            low = tuple(v-WIRE_SWEEP_PAD for v in low)
            high = tuple(v+WIRE_SWEEP_PAD for v in high)
            if max(map(abs, (*low, *high))) > DOMAIN:
                fail("packed radial sweep exceeds world domain")
            boxes[name] = low, high
            objects.append(dict(id=name, geometry=carrier, material=row["placements"][0]["material"]))
        ranks.extend(records)
        offsets.extend(releases)
        binds.extend(inputs)
    recipe = Recipe(first, duration, tuple(groups), tuple(placements), tuple(ranks), boxes, work, visits,
                    scratch, tuple(offsets), tuple(binds))
    if recipe.size != size:
        fail("radial topology differs from its precharge")
    return {**scene_doc, "objects": objects}, recipe


def lower(raw, scene_doc, carrier, budget, scene_limit):
    """Expand procedural logical roles. The graph retains only authored recipes."""
    record(raw, ("version","groups"))
    version = uint(raw["version"], RADIAL_VERSION, VERSION)
    if version == RADIAL_VERSION:
        return _radial(raw["groups"], scene_doc, carrier, budget, scene_limit)
    source_order = version == SOURCE_VERSION
    if not isinstance(raw["groups"],list) or not raw["groups"]:
        fail("expected a nonempty ordered fracture group array")
    objects = list(scene_doc["objects"])
    first = len(objects)
    duration = uint(scene_doc["duration_ticks"],0xfffffffe,1)
    materials = {row["id"]:i for i,row in enumerate(scene_doc["materials"])}
    names = {row["id"] for row in objects}
    groups, placements, ranks, releases, boxes = [], [], [], [], {}
    seen = set()
    visits = work = scratch = 0
    for group_index, group in enumerate(raw["groups"]):
        record(group,("id","motion","placements","release") if source_order else ("id","motion","placements"))
        name = group["id"]
        if not isinstance(name,str) or not name or ":" in name or name in seen:
            fail("group identifiers must be unique nonempty names without ':'")
        seen.add(name)
        raw_motion = group["motion"]
        release = None
        if source_order:
            record(raw_motion, ("seed", "clock", "center", "rates", "extrusion", "shrink"),
                   ("random_speed", "normal_speed", "gravity", "clock_stages"))
            release = _read_release(group["release"], vector(raw_motion["center"]))
            stages = _source_clock(raw_motion.get("clock_stages",[[1.,0.]]))
            raw_motion = {name:value for name,value in raw_motion.items() if name!="clock_stages"}
            raw_motion["delay"] = [0,0,0,0]
        seed,ticks,motion = _motion(raw_motion)
        if source_order:
            if ticks!=duration or ticks>2**24 or motion[1]<=0 or motion[0]+motion[1]>1.:
                fail("source viewport clock must fit its duration and normalized phase")
            motion = (*motion[:7],*stages,*motion[11:])
        source_placements = group["placements"]
        if not isinstance(source_placements,list) or not source_placements:
            fail("group requires at least one placement")
        group_first, rank_first = len(placements),len(ranks)
        for row in source_placements:
            record(row,("kind","tessellation","material"),
                   ("sides","before","after","noise","uv","uv_position","flags","repeat","repeat_step",
                    "inverted","outer","reflect_x"))
            kind = {"grid":0,"box":1}.get(row["kind"]) if type(row["kind"]) is str else None
            if kind is None or type(row["material"]) is not str or row["material"] not in materials:
                fail("unknown primitive kind or material")
            ts = row["tessellation"]
            if not isinstance(ts,list) or len(ts)!=3:
                fail("tessellation requires three integer axes")
            tess = tuple(uint(x,1023,1) for x in ts)
            if kind==0 and tess[1]!=1:
                fail("grid has one Y lattice plane")
            topology_id = release.topology if source_order else 0
            sides = uint(row.get("sides",topology_id or (1 if kind==0 else 63)),3 if kind==0 else 63,1)
            flags = uint(row.get("flags",0),14)
            if (flags & ~14) or (kind==0 and flags):
                fail("invalid UV or bottom-alignment flags")
            inverted = uint(row.get("inverted",0),1)
            uv_position = uint(row.get("uv_position",0),1)
            repeat = uint(row.get("repeat",1),minimum=1)
            if source_order and (kind or inverted or sides != topology_id or row.get("noise") or repeat != 1):
                fail("source release requires its selected ordered grid side without deformation or repeat")
            count = _expected_count(kind,tess,sides)
            complete = _expected_count(kind,tess,3 if kind==0 else 63)
            visits += repeat*(1+count*5)+complete
            # One prospective compact topology followed by exact row and alias
            # walks, plus bounded fixed-cost recipe and interval arithmetic.
            work += repeat*(512+count*(128 if source_order else 96))+complete*128
            scratch = max(scratch,complete*2048)
            rank_bytes = RANK.size + (RELEASE.size if source_order else 0)
            projected = (HEADER.size+TABLE_BYTES+(group_index+1)*GROUP.size+(len(placements)+repeat)*PLACEMENT.size
                         +(len(ranks)+repeat*count)*rank_bytes)
            if (projected>scene_limit or (len(ranks)+repeat*count)>0xfffffffe//14
                    or visits>scene_limit//20 or work>min(budget.max_evaluation_steps,TOPOLOGY_WORK_LIMIT)
                    or projected+scratch>budget.max_memory_bytes):
                fail("ordered topology exceeds existing scene/geometry budgets")
            topology = tuple(_topology(kind,tess,sides,inverted,source_topology=topology_id))
            if len(topology)!=count:
                fail("generated face count differs from the lattice recipe")
            for copy in range(repeat):
                before,after,center,half,freq,amp,uv,outer,scale,reflect = _placement_controls(row,copy,source_order)
                advance = 0.
                if source_order:
                    points = source_grid_positions(topology_id,tess[0],tess[2])
                    owned_releases = _release_rows(release,topology,points,row)
                    advance = _source_release_advance(topology_id,owned_releases)
                    releases.extend(owned_releases)
                if flags & 4:
                    before = compose(before,affine((*IDENTITY[:6],0,.5,0)))
                low,high = _swept_box(tess,kind,before,after,amp,freq,outer,motion,duration,ticks,
                                       release_advance=advance,source_clock=source_order)
                # Give the emitted binary32 bounds room for the reader's
                # independently evaluated binary64 interval and wire rounding.
                low=tuple(v-WIRE_SWEEP_PAD for v in low)
                high=tuple(v+WIRE_SWEEP_PAD for v in high)
                if max(map(abs,(*low,*high)))>DOMAIN:
                    fail("packed swept piece exceeds the accepted ray coordinate domain")
                placement_index, first_rank = len(placements),len(ranks)
                alias = defaultdict(list)
                for local,(side,points) in enumerate(topology):
                    for point in points:
                        alias[side,point].append(first_rank+local)
                for local,(side,points) in enumerate(topology):
                    rank = len(ranks)
                    adjacent = tuple(alias[side,p] for p in points)
                    if any(len(a)>4 for a in adjacent):
                        fail("vertex alias exceeds four adjacent quads")
                    ids = tuple(x for links in adjacent for x in (*links,*([NONE]*(4-len(links)))))
                    ranks.append((placement_index,rank-rank_first,side,0,*map(_lattice_word,points),*ids))
                    identifier = f"{name}:{rank-rank_first}"
                    if identifier in names:
                        fail("logical rank collides with authored stock object")
                    objects.append(dict(id=identifier,geometry=carrier,material=row["material"]))
                    boxes[identifier] = (low,high)
                # xyz UV size for the source box controls is the initial SRT
                # size, before bottom alignment/placement. UV transform is
                # applied after source UV or displaced-position selection.
                uv_scale = tuple(row["before"][0][:3]) if flags & 8 and row.get("before") else (1,1,1)
                place=(group_index,first_rank,count,kind|(inverted<<1)|(uv_position<<2)|(reflect<<3),
                                   *tess,sides,flags,materials[row["material"]],topology_id,0,
                                   *_vectors(before),*_vectors(after),*center,*half,*freq,*amp,
                                   *(v for matrix in uv for v in _vectors(matrix)),*_vectors(outer),scale,*vector(uv_scale),0,0)
                if not _valid_placement_controls(place[12:]):
                    fail("composed placement coefficient exceeds the packed finite domain")
                placements.append(place)
        groups.append((group_first,len(placements)-group_first,seed,ticks,*motion,release.topology if source_order else 0))
    recipe = Recipe(first,duration,tuple(groups),tuple(placements),tuple(ranks),boxes,work,visits,scratch,tuple(releases))
    return {**scene_doc,"objects":objects},recipe


def check_source_json(raw):
    import json

    def unique(pairs):
        row = dict(pairs)
        if len(row)!=len(pairs):
            fail("duplicate authored JSON member")
        return row

    json.loads(raw,object_pairs_hook=unique,parse_constant=lambda name: fail(f"nonfinite constant {name}"))


def admit(scene, settings, feedback, emitter, compiler_settings):
    rendering = settings["rendering"]
    if scene.film_quad_fracture.version == RADIAL_VERSION and (
            rendering["samples"] != 1 or rendering["shadows"] or
            set(settings) - {KEY, "rendering", "geometry_budget"}):
        fail("radial fracture requires one stateless Common primary and stock materials only")
    unsupported = ("analytic_surfaces","media","solid_surface","projected_surface","screen_layers")
    casters = scene.film_point_shadow_casters
    if (feedback is not None or emitter is not None or rendering["reflection_bounces"]
            or settings.get("effects") or any(key in settings for key in unsupported)
            or scene.film_surfaces or scene.film_solid_surfaces or scene.film_projected_surfaces
            or scene.film_media or scene.film_screen_layers or (casters is not None and casters.lights is None)):
        fail("requires untextured stateless Common film without effects or reflections")
    if compiler_settings.get("shader_model","6_0") != "6_0" or compiler_settings.get("optimization","O2") not in ("O2","O3"):
        fail("requires the qualified Common shader model and optimization")
    limit, epsilon = f32(rendering["max_distance"]), f32(rendering["epsilon"])
    if limit > MAX_REACH:
        fail("world ray interval exceeds the certified finite domain")
    # Existing camera/affine proofs validate the inputs and interpolation.
    # Convex hulls of every authored position key bound linear/step/eased
    # camera/light positions. Retain margin for packed lerps and ray offsets.
    eyes = (p for shot in scene.shots for p in (shot.position,*(k.value for k in
            (shot.position_track.keys if shot.position_track else ()))))
    eye = max(abs(v) for p in eyes for v in p)
    lights = (p for light in scene.lights.values() for p in
              (light.position,*(k.value for k in (light.position_track.keys if light.position_track else ()))))
    light = max((abs(v) for p in lights for v in p),default=0)
    if 1.001*(eye+1.001*limit+8*epsilon)>DOMAIN or 1.001*light>DOMAIN:
        fail("actual camera or light tracks exceed the certified ray-origin domain")
    if any(not scene.contains_point(p) for lo,hi in scene.film_quad_fracture.boxes.values() for p in (lo,hi)):
        fail("certified swept fracture bounds exceed the authored scene bounds")



def accepted_hit_slab_reserve():
    """Lower bound on the world-axis margin of an accepted triangle hit."""
    from fractions import Fraction

    u = Fraction(1,2**24)
    ftz = Fraction(1,2**120)
    travel = 2*MAX_REACH
    endpoint = DOMAIN+travel+1
    def error(magnitude):
        return 4*u*magnitude+ftz
    expansion = Fraction(LEAF_PAD)-Fraction(HIT_PAD)
    # Bound hit multiplication/addition, both outward-bias roundings,
    # slab subtraction, division converted to world units, and FTZ loss.
    loss = (error(travel)+error(endpoint)+2*error(DOMAIN+1)+error(endpoint)
            +32*u*(endpoint+1)+2*ftz+2*DOMAIN*ftz)
    return expansion-loss

def proof(recipe, prepared, rendering, convex):
    from film_resources import policy, require
    import nwp_package
    limit = min(policy(rendering)["max_scene_bytes"],nwp_package.MAX_BLOB_BYTES)
    work = recipe.work+prepared.stats["evaluation_steps"]+convex.get("work",0)
    visits = recipe.visits+convex.get("visits",0)
    memory = recipe.size+recipe.scratch+prepared.stats["memory_bytes"]+convex.get("peak_bytes",0)
    require("quad fracture composite geometry work",work,prepared.budget.max_evaluation_steps,"reduce ordered quad topology")
    require("quad fracture composite proof visits",visits,limit//20,"reduce retained rank and alias records")
    require("quad fracture composite proof bytes",memory,min(limit,prepared.budget.max_memory_bytes),"reduce retained topology")
    reserve=accepted_hit_slab_reserve()
    if reserve <= 0:
        fail("prepared and candidate biases do not cover the ordered slab arithmetic")
    warmups = ({"radial_rng_warmups": 4*len(recipe.groups)} if recipe.version == RADIAL_VERSION else {})
    return dict(work=work,visits=visits,peak_bytes=memory,**warmups,accepted_hit_slab_reserve=float(reserve))


def _source_initializer(initializer, shaders, change):
    first = "uint fractureBase()"
    source_euler = (shaders/"film_quad_source_motion.hlsl").read_text(encoding="utf-8")
    initializer = change(initializer,first,source_euler+"\n"+first)
    initializer = change(initializer,
                         "uint table=fractureRank(word(fractureBase()+24u));",
                         "uint count=word(fractureBase()+24u);uint table=fractureRank(count)+8u*count;")
    initializer = change(initializer,"    lattice=p;",
                         """    if(word(place+40u)==1u)
        p.x=0.5-float(tess.x-coord.x)/float(tess.x);
    lattice=p;""")
    old_release = initializer[initializer.index("    precise float3 offset=center-"):initializer.index("    precise float3 velocity=")]
    initializer = change(initializer,old_release,
                         """    uint release=fractureRank(word(fractureBase()+24u))+8u*rank;
    precise float viewport=asfloat(word(group+16u))+asfloat(word(group+20u))*(float(action)/float(word(group+12u)));
    precise float sceneTime=viewport*asfloat(word(group+44u))+asfloat(word(group+48u));
    precise float time=sceneTime*asfloat(word(group+52u))+asfloat(word(group+56u));
    precise float elapsed=word(release)?max(0.0,time+asfloat(word(release+4u))):0.0;
""")
    initializer = change(initializer,
                         "    pose.y+=asfloat(word(group+88u))*elapsed*elapsed;",
                         """    precise float elapsedSquared=elapsed*elapsed;
    pose.y+=asfloat(word(group+88u))*elapsedSquared;""")
    return change(initializer,"    sincos((2.0*rate-1.0)*vectorAt(group+60u)*elapsed*6.283185307179586,sn,cs);",
                  """    precise float3 angularRate=(2.0*rate-1.0)*vectorAt(group+60u);
    precise float3 angle=(angularRate*6.283185482025146484375)*elapsed;
    [unroll] for(uint axis=0;axis<3u;++axis)fractureSourceSinCos(angle[axis],sn[axis],cs[axis]);""")



def specialize(source, recipe, shaders):
    """Select the additional ABI only in generated fracture translation units."""
    import nw13_film
    change = nw13_film._specialize_once
    head = "#ifdef INLINE_RAY\n#error quad_fracture requires the Common raster\n#endif\n"
    head += f"#define FRACTURE_FIRST {recipe.first_object}u\n"
    head += f"#define FRACTURE_COUNT {len(recipe.ranks)}u\n"
    source = head+source
    source = change(source,"normal, localHit; uint objectId;","normal, localHit; uint objectId,quadOrdinal; float2 quadUV;")
    source = change(source,"float a=(lo[axis]-origin[axis])/ray[axis], b=(hi[axis]-origin[axis])/ray[axis];",
                           "precise float a=(lo[axis]-origin[axis])/ray[axis], b=(hi[axis]-origin[axis])/ray[axis];")
    source = change(source,"return preparedParticleBinOffset()+512u*((word(68)+63u)/64u);",
                           "return preparedParticleOffset()+768u*FRACTURE_COUNT+16u;")
    initialize = (shaders/"film_quad_fracture.hlsl").read_text(encoding="utf-8")
    if initialize.splitlines()[0]!=MARKER:
        fail("initializer marker differs from its declared Common role")
    if recipe.version == RADIAL_VERSION:
        # Keep the existing addressing, affine, RNG and prepared stores shared
        # without sending the lattice/noise/pow path to a radial compiler.
        common = "".join(initialize[initialize.index(begin):initialize.index(end)] for begin, end in (
            ("uint fractureBase()", "float3 fractureSafeUnit("),
            ("float3 fractureAffine(", "float3 fractureNoise("),
            ("uint fractureJump(", "float3 fractureRotate("),
            ("void fractureStore(", "void fracturePrepare(")))
        radial = (shaders/"film_quad_radial.hlsl").read_text(encoding="utf-8")
        initialize = change(radial, "// NQF_SHARED_BINDINGS", common)
        if initialize.splitlines()[:2] != [MARKER, RADIAL_MARKER]:
            fail("radial initializer markers differ from their declared Common roles")
    elif recipe.releases:
        initialize = _source_initializer(initialize,shaders,change)
    intersect = (shaders/"film_quad_trace.hlsl").read_text(encoding="utf-8")
    marker = "[numthreads(GROUP_X,GROUP_Y,1)]\nvoid FilmPrepare"
    source = change(source,marker,initialize+"\n"+marker)
    source = change(source,"            ObjectFrame f=frameAt(objectIndex,action);",
        """            if(objectIndex>=FRACTURE_FIRST){
                uint rank=objectIndex-FRACTURE_FIRST;
                fracturePrepare(base,rank,action,branch);
                if(rank+1u==FRACTURE_COUNT)
                    preparedScene.Store4(fracturePayload(base,FRACTURE_COUNT),uint4(0,0,0,0));
                uint p=base+64u+96u*objectIndex;
                [unroll] for(uint q=0u;q<6u;++q)preparedScene.Store4(p+16u*q,uint4(0,0,0,0));
            }else{
            ObjectFrame f=frameAt(objectIndex,action);""")
    source = change(source,"            storePreparedBranch(base,i,branch);",
                           "            }\n            storePreparedBranch(base,i,branch);")
    source = change(source,"bool trace(FILM_OBJECT_PARAM float3 origin,float3 ray,",
                           intersect+"\nbool trace(FILM_OBJECT_PARAM float3 origin,float3 ray,")
    source = change(source,"        if(leaf!=0xffffffffu && leaf!=ignored &&\n           traceObject(FILM_OBJECT(leaf),leaf,origin,ray,begin,rayEnd,hit) && occlusion)return true;",
        """        if(leaf!=0xffffffffu && leaf!=ignored){
            if(leaf>=FRACTURE_FIRST){
                if(traceFracture(leaf,stateBase,origin,ray,begin,rayEnd,occlusion,hit) && occlusion)return true;
            }else if(traceObject(FILM_OBJECT(leaf),leaf,origin,ray,begin,rayEnd,hit) && occlusion)return true;
        }""")
    return change(source,"    if (hit.objectId==0xffffffffu) return false;",
                  "    if (hit.objectId==0xffffffffu) return false;\n    if(hit.objectId>=FRACTURE_FIRST)return true;")
