"""Ordinary retained composition leaves with live owned resources only."""
from dataclasses import replace
import hashlib
import struct

import nw06_retained as retained
import nw06_retained_layout as abi
import nw06_retained_composition_layout as layout
import nw06_retained_composition_shaders as shaders

FINGERPRINT_KEY = "retained_composition_tables_v1"


def lower(document, scene, extent=None):
    import nw03_compiler as compiler
    import nw06_retained_shaders as inherited
    import nw06_multipart_images as images
    import nw06_retained_geometry_wire as geometry
    import nw06_static_group as group
    import nwp_package as nwp
    from nw06_export import _root_signature
    from nw06_raster import RasterLeafProgram, RasterShader, integer

    if extent is not None:
        scene = replace(scene, width=integer(extent[0], 2, 8192, "width"),
                        height=integer(extent[1], 2, 8192, "height"))
    if min(scene.viewport[2:]) < 1:
        retained.fail("viewport", "aspect produces an empty viewport")
    w, h = scene.width, scene.height
    aperture = scene.aperture
    plan = scene.plan.with_aperture(aperture) if aperture is not None else scene.plan
    init_family, surface_family, output_family = plan.families
    prefix = f"RetainedV{plan.version}"
    rows, table = plan.draws, plan.encode()
    dimensions = tuple((image["width"], image["height"], len(image["branches"])) for image in scene.image)
    chains = tuple(tuple(images.source15_stages(image)) for image in scene.image)
    computes, rootspec = layout.computes(plan, chains, (w, h)), layout.roots(plan)
    recipes = {layout.recipe_id(i): group.payload(g, i, abi.TABLE) for i, g in enumerate(scene.assembly)}
    vertices = 3*plan.header[14]

    def ins(op, *args):
        return nwp.Instruction(op, tuple(nwp.InstructionOperand(kind, value) for kind, value in args))

    def buffer(ident, slot, size):
        name, usage, fmt = abi.V3_BUFFER_ROLES[slot]
        return nwp.ResourceDescriptor(ident, name, "buffer", fmt, usage, init_family, slot, 0, size_bytes=size)

    def target(ident, slot, width, height):
        name, usage, fmt = abi.V3_TARGET_ROLES[slot]
        return nwp.ResourceDescriptor(ident, name, "texture2d", fmt, usage, surface_family, slot, 0,
                                      width=width, height=height, size_bytes=4*width*height)

    resources = [
        nwp.ResourceDescriptor(abi.CLOCK, "params", "buffer", abi.FLOAT4, "cbv", compiler.PASS_FAMILY, 0, 0,
                               size_bytes=compiler.PARAMETER_BUFFER_BYTES),
        nwp.ResourceDescriptor(abi.PRESENTED, "output", "buffer", abi.UINT, "uav", compiler.PASS_FAMILY, 0, 0,
                               size_bytes=16*w*h),
        nwp.ResourceDescriptor(abi.TABLE, "draw_table", "buffer", abi.UINT, "srv", init_family, 8, 0, size_bytes=len(table)),
        buffer(abi.ATTENUATION, 1, 32**3*4), buffer(abi.VERTICES, 2, vertices*32), buffer(abi.INDICES, 3, vertices*4),
    ]
    for i, (iw, ih, branches) in enumerate(dimensions):
        image = layout.image_id(i)
        texels = sum(x*y for _, x, y in abi.static_mip_layout(iw, ih))
        resources.extend((buffer(image, 4, 4*texels), buffer(image+1, 5, 8*iw*ih*branches),
                          buffer(image+2, 6, 8*iw*ih*branches)))
    resources.extend(nwp.ResourceDescriptor(rid, geometry.RESOURCE_NAME, "buffer", abi.UINT, "srv", init_family,
        geometry.SLOT, 0, size_bytes=len(data)) for rid, data in recipes.items())
    depths = layout.shadow_depths(scene.shadow_mask)
    storage = aperture.storage if aperture is not None else (w, h)
    resources.extend((target(abi.COLOR, 0, *storage), target(abi.DEPTH, 1, *storage)))
    if depths:
        resources.append(target(abi.SHADOW_COLOR, 2, 512, 512))
        resources.extend(target(depth, 3, 512, 512) for depth in depths)
    resources.extend(buffer(row[abi.ARGUMENT], 7, 20) for row in rows)
    settings = compiler.normalise_nw06_settings(document.settings)
    metadata = (("time", 0, "frame"), ("nw05.present.width", w, "initialization"),
                ("nw05.present.height", h, "initialization"), ("nw06.timeline.ticks_per_second", 48000, "frame"),
                ("nw06.timeline.duration_ticks", scene.duration, "frame"),
                ("nw06.timeline.frame_step_numerator", int(settings["nw06_frame_step_numerator"]), "frame"),
                ("nw06.timeline.frame_step_denominator", int(settings["nw06_frame_step_denominator"]), "frame"),
                ("nw06.timeline.stateless_scene", 1, "frame"))
    parameters = [nwp.ParameterRecord(i+1, name, "uint", phase, 1, struct.pack("<I", value))
                  for i, (name, value, phase) in enumerate(metadata)]
    table_type = abi.V9_TABLE_TYPE if aperture is not None else layout.TABLE_TYPE
    parameters.append(nwp.ParameterRecord(abi.TABLE, f"nw.buffer.init.{abi.TABLE}", table_type,
                                          "initialization", len(table)//4, table))
    parameters.extend(nwp.ParameterRecord(rid, f"nw.buffer.init.{rid}",
        geometry.DEFORMED_TYPE if scene.assembly[i].get("deformed") else geometry.TYPE,
        "initialization", len(data)//4, data) for i, (rid, data) in enumerate(recipes.items()))
    nwp.check_geometry_recipe_parameter_budget(parameters)
    roots = tuple(_root_signature(root.id, root.family,
        tuple((name, access, slot, 0, i) for i, (name, access, slot, _) in enumerate(root.bindings)),
        constant_dwords={"time": 1}, flags=1 if root.graphics else 0) for root in rootspec)
    roles = []

    def role(ident, root, entry, target, family, source, threads=(1, 1, 1)):
        generated = compiler.GeneratedShader(specialization_id=f"{scene.node_id}.retained.{ident}",
            entry_point=entry, target=target, family=family, hlsl=source, source_map=(),
            root_expression=scene.node_id, root_node_ids=scene.source_nodes, thread_group=threads,
            execution_root=scene.node_id, execution_order=len(roles), unfused=True)
        roles.append(RasterShader(ident, root, generated))

    for spec in computes:
        source = {
            "arguments": lambda: shaders.arguments(rows[spec.index], plan.version),
            "attenuation": inherited.attenuation,
            "group": lambda: shaders.geometry_kernel(plan.geometries[spec.index][2] == 2, plan.version),
            "chain": lambda: chains[spec.index][spec.level].source,
            "output": lambda: shaders.output(scene),
        }[spec.role]()
        role(spec.id, spec.root, spec.entry, "cs_6_0", init_family if spec.phase == "init" else output_family,
             source, spec.group)
    cameras = tuple(shaders.camera_vertex(scene, i) for i in range(len(scene.batches)))
    for row in rows:
        kind, batch = row[abi.ROLE], row[layout.BATCH]
        if kind == abi.SHADOW_ROLE:
            vs = shaders.shadow_vertex(scene, batch, row[abi.LIGHT_INDEX]-1, row[abi.FACE])
            ps, ve, pe = inherited.shadow_pixel(), prefix+"ShadowVS", "RetainedShadowPS"
        else:
            vs, ve = cameras[batch], prefix+"CameraVS"
            if kind == abi.AMBIENT_ROLE:
                ps, pe = shaders.base_pixel(batch, plan.version), prefix+"BasePS"
            elif kind == abi.LIGHT_ROLE:
                ps, pe = shaders.light_pixel(scene, row[abi.LIGHT_INDEX]-1), prefix+"LightPS"
            else:
                iw, ih, _ = dimensions[row[abi.IMAGE_INDEX]]
                ps, pe = shaders.post_pixel(iw, ih, batch, plan.version), prefix+"PostPS"
        role(row[abi.VS], row[abi.ROOT], ve, "vs_6_0", surface_family, vs)
        role(row[abi.PS], row[abi.ROOT], pe, "ps_6_0", surface_family, ps)
    init = [ins("init.create_resource", ("resource_ref", r.resource_id)) for r in resources]
    init.extend(ins("init.create_root_signature", ("root_signature_ref", r.root_signature_id)) for r in roots)
    init.extend(ins("init.create_pipeline", ("shader_ref", r.shader_id), ("root_signature_ref", r.root_signature_id))
                for r in roles if r.generated.target == "cs_6_0")
    init.extend(ins("init.create_graphics_pipeline_state", ("shader_ref", row[abi.VS]), ("shader_ref", row[abi.PS]),
        ("root_signature_ref", row[abi.ROOT]), ("resource_ref", row[abi.TARGET_COLOR]),
        ("resource_ref", row[abi.TARGET_DEPTH]), ("u32", row[abi.STATE])) for row in rows)
    init.extend(ins("init.upload_resource", ("resource_ref", rid)) for rid in (abi.TABLE, *recipes))
    root_by_id = {root.id: root for root in rootspec}

    def set_root(phase, root, resource_ids=None, graphics=False):
        mode = "graphics_" if graphics else ""
        result = [ins(phase+".set_"+mode+"root_signature", ("root_signature_ref", root))]
        bindings = root_by_id[root].bindings
        if resource_ids is None:
            resource_ids = tuple(binding[3] for binding in bindings)
        for i, ((_, access, _, _), resource) in enumerate(zip(bindings, resource_ids, strict=True)):
            result.append(ins(phase+".set_"+mode+"root_constants", ("u32", i), ("resource_ref", resource), ("u32", 1))
                if access == "cbv" else ins(phase+".set_"+mode+"descriptor_table", ("u32", i),
                                            ("string", "cbv_srv_uav"), ("resource_ref", resource)))
        return result

    def dispatch(spec):
        result = set_root(spec.phase, spec.root, spec.resources)
        if spec.role == "output":
            result.append(ins("frame.barrier", ("u32", 4), ("resource_ref", abi.PRESENTED)))
        result.append(ins(spec.phase+".dispatch", *(("u32", x) for x in spec.dispatch), ("shader_ref", spec.id)))
        return result

    def targets(color, depth, viewport):
        return [ins("frame.set_render_targets", ("resource_ref", color), ("resource_ref", depth)),
                ins("frame.set_viewport_scissor", *(("u32", x) for x in viewport)),
                ins("frame.set_indexed_mesh", ("resource_ref", abi.VERTICES), ("resource_ref", abi.INDICES))]

    def draw(row):
        return [*set_root("frame", row[abi.ROOT], graphics=True),
                ins("frame.set_graphics_pipeline", ("shader_ref", row[abi.VS])),
                ins("frame.execute_indirect", ("resource_ref", row[abi.ARGUMENT]), ("u32", 1))]

    for spec in computes[:-1]:
        init.extend(dispatch(spec))
    frame = [ins("frame.set_timeline", ("u32", 1), ("u64", 0)),
             ins("frame.barrier", ("u32", 14), ("resource_ref", abi.TABLE))]
    cursor, casters = 0, plan.header[13].bit_count()
    for depth in depths:
        frame.extend(targets(abi.SHADOW_COLOR, depth, (0, 0, 512, 512)))
        for row in rows[cursor:cursor+casters]:
            frame.extend(draw(row))
        cursor += casters
    frame.extend(ins("frame.barrier", ("u32", 8), ("resource_ref", depth)) for depth in depths)
    frame.extend(targets(abi.COLOR, abi.DEPTH, scene.viewport))
    sampled = set()
    for row in rows[cursor:]:
        image = row[abi.IMAGE]
        if image and image not in sampled:
            frame.append(ins("frame.barrier", ("u32", 8), ("resource_ref", image)))
            sampled.add(image)
        frame.extend(draw(row))
    frame.extend(dispatch(computes[-1]))
    for name, records in (("RES", resources), ("PARM", parameters), ("INIT", init),
                          ("FRAM", (*frame, None)), ("RSIG", roots), ("SHDR", roles)):
        if len(records) > nwp.MAX_RECORD_COUNT:
            retained.fail("composition capacity", f"{name} has {len(records)} records, above {nwp.MAX_RECORD_COUNT}")
    return RasterLeafProgram(tuple(resources), tuple(parameters), roots, tuple(roles), tuple(init), tuple(frame), scene.duration)


def fingerprint_entries(parameters):
    """Composition source provenance. Runtime readers still prove owners."""
    return sorted((dict(owner_table_id=p.parameter_id, table_sha256=hashlib.sha256(p.value).hexdigest())
                   for p in parameters if p.type in layout.TABLE_TYPES), key=lambda row: row["owner_table_id"])
