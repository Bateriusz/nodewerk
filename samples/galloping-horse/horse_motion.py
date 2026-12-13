"""Measure the authored horse against actual compiled scene fields on the score clock."""
from bisect import bisect_left, bisect_right
from functools import lru_cache
import math
import statistics

import nw13_geometry as geometry
import nw13_render as render
import nw13_scene as scene

LEGS = ("LH", "RH", "LF", "RF")
R = 48_000
# Hands-off source inspection, not a runtime limiter or a GPU requirement.
SOLE_SAMPLES = tuple((x, z) for x in (-.058, -.026, .019, .064, .088)
                     for z in (-.038, 0., .038))


def _crossing(node, inverse, x, z, low, high, *, inside_above):
    step = 1 if inside_above else -1
    def before(y):
        return step * geometry.evaluate_node(node, scene.transform_point(inverse, (x, y, z))) > 0
    if not before(low) or before(high):
        return None
    for _ in range(12):
        mid = (low + high) * .5
        if before(mid):
            low = mid
        else:
            high = mid
    return (low + high) * .5


class Terrain:
    """Actual terrain envelopes close enough to intersect a hoof footprint."""
    def __init__(self, compiled_scene, nodes):
        self.items = []
        for obj in compiled_scene.objects.values():
            if obj.id != "buffalograss_mat" and not obj.id.startswith(
                ("dust_pan_", "standing_water_", "shale_", "low_buffalo_sod_")
            ):
                continue
            if obj.parent is not None or obj.tracks:
                raise ValueError(f"{obj.id}: terrain contact verifier expects a static solid")
            node = nodes[obj.geometry]
            inv = render.invert_matrix(scene.world_matrix(compiled_scene, obj.id, 0))
            bounds = geometry.bounds_node(node)
            rad = math.sqrt(sum((max(abs(bounds.minimum[i]), abs(bounds.maximum[i])) * abs(obj.scale[i]))**2
                                for i in range(3)))
            if obj.id == "buffalograss_mat":
                self.floor = inv, node
            else:
                self.items.append((obj.position[0], obj.id, obj.position[2], rad, inv, node))
        self.items.sort()
        self.x = [q[0] for q in self.items]
        self.radius = max(q[3] for q in self.items)

    def surface_y(self, x, z):
        iv, node = self.floor
        top = _crossing(node, iv, x, z, -.16, .055, inside_above=False)
        if top is None:
            raise ValueError("hoof outside the rendered ground")
        near = self.items[bisect_left(self.x, x-self.radius):bisect_right(self.x, x+self.radius)]
        for ox, _, oz, radius, iv, n in near:
            if math.hypot(x-ox,z-oz) <= radius:
                patch = _crossing(n, iv, x, z, top-.015, .35, inside_above=False)
                if patch is not None:
                    top=max(top,patch)
        return top


def sole_gap(sc, nodes, terrain, leg, tick):
    hoof = leg + "_hoof"
    world = scene.world_matrix(sc, hoof, tick)
    inverse = render.invert_matrix(world)
    node = nodes[sc.objects[hoof].geometry]
    distances = []
    for x, z in SOLE_SAMPLES:
        xx, yy, zz = scene.transform_point(world, (x, -.051, z))
        y = _crossing(node, inverse, xx, zz, yy-.074, yy+.047, inside_above=True)
        if y is not None:
            distances.append(y-terrain.surface_y(xx, zz))
    if not distances:
        raise ValueError(f"no actual sole bracket for {leg} at {tick}")
    return min(distances)


def verify_motion(scenes, board, contacts, field_nodes):
    starts = [c.start for c, _ in scenes]
    origins = [c.start-c.local_start for c, _ in scenes]
    terrain = [Terrain(sc, nodes) for (_, sc), nodes in zip(scenes, field_nodes, strict=True)]
    ledgers = {leg: [c["touch"] for c in contacts[leg]] for leg in LEGS}

    def choose(t):
        j=bisect_right(starts,t)-1
        return j, scenes[j][1], t-origins[j]

    def declared(leg, t):
        idx=bisect_right(ledgers[leg],t)-1
        e=contacts[leg][idx]
        next_event=contacts[leg][min(idx+1,len(ledgers[leg])-1)]["touch"]
        return e["touch"] <= t <= e["release"], min(abs(t-e["release"]),abs(t-next_event))

    @lru_cache(maxsize=2048)
    def feet(t):
        j,sc,local=choose(t)
        return {leg: sole_gap(sc, field_nodes[j], terrain[j], leg, local) for leg in LEGS}

    # Every explicitly authored switching frame has boundary/left/right
    # context plus a short dense series across the previously disputed tick.
    watch={1068000,1070000,1071000,1071421,1071422,1071423,1071424,1075800}
    watch.update(range(1044000, 1080033, 960))
    for ch in board[1:]:
        t = ch["start_tick"]
        watch.update((t-3840,t-960,t-1,t,t+1,t+960,t+3840))
    worst_on=max_in=0.
    smallest_unlisted_clearance=math.inf
    for t in sorted(watch):
        for leg, gap in feet(t).items():
            supporting, margin=declared(leg,t)
            max_in=max(max_in,-gap)
            if supporting:
                worst_on=max(worst_on,abs(gap))
            elif margin>=round(.045*R):
                smallest_unlisted_clearance=min(smallest_unlisted_clearance,gap)
    if (worst_on > .006 or max_in > .006 or not
        .003 < smallest_unlisted_clearance < math.inf):
        raise ValueError(f"sole and support disagree: support={worst_on:.5f} penetration={max_in:.5f} unlisted={smallest_unlisted_clearance:.5f}")
    sample=feet(1071422)
    if {leg for leg,gap in sample.items() if abs(gap)<.006}!={leg for leg in LEGS if declared(leg,1071422)[0]}:
        raise ValueError("actual sole supports disagree with declared transition at tick 1071422")

    metrics=[]
    for ch in board:
        gait, a, b = ch["gait"], ch["start_tick"], ch["end_tick"]
        # Stable central playback, excluding progressive starts, end
        # settlements and the following shot's deliberate gait transition.
        g0,g1=a+(b-a)*3//8, a+(b-a)*7//8
        _, sc, _=choose(a)
        j=bisect_right(starts,a)-1
        def pos(t,target="ribcage"):
            return scene.object_world_position(sc, target, t-origins[j])
        def flow(t):
            point=pos(t); point=(point[0],0.,point[2])
            def project(q):
                c=scene.camera_state(sc,q-origins[j])
                side=scene._normalize(scene._cross(c.up,c.forward))
                up=scene._normalize(scene._cross(c.forward,side))
                v=scene._sub(point,c.position)
                scale=540/math.tan(math.radians(c.fov_degrees*.5))/scene._dot(v,c.forward)
                return (scene._dot(v,side)*scale,scene._dot(v,up)*scale)
            return 10.*math.dist(project(t-2400),project(t+2400))
        centre_speeds=[abs(pos(t+2400)[0]-pos(t-2400)[0])*10 for t in range(g0,g1,4800)]
        events=[e for e in contacts["LH"] if e["gait"]==gait and g0<=e["touch"]<g1]
        strides=[abs(pos(v["touch"])[0]-pos(u["touch"])[0]) for u,v in zip(events,events[1:])]
        front_hind=[]
        for t in range(g0,g1,1600):
            p={l:pos(t,l+"_hoof")[0] for l in LEGS}
            front_hind.append(max(p[l] for l in ("LF","RF"))-min(p[l] for l in ("LH","RH")))
        metrics.append(dict(shot=ch["label"],gait=gait,metres_per_second=statistics.median(centre_speeds),
             left_hind_stride_metres=statistics.median(strides) if strides else None,
             fore_hind_extension_p95_metres=statistics.quantiles(front_hind,n=20)[18],
             fixed_ground_pixels_per_second_1080=statistics.median(flow(t) for t in range(g0,g1,4800))))
    canter=[q for q in metrics if q["gait"]=="canter"]
    gallop=[q for q in metrics if q["gait"]=="gallop"]
    if (min(q["metres_per_second"] for q in gallop) <= 1.50*max(q["metres_per_second"] for q in canter)
        or min(q["left_hind_stride_metres"] for q in gallop) <= 1.30*max(q["left_hind_stride_metres"] for q in canter)
        or statistics.mean(q["fore_hind_extension_p95_metres"] for q in gallop) <=
           statistics.mean(q["fore_hind_extension_p95_metres"] for q in canter)):
        raise ValueError("the extended gallop lacks distinct actual world travel, stride or limb extension")
    return dict(sampled_switch_ticks=len(watch),maximum_planted_sole_gap_abs_metres=worst_on,
        deepest_sampled_sole_intersection_metres=max_in,
        minimum_unlisted_clearance_away_from_lift_and_landing_metres=smallest_unlisted_clearance,
        disputed_tick=dict(global_tick=1071422,soles={leg:dict(signed_metres=gap,
             declared_support=declared(leg,1071422)[0]) for leg,gap in sample.items()}),
        per_shot=metrics)


def _sagittal_degrees(proximal, distal):
    """Signed x-forward/y-up turn between two bone vectors (0 = straight)."""
    return math.degrees(math.atan2(
        proximal[0] * distal[1] - proximal[1] * distal[0],
        proximal[0] * distal[0] + proximal[1] * distal[1],
    ))


def verify_forelimbs(sc, contacts, first, last, *, global_origin=0):
    """Verify baseline anatomical directions, actual joints and phase timings.

    Sample the editable transforms, not the workbench solver. Distances are
    metres, angles are relative segment angles (not absolute anatomy notation).
    A posterior carpal fold is negative on each foreleg without mirroring its
    lateral location. This check is intentionally independent of camera or GPU.
    """
    parts = ("upper", "forearm", "cannon", "pastern", "hoof")
    for leg in ("LF", "RF"):
        for parent, child in zip(parts, parts[1:]):
            if sc.objects[leg + "_" + child].parent != leg + "_" + parent:
                raise ValueError(f"{leg} lacks separate authored forelimb articulation")
        for part in parts[:4]:
            if "transform.rotation" not in sc.objects[leg + "_" + part].tracks:
                raise ValueError(f"{leg} {part} is missing actual authored rotation")

    @lru_cache(maxsize=4096)
    def pose(leg, tick):
        pts = [scene.object_world_position(sc, leg + "_" + part, tick-global_origin)
               for part in parts]
        humerus, radius, cannon, pastern = [scene._sub(b, a) for a, b in zip(pts, pts[1:])]
        angles = [_sagittal_degrees(humerus, radius), _sagittal_degrees(radius, cannon)]
        return pts, angles

    summary = {}
    for leg in ("LF", "RF"):
        strikes = contacts[leg]
        arm = summary[leg] = {}
        for event, after in zip(strikes, strikes[1:]):
            if not first <= event["touch"] < event["release"] < after["touch"] < last:
                continue
            gait=event["gait"]
            a, b, d = event["touch"], event["release"], after["touch"]
            # Check every intersecting stance around an actual switch,
            # including strides that span two different authored gait names.
            for t in (a, b):
                _, before = pose(leg, t-48)
                _, after_knot = pose(leg, t+48)
                if max(abs(x-y) for x,y in zip(before, after_knot, strict=True)) > 8:
                    raise ValueError(f"{leg} snaps into/out of contact at {t}")
            if gait == "stand" or gait != after["gait"]:
                continue
            report = arm.setdefault(gait, {"cycles":0,"loaded":[],"recovery":[],"elbow":[],"separation":[]})
            report["cycles"] += 1
            for t in (a, a+(b-a)//4, (a+b)//2, b-(b-a)//4, b):
                _, (elbow, carpus) = pose(leg, t)
                if carpus > 0.1:
                    raise ValueError(f"{leg} bends carpus forward through weight bearing at {t}")
                report["loaded"].append(carpus)
            for f in (.2, .4, .55, .7, .9):
                t = round(b + f*(d-b))
                points, (elbow, carpus) = pose(leg, t)
                other = "RF" if leg == "LF" else "LF"
                other_points, _ = pose(other, t)
                side = -1 if leg == "LF" else 1
                separation = min(side*(own[2]-peer[2]) for own, peer in zip(points, other_points, strict=True))
                if carpus >= 0.1 or elbow < -0.1 or separation <= 0.05:
                    raise ValueError(f"{leg} sagittal directions or lateral separation disagree at {t}")
                report["recovery"].append(carpus)
                report["elbow"].append(elbow)
                report["separation"].append(separation)
        for gait, report in arm.items():
            support = sorted(map(abs,report.pop("loaded")))
            recovery = report.pop("recovery")
            med_support = statistics.median(support)
            flight = min(recovery)
            if gait == "gallop" and (med_support > 24 or flight >= -55):
                raise ValueError(f"{leg} gallop lacks near extension under load or posterior recovery")
            report.update(weight_bearing_carpal_abs_median=med_support,
                          weight_bearing_carpal_abs_p90=statistics.quantiles(support,n=10)[8],
                          deepest_posterior_swing_carpal_deg=flight,
                          recovery_elbow_deg_range=[min(report["elbow"]),max(report.pop("elbow"))],
                          minimum_corresponding_lateral_spacing_m=min(report.pop("separation")))
    return summary


def verify_forelimb_act_boundaries(films):
    """Continuity in the horse-relative coordinates of the saved graph children."""
    records = []
    points = ("LF_upper", "LF_forearm", "LF_cannon", "LF_pastern", "LF_hoof",
              "RF_upper", "RF_forearm", "RF_cannon", "RF_pastern", "RF_hoof")
    for (prev, a), (following, b) in zip(films, films[1:]):
        if prev.end != following.start:
            raise ValueError("the editable film has a gap between gait acts")
        k, q = prev.local_start + prev.end - prev.start, following.local_start
        def body_relative(sc, tick, name):
            return scene._sub(scene.object_world_position(sc, name, tick),
                              scene.object_world_position(sc, "ribcage", tick))
        deltas = {name: math.dist(body_relative(a,k,name),body_relative(b,q,name)) for name in points}
        # This is expected to be submillimetre: the act changes the lens and
        # environment, not the saved pose. Allow small independent track fits.
        if max(deltas.values()) > .002:
            raise ValueError(f"forelimb pose changes at editable act boundary {following.start}")
        records.append(dict(global_tick=following.start,max_horse_relative_difference_m=max(deltas.values())))
    return records
