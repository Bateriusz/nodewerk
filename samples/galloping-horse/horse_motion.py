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
    terrain = [Terrain(sc, nodes) for (_, sc), nodes in zip(scenes, field_nodes, strict=True)]
    ledgers = {leg: [c["touch"] for c in contacts[leg]] for leg in LEGS}

    def choose(t):
        j=bisect_right(starts,t)-1
        return j, scenes[j][1], t-starts[j]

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
            return scene.object_world_position(sc, target, t-starts[j])
        def flow(t):
            point=pos(t); point=(point[0],0.,point[2])
            def project(q):
                c=scene.camera_state(sc,q-starts[j])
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
