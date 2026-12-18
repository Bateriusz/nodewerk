"""Editable source closure for procedural retained composition v16."""
from dataclasses import dataclass
from types import SimpleNamespace

import nw06_retained as retained
import nw06_retained_composition as composition
import nw06_retained_composition_v12_layout as layout
import nw06_retained_contract as contract
import nw06_retained_dots as dots
import nw06_retained_image_program as images
import nw06_retained_layout as abi
import nw06_retained_pose_bank as poses
import nwp_retained_outward as outward_wire
import nw06_retained_procedural as procedural
import nw06_retained_shell as shell
import nw06_retained_surfaces as surfaces
import nwp_retained_spatial as spatial
from nw06_raster import effective_render_extent, f32, integer, object_exact, strict_json, vector
from nw06_retained_aperture import Aperture


@dataclass(frozen=True)
class Scene:
    node_id: str
    source_nodes: tuple
    duration: int
    aperture: Aperture
    projection: tuple
    pose: poses.PoseBank
    assembly: tuple
    image: tuple
    materials: tuple
    batches: tuple
    lights: dict
    grade: dict
    screen_layers: tuple
    spatial_post: spatial.Control
    plan: layout.inherited.TablePlan
    version: int = layout.VERSION
    output_view: str = "receiver"

    @property
    def width(self):
        return self.aperture.present[0]

    @property
    def height(self):
        return self.aperture.present[1]

    @property
    def viewport(self):
        return self.aperture.viewport

    @property
    def shadow_mask(self):
        return self.plan.header[12]


def _surface_program(text, geometry, pose):
    source = composition._program_json(text)
    object_exact(source, ("version", "materials", "batches"), "surface program")
    integer(source["version"], 2, 2, "surface program version")
    roles = {"lit_mul2": layout.LIT, "unlit_mul2": layout.UNLIT,
             "opaque": layout.OPAQUE, "add_one_one": layout.ADDITIVE}
    samplers = {"none": 0, "uv0_wrap_aniso4_v1": 0,
                "uv0_wrap_trilinear_v1": 1, "uv0_point_wrap_nomip_v1": 2}
    materials, ids = [], {}
    for row in retained._list(source["materials"], 1, 8, "material rows"):
        object_exact(row, ("id", "role", "image", "base_rgb", "post_rgb",
                           "sampling", "cull", "specular"), "material")
        ident = integer(row["id"], 0, 65535, "material ID")
        role = roles.get(row["role"])
        sampler = samplers.get(row["sampling"])
        if ident in ids or role is None or sampler is None or row["cull"] not in ("back", "front"):
            retained.fail("material", "unsupported material semantics or duplicate ID")
        if (row["sampling"] == "none") != (role == layout.OPAQUE) or (row["image"] is None) != (role == layout.OPAQUE):
            retained.fail("material", "opaque/no-image ownership mismatch")
        specular = (0., 0.)
        if row["specular"] is not None:
            spec = row["specular"]
            object_exact(spec, ("power", "gain"), "specular")
            specular = (f32(spec["power"], 8, 60, "specular power"), f32(spec["gain"], 2**-16, 1, "specular gain"))
        ids[ident] = len(materials)
        materials.append(layout.Material(ident, role, abi.UINT_MAX if row["image"] is None else row["image"],
                                         sampler, int(row["cull"] == "front"),
                                         retained._rgb(row["base_rgb"], "base"), retained._rgb(row["post_rgb"], "post"),
                                         specular))
    groups = []
    first = 1
    for model in pose.models:
        groups.append(tuple((layout.FRAME_POSE, i) for i in range(first, first+model.count)))
        first += model.count
    batches = []
    for row in retained._list(source["batches"], 1, 12, "batch rows"):
        object_exact(row, ("geometry", "material", "placements", "casts_shadow"), "batch")
        geo = integer(row["geometry"], 0, len(geometry)-1, "batch geometry")
        ident = integer(row["material"], 0, 65535, "batch material")
        selection = row["placements"]
        if ident not in ids or type(selection) is not dict:
            retained.fail("batch", "unknown material or placement group")
        holder = geometry[geo]
        factored = isinstance(holder, procedural.Assembly) and holder.view_triangles != holder.triangles
        if selection.get("kind") == "identity":
            object_exact(selection, ("kind",), "literal identity")
            palette = ((layout.IDENTITY, 0),)
        elif selection.get("kind") == "models":
            object_exact(selection, ("kind", "groups"), "model groups")
            selected = tuple(integer(i, 0, len(groups)-1, "model group")
                             for i in retained._list(selection["groups"], 1, len(groups), "model groups"))
            if len(set(selected)) != len(selected):
                retained.fail("batch", "duplicate model group")
            palette = tuple(item for i in selected for item in groups[i])
        elif selection.get("kind") == "normal_offset":
            object_exact(selection, ("kind",), "normal offset instances")
            palette = tuple((layout.STATIC_INSTANCE, i) for i in range(holder.placements)) if factored else ()
        else:
            retained.fail("batch", "unknown placement group")
        if factored != (selection["kind"] == "normal_offset") or (isinstance(holder, dict) and selection["kind"] != "identity"):
            retained.fail("batch", "geometry/placement contract mismatch")
        batches.append(layout.Batch(geo, ids[ident], palette, row["casts_shadow"]))
    return tuple(materials), tuple(batches)


def read(document):
    values = tuple(document.nodes.values())
    presents = [n for n in values if n.operator_id == "nw.render.present"]
    if len(presents) != 1:
        retained.fail("procedural closure", "one ordinary Present required")
    present = presents[0]
    if (present.version != "1.0.0" or present.frequency != "frame" or present.residency != "gpu"
            or present.history is not None or present.params or set(present.inputs) != {"image"}):
        retained.fail("procedural closure", "ordinary frame/gpu Present v1 required")

    def get(edge, output):
        n = document.nodes.get(edge[0]) if len(edge) == 2 and edge[1] == output else None
        if n is None or n.history is not None or n.node_id in reached:
            retained.fail("procedural closure", "unknown, historical or shared producer")
        reached.add(n.node_id)
        return n

    reached = {present.node_id}
    render = get(present.inputs["image"], "image")
    if (render.operator_id not in contract.RENDER_OPERATORS or render.version != contract.V16
            or render.frequency != "frame" or render.residency != "gpu"):
        retained.fail("procedural closure", "expected retained v16 frame owner")
    chosen = retained.node_values(render)
    if chosen["output_view"] != "receiver":
        retained.fail("output_view", "only the ordinary receiver view is admitted")
    geometries, programs, ports = [], [], set()
    for prefix, destination in (("geometry", geometries), ("image", programs)):
        keys = tuple(f"{prefix}_{i}" for i in range(8) if f"{prefix}_{i}" in render.inputs)
        if not keys or keys != tuple(f"{prefix}_{i}" for i in range(len(keys))):
            retained.fail("procedural closure", "expected dense "+prefix+" owners")
        for key in keys:
            ports.add(key)
            n = get(render.inputs[key], "out")
            if n.inputs or n.frequency != "initialization" or n.residency != "logical":
                retained.fail(key, "recipe owner must be closed and initialization-only")
            object_exact(n.params, ("recipe",), key)
            if len(n.params["recipe"]) != 1:
                retained.fail(key, "expected one typed recipe string")
            recipe = strict_json(n.params["recipe"][0], key)
            owner = n.operator_id, n.version
            if prefix == "geometry" and owner == ("nw.mesh.assembly", "6.0.0"):
                destination.append(procedural.read(recipe))
            elif prefix == "geometry" and owner == ("nw.mesh.subdivided_shell", "1.0.0"):
                destination.append(shell.recipe(recipe))
            elif prefix == "image" and owner == ("nw.texture.channels15", "4.0.0"):
                destination.append(images.read(recipe))
            elif prefix == "image" and owner == ("nw.texture.channels15", "3.0.0"):
                destination.append(dots.recipe(recipe))
            else:
                retained.fail(key, "foreign typed producer")
    if (ports != set(render.inputs) or reached != set(document.nodes)
            or sum(isinstance(g, dict) for g in geometries) != 1 or sum(isinstance(i, dict) for i in programs) != 1):
        retained.fail("procedural closure", "dead/foreign source or noncanonical shell and Dots ownership")

    duration = integer(chosen["duration_ticks"], 1, 0xfffffffe, "duration")
    camera = strict_json(chosen["camera"], "camera")
    object_exact(camera, ("storage", "near", "zoom", "center", "poses"), "camera")
    near = f32(camera["near"], .0625, 16, "camera near")
    zoom = vector(camera["zoom"], 2, .125, 16, "camera zoom")
    center = vector(camera["center"], 2, -1, 1, "camera center")
    pose = poses.read(camera["poses"], duration, (near, zoom, center))
    aperture = Aperture(tuple(camera["storage"]), effective_render_extent(document),
                        vector(chosen["content_aspect"], 2, 1, 65535, "aspect", True))
    post = spatial.Control.from_source(strict_json(chosen["spatial_post"], "spatial_post"))
    spatial.Bank.plan(spatial.RESOURCE, abi.TABLE, aperture.storage, aperture.viewport[2:], post)
    materials, batches = _surface_program(chosen["surface_program"], geometries, pose)
    lights = surfaces.lights(strict_json(chosen["lights"], "lights"))
    shadow_mask = sum(int(row["shadow"]) << i for i, row in enumerate(lights["rows"]))
    plan = layout.plan(
        tuple(layout.Geometry(g["triangles"], g["material"], g["source_pass"], 1, 1, layout.SHELL)
              if isinstance(g, dict) else layout.Geometry(g.triangles, g.material, g.source_pass,
                len(g.parts), g.placements, layout.OUTWARD if outward_wire.outward(g) is not None else layout.PROCEDURAL) for g in geometries),
        tuple((i["width"], i["height"], layout.DOTS) if isinstance(i, dict)
              else (i.width, i.height, layout.PROGRAM) for i in programs),
        materials, batches, pose.rows, len(lights["rows"]), shadow_mask, aperture)
    grade = strict_json(chosen["grade"], "grade")
    object_exact(grade, ("c0", "c1", "gain"), "grade")
    grade = dict(c0=retained._rgb(grade["c0"], "grade"), c1=retained._rgb(grade["c1"], "grade"),
                 gain=f32(grade["gain"], 0, 4, "grade"))
    layers = ()
    if chosen.get("screen_layers"):
        import film_screen_layers
        raw = strict_json(chosen["screen_layers"], "screen_layers")
        layers = film_screen_layers.parse(raw, duration)
        if (raw["version"] != 2 or len(layers) != 1 or layers[0].blend != "subtract"
                or layers[0].rect != (0, 0, 65536, 65536) or layers[0].interpolation != "linear"
                or len(set(layers[0].base)) != 1 or any(len(set(row)) != 1 for row in layers[0].offsets)):
            retained.fail("screen_layers", "one full-frame linear same-channel subtract v2 layer required")

    position_hulls = tuple(track.bounds for track in pose.positions)
    if pose.jump:
        position_hulls = tuple((min(controls)-2**-16, max(controls)+2**-16)
            for a,b in zip(pose.positions, pose.jump, strict=True)
            for controls in ([x+pose.gain*y for x in a.bounds for y in b.bounds],))
    shell.certify(next(g for g in geometries if isinstance(g, dict)), {
        "position": tuple(SimpleNamespace(bounds=bound) for bound in position_hulls),
        "near": near, "zoom": zoom, "center": center}, None, aperture.viewport)
    # Finish the complete positional/topological checks only after size,
    # occupancy, reference, shader family and draw work are all bounded.
    radii=tuple(procedural.verify(geometry,radius=True) if isinstance(geometry,procedural.Assembly) else None
                for geometry in geometries)
    model_for_row={i:model for model,first in zip(pose.models,
        (1+sum(other.count for other in pose.models[:j]) for j in range(len(pose.models))),strict=True)
        for i in range(first,first+model.count)}
    for batch in batches:
        radius=radii[batch.geometry]
        if radius is None:
            continue
        if radius>128:
            retained.fail("procedural closure","foreground outside retained scene support")
        for model in {model_for_row[i] for kind,i in batch.palette if kind==layout.FRAME_POSE}:
            poses.model_bound(model,pose.jump,radius)
    return Scene(render.node_id, tuple(sorted(reached)), duration, aperture, (near, zoom, center), pose,
                 tuple(geometries), tuple(programs), materials, batches, lights, grade, layers, post, plan)
