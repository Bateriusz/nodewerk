"""Closed authored input for the non-shipping filtered-sphere F2 witness.

No compiler/export/Studio route invokes this module. The portable tests own
the only positive consumer; ordinary film admission rejects this version.
"""
from dataclasses import dataclass
import json

import film_projected_surface as authored
import film_quad_fracture as quad
import nw03_compiler as compiler
import nw13_film as film


_VERSION = 4


@dataclass(frozen=True)
class _SphereControls:
    group: str
    material: str
    center: tuple[float, float, float]
    width: tuple[float, float, float]
    bind_y: float


def _fixed(value, expected):
    if isinstance(expected, tuple):
        return (type(value) is list and len(value) == len(expected)
                and all(_fixed(v, e) for v, e in zip(value, expected, strict=True)))
    return type(value) in (float, int) and value == expected


def _vector(value, maximum, minimum):
    if type(value) is not list:
        quad.fail("filtered sphere expects a JSON vector")
    return quad.vector(value, maximum=maximum, minimum=minimum)


def _one(value):
    if type(value) is not list or len(value) != 1:
        quad.fail("filtered sphere expects exactly one group or placement")
    return value[0]


def _parse_neutral_graph(graph_text):
    """Read the real reachable film token without invoking an export route."""
    document, issues = compiler.parse_graph_text(graph_text, source_name="filtered-sphere-f2.nwgraph")
    if document is None or issues:
        quad.fail("filtered sphere requires a valid editable graph")
    roots = compiler._reachable_shader_roots(document)
    if len(roots) != 1 or roots[0].operator_id != film.OPERATOR:
        quad.fail("filtered sphere requires one reachable film shader")
    root = roots[0]
    raw = root.params["production"][0]
    options = authored.strict_production(raw, extra_keys=(quad.KEY,))
    options = authored.authored_production(raw, options, key=quad.KEY)
    if set(options) - {quad.KEY, "rendering", "geometry_budget"} or quad.KEY not in options:
        quad.fail("filtered sphere requires the isolated stock film route")
    rendering = options["rendering"]
    if (rendering.get("work_profile") != "production-v1" or rendering.get("samples") != 1
            or rendering.get("shadows") is not False or rendering.get("reflection_bounces") != 0):
        quad.fail("filtered sphere requires one stateless Common primary")
    sphere = quad.record(options[quad.KEY], ("version", "groups"))
    if type(sphere["version"]) is not int or sphere["version"] != _VERSION:
        quad.fail("unsupported filtered sphere version")
    group = quad.record(_one(sphere["groups"]), ("id", "motion", "release", "placements"))
    name = group["id"]
    if type(name) is not str or not name or ":" in name:
        quad.fail("invalid filtered sphere group id")
    motion = quad.record(group["motion"], ("seed", "clock", "clock_stages", "center",
                                          "extrusion", "shrink", "random_speed", "gravity", "rates"))
    fixed = {"seed": 1, "clock": (0, 1, 4), "clock_stages": ((1, 0),), "center": (0, 0, 0),
             "extrusion": .0625, "shrink": 0, "random_speed": 0, "gravity": 0, "rates": (0, 0, .25)}
    if type(motion["seed"]) is not int or any(not _fixed(motion[k], v) for k, v in fixed.items()):
        quad.fail("filtered sphere motion is outside the neutral profile")
    release = quad.record(group["release"], ("kind", "distance", "power"))
    if (release["kind"] != "radial" or not _fixed(release["distance"], .125)
            or not _fixed(release["power"], 1)):
        quad.fail("filtered sphere release is outside the neutral profile")
    row = quad.record(_one(group["placements"]), ("kind", "tessellation", "material",
                      "center", "width", "pre_scale", "bind_translation", "uv", "outer"))
    identity = ((1, 1, 1, 0, 0, 0, 0, 0, 0),)
    ts = row["tessellation"]
    if (row["kind"] != "filtered_sphere" or ts != [5, 3] or any(type(v) is not int for v in ts)
            or not _fixed(row["pre_scale"], 2) or not _fixed(row["uv"], identity)
            or not _fixed(row["outer"], identity)):
        quad.fail("filtered sphere placement is outside the neutral profile")
    if not (_fixed(row["bind_translation"], (0, 0, 0))
            or _fixed(row["bind_translation"], (0, .5, 0))):
        quad.fail("invalid filtered sphere bind translation")

    scene_token = root.params["scene"][0]
    quad.check_source_json(scene_token)
    scene = json.loads(scene_token)
    if type(scene.get("duration_ticks")) is not int or scene["duration_ticks"] != 4:
        quad.fail("filtered sphere requires a four-tick neutral scene")
    material = row["material"]
    owners = [entry["id"] for entry in scene["materials"]]
    if type(material) is not str or owners.count(material) != 1:
        quad.fail("filtered sphere requires one existing stock material owner")
    if any(entry["id"].partition(":")[0] == name for entry in scene["objects"]):
        quad.fail("filtered sphere group collides with authored stock objects")
    return _SphereControls(name, material, _vector(row["center"], 1, -1),
                           _vector(row["width"], 2, 0), float(row["bind_translation"][1] or 0))
