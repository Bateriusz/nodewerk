"""Read the source-clock raster scene with ordered repeated and independent draws."""

from dataclasses import dataclass
from math import fsum, gcd, hypot

import nw06_indexed_cage as cage
import nw06_raster_contract as contract
import nw06_raster_generated as generated
from nw06_raster import (
    RasterScene, _directional, _material_chain, _rgb, effective_render_extent,
    fail, integer, node_values, object_exact, strict_json, vector,
)
from nw06_raster_motion import read_euler_camera, read_source_curve
from nw06_raster_spatial import read_source_recipe
import film_screen_layers


@dataclass(frozen=True)
class Transform:
    stages: tuple
    translation: object | None
    rotation: object | None


@dataclass(frozen=True)
class DrawOwner:
    transform: Transform
    mesh: int
    bank: int
    images: tuple
    materials: tuple


@dataclass(frozen=True)
class SourceScene:
    node_id: str
    source_nodes: tuple
    width: int
    height: int
    duration: int
    aspect: tuple
    camera: dict
    prototypes: tuple
    owners: tuple
    banks: tuple
    rotor: Transform
    lights: tuple
    textures: tuple
    layers: tuple
    post: object

    @property
    def viewport(self):
        return RasterScene.viewport.fget(self)


def _transform(raw, label):
    object_exact(raw, ("stages",), label, ("position_keys", "rotation_keys"))
    if type(raw["stages"]) is not list or not 1 <= len(raw["stages"]) <= 3:
        fail(label, "expected one to three source affine stages")
    stages = tuple(generated.read_stage(row, label) for row in raw["stages"])
    last = stages[-1]
    translation = rotation = None
    if "position_keys" in raw:
        translation = read_source_curve(raw["position_keys"], list(last["translation"]), label + ".translation")
        if any(max(abs(lo), abs(hi)) > 64 for lo, hi in translation.bounds):
            fail(label, "source translation exceeds the finite position domain")
    if "rotation_keys" in raw:
        rotation = read_source_curve(raw["rotation_keys"], list(last["rotation_turns"]), label + ".rotation")
        if any(max(abs(lo), abs(hi)) > 32 for lo, hi in rotation.bounds):
            fail(label, "source rotation exceeds the finite turn domain")
    return Transform(stages, translation, rotation)


def _radius(transform, radius, normal_radius):
    margin = 1 + 2**-16
    for i, stage in enumerate(transform.stages):
        extent = hypot(*stage["translation"])
        if i == len(transform.stages) - 1 and transform.translation is not None:
            extent = hypot(*(max(abs(lo), abs(hi)) for lo, hi in transform.translation.bounds))
        radius = radius * max(stage["scale"]) * margin + extent
        normal_radius = normal_radius / min(stage["scale"]) * margin
        if radius > 128 or normal_radius > 128:
            fail("source transform", "intermediate position or normal exceeds the finite domain")
    return radius, normal_radius


def _admit(scene):
    # The admitted banks are built from unit-scale SRT powers. Check the packed
    # products as well, leaving a conservative margin for ordered GPU dot math
    # before the inverse-transpose cofactor division or direction normalization.
    for bank in scene.banks:
        for matrix in bank.matrices():
            axes = tuple(row[:3] for row in matrix[:3])
            x, y, z = axes
            cofactor = (y[1]*z[2]-y[2]*z[1], y[2]*z[0]-y[0]*z[2], y[0]*z[1]-y[1]*z[0])
            determinant = fsum(a*b for a,b in zip(x,cofactor,strict=True))
            if abs(determinant-1) > 2**-12 or any(
                    abs(fsum(a*b for a,b in zip(left,right,strict=True)) - (i == j)) > 2**-12
                    for i,left in enumerate(axes) for j,right in enumerate(axes)):
                fail("source bank", "packed rigid recurrence is outside its invertible basis domain")
    actor, pillow, carrier, room = scene.prototypes
    for proto in (actor, pillow):
        if proto.vertices > 8192 or proto.index_count > 65536:
            fail("source cage", "prototype exceeds the ordinary draw capacities")
    for proto in (carrier, room):
        if len(proto.vertices) > 8192 or len(proto.indices) > 65536:
            fail("generated box", "prototype exceeds the ordinary draw capacities")
    for i, owner in enumerate(scene.owners):
        proto = scene.prototypes[owner.mesh]
        if isinstance(proto, cage.BakedCage):
            mesh_radius = proto.radius / cage.Q
            uv_radius = proto.uv_radius / cage.Q
        else:
            mesh_radius = max(hypot(*p) for p in proto.levels[-1].positions)
            uv_radius = max(hypot(*uv) for _, *uv in proto.vertices)
        bank = scene.banks[owner.bank]
        stage_radius, normal_radius = _radius(owner.transform, 0, 1)
        if i < 2:
            for row in bank.matrices():
                extent = hypot(*row[3][:3])
                world, normal = _radius(scene.rotor, mesh_radius * _scale_bound(owner.transform) + stage_radius + extent,
                                        normal_radius)
                _admit_materials(scene, owner, world, normal, uv_radius)
        elif i < 4:
            for row in bank.matrices():
                extent = hypot(*row[3][:3])
                world, normal = _radius(owner.transform, mesh_radius + extent, 1)
                world, normal = _radius(scene.rotor, world, normal)
                _admit_materials(scene, owner, world, normal, uv_radius)
        else:
            world, normal = _radius(owner.transform, mesh_radius, 1)
            _admit_materials(scene, owner, world, normal, uv_radius)


def _scale_bound(transform):
    amount = 1.
    for stage in transform.stages:
        amount *= max(stage["scale"]) * (1 + 2**-16)
    return amount


def _admit_materials(scene, owner, world, normal, uv):
    view = world / 4 + scene.camera["source_euler"].eye_radius
    if view >= 128:
        fail("camera", "source view extent exceeds the finite raster domain")
    for material in owner.materials:
        magnitude = normal if material["normal_mode"] == "source" else 1.
        bounds = {"uv0": uv, "camera_position": view*4, "camera_normal": magnitude,
                  "camera_reflection": 2*magnitude*magnitude+1}
        bound = bounds[material["coordinates"]] * max(map(abs, material["uv_scale"]))
        if bound * (1 + 2**-16) + hypot(*material["uv_translation"]) > 1024:
            fail("material", "source projection coordinates exceed the finite raster domain")


def read_source_scene(document):
    nodes = document.nodes
    presents = [node for node in nodes.values() if node.operator_id == "nw.render.present"]
    if len(presents) != 1:
        fail("source raster graph", "expected one ordinary present source")
    present, = presents
    visited = {present.node_id}

    def source(consumer, port, operator, version=None, *, shared=False):
        edge = consumer.inputs.get(port)
        if edge is None or edge[0] not in nodes:
            fail(consumer.node_id, "missing " + port)
        node = nodes[edge[0]]
        expected = "image" if operator == "nw.render.raster_passes" else "out"
        if edge[1] != expected or node.operator_id != operator or (version is not None and node.version != version):
            fail(consumer.node_id, "unexpected producer on " + port)
        if node.node_id in visited and not shared:
            fail(consumer.node_id, "source owner is reused on " + port)
        visited.add(node.node_id)
        return node

    render = source(present, "image", "nw.render.raster_passes", contract.SOURCE_SCENE_VERSION)
    object_exact(render.inputs, tuple(contract.operator_spec(render)[2]), render.node_id)
    values = {node.node_id: node_values(node) for node in nodes.values() if contract.is_raster_value(node)}
    settings = values[render.node_id]
    duration = integer(settings["duration_ticks"], 1, 0xfffffffe, render.node_id + ".duration")
    aspect = vector(settings["content_aspect"], 2, 1, 65535, "content aspect", True)
    if gcd(*aspect) != 1:
        fail(render.node_id, "content aspect must be a reduced rational")
    width, height = effective_render_extent(document)
    vector((width, height), 2, 2, 8192, "output extent", True)
    camera_node = source(render, "camera", "nw.camera.tracked", "3.0.0")
    camera = read_euler_camera(strict_json(values[camera_node.node_id]["recipe"], camera_node.node_id), duration,
                               camera_node.node_id)
    prototypes = []
    for port in ("mesh_cage", "mesh_cage_aux"):
        bridge = source(render, port, "nw.residency.generate_mesh", "1.0.0")
        indexed = source(bridge, "mesh", cage.OPERATOR, "2.0.0")
        prototypes.append(cage.bake(values[indexed.node_id]["recipe"], version=2))
    prototypes.extend(generated.read_box(render, port, source, values) for port in ("mesh", "mesh_aux"))
    textures, materials = [], []
    for port in ("material_cage", "material_cage_aux", "material", "material_aux"):
        images, passes = _material_chain(render, port, source, values, duration, True, source_material=True)
        expected = 1 if port == "material" else 2
        if len(passes) != expected:
            fail(render.node_id, "source material pass count differs on " + port)
        materials.append((tuple(range(len(textures), len(textures) + len(images))), tuple(passes)))
        textures.extend(images)

    banks, owners = [], []
    for i, (port, mesh) in enumerate((("scene_cage", 0), ("scene_cage_aux", 1), ("scene", 2),
                                        ("scene_extra", 2), ("scene_aux", 3))):
        bridge = source(render, port, "nw.residency.generate_instances", "1.0.0")
        node = source(bridge, "scene", "nw.scene.affine", "6.0.0")
        object_exact(node.inputs, ("bank",) if i < 4 else (), node.node_id)
        transform = _transform(strict_json(values[node.node_id]["transforms"], node.node_id), node.node_id)
        if i < 2 and (transform.translation is not None or transform.rotation is not None):
            fail(node.node_id, "repeated cage local transforms are fixed")
        if i in (2, 3) and (transform.translation is None or transform.rotation is not None):
            fail(node.node_id, "each repeated box requires its own translation curve")
        if i == 4 and (transform.rotation is None or transform.translation is not None):
            fail(node.node_id, "room requires its independent rotation curve")
        bank_id = 0 if i < 2 else 1 if i < 4 else 2
        if i < 4:
            bank = source(node, "bank", "nw.scene.repeated_affine", "2.0.0", shared=True)
            if i % 2 == 0:
                if any(existing.node_id == bank.node_id for existing, _ in banks):
                    fail(bank.node_id, "different repeat banks require distinct producers")
                raw = strict_json(values[bank.node_id]["recipe"], bank.node_id)
                repeat = generated.read_bank(raw, bank.node_id)
                if repeat.count != (3 if i == 0 else 72) or any(row["stage"]["scale"] != [1, 1, 1]
                                                               for row in raw["steps"]):
                    fail(bank.node_id, "source bank requires the admitted rigid recurrence and exact extent")
                banks.append((bank, repeat))
            elif bank.node_id != banks[bank_id][0].node_id:
                fail(bank.node_id, "repeated owners must share the same immutable bank")
        owners.append(DrawOwner(transform, mesh, bank_id, *materials[mesh]))
    rotor_node = source(render, "rotor", "nw.scene.affine", "6.0.0")
    object_exact(rotor_node.inputs, (), rotor_node.node_id)
    rotor = _transform(strict_json(values[rotor_node.node_id]["transforms"], rotor_node.node_id), rotor_node.node_id)
    if rotor.rotation is None or rotor.translation is not None or any(row["scale"] != (1., 1., 1.) for row in rotor.stages):
        fail(rotor_node.node_id, "shared rotor requires a rigid tracked rotation")
    lights = []
    for port in ("light", "light_aux"):
        light = source(render, port, "nw.light.directional", "4.0.0")
        value = values[light.node_id]
        lights.append({**_directional(value), "specular": _rgb(value["specular"], light.node_id),
                       "mask": integer(value["mask"], 1, 0xffffff, light.node_id + ".mask")})
    layers = film_screen_layers.parse(strict_json(settings["screen_layers"], "screen_layers"), duration,
                                      max_version=1) if "screen_layers" in settings else ()
    if len(layers) > 1 or any(layer.blend != "multiply" for layer in layers):
        fail(render.node_id, "at most one final multiply layer")
    post = read_source_recipe(strict_json(settings["rgb_filter"], "rgb_filter"))
    if set(nodes) != visited:
        fail(render.node_id, "source scene contains an unowned node")
    for node in nodes.values():
        if node.history is not None or (node.operator_id.startswith("nw.residency.") and
                                     (node.frequency != "initialization" or node.params)):
            fail(node.node_id, "source scene requires ordinary stateless source and residency owners")
    scene = SourceScene(render.node_id, tuple(sorted(nodes)), width, height, duration, aspect, camera,
                        tuple(prototypes), tuple(owners), tuple(repeat for _, repeat in banks) +
                        (generated.RepeatBank(((generated.IDENTITY,),)),), rotor, tuple(lights), tuple(textures), layers, post)
    if min(scene.viewport[2:]) < 1:
        fail(render.node_id, "aspect produces an empty viewport")
    _admit(scene)
    return scene


def lower_source_scene(scene, document, extent):
    from nw06_raster_source_program import lower

    return lower(scene, document, extent)
