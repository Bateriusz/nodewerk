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


def prepared_layout(objects, lights, history, *, refit=True, particle_count=0, fracture_count=0, ribbon_count=0):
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
    if fracture_count:
        from film_quad_wire import PREPARED_RANK_BYTES, PREPARED_TAIL_BYTES
        if not refit or history or particle_count:
            raise ValueError("quad fracture preparation requires one ordinary refit state")
        stride+=PREPARED_RANK_BYTES*fracture_count+PREPARED_TAIL_BYTES
    if ribbon_count:
        from film_ribbon_wire import PREPARED_LINE_BYTES
        if not refit or history or particle_count:
            raise ValueError("ordered ribbon preparation requires one ordinary refit state")
        stride+=ribbon_count*PREPARED_LINE_BYTES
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
    from film_quad_wire import SCENE_VERSION, SOURCE_MAGIC, SOURCE_VERSION, span
    from film_ribbon_wire import SCENE_VERSION as RIBBON_VERSION, layout
    at=header[28]+4*header[29]
    fracture_count=ribbon_count=0
    if header[1]==SCENE_VERSION:
        fracture_count=span(blob,at,header[2])[2]
    elif header[1]==RIBBON_VERSION:
        first,end,_,_,ribbon_count=layout(blob,at)
        if first!=end:
            if end-first<8 or struct.unpack_from("<2I",blob,first)!=(SOURCE_MAGIC,SOURCE_VERSION):
                raise ValueError("ordered ribbon bank requires NQF2 fracture when sharing its extension")
            fracture_count=span(memoryview(blob)[:end],first,header[2])[2]
    return prepared_layout(header[2],header[13],history,refit=refit,particle_count=count,
                           fracture_count=fracture_count,ribbon_count=ribbon_count)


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
        profile=scene.film_source_point_lights
        if profile is not None:
            positions.extend(profile.endpoints(light))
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


_UNUSED_TRACKED_INVERSE = (
    (1.0, 0.0, 0.0, 0.0),
    (0.0, 1.0, 0.0, 0.0),
    (0.0, 0.0, 1.0, 0.0),
    (0.0, 0.0, 0.0, 1.0),
)


def _object_records(objects, object_ids, material_ids, geometry_ids, scene, *, portable=False):
    from nw13_render import invert_matrix
    import nw13_scene
    # Isolated world-static rows share the packed inverse used by their
    # swept leaf. Rows in animated chains keep their live parent jumps.
    world={}
    if portable:
        import film_wire_transform
        world=film_wire_transform.cached(scene)
    cached={}
    for obj in objects:
        stack=[]
        cur=obj
        while cur is not None and cur.id not in cached:
            stack.append(cur); cur=scene.objects.get(cur.parent)
        for cur in reversed(stack):
            if cur.id in world:
                cached[cur.id]=NONE,world[cur.id]
                continue
            jump=object_ids.get(cur.parent,NONE)
            if portable and cur.tracks:
                # frameAt takes the authored TRS + logical-parent branch
                # whenever any key span is nonempty. Neither a static
                # descendant fold nor the affine proof reads this inverse
                # slot for a tracked row. Keep its ABI storage finite and
                # deterministic, without a host-libm calculation no reader
                # uses. Preserve the logical parent and historical writer.
                cached[cur.id]=jump,_UNUSED_TRACKED_INVERSE
                continue
            if portable and cur.parent and scene.objects[cur.parent].tracks:
                # The parent moves at runtime, so this cache ends at the local
                # TRS. Keep binary64 for folds by untracked descendants. Only
                # OBJECT.pack rounds the resulting block to binary32.
                precise = film_wire_transform.inverse_local(*cur.local_components(0))
                local = tuple(tuple(float(v) if v != 0 else 0.0 for v in row) for row in precise)
            else:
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
    return rows,curves,curve


def validate_authored_transforms(scene,cpu_check, *, portable=False, material_instances=(), receiver_instances=()):
    """Check the very same binary32 table the production shader will traverse."""
    from film_affine_wire import transform_failure
    objects=list(scene.objects.values())
    ids={o.id:i for i,o in enumerate(objects)}
    # Transform records are independent of material/field table contents.
    fields={o.geometry:0 for o in objects};materials={o.material:0 for o in objects}
    rows,keys,_=_object_records(objects,ids,materials,fields,scene,portable=portable)
    failure=transform_failure(len(objects),len(keys)//KEY.size,
        lambda i:OBJECT.unpack_from(rows,i*OBJECT.size),lambda i:KEY.unpack_from(keys,i*KEY.size),
        scene.duration_ticks,{ids[o] for o in cpu_check})
    if failure:
        index,tick,reason=failure
        raise ValueError(f"film object {objects[index].id} at tick {tick}: {reason} not safe for binary32 ray or offset; normalize scene units or separate the controls")
    if scene.film_finite_patches:
        from film_finite_patches import certify_packed
        certify_packed(scene.film_finite_patches,objects,
            lambda i:OBJECT.unpack_from(rows,i*OBJECT.size),lambda i:KEY.unpack_from(keys,i*KEY.size))
    if material_instances or receiver_instances:
        packed={}
        for identifier in (*material_instances,*receiver_instances):
            record=OBJECT.unpack_from(rows,ids[identifier]*OBJECT.size)
            if record[-17]!=NONE:
                feature = "finite_receivers" if identifier in receiver_instances else "solid_surface"
                raise ValueError(f"{feature} instance {identifier!r}: prepared inverse is not a single packed static transform")
            flat=record[-16:]
            packed[identifier]=tuple(flat[i:i+4] for i in range(0,16,4))
        return packed


def pack(scene, recipes, bounds, geometry_ids, tree, epsilon, *, portable=False):
    import nw13_geometry as geometry
    objects = list(scene.objects.values())
    object_ids = {obj.id: i for i, obj in enumerate(objects)}
    material_ids = {name: i for i, name in enumerate(scene.materials)}
    rows, curves, curve = _object_records(objects, object_ids, material_ids, geometry_ids, scene, portable=portable)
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
    from film_heightfield import pack_scalar_map_tail
    from film_partition import pack_table
    surfaces=getattr(scene,"film_surfaces",None)
    partition=surfaces.get("partition") if surfaces else None
    maps=pack_scalar_map_tail(surfaces,directory=partition is not None)
    media=scene.film_media
    tail=media.wire() if media else maps+(pack_table(partition) if partition else b"")
    fracture=scene.film_quad_fracture
    ribbons=scene.film_ordered_ribbons
    if fracture:
        if tail:
            raise ValueError("quad fracture must own the complete NFS extension")
        tail=fracture.wire()
    if ribbons:
        if tail and not fracture:
            raise ValueError("ordered ribbons may only share their NFS extension with ordered fracture")
        tail=ribbons.wire(tail)
    offset+=len(tail)
    if offset > 0xffffffff:
        raise ValueError(f"film scene table requires {offset} bytes; addressable 4294967295. Split the scene.")
    return HEADER.pack(0x3153464e,6 if ribbons else 5 if fracture else 4 if media else 3 if partition else 2 if maps else 1,len(objects),len(fields)//FIELD.size,len(material_ids),
                       len(branches)//BRANCH.size,len(curves)//KEY.size,*offsets[:5],
                       *[v for off,data,fmt in zip(offsets[5:],tables[5:],(LIGHT,EMITTER,VELOCITY,WINDOW,SHOT,BRANCH,RESET,ACTIVITY,RESET)) for v in (off,len(data)//fmt.size)])+b"".join(tables)+tail


def _blend_track_segment(pose, slot, tick, key):
    # Return the actual trackAt expression and the last integer tick at
    # which the expression is valid. The blend can read a *previous* shot
    # beyond its own end, so use key clamps rather than the shot interval.
    return _track_segment(tuple(pose[slot*3:slot*3+3]), *pose[13+slot*2:15+slot*2], tick, key)


def _track_segment(base, first, count, tick, key):
    if not count:
        return (0,base),NONE
    start,stop=key(first),key(first+count-1)
    if tick<=start[0]:
        return (0,start[1:4]),start[0]
    if tick>=stop[0]:
        return (0,stop[1:4]),NONE
    lo,hi=first+1,first+count-1
    while lo<hi:
        mid=(lo+hi)//2
        if key(mid)[0]<tick:lo=mid+1
        else:hi=mid
    left,right=key(lo-1),key(lo)
    limit=min(right[0],stop[0]-1)
    if right[4]==1 or left[1:4]==right[1:4]:
        return (0,left[1:4]),limit
    return (right[4]+1,left[1:4],right[1:4],left[0],right[0]),limit


def _blend_segment_ranges(segment,a,b):
    from film_wire_numeric import allow_input_ftz, shader_alpha_bounds, shader_lerp_values
    if not segment[0]:
        return [allow_input_ftz(v) for v in segment[1]]
    mode,left,right,first,last=segment
    weights=shader_alpha_bounds(first,last,a,b,mode==3)
    result=[]
    for x,y in zip(left,right,strict=True):
        values=shader_lerp_values(x,y,weights)
        result.append((min(values),max(values)))
    return result


def _blend_axis_expression(segment,axis):
    if not segment[0] or segment[1][axis]==segment[2][axis]:
        return (0,segment[1][axis])
    return (segment[0],segment[1][axis],segment[2][axis],segment[3],segment[4])


def _segment_forward(eye, target, ranges, a, b):
    """Bound target-eye without inventing motion between synchronized tracks."""
    from film_wire_numeric import FLOAT32_NORMAL_MIN as normal, _lerp_error, fp32, minus, shader_alpha_bounds
    result=[]
    for axis,(e,t) in enumerate(zip(*ranges,strict=True)):
        x=_blend_axis_expression(eye,axis)
        y=_blend_axis_expression(target,axis)
        if x==y:
            result.append((0.,0.))
            continue
        lo,hi=minus(t,e)
        if x[0] and x[0]==y[0] and x[3:]==y[3:]:
            x0,x1=x[1:3];y0,y1=y[1:3]
            dx,dy=fp32(x1-x0),fp32(y1-y0)
            if not any(0<abs(v)<normal for v in (x0,x1,y0,y1,dx,dy)):
                weights=shader_alpha_bounds(*x[3:],a,b,x[0]==3)
                # Same interpolation clock, but independently rounded coordinates.
                rel=[(y0-x0)+(dy-dx)*w for w in weights]
                error=_lerp_error(x0,dx,weights)+_lerp_error(y0,dy,weights)
                lo=max(lo,min(rel)-error);hi=min(hi,max(rel)+error)
        result.append((lo,hi))
    return result


def _camera_wire_safe(previous, current, tick, end, duration, mode, key, budget):
    """Certify the basis actually read by trackAt/cameraAt at every integer tick.

    Walk indexed curve segments, splitting an interval only for an inconclusive
    bound. Never expand duration or multiply the cost by aliased track lengths.
    'end' is inclusive; the transition is half-open.
    """
    from film_wire_numeric import (_blend_error, _lerp_corners, allow_input_ftz,
                                   lerp_overflow, shader_alpha_bounds, valid_forward)

    start=tick
    transition=start+duration if previous is not None and mode else start
    while tick<=end:
        blending=tick<transition
        poses=(previous,current) if blending else (current,)
        rows=[_blend_track_segment(pose,slot,tick,key) for pose in poses for slot in (0,1)]
        limit=min(transition-1 if blending else end,end,*(last for _,last in rows))
        segments=[segment for segment,_ in rows]
        up=[allow_input_ftz(v) for v in current[6:9]]
        todo=[(tick,limit)]
        while todo:
            a,b=todo.pop()
            budget-=1
            if budget<0:return None
            try:
                ranges=[_blend_segment_ranges(seg,a,b) for seg in segments]
                forwards=[_segment_forward(*segments[i:i+2],ranges[i:i+2],a,b)
                          for i in range(0,len(segments),2)]
                safe=True
                if blending:
                    # cameraAt reads both tracks but normalizes only the
                    # resulting eye/target with the current shot's up vector.
                    weights=shader_alpha_bounds(start,transition,a,b,mode==2)
                    blended=[]
                    for axis in range(3):
                        expr=[_blend_axis_expression(seg,axis) for seg in segments]
                        er=[r[axis] for r in ranges]
                        error=0.
                        # Each position lerp executes even if the relative channel
                        # would cancel: nonfinite minus nonfinite is never zero.
                        for j in (0,1):
                            old,new=er[j],er[2+j]
                            if expr[j]==expr[j+2]:continue
                            if any(lerp_overflow(x,y,weights[1]) for x in old for y in new):
                                safe=False
                                break
                            error+=_blend_error(old,new,weights)
                        if not safe:break
                        if weights[1]==0. or (expr[0]==expr[2] and expr[1]==expr[3]):
                            blended.append(forwards[0][axis])
                        elif expr[0]==expr[1] and expr[2]==expr[3]:
                            blended.append((0.,0.))
                        else:
                            rel=_lerp_corners(forwards[0][axis],forwards[1][axis],weights)
                            blended.append((min(rel)-error,max(rel)+error))
                    safe=safe and valid_forward(blended,up)
                else:
                    safe=valid_forward(forwards[0],up)
            except (OverflowError,struct.error):
                safe=False
            if safe:continue
            if a==b:return None
            middle=(a+b)//2
            todo.extend(((middle+1,b),(a,middle)))
        tick=limit+1
    return budget


def validate(data):
    """Independent wire checks before a scene table is uploaded to the GPU."""
    if len(data)<HEADER.size:
        return False
    magic,ver,n,g,m,b,k,*sections=HEADER.unpack_from(data)
    starts=sections[:5]+sections[5::2]; extra=sections[6::2]
    if magic!=0x3153464e or ver not in (1,2,3,4,5,6) or not n or not g or not m or b!=2*n-1:
        return False
    sizes=(OBJECT.size*n,FIELD.size*g,MATERIAL.size*m,BRANCH.size*b,KEY.size*k,*(fmt.size*c for fmt,c in zip((LIGHT,EMITTER,VELOCITY,WINDOW,SHOT,BRANCH,RESET,ACTIVITY,RESET),extra)))
    at=HEADER.size
    for start,size in zip(starts,sizes,strict=True):
        if start!=at: return False
        at+=size
    if ver==1:
        if at!=len(data): return False
    elif ver==5:
        from film_quad_wire import valid_tail
        if not valid_tail(data,at,n,m,starts[0],starts[3],b,extra,starts[9]): return False
    elif ver==6:
        import film_ribbon_wire as ribbons
        if not ribbons.valid_tail(data,at,extra): return False
        first,end,*_=ribbons.layout(data,at)
        if first!=end:
            from film_quad_wire import SOURCE_MAGIC,SOURCE_VERSION,valid_tail
            if end-first<8 or struct.unpack_from("<2I",data,first)!=(SOURCE_MAGIC,SOURCE_VERSION): return False
            if not valid_tail(memoryview(data)[:end],first,n,m,starts[0],starts[3],b,extra,starts[9]): return False
    elif ver==4:
        from film_media_wire import valid_tail
        if not valid_tail(data,at): return False
    else:
        from film_heightfield import scalar_map_end
        end=scalar_map_end(data,at,allow_empty=ver==3)
        if end is None: return False
        if ver==2:
            if end!=len(data): return False
        else:
            from film_partition import valid_table
            if not valid_table(data,end): return False
    from array import array
    def rows(fmt,section):
        return fmt.iter_unpack(memoryview(data)[starts[section]:starts[section]+sizes[section]])
    # Prefix inversions make validation linear even for adversarial shared
    # curve spans: never re-scan the full key table for each object.
    from film_wire_numeric import (MAX_LINEAR_NORM, TRANSFORM_PIVOT_EPSILON, lerp_overflow,
                                   scale_segment_bounds, usable_scale, valid_lens)
    bad_key=array("I",[0]);bad_scale=array("I",[0]);prior=0;previous_controls=None
    bad_inner_scale = array("I", [0])
    bad_final_scale = bytearray()  # terminal key is selected directly, not via a final lerp
    for t,x,y,z,mode in rows(KEY,4):
        controls=(x,y,z)
        if mode>2 or not all(math.isfinite(v) for v in controls):return False
        bad_lerp=(previous_controls is not None and t>prior and mode!=1
                  and any(lerp_overflow(a,b) for a,b in zip(previous_controls,controls,strict=True)))
        bad_key.append(bad_key[-1]+int(t<prior or bad_lerp))
        inner_bad = final_bad = False
        if previous_controls is not None and t>prior and mode!=1:
            for a,b in zip(previous_controls, controls, strict=True):
                if a==b or not (a>0 and b>0 and usable_scale(a) and usable_scale(b)):
                    continue  # invalid key operands are rejected by the separate key prefix
                # Skip arithmetic for ordinary scales far from either bound.
                pad = 32*2.0**-24*max(a,b)
                if min(a,b)-pad>TRANSFORM_PIVOT_EPSILON and max(a,b)+pad<=MAX_LINEAR_NORM:
                    continue
                def unsafe(last):
                    lo,hi=scale_segment_bounds(a,b,t-prior,last,mode==2)
                    return lo<=TRANSFORM_PIVOT_EPSILON or hi>MAX_LINEAR_NORM
                if unsafe(t-prior):
                    inner_bad = True
                    final_bad |= unsafe(t-prior-1)
        bad_inner_scale.append(bad_inner_scale[-1]+inner_bad)
        bad_final_scale.append(final_bad)
        prior=t;previous_controls=controls
        bad_scale.append(bad_scale[-1]+int(not all(v>0 and usable_scale(v) for v in controls)))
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
        first,count=spans[2]
        if (count and bad_scale[first+count]!=bad_scale[first]) or (
                not count and not all(map(usable_scale,rest[6:9]))):return False
        if count>1 and (bad_inner_scale[first+count-1] != bad_inner_scale[first+1]
                        or bad_final_scale[first+count-1]):
            return False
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
    # At most 32 bisection levels in the uint32 time domain. Bound any
    # ambiguous adaptive proof by the actual key and shot records, not by
    # the authoring duration or by the product of aliased spans.
    blend_budget=64*(k+extra[4])
    def key(index):
        return KEY.unpack_from(data,starts[4]+index*KEY.size)
    previous=0;previous_pose=None
    for i,(a,end,duration,mode,*r) in enumerate(rows(SHOT,9)):
        if a!=previous or end<=a or mode>2 or duration>end-a or not all(math.isfinite(v) for v in r[:13]) or not valid_span(*r[-4:-2],bad_key) or not valid_span(*r[-2:],bad_key):return False
        if not valid_lens(*r[9:13]):return False
        blend_budget=_camera_wire_safe(previous_pose,r,a,end-int(i+1<extra[4]),duration,mode,key,blend_budget)
        if blend_budget is None:return False
        previous=end;previous_pose=r
    from film_affine_wire import transform_failure
    if transform_failure(n,k,lambda i:OBJECT.unpack_from(data,starts[0]+OBJECT.size*i),key,previous):
        return False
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
