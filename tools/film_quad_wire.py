"""Source-free fracture validation and swept bounds shared with ordinary authoring."""
from collections import defaultdict
import math
import struct

from nw06_raster_mesh import box, cross, grid, sub
from nw06_retained_geometry_wire import GRADIENTS, permutation


KEY = "quad_fracture"
SCENE_VERSION = 5
NONE = 0xffffffff
MAGIC = 0x3146514e  # NQF1
VERSION = 1
SOURCE_MAGIC = 0x3246514e  # NQF2
SOURCE_VERSION = 2
RADIAL_MAGIC = 0x3346514e  # NQF3
RADIAL_VERSION = 3
BIND = struct.Struct("<2I6f")
RELEASE = struct.Struct("<If")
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


def fail(message):
    raise ValueError(f"{KEY}: {message}")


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


def _topology(kind, tess, sides, inverted, *, cache_grid=True, source_topology=0):
    if source_topology == 1:
        # MinMesh Grid uses descending X within each Z row and a negative-Y fan.
        for z in range(tess[2]):
            for x in range(tess[0], 0, -1):
                yield 0, ((x, 0, z), (x, 0, z+1), (x-1, 0, z+1), (x-1, 0, z))
        return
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


def _swept_box(tess, kind, before, after, amplitude, frequency, outer, motion, action_end, ticks,
               *, release_advance=0., source_clock=False):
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
    end = start+time_span*(action_end/ticks)
    if source_clock:
        end = (end*motion[7]+motion[8])*motion[9]+motion[10]
    duration = 1.001*(end+release_advance)+2**-10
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


def _fixed_table():
    gradient = tuple(x for grad in GRADIENTS for x in (*grad,0))
    return struct.pack("<512I64i",*permutation(),*gradient)


FIXED_TABLE = _fixed_table()
TABLE_BYTES = len(FIXED_TABLE)


def span(data, start, objects):
    if not HEADER.size<=len(data)-start or start<120:
        fail("truncated ordered quad directory")
    magic,version,prepared,first,groups,placements,ranks,reserved = HEADER.unpack_from(data,start)
    if (magic, version) == (RADIAL_MAGIC, RADIAL_VERSION):
        from film_quad_radial import layout
        return layout(data, start, objects, prepared, first, groups, placements, ranks, reserved)
    layouts = {(MAGIC, VERSION):0, (SOURCE_MAGIC, SOURCE_VERSION):RELEASE.size}
    pair = magic, version
    end = start+HEADER.size+groups*GROUP.size+placements*PLACEMENT.size+ranks*(RANK.size+layouts.get(pair,0))+TABLE_BYTES
    if (pair not in layouts or prepared != PREPARED_VERSION or reserved
            or not 0<groups<=placements<=ranks or not 0<first<objects or ranks!=objects-first
            or ranks>0xfffffffe//14 or end!=len(data)):
        fail("invalid ordered quad directory or extent")
    return groups,placements,ranks


def _valid_placement_controls(controls):
    limits = ((24,512,512),(27,0,512),(30,64,64),(33,4,4),(121,512,512))
    return (all(math.isfinite(f) and abs(f)<=COEFFICIENT_LIMIT for f in controls)
            and all(-negative<=value<=positive for offset,negative,positive in limits
                    for value in controls[offset:offset+3]))


def _wire_sweep(controls,tess,kind,motion,duration,ticks,release_advance=0.,source_clock=False):
    def matrix(at):
        return tuple(controls[at+i:at+i+4] for i in (0,4,8))
    return _swept_box(tess,kind,matrix(0),matrix(12),controls[33:36],controls[30:33],
                      matrix(108),motion,duration,ticks,release_advance=release_advance,source_clock=source_clock)


def _valid_wire_motion(motion,source_clock=False):
    limits=((0,8),(0,8),(0,4),(0,1),*((-512,512),)*3,(0,64),(0,2),(0,64),(0,64),
            *((-8,8),)*3,*((0,16),)*3,(-16,16),(-32,32))
    if source_clock:
        limits=(*limits[:7],(2**-4,4),(0,4),(2**-4,4),(0,4),*limits[11:])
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

def _source_release_advance(mode, releases):
    advance = 0.
    for enabled, offset in releases:
        offset_word, = struct.unpack("<I",struct.pack("<f",offset))
        if enabled not in (0, 1) or offset_word == 0x80000000 or not -8. <= offset <= (0. if mode == 1 else 8.):
            fail("invalid packed source release offset")
        if not enabled and (mode != 1 or offset_word):
            fail("invalid packed disabled source release")
        if enabled:
            advance = max(advance, offset)
    return advance


def valid_tail(data,start,objects,materials,object_start,tree_start,nodes,extras,shot_start):
    try:
        gcount,pcount,rcount = span(data,start,objects)
        if struct.unpack_from("<I", data, start)[0] == RADIAL_MAGIC:
            from film_quad_radial import reconstruct
            if not extras[4] or any(extras[i] for i in (1, 2, 7, 8)):
                return False
            duration, = struct.unpack_from("<I", data, shot_start+84*(extras[4]-1)+4)
            boxes, owners = reconstruct(data, start, gcount, rcount, materials, duration)
            first = objects-rcount
            carrier, = struct.unpack_from("<I", data, object_start+4)
            for i, material in enumerate(owners, first):
                at = object_start+140*i
                if (struct.unpack_from("<3I", data, at) != (NONE, carrier, material)
                        or any(data[at+48:at+72]) or struct.unpack_from("<I", data, at+72)[0] != NONE):
                    return False
            return _valid_tree(data, tree_start, nodes, first, objects, boxes.__getitem__, radial=True)
        source_version = struct.unpack_from("<I",data,start+4)[0] == SOURCE_VERSION
        replay_work = 128 if source_version else 96
        if (512*pcount+replay_work*rcount>TOPOLOGY_WORK_LIMIT or not extras[4]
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
        release_start = ranks+RANK.size*rcount
        rank_rows = tuple(RANK.iter_unpack(memoryview(data)[ranks:release_start]))
        release_rows = tuple(RELEASE.iter_unpack(memoryview(data)[release_start:-TABLE_BYTES])) if source_version else ()
        next_group = next_placement = next_rank = 0
        group_first_rank = work = 0
        placement_bounds=[]
        prior_shape = None
        for pi,row in enumerate(placement_rows):
            gi,rank,count,bits,x,y,z,sides,flags,material,source_topology,unused,*controls = row
            amplitude_words = struct.unpack_from("<3I",data,placements+pi*PLACEMENT.size+180)
            if (gi>=gcount or pi!=next_placement or rank!=next_rank or not count or count>rcount-rank
                    or bits>15 or min(x,y,z)<1 or max(x,y,z)>1023 or not sides
                    or sides>(63 if bits&1 else 3) or (not bits&1 and (y!=1 or flags))
                    or flags&~14 or material>=materials or unused
                    or (source_version and (source_topology not in (1,2) or sides != source_topology
                                            or bits&3 or (source_topology==1 and not bits&4)
                                            or any(amplitude_words)))
                    or (not source_version and source_topology)
                    or not _valid_placement_controls(controls)
                    or not _valid_wire_chart(controls,bool(bits&8))
                    or struct.unpack_from("<2I",data,placements+pi*PLACEMENT.size+544)!=(0,0)
                    or count!=_expected_count(bits&1,(x,y,z),sides)):
                return False
            if pi == group_rows[gi][0]:
                if gi!=next_group:
                    return False
                gfirst,gspan,seed,ticks,*motion,mode = group_rows[gi]
                if (not gspan or gfirst+gspan>pcount or not 0<ticks<=0xfffffffe or not _valid_wire_motion(motion,source_version)
                        or (source_version and (mode not in (1,2) or ticks != duration or ticks>2**24
                                                or motion[1]<=0 or motion[0]+motion[1]>1.))
                        or (not source_version and mode)):
                    return False
                next_group+=1
                group_first_rank=rank
            if gi+1!=next_group or not group_rows[gi][0]<=pi<sum(group_rows[gi][:2]):
                return False
            if source_topology != mode:
                return False
            kind, tess = bits&1, (x,y,z)
            shape = kind,tess,sides,bool(bits&2)
            topology_key = shape,source_topology
            work += 512+replay_work*count
            if topology_key!=prior_shape:
                work += 128*_expected_count(kind,tess,63 if kind else 3)
                if work>TOPOLOGY_WORK_LIMIT:
                    return False
                canonical=tuple((side,*map(_lattice_word,points)) for side,points in _topology(*shape,cache_grid=False,source_topology=source_topology))
                prior_shape=topology_key
            if work>TOPOLOGY_WORK_LIMIT or len(canonical)!=count:
                return False
            advance = _source_release_advance(mode,release_rows[rank:rank+count]) if source_version else 0.
            placement_bounds.append(_wire_sweep(controls,tess,kind,motion,duration,ticks,advance,source_version))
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
        return _valid_tree(data, tree_start, nodes, first, objects,
                           lambda r: placement_bounds[rank_rows[r][0]])
    except (ValueError,struct.error):
        return False


def _valid_tree(data, tree_start, nodes, first, objects, rank_box, *, radial=False):
    # Both BVHs use the authored preorder hierarchy. Reject an ancestry
    # that could prune its finite swept descendants.
    for i in range(nodes):
        at = tree_start+32*i
        lo0,lo1,lo2,end,hi0,hi1,hi2,leaf = struct.unpack_from("<3fI3fI",data,at)
        if leaf!=NONE:
            if leaf>=first:
                if leaf>=objects or max(map(abs,(lo0,lo1,lo2,hi0,hi1,hi2)))>DOMAIN:
                    return False
                low,high=rank_box(leaf-first)
                if not all(a<=b and c>=d for a,b,c,d in zip(
                        (lo0,lo1,lo2),low,(hi0,hi1,hi2),high,strict=True)):
                    return False
            continue
        if i+1>=end or end>nodes:
            return False
        split = struct.unpack_from("<I",data,at+44)[0]
        if not i+1<split<end or (radial and abs((split-i-1)-(end-split)) > 2):
            return False
        for child in (i+1,split):
            a,b,c,_,d,e,f,_ = struct.unpack_from("<3fI3fI",data,tree_start+32*child)
            if not (a>=lo0 and b>=lo1 and c>=lo2 and d<=hi0 and e<=hi1 and f<=hi2):
                return False
    return True
