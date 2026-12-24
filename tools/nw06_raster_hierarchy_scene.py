"""Closed editable hierarchy scene reader for Render11 and Render12.

Source equations retain the GenThree BSD attribution in nw06_raster_mesh.py.
Only authored operators and finite derived geometry are accepted. Sharing an
image requires an explicit common producer; allocation identities stay typed.
"""

from dataclasses import dataclass, replace
from math import fsum, gcd

import nw06_indexed_cage as cage
import nw06_raster_skin as skin
import nw06_raster_contract as contract
import nw06_raster_generated as generated
import nw06_raster_hierarchy_post as post
from nw06_raster import (
    _directional, _material_chain, _point_light, _rgb, effective_render_extent,
    fail, integer, mip_layout, node_values, object_exact, strict_json, vector,
)
from nw06_raster_source_scene import Transform
from nw06_source_tcb import read_camera, read_curve
from nwp_raster_hierarchy import output_domain

MIB = 1024 * 1024
MAX_SOURCE_BYTES = 8 * MIB
MAX_ROLE_BYTES = 512 * 1024


@dataclass(frozen=True)
class SceneNode:
    source_id: str
    transform: Transform
    parent: int | None
    bank: int | None = None


@dataclass(frozen=True)
class Group:
    prototype: int
    scene: int
    bank: int


@dataclass(frozen=True)
class HierarchyScene:
    node_id: str
    source_nodes: tuple
    width: int
    height: int
    duration: int
    aspect: tuple
    camera: dict
    prototypes: tuple
    prototype_versions: tuple
    scenes: tuple
    groups: tuple
    banks: tuple
    materials: tuple
    images: tuple
    textures: tuple
    texture_versions: tuple
    lights: tuple
    layers: tuple
    post: post.Recipe
    forecast: dict
    admission: tuple = ()

    @property
    def actor(self):
        return self.prototype_versions.index(1) if 1 in self.prototype_versions else None

    @property
    def viewport(self):
        return output_domain(self.width, self.height, self.aspect, self.post.pool_extent)[0]

    def path(self, scene_id):
        while scene_id is not None:
            node = self.scenes[scene_id]
            yield node
            scene_id = node.parent


def _stage(raw, label):
    row = generated.read_stage(raw, label)
    # Test the authored number, before its binary32 conversion in read_stage.
    for field in ("scale", "rotation_turns", "translation"):
        for value in raw[field]:
            if type(value) not in (int, float) or not float(value * 65536).is_integer():
                fail(label, "affine7 values must lie on the signed Q16 grid")
    return row


def _transform(raw, label):
    object_exact(raw, ("stages",), label, ("position_curve", "rotation_curve"))
    if type(raw["stages"]) is not list or not 1 <= len(raw["stages"]) <= 3:
        fail(label, "expected one to three local affine stages")
    stages = tuple(_stage(row, label) for row in raw["stages"])
    curves = []
    for field, component, bound in (("position_curve", "translation", 64),
                                     ("rotation_curve", "rotation_turns", 32)):
        curve = read_curve(raw[field], label + "." + field, result_bound=bound) if field in raw else None
        if curve is not None and curve.base != stages[-1][component]:
            fail(label, "curve base must equal the last authored local stage")
        curves.append(curve)
    return Transform(stages, *curves)


def _rigid(bank, label):
    for matrix in bank.matrices():
        axes = tuple(row[:3] for row in matrix[:3])
        x, y, z = axes
        cofactor = (y[1]*z[2]-y[2]*z[1], y[2]*z[0]-y[0]*z[2], y[0]*z[1]-y[1]*z[0])
        determinant = fsum(a*b for a, b in zip(x, cofactor, strict=True))
        if abs(determinant-1) > 2**-12 or any(
                abs(fsum(a*b for a, b in zip(left, right, strict=True))-(i == j)) > 2**-12
                for i, left in enumerate(axes) for j, right in enumerate(axes)):
            fail(label, "packed rigid recurrence is outside its invertible basis domain")


def _dense(inputs, prefix, maximum, label):
    found = {name for name in inputs if name.startswith(prefix)}
    expected = tuple(f"{prefix}{i}" for i in range(len(found)))
    if not 1 <= len(found) <= maximum or found != set(expected):
        fail(label, "expected a dense canonical " + prefix + " port prefix")
    return expected


def forecast(scene):
    """Finite role/record/source charge, before emitting any specialization."""
    charges = []
    for bank in scene.banks:
        charges.append(16384 + 512 * bank.count + 2048)
    placements = sum(bank.count for bank in scene.banks)
    charges.extend([8192] * placements)
    for texture in scene.textures:
        edges = sum(sum(map(len, layer["edges"])) for layer in texture["layers"] if layer["type"] == "glyph_outline")
        placed = sum(len(layer["edges"]) for layer in texture["layers"] if layer["type"] == "glyph_outline")
        charges.append(65536 + 2048 * len(texture["layers"]) + 256 * edges + 256 * placed)
        charges.extend([16384] * (len(mip_layout(texture)) - 1))
    if scene.actor is not None:
        charges.extend([65536]*5)
    view = scene.camera["source_euler"]
    camera_keys = len(view.position.keys) + len(view.angles.keys)
    draws = 0
    for group in scene.groups:
        path = tuple(scene.path(group.scene))
        stages = sum(len(node.transform.stages) for node in path)
        keys = camera_keys + sum(len(curve.keys) for node in path for curve in
                                (node.transform.translation, node.transform.rotation) if curve is not None)
        count = scene.banks[group.bank].count * len(scene.materials[group.prototype])
        draws += count
        for _ in range(count):
            charges.extend((32768 + 2048 * stages + 512 * keys + 2048 * len(scene.lights), 16384))
    charges.extend([65536] * (len(scene.post.passes) + 2))
    charges.append(65536 + 512 * sum(len(layer.color.keys) for layer in scene.layers) + 1024)
    roots = len(scene.banks) + placements + len(scene.textures) + draws + 2
    resources = 7 + 2 * len(scene.prototypes) + len(scene.banks) + placements + len(scene.textures)
    bindings = len(scene.banks) + 2 * placements + len(scene.textures) + 3 * draws + 6
    if scene.actor is not None:
        roots += 1
        resources += 2
        bindings += 4
    if len(charges) > 256 or roots > 128 or resources > 64 or bindings > 256:
        fail(scene.node_id, "hierarchy role/root/resource/binding capacity exceeded")
    if max(charges) > MAX_ROLE_BYTES or sum(charges) > MAX_SOURCE_BYTES:
        fail(scene.node_id, "prospective hierarchy HLSL charge exceeds its finite source budget")
    result = dict(role_charges=tuple(charges), source_bytes=sum(charges), roles=len(charges), roots=roots,
                  resources=resources, bindings=bindings, placements=placements, draws=draws)
    if scene.actor is not None:
        mesh_changes = 1 + sum(a.prototype != b.prototype for a,b in zip(scene.groups, scene.groups[1:]))
        pipelines = len(charges) - draws  # Each VS/PS pair has a single graphics pipeline.
        uploads = 1 + 2*len(scene.prototypes)
        dispatches = 3*len(scene.banks) + 4*placements + 3*sum(len(mip_layout(t)) for t in scene.textures)
        result.update(initialization=resources+roots+pipelines+uploads+dispatches,
                      frame_body=3+16+mesh_changes+6*draws+5*(len(scene.post.passes)+2)+7)
    return result


def plan_scene(document, extent):
    """Closed count/source reservation without cage refinement or emission."""
    return read_scene(document, _plan_only=True, _extent=extent)


def read_scene(document, *, _plan_only=False, _extent=None):
    nodes = document.nodes
    presents = [node for node in nodes.values() if node.operator_id == "nw.render.present"]
    if len(presents) != 1:
        fail("hierarchy raster graph", "expected one ordinary present source")
    present, = presents
    visited = {present.node_id}

    def source(consumer, port, operator, version=None, **_):
        edge = consumer.inputs.get(port)
        if edge is None or edge[0] not in nodes:
            fail(consumer.node_id, "missing " + port)
        node = nodes[edge[0]]
        expected = "image" if operator == "nw.render.raster_passes" else "out"
        if edge[1] != expected or node.operator_id != operator or (version is not None and node.version != version):
            fail(consumer.node_id, "unexpected producer on " + port)
        visited.add(node.node_id)
        return node

    render = source(present, "image", "nw.render.raster_passes")
    if render.version not in contract.HIERARCHY_VERSIONS:
        fail(render.node_id, "expected hierarchy renderer")
    skinned = render.version == contract.SKIN_SCENE_VERSION
    mesh_ports = _dense(render.inputs, "mesh_", 4, render.node_id)
    material_ports = _dense(render.inputs, "material_", 4, render.node_id)
    scene_ports = _dense(render.inputs, "scene_", 8, render.node_id)
    light_ports = _dense(render.inputs, "light_", 4, render.node_id)
    object_exact(render.inputs, ("camera", *mesh_ports, *material_ports, *scene_ports, *light_ports), render.node_id)
    if len(mesh_ports) != len(material_ports):
        fail(render.node_id, "mesh and material prefixes must have equal length")
    values = {node.node_id: node_values(node) for node in nodes.values() if contract.is_raster_value(node)}
    if sum(len(value.encode("utf-8")) for row in values.values() for value in row.values() if type(value) is str) > 4*MIB:
        fail(render.node_id, "aggregate raw recipe budget exceeds 4 MiB")
    settings = values[render.node_id]
    duration = integer(settings["duration_ticks"], 1, 0xfffffffe, render.node_id)
    aspect = vector(settings["content_aspect"], 2, 1, 65535, "content aspect", True)
    if gcd(*aspect) != 1:
        fail(render.node_id, "content aspect must be a reduced rational")
    width, height = vector(effective_render_extent(document) if _extent is None else _extent,
                           2, 2, 8192, "output extent", True)
    camera_node = source(render, "camera", "nw.camera.tracked", "4.0.0")
    camera = read_camera(strict_json(values[camera_node.node_id]["recipe"], camera_node.node_id), duration, camera_node.node_id)
    post_recipe = post.read_recipe(strict_json(settings["rgb_filter"], "rgb_filter"))
    output_domain(width, height, aspect, post_recipe.pool_extent)
    layers = post.read_layers(strict_json(settings["screen_layers"], "screen_layers"))
    raw_groups = strict_json(settings["draw_groups"], "draw_groups")
    object_exact(raw_groups, ("version", "prototype_ids"), "draw_groups")
    integer(raw_groups["version"], 1, 1, "draw_groups.version")
    ids = raw_groups["prototype_ids"]
    if type(ids) is not list or len(ids) != len(scene_ports):
        fail(render.node_id, "draw_groups must bind every dense scene port")
    ids = tuple(integer(value, 0, len(mesh_ports)-1, "prototype ID") for value in ids)
    if set(ids) != set(range(len(mesh_ports))):
        fail(render.node_id, "every prototype must have a group owner")

    recipes, versions, prospective_bytes = [], [], 0
    actor = None
    for port in mesh_ports:
        bridge = source(render, port, "nw.residency.generate_mesh", "1.0.0")
        upstream = nodes.get(bridge.inputs.get("mesh", (None,))[0])
        if upstream is not None and upstream.operator_id == skin.OPERATOR:
            if not skinned or actor is not None:
                fail(render.node_id, "only render12 accepts a single skinned prototype")
            node = source(bridge, "mesh", skin.OPERATOR, "1.0.0")
            recipe = values[node.node_id]["recipe"]
            actor = skin.read(recipe, node.node_id)
            skin.clock_words(camera["source_euler"])
            prospective_bytes += actor.layout.immutable_bytes
            recipes.append(recipe)
            versions.append(1)
            continue
        node = source(bridge, "mesh", cage.OPERATOR)
        if node.version not in ("2.0.0", "3.0.0"):
            fail(node.node_id, "hierarchy meshes require cage2 or cage3")
        version = int(node.version[0])
        recipe = values[node.node_id]["recipe"]
        parsed = cage.read(recipe, version=version)
        corners = len(parsed.topology.corners)
        prospective_bytes += 32*corners*4**parsed.passes + 24*corners*4**(parsed.passes-1)
        recipes.append(recipe); versions.append(version)
    if skinned and actor is None:
        fail(render.node_id, "render12 requires exactly one skinned prototype")
    if sum(len(row.encode("utf-8")) for row in recipes) > 2*MIB or prospective_bytes > 8*MIB:
        fail(render.node_id, "prospective cage recipe/payload budget exceeded")
    # The common parsed prefix carries only prototype identities. Complete
    # ownership/count/source admission must precede refinement in both routes.
    prototypes = (None,) * len(recipes)

    textures, texture_versions, image_owner, materials, images = [], [], {}, [], []
    for port in material_ports:
        owners = []

        def material_source(consumer, field, operator, version=None):
            node = source(consumer, field, operator, version)
            if operator == "nw.texture.layered":
                owners.append(node)
            return node

        parsed_images, passes = _material_chain(render, port, material_source, values, duration, True,
                                                source_material=True, hierarchy=True)
        indices = []
        for node, texture in zip(owners, parsed_images, strict=True):
            if node.node_id not in image_owner:
                image_owner[node.node_id] = len(textures)
                textures.append(texture); texture_versions.append(int(node.version[0]))
            indices.append(image_owner[node.node_id])
        materials.append(tuple(passes)); images.append(tuple(indices))
    if len(textures) > 8:
        fail(render.node_id, "hierarchy image directory exceeds eight owners")

    scenes, scene_ids, active, banks, groups = [], {}, set(), [], []
    parent_sources = {node.inputs["parent"][0] for node in nodes.values()
                      if node.operator_key == "nw.scene.affine@7.0.0" and "parent" in node.inputs}

    def affine(node, *, parent=False):
        if node.node_id in active:
            fail(node.node_id, "cycle in affine7 parent chain")
        if parent and "bank" in node.inputs:
            fail(node.node_id, "parent nodes may not own repeat banks")
        if node.node_id in scene_ids:
            return scene_ids[node.node_id]
        active.add(node.node_id)
        if len(active) > 4:
            fail(node.node_id, "hierarchy parent chain exceeds four nodes")
        object_exact(node.inputs, (), node.node_id, ("parent", "bank"))
        parent_id = affine(source(node, "parent", "nw.scene.affine", "7.0.0"), parent=True) if "parent" in node.inputs else None
        transform = _transform(strict_json(values[node.node_id]["transforms"], node.node_id), node.node_id)
        active.remove(node.node_id)
        scene_ids[node.node_id] = len(scenes)
        scenes.append(SceneNode(node.node_id, transform, parent_id))
        if len(scenes) > 12 or sum(len(s.transform.stages) for s in scenes) > 24:
            fail(node.node_id, "affine node/stage capacity exceeded")
        return len(scenes)-1

    for group_id, (port, prototype) in enumerate(zip(scene_ports, ids, strict=True)):
        bridge = source(render, port, "nw.residency.generate_instances", "1.0.0")
        node = source(bridge, "scene", "nw.scene.affine", "7.0.0")
        scene_id = affine(node)
        # A logical leaf may be reused, but each group owns one private runtime
        # bank and leaf row. Parent rows retain their explicit shared identity.
        if scenes[scene_id].bank is not None or node.node_id in parent_sources:
            scene_id = len(scenes)
            scenes.append(replace(scenes[scene_ids[node.node_id]], bank=None))
        if "bank" in node.inputs:
            bank_node = source(node, "bank", "nw.scene.repeated_affine", "2.0.0")
            raw = strict_json(values[bank_node.node_id]["recipe"], bank_node.node_id)
            object_exact(raw, ("steps",), bank_node.node_id)
            if type(raw["steps"]) is not list or len(raw["steps"]) != 1:
                fail(bank_node.node_id, "hierarchy bank requires exactly one repeat step")
            row, = raw["steps"]
            object_exact(row, ("copies", "stage"), bank_node.node_id)
            integer(row["copies"], 1, 32, bank_node.node_id)
            if _stage(row["stage"], bank_node.node_id)["scale"] != (1., 1., 1.):
                fail(bank_node.node_id, "repeat step must have unit scale")
            bank = generated.read_bank(raw, bank_node.node_id)
        else:
            bank = generated.RepeatBank(((generated.IDENTITY,),))
        _rigid(bank, node.node_id)
        banks.append(bank)
        scenes[scene_id] = replace(scenes[scene_id], bank=group_id)
        groups.append(Group(prototype, scene_id, group_id))
    if len(scenes) > 12 or sum(len(s.transform.stages) for s in scenes) > 24 or sum(b.count for b in banks) > 32:
        fail(render.node_id, "expanded hierarchy scene/stage/placement capacity exceeded")
    for group in groups:
        path = []; current = group.scene
        while current is not None:
            path.append(scenes[current]); current = scenes[current].parent
        if len(path) > 4 or sum(len(s.transform.stages) for s in path) > 8 or any(s.bank is not None for s in path[1:]):
            fail(render.node_id, "hierarchy path exceeds its depth/stage/nesting capacity")

    lights, light_ids = [], set()
    for port in light_ports:
        edge = render.inputs[port]
        node = nodes.get(edge[0])
        if node is None or node.node_id in light_ids:
            fail(render.node_id, "lights require distinct ordered producers")
        if node.operator_key == "nw.light.directional@4.0.0":
            source(render, port, "nw.light.directional", "4.0.0")
            light = _directional(values[node.node_id])
            light["specular"] = _rgb(values[node.node_id]["specular"], node.node_id)
            kind = "directional"
        elif skinned:
            fail(node.node_id, "render12 requires directional4 lights")
        elif node.operator_key == "nw.light.point@3.0.0":
            source(render, port, "nw.light.point", "3.0.0")
            light = _point_light(values[node.node_id], node.node_id)
            kind = "point"
        else:
            fail(node.node_id, "hierarchy lights require directional4 or point3")
        light["mask"] = integer(values[node.node_id]["mask"], 1, 0xffffff, node.node_id)
        light_ids.add(node.node_id); lights.append((kind, light))
    if set(nodes) != visited:
        fail(render.node_id, "hierarchy scene contains an unowned node")
    for node in nodes.values():
        if node.history is not None or (node.operator_id.startswith("nw.residency.") and
                                     (node.frequency != "initialization" or node.params)):
            fail(node.node_id, "hierarchy scene requires ordinary stateless source and residency owners")
    scene = HierarchyScene(render.node_id, tuple(sorted(nodes)), width, height, duration, aspect, camera,
                           prototypes, tuple(versions), tuple(scenes), tuple(groups), tuple(banks), tuple(materials),
                           tuple(images), tuple(textures), tuple(texture_versions), tuple(lights), layers, post_recipe, {})
    scene = replace(scene, forecast=forecast(scene))
    if actor is not None:
        scene = replace(scene, forecast=dict(scene.forecast, actor_bytes=actor.layout.immutable_bytes))
    if _plan_only:
        return scene.forecast
    prototypes = tuple(skin.prepare(actor, camera["source_euler"]) if version == 1
                       else cage.bake(recipe, version=version)
                       for recipe, version in zip(recipes, versions, strict=True))
    if sum((len(p.recipe_bytes) if isinstance(p, skin.Prepared) else len(p.vertex_bytes))
           + len(p.index_bytes) for p in prototypes) > 8*MIB or any(
            p.vertices > 65536 or p.index_count > 98304 for p in prototypes):
        fail(render.node_id, "baked cage exceeds hierarchy geometry capacity")
    scene = replace(scene, prototypes=prototypes)
    from nw06_raster_hierarchy_bounds import admit
    return replace(scene, admission=admit(scene))
