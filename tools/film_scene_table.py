"""Immutable film scene SRV, generated offline from the typed scene.

Byte offsets, not GPU pointers. Opposite a shader permutation per instance,
only distinct procedural *field definitions* remain code. All instances,
materials, swept BVH leaves and interpolation samples are plain records.
"""
from __future__ import annotations

import math
import struct


NONE = 0xffffffff
OBJECT = struct.Struct("<3I9f7I16f")
FIELD = struct.Struct("<7f")
MATERIAL = struct.Struct("<9f")
BRANCH = struct.Struct("<3fI3fI")
KEY = struct.Struct("<I3fI")
LIGHT=struct.Struct("<8f4I")
EMITTER=struct.Struct("<4I3f2I3f4f3f2I4f")
VELOCITY=struct.Struct("<3f")
WINDOW=struct.Struct("<2I")
SHOT=struct.Struct("<4I13f4I")
RESET=struct.Struct("<I")
ACTIVITY = struct.Struct("<3I")
HEADER = struct.Struct("<30I")
RESOURCE_ID = 6
PARAMETER = "nw.buffer.init.6"
PREPARED_RESOURCE_ID = 7
PREPARED_NAME = "film_prepared"
PREPARED_CAMERA_BYTES = 64
PREPARED_OBJECT_BYTES = 96
PREPARED_LIGHT_BYTES = 32
PREPARED_LANES = 64
PARTICLE_LANES = 64
PARTICLE_AXIS_BINS = 32
PARTICLE_DISC_BYTES = 16
PARTICLE_BLOCK_BIN_BYTES = 2*PARTICLE_AXIS_BINS*2*4


def particle_groups(count,history):
    return ((count+PARTICLE_LANES-1)//PARTICLE_LANES,1,2 if history else 1) if count else None


def particle_bytes(count):
    return PARTICLE_DISC_BYTES*count+PARTICLE_BLOCK_BIN_BYTES*((count+PARTICLE_LANES-1)//PARTICLE_LANES)


def particle_count_from_blob(blob):
    """Check exact ownership for binary search of velocity IDs in FilmParticles."""
    if len(blob)<HEADER.size:
        raise ValueError("truncated NFS1 particle layout")
    h=HEADER.unpack_from(blob)
    start,emitters,velocities,count=h[14:18]
    if start+emitters*EMITTER.size>len(blob) or velocities+count*VELOCITY.size>len(blob):
        raise ValueError("invalid particle span")
    at=0
    for i in range(emitters):
        first,n=struct.unpack_from("<II",blob,start+i*EMITTER.size)
        if first!=at or not n or at+n>count:
            raise ValueError("particle velocity ownership must be contiguous")
        at+=n
    if at!=count:
        raise ValueError("particle velocity ownership must cover all velocities")
    return count


def particle_groups_from_blob(blob,history):
    return particle_groups(particle_count_from_blob(blob),history)


def prepared_layout(objects, lights, history, *, refit=True, particle_count=0):
    """Exact prepared UAV working set and dispatch shape; v1 remains readable."""
    states = 2 if history else 1
    stride = PREPARED_CAMERA_BYTES + objects*PREPARED_OBJECT_BYTES + lights*PREPARED_LIGHT_BYTES
    lanes=objects
    if refit:
        lanes=2*objects-1
        stride+=BRANCH.size*lanes+((4*objects+15)&~15)
    if particle_count:
        if not refit:
            raise ValueError("particle preparation requires refit layout")
        stride+=particle_bytes(particle_count)
    return stride*states, ((max(1,lanes,lights)+PREPARED_LANES-1)//PREPARED_LANES,1,states)


def refit_groups(objects,history):
    total=2*objects-1
    x=min(total,65535)
    if x<=0:
        raise ValueError("empty refit tree")
    return (x,(total+x-1)//x,2 if history else 1)


def prepared_layout_from_blob(blob, history, *, refit=True, particles=True):
    # The independent NFS1 validator verifies the physical table. Read only
    # after checking the complete fixed header span; no allocations from counts.
    if len(blob)<HEADER.size:
        raise ValueError("truncated NFS1 prepared layout")
    header=HEADER.unpack_from(blob)
    if refit:
        # The generated median-split topology bounds independent subtree
        # reductions by O(N log N). Check that invariant in addition to the
        # ordinary full binary tree validation. Older packages are unchanged.
        total=header[5];start=header[10]
        if not header[2] or total!=2*header[2]-1 or start+total*BRANCH.size>len(blob):
            raise ValueError("invalid refit tree span")
        for i in range(total):
            end,leaf=struct.unpack_from("<I",blob,start+i*BRANCH.size+12)[0],struct.unpack_from("<I",blob,start+i*BRANCH.size+28)[0]
            if leaf==NONE:
                if not i+2<end<=total:
                    raise ValueError("invalid refit internal node")
                split=struct.unpack_from("<I",blob,start+(i+1)*BRANCH.size+12)[0]
                if not i+1<split<end or abs((split-i-1)-(end-split))>2:
                    raise ValueError("refit tree is not median split")
    count=particle_count_from_blob(blob) if particles else 0
    return prepared_layout(header[2],header[13],history,refit=refit,particle_count=count)


def refit_groups_from_blob(blob,history):
    if len(blob)<HEADER.size:
        raise ValueError("truncated NFS1 refit layout")
    return refit_groups(HEADER.unpack_from(blob)[2],history)


def flatten(tree):
    """Preorder skip links: a miss jumps past the entire subtree."""
    rows = []
    def visit(node):
        lo, hi, children = node
        index = len(rows)
        rows.append(None)
        leaf = children if isinstance(children, int) else NONE
        if leaf == NONE:
            for child in children:
                visit(child)
        rows[index] = (*lo, len(rows), *hi, leaf)
    visit(tree)
    return rows


def swept_emitter(e):
    positions=[e.origin]+([k.value for k in e.origin_track.keys] if e.origin_track else [])
    low=tuple(min(p[i] for p in positions) for i in range(3))
    high=tuple(max(p[i] for p in positions) for i in range(3))
    center=tuple((a+b)*.5 for a,b in zip(low,high))
    life=(e.lifetime_steps-1)/120
    radius=math.dist(low,high)*.5+e.speed_max*life+.5*math.sqrt(sum(g*g for g in e.gravity))*life**2
    return (*center,radius+max(1e-5,3e-6*max(radius,*map(abs,center))))

def influence_boxes(scene):
    for light in scene.lights.values():
        positions=[light.position]+([k.value for k in light.position_track.keys] if light.position_track else [])
        # Interpolants stay between endpoints. Outward slack protects float32 quantization.
        slop=max(1e-5,max(light.range,*[abs(x) for pos in positions for x in pos])*3e-6)
        yield (tuple(min(p[k] for p in positions)-light.range-slop for k in range(3)),
               tuple(max(p[k] for p in positions)+light.range+slop for k in range(3)))

def ordered_tree(boxes):
    """Contiguous preorder subtrees preserve the original order of all light additions."""
    def visit(a,b):
        if b==a+1:return (*boxes[a],a)
        mid=(a+b)//2;l=visit(a,mid);r=visit(mid,b)
        low=tuple(min(x,y) for x,y in zip(l[0],r[0]))
        high=tuple(max(x,y) for x,y in zip(l[1],r[1]))
        return (low,high,(l,r))
    return visit(0,len(boxes)) if boxes else None


def pack(scene, recipes, bounds, geometry_ids, tree, epsilon):
    import nw13_geometry as geometry
    objects = list(scene.objects.values())
    object_ids = {obj.id: i for i, obj in enumerate(objects)}
    material_ids = {name: i for i, name in enumerate(scene.materials)}
    from nw13_render import invert_matrix
    import nw13_scene
    # Contract runs of non-animated ancestors into one inverse. Thousands of
    # static instances never rebuild sin/cos or walk their entire hierarchy
    # in the pixel path. Logical parent IDs are retained independently.
    cached={}
    for obj in objects:
        stack=[]
        cur=obj
        while cur is not None and cur.id not in cached:
            stack.append(cur); cur=scene.objects.get(cur.parent)
        for cur in reversed(stack):
            jump=object_ids.get(cur.parent,NONE)
            local=invert_matrix(cur.local_matrix(0))
            if not cur.tracks and cur.parent and not scene.objects[cur.parent].tracks:
                jump,prior=cached[cur.parent]
                local=nw13_scene.multiply_matrix(local,prior)
            cached[cur.id]=jump,local
    curves = bytearray()
    indexed = {}
    def curve(track):
        if not track:return 0,0
        if track.keys not in indexed:
            indexed[track.keys]=len(curves)//KEY.size
            for key in track.keys:
                curves.extend(KEY.pack(key.tick,*key.value,("linear","step","smoothstep").index(key.interpolation)))
        return indexed[track.keys],len(track.keys)
    rows=bytearray()
    for obj in objects:
        spans=[v for channel in ("position","rotation","scale") for v in curve(obj.tracks.get("transform."+channel))]
        rows.extend(OBJECT.pack(object_ids.get(obj.parent,NONE),geometry_ids[obj.geometry],material_ids[obj.material],
                                *obj.position,*obj.rotation,*obj.scale,*spans,cached[obj.id][0],
                                *(v for row in cached[obj.id][1] for v in row)))
    fields = bytearray()
    for name in geometry_ids:
        bound = bounds[name].expanded(4*epsilon)
        lip = geometry.field_lipschitz(recipes[name],bound)
        fields.extend(FIELD.pack(*bound.minimum,*bound.maximum,0.95/lip))
    materials = b"".join(MATERIAL.pack(*m.base_color[:3],*m.emission,m.roughness,m.metallic,m.specular)
                         for m in scene.materials.values())
    branches = b"".join(BRANCH.pack(*row) for row in flatten(tree))
    import film_effects,nw13_particles
    ems,enabled,gated=scene.film_lanes or (None,{}, {})
    lights=bytearray();emitters=bytearray();velocities=bytearray();windows=bytearray()
    def wins(spans):
        if spans is None:return 0,NONE
        at=len(windows)//WINDOW.size
        for a,b in spans:windows.extend(WINDOW.pack(a,b))
        return at,len(spans)
    for light in scene.lights.values():
        lights.extend(LIGHT.pack(*light.position,*light.color,light.intensity,light.range,*curve(light.position_track),*wins(gated.get(light.id))))
    for e in film_effects.lanes(ems):
        start=len(velocities)//VELOCITY.size
        emitters.extend(EMITTER.pack(start,e.count,e.lifetime_steps,0,*e.origin,*curve(e.origin_track),*e.gravity,
                                    e.drag,e.size_start,e.size_end,e.depth_bias,*scene.materials[e.material].base_color[:3],*wins(enabled[e.id]),*swept_emitter(e)))
        for i in range(e.count):velocities.extend(VELOCITY.pack(*nw13_particles._spawn(e,i,0).velocity))
    shots=bytearray()
    for shot in scene.shots:
        shots.extend(SHOT.pack(shot.start_tick,shot.end_tick,shot.transition_ticks,
                     ("cut","linear","smoothstep").index(shot.transition),*shot.position,*shot.target,*shot.up,
                     shot.fov_degrees,shot.aspect,shot.near,shot.far,*curve(shot.position_track),*curve(shot.target_track)))
    lighting_tree=scene.film_light_tree
    lighting=b"".join(BRANCH.pack(*row) for row in flatten(lighting_tree)) if lighting_tree else b""
    resets=b"".join(RESET.pack(t) for t in scene.film_resets)
    schedule,refs=scene.film_emitter_schedule
    activity=b"".join(ACTIVITY.pack(*row) for row in schedule)
    active_ids=b"".join(RESET.pack(index) for index in refs)
    tables = (rows,fields,materials,branches,curves,lights,emitters,velocities,windows,shots,lighting,resets,activity,active_ids)
    offsets = []
    offset = HEADER.size
    for table in tables:
        offsets.append(offset)
        offset += len(table)
    if offset > 0xffffffff:
        raise ValueError(f"film scene table requires {offset} bytes; addressable 4294967295. Split the scene.")
    return HEADER.pack(0x3153464e,1,len(objects),len(fields)//FIELD.size,len(material_ids),
                       len(branches)//BRANCH.size,len(curves)//KEY.size,*offsets[:5],
                       *[v for off,data,fmt in zip(offsets[5:],tables[5:],(LIGHT,EMITTER,VELOCITY,WINDOW,SHOT,BRANCH,RESET,ACTIVITY,RESET)) for v in (off,len(data)//fmt.size)])+b"".join(tables)


def validate(data):
    """Independent wire checks before a scene table is uploaded to the GPU."""
    if len(data)<HEADER.size:
        return False
    magic,ver,n,g,m,b,k,*sections=HEADER.unpack_from(data)
    starts=sections[:5]+sections[5::2]; extra=sections[6::2]
    if (magic,ver)!=(0x3153464e,1) or not n or not g or not m or b!=2*n-1:
        return False
    sizes=(OBJECT.size*n,FIELD.size*g,MATERIAL.size*m,BRANCH.size*b,KEY.size*k,*(fmt.size*c for fmt,c in zip((LIGHT,EMITTER,VELOCITY,WINDOW,SHOT,BRANCH,RESET,ACTIVITY,RESET),extra)))
    at=HEADER.size
    for start,size in zip(starts,sizes,strict=True):
        if start!=at: return False
        at+=size
    if at!=len(data): return False
    from array import array
    def rows(fmt,section):
        return fmt.iter_unpack(memoryview(data)[starts[section]:starts[section]+sizes[section]])
    # Prefix inversions make validation linear even for adversarial shared
    # curve spans: never re-scan the full key table for each object.
    bad_key=array("I",[0]);prior=0
    for t,x,y,z,mode in rows(KEY,4):
        if mode>2 or not all(math.isfinite(v) for v in (x,y,z)):return False
        bad_key.append(bad_key[-1]+int(t<prior));prior=t
    bad_win=array("I",[0]);prior=0
    for a,end in rows(WINDOW,8):
        if a>=end:return False
        bad_win.append(bad_win[-1]+int(a<prior));prior=end
    def valid_span(start,count,prefix):
        return start+count<len(prefix) and (count<2 or prefix[start+count]==prefix[start+1])
    def gated(start,count):return (count==NONE and start==0) or valid_span(start,count,bad_win)
    for row in rows(FIELD,1):
        if not all(math.isfinite(v) for v in row) or any(a>b for a,b in zip(row[:3],row[3:6])) or not row[6]>0:return False
    if any(not math.isfinite(v) for fmt,section in ((MATERIAL,2),(VELOCITY,7)) for row in rows(fmt,section) for v in row):return False
    parents=[];jumps=[]
    for parent,field,material,*rest in rows(OBJECT,0):
        if (parent!=NONE and parent>=n) or field>=g or material>=m or not all(math.isfinite(v) for v in rest[:9]): return False
        jump=rest[15]
        if (jump!=NONE and jump>=n) or not all(math.isfinite(v) for v in rest[16:]):return False
        spans=list(zip(rest[9:15:2],rest[10:15:2],strict=True))
        if any(not valid_span(a,c,bad_key) for a,c in spans):return False
        parents.append(parent);jumps.append(parent if any(c for _,c in spans) else jump)
    for chain in (parents,jumps):
        done=set()
        for i in range(n):
            path=set()
            while i!=NONE and i not in done:
                if i in path:return False
                path.add(i);i=chain[i]
            done.update(path)
    def tree(section,count):
        total=max(0,2*count-1)
        if sizes[section]!=BRANCH.size*total:return False
        leaves=bytearray(count);base=starts[section]
        for i,row in enumerate(rows(BRANCH,section)):
            lo=row[:3];hi=row[4:7];end=row[3];leaf=row[7]
            if not all(math.isfinite(v) for v in (*lo,*hi)) or any(a>b for a,b in zip(lo,hi)):return False
            if end<=i or end>total or (i==0 and end!=total):return False
            if leaf!=NONE:
                if leaf>=count or end!=i+1 or leaves[leaf]:return False
                leaves[leaf]=1
            else:
                if i+1>=end:return False
                split=struct.unpack_from("<I",data,base+BRANCH.size*(i+1)+12)[0]
                if split<=i+1 or split>=end or struct.unpack_from("<I",data,base+BRANCH.size*split+12)[0]!=end:return False
        return all(leaves)
    if not tree(3,n) or not tree(10,extra[0]):return False
    for row in rows(LIGHT,5):
        if not all(math.isfinite(x) for x in row[:8]) or not valid_span(*row[8:10],bad_key) or not gated(*row[-2:]):return False
    for row in rows(EMITTER,6):
        if (row[1]==0 or not row[2] or row[0]+row[1]>extra[2] or row[3]!=0 or not valid_span(row[7],row[8],bad_key)
                or not gated(*row[19:21]) or row[24]<0 or not all(math.isfinite(v) for v in (*row[4:7],*row[9:19],*row[21:]))):return False
    if not extra[4]:return False
    previous=0
    for a,end,duration,mode,*r in rows(SHOT,9):
        if a!=previous or end<=a or mode>2 or duration>end-a or not all(math.isfinite(v) for v in r[:13]) or not valid_span(*r[-4:-2],bad_key) or not valid_span(*r[-2:],bad_key):return False
        previous=end
    prev=-1
    for (tick,) in rows(RESET,11):
        if tick<=prev or tick>previous:return False
        prev=tick
    if not extra[7]:return extra[8]==0  # direct path uses authoritative windows
    # Independent sweep. Each declared interval must contribute an ID to its
    # start row. Bound even shared spans by real reference bytes before expansion.
    needed=sum(1 if v[20]==NONE else v[20] for v in rows(EMITTER,6))
    if needed>extra[8]:return False
    changes={0:[]}
    for i,v in enumerate(rows(EMITTER,6)):
        first,count=v[19:21]
        if count==NONE:
            changes[0].append((i,1))
        else:
            for j in range(first,first+count):
                a,b=WINDOW.unpack_from(data,starts[8]+8*j)
                if b>previous+1:return False
                changes.setdefault(a,[]).append((i,1));changes.setdefault(b,[]).append((i,-1))
    if len(changes)!=extra[7]:return False
    live=bytearray(extra[1]);active=0;at=0
    for expected,(tick,first,count) in zip(sorted(changes),rows(ACTIVITY,12),strict=True):
        if tick!=expected or first!=at or first+count>extra[8]:return False
        for i,delta in changes[tick]:
            live[i]+=delta;active+=delta
        if count!=active:return False
        at+=count;prev_id=-1
        for i in range(first,at):
            index=RESET.unpack_from(data,starts[13]+4*i)[0]
            if not prev_id<index<extra[1] or not live[index]:return False
            prev_id=index
    if at!=extra[8]:return False
    return True
