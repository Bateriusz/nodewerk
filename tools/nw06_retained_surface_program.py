"""Ordinary source10/RDL7 lowering; no authored production dispatch."""
from dataclasses import replace
import hashlib
import struct

import nw06_retained as retained
import nw06_retained_layout as abi
import nw06_retained_surface_layout as layout
import nw06_retained_surface_shaders as surface
import nw06_retained_prototype as prototype


def lower(document, scene, extent=None):
    import nw03_compiler as compiler
    import nw06_retained_shaders as shaders
    import nw06_retained_motion as motion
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
    light_count = len(scene.lights["rows"])
    dimensions = tuple((image["width"], image["height"], len(image["branches"])) for image in scene.image)
    chains = tuple(tuple(images.source15_stages(image)) for image in scene.image)
    rows = layout.draw_rows(scene.ranges, scene.triangles, scene.batch_rows, light_count,
                            scene.shadow_mask, scene.caster_mask)
    table = layout.table_bytes(rows, dimensions, scene.triangles, len(scene.surfaces), light_count,
        scene.shadow_mask, scene.caster_mask, sum(row["count"] for row in scene.surfaces))
    computes = layout.computes(rows, scene.triangles, chains, (w, h))
    rootspec = layout.roots(light_count, scene.shadow_mask, scene.caster_mask)
    recipes = {150+i: group.payload(scene.assembly[i], i, abi.TABLE) for i in range(2)}
    recipes.update({152+i: prototype.payload(scene.prototypes[i].spec, abi.TABLE, 2+i) for i in range(2)})
    vertices = 3*sum(scene.triangles)

    def ins(op, *args):
        return nwp.Instruction(op, tuple(nwp.InstructionOperand(kind, value) for kind, value in args))

    def buffer(ident, slot, size):
        name, usage, fmt = abi.V3_BUFFER_ROLES[slot]
        return nwp.ResourceDescriptor(ident, name, "buffer", fmt, usage, abi.V7_INIT, slot, 0, size_bytes=size)

    def target(ident, slot, width, height):
        name, usage, fmt = abi.V3_TARGET_ROLES[slot]
        return nwp.ResourceDescriptor(ident, name, "texture2d", fmt, usage, abi.V7_SURFACE, slot, 0,
                                      width=width, height=height, size_bytes=4*width*height)

    resources = [
        nwp.ResourceDescriptor(abi.CLOCK, "params", "buffer", abi.FLOAT4, "cbv", compiler.PASS_FAMILY, 0, 0,
                               size_bytes=compiler.PARAMETER_BUFFER_BYTES),
        nwp.ResourceDescriptor(abi.PRESENTED, "output", "buffer", abi.UINT, "uav", compiler.PASS_FAMILY, 0, 0,
                               size_bytes=16*w*h),
        buffer(abi.TABLE, 0, len(table)), buffer(abi.ATTENUATION, 1, 32**3*4),
        buffer(abi.VERTICES, 2, vertices*32), buffer(abi.INDICES, 3, vertices*4),
    ]
    for image, (iw, ih, branches) in zip(layout.IMAGES, dimensions, strict=True):
        texels = sum(x*y for _, x, y in abi.static_mip_layout(iw, ih))
        resources.extend((buffer(image, 4, 4*texels), buffer(image+1, 5, 8*iw*ih*branches),
                          buffer(image+2, 6, 8*iw*ih*branches)))
    for rid, data in recipes.items():
        name, slot = (geometry.RESOURCE_NAME, geometry.SLOT) if rid < 152 else (prototype.RESOURCE_NAME, prototype.SLOT)
        resources.append(nwp.ResourceDescriptor(rid, name, "buffer", abi.UINT, "srv", abi.V7_INIT,
                                                slot, 0, size_bytes=len(data)))
    depths = layout.shadow_depths(scene.shadow_mask)
    resources.extend((target(abi.COLOR, 0, w, h), target(abi.DEPTH, 1, w, h)))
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
    parameters.append(nwp.ParameterRecord(abi.TABLE, f"nw.buffer.init.{abi.TABLE}", abi.V7_TABLE_TYPE,
                                          "initialization", len(table)//4, table))
    parameters.extend(nwp.ParameterRecord(rid, f"nw.buffer.init.{rid}", geometry.TYPE if rid < 152 else prototype.TYPE,
        "initialization", len(data)//4, data) for rid, data in recipes.items())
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
            "arguments": lambda: shaders.arguments(rows[spec.index]).replace("uint row=4u+", "uint row=32u+"),
            "attenuation": shaders.attenuation,
            "group": surface.group_kernel,
            "prototype": lambda: surface.prototype_kernel(scene.prototypes[spec.index-2].spec.kind),
            "chain": lambda: chains[spec.index][spec.level].source,
            "output": lambda: surface.output(scene),
        }[spec.role]()
        role(spec.id, spec.root, spec.entry, "cs_6_0", abi.V7_INIT if spec.phase == "init" else abi.V7_OUTPUT,
             source, spec.group)
    views = tuple(replace(scene, version=3, model_transform=model) for model in scene.model_transform)
    cameras = tuple(surface.camera_vertex(scene, model) for model in scene.model_transform)
    surface_cameras = tuple(surface.camera_vertex(scene, scene.surface_models[batch["model"]], batch)
                            for batch in scene.surfaces)
    for row in rows:
        kind, index = row[abi.ROLE], row[layout.PROTOTYPE]
        if kind == abi.SHADOW_ROLE:
            vs = surface.shadow_vertex(views[index], row[abi.LIGHT_INDEX]-1, row[abi.FACE])
            ps, ve, pe = shaders.shadow_pixel(), "RetainedShadowVS", "RetainedShadowPS"
        elif kind in (layout.OPAQUE_ROLE, layout.ADDITIVE_ROLE):
            vs, ve = surface_cameras[row[layout.BATCH]], "RetainedCameraVS"
            if kind == layout.OPAQUE_ROLE:
                ps, pe = surface.opaque_pixel(scene.surface_materials[0]["rgb8"]), "RetainedOpaquePS"
            else:
                iw, ih, _ = dimensions[row[abi.IMAGE_INDEX]]
                ps, pe = surface.additive_pixel(iw, ih), "RetainedAdditivePS"
        else:
            vs, ve = cameras[index], "RetainedCameraVS"
            if kind == abi.AMBIENT_ROLE:
                ps, pe = shaders.ambient_pixel(views[index], index), "RetainedAmbientPS"
            elif kind == abi.LIGHT_ROLE:
                ps, pe = shaders.light_pixel(views[index], row[abi.LIGHT_INDEX]-1, index), "RetainedLightPS"
            else:
                iw, ih, _ = dimensions[index]
                ps, pe = shaders.static_post_pixel(iw, ih), "RetainedPostPS"
        role(row[abi.VS], row[abi.ROOT], ve, "vs_6_0", abi.V7_SURFACE, vs)
        role(row[abi.PS], row[abi.ROOT], pe, "ps_6_0", abi.V7_SURFACE, ps)
    init = [ins("init.create_resource", ("resource_ref", resource.resource_id)) for resource in resources]
    init.extend(ins("init.create_root_signature", ("root_signature_ref", root.root_signature_id)) for root in roots)
    init.extend(ins("init.create_pipeline", ("shader_ref", shader.shader_id), ("root_signature_ref", shader.root_signature_id))
                for shader in roles if shader.generated.target == "cs_6_0")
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
    frame = [ins("frame.set_timeline", ("u32", 1), ("u64", 0))]
    cursor, casters = 0, scene.caster_mask.bit_count()
    for depth in depths:
        # Empty caster sets still clear their independently owned shadow faces.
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
    # This preflight is selected by RDL7 itself, with no cage dependency.
    for name, records in (("RES", resources), ("PARM", parameters), ("INIT", init),
                          ("FRAM", (*frame, None)), ("RSIG", roots), ("SHDR", roles)):
        if len(records) > nwp.MAX_RECORD_COUNT:
            retained.fail("surface capacity", f"{name} has {len(records)} records, above {nwp.MAX_RECORD_COUNT}")
    return RasterLeafProgram(tuple(resources), tuple(parameters), roots, tuple(roles), tuple(init), tuple(frame), scene.duration)


def fingerprint_entries(parameters, roots, initialization):
    """Bind every procedural sidecar to its actual INIT kernel and root."""
    payloads = {record.parameter_id: record.value for record in parameters if record.type == prototype.TYPE}
    if not payloads:
        return []
    roots_by_id = {root.root_signature_id: root for root in roots}
    pipelines = {op.operands[0].value: op.operands[1].value for op in initialization if op.opcode == "init.create_pipeline"}
    entries = []
    for bind, dispatch in zip(initialization, initialization[1:]):
        if bind.opcode != "init.set_descriptor_table" or dispatch.opcode != "init.dispatch":
            continue
        resource = bind.operands[2].value
        if resource not in payloads:
            continue
        data = payloads[resource]
        packet = prototype.decode(data)
        shader_id = dispatch.operands[-1].value
        root = roots_by_id[pipelines[shader_id]]
        entries.append(dict(owner_table_id=packet.owner, ordinal=packet.ordinal, resource_id=resource,
            recipe_sha256=hashlib.sha256(data).hexdigest(), shader_id=shader_id, root_id=root.root_signature_id,
            root_sha256=hashlib.sha256(root.blob).hexdigest(),
            root_bindings=[[b.name, b.usage, b.slot, b.space, b.root_parameter] for b in root.bindings]))
    if len(entries) != len(payloads) or {e["resource_id"] for e in entries} != set(payloads):
        raise ValueError("retained prototypes require one owned INIT dispatch per payload")
    return sorted(entries, key=lambda e: (e["owner_table_id"], e["ordinal"], e["resource_id"]))
