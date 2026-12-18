"""Editable RDL3 static assemblies consuming source15 procedural images.

This path owns a separate finite wire contract. The historical retained image
producers and fragment banks retain their original admission and shader bytes.
"""
from dataclasses import dataclass, replace
import math
import struct
from types import SimpleNamespace

import nw06_retained as retained
import nw06_ramp15 as ramp15
import nw06_work_chain15 as work15
import nw06_retained_layout as abi
import nw06_retained_mesh as mesh
from nw06_raster import effective_render_extent, integer, object_exact, strict_json, vector


# RDL3's fixed eight-sided primitive basis, in binary32 sin/cos bit pairs.
# These preserve the previous admission model's ring bits. The GPU and CPU
# consume this same basis; neither depends on a runtime transcendental library
# for a mask boundary. Authored SRT, steps, UVs and final vertices remain
# procedural and are still evaluated on the GPU.
CYLINDER8_TRIG = (
    (0x00000000, 0x3f800000), (0x3f3504f3, 0x3f3504f3),
    (0x3f800000, 0xb33bbd2e), (0x3f3504f3, 0xbf3504f3),
    (0xb3bbbd2e, 0xbf800000), (0xbf3504f5, 0xbf3504f1),
    (0xbf800000, 0x324cde2e), (0xbf3504ef, 0x3f3504f7),
)


def _rounded(value):
    """One geometry arithmetic result in the device's binary32 domain.

    Admission must not depend on preserving a subnormal through later device
    arithmetic. Model flush-to-zero, then check the resulting final geometry.
    An overflow is rejected before a later scale could hide it in binary64.
    """
    try:
        value = struct.unpack("<f", struct.pack("<f", value))[0]
    except OverflowError:
        retained.fail("assembly", "nonfinite binary32 geometry intermediate")
    if not math.isfinite(value):
        retained.fail("assembly", "nonfinite binary32 geometry intermediate")
    if 0 < abs(value) < 2**-126:
        return math.copysign(0., value)
    return value


def _srt32(point, transform):
    # StaticTransform spells out this same ordered, precise arithmetic. The
    # matrix coefficients are already rounded by the existing rotation helper.
    rotation = mesh.rotation(transform[3:6])
    scaled = tuple(_rounded(x*s) for x, s in zip(point, transform[:3], strict=True))
    result = []
    for k in range(3):
        terms = [_rounded(scaled[j]*rotation[j][k]) for j in range(3)]
        result.append(_rounded(_rounded(_rounded(terms[0]+terms[1])+terms[2])+transform[6+k]))
    return tuple(result)


def _cross32(a, b):
    return tuple(_rounded(_rounded(a[j]*b[k])-_rounded(a[k]*b[j]))
                 for j, k in ((1, 2), (2, 0), (0, 1)))


def _sub32(a, b):
    return tuple(_rounded(x-y) for x, y in zip(a, b, strict=True))


def _primitive32(primitive, topology):
    """Evaluate the shared primitive basis; never supply a vertex payload."""
    keys, count = topology
    kind, tess, flags, transform = (primitive[k] for k in ("kind", "tessellation", "flags", "srt"))
    positions, uvs, masks = [], [], []
    for key in keys[:count]:
        if kind == "box":
            p = [_rounded(_rounded(key[k]/tess[k])-.5) for k in range(3)]
            scale = transform[:3] if flags & 8 else (1., 1., 1.)
            side = key[3]
            bm = 1. if side & 1 else -1.
            if side//2 == 0:
                uv = [_rounded(_rounded(bm*p[2]*scale[2])+_rounded(scale[2]*.5)),
                      _rounded(_rounded(-p[1]*scale[1])+_rounded(scale[1]*.5)), 0.]
            elif side//2 == 1:
                uv = [_rounded(_rounded(p[0]*scale[0])+_rounded(scale[0]*.5)),
                      _rounded(_rounded(-bm*p[2]*scale[2])+_rounded(scale[2]*.5)), 0.]
            else:
                uv = [_rounded(_rounded(-bm*p[0]*scale[0])+_rounded(scale[0]*.5)),
                      _rounded(_rounded(-p[1]*scale[1])+_rounded(scale[1]*.5)), 0.]
            if flags & 2:
                offset = {4: scale[2], 1: _rounded(scale[2]+scale[0]),
                          5: _rounded(_rounded(2*scale[2])+scale[0])}.get(side, 0.)
                uv[0] = _rounded(uv[0]+offset)
            if flags & 4:
                p[1] = _rounded(p[1]+.5)
            mask = 1 << side
        elif kind == "grid":
            p = [_rounded(_rounded(key[0]/tess[0])-.5), 0.,
                 _rounded(_rounded(key[2]/tess[1])-.5)]
            uv = [_rounded(p[0]+.5 if key[3] == 0 else .5-p[0]), _rounded(.5-p[2]), 0.]
            mask = 1 if key[3] == 0 else 2
        else:
            sine, cosine = struct.unpack("<2f", struct.pack("<2I", *CYLINDER8_TRIG[key[0]]))
            p = [0. if key[2] else _rounded(.5*sine),
                 float(key[1])-.5, 0. if key[2] else _rounded(-.5*cosine)]
            if key[3] == 0:
                # The seam's authored coordinate is 1, not the wrapped ring0.
                side = keys[0][0]
                uv = [float(side+(len(positions) >= 2))/8., 1.-key[1], 0.]
                mask = 0
            else:
                uv = [_rounded(p[0]+.5), _rounded(.5-p[2]*(1 if key[3] == 1 else -1)), 0.]
                mask = 1
        positions.append(_srt32(p, transform)); uvs.append(tuple(uv)); masks.append(mask)
    return positions, uvs, masks


def _checked_geometry(recipe, active, *, radius=False):
    """Check every emitted face through all GPU arithmetic stages.

    The old mesh evaluator still owns selected integer topology. Inactive
    faces do not execute in StaticCS. In an emitted face, masks use the rounded
    positions as on the GPU; dropping a face is already resolved by topology.
    """
    from nw06_retained_shaders import _topology
    maximum_radius = 0.
    prototypes = {p["id"]: p for p in recipe["prototypes"]}
    topology = {key: _topology(p) for key, p in prototypes.items()}
    for _, instance, face in active:
        placement = recipe["placements"][instance]
        primitive = prototypes[placement["prototype"]]
        points, uvs, masks = _primitive32(primitive, topology[placement["prototype"]][face.source_face])
        for step in placement["steps"]:
            op = step["op"]
            if op in ("position_srt", "uv_srt"):
                values = points if op == "position_srt" else uvs
                for j, value in enumerate(values):
                    if not step["mask"] or masks[j] & step["mask"]:
                        values[j] = _srt32(value, step["srt"])
            elif op == "select_box":
                for j, value in enumerate(points):
                    selected = all(abs(_rounded(value[k]-step["center"][k])) <= _rounded(step["size"][k]*.5)
                                   for k in range(3))
                    masks[j] = (masks[j] & ~step["bit"]) | (step["bit"] if selected else 0)
            elif op == "invert":
                points.reverse(); uvs.reverse(); masks.reverse()
            elif op == "uv_project":
                normal = _cross32(_sub32(points[1], points[0]), _sub32(points[2], points[0]))
                axis = max(range(3), key=lambda k: abs(normal[k]))
                sign = 1 if normal[axis] > 0 else -1
                for j, value in enumerate(points):
                    q = _srt32(value, step["srt"])
                    uvs[j] = ((sign*q[2], -q[1], 0.) if axis == 0 else
                              (q[0], -sign*q[2], 0.) if axis == 1 else (-sign*q[0], -q[1], 0.))
            elif op == "bend":
                for j, value in enumerate(points):
                    t = min(1., max(0., _rounded(_rounded(value[1]-step["range"][0]) /
                                                _rounded(step["range"][1]-step["range"][0]))))
                    a, b = _srt32(value, step["a"]), _srt32(value, step["b"])
                    points[j] = tuple(_rounded(a[k]+_rounded(_rounded(b[k]-a[k])*t)) for k in range(3))
        points = [_srt32(p, recipe["transform"]) for p in points]
        if radius:
            maximum_radius = max(maximum_radius, *(math.hypot(*point) for point in points))
        if any(abs(x) > 128 for p in points for x in p):
            retained.fail("assembly", "binary32 position exceeds finite bound")
        if any(abs(x) > 4096 for uv in uvs for x in uv):
            retained.fail("assembly", "binary32 UV exceeds finite bound")
        for j in range(2, len(points)):
            a, b = _sub32(points[j-1], points[0]), _sub32(points[j], points[0])
            normal = _cross32(a, b)
            square = [_rounded(x*x) for x in normal]
            norm2 = _rounded(_rounded(square[0]+square[1])+square[2])
            if norm2 <= _rounded(1e-20):
                retained.fail("assembly", "degenerate binary32 static triangle or zero normal")

    return math.nextafter(maximum_radius, math.inf) if radius else None


@dataclass(frozen=True)
class StaticScene:
    node_id: str
    source_nodes: tuple
    width: int
    height: int
    duration: int
    aspect: tuple
    assembly: dict
    image: dict | ramp15.Ramp | work15.Chain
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


def read(document, *, _independent_lights=False):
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
    chain = work15.owned_source(document)
    ramp = ramp15.owned_source(document)
    if chain:
        reached.update(chain.node_ids)
    else:
        image = upstream(render, "texture", ramp.operator_id if ramp else "nw.texture.channels15",
                         "1.0.0" if ramp else "2.0.0", "out")
        if image.inputs or image.frequency != "initialization" or image.residency != "logical":
            retained.fail("image", "procedural recipe must be input-free initialization/logical")
    assembly = upstream(render, "mesh", "nw.mesh.assembly", "2.0.0", "out")
    if assembly.inputs or reached != set(nodes):
        retained.fail("closure", "dead side source or undeclared dependency")
    rv = retained.node_values(render)
    if rv["sampling"] != "uv0_wrap_aniso4_v1" or rv["output_view"] != "receiver":
        retained.fail("sampling", "expected the static UV0 receiver contract")
    im = chain or (ramp15.read(image) if ramp else image_recipe(
        strict_json(raster_values(image)["recipe"], image.node_id), image.version))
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
    _checked_geometry(recipe, active)
    return StaticScene(**render_fields(document, render, rv, _independent_lights),
                       assembly=recipe, image=im, ranges=ranges, triangles=triangles,
                       receivers=(SimpleNamespace(material=material, ambient=ambient),))


def render_fields(document, render, rv, independent_lights):
    grade = strict_json(rv["grade"], render.node_id)
    object_exact(grade, ("c0", "c1", "gain"), "grade")
    grade = dict(c0=retained._rgb(grade["c0"], "grade"), c1=retained._rgb(grade["c1"], "grade"),
                 gain=retained.f32(grade["gain"], 0, 4, "grade"))
    width, height = effective_render_extent(document)
    integer(width, 2, 8192, "width"); integer(height, 2, 8192, "height")
    aspect = vector(rv["content_aspect"], 2, 1, 65535, "aspect", True)
    if math.gcd(*aspect) != 1:
        retained.fail("aspect", "must be reduced")
    return dict(node_id=render.node_id, source_nodes=tuple(sorted(document.nodes)), width=width, height=height,
                duration=integer(rv["duration_ticks"], 1, 0xfffffffe, "duration"), aspect=aspect,
                camera=retained.camera(strict_json(rv["camera"], render.node_id)),
                lights=retained.lights(strict_json(rv["lights"], render.node_id), version=3,
                                       independent_rows=independent_lights), grade=grade)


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
    import nw06_retained_geometry_wire as wire
    paired = scene.version == 6
    deformed = paired and scene.deformed
    banks = scene.image if paired else (scene.image,)
    def image_pipeline(im):
        if isinstance(im, work15.Chain):
            if paired:
                retained.fail("image", "packed-15 Work chain belongs only to RDL3")
            w, h = im.ramp.width, im.ramp.height
            return (w, h, 1), (work15.work_stage(im), *images.source15_finalize(w, h, 6))
        if isinstance(im, ramp15.Ramp):
            if paired:
                retained.fail("image", "ramp15 belongs only to the RDL3 image bank")
            return (im.width, im.height, 1), (
                ramp15.work_stage(im), *images.source15_finalize(im.width, im.height, 6))
        return (im["width"], im["height"], len(im["branches"])), tuple(images.source15_stages(im))

    dimensions, chains = zip(*(image_pipeline(im) for im in banks), strict=True)
    recipes = {}
    if paired:
        from nw06_static_group import payload
        if deformed:
            from nw06_static_deform_shader import kernel
        else:
            from nw06_static_group_shader import kernel
        import nw06_retained_motion as motion
        init_family, surface, output, table_type = abi.V6_INIT, abi.V6_SURFACE, abi.V6_OUTPUT, abi.V6_TABLE_TYPE
        vertices = sum(span[0] for span in scene.ranges)
        rows = abi.group_rows(scene.ranges, scene.caster_mask)
        table = abi.group_blob(rows, dimensions, scene.caster_mask)
        computes = abi.group_computes(rows, scene.ranges, chains, (w, h), deformed=deformed)
        rootspec = abi.group_roots(scene.caster_mask)
        recipes = {rid: payload(scene.assembly[i], i, abi.TABLE) for i, rid in enumerate(wire.PRODUCER_IDS)}
    else:
        init_family, surface, output, table_type = abi.V3_INIT, abi.V3_SURFACE, abi.V3_OUTPUT, abi.V3_TABLE_TYPE
        vertices = 3*len(scene.triangles)
        span = scene.ranges[0]
        rows = abi.static_draw_rows(vertices, span["material"], span["source_pass"])
        table = abi.static_draw_blob(rows, *dimensions[0])
        computes = abi.static_computes(rows, vertices, ((s.entry, s.threads) for s in chains[0]), (w, h))
        rootspec = abi.static_roots()

    def ins(op, *args):
        return nwp.Instruction(op, tuple(nwp.InstructionOperand(k, v) for k, v in args))

    def buffer(ident, slot, size):
        name, usage, fmt = abi.V3_BUFFER_ROLES[slot]
        return nwp.ResourceDescriptor(ident, name, "buffer", fmt, usage, init_family, slot, 0, size_bytes=size)

    def target(ident, slot, width, height):
        name, usage, fmt = abi.V3_TARGET_ROLES[slot]
        return nwp.ResourceDescriptor(ident, name, "texture2d", fmt, usage, surface, slot, 0,
                                      width=width, height=height, size_bytes=4*width*height)

    image_buffers = []
    for i, (iw, ih, branches) in enumerate(dimensions):
        image = abi.V6_IMAGES[i]
        texels = sum(x*y for _, x, y in abi.static_mip_layout(iw, ih))
        image_buffers.extend((buffer(image, 4, 4*texels), buffer(image+1, 5, 8*iw*ih*branches),
                              buffer(image+2, 6, 8*iw*ih*branches)))
    resources = [
        nwp.ResourceDescriptor(1, "params", "buffer", abi.FLOAT4, "cbv", compiler.PASS_FAMILY, 0, 0,
                                size_bytes=compiler.PARAMETER_BUFFER_BYTES),
        nwp.ResourceDescriptor(2, "output", "buffer", abi.UINT, "uav", compiler.PASS_FAMILY, 0, 0, size_bytes=16*w*h),
        buffer(abi.TABLE, 0, len(table)), buffer(abi.ATTENUATION, 1, 32**3*4),
        buffer(abi.VERTICES, 2, vertices*32), buffer(abi.INDICES, 3, vertices*4),
        *image_buffers,
        *(nwp.ResourceDescriptor(rid, wire.RESOURCE_NAME, "buffer", abi.UINT, "srv", init_family,
                                 wire.SLOT, 0, size_bytes=len(data)) for rid, data in recipes.items()),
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
    parameters.append(nwp.ParameterRecord(abi.TABLE, f"nw.buffer.init.{abi.TABLE}", table_type,
                                          "initialization", len(table)//4, table))
    if paired:
        recipe_type = wire.DEFORMED_TYPE if deformed else wire.TYPE
        parameters.extend(nwp.ParameterRecord(rid, f"nw.buffer.init.{rid}", recipe_type, "initialization",
                                              len(data)//4, data) for rid, data in recipes.items())
        nwp.check_geometry_recipe_parameter_budget(parameters)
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

    header = 16 if paired else 8
    for spec in computes:
        source = {"arguments": lambda: shaders.arguments(rows[spec.index]).replace("uint row=4u+", f"uint row={header}u+"),
                  "attenuation": shaders.attenuation,
                  "static": lambda: shaders.static_producer(scene),
                  "image": lambda: chains[0][spec.index].source,
                  "group": lambda: kernel(),
                  "chain": lambda: chains[spec.index][spec.level].source,
                  "output": lambda: shaders.output(scene).replace("Buffer<uint> Image:register(t1);\n", "")}[spec.role]()
        role(spec.id, spec.root, spec.entry, "cs_6_0", init_family if spec.phase == "init" else output,
             source, spec.group)
    views = (tuple(replace(scene, version=3, model_transform=model) for model in scene.model_transform)
             if paired else (scene,))
    camera_vertex = motion.camera_vertex if paired else shaders.static_camera_vertex
    shadow_vertex = motion.shadow_vertex if paired else shaders.static_shadow_vertex
    cameras = tuple(camera_vertex(view) for view in views)
    for row in rows:
        i = row[abi.GROUP] if paired else 0
        view = views[i]
        iw, ih, _ = dimensions[i]
        kind = row[abi.ROLE]
        if kind == abi.SHADOW_ROLE:
            vs, ps = shadow_vertex(view, row[abi.LIGHT_INDEX]-1, row[abi.FACE]), shaders.shadow_pixel()
            ve, pe = "RetainedShadowVS", "RetainedShadowPS"
        else:
            vs, ve = cameras[i], "RetainedCameraVS"
            if kind == abi.AMBIENT_ROLE:
                ps, pe = shaders.ambient_pixel(view, i), "RetainedAmbientPS"
            elif kind == abi.LIGHT_ROLE:
                ps, pe = shaders.light_pixel(view, row[abi.LIGHT_INDEX]-1, i), "RetainedLightPS"
            else:
                ps, pe = shaders.static_post_pixel(iw, ih), "RetainedPostPS"
        role(row[abi.VS], row[abi.ROOT], ve, "vs_6_0", surface, vs)
        role(row[abi.PS], row[abi.ROOT], pe, "ps_6_0", surface, ps)
    init = [ins("init.create_resource", ("resource_ref", r.resource_id)) for r in resources]
    init.extend(ins("init.create_root_signature", ("root_signature_ref", r.root_signature_id)) for r in roots)
    init.extend(ins("init.create_pipeline", ("shader_ref", r.shader_id), ("root_signature_ref", r.root_signature_id))
                for r in roles if r.generated.target == "cs_6_0")
    init.extend(ins("init.create_graphics_pipeline_state", ("shader_ref", r[abi.VS]), ("shader_ref", r[abi.PS]),
                    ("root_signature_ref", r[abi.ROOT]), ("resource_ref", r[abi.TARGET_COLOR]),
                    ("resource_ref", r[abi.TARGET_DEPTH]), ("u32", r[abi.STATE])) for r in rows)
    init.append(ins("init.upload_resource", ("resource_ref", abi.TABLE)))
    init.extend(ins("init.upload_resource", ("resource_ref", rid)) for rid in recipes)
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
    cursor = 0
    count = scene.caster_mask.bit_count() if paired else 1
    for depth in abi.SHADOW_DEPTHS:
        frame.extend(targets(abi.SHADOW_COLOR, depth, (0, 0, 512, 512)))
        for row in rows[cursor:cursor+count]:
            frame.extend(draw(row))
        cursor += count
    frame.extend(ins("frame.barrier", ("u32", 8), ("resource_ref", rid)) for rid in abi.SHADOW_DEPTHS)
    frame.extend(targets(abi.COLOR, abi.DEPTH, scene.viewport))
    for row in rows[cursor:]:
        if row[abi.ROLE] == abi.POST_ROLE:
            frame.append(ins("frame.barrier", ("u32", 8), ("resource_ref", row[abi.IMAGE])))
        frame.extend(draw(row))
    frame.extend(dispatch(computes[-1]))
    return RasterLeafProgram(tuple(resources), tuple(parameters), roots, tuple(roles), tuple(init), tuple(frame), scene.duration)
