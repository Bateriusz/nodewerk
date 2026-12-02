"""Lower the editable film graph into a bounded common-profile compute pass."""
from __future__ import annotations

import json
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import geometry_dag
import film_atmosphere
import film_bloom
import film_effects
import film_resources
import film_scene_table as scene_table
import nw13_geometry as geometry
import nw13_history as history
import nw13_particles as particles
import nw13_scene as scenes
import nwp_package as nwp
import film_surface_mask
import film_front_panel
import film_diffuse_lobes
import film_ray_analytic
import film_ray_intervals
import film_title_layers

OPERATOR = "nw.shader.film"
LIBRARY = "nw.geom.library"
MAX_FIELD_GRADIENT = 8.0
TEMPLATE = Path(__file__).resolve().parents[1] / "shaders" / "nw13" / "film.hlsl"
THREAD_GROUP = (8, 8, 1)  # Also the versioned typed-History package group.
WORK_PROFILES = {
    "verification-v1": (512, 288, 150_000_000),
    # Preserve the versioned sampled-History surface limits as well as the
    # independent player allocation budget. A larger raster needs a new proof.
    "inspection-v1": (512, 288, 6_500_000_000),
    # A separate bounded allocation/work envelope, never a throughput claim.
    "production-v1": (min(65535*THREAD_GROUP[0],nwp.MAX_TEXTURE_2D_DIMENSION),min(65535*THREAD_GROUP[1],nwp.MAX_TEXTURE_2D_DIMENSION),None),
}


@dataclass(frozen=True)
class FilmDispatch:
    width: int
    height: int
    groups: tuple[int, int, int]
    profile: str

    @property
    def extent(self):
        return self.width, self.height

    @property
    def thread_group(self):
        return THREAD_GROUP


def resolve_dispatch(document, root, *, rendering=None, thread_group=None,
                     dispatch_groups=None, width=None, height=None):
    """One image and command shape, independent of window/presentation size."""
    if rendering is None:
        rendering = json.loads(root.params["production"][0])["rendering"]
    extent = tuple(rendering[key] for key in ("width", "height"))
    profile = rendering.get("work_profile", "verification-v1")
    if not isinstance(profile, str) or profile not in WORK_PROFILES:
        raise ValueError("film work_profile is not a supported bounded profile")
    max_width, max_height, _ = WORK_PROFILES[profile]
    if any(type(axis) is not int or not 1 <= axis <= limit
           for axis, limit in zip(extent, (max_width, max_height), strict=True)):
        raise ValueError(f"film raster dimensions must be integers within {max_width}x{max_height} for {profile}")
    keys = ("nw05_output_width", "nw05_output_height")
    if any(key in document.settings for key in keys):
        try:
            graph_extent = tuple(int(document.settings[key], 10) for key in keys)
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError("film graph must declare both integer raster axes or neither") from exc
        if graph_extent != extent:
            raise ValueError(f"film raster dimensions {extent} disagree with graph output {graph_extent}")
    if any(key in document.settings for key in ("nw07_output_width", "nw07_output_height")):
        raise ValueError("legacy NW-07 output settings cannot override the authored film raster")
    if (width is None) != (height is None) or (width is not None and (
            type(width) is not int or type(height) is not int or (width, height) != extent)):
        raise ValueError(f"requested film raster dimensions {(width, height)} disagree with authored raster {extent}")
    if thread_group is not None and (any(type(size) is not int for size in thread_group)
                                     or tuple(thread_group) != THREAD_GROUP):
        raise ValueError(f"film thread group must be exactly {THREAD_GROUP}")
    groups = tuple((size + group - 1) // group for size, group in zip(extent, THREAD_GROUP[:2], strict=True)) + (1,)
    if dispatch_groups is not None and (any(type(size) is not int for size in dispatch_groups)
                                        or tuple(dispatch_groups) != groups):
        raise ValueError(f"film dispatch must cover the raster in exactly {groups} groups")
    return FilmDispatch(*extent, groups, profile)


def _workload(dispatch, recipes, scene, rendering, emitter, effects, feedback):
    field_costs={}
    for key,recipe in recipes.items():
        factor=math.prod(recipe["parameters"]["counts"]) if recipe["operator"]=="nw.geom.repeat" else 1
        weight=32 if recipe["operator"]=="nw.geom.displace" else 1
        field_costs[key]=weight+factor*sum(field_costs[child["id"]] for child in recipe["children"])

    # HLSL shades a clipped tile including the bloom halo. Count every
    # in-bounds sample, including samples shared by adjacent groups. All
    # rounded dispatch lanes still execute setup and the tile barrier.
    def samples_on_axis(size, group_count, lanes):
        return sum(min(size, (index + 1) * lanes + radius) - max(0, index * lanes - radius)
                   for index in range(group_count))

    radius = effects.get("bloom", {}).get("radius", 0)
    gx, gy, _ = dispatch.groups
    tx, ty, _ = dispatch.thread_group
    group_count = gx * gy
    lanes = group_count * tx * ty
    pixels = dispatch.width * dispatch.height
    samples = samples_on_axis(dispatch.width, gx, tx) * samples_on_axis(dispatch.height, gy, ty)
    passes = 2 if feedback else 1
    rays_per_sample = (1 + rendering["reflection_bounces"]) * (1 + (len(scene.lights) if rendering["shadows"] else 0))
    steps = rendering["max_steps"]
    fields_per_step = sum(field_costs[obj.geometry] for obj in scene.objects.values())
    # A hit may evaluate six additional field samples for its gradient.
    field_units = passes * samples * rays_per_sample * (steps + 6) * fields_per_step
    # Keep other repeated shader work explicitly bounded and visible. Units
    # are deterministic admission weights, not instructions/ticks or timing.
    tile_slots = group_count * (tx + 2 * radius) * (ty + 2 * radius)
    setup = passes * (group_count if dispatch.profile != "verification-v1" else lanes) * len(scene.objects)
    box_tests = passes * samples * rays_per_sample * len(scene.objects)
    production = dispatch.profile == "production-v1"
    particle_samples = passes * samples * (emitter.count if emitter else 0)
    candidate_tests = particle_samples if production else 0
    particles = passes * group_count * (emitter.count if emitter else 0) if production else particle_samples
    bloom_taps = passes * pixels * (1 + 2 * radius) ** 2
    tonemap_pixels = passes * pixels if "tonemap" in effects else 0
    history_lanes = lanes if feedback else 0
    history_copy_bytes = 2 * pixels * 16 if feedback else 0
    hierarchy_tests = passes * samples * rays_per_sample * (2 * len(scene.objects) - 1) if production else 0
    bindings,lobe_work=film_diffuse_lobes.admission_work(scene,production=production)
    # This whole-frame accounting is also the qualification admission
    # bound. Production rebinds work_units to the real per-pixel proof.
    lobe_units=passes*samples*rendering["samples"]*(1+rendering["reflection_bounces"])*lobe_work
    optics=scene.film_shot_atmosphere if production else ()
    selector,fog,transfer,_=film_atmosphere.costs(optics)
    optics_units=passes*(lanes*selector+samples*rendering["samples"]*fog+pixels*transfer)
    units = (field_units + 4 * hierarchy_tests + 32 * setup + 8 * box_tests + 16 * particles + candidate_tests + 4 * bloom_taps
             + 20 * tonemap_pixels + 32 * history_lanes + history_copy_bytes // 4
             + passes * (16 * lanes + 4 * tile_slots)+lobe_units+optics_units)
    return {
        **({"max_shot_atmosphere_whole_frame_work":optics_units} if optics else {}),
        **({"diffuse_lobe_bindings":bindings,"diffuse_lobe_hit_work":lobe_work,
            "max_diffuse_lobe_whole_frame_work":lobe_units} if bindings else {}),
        "profile": dispatch.profile, "raster": list(dispatch.extent), "thread_group": list(dispatch.thread_group),
        "dispatch_groups": list(dispatch.groups), "rounded_lanes_per_pass": lanes,
        "tile_slots_per_pass": tile_slots,
        "scene_samples_per_pass": samples, "max_scene_passes": passes,
        "max_swept_aabb_tests": hierarchy_tests, "max_rays_per_sample": rays_per_sample, "max_weighted_field_operations": field_units,
        "max_object_frame_initializations": setup, "max_ray_object_candidates": box_tests,
        "max_particle_evaluations": particles, "max_particle_coverage_tests": candidate_tests, "max_bloom_taps": bloom_taps, "max_tonemap_pixels": tonemap_pixels,
        "max_history_composite_lanes": history_lanes, "max_history_copy_bytes": history_copy_bytes,
        "rgba32f_surface_bytes": pixels * 16,
        "work_units": units, "work_limit": WORK_PROFILES[dispatch.profile][2],
    }


def _literal(value: Any) -> str:
    if isinstance(value, (list, tuple)):
        return f"float{len(value)}(" + ",".join(_literal(x) for x in value) + ")"
    value = float(value)
    if not math.isfinite(value) or abs(value) > 1e12:
        raise ValueError("film constant outside the finite shader range")
    text = format(value, ".9g")
    return text if "." in text or "e" in text else text + ".0"


def graph_geometry(document, root) -> tuple[dict, dict]:
    """Resolve the geometry library through actual graph edges."""
    recipes: dict[str, dict] = {}
    start=root.inputs["geometry"][0]
    dependencies=lambda name:(s for _,(s,_) in sorted(document.nodes[name].inputs.items()))
    for identifier in geometry_dag.postorder(start,dependencies,lambda s:s):
        node = document.nodes[identifier]
        if not node.operator_id.startswith("nw.geom."):
            raise ValueError(f"{identifier}: expected a film geometry operator")
        parameters = {}
        for name, tokens in node.params.items():
            if name == "axis":
                parameters[name] = tokens[0]
            elif name in {"offset", "scale", "spacing", "half_extents"}:
                parameters[name] = [float(v) for v in tokens]
            elif name == "counts":
                values = [float(v) for v in tokens]
                if not all(v.is_integer() for v in values):
                    raise ValueError(f"{identifier}: repetition counts must be integers")
                parameters[name] = [int(v) for v in values]
            elif name == "seed":
                parameters[name] = int(float(tokens[0]))
            else:
                parameters[name] = float(tokens[0])
        children=[recipes[source] for source in dependencies(identifier)]
        recipes[identifier]={"id":identifier,"operator":node.operator_id,"version":node.version,"parameters":parameters,"children":children}
    tree=recipes[start]
    return tree, recipes


def _environment(rendering, production):
    if "environment" not in rendering:
        return {}
    value=rendering["environment"]
    if not production or not isinstance(value,dict) or set(value)!={"sky_radiance","ambient_floor"}:
        raise ValueError("film environment requires production-v1 sky_radiance and ambient_floor")
    sky=value["sky_radiance"]
    ambient=value["ambient_floor"]
    if (not isinstance(sky,list) or len(sky)!=3 or any(type(v) not in (int,float) or not 0<=v<=1 for v in sky)
            or type(ambient) not in (int,float) or not 0<=ambient<=1):
        raise ValueError("film environment values must be finite RGB and ambient radiance in [0,1]")
    return value


def admit_film(document, root, **dispatch_options):
    tree, recipes = graph_geometry(document, root)
    settings = json.loads(root.params["production"][0])
    scene_doc = json.loads(root.params["scene"][0])
    budget = settings.get("geometry_budget", {})
    expanded_nodes = 0

    def counted_tree(recipe):
        nonlocal expanded_nodes
        expanded_nodes += 1
        if expanded_nodes > geometry.Budget().max_nodes:
            raise ValueError("film geometry library expansion exceeds its node budget")
        return {**recipe,
                "operator": "nw.geom.union" if recipe["operator"] == LIBRARY else recipe["operator"],
                "children": [counted_tree(child) for child in recipe["children"]]}

    # The aggregate budget accounts for the whole library, including repeated
    # references. The library itself has no field evaluation in the shader.
    production=settings["rendering"].get("work_profile")=="production-v1"
    prepared=(geometry_dag.prepare(tree, recipes.values(), budget) if production else
              geometry.prepare({"schema_version": 1, "root": counted_tree(tree), "budget": budget},historical=True))
    needed={obj.get("geometry") for obj in scene_doc.get("objects",()) if isinstance(obj,dict)}
    bounds={key:geometry.bounds_node(value) for key,value in recipes.items() if key in needed and value["operator"]!=LIBRARY}
    scene = scenes.compile_scene(scene_doc, geometry_bounds={
        key: (value.minimum, value.maximum) for key, value in bounds.items()
    })
    if (scene.shots[0].start_tick != 0 or scene.shots[-1].end_tick != scene.duration_ticks or any(
            a.end_tick != b.start_tick for a, b in zip(scene.shots, scene.shots[1:]))):
        raise ValueError("film shots must be a contiguous, non-overlapping presentation sequence")
    rendering = settings["rendering"]
    dispatch = resolve_dispatch(document, root, rendering=rendering, **dispatch_options)
    steps = rendering["max_steps"]
    ray_length = float(rendering["max_distance"])
    epsilon = float(rendering["epsilon"])
    production = dispatch.profile=="production-v1"
    scene.film_environment = _environment(rendering, production)
    prepare_centers=rendering.get("prepare_mask_centers",False)
    if type(prepare_centers) is not bool or prepare_centers and not production:
        raise ValueError("prepare_mask_centers requires a boolean and production-v1 when enabled")
    scene.film_motion_cache=film_surface_mask.motion_layout(scene) if prepare_centers else {}
    if not production:
        if any(m.surface_mask for m in scene.materials.values()):
            raise ValueError("surface masks require production-v1 film lowering")
        film_diffuse_lobes.require_static_qualification(scene,settings,dispatch.profile)
    if production:
        if (type(steps) is not int or not 1<=steps<=0xfffffffe or not math.isfinite(ray_length)
                or not 0<ray_length<=1e12 or not max(1e-5,ray_length*2**-24)<=epsilon<=0.05):
            raise ValueError("film finite ray steps/distance/epsilon do not ensure float32 forward progress")
        if (type(rendering["samples"]) is not int or not 1<=rendering["samples"]<=0xfffffffe or
            type(rendering["reflection_bounces"]) is not int or not 0<=rendering["reflection_bounces"]<=0xfffffffe or
            type(rendering["shadows"]) is not bool):
            raise ValueError("film samples and reflection_bounces must be finite uint loop counts")
    else:
        if not (type(steps) is int and 1 <= steps <= 128
                and 0 < ray_length <= 128 and 1e-5 <= epsilon <= 0.05):
            raise ValueError("film ray steps, length or epsilon exceed the common limits")
        if (type(rendering["samples"]) is not int or rendering["samples"] != 1
                or type(rendering["shadows"]) is not bool or type(rendering["reflection_bounces"]) is not int
                or rendering["reflection_bounces"] not in (0, 1)):
            raise ValueError("film common pass supports one sample and zero or one reflection bounce")
    if not scene.objects or (dispatch.profile != "production-v1" and (len(scene.objects) > 32 or len(scene.lights) > 8)):
        raise ValueError("film common pass supports 1..32 objects and at most 8 lights")
    if not production and any(geometry.field_lipschitz(recipes[obj.geometry], bounds[obj.geometry].expanded(4 * epsilon)) > MAX_FIELD_GRADIENT
           for obj in scene.objects.values()):
        raise ValueError("film solid gradient bound exceeds the supported trace budget")
    if dispatch.profile != "production-v1" and sum(len(t.keys) for obj in scene.objects.values() for t in obj.tracks.values()) > 128:
        raise ValueError("film common pass animation supports at most 128 object keys")
    emitter = None
    if production:
        timing=scenes.compile_film_timeline(scene,settings.get("transport_script",{}))
        emitter,enabled,lights=film_effects.read(scene,settings,timing)
        if any(scene.materials[lane.material].surface_mask for lane in film_effects.lanes(emitter)):
            raise ValueError("surface masks do not apply to particle sprite materials")
        scene.film_resets=history.reset_ticks(scene,timing)
        scene.film_lanes=(emitter,enabled,lights)
    elif "emitter" in settings.get("particles", {}):
        emitter = particles.compile_emitter(settings["particles"]["emitter"])
        if emitter.count > 128 or emitter.lifetime_steps > 240 or emitter.material not in scene.materials:
            raise ValueError("film particle count, reconstruction window or material exceeds the common contract")
        if emitter.origin_track and (len(emitter.origin_track.keys) > 16 or any(
            not scene.contains_point(key.value) for key in emitter.origin_track.keys
        )):
            raise ValueError("film emitter exceeds its animation key or scene bounds")
    effects = settings.get("effects", {})
    radius = effects.get("bloom", {}).get("radius", 0)
    if type(radius) is not int or radius<0 or (not production and radius>2):
        raise ValueError("film common pass requires a bloom radius in 0..2")
    feedback = history.read_feedback(document)
    if feedback is not None and feedback.film_id != root.node_id:
        raise ValueError("the selected feedback must bind this exact film root")
    scene.film_front_panels=film_front_panel.admit(scene,recipes,profile=dispatch.profile,feedback=feedback is not None)
    if scene.film_front_panels:
        film_front_panel.require_candidate_bounds(scene.film_front_panels,scene.objects,
                                                  _swept_candidate_bounds(scene,bounds,epsilon))
    scene.film_shot_atmosphere=film_atmosphere.parse(
        effects,scene.shots,production=production,feedback=feedback is not None)
    title_source=effects.get("title_layers",[])
    if film_title_layers.authored(effects) and (not production or feedback is not None):
        raise ValueError("title layers and scene_fade require production-v1 without temporal feedback")
    limits=film_resources.policy(rendering) if production else None
    static_limit=min(limits["max_scene_bytes"],nwp.MAX_BLOB_BYTES) if limits else 0
    titles=film_title_layers.parse(title_source,scene.duration_ticks,
                                   work_limit=limits["max_pixel_iterations"] if limits else 0,static_limit=static_limit)
    fade=film_title_layers.parse_scene_fade(effects["scene_fade"],scene.duration_ticks) if "scene_fade" in effects else None
    scene.film_title_layers = titles
    scene.film_scene_fade = fade
    workload = _workload(dispatch, recipes, scene, rendering, emitter, effects, feedback)
    if production:
        scene.film_tree=_bounds_tree(scene,bounds,epsilon)
        scene.film_light_tree=scene_table.ordered_tree(list(scene_table.influence_boxes(scene)))
        targets={o.geometry for o in scene.objects.values() if scene.materials[o.material].surface_mask}
        scene.film_analytic_plans=film_ray_analytic.compile_plans(recipes,targets,byte_budget=static_limit)
        scene.film_mask_envelopes={k:e for k in targets if (e:=film_ray_analytic.fallback_envelope(recipes[k]))}
        workload=film_resources.admit(dispatch,scene,recipes,bounds,rendering,emitter,effects,feedback,workload,_swept_candidate_bounds)
        if titles or fade:
            # Static text never comes from a buffer or per-pixel string
            # scan. Budget the worst case, including every layer blend.
            added = (16+64*len(titles) if titles else 0)+(8 if fade else 0)
            count = workload["work_units"] + added
            film_resources.require("worst pixel traversal and title iterations",count,workload["work_limit"],
                                   "reduce title overlap or select a measured max_pixel_iterations")
            literals=sum(8*len(layer.glyphs) for layer in titles)
            film_resources.require("immutable scene and title constant bytes",
                                   workload["scene_table_bytes"]+workload.get("analytic_constant_bytes",0)
                                   +workload.get("shot_atmosphere_constant_bytes",0)
                                   +workload.get("colored_bloom_constant_bytes",0)
                                   +workload.get("analytic_panel_constant_bytes",0)+literals,static_limit,
                                   "reuse authored text or select a measured max_scene_bytes")
            workload.update(work_units=count, max_display_work_per_pixel=added,
                            title_layers=len(titles), title_literal_bytes=literals)
        import film_numeric
        # The configured scene-table envelope also bounds the offline camera
        # proof's record-sized work units; not a limit on authored shot count.
        visits=min(film_resources.policy(rendering)["max_scene_bytes"], nwp.MAX_BLOB_BYTES)//scene_table.KEY.size
        cpu_check=film_numeric.validate_scene(scene,camera_visit_budget=max(1,visits))
        scene_table.validate_authored_transforms(scene,cpu_check)
    elif workload["work_units"] > workload["work_limit"]:
        raise ValueError(f"film per-frame work {workload['work_units']} exceeds the {dispatch.profile} "
                         f"evaluation budget {workload['work_limit']} for {dispatch.width}x{dispatch.height}")
    return (prepared, recipes, bounds, scene, settings, emitter), dispatch, workload


def read_film(document, root):
    return admit_film(document, root)[0]


def project_inspection_rasters(document, root, dimensions):
    """Static comparisons of the same scene, including disallowed candidates."""
    (_, recipes, _, scene, settings, emitter), _, _ = admit_film(document, root)
    feedback = history.read_feedback(document)
    profile = "inspection-v1"
    max_width, max_height, _ = WORK_PROFILES[profile]
    output = []
    for width, height in dimensions:
        if type(width) is not int or type(height) is not int or not (1 <= width <= 1920 and 1 <= height <= 1080):
            raise ValueError("film raster projections are bounded to 1920x1080")
        groups = ((width + THREAD_GROUP[0] - 1) // THREAD_GROUP[0],
                  (height + THREAD_GROUP[1] - 1) // THREAD_GROUP[1], 1)
        model = _workload(FilmDispatch(width, height, groups, profile), recipes, scene, settings["rendering"],
                          emitter, settings.get("effects", {}), feedback)
        model["within_raster_limits"] = 1 <= width <= max_width and 1 <= height <= max_height
        model["within_work_limit"] = model["work_units"] <= model["work_limit"]
        if scene.film_front_panels:
            model["unsupported_profile"]="analytic_panel requires production-v1"
        elif scene.film_shot_atmosphere:
            model["unsupported_profile"]="shot_atmosphere requires production-v1"
        output.append(model)
    return output


def _sdf(recipe, names, *, production=False, interval_rotation=False):
    p = recipe["parameters"]
    c = [names[x["id"]] for x in recipe["children"]]
    call = lambda i, v="p": f"{c[i]}({v})"
    n = _literal
    op = recipe["operator"].split(".")[-1]
    if op == "sphere":
        return f"return length(p)-{n(p['radius'])};"
    if op == "box":
        return f"return sdBox(p,{n(p['half_extents'])});"
    if op == "cylinder":
        return (f"float2 q=abs(float2(length(p.xz),p.y))-float2({n(p['radius'])},{n(p['half_height'])});"
                "return length(max(q,0))+min(max(q.x,q.y),0);")
    if op == "capsule":
        h = n(p["half_height"])
        return f"p.y-=clamp(p.y,-{h},{h});return length(p)-{n(p['radius'])};"
    if op == "torus":
        return f"return length(float2(length(p.xz)-{n(p['major_radius'])},p.y))-{n(p['minor_radius'])};"
    if op == "translate":
        return f"return {call(0, 'p-' + n(p['offset']))};"
    if op == "scale":
        return f"return {n(min(p['scale']))}*{call(0, 'p/' + n(p['scale']))};"
    if op == "rotate":
        axis = "xyz".index(p["axis"])
        if interval_rotation:
            angle=-math.radians(p["degrees"])
            return f"return {call(0, f'rotateFrozenField(p,{axis}u,{n(math.sin(angle))},{n(math.cos(angle))})')};"
        return f"return {call(0, f'rotateAxis(p,{axis},-radians({n(p["degrees"])}))')};"
    if op in {"union", "intersection", "subtract", "smooth_union"}:
        a, b = call(0), call(1)
        expr = {"union": f"min({a},{b})", "intersection": f"max({a},{b})",
                "subtract": f"max({a},-{b})", "smooth_union": f"smoothMin({a},{b},{n(p.get('k', 0))})"}
        return f"return {expr[op]};"
    if op == "repeat":
        x, y, z = p["counts"]
        center = f"float3({x//2},{y//2},{z//2})"
        if recipe["children"][0]["operator"] in {"nw.geom.sphere","nw.geom.box"}:
            if production:
                low=n([-(dim//2) for dim in (x,y,z)])
                high=n([dim-1-dim//2 for dim in (x,y,z)])
                spacing=n(p["spacing"])
                return (f"precise float3 q=clamp(p/{spacing},{low},{high});"
                        "precise float3 cell=floor(q);"
                        "cell+=step(0.5,q-cell);"
                        f"precise float3 local=p-cell*{spacing};return {call(0,'local')};")
            nearest=[f"clamp(floor(p.{axis}/{n(step)}+{dim//2}+.5),0,{dim-1})" if step else str(dim//2)
                     for axis,dim,step in zip("xyz",(x,y,z),p["spacing"])]
            local="p-(float3("+",".join(nearest)+")-"+center+")*"+n(p["spacing"])
            return f"return {call(0,local)};"
        return (f"float d=1e20; for(uint z=0;z<{z};++z)for(uint y=0;y<{y};++y)for(uint x=0;x<{x};++x){{"
                f"d=min(d,{call(0, f'p-(float3(x,y,z)-{center})*{n(p["spacing"])}')});}}return d;")
    if op in {"twist", "bend"}:
        axis, component, extent = (1, "y", "half_height") if op == "twist" else (2, "x", "half_width")
        angle = f"-radians({n(p['max_degrees'])})*clamp(p.{component}/{n(p[extent])},-1,1)"
        return f"return {call(0, f'rotateAxis(p,{axis},{angle})')};"
    if op == "displace":
        return f"return {call(0)}+{n(p['amplitude'])}*(2*noise3(p*{n(p['frequency'])},{p['seed']}u)-1);"
    raise ValueError(f"{recipe['id']}: unsupported film solid {op}")


def _track(track, default, tick):
    if track is None:
        return _literal(default)
    result = _literal(track.keys[-1].value)
    intervals = list(zip(track.keys, track.keys[1:]))
    for i, (a, b) in reversed(list(enumerate(intervals))):
        if b.interpolation == "step" or b.tick == a.tick:
            value = _literal(a.value)
        else:
            weight = f"saturate(float({tick}-{a.tick}u)/{b.tick-a.tick}.0)"
            if b.interpolation == "smoothstep":
                weight = f"smoothstep(0,1,{weight})"
            value = f"lerp({_literal(a.value)},{_literal(b.value)},{weight})"
        compare = "<" if i == len(intervals) - 1 else "<="
        result = f"({tick}{compare}{b.tick}u?{value}:{result})"
    return f"({tick}<={track.keys[0].tick}u?{_literal(track.keys[0].value)}:{result})"


def film_timing(scene, settings):
    timeline = scenes.compile_film_timeline(scene, settings.get("transport_script", {}))
    _,onsets=film_effects.flashes(scene,settings,timeline)
    return timeline,onsets


def native_proof_ticks(fixed, timeline, light_onsets):
    """The actual finite capture inventory, including automatic obligations."""
    required={"cut","freeze","reverse","resume"}
    requested=[*fixed,*(event["presentation_tick"] for event in timeline.events
                        if event["kind"] in required),*light_onsets]
    if any(type(t) is not int or not 0<=t<=0xffffffff for t in requested):
        raise ValueError("native proof ticks must be exact uint presentation times")
    ticks=sorted(set(requested))
    # Existing shared handoff inventory bound. Fail before any export or
    # capture instead of emitting a sealed bundle the verifier cannot admit.
    if not 1<=len(ticks)<=32:
        raise ValueError(f"film requires 1..32 distinct native proof ticks after cuts, retimes and light onsets; got {len(ticks)}")
    return ticks


def compile_film_song(song, document):
    """Compile the song against the same authored graph as the visual lowering."""
    import nw03_compiler
    import nw13_audio

    active = {node.node_id for node in history.active_nodes(document)}
    roots = [node for node in nw03_compiler._reachable_shader_roots(document)
             if node.operator_id == OPERATOR and node.node_id in active]
    if not roots:
        return nw13_audio.compile_to_nwas(song)
    if len(roots) != 1:
        raise ValueError("procedural film audio requires exactly one reachable film graph")
    _, _, _, scene, settings, _ = read_film(document, roots[0])
    timeline, _ = film_timing(scene, settings)
    bindings = settings.get("audio_cue_bindings", {})
    if not isinstance(bindings, dict) or any(
        not isinstance(note_id, str) or not isinstance(cue_id, str)
        for note_id, cue_id in bindings.items()
    ):
        raise ValueError("film audio cue bindings must map note IDs to cue IDs")
    # Diagnose malformed source before inspecting IDs or cloning tracks.
    nw13_audio.compile_sequence(song)
    seen = set()
    tracks = []
    for track in nw13_audio.expanded_tracks(song):
        notes = []
        for note in track["notes"]:
            note_id = note.get("id")
            if note_id not in bindings:
                notes.append(note)
                continue
            if track.get("bus") != "effect" or note_id in seen:
                raise ValueError(f"film audio binding for {note_id!r} requires one unambiguous effect note")
            seen.add(note_id)
            cue_id = bindings[note_id]
            onsets = timeline.cue_onsets(cue_id)
            if not onsets:
                raise ValueError(f"film audio cue {cue_id!r} is not reached by the authored transport")
            notes.extend({**note, "tick": onset,
                          "id": note_id if len(onsets) == 1 else f"{note_id}@{onset}"} for onset in onsets)
        tracks.append({**track, "notes": notes})
    if bindings.keys() - seen:
        raise ValueError(f"film audio bindings reference missing notes: {sorted(bindings.keys() - seen)}")
    return nw13_audio.compile_to_nwas({**song, "patterns": [], "tracks": tracks})


def _camera(scene):
    if len(scene.shots) > 8:
        raise ValueError("film common pass supports at most eight camera shots")
    lines = []
    for i, shot in enumerate(scene.shots):
        eye = _track(shot.position_track, shot.position, "t")
        target = _track(shot.target_track, shot.target, "t")
        lens = (shot.fov_degrees, shot.aspect, shot.near, shot.far)
        lines.append(f"Camera shot{i}(uint t){{Camera c;"
                     f"c.eye={eye};c.target={target};c.up={_literal(shot.up)};"
                     f"c.lens={_literal(lens)};return c;}}")
    lines.append("Camera cameraAt(uint t){")
    for i in reversed(range(1, len(scene.shots))):
        shot = scene.shots[i]
        lines.append(f"if(t>={shot.start_tick}u){{Camera c=shot{i}(t);")
        if shot.transition != "cut" and shot.transition_ticks:
            t = f"saturate(float(t-{shot.start_tick}u)/{shot.transition_ticks}.0)"
            if shot.transition == "smoothstep":
                t = f"smoothstep(0,1,{t})"
            lines.append(f"if(t<{shot.start_tick+shot.transition_ticks}u){{Camera prev=shot{i-1}(t);float w={t};"
                         "c.eye=lerp(prev.eye,c.eye,w);c.target=lerp(prev.target,c.target,w);}")
        lines.append("return c;}")
    lines.append("return shot0(t);}")
    return "\n".join(lines)


def _objects(scene, bounds, recipes, names, epsilon, *, shared=False):
    objects = list(scene.objects.values())
    indices = {obj.id: i for i, obj in enumerate(objects)}
    lines = [f"#define OBJECT_COUNT {len(objects)}"]
    for i, obj in enumerate(objects):
        pos, rot, scale = (_track(obj.tracks.get(f"transform.{attr}"), getattr(obj, attr), "t")
                           for attr in ("position", "rotation", "scale"))
        lines.append(f"float4x4 local{i}(uint t){{return localInverse({pos},{rot},{scale});}}")
    if shared:
        lines.append("ObjectFrame frameAt(uint index,uint t){ObjectFrame frame=(ObjectFrame)0;switch(index){")
    else:
        lines.append("void setupObjects(uint t,out ObjectFrame objects[OBJECT_COUNT]){")
    for i, obj in enumerate(objects):
        chain = f"local{i}(t)"
        parent = obj.parent
        while parent is not None:
            chain = f"mul({chain},local{indices[parent]}(t))"
            parent = scene.objects[parent].parent
        bound = bounds[obj.geometry].expanded(4 * epsilon)
        lipschitz = geometry.field_lipschitz(recipes[obj.geometry], bound)
        target = "frame" if shared else f"objects[{i}]"
        lines.append((f"case {i}:" if shared else "") +
                     f"{target}.inverse={chain};"
                     f"{target}.low={_literal(bound.minimum)};{target}.high={_literal(bound.maximum)};"
                     f"{target}.stepScale={_literal(0.95/lipschitz)};" + ("break;" if shared else ""))
    lines.append("}return frame;}" if shared else "}")
    # Scalar noinline signatures are valid in DXIL; keeping the shared field
    # specialization out of line controls size across primary/shadow/reflection
    # rays and normal samples without changing runtime dependencies.
    lines.append("[noinline] float objectFieldScalar(uint index,float x,float y,float z){"
                 "float3 p=float3(x,y,z);switch(index){")
    lines.extend(f"case {i}:return {names[obj.geometry]}(p);" for i, obj in enumerate(objects))
    lines.append("default:return 1e20;}}")
    lines.append("float objectField(uint i,float3 p){return objectFieldScalar(i,p.x,p.y,p.z);}")
    lines.append("Material materialAt(uint index){Material m;switch(index){")
    for i, obj in enumerate(objects):
        m = scene.materials[obj.material]
        lines.append(f"case {i}:m.base={_literal(m.base_color[:3])};m.emission={_literal(m.emission)};"
                     f"m.response={_literal((m.roughness,m.metallic,m.specular))};return m;")
    lines.append("default:m.base=0;m.emission=0;m.response=0;return m;}}")
    return "\n".join(lines)


def _field_ids(scene):
    return {name:i for i,name in enumerate(sorted({obj.geometry for obj in scene.objects.values()}))}

def packed_scene(scene, recipes, bounds, epsilon):
    return scene_table.pack(scene,recipes,bounds,_field_ids(scene),scene.film_tree,epsilon)

def _packed_functions(scene,names):
    fields=_field_ids(scene)
    # Share a scalar entry per unique geometry root. Both the normal sampler
    # and the marcher call that entry, not copies of its expanded CSG body.
    # All out-of-line DXIL interfaces are scalar.
    cases=[]
    for i in fields.values():
        cases.append(
            f"case {i}u:{{\n"
            "    [loop] for(uint step=0;step<TRACE_STEPS && t<=end;++step){\n"
            "        if(worldRayDistance(t,scale)>=rayEnd)break;\n"
            "        float3 p=localOrigin+dir*t;\n"
            f"        float d=abs(packedField{i}(p.x,p.y,p.z));\n"
            "        if(d<=EPS)return t;\n"
            "        float following=t+d*stepScale;\n"
            "        if(following<=t)break;\n"
            "        t=following;\n"
            "    }\n"
            "    return -1.0;}")  # Nonnegative local ray interval; -1 is miss.
    return "\n".join((
        f"#define OBJECT_COUNT {len(scene.objects)}u",
        TEMPLATE.with_name("film_camera_table.hlsl").read_text(encoding="utf-8"),
        TEMPLATE.with_name("film_scene_table.hlsl").read_text(encoding="utf-8"),
        film_surface_mask.emit(scene, _literal, motion_cache=scene.film_motion_cache),
        (TEMPLATE.with_name("film_ray_analytic.hlsl").read_text(encoding="utf-8")
         + "\n" + film_ray_analytic.emit(scene.film_analytic_plans,fields,_literal)
         + "\n" + film_ray_analytic.emit_envelopes(scene.film_mask_envelopes,fields,_literal,
                  {key for key,env in scene.film_mask_envelopes.items() if film_ray_intervals.eligible(env)})
         + "\n" + TEMPLATE.with_name("film_ray_intervals.hlsl").read_text(encoding="utf-8")
         + "\n" + film_ray_intervals.emit(scene,fields,_literal,motion_cache=scene.film_motion_cache))
        if any(scene.materials[o.material].surface_mask for o in scene.objects.values()) else "",
        *(f"[noinline] float packedField{i}(float x,float y,float z)"
          f"{{return {names[name]}(float3(x,y,z));}}" for name,i in fields.items()),
        "float objectFieldScalar(uint field,float x,float y,float z){switch(field){",
        *(f"case {i}u:return packedField{i}(x,y,z);" for i in fields.values()),
        "default:return 1e20;}}",
        # Resolve the geometry once per candidate, before its marching loop.
        # The static field call remains shared and no instance-specific code
        # or new resource/quality limit is introduced.
        "[noinline] float marchFieldScalar(uint field,float ox,float oy,float oz,"
        "float dx,float dy,float dz,float t,float end,float stepScale,float scale,float rayEnd){",
        "float3 localOrigin=float3(ox,oy,oz),dir=float3(dx,dy,dz);switch(field){",
        *cases,
        "default:return -1.0;}}",
    ))

def _swept_candidate_bounds(scene, bounds, epsilon):
    """Shared outward-padded authored-order bounds for both broad phases."""
    for obj in scene.objects.values():
        local = bounds[obj.geometry].expanded(8 * epsilon)
        low, high = scenes.swept_object_bounds(scene, obj, (local.minimum, local.maximum))
        # Conservative slack also after decimal literal -> DXIL float rounding.
        slack = max(epsilon, 2e-6 * max(1, *map(abs, low), *map(abs, high)))
        yield tuple(v - slack for v in low), tuple(v + slack for v in high)


def _bounds_tree(scene, bounds, epsilon):
    """A deterministic median-split hierarchy of conservative swept boxes.

    Leaves retain their authored index. The historical path emits a mask;
    production emits stackless skip links and resolves closest ties by index.
    """
    boxes = [(index, low, high) for index, (low, high) in
             enumerate(_swept_candidate_bounds(scene, bounds, epsilon))]

    def split(rows):
        low = tuple(min(row[1][a] for row in rows) for a in range(3))
        high = tuple(max(row[2][a] for row in rows) for a in range(3))
        if len(rows) == 1:
            return low, high, rows[0][0]
        centers = [tuple((a+b)*0.5 for a,b in zip(row[1], row[2])) for row in rows]
        axis = max(range(3), key=lambda a: max(p[a] for p in centers) - min(p[a] for p in centers))
        ordered = sorted(rows, key=lambda row: (row[1][axis]+row[2][axis], row[0]))
        mid = len(ordered)//2
        return low, high, (split(ordered[:mid]), split(ordered[mid:]))
    return split(boxes)


def _broad_phase(scene, bounds, epsilon):
    lines = ["uint candidateMask(float3 origin,float3 ray,float begin,float end){uint mask=0u;"]
    def emit_node(node):
        low, high, payload = node
        lines.append(f"if(boundHit(origin,ray,begin,end,{_literal(low)},{_literal(high)})){{")
        if isinstance(payload, int):
            lines.append(f"mask|=0x{1 << payload:08x}u;")
        else:
            for child in payload:
                emit_node(child)
        lines.append("}")
    emit_node(_bounds_tree(scene, bounds, epsilon))
    return "\n".join([*lines, "return mask;}"])


def _lights(scene, settings, onsets):
    lines = [f"#define LIGHT_COUNT {len(scene.lights)}", "Light lightAt(uint index,uint t){Light light;switch(index){"]
    flash = settings.get("flash")
    for i, light in enumerate(scene.lights.values()):
        intensity = _literal(light.intensity)
        if flash and light.id == flash["light"]:
            duration = flash["duration_ticks"]
            active = " || ".join(f"(t>={onset}u && t<{min(onset+duration, scene.duration_ticks+1)}u)" for onset in onsets)
            intensity = f"(({active})?{intensity}:0)" if active else "0"
        lines.append(f"case {i}:light.position={_literal(light.position)};light.color={_literal(light.color)};"
                     f"light.intensity={intensity};light.range={_literal(light.range)};return light;")
    lines.append("default:light.position=0;light.color=0;light.intensity=0;light.range=1;return light;}}")
    return "\n".join(lines)


def _qualification_particle_code(emitter, scene):
    if emitter is None:
        return "float3 dust(float3 color,float2 uv,float depth,uint action,Camera cam){return color;}"
    # The seeded launch data is generated once. The film shader reconstructs
    # motion directly from the bounded lifetime and its absolute action tick.
    velocities = [_literal(particles._spawn(emitter, i, 0).velocity) for i in range(emitter.count)]
    tint = scene.materials[emitter.material].base_color
    origin = _track(emitter.origin_track, emitter.origin, "spawnTick")
    return f"""
static const float3 launchVelocity[{emitter.count}]={{{','.join(velocities)}}};
float3 dust(float3 color,float2 uv,float depth,uint action,Camera cam){{
    float3 forward=normalize(cam.target-cam.eye), right=normalize(cross(forward,cam.up));
    float3 up=normalize(cross(right,forward));
    float tangent=tan(radians(cam.lens.x)*0.5);
    float alpha=0;
    uint step=action/400u;
    for(uint i=0;i<{emitter.count};++i){{
        uint ageSteps=(step+i)%{emitter.lifetime_steps}u;
        float age=float(ageSteps)/120.0;
        uint spawnTick=(step>=ageSteps?step-ageSteps:0)*400u;
        float3 p={origin}+launchVelocity[i]*age*exp(-{_literal(emitter.drag)}*age)
                 +0.5*{_literal(emitter.gravity)}*age*age-cam.eye;
        float z=dot(p,forward);
        if(z<cam.lens.z || z>cam.lens.w || z>depth+{_literal(emitter.depth_bias)})continue;
        float2 center=0.5+float2(dot(p,right)/cam.lens.y,-dot(p,up))/(2*tangent*z);
        float size=lerp({_literal(emitter.size_start)},{_literal(emitter.size_end)},age/({_literal(emitter.lifetime_steps/120)}));
        float2 delta=(uv-center)*float2(FRAME_WIDTH,FRAME_HEIGHT)/max(0.6,size*FRAME_WIDTH/z);
        alpha=max(alpha,0.8*saturate(1-dot(delta,delta)));
    }}
    return lerp(color,{_literal(tint[:3])},alpha);
}}
"""


def _film_profile_source(template, *, production):
    """Choose only the few profile-specific regions of the shared film shader."""
    # Remove directives and inactive lines before DXC so the reference WARP
    # and inspection paths retain the exact historically qualified input.
    selected = []
    region = None
    seen_else = False
    for line in template.splitlines(keepends=True):
        marker = line.strip()
        if marker in ("// @film-production-only", "// @film-qualification-only"):
            if region is not None:
                raise ValueError("nested film profile template region")
            region = marker == "// @film-production-only"
            seen_else = False
        elif marker == "// @film-profile-else":
            if region is None or seen_else:
                raise ValueError("malformed film profile template branch")
            region, seen_else = not region, True
        elif marker == "// @film-profile-end":
            if region is None:
                raise ValueError("unmatched film profile template directive")
            region = None
        elif region is None or region == production:
            selected.append(line)
    if region is not None:
        raise ValueError("unterminated film profile template region")
    return "".join(selected)


def _film_atmosphere_source(template,rows):
    """Specialize the same Main body without changing unconfigured shader bytes."""
    if not rows:
        return template
    sample_head="float3 sceneSample(int2 pixel,float2 jitter,Camera cam,uint t,uint stateBase,"
    pixel_head="float3 scenePixel(int2 pixel,Camera cam,uint t,uint stateBase,"
    sample_call="sceneSample(pixel,jitter,cam,t,stateBase,"
    pixel_call="value=scenePixel(pixelCoord,cam,t,stateBase,"
    primary="    float3 color=miss(ray);\n    depth=1e20;\n"
    hit="        depth=hit.distance*projection;\n"
    finish="    return color;\n}\n"+pixel_head
    setup="    uint stateBase=preparedBase(t), action=preparedScene.Load(stateBase+56);\n"
    tone=("    color+=bloom*(BLOOM_GAIN/max(neighbors,1u));\n"
          "#if TONEMAP_ENABLED\n"
          "    color=max(color,0)*EXPOSURE;\n"
          "    color=pow(color/(1+color),1.0/GAMMA);\n"
          "#endif\n")
    for old,new in (
        (sample_head,film_atmosphere.emit(rows,_literal)+sample_head+"FilmOptics optics,"),
        (primary,primary+"    float primaryDistance=-1.0;\n"),
        (hit,hit+"        primaryDistance=hit.distance;\n"),
        (finish,"    return filmFog(color,primaryDistance,optics);\n}\n"+pixel_head),
        (pixel_head,pixel_head+"FilmOptics optics,"),
        (sample_call,sample_call+"optics,"),
        (setup,setup+"    FilmOptics optics=filmOptics(t);\n"),
        (pixel_call,pixel_call+"optics,"),
        (tone,"    if((optics.flags&4u)!=0u)color=filmDirectLinear(color);\n"
              "    else {\n"+tone+"    }\n"),
    ):
        template=_specialize_once(template,old,new)
    return template


def emit(document, root, *, entry_point, thread_group=None, dispatch_groups=None, width=None, height=None):
    (_, recipes, bounds, scene, settings, emitter), dispatch, usage = admit_film(
        document, root, thread_group=thread_group, dispatch_groups=dispatch_groups, width=width, height=height,
    )
    feedback = history.read_feedback(document)
    shared = dispatch.profile != "verification-v1"
    production = dispatch.profile == "production-v1"
    # The recipe library organizes scene geometry. Only object-bound solids
    # and their dependencies enter the shader.
    solid_ids=set()
    todo=[obj.geometry for obj in scene.objects.values()]
    while todo:
        identifier=todo.pop()
        if identifier in solid_ids:continue
        solid_ids.add(identifier);todo.extend(c["id"] for c in recipes[identifier]["children"])
    names = {key: f"field{i}" for i, key in enumerate(sorted(solid_ids))}
    frozen_roots={key for key,env in scene.film_mask_envelopes.items() if film_ray_intervals.eligible(env)} if production else set()
    frozen_rotations=set()
    for key in frozen_roots:
        node=recipes[key]
        while node["operator"] in ("nw.geom.translate","nw.geom.rotate"):
            if node["operator"]=="nw.geom.rotate":
                frozen_rotations.add(node["id"])
            node=node["children"][0]
    solid_functions = "\n".join(
        f"float {names[key]}(float3 p){{{_sdf(recipe,names,production=production,interval_rotation=key in frozen_rotations)}}}"
        for key, recipe in recipes.items() if key in solid_ids
    )
    timing, onsets = film_timing(scene, settings)
    def action_expression(span):
        offset = f"(t-{span.start}u)"
        return f"{span.action}u" + ({-1: "-" + offset, 0: "", 1: "+" + offset}[span.speed])
    timeline = "\n".join([
        "uint actionAt(uint t) {",
        *(f"if(t<{span.end}u)return {action_expression(span)};" for span in timing.spans),
        f"return {timing.end_state.action}u; }}",
    ])
    rendering = settings["rendering"]
    effects = settings.get("effects", {})
    tone = effects.get("tonemap", {})
    bloom = effects.get("bloom", {})
    if tone.get("operator", "reinhard") != "reinhard" or not 0.1 <= float(tone.get("gamma", 2.2)) <= 5:
        raise ValueError("film common pass requires Reinhard and gamma in 0.1..5")
    # Bound world ray origins/points from the actual swept tree, authored
    # camera eyes (including transitions) and all finite reflection travel.
    # Large numerical ranges retain the old swept broad phase, not a limit.
    refit_coord_limit = 0.0
    if production:
        eye=max(abs(v) for shot in scene.shots for p in
                ([shot.position]+([k.value for k in shot.position_track.keys] if shot.position_track else []))
                for v in p)
        root_low,root_high,_=scene.film_tree
        extent=max(1.0,eye,*map(abs,root_low),*map(abs,root_high))
        envelope=4*(extent+(rendering["reflection_bounces"]+2)*(rendering["max_distance"]+16*rendering["epsilon"]))
        if math.isfinite(envelope) and envelope<=1048576:
            refit_coord_limit=envelope
    titles=film_title_layers.emit(scene.film_title_layers,_literal)
    template = _film_profile_source(TEMPLATE.read_text(encoding="utf-8"), production=production)
    if scene.film_motion_cache:
        # The same immutable stateBase/action used for every contact in this
        # invocation, including a History predecessor Main. All workgroup
        # lanes initialize before the existing preload barrier and tile loop.
        ready="    uint stateBase=preparedBase(t), action=preparedScene.Load(stateBase+56);\n"
        barrier="#if FILM_CACHE_CAMERA || FILM_CACHE_FRAMES || FILM_CACHE_BVH || FILM_CACHE_LIGHTS\n"
        template=_specialize_once(template,ready,ready+"    prepareFilmMaskCenters(lane,action);\n")
        template=_specialize_once(template,barrier,"#if 1 /* Mask sources require the preload barrier. */\n")
    template=_film_atmosphere_source(template,scene.film_shot_atmosphere)
    if environment:=scene.film_environment:
        template=_specialize_once(template,"float3(0.10,0.14,0.22)",_literal(environment["sky_radiance"]))
        template=_specialize_once(template,"0.025+m.base",_literal(environment["ambient_floor"])+"+m.base")
    composite=_title_composite(scene,"pixel.xy")
    if (post:=film_bloom.selected(scene.film_shot_atmosphere)) and composite:
        main="/* FILM_TITLE_COMPOSITE */"
        template=_specialize_once(template,main,
            "    if(filmBloomConfig(t).active==0u){\n"+composite+"    }\n")
        template=_specialize_once(template,"struct FilmOptics {",
            film_bloom.selector(post,_literal)+"struct FilmOptics {")
    else:
        template=template.replace("/* FILM_TITLE_COMPOSITE */",composite)
    template=_specialize_once(template,"    /* FILM_DIFFUSE_LOBES */\n",film_diffuse_lobes.emit(scene,_literal,production))
    preparation=TEMPLATE.with_name("film_prepare.hlsl").read_text(encoding="utf-8") if production else ""
    template,preparation=film_front_panel.specialize(template,preparation,scene.film_front_panels,scene.objects,_specialize_once)
    return template.replace("/* FILM_SETTINGS */", "\n".join(
        f"#define {key} {val}" for key, val in {
            "FRAME_WIDTH": dispatch.width, "FRAME_HEIGHT": dispatch.height, "TRACE_STEPS": rendering["max_steps"],
            "FILM_DURATION_TICKS": scene.duration_ticks,
            "FILM_CAPTURE_DEPTH": int(feedback is not None),
            "FILM_SHARED_OBJECTS": int(shared),
            "GROUP_X": dispatch.thread_group[0], "GROUP_Y": dispatch.thread_group[1],
            "BLOOM_RADIUS": int(bloom.get("radius", 0)),
            "TRACE_LIMIT": _literal(rendering["max_distance"]), "EPS": _literal(rendering["epsilon"]),
            **({"RAY_SAMPLES":rendering["samples"],
                "FILM_STEP_TICKS":history.STEP_TICKS,
                "FILM_SURFACE_MASKS":int(any(scene.materials[o.material].surface_mask for o in scene.objects.values())),
                "REFIT_COORD_LIMIT":_literal(refit_coord_limit),
                "FILM_CACHE_CAMERA":int(usage["cache_camera"]),
                "FILM_CACHE_FRAMES":int(usage["cache_frames"]),
                "FILM_CACHE_BVH":int(usage["cache_bvh"]),
                "FILM_DIRECT_LIGHTS":int(usage["direct_lights"]),
                "FILM_CACHE_LIGHTS":int(usage["cache_lights"]),
                "FILM_PARTICLE_CHUNK":usage["particle_chunk"]} if production else {}),
            "SHADOWS": int(rendering["shadows"]), "REFLECTIONS": rendering["reflection_bounces"],
            "MISS_RADIANCE": _literal(rendering["miss_radiance"]), "EXPOSURE": _literal(tone.get("exposure", 1)),
            "GAMMA": _literal(tone.get("gamma", 2.2)), "TONEMAP_ENABLED": int("tonemap" in effects),
            "BLOOM_GAIN": _literal(bloom.get("intensity", 0)),
            "BLOOM_THRESHOLD": _literal(bloom.get("threshold", 1)),
        }.items()
    )).replace("/* FILM_DATA */", "\n".join((
        solid_functions, timeline, "" if production else _camera(scene),
        _packed_functions(scene,names) if production else _objects(scene,bounds,recipes,names,rendering["epsilon"],shared=shared),
        f"#define LIGHT_COUNT {len(scene.lights)}u" if production else _lights(scene,settings,onsets),
        "" if production else _qualification_particle_code(emitter,scene),
    )) + ("\n" + titles if titles else "")).replace("/* FILM_PREPARATION */",preparation).replace("/* TILE_PARTICLES */",TEMPLATE.with_name("film_tile_particles.hlsl").read_text(encoding="utf-8")
                 if emitter else "void applyDust(uint lane,uint2 group,int2 corner,uint t,uint stateBase,Camera cam){}").replace("FILM_ENTRY", entry_point)


def _title_composite(scene,coord):
    composite=""
    if scene.film_scene_fade:
        a,b=scene.film_scene_fade
        composite=f"    if(t>{a}u)color*=float({b}u-min(t,{b}u))/{_literal(b-a)};\n"
    if scene.film_title_layers:
        composite+=f"    color=filmTitlePixel(color,{coord},t);\n"
    return composite


def emit_bloom_stage(scene,layout,entry):
    template=TEMPLATE.with_name("film_bloom.hlsl").read_text(encoding="utf-8")
    return film_bloom.emit(template,entry,layout,film_bloom.selected(scene.film_shot_atmosphere),
                           scene.duration_ticks,_literal,film_title_layers.emit(scene.film_title_layers,_literal),
                           _title_composite(scene,"xy"))


def reconstruction_jitter_source():
    """Shared phase for current color, authored History, and its film guides."""
    return TEMPLATE.with_name("nw17_film_jitter.hlsl").read_text(encoding="utf-8")


def _specialize_once(source, old, new):
    # Fail closed if a subsequent edit moves an authored sample, changes the
    # package ABI, or adds another affected sampling site.
    if source.count(old) != 1:
        raise ValueError(f"unrecognized production film source while specializing {old!r}")
    return source.replace(old,new)


def emit_reconstruction(document, root, *, entry_point, **dispatch):
    """Jitter the real production film, including the authored particle overlay.

    No always-on code or shader-identity changes in the independent Common
    path. The caller admits an actual internal-resolution production graph.
    """
    effects=json.loads(root.params["production"][0]).get("effects",{})
    film_title_layers.require_vendor_compatible(effects)
    film_atmosphere.require_vendor_compatible(effects)
    film_surface_mask.require_vendor_status_compatible(json.loads(root.params["scene"][0]))
    source=emit(document, root, entry_point=entry_point, **dispatch)
    if "#define RAY_SAMPLES " not in source:
        raise ValueError("DLSS/DLAA film inputs require the production NFS1 path")
    source=_specialize_once(source, "float3 sceneSample(", reconstruction_jitter_source()+"\nfloat3 sceneSample(")
    source=_specialize_once(source, "(float2(pixel)+jitter)/", "(float2(pixel)+jitter+nw17Jitter(t))/")
    if "float2 delta=(pixel-disc.xy)" in source:
        source=_specialize_once(source, "slot/TILE_WIDTH))+.5;", "slot/TILE_WIDTH))+.5+nw17Jitter(t);")
    return source


def emit_guides(document, root, *, entry_point="FilmGuides", **dispatch):
    """Independent ordinary NWP compute pass; same prepared table and root.

    b0: present tick, previous successful vendor input (UINT_MAX resets),
    x/y jitter in input pixel units (float bits). t0: NFS1, u1: prepared,
    u0: tightly packed float4[internal height][internal width] (no header).
    """
    source=emit_reconstruction(document,root,entry_point=entry_point,**dispatch)
    source=_specialize_once(source, "{ uint presentationTick; }",
                            "{ uint presentationTick, nw17PreviousTick; float2 nw17GuideJitter; }")
    a="float3 sceneSample("
    b="#define TILE_WIDTH"
    if source.count(a)!=1 or source.count(b)!=1:
        raise ValueError("unrecognized production primary sample/tile boundaries")
    source=source[:source.index(a)]+TEMPLATE.with_name("nw17_film_guides.hlsl").read_text(encoding="utf-8")+"\n"+source[source.index(b):]
    if "float2 delta=(pixel-disc.xy)" in source:
        # Accumulate front-to-back coverage in the original tinting order.
        # Neither additive bloom nor reflected light is opaque geometry.
        source=_specialize_once(source, "tile[slot]=lerp(tile[slot],tint,maxCoverage[slot]);",
            "tile[slot].x=lerp(tile[slot].x,1.0,maxCoverage[slot]);")
        source=_specialize_once(source, "+.5+nw17Jitter(t);", "+.5+nw17GuideJitter;")
    tail="    float3 color=tile[local.x+local.y*TILE_WIDTH];"
    if source.count(tail)!=1:
        raise ValueError("unrecognized production tile output")
    return source[:source.index(tail)]+"""    uint slot=local.x+local.y*TILE_WIDTH;
    float3 guide=tile[slot];
    outputImage.Store4((pixel.x+FRAME_WIDTH*pixel.y)*16,
        asuint(float4(nw17DeviceDepth(tileDepth[slot],cam),guide.yz,guide.x)));
}
"""


class FrameOracle:
    """One authored CPU renderer shared by Studio and evidence."""
    def __init__(self, document, root, *, width=None, height=None):
        import nw13_render

        data, dispatch, _ = admit_film(document, root, width=width, height=height)
        prepared, _, _, self.scene, self.settings, self.emitter = data
        self.width, self.height = dispatch.extent
        self.timing, self.onsets = film_timing(self.scene, self.settings)
        self.feedback = history.read_feedback(document)
        self.resets = history.reset_ticks(self.scene, self.timing)
        rendering = self.settings["rendering"]
        self.renderer = nw13_render.Renderer(self.scene, prepared, width=self.width, height=self.height,
                                             production_resources=dispatch.profile=="production-v1",
                                             **self.scene.film_environment, **{
            key: rendering[key] for key in ("max_steps", "samples", "epsilon", "max_distance",
                                            "shadows", "reflection_bounces", "miss_radiance")
        })

    def light_gains(self, tick):
        if self.scene.film_lanes:
            return {key:float(film_effects.active(spans,tick)) for key,spans in self.scene.film_lanes[2].items()}
        flash = self.settings.get("flash")
        if flash:
            return {flash["light"]: float(any(onset <= tick < onset + flash["duration_ticks"] for onset in self.onsets))}
        return {}

    def sample(self, tick, region=None):
        import nw13_production

        tick = max(0, min(tick, self.scene.duration_ticks))
        action = self.timing.at(tick)["action_tick"]
        x0,y0,x1,y1 = region or (0, 0, self.width, self.height)
        if not (0 <= x0 < x1 <= self.width and 0 <= y0 < y1 <= self.height):
            raise ValueError("reference crop outside film raster")
        radius = self.settings.get("effects", {}).get("bloom", {}).get("radius", 0)
        optics=film_atmosphere.at(self.scene.film_shot_atmosphere,tick)
        post=optics.bloom if optics else None
        rect=(x0,y0,x1,y1)
        if post:
            layout=film_bloom.Layout(self.width,self.height)
            (bx,by,br,bb),_=film_bloom.crop_plan(layout,rect)
        else:
            bx,by,br,bb=rect
        left,top,right,bottom = (max(0,bx-radius), max(0,by-radius),
                                 min(self.width,br+radius), min(self.height,bb+radius))
        expanded = left,top,right,bottom
        w,h = right-left,bottom-top
        image, depth = self.renderer.render_region(tick, expanded, action_tick=action,
                                                   light_gain=self.light_gains(tick), fog=optics.fog if optics else None)
        incomplete={i for i in range(w*h) if image[i*4+3]<0}
        for emitter in film_effects.lanes(self.emitter):
            if self.scene.film_lanes and not film_effects.active(self.scene.film_lanes[1][emitter.id],tick):continue
            image = self.renderer.render_particles(image, depth, emitter.to_dict(), tick, action_tick=action,
                                                   film_cycle=True, region=expanded)
        image = (film_atmosphere.direct_transfer(image) if optics and optics.direct else
                 nw13_production._tone_image(self.settings,image,w,h))
        # Tone/particles establish ordinary RGBA, then restore unresolved
        # input dependencies (also any value sampled by the bloom halo).
        for i in incomplete:
            ix,iy=i%w,i//w
            for y in range(max(0,iy-radius),min(h,iy+radius+1)):
                for x in range(max(0,ix-radius),min(w,ix+radius+1)):
                    j=y*w+x
                    image[j*4+3]=-1.
                    depth[j]=-1.
        if post:
            image,depth=film_bloom.compose(layout,post,image,depth,expanded,rect)
        elif expanded != rect:
            indexes = [(y-top)*w+x-left for y in range(y0,y1) for x in range(x0,x1)]
            image = [value for i in indexes for value in image[4*i:4*i+4]]
            depth = [depth[i] for i in indexes]
        film_title_layers.fade_scene(image,tick,self.scene.film_scene_fade)
        film_title_layers.composite(self.scene.film_title_layers,tick,self.width,self.height,image,(x0,y0,x1,y1))
        return image, depth, scenes.camera_state(self.scene, tick, action_tick=action)

    def render_crop(self, tick, region):
        """Final pixels at actual raster centers, with bloom halo and reprojected History."""
        tick = max(0, min(tick, self.scene.duration_ticks))
        pixels, depth, camera = self.sample(tick, region)
        past = history.compatible_tick(tick, self.resets)
        if past is None or not self.feedback or not self.feedback.weight:
            return pixels
        old_cam = scenes.camera_state(self.scene, past, action_tick=self.timing.at(past)["action_tick"])
        lookup = history.history_lookup(camera, old_cam, self.width, self.height)
        x0,y0,x1,_ = region
        w = x1-x0
        queries = [(i, source) for i, d in enumerate(depth)
                   if (source := lookup(x0+i%w, y0+i//w, d)) is not None]
        if not queries:
            return pixels
        # A near-camera disocclusion can scatter a tiny crop over the whole
        # previous frame. Batch close queries, otherwise bound the work per pixel.
        left = min(q[0] for _,q in queries)
        right = max(q[0] for _,q in queries)+1
        top = min(q[1] for _,q in queries)
        bottom = max(q[1] for _,q in queries)+1
        cache = {}
        batch = self.sample(past, (left,top,right,bottom)) if (right-left)*(bottom-top) <= 4*len(depth) else None
        for i,(x,y,z) in queries:
            if batch is not None:
                previous, zbuf, _ = batch
                index = (y-top)*(right-left)+x-left
            else:
                if (x,y) not in cache:
                    cache[x,y] = self.sample(past, (x,y,x+1,y+1))
                previous,zbuf,_ = cache[x,y]
                index = 0
            if zbuf[index]<0:
                pixels[i*4+3]=-1.
            elif abs(zbuf[index]-z) <= self.feedback.depth_tolerance:
                history.blend_sample(pixels, i, previous, index, self.feedback.weight)
        return pixels

    def render(self, tick):
        tick = max(0, min(tick, self.scene.duration_ticks))
        current = self.sample(tick)
        if not self.feedback or not self.feedback.weight:
            return current[0]
        predecessor = history.compatible_tick(tick, self.resets)
        previous = self.sample(predecessor) if predecessor is not None else None
        return history.composite(current, previous, width=self.width, height=self.height,
                                 weight=self.feedback.weight, depth_tolerance=self.feedback.depth_tolerance)


def reference_image(document, root, tick, *, width=None, height=None):
    return FrameOracle(document, root, width=width, height=height).render(tick)


def import_graph(geometry_document, scene_document, production, *, source_name):
    """Import the public film documents into a self-contained editable graph."""
    import nw03_compiler as compiler
    import nw08_editor as editor
    import nwp_package as nwp

    if production["rendering"].get("work_profile")=="production-v1":
        geometry_dag.from_document(geometry_document)
    else:
        geometry.prepare(geometry_document,historical=True)
    camera_scene = scenes.compile_scene(scene_document)
    visible = {obj.geometry for obj in camera_scene.objects.values()}
    nodes = {}
    layout = {}

    def add(identifier, operator, *, params=None, inputs=None, frequency="initialization", residency="logical"):
        if identifier in nodes:
            raise ValueError(f"duplicate film node {identifier}")
        nodes[identifier] = compiler.GraphNode(
            identifier, operator, "1.0.0", frequency, residency,
            params=params or {}, inputs={port: (source, "out") for port, source in (inputs or {}).items()},
        )
        return identifier

    def materialize(recipe,depth,solid):
        identifier=recipe["id"]
        children=[c["id"] for c in recipe.get("children",())]
        operator = recipe["operator"]
        if operator == "nw.geom.union" and not solid:
            operator = LIBRARY
        # Public geometry permits n-ary CSG. The graph ABI uses binary ports.
        if len(children) > 2:
            for i, child in enumerate(children[1:-1], 1):
                name = f"{identifier}_part{i}"
                params = recipe.get("parameters", {})
                children[i] = add(name, operator, params=encode(params), inputs={"a": children[i-1], "b": child})
            children = children[-2:]
        params = encode(recipe.get("parameters", {}))
        ports = ("child",) if len(children) == 1 else ("a", "b")
        node_id = add(identifier, operator, params=params, inputs=dict(zip(ports, children)))
        layout[node_id] = (max(0, 1000 - 200 * depth), len(layout) * 75)
        return node_id

    def encode(params):
        return {name: [str(value) for value in values] if isinstance(values, list) else [str(values)]
                for name, values in params.items()}

    raw=geometry_document["root"]
    entries={};todo=[(raw,0,False)]
    while todo:
        node,depth,solid=todo.pop();solid=solid or node["id"] in visible
        prior=entries.get(id(node))
        if prior and (prior[1] or not solid):continue
        entries[id(node)]=(depth,solid)
        todo.extend((c,depth+1,solid) for c in node.get("children",()))
    for recipe in geometry_dag.postorder(raw,lambda n:n.get("children",()),id):
        materialize(recipe,*entries[id(recipe)])
    root=raw["id"]
    settings = {key: production[key] for key in ("rendering", "particles", "effects", "transport_script", "flash", "flashes", "audio_cue_bindings")
                if key in production}
    temporal = settings.get("effects", {}).get("temporal_feedback")
    if temporal is not None:
        if not isinstance(temporal, dict) or set(temporal) != {"weight", "depth_tolerance"}:
            raise ValueError("temporal feedback requires a weight and depth_tolerance")
        settings["effects"] = {key: value for key, value in settings["effects"].items() if key != "temporal_feedback"}
    settings["geometry_budget"] = geometry_document.get("budget", {})
    params = {key: [json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)]
              for key, value in {"scene": scene_document, "production": settings}.items()}
    add("film", OPERATOR, params=params, inputs={"geometry": root}, frequency="frame")
    if temporal is not None:
        add("corridor_render", history.SOURCE, inputs={"shader": "film"}, frequency="frame", residency="gpu")
        add("scene_feedback", history.OPERATOR, params=encode(temporal), frequency="history", residency="gpu")
        nodes["scene_feedback"].inputs = {port: ("corridor_render", port) for port in history.PORTS}
        nodes["scene_feedback"].history = compiler.HistoryDeclaration(history.STATE_TYPE, history.INITIAL, "on-seek")
        image = ("scene_feedback", "out")
        layout["scene_feedback"] = (1660, 300)
    else:
        add("corridor_render", "nw.render.film", inputs={"shader": "film"}, frequency="frame", residency="gpu")
        image = ("corridor_render", "image")
    add("hotel_screen", "nw.render.present", frequency="frame", residency="gpu")
    nodes["hotel_screen"].inputs["image"] = image
    layout.update({"film": (1220, 300), "corridor_render": (1440, 300), "hotel_screen": (1880 if temporal else 1660, 300)})
    rendering = production["rendering"]
    document = compiler.GraphDocument(1, nwp.COMMON_PROFILE_ID, nwp.COMMON_REQUIREMENTS_DIGEST, {
        "optimization": "O2", "deterministic": "true", "frequency_policy": "strict",
        "nw05_output_width": str(rendering["width"]), "nw05_output_height": str(rendering["height"]),
    }, nodes, source_name, "", layout)
    return editor.emit_graph_text(document)


def compile_inline_ray_payload(document, output, dxc, *, allow_unpinned_dxc=False):
    """Compile the admitted AABB candidate query specialization and its bounds."""
    from dataclasses import replace
    import hashlib
    import nw03_compiler as compiler

    roots = compiler._reachable_shader_roots(document)
    if len(roots) != 1 or roots[0].operator_id != OPERATOR:
        raise ValueError("inline ray lowering requires one reachable film root")
    root = roots[0]
    (_, _, bounds, scene, settings, _), dispatch, workload = admit_film(document, root)
    rendering = settings["rendering"]
    if dispatch.profile != "production-v1" and rendering["max_distance"] > 64.0:
        raise ValueError("inline ray lowering admits rays of at most 64 units")
    shaders, diagnostics = compiler.lower_to_fused_hlsl(
        document, target="cs_6_5", thread_group=dispatch.thread_group,
        dispatch_groups=dispatch.groups, image_width=dispatch.width, image_height=dispatch.height,
    )
    if diagnostics or len(shaders) != 1 or shaders[0].specialization_id != root.node_id:
        raise compiler.CompilerError("film inline ray lowering requires a single compute shader", diagnostics)
    shader = replace(shaders[0], hlsl="#define INLINE_RAY 1\n" + shaders[0].hlsl)
    output.mkdir(parents=True, exist_ok=True)
    dxil_path = output / "film_inline_ray.dxil"
    compiler.compile_generated_shader(shader, dxil_path, dxc_executable=str(dxc),
                                      qualified_shader_model="cs_6_5",
                                      allow_unpinned_dxc=allow_unpinned_dxc)
    dxil = dxil_path.read_bytes()
    tuples = ["{" + ",".join(_literal(value) + "f" for value in (*low, *high)) + "}"
              for low, high in _swept_candidate_bounds(scene, bounds, rendering["epsilon"])]
    header = output / "nw13_inline_ray_payload.h"
    hex_rows = [",".join(f"0x{value:02x}" for value in dxil[start:start+24])
                for start in range(0, len(dxil), 24)]
    as_budget=film_resources.policy(rendering)["max_acceleration_bytes"]
    header.write_text(
        f"#pragma once\n#define NW_FILM_AS_BUDGET {as_budget}ull\n#define NW_FILM_SCENE_TABLE {int(dispatch.profile=='production-v1')}\n#define NW_FILM_PREPARED_TABLE {int(dispatch.profile=='production-v1')}\n#include <d3d12.h>\n"
        "inline constexpr D3D12_RAYTRACING_AABB kFilmRayBounds[]={\n" + ",\n".join(tuples) + "\n};\n"
        "inline constexpr unsigned char kFilmRayDxil[]={\n" + ",\n".join(hex_rows) + "\n};\n",
        encoding="utf-8", newline="\n",
    )
    return {
        "inline_shader_bytes": len(dxil),
        "inline_shader_sha256": "sha256:" + hashlib.sha256(dxil).hexdigest(),
        "payload_sha256": "sha256:" + hashlib.sha256(header.read_bytes()).hexdigest(),
        "bounds_count": len(tuples),
        "film_workload": workload,
        "acceleration_builds": {"bottom": 1, "top": 1, "per_frame": 0},
    }
