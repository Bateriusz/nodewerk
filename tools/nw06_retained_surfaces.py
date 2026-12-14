"""Editable RDL7 static groups, procedural prototypes and ordered surfaces."""
from dataclasses import dataclass
import math
from types import SimpleNamespace

import nw06_retained as retained
import nw06_retained_layout as abi
import nw06_retained_motion as motion
import nw06_retained_surface_layout as layout
import nw06_static_group as group
from nw06_retained_groups import GroupScene
from nw06_multipart import image_recipe
from nw06_raster import effective_render_extent, f32, integer, node_values, object_exact, strict_json, vector


@dataclass(frozen=True)
class SurfaceScene(GroupScene):
    version: int = 7
    prototypes: tuple = ()
    surfaces: tuple = ()
    surface_models: tuple = ()
    surface_materials: tuple = ()
    screen_layers: tuple = ()

    @property
    def shadow_mask(self):
        return sum(1 << i for i, row in enumerate(self.lights["rows"]) if row["shadow"])

    @property
    def batch_rows(self):
        return tuple((row["prototype"], row["material"], row["count"], row["source_pass"])
                     for row in self.surfaces)


def prototype(raw, kind, at):
    import nw06_retained_prototype as wire
    keys = ("version", "kind", "levels") if kind == "box" else (
        "version", "kind", "sectors", "stacks", "uv_scale", "uv_offset")
    object_exact(raw, keys, at)
    integer(raw["version"], 4, 4, at+".version")
    if raw["kind"] != kind:
        retained.fail(at, "prototype is bound to the wrong role")
    if kind == "box":
        result = wire.PrototypeSpec(kind, levels=integer(raw["levels"], 1, 3, at+".levels"))
    else:
        result = wire.PrototypeSpec(kind, sectors=integer(raw["sectors"], 8, 32, at+".sectors"),
            stacks=integer(raw["stacks"], 4, 24, at+".stacks"),
            uv_scale=f32(raw["uv_scale"], .25, 8, at+".uv_scale"),
            uv_offset=vector(raw["uv_offset"], 3, -1, 1, at+".uv_offset"))
    # Canonical construction also checks actual finite triangle/normal/UV math.
    return wire.decode(wire.payload(result, abi.TABLE, 2 if kind == "box" else 3))


def lights(raw):
    at = "surface lights"
    object_exact(raw, ("rows", "shadow_size", "shadow_near", "shadow_bias"), at)
    integer(raw["shadow_size"], 512, 512, at+".shadow_size")
    rows = []
    for row in retained._list(raw["rows"], 1, 8, at):
        object_exact(row, ("id", "position", "rgb", "gain", "range", "shadow"), at)
        if type(row["shadow"]) is not bool:
            retained.fail(at, "shadow must be boolean")
        ident = integer(row["id"], 1, 65535, at+".id")
        if any(other["id"] == ident for other in rows):
            retained.fail(at, "light IDs must be distinct")
        rows.append(dict(id=ident, kind="point", rotation_turns=(0., 0., 0.),
            position=vector(row["position"], 3, -128, 128, at+".position"),
            rgb=retained._rgb(row["rgb"], at+".rgb"), gain=f32(row["gain"], 0, 4, at+".gain"),
            range=f32(row["range"], 1/16, 4096, at+".range"), shadow=row["shadow"]))
    near = f32(raw["shadow_near"], 1/16, .5, at+".shadow_near")
    if sum(row["shadow"] for row in rows) > 4 or any(row["shadow"] and near >= row["range"] for row in rows):
        retained.fail(at, "at most four shadow sets and near strictly inside every shadowed light range")
    return dict(rows=tuple(rows), shadow_size=512, shadow_near=near,
                shadow_bias=f32(raw["shadow_bias"], 0, .0010000000474974513, at+".shadow_bias"))


def _repeat_radius(turns, count):
    """Bound every finite accumulated matrix, including non-orthogonal rounding."""
    from nw06_retained_mesh import rotation
    step = tuple(tuple(motion._round(x) for x in row) for row in rotation(turns))
    matrix = ((1., 0., 0.), (0., 1., 0.), (0., 0., 1.))
    bound = 1.
    for _ in range(count):
        # ||R||_2^2 <= ||R^T R||_infinity, evaluated outward in binary64.
        gram = tuple(tuple(sum(matrix[k][i]*matrix[k][j] for k in range(3))
                           for j in range(3)) for i in range(3))
        bound = max(bound, math.nextafter(math.sqrt(max(sum(abs(x) for x in row) for row in gram)), math.inf))
        matrix = tuple(tuple(motion._round(motion._round(motion._round(matrix[i][0]*step[0][j])+
            motion._round(matrix[i][1]*step[1][j]))+motion._round(matrix[i][2]*step[2][j]))
            for j in range(3)) for i in range(3))
    return bound


def batches(raw, materials, models, prototypes):
    object_exact(raw, ("version", "batches"), "instances")
    integer(raw["version"], 1, 1, "instances.version")
    material_roles = {row["id"]: i for i, row in enumerate(materials)}
    result, used_models, used_roles = [], set(), set()
    prior = 0
    for ordinal, row in enumerate(retained._list(raw["batches"], 1, 12, "instances.batches")):
        at = f"instances.batches[{ordinal}]"
        if type(row) is not dict or row.get("prototype") not in ("body", "shell"):
            retained.fail(at, "expected body or shell prototype")
        shell = row["prototype"] == "shell"
        keys = ("prototype", "material", "model", "count", "batch_scale")
        if shell:
            keys += ("normal_step", "rotation_step_turns")
            if "inner_scale" in row:
                keys += ("inner_scale",)
        object_exact(row, keys, at)
        material = integer(row["material"], 0, 65535, at+".material")
        role = material_roles.get(material, -1)
        if role not in ((1, 2) if shell else (0,)) or role < prior:
            retained.fail(at, "batches must bind opaque, additive0 then additive1 material roles")
        prior = role
        model = integer(row["model"], 0, len(models)-1, at+".model")
        count = integer(row["count"], 1, 32 if shell else 1, at+".count")
        normal_step = f32(row["normal_step"], 0, .01, at+".normal_step") if shell else 0.
        turns = vector(row["rotation_step_turns"], 3, -1, 1, at+".rotation_step_turns") if shell else (0., 0., 0.)
        inner = f32(row.get("inner_scale", 1), 1/16, 4, at+".inner_scale")
        scale = f32(row["batch_scale"], 1/16, 96, at+".batch_scale")
        proto = prototypes[1 if shell else 0]
        import nw06_retained_prototype as wire
        radius = max(math.hypot(*vertex[:3]) for vertex in wire.evaluate(proto))
        radius = math.nextafter((radius+(count-1)*normal_step)*_repeat_radius(turns, count)*inner*scale+1/64, math.inf)
        motion.check_radius(models[model], radius)
        used_models.add(model); used_roles.add(role)
        result.append(dict(prototype=3 if shell else 2, material=material, model=model, count=count,
            normal_step=normal_step, rotation_step_turns=turns, inner_scale=inner,
            batch_scale=scale, source_pass=max(0, role-1)))
    if used_models != set(range(len(models))) or used_roles != {0, 1, 2}:
        retained.fail("instances", "every model and extra material must be live")
    return tuple(result)


def read(document):
    nodes = document.nodes
    presents = [node for node in nodes.values() if node.operator_id == "nw.render.present"]
    if len(presents) != 1:
        retained.fail("surface closure", "one Present required")
    present = presents[0]
    if (present.version != "1.0.0" or present.frequency != "frame" or present.residency != "gpu"
            or present.history is not None or present.params or set(present.inputs) != {"image"}):
        retained.fail("surface closure", "ordinary frame/gpu Present v1 required")
    reached = {present.node_id}

    def upstream(consumer, port, operator, version, output="out", residency="logical"):
        edge = consumer.inputs.get(port)
        node = nodes.get(edge[0]) if edge and len(edge) == 2 else None
        if (node is None or edge[1] != output or node.operator_id != operator or node.version != version
                or node.history is not None or node.node_id in reached):
            retained.fail(consumer.node_id, "unexpected or shared producer on "+port)
        if output == "out" and (node.inputs or node.frequency != "initialization" or node.residency != residency):
            retained.fail(node.node_id, "owned recipe must have the declared initialization residency")
        reached.add(node.node_id)
        return node

    render = upstream(present, "image", "nw.render.retained_passes", "10.0.0", "image", "gpu")
    required = {"mesh", "mesh_aux", "texture", "texture_aux", "model_transform", "model_transform_aux",
                "body", "shell", "texture_add", "texture_add_aux"}
    model_ports = tuple(f"model_{i}" for i in range(8) if f"model_{i}" in render.inputs)
    if (not model_ports or model_ports != tuple(f"model_{i}" for i in range(len(model_ports)))
            or set(render.inputs) not in (required | set(model_ports), required | set(model_ports) | {"scene_translation"})
            or render.frequency != "frame" or render.residency != "gpu"):
        retained.fail("surface closure", "required owned sources and a dense nonempty model prefix")
    values = retained.node_values(render)
    if values["sampling"] != "uv0_wrap_aniso4_v1" or values["output_view"] != "receiver":
        retained.fail("surface sampling", "expected the retained receiver contract")
    duration = integer(values["duration_ticks"], 1, 0xfffffffe, "duration")
    groups = tuple(group.parse_assembly(retained.node_values(upstream(render, port, "nw.mesh.assembly", "3.0.0"))["recipe"], port)
                   for port in ("mesh", "mesh_aux"))
    images = tuple(image_recipe(strict_json(node_values(upstream(render, port, "nw.texture.channels15", "2.0.0"))["recipe"], port), "2.0.0")
                   for port in ("texture", "texture_aux", "texture_add", "texture_add_aux"))
    image_bytes = 0
    for image in images:
        iw, ih = image["width"], image["height"]
        if iw != ih or len(image["branches"]) != 1:
            retained.fail("surface image", "four square one-branch image chains required")
        image_bytes += 16*iw*ih + 4*sum(w*h for _, w, h in abi.static_mip_layout(iw, ih))
    if image_bytes > 64*1024*1024:
        retained.fail("surface image", "aggregate image chains exceed 64 MiB")
    prototypes = tuple(prototype(strict_json(retained.node_values(upstream(render, port, "nw.mesh.assembly", "4.0.0"))["recipe"], port), kind, port)
                       for port, kind in (("body", "box"), ("shell", "sphere")))
    affine = {}
    for port in ("model_transform", "model_transform_aux", *model_ports, "scene_translation"):
        if port not in render.inputs:
            continue
        node = upstream(render, port, "nw.scene.affine", "2.0.0", residency="cpu")
        if set(node.params) != {"transforms"} or len(node.params["transforms"]) != 1:
            retained.fail(port, "one affine transforms string required")
        affine[port] = motion.recipe(strict_json(node.params["transforms"][0], port), duration, port)
    if reached != set(nodes):
        retained.fail("surface closure", "dead source or foreign dependency")
    if any(track["clock"] != affine["model_transform"]["clock"] for track in affine.values()):
        retained.fail("surface clocks", "all live model and common clocks must agree")
    stages = [stage for track in affine.values() for stage in track["stages"]]
    terms = [term for stage in stages for term in stage["terms"]]
    if len(stages) > 32 or len(terms) > 32 or sum(len(term["keys"]) for term in terms) > 256:
        retained.fail("surface motion", "aggregate live affine budget exceeded")
    common = affine.get("scene_translation")
    if common is not None:
        motion._translation_only(common, "scene_translation")
    materials = strict_json(values["receiver_materials"], "receiver_materials")
    object_exact(materials, ("version", "rows"), "receiver_materials")
    integer(materials["version"], 3, 3, "receiver_materials.version")
    rows = retained._list(materials["rows"], 5, 5, "receiver_materials.rows")
    ids = [integer(row["id"], 0, 65535, "material.id") for row in rows]
    if len(set(ids)) != 5:
        retained.fail("materials", "five distinct material IDs required")
    receivers = []
    for i, suffix in enumerate(("", "_aux")):
        row = rows[i]
        object_exact(row, ("id", "role", "ambient", "mesh_input", "texture_input", "model_input", "casts_shadow"), "lit material")
        if (row["role"] != "lit" or (row["mesh_input"], row["texture_input"], row["model_input"]) !=
                ("mesh"+suffix, "texture"+suffix, "model_transform"+suffix) or type(row["casts_shadow"]) is not bool
                or row["id"] != groups[i]["material"]):
            retained.fail("lit material", "incorrect owned group roles")
        receivers.append(SimpleNamespace(material=row["id"], ambient=retained._rgb(row["ambient"], "ambient"),
                                         casts_shadow=row["casts_shadow"]))
        motion.check_radius(affine["model_transform"+suffix], group.checked_radius(groups[i]))
    object_exact(rows[2], ("id", "role", "rgb8"), "opaque material")
    if rows[2]["role"] != "opaque":
        retained.fail("opaque material", "wrong role")
    opaque = dict(id=rows[2]["id"], role="opaque", rgb8=vector(rows[2]["rgb8"], 3, 0, 255, "opaque.rgb8", True))
    extras = [opaque]
    for i, port in enumerate(("texture_add", "texture_add_aux")):
        row = rows[3+i]
        object_exact(row, ("id", "role", "pass", "texture_input"), "additive material")
        if row["role"] != "additive" or row["texture_input"] != port or type(row["pass"]) is not int or row["pass"] != i:
            retained.fail("additive material", "wrong pass or owned image role")
        extras.append(dict(row))
    models = tuple(affine[port] for port in model_ports)
    surfaces = batches(strict_json(values["instances"], "instances"), extras, models, prototypes)
    group.check_totals(groups)
    triangles = tuple(g["triangles"] for g in groups) + tuple(p.triangles for p in prototypes)
    single_view = sum(triangles[:2]) + sum(triangles[row["prototype"]]*row["count"] for row in surfaces)
    submitted = lights(strict_json(values["lights"], "lights"))
    shadow_mask = sum(1 << i for i, row in enumerate(submitted["rows"]) if row["shadow"])
    caster_mask = sum(1 << i for i, row in enumerate(receivers) if row.casts_shadow)
    ranges = tuple((3*g["triangles"], g["material"], g["source_pass"]) for g in groups)
    wire_rows = layout.draw_rows(ranges, triangles, tuple((r["prototype"], r["material"], r["count"], r["source_pass"])
        for r in surfaces), len(submitted["rows"]), shadow_mask, caster_mask)
    if (sum(len(g["prototypes"]) for g in groups)+2 > 64 or sum(triangles) > 16384
            or sum(len(g["placements"]) for g in groups)+sum(r["count"] for r in surfaces) > 2048
            or single_view > 131072 or sum(r[abi.INDEX_COUNT]//3*r[abi.INSTANCE_COUNT] for r in wire_rows) > 262144
            or len(wire_rows) > abi.MAX_DRAWS):
        retained.fail("surface capacity", "aggregate prototypes, placements, draws or triangle work exceeded")
    camera = retained.camera(strict_json(values["camera"], "camera")); motion._camera_bound(camera)
    grade = strict_json(values["grade"], "grade"); object_exact(grade, ("c0", "c1", "gain"), "grade")
    grade = dict(c0=retained._rgb(grade["c0"], "grade"), c1=retained._rgb(grade["c1"], "grade"),
                 gain=f32(grade["gain"], 0, 4, "grade"))
    width, height = effective_render_extent(document)
    integer(width, 2, 8192, "width"); integer(height, 2, 8192, "height")
    aspect = vector(values["content_aspect"], 2, 1, 65535, "aspect", True)
    if math.gcd(*aspect) != 1:
        retained.fail("aspect", "must be reduced")
    layers = ()
    if values.get("screen_layers"):
        import film_screen_layers
        raw = strict_json(values["screen_layers"], "screen_layers")
        layers = film_screen_layers.parse(raw, duration)
        if (raw["version"] != 2 or len(layers) != 1 or layers[0].blend != "subtract"
                or layers[0].rect != (0, 0, 65536, 65536) or layers[0].interpolation != "linear"
                or len(set(layers[0].base)) != 1 or any(len(set(row)) != 1 for row in layers[0].offsets)):
            retained.fail("screen_layers", "one full-frame linear same-channel subtract v2 layer required")
    return SurfaceScene(node_id=render.node_id, source_nodes=tuple(sorted(nodes)), width=width, height=height,
        duration=duration, aspect=aspect, assembly=groups, image=images, camera=camera, lights=submitted, grade=grade,
        ranges=ranges, triangles=triangles, receivers=tuple(receivers),
        model_transform=(affine["model_transform"], affine["model_transform_aux"]), scene_translation=common,
        prototypes=prototypes, surfaces=surfaces, surface_models=models, surface_materials=tuple(extras), screen_layers=layers)


def lower_program(document, scene, extent=None):
    from nw06_retained_surface_program import lower
    return lower(document, scene, extent)
