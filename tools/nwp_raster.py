"""Closed ownership proof for the stateless typed raster package route.

This parses ordinary NWP records; no serialized exemption or resource-name
heuristic can create ownership. The returned sets are used only after the
complete schedule and per-bank initialization have succeeded.
"""
from __future__ import annotations

from dataclasses import dataclass
import struct

INIT = "compute.nw06.raster_init"
SURFACE = "graphics.nw06.raster_surface"
OUTPUT = "compute.nw06.raster_output"
SPATIAL = "compute.nw06.raster_spatial"
SKIN = "compute.nw06.raster_skin"
FAMILIES = frozenset((INIT, SURFACE, OUTPUT, SPATIAL, SKIN))
NEW_PIPELINE = "init.create_graphics_pipeline_state"
NEW_FRAME = frozenset(("frame.set_indexed_mesh", "frame.set_viewport_scissor"))
UINT = "DXGI_FORMAT_R32_UINT"
FLOAT4 = "DXGI_FORMAT_R32G32B32A32_FLOAT"
RGBA8 = "DXGI_FORMAT_R8G8B8A8_UNORM"
D32 = "DXGI_FORMAT_D32_FLOAT"
STORAGE = (("position0", "uav_srv", UINT), ("position1", "uav_srv", UINT),
           ("position2", "uav_srv", UINT), ("vertices", "uav", FLOAT4),
           ("indices", "uav", UINT), ("instance", "uav_srv", UINT),
           ("args", "uav", UINT), ("image0", "uav_srv", UINT),
           ("image1", "uav_srv", UINT))


class RasterError(ValueError):
    pass


def require(condition, message):
    if not condition:
        raise RasterError(message)


def advertised(capability):
    return NEW_PIPELINE in capability.required_init_instructions


def present(package, other=None):
    from nwp_raster_cage import TYPES
    from nwp_raster_grouped import STENCIL_TYPE
    from nwp_raster_mesh_topology import TYPE as TOPOLOGY_TYPE
    from nwp_raster_source import TYPE as SOURCE_TYPE
    from nwp_raster_hierarchy import TYPE as HIERARCHY_TYPE

    own = (any(p.type in {"raster_parts_v2", "raster_parts_v3", "raster_parts_v4", "raster_parts_v5", SOURCE_TYPE, HIERARCHY_TYPE, "raster_parts_v8", STENCIL_TYPE, TOPOLOGY_TYPE, *TYPES} for p in package.parameters)
           or any(r.pass_family in FAMILIES for r in package.resources)
           or any(r.family in FAMILIES for r in (*package.root_signatures, *package.shaders)))
    if own:
        return True
    if other is None:
        return (advertised(package.capability)
                or any(i.opcode == NEW_PIPELINE for i in package.initialization)
                or any(i.opcode in NEW_FRAME for i in package.frame))
    spans = {i for a, b in other.body_spans for i in range(a, b)}
    return (any(i.opcode == NEW_PIPELINE and at not in other.init_indices for at, i in enumerate(package.initialization))
            or any(i.opcode in NEW_FRAME and at not in spans for at, i in enumerate(package.frame)))


def _v1_descriptor_shape(resource):
    """Only exact new-family shapes may defer the *duplicate slot* check.

    This is deliberately not an acceptance predicate: ordinary size/limits
    checks still run early and final admission requires parse_ownership.
    """
    r = resource
    if r.binding_space or r.flags or r.array_size != 1 or r.mip_levels != 1:
        return False
    if r.pass_family == INIT:
        if r.kind != "buffer" or (r.width, r.height, r.depth) != (0, 0, 0):
            return False
        if (not 0 <= r.binding_slot < len(STORAGE)
                or (r.name, r.usage, r.format) != STORAGE[r.binding_slot]):
            return False
        size = r.size_bytes
        if r.binding_slot <= 2:
            return 8 * 12 <= size <= 4098 * 12 and size % 12 == 0
        if r.binding_slot == 3:
            return 8 * 32 <= size <= 4098 * 32 and size % 32 == 0
        if r.binding_slot == 4:
            return 6 * 6 * 4 <= size <= 4096 * 6 * 4 and size % 24 == 0
        if r.binding_slot == 5:
            return size == 80
        if r.binding_slot == 6:
            return size == 20
        return 20 <= size <= 87381 * 4 and size % 4 == 0
    if r.pass_family == SURFACE:
        return (r.kind == "texture2d" and r.binding_slot == 0 and r.depth == 0
                and 2 <= r.width <= 8192 and 2 <= r.height <= 8192
                and r.size_bytes == 4 * r.width * r.height
                and (r.name, r.usage, r.format) in (("color", "rtv_srv", RGBA8),
                                                                 ("depth", "dsv", D32)))
    return False  # output and clock have existing ordinary alias descriptors


def descriptor_shape(resource):
    from nwp_raster_multipart import storage_shape
    from nwp_raster_grouped import generated_shape, storage_shape as grouped_shape
    from nwp_raster_skin import descriptor_shape as skin_shape
    from nwp_raster_cage import descriptor_shape as cage_shape
    from nwp_raster_source import descriptor_shape as source_shape
    from nwp_raster_hierarchy import descriptor_shape as hierarchy_shape

    from nwp_raster_grouped import stencil_shape
    from nwp_raster_mesh_topology import descriptor_shape as topology_shape
    r = resource
    return (stencil_shape(r) or topology_shape(r) or _v1_descriptor_shape(r) or _spatial_descriptor_shape(r) or cage_shape(r) or source_shape(r) or hierarchy_shape(r) or skin_shape(r) or
            (r.pass_family == INIT and r.kind == "buffer" and not (r.width or r.height or r.depth)
             and not (r.binding_space or r.flags) and r.array_size == r.mip_levels == 1 and
             (storage_shape(r) or grouped_shape(r) or generated_shape(r))))


def _spatial_descriptor_shape(r):
    return (r.pass_family == SPATIAL and r.kind == "texture2d" and r.format == RGBA8
            and r.usage == "uav_srv" and (r.binding_slot, r.name) in ((0, "spatial_a"), (1, "spatial_b"))
            and not (r.binding_space or r.depth or r.flags) and r.array_size == r.mip_levels == 1
            and 1 <= r.width <= 8192 and 1 <= r.height <= 8192
            and r.size_bytes == 4 * r.width * r.height)


@dataclass(frozen=True)
class RasterBank:
    graphics_root: int
    output_root: int
    resources: frozenset[int]
    roots: frozenset[int]
    shaders: frozenset[int]
    vertex: int
    index: int
    arguments: int
    color: int
    depth: int
    images: tuple[int, ...]
    instance: int
    width: int
    height: int
    body: tuple
    parts: tuple = ()


@dataclass(frozen=True)
class RasterOwnership:
    banks: tuple[RasterBank, ...]
    resource_ids: frozenset[int]
    root_ids: frozenset[int]
    shader_ids: frozenset[int]
    init_indices: frozenset[int]
    # Absolute frame-body begin -> exclusive end, before the global suffix.
    body_spans: tuple[tuple[int, int], ...]
    # Exact root parameter -> resource role views validated at every use.
    bindings: tuple[tuple[int, int, int], ...]
    part_table_ids: frozenset[int] = frozenset()

    def binds(self, root_id, parameter, resource_id):
        return (root_id, parameter, resource_id) in self.bindings


def _args(instruction, opcode, types):
    types = tuple(types)
    require(instruction.opcode == opcode and tuple(a.type for a in instruction.operands) == types,
            "expected " + opcode + " with exact operands")
    values = tuple(a.value for a in instruction.operands)
    for value, kind in zip(values, types):
        if kind in ("u32", "resource_ref", "root_signature_ref", "shader_ref"):
            require(type(value) is int and 0 <= value <= 0xffffffff, opcode + " has a non-uint operand")
        elif kind == "u64":
            require(type(value) is int and 0 <= value <= 0xffffffffffffffff, opcode + " has a non-uint64 operand")
    return values


def _exact(instruction, opcode, *args):
    values = _args(instruction, opcode, (kind for kind, _ in args))
    require(values == tuple(value for _, value in args), "wrong role or stale binding in " + opcode)


def _unique(records, id_field):
    result = {}
    for row in records:
        value = getattr(row, id_field)
        require(type(value) is int and 0 < value <= 0xffffffff and value not in result,
                "duplicate or invalid " + id_field)
        result[value] = row
    return result


def _root(record, family, bindings, *, version=1):
    # Dense ordering is part of the ordinary compiler ABI, not a name fallback.
    expected = tuple((name, usage, slot, 0, i) for i, (name, usage, slot) in enumerate(bindings))
    actual = tuple((b.name, b.usage, b.slot, b.space, b.root_parameter) for b in record.bindings)
    require(record.family == family and record.convention == f"{family}.v{version}"
            and actual == expected and record.dword_cost == len(expected),
            "raster root has an undeclared binding form")
    import nwp_package as nwp
    diagnostics = []
    flags = []
    versions = []
    decoded = nwp._decode_root_signature_blob(record.blob, diagnostics, flags, version_out=versions)
    require(decoded is not None and not diagnostics and decoded[0], "raster root has malformed serialized bindings")
    if family == SKIN:
        # The fifth range word is the descriptor offset only in Root Signature 1.0.
        require(versions == [1], "skin requires serialized Root Signature 1.0")
        params, ranges = decoded
        require(flags == [0] and len(params) == 4 and len(ranges) == 3
                and {p[2] for p in params[1:]} == {0,1,2}, "skin serialized root extent or flags differ")
        for parameter, (_, usage, slot) in zip(params[1:], bindings[1:], strict=True):
            require(parameter[:2] == (0,0) and parameter[3] == 1 and
                    ranges[parameter[2]] == (int(usage == "uav"), 1, slot, 0, 0),
                    "skin serialized descriptor differs")
    if any(usage == "cbv" for _, usage, _ in bindings):
        require(decoded[0][0] == (1, 0, 0, 0, 1), "raster clock requires exactly one DWORD at b0/root0")


def _shader(record, family, root_id, entry, target, group):
    require((record.family, record.root_signature_id, record.entry_point, record.target,
             record.thread_group_x, record.thread_group_y, record.thread_group_z, record.flags) ==
            (family, root_id, entry, target, *group, 0), "raster shader role, stage or root mismatch")


def parse_ownership(package, other=None):
    """Return a proof for every supplied new record, or raise RasterError."""
    import nwp_raster_multipart as multipart
    import nwp_raster_grouped as grouped
    import nwp_raster_mesh_topology as topology
    import nwp_raster_cage as cage
    import nwp_raster_source as source
    import nwp_raster_hierarchy as hierarchy
    import nwp_raster_skin as skin

    require(present(package, other) and advertised(package.capability), "raster closure requires its capability opcode")
    require(not package.history and not package.release_checkpoints, "stateless raster closure contains history")
    resources = _unique(package.resources, "resource_id")
    roots = _unique(package.root_signatures, "root_signature_id")
    shaders = _unique(package.shaders, "shader_id")
    new_resources = {i for i, r in resources.items() if r.pass_family in FAMILIES}
    new_roots = {i for i, r in roots.items() if r.family in FAMILIES}
    new_shaders = {i for i, r in shaders.items() if r.family in FAMILIES}
    require(new_resources and new_roots and new_shaders, "CAP-only raster exception has no complete closure")
    require(all(descriptor_shape(resources[i]) for i in new_resources), "raster resource role or checked shape mismatch")
    require(package.parameters, "raster closure has no shared time parameter")
    p = package.parameters[0]
    require((p.parameter_id, p.name, p.type, p.phase, p.component_count, p.value,
             p.timeline_start_frame, p.timeline_end_frame, p.timeline_step, p.timeline_interpolation) ==
            (1, "time", "uint", "frame", 1, bytes(4), 0, 0, 0, "none"), "first parameter must be the exact shared uint clock")
    require(not any(p.name.startswith("nw06.params.") for p in package.parameters),
            "raster leaves may not inject a relocated scalar parameter bank")
    clock, output = resources.get(1), resources.get(2)
    require(clock is not None and output is not None, "missing declared raster aliases")
    def alias(r, name, usage, fmt, size=None):
        return ((r.name, r.kind, r.usage, r.format, r.pass_family, r.binding_slot, r.binding_space,
                 r.width, r.height, r.depth, r.array_size, r.mip_levels, r.flags) ==
                (name, "buffer", usage, fmt, "compute.math_noise", 0, 0, 0, 0, 0, 1, 1, 0)
                and (size is None or r.size_bytes == size))
    require(alias(clock, "params", "cbv", FLOAT4, 64) and alias(output, "output", "uav", UINT),
            "raster clock/output alias descriptors differ from the ordinary package ABI")

    part_tables, table_by_root = multipart.tables(package.parameters, resources)
    group_tables, group_by_root = grouped.tables(package.parameters, resources)
    hierarchy_tables, hierarchy_by_root = hierarchy.tables(package.parameters, resources)
    require(not (group_tables.keys() & hierarchy_tables.keys() or group_by_root.keys() & hierarchy_by_root.keys()),
            "hierarchy and grouped tables overlap ownership")
    group_tables.update((rid, table.draws) for rid, table in hierarchy_tables.items())
    group_by_root.update(hierarchy_by_root)
    cage_tables = {p.parameter_id for p in package.parameters if p.type == grouped.CAGE_TYPE}
    generated_tables = {p.parameter_id for p in package.parameters if p.type == grouped.GENERATED_TYPE}
    source_tables = {p.parameter_id for p in package.parameters if p.type == source.TYPE}
    # Skin scratch and vertices are frame outputs. Even a scalar PARM record
    # must not occupy their ID or reserved initialization name.
    mutable = {rid for rid in new_resources if resources[rid].pass_family == SKIN}
    if mutable:
        reserved = {f"nw.buffer.init.{rid}" for rid in mutable}
        require(all(p.parameter_id not in mutable and p.name not in reserved for p in package.parameters),
                "parameter shadows a mutable skin buffer")
    cage_payloads = cage.validate_ids(package.parameters, resources)
    skin_windows = {rid: skin.admission(table, cage_payloads, resources)
                    for rid, table in hierarchy_tables.items() if table.skinned}
    stencil_payloads = {}
    for parameter in package.parameters:
        if parameter.type == grouped.STENCIL_TYPE:
            rid = parameter.parameter_id
            grouped.stencil_parameter(parameter, resources.get(rid))
            require(rid not in stencil_payloads, "duplicate subdivision stencil payload")
            stencil_payloads[rid] = parameter
    require(set(stencil_payloads) == {rid for rid, r in resources.items() if grouped.stencil_shape(r)},
            "unpaired subdivision stencil descriptor")
    topology_payloads = {}
    for parameter in package.parameters:
        if parameter.type == topology.TYPE:
            rid = parameter.parameter_id
            topology.parameter_shape(parameter, resources.get(rid))
            require(rid not in topology_payloads and sum(p.name == parameter.name for p in package.parameters) == 1,
                    "duplicate mesh topology payload")
            topology_payloads[rid] = parameter
    require(topology_payloads.keys() == {rid for rid, r in resources.items() if topology.descriptor_shape(r)},
            "unpaired mesh topology descriptor")
    upload_ids = part_tables.keys() | group_tables.keys() | cage_payloads.keys() | stencil_payloads.keys() | topology_payloads.keys()
    require(not (topology_payloads.keys() & (part_tables.keys() | group_tables.keys() |
                                             cage_payloads.keys() | stencil_payloads.keys())),
            "overlapping mesh topology payload IDs")
    require(not (cage_payloads.keys() & (part_tables.keys() | group_tables.keys())), "overlapping cage payload IDs")
    require(not (part_tables.keys() & group_tables.keys() or table_by_root.keys() & group_by_root.keys()),
            "raster table versions overlap ownership")
    uploads = {}
    pipelines = {}
    init_blocks = []
    claimed_init = set()
    created_resources, created_roots, created_shaders = set(), set(), set()
    init = tuple(package.initialization)
    other_init = other.init_indices if other else frozenset()
    other_spans = dict(other.body_spans) if other else {}
    i = 0
    while i < len(init):
        if i in other_init:
            i += 1
            continue
        op = init[i]
        if op.opcode == "init.create_resource":
            rid, = _args(op, op.opcode, ("resource_ref",))
            require(rid in resources and rid not in created_resources, "missing or duplicate resource creation")
            created_resources.add(rid)
            if rid in new_resources: claimed_init.add(i)
        elif op.opcode == "init.upload_resource" and len(op.operands) == 1 and op.operands[0].value in upload_ids:
            rid, = _args(op, op.opcode, ("resource_ref",))
            require(rid in created_resources and rid not in uploads, "raster table upload must follow unique creation")
            uploads[rid] = i
            claimed_init.add(i)
        elif op.opcode == "init.create_root_signature":
            rid, = _args(op, op.opcode, ("root_signature_ref",))
            require(rid in roots and rid not in created_roots, "missing or duplicate root creation")
            created_roots.add(rid)
            if rid in new_roots: claimed_init.add(i)
        elif op.opcode == "init.create_pipeline":
            sid, rid = _args(op, op.opcode, ("shader_ref", "root_signature_ref"))
            require(sid in shaders and rid in created_roots and sid not in created_shaders,
                    "pipeline requires a unique shader and already created root")
            created_shaders.add(sid)
            if sid in new_shaders or rid in new_roots:
                require(sid in new_shaders and rid in new_roots and shaders[sid].family in (INIT, OUTPUT, SPATIAL, SKIN)
                        and shaders[sid].root_signature_id == rid and shaders[sid].target == "cs_6_0",
                        "raster compute pipeline has foreign ownership")
                claimed_init.add(i)
        elif op.opcode == NEW_PIPELINE:
            vs, ps, rid, color, depth, state = _args(op, NEW_PIPELINE,
                ("shader_ref", "shader_ref", "root_signature_ref", "resource_ref", "resource_ref", "u32"))
            require(vs in new_shaders and ps in new_shaders and vs != ps and
                    vs not in created_shaders and ps not in created_shaders and rid in created_roots
                    and rid in new_roots and color in created_resources and depth in created_resources,
                    "raster graphics pipeline requires unique created owned records")
            require(state <= 0x3f and (state & 3 in (0, 1) or
                    (state & 3 == 2 and roots[rid].convention in (SURFACE + ".v3", f"{SURFACE}.v{source.ROOT_VERSION}",
                                                               f"{SURFACE}.v{hierarchy.ROOT_VERSION}"))) and (state >> 4) & 3 != 3
                    and (not state & 8 or bool(state & 4)), "undeclared raster pipeline state")
            _shader(shaders[vs], SURFACE, rid, "RasterVS", "vs_6_0", (1, 1, 1))
            _shader(shaders[ps], SURFACE, rid, "RasterPS", "ps_6_0", (1, 1, 1))
            pipelines[vs] = (ps, rid, color, depth, state)
            created_shaders.update((vs, ps)); claimed_init.add(i)
        elif op.opcode == "init.set_root_signature" and len(op.operands) == 1 and op.operands[0].value in new_roots:
            rid, = _args(op, op.opcode, ("root_signature_ref",))
            require(rid in created_roots and roots[rid].family == INIT,
                    "only a created raster init root may run an initializer")
            start = i
            bindings = []
            for parameter in range(len(roots[rid].bindings)):
                i += 1
                require(i < len(init), "truncated raster initialization tables")
                index, heap, resource = _args(init[i], "init.set_descriptor_table", ("u32", "string", "resource_ref"))
                require(index == parameter and heap == "cbv_srv_uav" and resource in created_resources
                        and resource in new_resources, "missing, stale or foreign raster init table")
                bindings.append(resource)
            i += 1
            require(i < len(init), "truncated raster init dispatch")
            x, y, z, sid = _args(init[i], "init.dispatch", ("u32", "u32", "u32", "shader_ref"))
            require(sid in created_shaders and sid in new_shaders and shaders[sid].root_signature_id == rid
                    and shaders[sid].family == INIT and (y, z) == (1, 1) and 1 <= x <= 65535,
                    "raster init dispatch has wrong shader/root or groups")
            init_blocks.append((start, rid, tuple(bindings), sid, x))
            claimed_init.update(range(start, i + 1))
        i += 1
    require({1, 2, *new_resources} <= created_resources and new_roots <= created_roots and new_shaders <= created_shaders,
            "raster record has no unique creation")

    seq = tuple(package.frame)
    cue_starts = [i for i, op in enumerate(seq) if op.opcode == "frame.select_cue"]
    spans = []
    if cue_starts:
        require(cue_starts[0] == 0, "mixed frame commands precede the first cue")
        candidates = [(start + 1, stop - 8) for start, stop in
                      zip(cue_starts, (*cue_starts[1:], len(seq)))]
    else:
        require(seq, "empty raster frame")
        _exact(seq[-1], "frame.present", ("resource_ref", 2))
        candidates = [(0, len(seq) - 1)]
    banks = {}
    multipart_banks = {}
    binding_views = set()

    def resource(rid, slot=None, family=INIT):
        require(rid in new_resources and resources[rid].pass_family == family
                and (slot is None or resources[rid].binding_slot == slot), "foreign raster resource role")
        return resources[rid]

    for start, stop in candidates:
        if other_spans.get(start) == stop:
            continue
        require(stop >= start, "truncated mixed-cue suffix")
        body = seq[start:stop]
        touches = any(op.opcode in NEW_FRAME or any(
            a.value in (new_resources if a.type == "resource_ref" else new_roots if a.type == "root_signature_ref" else new_shaders)
            for a in op.operands if a.type in ("resource_ref", "root_signature_ref", "shader_ref")) for op in body)
        if not touches:
            require(bool(cue_starts), "standalone package has no raster consumer")
            continue
        require(len(body) >= 16, "truncated raster frame body")
        _exact(body[0], "frame.set_timeline", ("u32", 1), ("u64", 0))
        color, depth = _args(body[1], "frame.set_render_targets", ("resource_ref", "resource_ref"))
        c, d = resource(color, 0, SURFACE), resource(depth, 0, SURFACE)
        skinned = body[3].opcode == "frame.set_root_signature"
        mesh_at = 3 + (skin.PREFIX_COUNT if skinned else 0)
        require(len(body) >= mesh_at + 2, "truncated raster mesh prefix")
        vertex, index = _args(body[mesh_at], "frame.set_indexed_mesh", ("resource_ref", "resource_ref"))
        gr, = _args(body[mesh_at+1], "frame.set_graphics_root_signature", ("root_signature_ref",))
        require(gr in new_roots and roots[gr].family == SURFACE, "missing graphics surface root")
        hierarchical = hierarchy_tables.get(group_by_root.get(gr))
        require(skinned == bool(hierarchical and hierarchical.skinned), "skin prefix and table disagree")
        if skinned:
            skin.frame(body, hierarchical, roots, shaders, binding_views)
            window = skin_windows[hierarchical.table_id]
            if cue_starts:
                window.occurrence(*_args(seq[start-1], "frame.select_cue", ("u32",)*3))
            else:
                skin.standalone(package.parameters, window)
        ordered = group_by_root.get(gr) in source_tables or hierarchical is not None
        ow, oh = source.output_extent(package.parameters) if ordered else (c.width, c.height)
        require(hierarchical is None or hierarchical.header[13:15] == (ow, oh),
                "RPT7 header and shared output dimensions disagree")
        require((c.name, d.name) == ("color", "depth") and (c.width, c.height) == (d.width, d.height)
                and output.size_bytes == 16 * ow * oh, "attachment pair or output canvas mismatch")
        if cue_starts:
            require((ow, oh) in ((1920, 1080), (2560, 1440), (3840, 2160)),
                    "mixed raster film requires a supported FHD/QHD/UHD extent")
        x, y, width, height = _args(body[2], "frame.set_viewport_scissor", ("u32",) * 4)
        if ordered:
            require((x, y, width, height) == (0, 0, *source.SOURCE_EXTENT)
                    and (c.width,c.height) == source.SOURCE_EXTENT, "ordered source raster uses a distinct fixed scene extent")
        else:
            require(width and height and x <= c.width and y <= c.height and width <= c.width - x and height <= c.height - y,
                    "raster viewport outside current attachments")
        cage_bank = group_by_root.get(gr) in cage_tables
        if not (cage_bank or ordered):
            resource(vertex, 3); resource(index, 4)
        if roots[gr].convention == SURFACE + ".v2":
            table = table_by_root.get(gr)
            require(table is not None and part_tables[table][0].root == gr, "frame does not start with the first declared part")
            bank = multipart.frame_bank(body, table, part_tables[table], color, depth, c.width, c.height,
                                        vertex, index, resources, roots, shaders, pipelines, binding_views)
            require(multipart_banks.setdefault(table, bank) == bank, "re-entry must repeat the original multipart commands")
            spans.append((start, stop))
            continue
        table = None
        draws = ()
        generated = False
        if ordered:
            table = group_by_root.get(gr)
            draws = group_tables[table]
            require(draws[0].root == gr, "source frame does not start with the first declared draw")
            at, draw_shaders, images, independent = (hierarchy.frame_prefix(
                body, hierarchical, color, depth, resources, roots, pipelines, binding_views)
                if hierarchical is not None else source.frame_prefix(
                body, draws, color, depth, resources, roots, pipelines, binding_views))
            instance, arguments = draws[0].instance, draws[0].arguments
            count = len(images)
        elif roots[gr].convention == SURFACE + ".v3":
            table = group_by_root.get(gr)
            require(table is not None and group_tables[table][0].root == gr,
                    "grouped frame does not start with the first declared draw")
            draws = group_tables[table]
            generated = table in generated_tables
            at, draw_shaders, primary, auxiliary = grouped.frame_prefix(
                body, draws, color, depth, vertex, index, resources, roots, pipelines, binding_views,
                cage=cage_bank, generated=generated)
            images = tuple(row.material for row in draws)
            if generated:
                images = tuple(dict.fromkeys(images))
            instance, arguments = primary.instance, primary.arguments
            count = len(images)
        else:
            count = len(roots[gr].bindings) - 2
            require(count in (1, 2), "surface requires one or two material images")
            _root(roots[gr], SURFACE, [("time", "cbv", 0),
                  *((f"image{j}", "srv", j) for j in range(count)), ("instance", "srv", 2)])
            _exact(body[5], "frame.set_graphics_root_constants", ("u32", 0), ("resource_ref", 1), ("u32", 1))
            binding_views.add((gr, 0, 1))
            images = []
            for j in range(count + 1):
                parameter, heap, rid = _args(body[6 + j], "frame.set_graphics_descriptor_table", ("u32", "string", "resource_ref"))
                require(parameter == j + 1 and heap == "cbv_srv_uav", "graphics tables have stale/competing parameters")
                resource(rid, 7 + j if j < count else 5)
                binding_views.add((gr, parameter, rid))
                if j < count: images.append(rid)
                else: instance = rid
            at = 7 + count
            draw_shaders = set()
            arguments = None
            for j in range(count):
                vs, = _args(body[at], "frame.set_graphics_pipeline", ("shader_ref",))
                require(vs in pipelines and pipelines[vs][1:4] == (gr, color, depth)
                        and vs not in draw_shaders, "wrong-bank or repeated raster graphics pipeline")
                draw_shaders.update((vs, pipelines[vs][0]))
                args, draw_count = _args(body[at + 1], "frame.execute_indirect", ("resource_ref", "u32"))
                resource(args, 6)
                require(draw_count == 1 and (arguments is None or arguments == args), "draws do not share one owned argument buffer")
                arguments = args
                at += 2
        spatial_root = None
        spatial_resources = ()
        spatial_shaders = set()
        suffix_root, = _args(body[at], "frame.set_root_signature", ("root_signature_ref",))
        require(suffix_root in new_roots, "missing raster suffix root")
        if roots[suffix_root].family == SPATIAL:
            # Each admitted stage is exactly five existing instructions, and
            # output v2 is exactly seven. Bound count by remaining records
            # before consuming any stage-owned collection.
            remaining = len(body) - at - 7
            require(remaining >= 10 and remaining % 5 == 0,
                    "spatial suffix requires one seed and at least one complete tap")
            stage_count = remaining // 5
            require(stage_count == hierarchical.header[11] + 2 if hierarchical is not None else
                    stage_count == 5 if ordered else stage_count <= 4097,
                    "spatial stage count differs from the admitted contract")
            spatial_root = suffix_root
            _root(roots[spatial_root], SPATIAL, [("source", "srv", 0), ("destination", "uav", 0)])
            previous = color
            a = b = None
            for stage in range(stage_count):
                _exact(body[at], "frame.set_root_signature", ("root_signature_ref", spatial_root))
                _exact(body[at + 1], "frame.set_descriptor_table", ("u32", 0),
                       ("string", "cbv_srv_uav"), ("resource_ref", previous))
                parameter, heap, destination = _args(body[at + 2], "frame.set_descriptor_table",
                                                     ("u32", "string", "resource_ref"))
                require((parameter, heap) == (1, "cbv_srv_uav") and destination != previous,
                        "spatial destination aliases input or uses a foreign table")
                scratch = resource(destination, stage % 2, SPATIAL)
                require(not ordered or (scratch.width,scratch.height) ==
                        (hierarchical.header[17:19] if hierarchical is not None else source.POOL_EXTENT),
                        "ordered source requires an exact fixed pool extent")
                require(hierarchical is None or destination == hierarchical.header[23 + stage % 2],
                        "RPT7 post stage uses a foreign pool owner")
                if stage == 0:
                    a = destination
                elif stage == 1:
                    b = destination
                    require(a != b and (scratch.width, scratch.height) ==
                            (resources[a].width, resources[a].height), "spatial scratch extents or aliases differ")
                else:
                    require(destination == (a if stage % 2 == 0 else b), "spatial pass breaks scratch parity")
                _exact(body[at + 3], "frame.barrier", ("u32", 4), ("resource_ref", destination))
                dx, dy, dz, sid = _args(body[at + 4], "frame.dispatch", ("u32", "u32", "u32", "shader_ref"))
                require((dx, dy, dz) == ((scratch.width + 7) // 8, (scratch.height + 7) // 8, 1)
                        and sid in new_shaders and sid not in spatial_shaders,
                        "spatial dispatch extent or unique role mismatch")
                entry = "RasterSpatialSeedCS" if stage == 0 else "RasterSpatialTapCS"
                if ordered and stage == stage_count - 1:
                    entry = "RasterSpatialTintCS"
                _shader(shaders[sid], SPATIAL, spatial_root, entry, "cs_6_0", (8, 8, 1))
                spatial_shaders.add(sid)
                binding_views.update(((spatial_root, 0, previous), (spatial_root, 1, destination)))
                previous = destination
                at += 5
            spatial_resources = (a, b)
        require(not ordered or spatial_root is not None, "ordered source requires the complete fixed RGB branch")
        output_tables = 3 if spatial_root is not None else 2
        require(len(body) == at + output_tables + 4, "extra raster frame operation or hidden attachment rebind")
        out_root, = _args(body[at], "frame.set_root_signature", ("root_signature_ref",))
        require(out_root in new_roots, "missing raster output root")
        output_bindings = [("time", "cbv", 0), ("color", "srv", 0), ("output", "uav", 0)]
        if spatial_root is not None: output_bindings.insert(2, ("filtered", "srv", 1))
        _root(roots[out_root], OUTPUT, output_bindings, version=hierarchy.OUTPUT_VERSION if hierarchical is not None
              else source.OUTPUT_VERSION if ordered else 2 if spatial_root is not None else 1)
        _exact(body[at + 1], "frame.set_root_constants", ("u32", 0), ("resource_ref", 1), ("u32", 1))
        _exact(body[at + 2], "frame.set_descriptor_table", ("u32", 1), ("string", "cbv_srv_uav"), ("resource_ref", color))
        if spatial_root is not None:
            _exact(body[at + 3], "frame.set_descriptor_table", ("u32", 2), ("string", "cbv_srv_uav"), ("resource_ref", previous))
            binding_views.add((out_root, 2, previous))
        _exact(body[at + output_tables + 1], "frame.set_descriptor_table", ("u32", output_tables), ("string", "cbv_srv_uav"), ("resource_ref", 2))
        _exact(body[at + output_tables + 2], "frame.barrier", ("u32", 4), ("resource_ref", 2))
        dx, dy, dz, out_shader = _args(body[at + output_tables + 3], "frame.dispatch", ("u32", "u32", "u32", "shader_ref"))
        require((dx, dy, dz) == ((ow + 7) // 8, (oh + 7) // 8, 1) and out_shader in new_shaders,
                "wrong raster output canvas dispatch")
        _shader(shaders[out_shader], OUTPUT, out_root, "RasterOutputCS", "cs_6_0", (8, 8, 1))
        binding_views.update(((out_root, 0, 1), (out_root, 1, color), (out_root, output_tables, 2)))
        surface_resources = frozenset((vertex, index, arguments, color, depth, instance, *images, *spatial_resources))
        expected_resource_count = 6 + count + len(spatial_resources)
        if ordered:
            surface_resources |= independent | {table}
            expected_resource_count = len(independent)+5
        elif generated:
            room = next(row for row in draws if row.group == 2)
            surface_resources |= {table, auxiliary.arguments, room.arguments, room.instance, room.vertex, room.index}
            expected_resource_count += 6
        elif table is not None:
            surface_resources |= {table, auxiliary.arguments, auxiliary.instance}
            expected_resource_count += 3
            if cage_bank:
                surface_resources |= {auxiliary.vertex, auxiliary.index}
                expected_resource_count += 2
        require(len(surface_resources) == expected_resource_count, "bank aliases distinct storage roles")
        preliminary = (out_root, surface_resources, frozenset((*draw_shaders, out_shader, *spatial_shaders)),
                       vertex, index, arguments, color, depth, tuple(images), instance, ow, oh, body, spatial_root, table, draws)
        if gr in banks:
            require(banks[gr] == preliminary, "re-entry must reach exactly the original bank and commands")
        else:
            banks[gr] = preliminary
        spans.append((start, stop))
    require(banks or multipart_banks, "new raster records have no reachable raster body")

    used_resources, used_roots, used_shaders, used_blocks = set(), set(), set(), set()
    result_banks = []
    used_group_tables, used_cage_payloads = set(), set()
    for gr, info in sorted(banks.items()):
        out_root, owned, shader_set, vertex, index, args, color, depth, images, instance, width, height, body, spatial_root, table, draws = info
        bank_resources, bank_roots, bank_shaders = set(owned), {gr, out_root}, set(shader_set)
        if spatial_root is not None: bank_roots.add(spatial_root)
        if table is not None:
            require(table not in used_group_tables, "RPT3 table owns more than one bank")
            cage_uploads = ()
            if table in hierarchy_tables:
                directory = hierarchy_tables[table]
                for proto in directory.prototypes:
                    if proto[5] != 1:
                        cage.validate_pair(cage_payloads, proto[1], proto[2], proto[3], proto[4])
                if directory.skinned:
                    bank_roots.add(directory.header[44])
                used_cage_payloads.update(directory.upload_ids[1:])
            elif table in source_tables:
                cage_ids = []
                for owner in (0,1):
                    draw = next(row for row in draws if row.group == owner)
                    cage.validate_pair(cage_payloads, draw.vertex, draw.index, draw.vertex_count, draw.index_count)
                    cage_ids.extend((draw.vertex,draw.index))
                used_cage_payloads.update(cage_ids)
                cage_uploads = tuple(uploads.get(rid) for rid in cage_ids)
            elif table in cage_tables:
                primary = draws[0]
                cage.validate_pair(cage_payloads, vertex, index, primary.vertex_count, primary.index_count)
                cage_uploads = uploads.get(vertex), uploads.get(index)
                used_cage_payloads.update((vertex, index))
            group_owned, group_roots, group_shaders, group_blocks = (hierarchy.prove_initialization(
                hierarchy_tables[table], uploads, init_blocks, resources, roots, shaders, binding_views)
                if table in hierarchy_tables else grouped.prove_initialization(
                table, uploads.get(table), draws, init_blocks, resources, roots, shaders, binding_views,
                cage_uploads=cage_uploads, generated=table in generated_tables, ordered=table in source_tables,
                stencil_payloads=stencil_payloads, topology_payloads=topology_payloads, uploads=uploads))
            used_group_tables.add(table)
            bank_resources.update(group_owned)
            bank_roots.update({*group_roots, *(draw.root for draw in draws)})
            bank_shaders.update(group_shaders)
            require(not (used_resources & bank_resources or used_roots & bank_roots or used_shaders & bank_shaders
                         or used_blocks & group_blocks), "two raster banks overlap ownership")
            used_resources.update(bank_resources); used_roots.update(bank_roots); used_shaders.update(bank_shaders)
            used_blocks.update(group_blocks)
            result_banks.append(RasterBank(gr, out_root, frozenset(bank_resources), frozenset(bank_roots),
                frozenset(bank_shaders), vertex, index, args, color, depth, images, instance, width, height, body, draws))
            continue
        order = []
        def consume(block, names, ids, entry, count):
            start, rid, bound, sid, groups = block
            require(start not in used_blocks and bound == tuple(ids) and groups == (count + 63) // 64,
                    "initializer has wrong-bank input, duplicate execution or resource-size groups")
            _root(roots[rid], INIT, [(name, "uav", resources[res].binding_slot) for name, res in zip(names, ids)])
            _shader(shaders[sid], INIT, rid, entry, "cs_6_0", (64, 1, 1))
            require(sid not in bank_shaders, "one raster shader record runs in multiple roles")
            used_blocks.add(start); order.append(start)
            bank_roots.add(rid); bank_shaders.add(sid); bank_resources.update(ids)
            binding_views.update((rid, j, res) for j, res in enumerate(ids))
        finals = [b for b in init_blocks if b[2][-2:] == (vertex, index)]
        require(len(finals) == 1 and len(finals[0][2]) == 3, "mesh requires exactly one complete final initializer")
        final = finals[0]
        final_position = resource(final[2][0])
        n = final_position.binding_slot
        require(0 <= n <= 2, "final mesh input is not a position level")
        final_count = resources[vertex].size_bytes // 32
        faces = resources[index].size_bytes // 24
        require(final_count == faces + 2 and final_position.size_bytes == final_count * 12,
                "closed quad vertex/index/position size equation failed")
        positions = [None] * (n + 1)
        positions[n] = final_position.resource_id
        sub_blocks = []
        for level in range(n, 0, -1):
            matches = [b for b in init_blocks if len(b[2]) == 2 and b[2][1] == positions[level]
                       and shaders[b[3]].entry_point == "RasterSubdivideCS"]
            require(len(matches) == 1, "missing or repeated subdivision initializer")
            block = matches[0]; previous = resource(block[2][0], level - 1)
            require(resources[positions[level]].size_bytes // 12 == 4 * (previous.size_bytes // 12 - 2) + 2,
                    "subdivision position-size recurrence failed")
            positions[level - 1] = previous.resource_id
            sub_blocks.append((level, block))
        seed = [b for b in init_blocks if b[2] == (positions[0],) and shaders[b[3]].entry_point == "RasterSeedCS"]
        require(len(seed) == 1, "missing or repeated seed initializer")
        seed_count = resources[positions[0]].size_bytes // 12
        require(any(2 * (a*b + a*c + b*c) + 2 == seed_count for a in range(1, 17)
                    for b in range(1, 17) for c in range(1, 17)), "seed allocation is not an admitted tessellated closed box")
        consume(seed[0], ("position0",), (positions[0],), "RasterSeedCS", seed_count)
        for level, block in reversed(sub_blocks):
            consume(block, (f"position{level-1}", f"position{level}"),
                    (positions[level-1], positions[level]), "RasterSubdivideCS", resources[positions[level]].size_bytes // 12)
        consume(final, (f"position{n}", "vertices", "indices"), (positions[n], vertex, index),
                "RasterMeshCS", max(final_count, faces * 6))
        instance_blocks = [b for b in init_blocks if b[2] == (instance, args)]
        require(len(instance_blocks) == 1, "instance and args require one initializer")
        consume(instance_blocks[0], ("instance", "args"), (instance, args), "RasterInstanceCS", 20)
        for image_index, image in enumerate(images):
            image_blocks = [b for b in init_blocks if b[2] == (image,)]
            require(2 <= len(image_blocks) <= 9 and len({b[1] for b in image_blocks}) == 1,
                    "image requires one base generator and its exact mip chain root")
            candidates = []
            for exponent_w in range(1, 9):
                for exponent_h in range(1, 9):
                    w, h = 1 << exponent_w, 1 << exponent_h
                    counts = []
                    while True:
                        counts.append(w*h)
                        if w == h == 1: break
                        w, h = max(1, w // 2), max(1, h // 2)
                    if (4 * sum(counts) == resources[image].size_bytes and len(counts) == len(image_blocks)
                            and tuple((c + 63)//64 for c in counts) == tuple(b[4] for b in image_blocks)):
                        candidates.append(counts)
            require(candidates, "packed image size and mip dispatch chain disagree")
            for level, (block, count) in enumerate(zip(image_blocks, candidates[0])):
                consume(block, (f"image{image_index}",), (image,),
                        "RasterImageCS" if level == 0 else "RasterMipCS", count)
        require(all(_v1_descriptor_shape(resources[rid]) or _spatial_descriptor_shape(resources[rid])
                    for rid in bank_resources), "mixed raster versions in one bank")
        require(order == sorted(order), "bank generators do not follow the prescribed dependency order")
        require(not (used_resources & bank_resources or used_roots & bank_roots or used_shaders & bank_shaders),
                "two raster banks overlap ownership")
        used_resources.update(bank_resources); used_roots.update(bank_roots); used_shaders.update(bank_shaders)
        result_banks.append(RasterBank(gr, out_root, frozenset(bank_resources), frozenset(bank_roots),
            frozenset(bank_shaders), vertex, index, args, color, depth, images, instance, width, height, body))
    require(set(multipart_banks) == set(part_tables) and used_group_tables == set(group_tables)
            and used_cage_payloads == set(cage_payloads) and set(uploads) == upload_ids,
            "orphan raster part table, cage payload or missing upload")
    for table, bank in multipart_banks.items():
        owned, bank_roots, bank_shaders, bank_blocks = multipart.prove_initialization(
            bank, uploads[table], init_blocks, resources, roots, shaders, binding_views)
        require(not (used_resources & owned or used_roots & bank_roots or used_shaders & bank_shaders
                     or used_blocks & bank_blocks), "two raster banks overlap ownership")
        used_resources.update(owned)
        used_roots.update(bank_roots)
        used_shaders.update(bank_shaders)
        used_blocks.update(bank_blocks)
        first = bank.parts[0]
        images = tuple(dict.fromkeys((*(p.material for p in bank.parts), *bank.masks)))
        result_banks.append(RasterBank(first.root, bank.output_root, frozenset(owned), frozenset(bank_roots),
            frozenset(bank_shaders), bank.vertex, bank.index, first.arguments, bank.color, bank.depth,
            images, first.instance, bank.width, bank.height, bank.body, bank.parts))
    require(used_resources == new_resources and used_roots == new_roots and used_shaders == new_shaders
            and used_blocks == {b[0] for b in init_blocks}, "orphan raster resource, root, shader or initializer")
    # The exact parser above consumes all new initialization. No legacy command
    # may smuggle an owned resource or root into another epoch.
    for index, op in enumerate(init):
        if index in claimed_init or index in other_init: continue
        require(op.opcode != NEW_PIPELINE and not any(
            a.value in (new_resources if a.type == "resource_ref" else new_roots if a.type == "root_signature_ref" else new_shaders)
            for a in op.operands if a.type in ("resource_ref", "root_signature_ref", "shader_ref")),
            "unclaimed initializer references owned raster records")
    owned_frame_indices = {i for start, stop in (*spans, *other_spans.items()) for i in range(start, stop)}
    for index, op in enumerate(seq):
        if index in owned_frame_indices: continue
        require(op.opcode not in NEW_FRAME and not any(
            a.value in (new_resources if a.type == "resource_ref" else new_roots if a.type == "root_signature_ref" else new_shaders)
            for a in op.operands if a.type in ("resource_ref", "root_signature_ref", "shader_ref")),
            "foreign frame block references owned raster records")
    if not cue_starts:
        require(set(resources) == {1, 2, *new_resources} and set(roots) == new_roots and set(shaders) == new_shaders,
                "standalone raster contains an unrelated producer")
        for index, op in enumerate(init):
            if index not in claimed_init:
                rid, = _args(op, "init.create_resource", ("resource_ref",))
                require(rid in (1, 2), "standalone raster has an undeclared initialization operation")
    return RasterOwnership(tuple(result_banks), frozenset(used_resources), frozenset(used_roots),
        frozenset(used_shaders), frozenset(claimed_init), tuple(spans), tuple(sorted(binding_views)), frozenset(part_tables.keys() | group_tables.keys()))


def combine_ownership(left, right):
    if left is None or right is None:
        return left or right
    return RasterOwnership(left.banks + right.banks, left.resource_ids | right.resource_ids,
                           left.root_ids | right.root_ids, left.shader_ids | right.shader_ids,
                           left.init_indices | right.init_indices, tuple(sorted(left.body_spans + right.body_spans)),
                           tuple(sorted(left.bindings + right.bindings)), left.part_table_ids | right.part_table_ids)
