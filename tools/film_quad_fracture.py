"""Ordered procedural quad fracture for the stateless Common film path."""
from collections import defaultdict
from dataclasses import dataclass
import math

from film_convex_runtime import f32
from film_quad_wire import (
    COEFFICIENT_LIMIT, DOMAIN, FIXED_TABLE, GROUP, HEADER, HIT_PAD, KEY, LEAF_PAD, MAGIC, MAX_REACH,
    NONE, PLACEMENT, PREPARED_RANK_BYTES, PREPARED_TAIL_BYTES, PREPARED_VERSION, RANK, SCENE_VERSION,
    TABLE_BYTES, TOPOLOGY_WORK_LIMIT, VERSION, VERTICES, VERTEX_BYTES, WIRE_SWEEP_PAD,
    _expected_count, _lattice_word, _swept_box, _topology, _valid_placement_controls,
    affine_interval, fail, span, valid_tail,
)
from nw06_raster import rotation
from nw06_retained_geometry_wire import Random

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


def transform_sequence(raw):
    if not isinstance(raw, list) or len(raw)>8:
        fail("expected at most eight ordered SRT controls per stage")
    result = affine()
    for control in raw:
        result = compose(affine(control), result)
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


def _placement_controls(row, repetition):
    before = transform_sequence(row.get("before",[]))
    after = transform_sequence(row.get("after",[]))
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
    uv = tuple(transform_sequence([srt for mask,srt in uv_steps if not mask or mask&(1<<side)])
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

    @property
    def size(self):
        return HEADER.size+GROUP.size*len(self.groups)+PLACEMENT.size*len(self.placements)+RANK.size*len(self.ranks)+TABLE_BYTES

    def frame_counts(self):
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
        return b"".join((HEADER.pack(MAGIC,VERSION,PREPARED_VERSION,self.first_object,
                                      len(self.groups),len(self.placements),len(self.ranks),0),
                        *(GROUP.pack(*row) for row in self.groups),
                        *(PLACEMENT.pack(*row) for row in self.placements),
                        *(RANK.pack(*row) for row in self.ranks), FIXED_TABLE))


def lower(raw, scene_doc, carrier, budget, scene_limit):
    """Expand procedural logical roles. The graph retains only authored recipes."""
    record(raw, ("version","groups"))
    if uint(raw["version"]) != VERSION or not isinstance(raw["groups"],list) or not raw["groups"]:
        fail("expected a nonempty version-one group array")
    objects = list(scene_doc["objects"])
    first = len(objects)
    duration = uint(scene_doc["duration_ticks"],0xfffffffe,1)
    materials = {row["id"]:i for i,row in enumerate(scene_doc["materials"])}
    names = {row["id"] for row in objects}
    groups, placements, ranks, boxes = [], [], [], {}
    seen = set()
    visits = work = scratch = 0
    for group_index, group in enumerate(raw["groups"]):
        record(group,("id","motion","placements"))
        name = group["id"]
        if not isinstance(name,str) or not name or ":" in name or name in seen:
            fail("group identifiers must be unique nonempty names without ':'")
        seen.add(name)
        seed,ticks,motion = _motion(group["motion"])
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
            sides = uint(row.get("sides",1 if kind==0 else 63),3 if kind==0 else 63,1)
            flags = uint(row.get("flags",0),14)
            if (flags & ~14) or (kind==0 and flags):
                fail("invalid UV or bottom-alignment flags")
            inverted = uint(row.get("inverted",0),1)
            uv_position = uint(row.get("uv_position",0),1)
            repeat = uint(row.get("repeat",1),minimum=1)
            count = _expected_count(kind,tess,sides)
            complete = _expected_count(kind,tess,3 if kind==0 else 63)
            visits += repeat*(1+count*5)+complete
            # One prospective compact topology followed by exact row and alias
            # walks, plus bounded fixed-cost recipe and interval arithmetic.
            work += repeat*(512+count*96)+complete*128
            scratch = max(scratch,complete*2048)
            projected = HEADER.size+TABLE_BYTES+(group_index+1)*GROUP.size+(len(placements)+repeat)*PLACEMENT.size+(len(ranks)+repeat*count)*RANK.size
            if (projected>scene_limit or (len(ranks)+repeat*count)>0xfffffffe//14
                    or visits>scene_limit//20 or work>min(budget.max_evaluation_steps,TOPOLOGY_WORK_LIMIT)
                    or projected+scratch>budget.max_memory_bytes):
                fail("ordered topology exceeds existing scene/geometry budgets")
            topology = tuple(_topology(kind,tess,sides,inverted))
            if len(topology)!=count:
                fail("generated face count differs from the lattice recipe")
            for copy in range(repeat):
                before,after,center,half,freq,amp,uv,outer,scale,reflect = _placement_controls(row,copy)
                if flags & 4:
                    before = compose(before,affine((*IDENTITY[:6],0,.5,0)))
                low,high = _swept_box(tess,kind,before,after,amp,freq,outer,motion,duration,ticks)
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
                                   *tess,sides,flags,materials[row["material"]],0,0,
                                   *_vectors(before),*_vectors(after),*center,*half,*freq,*amp,
                                   *(v for matrix in uv for v in _vectors(matrix)),*_vectors(outer),scale,*vector(uv_scale),0,0)
                if not _valid_placement_controls(place[12:]):
                    fail("composed placement coefficient exceeds the packed finite domain")
                placements.append(place)
        groups.append((group_first,len(placements)-group_first,seed,ticks,*motion,0))
    recipe = Recipe(first,duration,tuple(groups),tuple(placements),tuple(ranks),boxes,work,visits,scratch)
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
    return dict(work=work,visits=visits,peak_bytes=memory,accepted_hit_slab_reserve=float(reserve))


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
