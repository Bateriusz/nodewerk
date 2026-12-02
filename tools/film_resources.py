"""Production dispatch admission. These budgets describe work, not FPS."""
import math
from collections import defaultdict
from itertools import product
import film_atmosphere
import film_bloom
import film_ray_intervals
import film_surface_mask
import film_front_panel
import nwp_package as nwp

# Common SM6 group shared limit (D3D12_CS_TGSM_REGISTER_COUNT*4).
TGSM = 32768
# Optional LDS working-set target, not a scene admission ceiling. Leave room
# for multiple resident groups; actual occupancy depends on registers/device.
# A scene that does not fit reads the complete globally prepared records.
GROUP_CACHE_TARGET = 8192
MAX_GROUPS = 65535

def group_cache_plan(radius, object_count, light_count, largest_emitter,
                     frame_setup_work, candidate_work, *, mask_diagnostic=False):
    tile_slots = (8 + 2 * radius) ** 2
    shared = tile_slots * ((20 if largest_emitter else 16) + 4*mask_diagnostic)
    # Each lane owns its tile and coverage slots; no shared append list.
    # Conservative aligned record sizes, including optional shared state.
    plan = {"cache_camera": False, "cache_frames": False, "cache_bvh": False,
            "direct_lights": light_count <= 2, "cache_lights": False,
            "particle_chunk": 64, "group_shared_bytes": shared}
    def reserve(key, size):
        if plan["group_shared_bytes"] + size <= min(TGSM, GROUP_CACHE_TARGET):
            plan[key] = True
            plan["group_shared_bytes"] += size
    reserve("cache_camera", 64)
    # Do not eagerly evaluate distant/deep animated hierarchies when the
    # conservative per-group live candidate work is cheaper.
    if frame_setup_work <= 64 * candidate_work:
        reserve("cache_frames", object_count * 128)
        if plan["cache_frames"]:
            reserve("cache_bvh", (2 * object_count - 1) * 32)
    if 0 < light_count <= 2:
        reserve("cache_lights", light_count * 48)
    # The globally indexed renderer iterates 64-ID mask blocks. The block
    # granularity is not a total or per-bin capacity limit.
    return plan
# A bounded worst candidate/pixel watchdog policy, not a device throughput fact.
# Explicitly configurable per production; the immutable package separately
# validates buffer dimensions and the native player queries its allocation.
DEFAULT = {"max_surface_bytes": nwp.MAX_BUFFER_BYTES,
           "max_scene_bytes": nwp.MAX_BLOB_BYTES,
           "max_acceleration_bytes": 64*1024**2,
           "max_particle_projections": 512*1024**2,
           "max_particle_coverage_tests": 8*1024**3,
           "max_particle_binning_tests": 512*1024**2,
           "max_emitter_schedule_tests": 64*1024**2,
           "max_pixel_iterations": 4*1024*1024,
           "max_dispatch_samples": 64*1024*1024}

def policy(rendering):
    options=rendering.get("resource_budget",{})
    if not isinstance(options,dict) or set(options)-DEFAULT.keys():
        raise ValueError("unknown film resource_budget option")
    result=DEFAULT|options
    for key,value in result.items():
        if type(value) is not int or not 1<=value<=2**63-1:raise ValueError(f"{key} must be a positive signed-64-bit budget")
    return result

def require(name,needed,available,remedy):
    if needed>available:
        raise ValueError(f"film {name}: requires {needed}, available {available}; {remedy}")

def cohort(leaf_boxes,weights,distance):
    """Conservative spatial cohort for *any* ray segment <= distance.
    For boxes of side <= D, centers of any two intersected boxes differ
    by <= 2D in each axis. Larger boxes always count. No O(N^2) pair scan.
    """
    boxes=list(leaf_boxes);weights=list(weights)
    # For any hit, the midpoint of the finite ray segment lies inside the
    # expanded leaf interval on each axis. Each 1D maximum overlap is an
    # independent conservative upper bound, including very large boxes.
    axial=sum(weights)
    for axis in range(3):
        events=[]
        for (lo,hi),w in zip(boxes,weights,strict=True):
            events.extend(((lo[axis]-distance/2,0,w),(hi[axis]+distance/2,1,-w)))
        peak=now=0
        for _,_,delta in sorted(events):
            now+=delta;peak=max(peak,now)
        axial=min(axial,peak)
    if not distance:return axial
    cells=defaultdict(int)
    always=0
    for (lo,hi),weight in zip(boxes,weights,strict=True):
        if any(b-a>distance for a,b in zip(lo,hi)):
            always+=weight
        else:
            cells[tuple(math.floor((a+b)*.5/distance) for a,b in zip(lo,hi))]+=weight
    if len(cells)<2:return axial
    offsets=list(product(range(-2,3),repeat=3))
    return min(axial,always+max(sum(cells.get((x+a,y+b,z+c),0) for a,b,c in offsets) for x,y,z in cells))

def tested_nodes(tree,distance):
    if tree is None:return 0
    # A ray tests the root and both children of each INTERSECTED internal
    # node. Counting only a conservative spatial cohort of the internals is
    # tighter than charging two tests per authored instance for every pixel.
    boxes=[];stack=[tree]
    while stack:
        lo,hi,children=stack.pop()
        if not isinstance(children,int):
            boxes.append((lo,hi));stack.extend(children)
    return 1+2*cohort(boxes,(1 for _ in boxes),distance)

def track_work(track):
    # Endpoint tests plus a conservative ceil(log2(N)) lower-bound search.
    return 2+(len(track.keys)-1).bit_length() if track else 0


def frame_work(scene):
    """Exact contracted frame counts + upper-bound authored key probes.

    Matches NFS1 offline static-run compression and frameAt's immediate-parent
    jump for animated objects. Evaluate every logical parent once, in O(N).
    """
    costs={}; after_static={}
    for obj in scene.objects.values():
        chain=[]; current=obj
        while current is not None and current.id not in costs:
            chain.append(current);current=scene.objects.get(current.parent)
        for current in reversed(chain):
            parent=scene.objects.get(current.parent)
            if current.tracks:
                upstream=costs.get(current.parent,0)
                costs[current.id]=1+sum(track_work(t) for t in current.tracks.values())+upstream
            else:
                ancestor=after_static[parent.id] if parent and not parent.tracks else current.parent
                after_static[current.id]=ancestor
                costs[current.id]=1+costs.get(ancestor,0)
    return costs


def admit(dispatch,scene,recipes,bounds,rendering,emitter,effects,history,report,box_generator):
    policy_=policy(rendering)
    require("RGBA32F raster bytes",dispatch.width*dispatch.height*16,min(policy_["max_surface_bytes"],nwp.MAX_BUFFER_BYTES),
            "reduce the actual raster or select a backend/resource budget that holds the surface")
    radius=effects.get("bloom",{}).get("radius",0)
    fields={}
    # graph_geometry returns unique definitions in child-before-parent order.
    for key,r in recipes.items():
        factor=math.prod(r["parameters"]["counts"]) if r["operator"]=="nw.geom.repeat" else 1
        if r["operator"]=="nw.geom.repeat" and r["children"][0]["operator"] in {"nw.geom.box","nw.geom.sphere"}:factor=1
        fields[key]=(32 if r["operator"]=="nw.geom.displace" else 1)+factor*sum(fields[c["id"]] for c in r["children"])
    objects=list(scene.objects.values())
    boxes=list(box_generator(scene,bounds,rendering["epsilon"]))
    # A shadow ray can be longer than a primary ray. Charge its real finite light range.
    reach=max([rendering["max_distance"],*([l.range for l in scene.lights.values()] if rendering["shadows"] else [])])
    field_weight=cohort(boxes,(fields[o.geometry] for o in objects),reach)
    masks=[scene.materials[o.material].surface_mask for o in objects]
    live_mask_ids={o.material for o,m in zip(objects,masks,strict=True) if m}
    mask_select=2+len(live_mask_ids)
    motion_cache=scene.film_motion_cache
    mask_cost=lambda m:film_surface_mask.contact_work(m,motion_cache)
    if live_mask_ids:
        mask_work=cohort(boxes,(mask_cost(m)+mask_select if m else 0 for m in masks),reach)
        mask_lookup=cohort(boxes,(mask_select for _ in boxes),reach)
    else:
        mask_work=mask_lookup=0
    import film_effects
    batch,enabled,lights=scene.film_lanes
    emitters=film_effects.lanes(batch)
    active_lights=film_effects.peak((1,lights.get(key)) for key in scene.lights)
    active_particles=film_effects.peak((e.count,enabled[e.id]) for e in emitters)
    passes=report["max_scene_passes"]
    from film_scene_table import particle_groups,particle_bytes,PARTICLE_AXIS_BINS
    total_particles=sum(e.count for e in emitters)
    particle_grid=particle_groups(total_particles,bool(history))
    projections=passes*active_particles
    coverage=passes*report["tile_slots_per_pass"]*active_particles
    # Each authored velocity slot performs eligibility/ownership lookup once
    # per state. Only active slots evaluate trajectories and write bin bits.
    eligibility=passes*sum(e.count*(1+len(emitters).bit_length()+len(enabled[e.id] or ()).bit_length())
                           for e in emitters)
    # Every dispatched block gathers 128 words from 32 lanes, even if
    # all authored slots are inactive. Account for eligibility and writes.
    membership_tests=passes*((total_particles+63)//64)*128*32
    bin_writes=passes*((total_particles+63)//64)*128
    binning_work=eligibility+membership_tests+bin_writes+passes*total_particles
    require("particle global binning work",binning_work,policy_["max_particle_binning_tests"],
            "reduce authored particle slots or select a measured max_particle_binning_tests budget")
    # A bin block can straddle two emitters; charge both boundary blocks.
    at=0;block_weights=[]
    for e in emitters:
        blocks=(at+e.count-1)//64-at//64+1
        block_weights.append((blocks,enabled[e.id]));at+=e.count
    live_blocks=film_effects.peak(block_weights)
    max_axis_reads=sum(min(PARTICLE_AXIS_BINS,2+math.ceil((8+2*radius+2)*PARTICLE_AXIS_BINS/n))
                       for n in (dispatch.width,dispatch.height))
    bin_reads=passes*math.prod(report["dispatch_groups"])*live_blocks*max_axis_reads
    if particle_grid:
        require("particle dispatch groups",max(particle_grid),MAX_GROUPS,
                "partition particle working sets across dispatches")
    require("particle projections",projections,policy_["max_particle_projections"],"stagger cue lanes, split emitters, or select a measured projection budget")
    require("particle coverage candidates",coverage,policy_["max_particle_coverage_tests"],"reduce active sprite overlap, tile halo, or select a measured coverage budget")
    rays=(1+rendering["reflection_bounces"])*(1+(active_lights if rendering["shadows"] else 0))
    nodes=tested_nodes(scene.film_tree,reach)
    light_nodes=tested_nodes(scene.film_light_tree,0)
    # Keep the former candidate/normal reconstruction envelope conservative;
    # the production renderer now reads prepared records instead.
    cost=frame_work(scene)
    frame_cohort=cohort(boxes,(cost[o.id] for o in objects),reach)
    frame_limit=max(cost.values())
    cache=group_cache_plan(radius,len(objects),len(scene.lights),
                           max((e.count for e in emitters),default=0),
                           sum(cost.values()),frame_cohort,mask_diagnostic=bool(live_mask_ids))
    motion_bytes=film_surface_mask.CENTER_SLOT_BYTES*len(motion_cache)
    motion_work=film_surface_mask.motion_prepare_work(motion_cache,math.prod(dispatch.thread_group))
    cache["group_shared_bytes"]+=motion_bytes
    require("group shared bytes",cache["group_shared_bytes"],TGSM,
            "reduce bloom halo/active tile particles or split the pass")
    if motion_cache:
        cache.update(film_mask_center_slots=len(motion_cache),film_mask_center_group_bytes=motion_bytes,
                     film_mask_center_setup_work_per_group=motion_work)
    # Keep the existing per-ray work envelope conservative even when frames
    # are cached. Charge the real eager group setup separately.
    # The cache now contains loads of already resolved records. All world
    # transforms are evaluated once per prepared tick, never per tile/ray.
    frame_setup=0
    from film_scene_table import prepared_layout,refit_groups
    prepared_bytes,prepared_groups=prepared_layout(len(objects),len(scene.lights),bool(history),
                                                   particle_count=total_particles)
    refit_grid=refit_groups(len(objects),bool(history))
    # Count actual internal subtree scans, including original leaf slots.
    # The authored median-split tree bounds this sum by O(N log N).
    from film_scene_table import flatten,NONE
    refit_visits=sum(row[3]-index-1 for index,row in enumerate(flatten(scene.film_tree)) if row[7]==NONE)
    require("refit dispatch groups",max(refit_grid),MAX_GROUPS,
            "partition scene working sets across dispatches")
    require("prepared scene bytes",prepared_bytes,nwp.MAX_BUFFER_BYTES,
            "partition scene working sets or select a backend with larger buffers")
    require("prepared dispatch groups",max(prepared_groups),MAX_GROUPS,
            "partition scene working sets across dispatches")
    # A direct light scan visits every authored light, including inactive ones.
    from film_scene_table import influence_boxes
    light_costs=[track_work(l.position_track)+len(lights.get(l.id,())).bit_length()
                 for l in scene.lights.values()]
    if cache["direct_lights"]:
        light_nodes=len(scene.lights)
        light_work=sum(light_costs)
    else:
        light_work=cohort(influence_boxes(scene),light_costs,0)
    shot_cost=[track_work(sh.position_track)+track_work(sh.target_track) for sh in scene.shots]
    camera_work=(len(scene.shots)-1).bit_length()+max(
        c+(shot_cost[i-1] if i and scene.shots[i].transition!="cut" and scene.shots[i].transition_ticks else 0)
        for i,c in enumerate(shot_cost))
    history_work=(2*camera_work+len(scene.film_resets).bit_length()+1) if history and history.weight>0 else 0

    # This branch reads named prepared lights directly, even if they are
    # outside the ordinary light BVH or inactive. It replaces the regular
    # light path for its material; retaining the old charge is conservative.
    lobe_work=report.get("diffuse_lobe_hit_work",0)
    steps=rendering["samples"]*(rays*(field_weight*(rendering["max_steps"]+6)+nodes+frame_cohort+frame_limit)
                               +(1+rendering["reflection_bounces"])*(light_nodes+light_work+lobe_work)+camera_work)
    analytic=scene.film_analytic_plans
    analytic_work=cohort(boxes,(
        analytic[o.geometry].work+2*analytic[o.geometry].intervals*(mask_cost(m)+mask_select)
        if m and o.geometry in analytic else 0 for o,m in zip(objects,masks,strict=True)),reach)
    envelopes=scene.film_mask_envelopes
    envelope_work=cohort(boxes,((envelopes[o.geometry].work+64*rendering["max_steps"]*bool(envelopes[o.geometry].amplitude))
                         if m and o.geometry in envelopes else 0
                         for o,m in zip(objects,masks,strict=True)),reach)
    interval_proof_work=cohort(boxes,(
        (film_ray_intervals.CELL_LIMIT*280+film_ray_intervals.VISIT_LIMIT*
         (2*mask_cost(m)+16*len(envelopes[o.geometry].leaf.transforms))+
         film_ray_intervals.BRACKET_PROBES*(2*mask_cost(m)+32*len(envelopes[o.geometry].leaf.transforms)))
        if m and m.mode in ("linear","repeat") and o.geometry in envelopes and film_ray_intervals.eligible(envelopes[o.geometry])
        else 0 for o,m in zip(objects,masks,strict=True)),reach)
    steps += rendering["samples"]*rays*(analytic_work+envelope_work+interval_proof_work)
    if mask_work:
        # A mask can be sampled at every ray step, plus once for tint on
        # accepted shading hits. Charge the bound, never expected sparsity.
        steps += rendering["samples"]*(mask_work*(rays*rendering["max_steps"]+1+rendering["reflection_bounces"])
                                       +rays*mask_lookup)
    panel_constants=0
    panel_report={}
    panels=scene.film_front_panels
    if panels:
        # The real branch runs on every visited candidate, shading normal,
        # and once in each refit leaf; a compiler switch may be linear.
        select=2+len(panels)
        selects=cohort(boxes,(select for _ in boxes),reach)
        proof=cohort(boxes,(
            film_front_panel.INTERSECTION_WORK+film_front_panel.MASK_CLASSIFICATION_WORK+mask_select+
            film_front_panel.MASK_SOURCE_WORK*len(m.sources) if o.id in panels else 0
            for o,m in zip(objects,masks,strict=True)),reach)
        refit_selects=len(objects)*select
        panel_steps=rendering["samples"]*(
            rays*(selects+proof)+(1+rendering["reflection_bounces"])*select)+refit_selects
        steps+=panel_steps
        panel_constants=len(panels)*film_front_panel.CONSTANT_BYTES
        panel_report={"analytic_panel_records":len(panels),"analytic_panel_constant_bytes":panel_constants,
                      "analytic_panel_work_per_pixel":panel_steps}
    # Admission is per output pixel per pass. The dispatched compositor is a
    # separate pass and reads the camera at both current and predecessor time.
    optics=scene.film_shot_atmosphere
    select_work,fog_work,transfer_work,optics_bytes=film_atmosphere.costs(optics)
    optics_work=select_work+rendering["samples"]*fog_work+transfer_work
    extra_post={}
    if configured:=film_bloom.selected(optics):
        layout=film_bloom.Layout(dispatch.width,dispatch.height)
        extra_post=layout.report(configured)
        require("colored-bloom RGBA32F and scratch bytes",layout.allocation_bytes,
                min(policy_["max_surface_bytes"],nwp.MAX_BUFFER_BYTES),
                "reduce the actual raster without changing the existing admitted bound")
    post_bytes=extra_post.get("colored_bloom_constant_bytes",0)
    steps=max(steps+motion_work+optics_work+extra_post.get("colored_bloom_work_per_pixel",0),history_work)
    require("worst pixel traversal iterations",steps,policy_["max_pixel_iterations"],
            "partition distant geometry, reduce active ray work, or select a measured max_pixel_iterations")
    samples=report["scene_samples_per_pass"]*rendering["samples"]*report["max_scene_passes"]
    require("dispatch shading samples",samples,policy_["max_dispatch_samples"],"reduce halo/samples or raise max_dispatch_samples after profiling")
    from film_scene_table import OBJECT,FIELD,MATERIAL,KEY,BRANCH,HEADER
    unique_tracks={track.keys for obj in objects for track in obj.tracks.values()}
    from film_scene_table import LIGHT,EMITTER,VELOCITY,WINDOW,SHOT
    unique_tracks.update(t.keys for t in [*(l.position_track for l in scene.lights.values()),*(e.origin_track for e in emitters)] if t)
    unique_tracks.update(t.keys for shot in scene.shots for t in (shot.position_track,shot.target_track) if t)
    extra=4*len(scene.film_resets)+BRANCH.size*max(0,2*len(scene.lights)-1)+SHOT.size*len(scene.shots)+LIGHT.size*len(scene.lights)+EMITTER.size*len(emitters)+VELOCITY.size*sum(e.count for e in emitters)+WINDOW.size*sum(len(w) for w in [*enabled.values(),*lights.values()] if w)
    size=extra+HEADER.size+OBJECT.size*len(objects)+FIELD.size*len({o.geometry for o in objects})+MATERIAL.size*len(scene.materials)+BRANCH.size*(2*len(objects)-1)+KEY.size*sum(map(len,unique_tracks))
    available=min(policy_["max_scene_bytes"],nwp.MAX_BLOB_BYTES)
    schedule,indices,tests=film_effects.emitter_schedule(emitters,enabled,available-size-optics_bytes-post_bytes-panel_constants)
    scene.film_emitter_schedule=schedule,indices
    size+=12*len(schedule)+4*len(indices)
    emitter_tests=passes*math.prod(report["dispatch_groups"])*tests
    require("emitter schedule lookups",emitter_tests,policy_["max_emitter_schedule_tests"],
            "stagger cues, allow storage for indexed activity, or select a measured dispatch schedule budget")
    analytic_bytes=(sum(plan.constant_bytes for plan in analytic.values())+
                    sum(item.constant_bytes for item in envelopes.values()))
    require("immutable scene table and analytic constants",size+analytic_bytes+optics_bytes+post_bytes+panel_constants,available,
            "reuse curves/materials or split the scene")
    return dict(report, historical_whole_frame_units=report["work_units"],work_units=steps,work_limit=policy_["max_pixel_iterations"],
                units="conservative pixel loop/field evaluations, not time",live_field_weight=field_weight,ray_bvh_tests=nodes,light_bvh_tests=light_nodes,
                **extra_post,
                **panel_report,
                **({"shot_atmosphere_records":len(optics),"shot_atmosphere_constant_bytes":optics_bytes,
                    "max_shot_atmosphere_work_per_pixel":optics_work} if optics else {}),
                **({"analytic_masked_fields":len(analytic),"analytic_ray_work":analytic_work,
                    "analytic_constant_bytes":analytic_bytes,"masked_envelope_work":envelope_work,"masked_interval_proof_work":interval_proof_work}
                   if analytic or envelopes else {}),
                candidate_frame_iterations=frame_cohort,max_hit_frame_iterations=frame_limit,camera_lookup_iterations=camera_work,history_lookup_iterations=history_work,light_lookup_iterations=light_work,
                max_acceleration_bytes=policy_["max_acceleration_bytes"],peak_particles=active_particles,peak_lights=active_lights,
                emitter_schedule_mode="indexed" if schedule else "direct",max_emitter_schedule_tests=emitter_tests,
                max_particle_evaluations=projections,max_particle_coverage_tests=coverage,scene_table_bytes=size,
                particle_projection_mode="global-axis-bins" if total_particles else "none",
                particle_dispatch_groups=list(particle_grid) if particle_grid else [],
                particle_prepared_bytes=passes*particle_bytes(total_particles),
                max_particle_projection_slots=passes*total_particles,
                max_particle_eligibility_tests=eligibility,
                max_particle_bin_atomic_ops=0,
                max_particle_bin_membership_tests=membership_tests,
                max_particle_bin_mask_writes=bin_writes,max_particle_binning_work=binning_work,
                particle_binning_work_limit=policy_["max_particle_binning_tests"],
                particle_projection_group_shared_bytes=512 if total_particles else 0,
                max_particle_bin_mask_reads=64*bin_reads,particle_bin_axis_count=PARTICLE_AXIS_BINS,
                max_particle_disc_lane_loads=passes*math.prod(report["dispatch_groups"])*active_particles*64,
                max_object_frame_initializations=passes*len(objects),
                prepared_scene_bytes=prepared_bytes,prepared_dispatch_groups=list(prepared_groups),
                refit_dispatch_groups=list(refit_grid),max_bvh_refit_leaf_updates=passes*len(objects),
                max_bvh_refit_branch_visits=passes*refit_visits,
                max_bvh_refit_reduction_pairs=passes*(len(objects)-1)*63,
                refit_group_shared_bytes=2*64*12,
                max_frame_preparation_iterations=passes*(sum(cost.values())+sum(light_costs)+camera_work)+len(scene.film_resets).bit_length(),
                group_cache_frame_loads_per_group=len(objects) if cache["cache_frames"] else 0,
                cached_frame_setup_iterations_per_group=frame_setup,
                max_cached_frame_setup_iterations=0,
                dispatch_shading_samples=samples,**cache)
