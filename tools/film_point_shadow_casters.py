"""Source-static point-shadow participation on the ordinary Common leaf path.

Object ordinals are the authored NFS object order, never BVH node indexes.
The policy changes occlusion queries only and introduces no runtime storage.
"""
from dataclasses import dataclass


KEY = "point_shadow_casters"
MARKER = "#define NW_POINT_SHADOW_CASTERS_V1 1"


@dataclass(frozen=True)
class Policy:
    ids: tuple[str, ...]
    ordinals: frozenset[int]
    ranges: tuple[tuple[int, int], ...]

    @property
    def leaf_work(self):
        return 16 + 4 * len(self.ranges)


def parse(raw, object_ids):
    if type(raw) is not dict or set(raw) != {"version", "exclude"}:
        raise ValueError(f"{KEY}: expected exactly version and exclude")
    if type(raw["version"]) is not int or raw["version"] != 1:
        raise ValueError(f"{KEY}: version must be the original JSON integer 1")
    excluded = raw["exclude"]
    if (type(excluded) is not list or not excluded
            or any(type(name) is not str or not name for name in excluded)
            or len(set(excluded)) != len(excluded)):
        raise ValueError(f"{KEY}: exclude must contain unique object IDs")
    order = {name: index for index, name in enumerate(object_ids)}
    if any(name not in order for name in excluded):
        raise ValueError(f"{KEY}: excluded object does not exist in the scene")
    ordinals = sorted(order[name] for name in excluded)
    ranges = []
    for ordinal in ordinals:
        if ranges and ranges[-1][1] + 1 == ordinal:
            ranges[-1] = ranges[-1][0], ordinal
        else:
            ranges.append((ordinal, ordinal))
    selected = frozenset(ordinals)
    return Policy(tuple(name for name in order if order[name] in selected), selected, tuple(ranges))


def compile_options(*, optimization, target="cs_6_0"):
    if optimization != "O2" or target != "cs_6_0":
        raise ValueError(f"{KEY}: requires Common cs_6_0 with O2 optimization")


def common_profile(profile_id, requirements_digest):
    from nwp_package import COMMON_PROFILE_ID, COMMON_REQUIREMENTS_DIGEST
    if profile_id != COMMON_PROFILE_ID or requirements_digest != COMMON_REQUIREMENTS_DIGEST:
        raise ValueError(f"{KEY}: requires the ordinary Common capability profile")


def export_options(document, *, profile_id, requirements_digest, optional_profiles=(),
                   allow_optional_profiles=False, inline_ray=False, reconstruction=False):
    import nw03_compiler as compiler
    from nw13_film import OPERATOR, parse_production
    roots = compiler._reachable_shader_roots(document)
    if not any(root.operator_id == OPERATOR and KEY in parse_production(root.params["production"][0])
               for root in roots):
        return
    common_profile(document.profile_id, document.requirements_digest)
    common_profile(profile_id, requirements_digest)
    if optional_profiles or allow_optional_profiles or inline_ray or reconstruction:
        raise ValueError(f"{KEY}: optional capability, inline-ray and reconstruction exports are unsupported")


def admit(settings, scene, dispatch, feedback, emitter, graph_settings):
    if KEY not in settings:
        return None
    policy = parse(settings[KEY], scene.objects)
    rendering = settings["rendering"]
    if (dispatch.profile != "production-v1" or feedback is not None or emitter is not None
            or any(key in settings for key in ("analytic_surfaces", "projected_surface", "screen_layers", "media"))
            or rendering["shadows"] is not True or rendering["reflection_bounces"] != 0):
        raise ValueError(f"{KEY}: requires ordinary stateless opaque Common with shadows and no reflections")
    if not scene.lights or any(light.type != "point" for light in scene.lights.values()):
        raise ValueError(f"{KEY}: every authored light must be an actual point light")
    compile_options(optimization=graph_settings.get("optimization", "O2"),
                    target="cs_" + graph_settings.get("shader_model", "6_0"))
    return policy


def declaration(policy):
    tests = [f"(objectId>={first}u && objectId<={last}u)" for first, last in policy.ranges]
    return (MARKER + "\n" + "bool pointShadowCaster(uint objectId){return !("
            + " || ".join(tests) + ");}\n")


def specialize(source, policy, entry_point):
    if policy is None:
        return source
    if entry_point in ("FilmPrepare", "FilmRefit"):
        return source
    if entry_point != "CSMain":
        raise ValueError(f"{KEY}: unsupported Common primary entry")
    from nw13_film import _specialize_once
    from film_resources import require
    from nwp_package import MAX_BLOB_BYTES

    source = _specialize_once(source, "bool trace(FILM_OBJECT_PARAM float3 origin,float3 ray,\n",
                              declaration(policy) + "bool trace(FILM_OBJECT_PARAM float3 origin,float3 ray,\n")
    source = _specialize_once(source,
        "if(leaf!=0xffffffffu && leaf!=ignored &&\n           traceObject(FILM_OBJECT(leaf)",
        "if(leaf!=0xffffffffu && leaf!=ignored && (!occlusion || pointShadowCaster(leaf)) &&\n"
        "           traceObject(FILM_OBJECT(leaf)")
    require("point-shadow full generated shader source bytes", len(source.encode("utf-8")),
            MAX_BLOB_BYTES, "reuse contiguous object ranges or split the film")
    return source


def admit_work(scene, rendering, report, policy_limits):
    policy = scene.film_point_shadow_casters
    if policy is None:
        return report
    from film_resources import require
    cost = (report["max_scene_passes"] * rendering["samples"]
            * (1 + rendering["reflection_bounces"]) * (1 + len(scene.lights))
            * len(scene.objects) * policy.leaf_work)
    total = report["work_units"] + cost
    require("worst pixel iterations with point-shadow caster selection", total,
            policy_limits["max_pixel_iterations"], "coalesce object ranges or adjust the measured film work budget")
    return dict(report, work_units=total, point_shadow_caster_ranges=len(policy.ranges),
                point_shadow_guard_work_per_leaf=policy.leaf_work,
                point_shadow_caster_pixel_work=cost,
                point_shadow_caster_dispatch_work=cost * report["scene_samples_per_pass"])


def require_shader(shader, optimization):
    """Reject incompatible compiler overrides before either a cache or DXC."""
    if MARKER not in shader.hlsl:
        return
    compile_options(optimization=optimization, target=shader.target)
    if shader.entry_point != "CSMain" or shader.hlsl.count(MARKER) != 1:
        raise ValueError(f"{KEY}: marker is only valid on the selected Common primary")
