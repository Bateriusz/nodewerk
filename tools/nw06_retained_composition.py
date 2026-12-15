"""Finite live geometry/image/model/material/batch closure.

This consumer reuses qualified producer grammars without widening them. The
source-selected composition table is independent of the source-specialized
finite affine bank. No original production data is embedded in this module.
"""
from dataclasses import dataclass
import json
import math
import struct

import nw06_retained as retained
import nw06_retained_contract as contract
import nwp_retained_spatial as spatial
from nw06_retained_aperture import Aperture
import nw06_retained_layout as abi
import nw06_retained_composition_layout as layout
import nw06_retained_motion as motion
import nw06_retained_scalar_curve as scalar_curve
import nw06_retained_surfaces as surfaces
import nw06_static_group as group
from nw06_multipart import image_recipe
from nw06_raster import effective_render_extent, f32, integer, node_values, object_exact, strict_json, vector


@dataclass(frozen=True)
class CompositionScene:
    node_id: str
    source_nodes: tuple
    width: int
    height: int
    duration: int
    aspect: tuple
    assembly: tuple
    image: tuple
    models: tuple
    scene_translation: dict | None
    materials: tuple
    batches: tuple
    camera: dict
    lights: dict
    grade: dict
    plan: layout.TablePlan
    screen_layers: tuple = ()
    version: int = 8
    output_view: str = "receiver"
    spatial_post: spatial.Control | None = None

    @property
    def model_transform(self):
        return self.models[0]  # Shared clock, used by the inherited clock emitter.

    @property
    def shadow_mask(self):
        return self.plan.header[12]

    @property
    def viewport(self):
        if self.aperture is not None:
            return self.aperture.viewport
        a, b = self.aspect
        w, h = min(self.width, self.height*a//b), min(self.height, self.width*b//a)
        return ((self.width-w)//2, (self.height-h)//2, w, h)

    @property
    def aperture(self):
        return Aperture(self.camera['storage'], (self.width, self.height), self.aspect) if self.version in (9,10) else None


def _program_json(text):
    def pairs(rows):
        result = {}
        for key, value in rows:
            if key in result:
                retained.fail("surface_program", "duplicate key "+key)
            result[key] = value
        return result

    def constant(value):
        retained.fail("surface_program", "nonfinite JSON constant "+value)

    try:
        return json.loads(text, object_pairs_hook=pairs, parse_constant=constant,
                          parse_int=lambda value: -0.0 if value == "-0" else int(value))
    except (json.JSONDecodeError, TypeError, RecursionError) as exc:
        retained.fail("surface_program", "invalid JSON: "+str(exc))


def surface_program(text, geometry_count, image_count, model_count):
    raw = _program_json(text)
    object_exact(raw, ("version", "materials", "batches"), "surface_program")
    integer(raw["version"], 1, 1, "surface_program.version")
    materials, ids = [], {}
    samplers = {"uv0_wrap_aniso4_v1": layout.ANISO4,
                "uv0_wrap_trilinear_v1": layout.TRILINEAR,
                "uv0_point_wrap_nomip_v1": layout.POINT}
    for ordinal, row in enumerate(retained._list(raw["materials"], 1, 4, "materials")):
        at = f"materials[{ordinal}]"
        object_exact(row, ("id", "role", "image", "base_rgb", "post_rgb", "sampling", "cull"), at)
        ident = integer(row["id"], 0, 65535, at+".id")
        if ident in ids or row["role"] not in ("lit_mul2", "unlit_mul2"):
            retained.fail(at, "duplicate material ID or unknown role")
        sampler = samplers.get(row["sampling"]) if type(row["sampling"]) is str else None
        if sampler is None or row["cull"] not in ("back", "front"):
            retained.fail(at, "unknown sampling or cull contract")
        role = layout.LIT if row["role"] == "lit_mul2" else layout.UNLIT
        cull = layout.BACK if row["cull"] == "back" else layout.FRONT
        if (role == layout.LIT and (cull != layout.BACK or sampler == layout.POINT)
                or role == layout.UNLIT and sampler != layout.POINT):
            retained.fail(at, "sampling/cull must match the exact material role")
        rgb = [struct.unpack("<3f", struct.pack("<3I", *layout._rgb_words(row[key])))
               for key in ("base_rgb", "post_rgb")]
        materials.append(layout.Material(ident, role, integer(row["image"], 0, image_count-1, at+".image"),
                                         sampler, cull, *rgb))
        ids[ident] = ordinal
    batches = []
    for ordinal, row in enumerate(retained._list(raw["batches"], 1, 12, "batches")):
        at = f"batches[{ordinal}]"
        object_exact(row, ("geometry", "material", "models", "casts_shadow"), at)
        material = integer(row["material"], 0, 65535, at+".material")
        if material not in ids or type(row["casts_shadow"]) is not bool:
            retained.fail(at, "unknown material or nonboolean casts_shadow")
        models = tuple(integer(value, 0, model_count-1, at+".models")
                       for value in retained._list(row["models"], 1, 32, at+".models"))
        batches.append(layout.Batch(integer(row["geometry"], 0, geometry_count-1, at+".geometry"),
                                    ids[material], models, row["casts_shadow"]))
    return tuple(materials), tuple(batches)


def scalar_work(models, camera, plan):
    lanes = tuple(tuple(term['curve'] for stage in recipe['stages'] for term in stage['terms']
                        if term['interpolation'] == 'cubic') for recipe in models)
    bank = (*camera['position'], *camera['rotation_turns'], *(curve for model in lanes for curve in model))
    if len(bank) > scalar_curve.MAX_BANK_LANES or sum(len(curve.keys) for curve in bank) > scalar_curve.MAX_BANK_KEYS:
        retained.fail('composition motion', 'aggregate scalar lane or key budget exceeded')
    camera_visits = model_visits = 0
    for row in plan.draws:
        batch = plan.batches[row[layout.BATCH]]
        selected = plan.instances[batch[3]:batch[3]+batch[4]]
        corners = row[abi.INDEX_COUNT]
        model_visits += corners * sum(len(lanes[index]) for index in selected)
        if row[abi.ROLE] != abi.SHADOW_ROLE:
            camera_visits += len(camera['position'] + camera['rotation_turns']) * corners * len(selected)
    return camera_visits, model_visits


def read(document):
    nodes = document.nodes
    presents = [node for node in nodes.values() if node.operator_id == "nw.render.present"]
    if len(presents) != 1:
        retained.fail("composition closure", "one ordinary Present required")
    present = presents[0]
    if (present.version != "1.0.0" or present.frequency != "frame" or present.residency != "gpu"
            or present.history is not None or present.params or set(present.inputs) != {"image"}):
        retained.fail("composition closure", "ordinary frame/gpu Present v1 required")
    reached = {present.node_id}

    def upstream(consumer, port, operator, versions, output="out", residency="logical"):
        edge = consumer.inputs.get(port)
        node = nodes.get(edge[0]) if edge and len(edge) == 2 else None
        if (node is None or edge[1] != output or node.operator_id != operator or node.version not in versions
                or node.history is not None or node.node_id in reached):
            retained.fail(consumer.node_id, "unexpected or shared producer on "+port)
        if output == "out" and (node.inputs or node.frequency != "initialization" or node.residency != residency):
            retained.fail(node.node_id, "owned recipe must have its declared initialization residency")
        reached.add(node.node_id)
        return node

    render = upstream(present, "image", "nw.render.retained_passes", contract.COMPOSITION_VERSIONS, "image", "gpu")
    source_aperture = render.version != contract.V12
    shell_enabled = render.version in (contract.V14, contract.V15)
    ports = {}
    for prefix, maximum in (("geometry", 4), ("image", 4), ("model", 8)):
        selected = tuple(f"{prefix}_{i}" for i in range(maximum) if f"{prefix}_{i}" in render.inputs)
        if not selected or selected != tuple(f"{prefix}_{i}" for i in range(len(selected))):
            retained.fail("composition closure", "nonempty dense "+prefix+" prefix required")
        ports[prefix] = selected
    expected = {port for values in ports.values() for port in values}
    if (set(render.inputs) not in (expected, expected | {"scene_translation"})
            or render.frequency != "frame" or render.residency != "gpu"):
        retained.fail("composition closure", "undeclared port or renderer residency/frequency")
    values = retained.node_values(render)
    post = spatial.Control.from_source(strict_json(values["spatial_post"], "spatial_post")) if render.version == contract.V15 else None
    if values["output_view"] != "receiver":
        retained.fail("output_view", "composition has only the ordinary receiver view")
    duration = integer(values["duration_ticks"], 1, 0xfffffffe, "duration")
    geometries = []
    for port in ports["geometry"]:
        edge=render.inputs[port]
        candidate=nodes.get(edge[0]) if len(edge)==2 else None
        if shell_enabled and candidate is not None and candidate.operator_id == 'nw.mesh.subdivided_shell':
            import nw06_retained_shell as shell
            node=upstream(render,port,'nw.mesh.subdivided_shell',('1.0.0',))
            geometries.append(shell.recipe(strict_json(retained.node_values(node)['recipe'],port)))
        else:
            node = upstream(render, port, "nw.mesh.assembly", ("3.0.0", "5.0.0"))
            geometries.append(group.parse_assembly(retained.node_values(node)["recipe"], port,
                                                   deformed=node.version == "5.0.0"))
    geometries = tuple(geometries)
    images=[]
    for port in ports['image']:
        node=upstream(render,port,'nw.texture.channels15',('2.0.0','3.0.0') if shell_enabled else ('2.0.0',))
        raw=strict_json(node_values(node)['recipe'],port)
        if node.version=='3.0.0':
            import nw06_retained_dots as dots
            images.append(dots.recipe(raw))
        else:images.append(image_recipe(raw,'2.0.0'))
    images=tuple(images)
    affine = {}
    for port in (*ports["model"], "scene_translation"):
        if port not in render.inputs:
            continue
        versions = ("2.0.0", "4.0.0") if source_aperture and port != "scene_translation" else ("2.0.0",)
        node = upstream(render, port, "nw.scene.affine", versions, residency="cpu")
        if set(node.params) != {"transforms"} or len(node.params["transforms"]) != 1:
            retained.fail(port, "one affine transforms string required")
        version = 4 if node.version == "4.0.0" else 2
        parse = motion.scalar_json if version == 4 else strict_json
        affine[port] = motion.recipe(parse(node.params["transforms"][0], port), duration, port, version=version)
    if reached != set(nodes):
        retained.fail("composition closure", "dead source or foreign dependency")
    models = tuple(affine[port] for port in ports["model"])
    if shell_enabled and any(stage['scale']!=(1.,1.,1.) or stage['rotation_turns']!=(0.,0.,0.) or
            stage['translation']!=(0.,0.,0.) or stage['terms'] for stage in models[0]['stages']):
        retained.fail('shell model','model_0 must be a literal identity without animated terms')
    if any(track["clock"] != models[0]["clock"] for track in affine.values()):
        retained.fail("composition clocks", "all live model and common clocks must agree")
    stages = [stage for track in affine.values() for stage in track["stages"]]
    terms = [term for stage in stages for term in stage["terms"]]
    if (len(stages) > 32 or len(terms) > 32 or
            sum(len(term["keys"]) for term in terms if term['interpolation'] == 'linear') > 256):
        retained.fail("composition motion", "aggregate live affine budget exceeded")
    common = affine.get("scene_translation")
    if common is not None:
        motion._translation_only(common, "scene_translation")
    materials, batches = surface_program(values["surface_program"], len(geometries), len(images), len(models))
    lights = surfaces.lights(strict_json(values["lights"], "lights"))
    shadow_mask = sum(1 << i for i, row in enumerate(lights["rows"]) if row["shadow"])
    plan = layout.plan(tuple(layout.Geometry(g["triangles"], g["material"], g["source_pass"],
                       1 if g.get('shell') else len(g["prototypes"]), 1 if g.get('shell') else len(g["placements"]),
                       3 if g.get('shell') else (2 if g.get("deformed") else 1)) for g in geometries),
                       tuple((image["width"], image["height"],
                              (2 if image.get('version')=='3.0.0' else 1) if shell_enabled else len(image['branches'])) for image in images),
                       materials, batches, len(models), len(lights["rows"]), shadow_mask,version=10 if shell_enabled else 8)
    if source_aperture:
        camera = motion.scalar_camera(motion.scalar_json(values["camera"], "camera"))
        if scalar_curve.LANE_WORK * sum(scalar_work(models, camera, plan)) > scalar_curve.MAX_WORK:
            retained.fail('composition motion', 'additional scalar evaluation exceeds the admitted work budget')
    width, height = effective_render_extent(document)
    integer(width, 2, 8192, "width"); integer(height, 2, 8192, "height")
    aspect = vector(values["content_aspect"], 2, 1, 65535, "aspect", True)
    if math.gcd(*aspect) != 1:
        retained.fail("aspect", "must be reduced")
    if source_aperture:
        aperture = Aperture(camera['storage'], (width, height), aspect)
        if post is not None:
            spatial.Bank.plan(spatial.RESOURCE, abi.TABLE, aperture.storage, aperture.viewport[2:], post)
    # Count/work gates precede expensive exact finite geometry evaluation.
    radii = tuple(None if g.get('shell') else group.checked_radius(g) for g in geometries)
    for batch in batches:
        for model in set(batch.models):
            if radii[batch.geometry] is not None:
                motion.check_radius(models[model], radii[batch.geometry])
    if not source_aperture:
        camera = retained.camera(strict_json(values["camera"], "camera"))
        motion._camera_bound(camera)
    grade = strict_json(values["grade"], "grade"); object_exact(grade, ("c0", "c1", "gain"), "grade")
    grade = dict(c0=retained._rgb(grade["c0"], "grade"), c1=retained._rgb(grade["c1"], "grade"),
                 gain=f32(grade["gain"], 0, 4, "grade"))
    layers = ()
    if values.get("screen_layers"):
        import film_screen_layers
        raw = strict_json(values["screen_layers"], "screen_layers")
        layers = film_screen_layers.parse(raw, duration)
        if (raw["version"] != 2 or len(layers) != 1 or layers[0].blend != "subtract"
                or layers[0].rect != (0, 0, 65536, 65536) or layers[0].interpolation != "linear"
                or len(set(layers[0].base)) != 1 or any(len(set(row)) != 1 for row in layers[0].offsets)):
            retained.fail("screen_layers", "one full-frame linear same-channel subtract v2 layer required")
    scene = CompositionScene(render.node_id, tuple(sorted(nodes)), width, height, duration, aspect, geometries, images,
                             models, common, materials, batches, camera, lights, grade, plan, layers,
                             version=10 if shell_enabled else (9 if source_aperture else 8), spatial_post=post)
    if shell_enabled:
        shell.certify(next(g for g in geometries if g.get('shell')),camera,common,scene.viewport)
    return scene
