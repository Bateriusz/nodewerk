"""Source7 two-group receiver policies over the shared affine scene grammar."""
from dataclasses import dataclass
from types import SimpleNamespace

import nw06_retained as retained
import nw06_retained_motion as motion
import nw06_static_group as group
from nw06_multipart import image_recipe
from nw06_raster import integer, node_values, object_exact, strict_json
from nw06_static_retained import render_fields


@dataclass(frozen=True)
class GroupScene(motion.MotionScene):
    version: int = 6
    deformed: bool = False

    @property
    def caster_mask(self):
        return sum(1 << i for i, receiver in enumerate(self.receivers) if receiver.casts_shadow)


def read_pair(document, render, values, producers, affine):
    deformed = render.version == '11.0.0'
    if values["sampling"] != "uv0_wrap_aniso4_v1" or values["output_view"] != "receiver":
        retained.fail("sampling", "expected the static UV0 receiver contract")
    fields = render_fields(document, render, values, True)
    motion._camera_bound(fields["camera"])
    models = affine["model_transform"], affine["model_transform_aux"]
    if models[0]["clock"] != models[1]["clock"]:
        retained.fail("motion clock", "model clocks differ")
    stages = [stage for track in affine.values() for stage in track["stages"]]
    terms = [term for stage in stages for term in stage["terms"]]
    if len(stages) > 6 or len(terms) > 8 or sum(len(term["keys"]) for term in terms) > 64:
        retained.fail("motion", "aggregate affine budget exceeded")

    materials = strict_json(values["receiver_materials"], render.node_id)
    object_exact(materials, ("version", "rows"), "receiver_materials")
    integer(materials["version"], 2, 2, "receiver_materials.version")
    rows = retained._list(materials["rows"], 2, 2, "receiver_materials.rows")
    groups, images, receivers = [], [], []
    for row, suffix in zip(rows, ("", "_aux"), strict=True):
        at = "receiver" + suffix
        object_exact(row, ("id", "ambient", "mesh_input", "texture_input", "model_input", "casts_shadow"), at)
        ports = ("mesh"+suffix, "texture"+suffix, "model_transform"+suffix)
        if ((row["mesh_input"], row["texture_input"], row["model_input"]) != ports or
                type(row["casts_shadow"]) is not bool):
            retained.fail(at, "expected fixed group roles and a boolean caster flag")
        mesh, texture = (producers[port] for port in ports[:2])
        assembly = group.parse_assembly(retained.node_values(mesh)["recipe"], mesh.node_id, deformed=deformed)
        material = integer(row["id"], 0, 65535, at+".id")
        if material != assembly["material"] or any(r.material == material for r in receivers):
            retained.fail(at, "material must identify precisely its own range")
        receivers.append(SimpleNamespace(material=material, ambient=retained._rgb(row["ambient"], at),
                                         casts_shadow=row["casts_shadow"]))
        groups.append(assembly)
        images.append(image_recipe(strict_json(node_values(texture)["recipe"], texture.node_id), texture.version))
    group.check_totals(groups)
    for model, assembly in zip(models, groups, strict=True):
        motion.check_radius(model, group.checked_radius(assembly))
    return GroupScene(**fields, assembly=tuple(groups), image=tuple(images), ranges=tuple(
        (3*g["triangles"], g["material"], g["source_pass"]) for g in groups),
        triangles=tuple(g["triangles"] for g in groups), receivers=tuple(receivers),
        model_transform=models, scene_translation=affine.get("scene_translation"), deformed=deformed)
