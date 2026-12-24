"""Lower an admitted hierarchy scene into its owned RPT7 or RPT8 leaf."""

from dataclasses import replace
import struct

import nw03_compiler as compiler
import nw06_raster_contract as contract
import nw06_raster_generated as generated
import nw06_raster_hierarchy_post as post
import nw06_raster_hierarchy_surface as surface
import nw06_raster_shaders as shaders
import nwp_package as nwp
import nwp_raster_cage as cage_wire
import nwp_raster_hierarchy as wire
import nwp_raster_skin as skin
from nwp_raster import SKIN
from nw06_export import _root_signature
from nw06_raster import RasterLeafProgram, RasterShader, fail, mip_layout, vector
from nw06_raster_hierarchy_scene import MAX_ROLE_BYTES, MAX_SOURCE_BYTES
from nw06_raster_source_program import _buffer, _descriptor, _ins, _parameter, _texture


def _state(material):
    return ({"replace": 0, "add": 1, "smooth": 2}[material["blend"]]
            | {"off": 0, "read": 4, "read_write": 12}[material["depth"]]
            | {"back": 0, "front": 16, "none": 32}[material["cull"]])


def _arguments(draw_offset, first_row):
    at = draw_offset//4 + 20*first_row
    return shaders._HEADER + f"""
Buffer<uint> Parts:register(t8);
RWBuffer<uint> Args:register(u17);
""" + shaders._THREAD + f"""
void RasterArgumentsCS(uint3 id:SV_DispatchThreadID){{
    uint i=id.x;
    if(i<5u)Args[i]=i==0u?Parts[{at+5}u]:i==1u?1u:0u;
}}
"""


def lower(scene, document, extent):
    if not scene.admission:
        fail(scene.node_id, "hierarchy emission requires complete geometry and path admission")
    if extent is not None:
        width, height = vector(extent, 2, 2, 8192, "output extent", True)
        scene = replace(scene, width=width, height=height)
    wire.output_domain(scene.width, scene.height, scene.aspect, scene.post.pool_extent)
    width, height = scene.width, scene.height
    pw, ph = scene.post.pool_extent
    counts = (len(scene.prototypes), len(scene.scenes), len(scene.groups), sum(map(len, scene.materials)),
              len(scene.textures), len(scene.lights), scene.forecast["draws"])
    skinned = scene.actor is not None
    offsets, cursor = [], skin.HEADER_BYTES if skinned else wire.HEADER_BYTES
    for i, count in enumerate(counts):
        offsets.append(cursor); cursor += count*(80 if i == 6 else 32)
    resources = [
        _buffer(1, "params", compiler.PARAMETER_BUFFER_BYTES, 0, "cbv", compiler.PASS_FAMILY, "DXGI_FORMAT_R32G32B32A32_FLOAT"),
        _buffer(2, "output", 16*width*height, 0, "uav", compiler.PASS_FAMILY),
        _texture(20, "color", 1024, 1024, "rtv_srv", contract.SURFACE_FAMILY),
        _texture(21, "depth", 1024, 1024, "dsv", contract.SURFACE_FAMILY, kind="DXGI_FORMAT_D32_FLOAT"),
        _texture(22, "spatial_a", pw, ph, "uav_srv", contract.SPATIAL_FAMILY),
        _texture(23, "spatial_b", pw, ph, "uav_srv", contract.SPATIAL_FAMILY, 1),
        _buffer(24, "parts", cursor, 8, "srv")]
    settings = compiler.normalise_nw06_settings(document.settings)
    metadata = (("time", 0, "frame"), ("nw05.present.width", width, "initialization"),
                ("nw05.present.height", height, "initialization"), ("nw06.timeline.ticks_per_second", 48000, "frame"),
                ("nw06.timeline.duration_ticks", scene.duration, "frame"),
                ("nw06.timeline.frame_step_numerator", int(settings["nw06_frame_step_numerator"]), "frame"),
                ("nw06.timeline.frame_step_denominator", int(settings["nw06_frame_step_denominator"]), "frame"),
                ("nw06.timeline.stateless_scene", 1, "frame"))
    parameters = [nwp.ParameterRecord(i+1, name, "uint", phase, 1, struct.pack("<I", value))
                  for i, (name, value, phase) in enumerate(metadata)]
    roots, roles, dispatches, pipelines, frame = [], [], [], [], []
    emitted_bytes = 0

    def root(family, bindings, version=1, *, graphics=False):
        rid = len(roots)+1
        record = _root_signature(rid, family, tuple((name, usage, slot, 0, i)
                                 for i, (name, usage, slot) in enumerate(bindings)),
                                 constant_dwords={"time": 1}, flags=int(graphics))
        roots.append(replace(record, convention=f"{family}.v{version}"))
        return rid

    def role(root_id, entry, target, family, source, group=(64, 1, 1)):
        nonlocal emitted_bytes
        sid = len(roles)+1
        size = len(source.encode("utf-8"))
        charges = scene.forecast["role_charges"]
        if sid > len(charges) or size > min(charges[sid-1], MAX_ROLE_BYTES) or emitted_bytes+size > MAX_SOURCE_BYTES:
            fail(scene.node_id, "emitted specialization exceeds its prior finite HLSL charge")
        emitted_bytes += size
        shader = compiler.GeneratedShader(specialization_id=f"{scene.node_id}.raster.{sid}", entry_point=entry, target=target,
            family=family, hlsl=source, source_map=(), root_expression=scene.node_id, root_node_ids=scene.source_nodes,
            thread_group=group, execution_root=scene.node_id, execution_order=sid-1, unfused=True)
        roles.append(RasterShader(sid, root_id, shader))
        return sid

    def generate(bindings, entry, source, count, root_id=None):
        if root_id is None:
            root_id = root(contract.INIT_FAMILY, [(name, "srv" if rid == 24 else "uav", slot)
                           for name, slot, rid in bindings], wire.ROOT_VERSION)
        sid = role(root_id, entry, "cs_6_0", contract.INIT_FAMILY, source)
        dispatches.append(_ins("init.set_root_signature", ("root_signature_ref", root_id)))
        dispatches.extend(_descriptor("init", i, rid) for i, (_, _, rid) in enumerate(bindings))
        dispatches.append(_ins("init.dispatch", ("u32", (count+63)//64), ("u32", 1), ("u32", 1), ("shader_ref", sid)))
        return root_id

    prototype_rows = []
    for i, (proto, version) in enumerate(zip(scene.prototypes, scene.prototype_versions, strict=True)):
        vertex, index = 60+2*i, 61+2*i
        prototype_rows.append((i, vertex, index, proto.vertices, proto.index_count, version, 0, 0))
        if version == 1:
            resources.extend((
                _buffer(70, "skin_recipe", len(proto.recipe_bytes), 25, "srv"),
                _buffer(index, "skin_indices", len(proto.index_bytes), 26, "srv"),
                _buffer(71, "skin_scratch", 4*proto.layout.scratch, 1, "uav", SKIN),
                _buffer(vertex, "skin_vertices", 32*proto.vertices, 2, "uav", SKIN,
                        "DXGI_FORMAT_R32G32B32A32_FLOAT")))
            parameters.extend((_parameter(70, skin.RECIPE, proto.recipe_bytes),
                               _parameter(index, skin.INDICES, proto.index_bytes)))
            continue
        for rid, name, slot, kind, data, fmt in (
                (vertex, cage_wire.VERTEX_NAME, cage_wire.VERTEX_SLOT, cage_wire.VERTEX_TYPE, proto.vertex_bytes, "DXGI_FORMAT_R32G32B32A32_FLOAT"),
                (index, cage_wire.INDEX_NAME, cage_wire.INDEX_SLOT, cage_wire.INDEX_TYPE, proto.index_bytes, "DXGI_FORMAT_R32_UINT")):
            resources.append(_buffer(rid, name, len(data), slot, "srv", kind=fmt))
            parameters.append(_parameter(rid, kind, data))
    for i, bank in enumerate(scene.banks):
        rid, slot, name = 100+i, wire.BANK_SLOT+i, f"instance_bank{i}"
        resources.append(_buffer(rid, name, 80*bank.count, slot))
        generate(((name, slot, rid),), "RasterInstanceBankCS", generated.instance_hlsl(bank, slot), bank.count)
    first_rows, row_at = [], 0
    for group in scene.groups:
        for _ in range(scene.banks[group.bank].count):
            first_rows.append(row_at); row_at += len(scene.materials[group.prototype])
    for i, first_row in enumerate(first_rows):
        rid, name = 200+i, f"draw_args{i}"
        resources.append(_buffer(rid, name, 20, wire.ARGUMENT_SLOT, "uav"))
        generate((("parts", 8, 24), (name, wire.ARGUMENT_SLOT, rid)), "RasterArgumentsCS", _arguments(offsets[6], first_row), 5)
    image_rows = []
    for i, (texture, version) in enumerate(zip(scene.textures, scene.texture_versions, strict=True)):
        rid, slot, name = 300+i, wire.IMAGE_SLOT+i, f"image{i}"
        layout = mip_layout(texture)
        offset, mw, mh = layout[-1]
        image_rows.append((i, rid, texture["width"], texture["height"], len(layout), offset+mw*mh, version, int(version != 1)))
        resources.append(_buffer(rid, name, 4*(offset+mw*mh), slot))
        bindings = ((name, slot, rid),)
        image_root = generate(bindings, "RasterImageCS", shaders.image(scene, i, image_slot=wire.IMAGE_SLOT), texture["width"]*texture["height"])
        for level, (_, mw, mh) in enumerate(layout[1:], 1):
            generate(bindings, "RasterMipCS", shaders.mip(scene, i, level, image_slot=wire.IMAGE_SLOT), mw*mh, image_root)
    scene_rows = []
    for i, node in enumerate(scene.scenes):
        bank = 0 if node.bank is None else 100+node.bank
        count = 0 if node.bank is None else scene.banks[node.bank].count
        depth = 1 if node.parent is None else scene_rows[node.parent][6]+1
        flags = int(node.transform.translation is not None) | (int(node.transform.rotation is not None) << 1)
        scene_rows.append((i, 0 if node.parent is None else node.parent+1, len(node.transform.stages), flags, bank, count, depth, 0))
    material_rows, first_materials = [], []
    for p, materials in enumerate(scene.materials):
        first_materials.append(len(material_rows))
        for ordinal, (material, image) in enumerate(zip(materials, scene.images[p], strict=True)):
            material_rows.append((len(material_rows), image, 300+image, p, ordinal, _state(material),
                                  int(material["normal_mode"] == "source"), material["light_mask"]))
    light_rows = [(i, 1 if kind == "directional" else 2, light["mask"], 0, 0, 0, 0, 0)
                  for i, (kind, light) in enumerate(scene.lights)]
    frame.extend((_ins("frame.set_timeline", ("u32", 1), ("u64", 0)),
                  _ins("frame.set_render_targets", ("resource_ref", 20), ("resource_ref", 21)),
                  _ins("frame.set_viewport_scissor", ("u32", 0), ("u32", 0), ("u32", 1024), ("u32", 1024))))
    extension = ()
    if skinned:
        from nw06_raster_skin_shaders import sources
        actor = scene.prototypes[scene.actor]
        vertex = prototype_rows[scene.actor][1]
        compute = root(SKIN, skin.BINDINGS)
        frame.extend((_ins("frame.set_root_signature", ("root_signature_ref", compute)),
                      _ins("frame.set_root_constants", ("u32", 0), ("resource_ref", 1), ("u32", 1)),
                      _descriptor("frame", 1, 70), _descriptor("frame", 2, 71), _descriptor("frame", 3, vertex),
                      _ins("frame.barrier", ("u32", 4), ("resource_ref", 71)),
                      _ins("frame.barrier", ("u32", 4), ("resource_ref", vertex))))
        shader_ids = []
        for (entry, x, group), source in zip(skin.program(actor.layout), sources(actor.curve), strict=True):
            sid = role(compute, entry, "cs_6_0", SKIN, source, group)
            if shader_ids:
                frame.append(_ins("frame.barrier", ("u32", 4), ("resource_ref", 71)))
            frame.append(_ins("frame.dispatch", ("u32", x), ("u32", 1), ("u32", 1), ("shader_ref", sid)))
            shader_ids.append(sid)
        extension = (scene.actor, 70, 71, *shader_ids, compute, *actor.layout.counts, actor.layout.scratch, 0)
    draw_rows, group_rows, old_mesh, placement = [], [], None, 0
    for group_id, group in enumerate(scene.groups):
        proto = prototype_rows[group.prototype]
        count = len(scene.materials[group.prototype])
        group_rows.append((group_id, group.prototype, group.scene, first_materials[group.prototype], count,
                           len(draw_rows), count*scene.banks[group.bank].count, 100+group.bank))
        for instance in range(scene.banks[group.bank].count):
            for ordinal, material in enumerate(scene.materials[group.prototype]):
                image = scene.images[group.prototype][ordinal]
                graphics = root(contract.SURFACE_FAMILY, (("time", "cbv", 0), ("material", "srv", 0), ("instance", "srv", 2)),
                                wire.ROOT_VERSION, graphics=True)
                vs = role(graphics, "RasterVS", "vs_6_0", contract.SURFACE_FAMILY, surface.vertex(scene, group_id, ordinal, instance), (1, 1, 1))
                ps = role(graphics, "RasterPS", "ps_6_0", contract.SURFACE_FAMILY, shaders.pixel(scene, image, grouped=True), (1, 1, 1))
                pipelines.append(_ins("init.create_graphics_pipeline_state", ("shader_ref", vs), ("shader_ref", ps),
                                      ("root_signature_ref", graphics), ("resource_ref", 20), ("resource_ref", 21), ("u32", _state(material))))
                draw_rows.append((len(draw_rows), 200+placement, proto[1], proto[2], 0, proto[4], 0, proto[3], 100+group.bank,
                                  instance, 1, vs, ps, graphics, 300+image, group_id, group.prototype,
                                  first_materials[group.prototype]+ordinal, group.scene, ordinal))
                if old_mesh != proto[1:3]:
                    frame.append(_ins("frame.set_indexed_mesh", ("resource_ref", proto[1]), ("resource_ref", proto[2])))
                    old_mesh = proto[1:3]
                frame.extend((_ins("frame.set_graphics_root_signature", ("root_signature_ref", graphics)),
                              _ins("frame.set_graphics_root_constants", ("u32", 0), ("resource_ref", 1), ("u32", 1)),
                              _descriptor("frame", 1, 300+image, graphics=True), _descriptor("frame", 2, 100+group.bank, graphics=True),
                              _ins("frame.set_graphics_pipeline", ("shader_ref", vs)),
                              _ins("frame.execute_indirect", ("resource_ref", 200+placement), ("u32", 1))))
            placement += 1
    identity = skin.IDENTITY if skinned else (wire.MAGIC, wire.REVISION)
    header = (*identity, cursor, 24, *counts, len(scene.post.passes), len(scene.layers),
              width, height, 1024, 1024, pw, ph, 1, 2, 20, 21, 22, 23, *offsets, *scene.aspect, 0, 0, *extension)
    directories = (prototype_rows, scene_rows, group_rows, material_rows, image_rows, light_rows, draw_rows)
    words = (*header, *(value for directory in directories for row in directory for value in row))
    payload = struct.pack(f"<{len(words)}I", *words)
    table = wire.decode(payload, skinned=skinned)
    parameters.append(_parameter(24, skin.TABLE if skinned else wire.TYPE, payload))
    nwp.check_cage_parameter_budget(parameters)
    post_root = root(contract.SPATIAL_FAMILY, (("source", "srv", 0), ("destination", "uav", 0)))
    effects = [("RasterSpatialSeedCS", post.seed(scene.post))] + [
        ("RasterSpatialTapCS", post.tap(scene.post, i)) for i in range(len(scene.post.passes))]
    effects.append(("RasterSpatialTintCS", post.tint(scene.post)))
    previous = 20
    for i, (entry, source) in enumerate(effects):
        destination = 22+i%2
        sid = role(post_root, entry, "cs_6_0", contract.SPATIAL_FAMILY, source, (8, 8, 1))
        frame.extend((_ins("frame.set_root_signature", ("root_signature_ref", post_root)), _descriptor("frame", 0, previous),
                      _descriptor("frame", 1, destination), _ins("frame.barrier", ("u32", 4), ("resource_ref", destination)),
                      _ins("frame.dispatch", ("u32", (pw+7)//8), ("u32", (ph+7)//8), ("u32", 1), ("shader_ref", sid))))
        previous = destination
    final = root(contract.OUTPUT_FAMILY, (("time", "cbv", 0), ("color", "srv", 0), ("filtered", "srv", 1), ("output", "uav", 0)), wire.OUTPUT_VERSION)
    sid = role(final, "RasterOutputCS", "cs_6_0", contract.OUTPUT_FAMILY, post.output(scene), (8, 8, 1))
    frame.extend((_ins("frame.set_root_signature", ("root_signature_ref", final)),
                  _ins("frame.set_root_constants", ("u32", 0), ("resource_ref", 1), ("u32", 1)),
                  _descriptor("frame", 1, 20), _descriptor("frame", 2, previous), _descriptor("frame", 3, 2),
                  _ins("frame.barrier", ("u32", 4), ("resource_ref", 2)),
                  _ins("frame.dispatch", ("u32", (width+7)//8), ("u32", (height+7)//8), ("u32", 1), ("shader_ref", sid))))
    if (len(resources), len(roots), len(roles)) != tuple(scene.forecast[name] for name in ("resources", "roots", "roles")):
        fail(scene.node_id, "emitted hierarchy differs from its prior finite ledger")
    init = [_ins("init.create_resource", ("resource_ref", r.resource_id)) for r in resources]
    init.extend(_ins("init.create_root_signature", ("root_signature_ref", r.root_signature_id)) for r in roots)
    init.extend(_ins("init.create_pipeline", ("shader_ref", r.shader_id), ("root_signature_ref", r.root_signature_id))
                for r in roles if r.generated.target == "cs_6_0")
    init.extend(pipelines)
    init.extend(_ins("init.upload_resource", ("resource_ref", rid)) for rid in table.upload_ids)
    init.extend(dispatches)
    if skinned and (len(init), len(frame), sum(len(r.bindings) for r in roots)) != tuple(
            scene.forecast[name] for name in ("initialization", "frame_body", "bindings")):
        fail(scene.node_id, "skin command or binding counts differ from the reservation")
    return RasterLeafProgram(tuple(resources), tuple(parameters), tuple(roots), tuple(roles), tuple(init), tuple(frame), scene.duration,
                             projection_windows=scene.camera["source_euler"].windows)
