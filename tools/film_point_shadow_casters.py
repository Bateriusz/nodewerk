"""Source-static point-shadow participation on the ordinary Common leaf path.

Object ordinals are the authored NFS object order, never BVH node indexes.
The policy changes occlusion queries only and introduces no runtime storage.
"""
from dataclasses import dataclass


KEY = "point_shadow_casters"
MARKER = "#define NW_POINT_SHADOW_CASTERS_V1 1"
MARKER_V2 = "#define NW_POINT_SHADOW_CASTERS_V2 1"


@dataclass(frozen=True)
class Policy:
    ids: tuple[str, ...]
    ordinals: frozenset[int]
    ranges: tuple[tuple[int, int], ...]
    lights: tuple[str, ...] | None = None
    light_ranges: tuple[tuple[int, int], ...] = ()

    @property
    def leaf_work(self):
        return 16 + 4 * len(self.ranges)


def _selection(names, ids, kind, *, nonempty=False):
    if (type(names) is not list or (nonempty and not names)
            or any(type(name) is not str or not name for name in names)
            or len(set(names)) != len(names)):
        raise ValueError(f"{KEY}: {kind} must contain unique named IDs")
    order = {name: index for index, name in enumerate(ids)}
    if any(name not in order for name in names):
        raise ValueError(f"{KEY}: {kind} ID does not exist in the scene")
    selected = frozenset(order[name] for name in names)
    return tuple(name for name, ordinal in order.items() if ordinal in selected), selected


def _ranges(ordinals):
    ranges = []
    for ordinal in sorted(ordinals):
        if ranges and ranges[-1][1] + 1 == ordinal:
            ranges[-1] = ranges[-1][0], ordinal
        else:
            ranges.append((ordinal, ordinal))
    return tuple(ranges)


def parse(raw, object_ids, light_ids=()):
    if type(raw) is not dict or type(raw.get("version")) is not int or raw["version"] not in (1, 2):
        raise ValueError(f"{KEY}: version must be an original JSON integer 1 or 2")
    version = raw["version"]
    keys = {"version", "exclude"} if version == 1 else {"version", "exclude", "lights"}
    if set(raw) != keys:
        raise ValueError(f"{KEY}: unexpected fields for version {version}")
    ids, ordinals = _selection(raw["exclude"], object_ids, "exclude", nonempty=version == 1)
    if version == 1:
        return Policy(ids, ordinals, _ranges(ordinals))
    lights, light_ordinals = _selection(raw["lights"], light_ids, "lights")
    return Policy(ids, ordinals, _ranges(ordinals), lights, _ranges(light_ordinals))


def compile_options(*, optimization, target="cs_6_0", feature=KEY):
    allowed = ("O2", "O3") if feature in ("unlit_uv", "ordered_planar_layers", "finite_patches", "quad_fracture") else ("O2",)
    if optimization not in allowed or target != "cs_6_0":
        raise ValueError(f"{feature}: requires Common cs_6_0 with {'/'.join(allowed)} optimization")


def common_profile(profile_id, requirements_digest, *, feature=KEY):
    from nwp_package import COMMON_PROFILE_ID, COMMON_REQUIREMENTS_DIGEST
    if profile_id != COMMON_PROFILE_ID or requirements_digest != COMMON_REQUIREMENTS_DIGEST:
        raise ValueError(f"{feature}: requires the ordinary Common capability profile")


def export_options(document, *, profile_id, requirements_digest, optional_profiles=(),
                   allow_optional_profiles=False, inline_ray=False, reconstruction=False):
    import nw03_compiler as compiler
    from nw13_film import common_keys, OPERATOR, parse_production
    roots = compiler._reachable_shader_roots(document)
    settings = [parse_production(root.params["production"][0]) for root in roots if root.operator_id == OPERATOR]
    feature = next((key for row in settings for key in common_keys(row) if key in row), None)
    if feature is None:
        return
    common_profile(document.profile_id, document.requirements_digest, feature=feature)
    common_profile(profile_id, requirements_digest, feature=feature)
    if optional_profiles or allow_optional_profiles or inline_ray or reconstruction:
        raise ValueError(f"{feature}: optional capability, inline-ray and reconstruction exports are unsupported")


def admit(settings, scene, dispatch, feedback, emitter, graph_settings):
    if KEY not in settings:
        return None
    policy = parse(settings[KEY], scene.objects, scene.lights)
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
    if policy.lights is not None:
        occluders = " || ".join(tests) or "false"
        lights = " || ".join(f"(lightId>={first}u && lightId<={last}u)"
                             for first, last in policy.light_ranges) or "false"
        return (f"{MARKER_V2}\nbool pointShadowCaster(uint objectId){{return !({occluders});}}\n"
                f"bool pointShadowLight(uint lightId){{return {lights};}}\n")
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
    if policy.lights is None:
        source = _specialize_once(source,
            "if(leaf!=0xffffffffu && leaf!=ignored &&\n           traceObject(FILM_OBJECT(leaf)",
            "if(leaf!=0xffffffffu && leaf!=ignored && (!occlusion || pointShadowCaster(leaf)) &&\n"
            "           traceObject(FILM_OBJECT(leaf)")
    else:
        guard = "if(leaf!=0xffffffffu && leaf!=ignored"
        source = _specialize_once(source, guard, guard + " && (!occlusion || pointShadowCaster(leaf))")
        source = _specialize_once(source,
            "if (SHADOWS && trace(FILM_OBJECT_ARG hit.position+toward*4*EPS,",
            "if (SHADOWS && pointShadowLight(i) && trace(FILM_OBJECT_ARG hit.position+toward*4*EPS,")
    require("point-shadow full generated shader source bytes", len(source.encode("utf-8")),
            MAX_BLOB_BYTES, "reuse contiguous object ranges or split the film")
    return source


def admit_work(scene, rendering, report, policy_limits):
    policy = scene.film_point_shadow_casters
    if policy is None:
        return report
    from film_resources import require
    if policy.lights is not None:
        samples = report["max_scene_passes"] * rendering["samples"]
        leaf_cost = report["peak_shadow_lights"] * len(scene.objects) * policy.leaf_work
        # An occlusion test can be skipped, but every lit point still traverses
        # its ordinary shading lane and tests the source-selected light ID.
        light_cost = len(scene.lights) * (8 + 4 * len(policy.light_ranges))
        cost = samples * (leaf_cost + light_cost)
        total = report["work_units"] + cost
        require("worst pixel iterations with point-shadow caster selection", total,
                policy_limits["max_pixel_iterations"], "coalesce object or light ranges or split the film")
        return dict(report, work_units=total, point_shadow_caster_ranges=len(policy.ranges),
                    point_shadow_light_ranges=len(policy.light_ranges), point_shadow_light_pixel_work=samples * light_cost,
                    point_shadow_guard_work_per_leaf=policy.leaf_work, point_shadow_caster_pixel_work=cost,
                    point_shadow_caster_dispatch_work=cost * report["scene_samples_per_pass"])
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
    markers = shader.hlsl.count(MARKER) + shader.hlsl.count(MARKER_V2)
    if not markers:
        return
    compile_options(optimization=optimization, target=shader.target)
    if shader.entry_point != "CSMain" or markers != 1:
        raise ValueError(f"{KEY}: marker is only valid on the selected Common primary")


def require_common_shader(shader, optimization):
    from film_camera_optics import KEY as OPTICS, PRIMARY_MARKER, PREPARE_MARKER, ZOOM_MARKER, require_zoom_role
    from film_finite_receivers import KEY as RECEIVER, MARKER as RECEIVER_MARKER
    import film_source_point_lights as lights
    import film_ordered_ribbons as ribbons
    import film_unlit_uv as unlit
    import film_ordered_planar as planar
    import film_finite_patches as patches

    import film_quad_fracture as fracture

    require_shader(shader,optimization)
    if ZOOM_MARKER in shader.hlsl:
        require_zoom_role(shader.hlsl, shader.entry_point)
    if fracture.RADIAL_MARKER in shader.hlsl:
        compile_options(optimization=optimization, target=shader.target, feature=fracture.KEY)
        if (shader.entry_point not in ("FilmPrepare", "FilmRefit", "CSMain")
                or shader.hlsl.count(fracture.RADIAL_MARKER) != 1):
            raise ValueError("quad_fracture: radial marker requires a unique Common role")
    for marker,feature,entry in ((RECEIVER_MARKER,RECEIVER,"CSMain"),(PRIMARY_MARKER,OPTICS,"CSMain"),
                                 (PREPARE_MARKER,OPTICS,"FilmPrepare"),(lights.PRIMARY_MARKER,lights.KEY,"CSMain"),
                                 (lights.PREPARE_MARKER,lights.KEY,"FilmPrepare"),
                                 (ribbons.PRIMARY_MARKER,ribbons.KEY,"CSMain"),(ribbons.PREPARE_MARKER,ribbons.KEY,"FilmPrepare"),
                                 (unlit.MARKER,unlit.KEY,"CSMain"),(planar.MARKER,planar.KEY,"CSMain"),
                                 (patches.MARKER,patches.KEY,"CSMain")):
        if marker not in shader.hlsl:
            continue
        compile_options(optimization=optimization,target=shader.target,feature=feature)
        if shader.entry_point != entry or shader.hlsl.count(marker) != 1:
            raise ValueError(f"{feature}: marker is only valid on {entry}")
