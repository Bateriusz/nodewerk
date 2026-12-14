"""Ordered procedural quad fracture for the stateless Common film path."""
from collections import defaultdict
from dataclasses import dataclass
import math
import struct

from film_convex_runtime import f32
from nw06_raster import rotation
from nw06_raster_mesh import box, cross, sub
from nw06_retained_geometry_wire import GRADIENTS, Random, permutation
from nw06_retained_mesh import grid

KEY = "quad_fracture"
MARKER = "// Ordered quad-fracture NQF1 / prepared layout 1."
SCENE_VERSION = 5
NONE = 0xffffffff
MAGIC = 0x3146514e  # NQF1
VERSION = 1
PREPARED_VERSION = 1
HEADER = struct.Struct("<8I")
GROUP = struct.Struct("<4I19fI")
PLACEMENT = struct.Struct("<12I126f")
RANK = struct.Struct("<24I")
VERTEX_BYTES = 32
VERTICES = 24
PREPARED_RANK_BYTES = VERTEX_BYTES * VERTICES
PREPARED_TAIL_BYTES = 16
LEAF_PAD = 2**-7
HIT_PAD = 2**-10
DOMAIN = 512
COEFFICIENT_LIMIT = 65536
TOPOLOGY_WORK_LIMIT = 4*1024**2
WIRE_SWEEP_PAD = 2**-12
MAX_REACH = 256
# Integrated DXIL charges include scalar/control/address instructions and
# four read words per buffer load. The widest audited candidate/slab paths
# occupy 2838/172 units across the cache variants at O2/O3. Keep explicit
# headroom for caller joins and UV interpolation in the authored policy.
CANDIDATE_WORK = 4096
SLAB_WORK = 256
SELECTOR_WORK = 64
IDENTITY = (1, 1, 1, 0, 0, 0, 0, 0, 0)


def fail(message):
    raise ValueError(f"{KEY}: {message}")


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


def affine_interval(matrix, low, high, *, pad=2**-10):
    # Each shader row uses three products and three ordered sums. Work with
    # the stored coefficients. The absolute-product allowance includes inputs
    # with cancellation and six binary32 roundings/FTZ.
    lows, highs = [], []
    for *coefficients, offset in matrix:
        products = [(a*x,a*y) for a,x,y in zip(coefficients,low,high,strict=True)]
        error = pad + 2**-20*(abs(offset)+sum(max(abs(a),abs(b)) for a,b in products))
        lows.append(offset+sum(min(pair) for pair in products)-error)
        highs.append(offset+sum(max(pair) for pair in products)+error)
    return tuple(lows),tuple(highs)


def _topology(kind, tess, sides, inverted, *, cache_grid=True):
    make_grid = grid if cache_grid else grid.__wrapped__
    mesh = make_grid(tess[0],tess[2]) if kind == 0 else box(tess)
    for face in range(len(mesh.faces)):
        p = tuple(mesh.positions[i] for i in mesh.corners(face))
        if kind == 0:
            side = int(cross(sub(p[1],p[0]),sub(p[2],p[0]))[1] >= 0)
        else:
            side = next(i for i in range(6) if all(point[i//2]==(-.5 if i%2==0 else .5) for point in p))
        if not sides & (1<<side):
            continue
        if inverted:
            p = (p[1], p[0], p[3], p[2])
        coordinates = tuple(tuple(round((v+.5)*n) for v,n in zip(point,tess,strict=True)) for point in p)
        yield side, coordinates


def _lattice_word(point):
    x,y,z = point
    return x | (y<<10) | (z<<20)


def _expected_count(kind, tess, sides):
    if kind == 0:
        return tess[0]*tess[2]*sides.bit_count()
    return sum(math.prod(tess[k] for k in range(3) if k!=side//2)
               for side in range(6) if sides & (1<<side))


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


def _swept_box(tess, kind, before, after, amplitude, frequency, outer, motion, action_end, ticks):
    primitive_low = (-.5, 0 if kind == 0 else -.5, -.5)
    primitive_high = (.5, 0 if kind == 0 else .5, .5)
    low, high = affine_interval(before, primitive_low, primitive_high)
    if any(max(abs(a),abs(b))*abs(f)>2**20 for a,b,f in zip(low,high,frequency,strict=True)):
        fail("noise lattice conversion exceeds certified coordinates")
    # Fade is a rounded quintic on [0,1] and sums eight weighted
    # signed-unit gradients. 1.01 includes polynomial and weight slack.
    distorted_low = tuple(a-1.01*abs(v)-2**-10 for a,v in zip(low,amplitude,strict=True))
    distorted_high = tuple(a+1.01*abs(v)+2**-10 for a,v in zip(high,amplitude,strict=True))
    low,high = affine_interval(after,distorted_low,distorted_high)
    # Bound a single quad displacement from its center using its lattice step.
    # An arbitrary pair of noise values may differ by 2.02 times amplitude.
    span = tuple(sum(abs(before[j][k])/tess[k] for k in range(3) if kind != 0 or k != 1)
                 +2.02*abs(amplitude[j])+2**-9 for j in range(3))
    span = tuple(sum(abs(after[j][k])*span[k] for k in range(3))+2**-9 for j in range(3))
    start, time_span, extrusion = motion[:3]
    duration = 1.001*(start+time_span*(action_end/ticks))+2**-10
    # DXIL sine/cosine guarantees their error in [-100*pi,+100*pi].
    if max(map(abs,motion[11:14]))*duration*1.001>50:
        fail("kinetic Euler arguments exceed the finite native sin/cos domain")
    if duration>8 or max(map(abs,(*low,*high)))>64 or sum(span)>32:
        fail("motion or local quad span exceeds the finite initializer domain")
    # Three rounded sine/cosine rotations preserve the Euclidean radius
    # within the margin below. A quad's corner differs from the center by
    # at most 3/4 of its pairwise span. Back shrink is in [0,1].
    radius = 1.01*(.75*sum(span)+1.75*extrusion)+2**-8
    travel = tuple((v+1.01*abs(motion[17]))*duration+radius+2**-8 for v in motion[14:17])
    lo = tuple(a-v+min(0,motion[18]*duration**2)*(i==1) for i,(a,v) in enumerate(zip(low,travel,strict=True)))
    hi = tuple(a+v+max(0,motion[18]*duration**2)*(i==1) for i,(a,v) in enumerate(zip(high,travel,strict=True)))
    lo,hi = affine_interval(outer,lo,hi,pad=LEAF_PAD*2)
    if max(map(abs,(*lo,*hi)))>DOMAIN:
        fail("swept piece exceeds the accepted ray coordinate domain")
    return lo,hi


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


def _fixed_table():
    gradient = tuple(x for grad in GRADIENTS for x in (*grad,0))
    return struct.pack("<512I64i",*permutation(),*gradient)


FIXED_TABLE = _fixed_table()
TABLE_BYTES = len(FIXED_TABLE)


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
    unsupported = ("analytic_surfaces","media","solid_surface","projected_surface","screen_layers",
                   "point_shadow_casters")
    if (feedback is not None or emitter is not None or rendering["reflection_bounces"]
            or settings.get("effects") or any(key in settings for key in unsupported)
            or scene.film_surfaces or scene.film_solid_surfaces or scene.film_projected_surfaces
            or scene.film_media or scene.film_screen_layers or scene.film_point_shadow_casters):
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


def span(data, start, objects):
    if not HEADER.size<=len(data)-start or start<120:
        fail("truncated ordered quad directory")
    magic,version,prepared,first,groups,placements,ranks,reserved = HEADER.unpack_from(data,start)
    end = start+HEADER.size+groups*GROUP.size+placements*PLACEMENT.size+ranks*RANK.size+TABLE_BYTES
    if ((magic,version,prepared,reserved)!=(MAGIC,VERSION,PREPARED_VERSION,0)
            or not 0<groups<=placements<=ranks or not 0<first<objects or ranks!=objects-first
            or ranks>0xfffffffe//14 or end!=len(data)):
        fail("invalid ordered quad directory or extent")
    return groups,placements,ranks




def _valid_placement_controls(controls):
    limits = ((24,512,512),(27,0,512),(30,64,64),(33,4,4),(121,512,512))
    return (all(math.isfinite(f) and abs(f)<=COEFFICIENT_LIMIT for f in controls)
            and all(-negative<=value<=positive for offset,negative,positive in limits
                    for value in controls[offset:offset+3]))


def _wire_sweep(controls,tess,kind,motion,duration,ticks):
    def matrix(at):
        return tuple(controls[at+i:at+i+4] for i in (0,4,8))
    return _swept_box(tess,kind,matrix(0),matrix(12),controls[33:36],controls[30:33],
                      matrix(108),motion,duration,ticks)


def _valid_wire_motion(motion):
    limits=((0,8),(0,8),(0,4),(0,1),*((-512,512),)*3,(0,64),(0,2),(0,64),(0,64),
            *((-8,8),)*3,*((0,16),)*3,(-16,16),(-32,32))
    return all(low<=value<=high for value,(low,high) in zip(motion,limits,strict=True))


def _valid_wire_chart(controls, reflected):
    scale=controls[120]
    if not 2**-20<=scale<=512:
        return False
    axes=tuple(tuple(v/scale for v in controls[i:i+3]) for i in (108,112,116))
    for j in range(3):
        for i in range(j+1):
            dot=sum(a*b for a,b in zip(axes[i],axes[j],strict=True))
            if abs(dot-(i==j))>2**-10:
                return False
    determinant=sum(a*b for a,b in zip(axes[0],cross(axes[1],axes[2]),strict=True))
    return (determinant<0)==reflected

def valid_tail(data,start,objects,materials,object_start,tree_start,nodes,extras,shot_start):
    try:
        gcount,pcount,rcount = span(data,start,objects)
        if (512*pcount+96*rcount>TOPOLOGY_WORK_LIMIT or not extras[4]
                or any(extras[i] for i in (1,2,7,8)) or data[-TABLE_BYTES:] != FIXED_TABLE):
            return False
        duration,=struct.unpack_from("<I",data,shot_start+84*(extras[4]-1)+4)
        if not 0<duration<=0xfffffffe:
            return False
        groups = start+HEADER.size
        placements = groups+GROUP.size*gcount
        ranks = placements+PLACEMENT.size*pcount
        first = objects-rcount
        group_rows = tuple(GROUP.iter_unpack(memoryview(data)[groups:placements]))
        placement_rows = tuple(PLACEMENT.iter_unpack(memoryview(data)[placements:ranks]))
        rank_rows = tuple(RANK.iter_unpack(memoryview(data)[ranks:ranks+RANK.size*rcount]))
        next_group = next_placement = next_rank = 0
        group_first_rank = work = 0
        placement_bounds=[]
        prior_shape = None
        for pi,row in enumerate(placement_rows):
            gi,rank,count,bits,x,y,z,sides,flags,material,unused0,unused1,*controls = row
            if (gi>=gcount or pi!=next_placement or rank!=next_rank or not count or count>rcount-rank
                    or bits>15 or min(x,y,z)<1 or max(x,y,z)>1023 or not sides
                    or sides>(63 if bits&1 else 3) or (not bits&1 and (y!=1 or flags))
                    or flags&~14 or material>=materials or unused0 or unused1
                    or not _valid_placement_controls(controls)
                    or not _valid_wire_chart(controls,bool(bits&8))
                    or struct.unpack_from("<2I",data,placements+pi*PLACEMENT.size+544)!=(0,0)
                    or count!=_expected_count(bits&1,(x,y,z),sides)):
                return False
            if pi == group_rows[gi][0]:
                if gi!=next_group:
                    return False
                gfirst,gspan,seed,ticks,*motion,zero = group_rows[gi]
                if not gspan or gfirst+gspan>pcount or not 0<ticks<=0xfffffffe or zero or not _valid_wire_motion(motion):
                    return False
                next_group+=1
                group_first_rank=rank
            if gi+1!=next_group or not group_rows[gi][0]<=pi<sum(group_rows[gi][:2]):
                return False
            kind, tess = bits&1, (x,y,z)
            shape = kind,tess,sides,bool(bits&2)
            work += 512+96*count
            if shape!=prior_shape:
                work += 128*_expected_count(kind,tess,63 if kind else 3)
                if work>TOPOLOGY_WORK_LIMIT:
                    return False
                canonical=tuple((side,*map(_lattice_word,points)) for side,points in _topology(*shape,cache_grid=False))
                prior_shape=shape
            if work>TOPOLOGY_WORK_LIMIT or len(canonical)!=count:
                return False
            placement_bounds.append(_wire_sweep(controls,tess,kind,motion,duration,ticks))
            actual = defaultdict(list)
            for r in range(rank,rank+count):
                p,ordinal,side,zero,*slot = rank_rows[r]
                corners = slot[:4]
                if (p!=pi or ordinal!=r-group_first_rank or zero
                        or (side,*corners)!=canonical[r-rank]):
                    return False
                for corner in corners:
                    actual[side,corner].append(r)
                obj = object_start+140*(first+r)
                parent,field,use = struct.unpack_from("<3I",data,obj)
                if parent!=NONE or use!=material or any(data[obj+48:obj+72]) or struct.unpack_from("<I",data,obj+72)[0]!=NONE:
                    return False
            for r in range(rank,rank+count):
                _,_,side,_,*slot = rank_rows[r]
                for corner,c in enumerate(slot[:4]):
                    expected = actual[side,c]
                    links = slot[4+4*corner:8+4*corner]
                    if len(expected)>4 or links!=expected+[NONE]*(4-len(expected)):
                        return False
            next_rank+=count
            next_placement+=1
        if next_rank!=rcount or next_group!=gcount:
            return False
        # Both BVHs use the authored preorder hierarchy. Reject an ancestry
        # that could prune its finite swept descendants.
        for i in range(nodes):
            at = tree_start+32*i
            lo0,lo1,lo2,end,hi0,hi1,hi2,leaf = struct.unpack_from("<3fI3fI",data,at)
            if leaf!=NONE:
                if leaf>=first:
                    if leaf>=objects or max(map(abs,(lo0,lo1,lo2,hi0,hi1,hi2)))>DOMAIN:
                        return False
                    low,high=placement_bounds[rank_rows[leaf-first][0]]
                    if not all(a<=b and c>=d for a,b,c,d in zip(
                            (lo0,lo1,lo2),low,(hi0,hi1,hi2),high,strict=True)):
                        return False
                continue
            if i+1>=end or end>nodes:
                return False
            split = struct.unpack_from("<I",data,at+44)[0]
            if not i+1<split<end:
                return False
            for child in (i+1,split):
                a,b,c,_,d,e,f,_ = struct.unpack_from("<3fI3fI",data,tree_start+32*child)
                if not (a>=lo0 and b>=lo1 and c>=lo2 and d<=hi0 and e<=hi1 and f<=hi2):
                    return False
        return True
    except (ValueError,struct.error):
        return False
