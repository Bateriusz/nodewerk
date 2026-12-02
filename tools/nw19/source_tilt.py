"""Clean-room editable Tilt shot controls from the pinned party production.

Only authored quantities and operator relations are transcribed here. This
module does not load or embed the original scripts, textures, or media.
"""
from __future__ import annotations

import math

from nw19 import source_lattice

PLATE_HALF_THICKNESS = .00025
SCALE = .36000001430511475  # p09/s033; original panels have zero thickness.
TRAVEL_X = -1.0


def carrier():
    return source_lattice.carrier(half_thickness=PLATE_HALF_THICKNESS)


def pose(cell):
    # p09/s038 target camera; reflect original X into Nodewerk's handedness.
    return ((0., 0., cell - 2.990000009536743),
            (-2.9000000953674316, -1.68999981880188, cell), (0., .5, cell))


def projection():
    return {"fov_degrees": 2 * math.degrees(math.atan(1 / 1.4989999532699585)),
            "near": .125, "far": 1024., "aspect": 16 / 9}


def prove_omitted_surfaces(cell):
    # The full eye-to-near-plane segment is inside the outward carrier cube
    # for any local X turn, not just for the three source center-ray samples.
    eye, _, _ = pose(cell)
    xyz = eye[0], eye[1], eye[2] - cell
    proj = projection()
    tan = math.tan(math.radians(proj["fov_degrees"]) / 2)
    near_diagonal = proj["near"] * math.sqrt(1 + (1 + proj["aspect"]**2) * tan**2)
    if max(math.dist(xyz, (x, 0, 0)) for x in (0, TRAVEL_X)) + near_diagonal >= SCALE * source_lattice.CUBE_SIDE / 2:
        raise ValueError("a Tilt ray can begin outside the single-sided carrier cube")
    half_sky = 512  # p06/s028, independent inverted cube.
    fog = atmosphere("tilt")["fog"]
    if half_sky - max(map(abs, xyz)) <= fog["near"] + fog["span"] or \
            math.hypot(*(half_sky + abs(v) for v in xyz)) >= proj["far"]:
        raise ValueError("the omitted Tilt sky is not strictly fog-saturated and in the original far plane")


def surface_mask(cell, begin, end):
    # p09/s034 writes the three moving centers; p09/s044 reads them in the
    # sine coverage/tint mode. Existing integer-period moving-center tracks
    # and finite inner core approximate the source away from singularities.
    core = 1 / 512

    def source(center, strength, amplitude, turns, phase):
        period = round((end - begin) / turns)
        return {"center": center, "strength": strength, "core": core,
                "motion": {"amplitude": amplitude, "period_ticks": period,
                           "phase_turns": (phase - (begin % period) / period) % 1}}

    return {"sources": [source([-.2, .2, cell], 1., [-.1, .1, 0.], 2, .25),
                        source([-.21000000834465027, 0., cell], .4699999988079071, [0., 3., 0.], 2, 0),
                        source([0., 0., cell], .3700000047683716, [-9., 0., 0.], .3, .25)],
            "mode": "sine", "scale": .30000001192092896 / core, "bias": 0.,
            "window": [.320000022649765, .7050000131130219], "edge_width": 0.,
            "tint_window": [.6950000133365393, .7050000131130219], "edge_tint": [180 / 255, 0, 0]}


def lighting(cell, name, world):
    # p09/s043 and p09/s066: one unshadowed source has visible diffuse
    # lobes; retain the second zero light as the existing timed cue endpoint.
    key, fill = name + "_key", name + "_fill"
    world.lamp(key, (0., 0., cell), (16 / 255, 80 / 255, 104 / 255), 1., 1.)
    world.lamp(fill, (-7.875000476837158, -.375, cell - .375), (0., 0., 0.), 0., 1.)
    return {"ambient": [0., 0., 0.], "bindings": [
        {"light": key, "middle": [208 / 255 * 1.125, 1.125, 0.],
         "back": [0., 48 / 255, 48 / 255], "linear_range": 15.204999923706055}]}


def atmosphere(shot):
    # p09/s036 plus the active p09/s010 RGB-summed threshold and additive
    # mix. The source inverted black sky lies beyond the fog's saturation
    # range; model its saturated color on a miss, not as a solid blocker.
    return {"shot": shot, "transfer": "direct-linear", "fog": {
                "near": 3.9850001335144043, "span": 26.25, "density": .937999963760376,
                "color": [180 / 255, 1, 1], "miss": "saturated"},
            "colored_bloom": {"highlight": [167 / 255] * 3, "tint": [0, 1, 1],
                              "gain": 5.328000068664551}}
