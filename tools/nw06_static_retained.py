"""Editable RDL3 static assemblies consuming source15 procedural images.

This path owns a separate finite wire contract. The historical retained image
producers and fragment banks retain their original admission and shader bytes.
"""
from dataclasses import dataclass, replace
import math
import struct
from types import SimpleNamespace

import nw06_retained as retained
import nw06_retained_layout as abi
import nw06_retained_mesh as mesh
from nw06_raster import effective_render_extent, integer, object_exact, strict_json, vector


@dataclass(frozen=True)
class StaticScene:
    node_id: str
    source_nodes: tuple
    width: int
    height: int
    duration: int
    aspect: tuple
    assembly: dict
    image: dict
    camera: dict
    lights: dict
    grade: dict
    ranges: tuple
    triangles: tuple
    receivers: tuple
    output_view: str = "receiver"
    version: int = 3

    @property
    def viewport(self):
        a, b = self.aspect
        w, h = min(self.width, self.height*a//b), min(self.height, self.width*b//a)
        return ((self.width-w)//2, (self.height-h)//2, w, h)


def read(document):
    from nw06_multipart import image_recipe
    from nw06_raster import node_values as raster_values
    nodes = document.nodes
    presents = [n for n in nodes.values() if n.operator_id == "nw.render.present"]
    if len(presents) != 1:
        retained.fail("closure", "one Present required")
    present = presents[0]
    if present.version != "1.0.0" or set(present.inputs) != {"image"}:
        retained.fail("closure", "ordinary Present v1 required")
    reached = {present.node_id}

    def upstream(node, port, operator, version, output):
        pair = node.inputs.get(port)
        source = nodes.get(pair[0]) if pair else None
        if (source is None or pair[1] != output or source.operator_id != operator or
                source.version != version or source.history is not None or source.node_id in reached):
            retained.fail(node.node_id, "unexpected or shared producer on "+port)
        reached.add(source.node_id)
        return source

    render = upstream(present, "image", "nw.render.retained_passes", "3.0.0", "image")
    if set(render.inputs) != {"texture", "mesh"} or render.frequency != "frame":
        retained.fail("render", "static consumer requires exactly texture/mesh and frame frequency")
    image = upstream(render, "texture", "nw.texture.channels15", "2.0.0", "out")
    assembly = upstream(render, "mesh", "nw.mesh.assembly", "2.0.0", "out")
    if image.inputs or assembly.inputs or reached != set(nodes):
        retained.fail("closure", "dead side source or undeclared dependency")
    if image.frequency != "initialization" or image.residency != "logical":
        retained.fail("image", "procedural recipe must be initialization/logical")
    rv = retained.node_values(render)
    if rv["sampling"] != "uv0_wrap_aniso4_v1" or rv["output_view"] != "receiver":
        retained.fail("sampling", "expected the static UV0 receiver contract")
    im = image_recipe(strict_json(raster_values(image)["recipe"], image.node_id), image.version)
    recipe = retained.assembly(strict_json(retained.node_values(assembly)["recipe"], assembly.node_id), version=2)
    bindings = retained.receiver_materials(strict_json(rv["receiver_materials"], render.node_id), 1)
    material, ambient = bindings[0]
    pairs = {(p["material"], p["source_pass"]) for p in recipe["placements"]}
    if len(pairs) != 1 or next(iter(pairs))[0] != material:
        retained.fail("assembly", "static consumer requires one material/source-pass range")
    active = mesh.assembly_faces(recipe, triangle_limit=abi.MAX_V2_PRODUCER_TRIANGLES)
    ranges, triangles = mesh.assembly_ranges(recipe, (material,), active)
    if len(ranges) != 1 or not 1 <= len(triangles) <= abi.MAX_V2_PRODUCER_TRIANGLES:
        retained.fail("assembly", "static consumer requires one nonempty finite triangle range")
    for _, _, face in active:
        positions = [mesh.srt(p, recipe["transform"]) for p in face.positions]
        if any(not math.isfinite(x) or abs(x) > 128 for p in positions for x in p):
            retained.fail("assembly", "position exceeds finite bound")
        if any(not math.isfinite(x) or abs(x) > 4096 for uv in face.uv for x in uv):
            retained.fail("assembly", "UV exceeds finite bound")
        for j in range(2, len(positions)):
            cross = mesh.cross(mesh.sub(positions[j-1], positions[0]), mesh.sub(positions[j], positions[0]))
            if not any(x != 0 for x in cross):
                retained.fail("assembly", "degenerate static triangle")
    grade = strict_json(rv["grade"], render.node_id)
    object_exact(grade, ("c0", "c1", "gain"), "grade")
    grade = dict(c0=retained._rgb(grade["c0"], "grade"), c1=retained._rgb(grade["c1"], "grade"),
                 gain=retained.f32(grade["gain"], 0, 4, "grade"))
    width, height = effective_render_extent(document)
    integer(width, 2, 8192, "width"); integer(height, 2, 8192, "height")
    aspect = vector(rv["content_aspect"], 2, 1, 65535, "aspect", True)
    if math.gcd(*aspect) != 1:
        retained.fail("aspect", "must be reduced")
    return StaticScene(render.node_id, tuple(sorted(nodes)), width, height,
                       integer(rv["duration_ticks"], 1, 0xfffffffe, "duration"), aspect,
                       recipe, im, retained.camera(strict_json(rv["camera"], render.node_id)),
                       retained.lights(strict_json(rv["lights"], render.node_id), version=3), grade,
                       ranges, triangles, (SimpleNamespace(material=material, ambient=ambient),))


def lower_program(document, scene, extent=None):
    import nw03_compiler as compiler
    import nw06_retained_shaders as shaders
    import nw06_multipart_images as images
    import nwp_package as nwp
    from nw06_export import _root_signature
    from nw06_raster import RasterLeafProgram, RasterShader
    if extent is not None:
        scene = replace(scene, width=integer(extent[0], 2, 8192, "width"),
                        height=integer(extent[1], 2, 8192, "height"))
    if min(scene.viewport[2:]) < 1:
        retained.fail("viewport", "aspect produces an empty viewport")
    w, h = scene.width, scene.height
    iw, ih, branches = scene.image["width"], scene.image["height"], len(scene.image["branches"])
    vertices = 3*len(scene.triangles)
    span = scene.ranges[0]
    rows = abi.static_draw_rows(vertices, span["material"], span["source_pass"])
    table = abi.static_draw_blob(rows, iw, ih, branches)
    stages = tuple(images.source15_stages(scene.image))
    computes = abi.static_computes(rows, vertices, ((s.entry, s.threads) for s in stages), (w, h))
    rootspec = abi.static_roots()

    def ins(op, *args):
        return nwp.Instruction(op, tuple(nwp.InstructionOperand(k, v) for k, v in args))

    def buffer(ident, slot, size):
        name, usage, fmt = abi.V3_BUFFER_ROLES[slot]
        return nwp.ResourceDescriptor(ident, name, "buffer", fmt, usage, abi.V3_INIT, slot, 0, size_bytes=size)

    def target(ident, slot, width, height):
        name, usage, fmt = abi.V3_TARGET_ROLES[slot]
        return nwp.ResourceDescriptor(ident, name, "texture2d", fmt, usage, abi.V3_SURFACE, slot, 0,
                                      width=width, height=height, size_bytes=4*width*height)

    texels = sum(x*y for _, x, y in abi.static_mip_layout(iw, ih))
    resources = [
        nwp.ResourceDescriptor(1, "params", "buffer", abi.FLOAT4, "cbv", compiler.PASS_FAMILY, 0, 0,
                                size_bytes=compiler.PARAMETER_BUFFER_BYTES),
        nwp.ResourceDescriptor(2, "output", "buffer", abi.UINT, "uav", compiler.PASS_FAMILY, 0, 0, size_bytes=16*w*h),
        buffer(abi.TABLE, 0, len(table)), buffer(abi.ATTENUATION, 1, 32**3*4),
        buffer(abi.VERTICES, 2, vertices*32), buffer(abi.INDICES, 3, vertices*4),
        buffer(abi.V3_IMAGE, 4, 4*texels), buffer(abi.V3_WORK_A, 5, 8*iw*ih*branches),
        buffer(abi.V3_WORK_B, 6, 8*iw*ih*branches),
        target(abi.COLOR, 0, w, h), target(abi.DEPTH, 1, w, h), target(abi.SHADOW_COLOR, 2, 512, 512),
        *(target(rid, 3, 512, 512) for rid in abi.SHADOW_DEPTHS),
        *(buffer(row[abi.ARGUMENT], 7, 20) for row in rows),
    ]
    settings = compiler.normalise_nw06_settings(document.settings)
    metadata = (("time", 0, "frame"), ("nw05.present.width", w, "initialization"),
                ("nw05.present.height", h, "initialization"),
                ("nw06.timeline.ticks_per_second", 48000, "frame"),
                ("nw06.timeline.duration_ticks", scene.duration, "frame"),
                ("nw06.timeline.frame_step_numerator", int(settings["nw06_frame_step_numerator"]), "frame"),
                ("nw06.timeline.frame_step_denominator", int(settings["nw06_frame_step_denominator"]), "frame"),
                ("nw06.timeline.stateless_scene", 1, "frame"))
    parameters = [nwp.ParameterRecord(i+1, name, "uint", phase, 1, struct.pack("<I", value))
                  for i, (name, value, phase) in enumerate(metadata)]
    parameters.append(nwp.ParameterRecord(abi.TABLE, f"nw.buffer.init.{abi.TABLE}", abi.V3_TABLE_TYPE,
                                          "initialization", len(table)//4, table))
    roots = tuple(_root_signature(r.id, r.family,
                  tuple((name, usage, slot, 0, i) for i, (name, usage, slot, _) in enumerate(r.bindings)),
                  constant_dwords={"time": 1}, flags=1 if r.graphics else 0) for r in rootspec)
    roles = []

    def role(ident, root, entry, target, family, source, group=(1, 1, 1)):
        generated = compiler.GeneratedShader(specialization_id=f"{scene.node_id}.retained.{ident}",
            entry_point=entry, target=target, family=family, hlsl=source, source_map=(),
            root_expression=scene.node_id, root_node_ids=scene.source_nodes, thread_group=group,
            execution_root=scene.node_id, execution_order=len(roles), unfused=True)
        roles.append(RasterShader(ident, root, generated))

    for spec in computes:
        source = {"arguments": lambda: shaders.arguments(rows[spec.index]).replace("uint row=4u+", "uint row=8u+"),
                  "attenuation": shaders.attenuation,
                  "static": lambda: shaders.producer(scene).replace("RetainedProducerCS", "RetainedStaticCS"),
                  "image": lambda: stages[spec.index].source,
                  "output": lambda: shaders.output(scene).replace("Buffer<uint> Image:register(t1);\n", "")}[spec.role]()
        role(spec.id, spec.root, spec.entry, "cs_6_0", abi.V3_INIT if spec.phase == "init" else abi.V3_OUTPUT,
             source, spec.group)
    camera_vertex = shaders.static_camera_vertex(scene)
    for row in rows:
        kind = row[abi.ROLE]
        if kind == abi.SHADOW_ROLE:
            vs, ps = shaders.static_shadow_vertex(scene, row[abi.LIGHT_INDEX]-1, row[abi.FACE]), shaders.shadow_pixel()
            ve, pe = "RetainedShadowVS", "RetainedShadowPS"
        else:
            vs, ve = camera_vertex, "RetainedCameraVS"
            if kind == abi.AMBIENT_ROLE:
                ps, pe = shaders.ambient_pixel(scene), "RetainedAmbientPS"
            elif kind == abi.LIGHT_ROLE:
                ps, pe = shaders.light_pixel(scene, row[abi.LIGHT_INDEX]-1), "RetainedLightPS"
            else:
                ps, pe = shaders.static_post_pixel(iw, ih), "RetainedPostPS"
        role(row[abi.VS], row[abi.ROOT], ve, "vs_6_0", abi.V3_SURFACE, vs)
        role(row[abi.PS], row[abi.ROOT], pe, "ps_6_0", abi.V3_SURFACE, ps)
    init = [ins("init.create_resource", ("resource_ref", r.resource_id)) for r in resources]
    init.extend(ins("init.create_root_signature", ("root_signature_ref", r.root_signature_id)) for r in roots)
    init.extend(ins("init.create_pipeline", ("shader_ref", r.shader_id), ("root_signature_ref", r.root_signature_id))
                for r in roles if r.generated.target == "cs_6_0")
    init.extend(ins("init.create_graphics_pipeline_state", ("shader_ref", r[abi.VS]), ("shader_ref", r[abi.PS]),
                    ("root_signature_ref", r[abi.ROOT]), ("resource_ref", r[abi.TARGET_COLOR]),
                    ("resource_ref", r[abi.TARGET_DEPTH]), ("u32", r[abi.STATE])) for r in rows)
    init.append(ins("init.upload_resource", ("resource_ref", abi.TABLE)))
    root_by_id = {r.id: r for r in rootspec}

    def set_root(phase, root, resource_ids=None, graphics=False):
        mode = "graphics_" if graphics else ""
        result = [ins(phase+".set_"+mode+"root_signature", ("root_signature_ref", root))]
        bindings = root_by_id[root].bindings
        if resource_ids is None:
            resource_ids = tuple(b[3] for b in bindings)
        for i, ((_, usage, _, _), resource) in enumerate(zip(bindings, resource_ids, strict=True)):
            result.append(ins(phase+".set_"+mode+"root_constants", ("u32", i), ("resource_ref", resource), ("u32", 1))
                          if usage == "cbv" else ins(phase+".set_"+mode+"descriptor_table", ("u32", i),
                                                    ("string", "cbv_srv_uav"), ("resource_ref", resource)))
        return result

    def dispatch(spec):
        result = set_root(spec.phase, spec.root, spec.resources)
        if spec.role == "output":
            result.append(ins("frame.barrier", ("u32", 4), ("resource_ref", abi.PRESENTED)))
        result.append(ins(spec.phase+".dispatch", *(("u32", x) for x in spec.dispatch), ("shader_ref", spec.id)))
        return result

    def targets(row, viewport):
        return [ins("frame.set_render_targets", ("resource_ref", row[abi.TARGET_COLOR]), ("resource_ref", row[abi.TARGET_DEPTH])),
                ins("frame.set_viewport_scissor", *(("u32", x) for x in viewport)),
                ins("frame.set_indexed_mesh", ("resource_ref", row[abi.VERTEX]), ("resource_ref", row[abi.INDEX]))]

    def draw(row):
        return [*set_root("frame", row[abi.ROOT], graphics=True),
                ins("frame.set_graphics_pipeline", ("shader_ref", row[abi.VS])),
                ins("frame.execute_indirect", ("resource_ref", row[abi.ARGUMENT]), ("u32", 1))]

    for spec in computes[:-1]:
        init.extend(dispatch(spec))
    frame = [ins("frame.set_timeline", ("u32", 1), ("u64", 0))]
    for row in rows[:12]:
        frame.extend(targets(row, (0, 0, 512, 512))); frame.extend(draw(row))
    frame.extend(ins("frame.barrier", ("u32", 8), ("resource_ref", rid)) for rid in abi.SHADOW_DEPTHS)
    frame.extend(targets(rows[12], scene.viewport))
    for row in rows[12:]:
        if row[abi.ROLE] == abi.POST_ROLE:
            frame.append(ins("frame.barrier", ("u32", 8), ("resource_ref", abi.V3_IMAGE)))
        frame.extend(draw(row))
    frame.extend(dispatch(computes[-1]))
    return RasterLeafProgram(tuple(resources), tuple(parameters), roots, tuple(roles), tuple(init), tuple(frame), scene.duration)
