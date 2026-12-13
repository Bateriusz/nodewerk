"""Portable #211 source-selected RDL4 controls; not a package admission route.

The exact R1 fixtures use today's stock literal renderer4. The raw projection
is in-memory only, deliberately rejected by the current reader. This module
does not extend renderer9, wire admission, delivery or hosted routing.
"""
from __future__ import annotations

from dataclasses import replace
from hashlib import sha256
from pathlib import Path
import struct
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

import nw03_compiler as compiler
import nw06_retained as retained
import nw06_retained_geometry_wire as wire
import nw06_retained_layout as abi
import nwp_package as nwp
import nwp_retained_geometry_recipe as geometry
import nwp_retained_v4 as v4
from raster_shader_verify import role_contract


FIXTURES = ROOT / "fixtures/nw06/retained-sampled-recipe"
DIGESTS = {
    "neutral": "fe2cb29ec84f1d5600534daf98d62fa43d5993a83989cec1653c409dd9b3d259",
    "neutral-black": "1bb5f89d256e4a4132f00dc618422ee420a20e84ed943be697aa186022346009",
}
EXTENT = (48, 48)
MAPS = (None, (4, 4, 1, 15704))
RECIPE_ROLES = {
    (wire.PRODUCER, 0): ("RetainedProducerCS", 2),
    (wire.PRODUCER, 1): ("RetainedProducerCS", 2),
    (wire.RECEIVER, 0): ("RetainedReceiverCS", 3),
}


def need(condition, reason):
    if not condition:
        raise ValueError("#211 neutral retained sampling: " + reason)


def source(arm):
    need(arm in DIGESTS, "unknown neutral source role")
    path = FIXTURES / (arm + ".nwgraph")
    need(sha256(path.read_bytes()).hexdigest() == DIGESTS[arm], "wrong frozen R1 neutral fixture")
    document = compiler.load_graph(path)
    scene = retained.read(document)
    need(document.nodes["render"].version == "4.0.0" and not scene.geometry_recipes
         and (scene.width, scene.height) == EXTENT, "expected the stock 48×48 literal source")
    return document, scene


def raw_projection(arm):
    document, scene = source(arm)
    return retained._lower_assembled(document, replace(scene, geometry_recipes=True), extent=EXTENT)


def unique(records, key, reason):
    keyed = {key(row): row for row in records}
    need(len(keyed) == len(records), reason)
    return keyed


def owned_recipes(leaf, table):
    params = [p for p in leaf.parameters if p.type == wire.TYPE]
    recipes = unique([(geometry.decode(p), p) for p in params],
                     lambda row: (row[0].role, row[0].ordinal), "duplicate raw role")
    ids = {binding.resource for binding, _ in recipes.values()}
    need(recipes.keys() == RECIPE_ROLES.keys() and len(ids) == len(recipes)
         and all(binding.owner == table.parameter_id for binding, _ in recipes.values()),
         "incomplete, aliased or foreign RGR1 owner set")
    return recipes


def raw_operations(ops, resource):
    return [(index, op) for index, op in enumerate(ops)
            if any(arg.type in ("resource_ref", "parameter_ref") and arg.value == resource
                   for arg in op.operands)]


def check_raw_ownership(leaf, arm):
    """Check a standalone in-memory probe against independent source bytes.

    This is not a general RDL4 parser and must not be used to admit, relocate
    or execute an NWP. Shared readers remain the owners of those decisions.
    """
    trusted = raw_projection(arm)
    table, = [p for p in trusted.parameters if p.type == abi.V4_TABLE_TYPE]
    tables = [p for p in leaf.parameters if p.type == abi.V4_TABLE_TYPE]
    need(tables == [table] and v4.read_header(tables[0].value) == MAPS
         and struct.unpack_from("<16I", tables[0].value)[3] == table.parameter_id,
         "wrong RDL4 table owner, header or single sampled map")
    expected = owned_recipes(trusted, table)
    recipes = owned_recipes(leaf, table)
    raw_resources = unique([r for r in leaf.resources if r.name == wire.RESOURCE_NAME or r.binding_slot == wire.SLOT],
                           lambda r: r.resource_id, "duplicate raw resource")
    need(set(raw_resources) == {pair[0].resource for pair in recipes.values()},
         "missing, extra or shared raw descriptor")
    roots = unique(leaf.roots, lambda r: r.root_signature_id, "duplicate root")
    shaders = unique(leaf.shaders, lambda s: s.shader_id, "duplicate shader")
    expected_roots = {r.root_signature_id: r for r in trusted.roots}
    expected_shaders = {s.shader_id: s for s in trusted.shaders}
    result = []
    for key, (entry, dense_index) in RECIPE_ROLES.items():
        raw, parameter = recipes[key]
        expected_raw, expected_parameter = expected[key]
        need(raw.resource == expected_raw.resource and parameter == expected_parameter,
             "raw recipe differs from the exact selected source/owner bytes")
        rid = raw.resource
        desc = raw_resources[rid]
        need((desc.name, desc.kind, desc.format, desc.usage, desc.pass_family,
              desc.binding_slot, desc.binding_space, desc.width, desc.height,
              desc.depth, desc.array_size, desc.mip_levels, desc.size_bytes, desc.flags)
             == (wire.RESOURCE_NAME, "buffer", abi.UINT, "srv", abi.V4_INIT, wire.SLOT, 0, 0, 0, 0,
                 1, 1, raw.size, 0) and 136 <= raw.size <= wire.MAX_BYTES and raw.size % 4 == 0,
             "wrong raw descriptor shape or owning family")
        ops = raw_operations(leaf.initialization, rid)
        need([op.opcode for _, op in ops] == ["init.create_resource", "init.upload_resource",
                                              "init.set_descriptor_table"]
             and all(arg.type != "parameter_ref" for _, op in ops for arg in op.operands)
             and not raw_operations(leaf.frame_body, rid), "wrong raw create/upload/use order or FRAME alias")
        at, bind = ops[-1]
        need(bind.operands == (nwp.InstructionOperand("u32", dense_index),
                               nwp.InstructionOperand("string", "cbv_srv_uav"),
                               nwp.InstructionOperand("resource_ref", rid)),
             "wrong dense raw SRV parameter")
        need(dense_index < at < len(leaf.initialization)-1, "raw dispatch is missing")
        root_op, dispatch = leaf.initialization[at-dense_index-1], leaf.initialization[at+1]
        need((root_op.opcode, dispatch.opcode) == ("init.set_root_signature", "init.dispatch")
             and len(root_op.operands) == 1 and root_op.operands[0].type == "root_signature_ref"
             and len(dispatch.operands) == 4 and dispatch.operands[-1].type == "shader_ref",
             "raw descriptor is not the final binding of its dispatch")
        root_id, shader_id = root_op.operands[0].value, dispatch.operands[-1].value
        expected_ops = raw_operations(trusted.initialization, rid)
        expected_at, _ = expected_ops[-1]
        need(root_op == trusted.initialization[expected_at-dense_index-1]
             and dispatch == trusted.initialization[expected_at+1],
             "raw dispatch does not bind the source-selected root or consumer")
        root, shader = roots.get(root_id), shaders.get(shader_id)
        need(root is not None and shader is not None and root == expected_roots[root_id]
             and shader == expected_shaders[shader_id]
             and root.family == shader.generated.family == abi.V4_INIT
             and shader.generated.entry_point == entry and shader.root_signature_id == root_id
             and root.bindings[-1] == nwp.RootBinding(wire.RESOURCE_NAME, "srv", 0, 0, dense_index),
             "wrong raw shader/root family, entry or t0 binding")
        result.append((key, rid, shader_id, raw.size, sha256(parameter.value).hexdigest()))
    # Exact independently lowered INIT comparison includes all the dense
    # descriptors around each recipe, including same-shaped output UAVs, and
    # every dispatch occurrence. A correct recipe reference alone does not
    # authenticate either its destination or unique consumption.
    need(tuple(leaf.initialization) == trusted.initialization,
         "complete INIT schedule differs from the selected source")
    return tuple(result)


def compare_stock_programs(raw, arm, replay, *, slot=None):
    """Route exact source-selected literal RDL4 programs to the existing comparator.

    `slot` is only for a local single-role donor control. It does not qualify
    any artifact or authorize partial coverage at a CI/publication boundary.
    """
    document, _ = source(arm)
    wanted = retained.lower_program(document)
    model = nwp.decode_package(raw, allow_dev=True)
    need(nwp.encode_package(model) == raw, "noncanonical stock control package")
    frame = (*wanted.frame_body, nwp.Instruction("frame.present",
              (nwp.InstructionOperand("resource_ref", wanted.output_id),)))
    need((tuple(model.resources), tuple(model.parameters), tuple(model.root_signatures),
          tuple(model.initialization), tuple(model.frame))
         == (wanted.resources, wanted.parameters, wanted.roots, wanted.initialization, frame),
         "stock control table, root or complete schedule differs from the fixture")
    generated = unique(wanted.shaders, lambda row: row.shader_id, "duplicate source slot")
    supplied = unique(model.shaders, lambda row: row.shader_id, "duplicate package slot")
    need(generated.keys() == supplied.keys() and (slot is None or slot in generated),
         "missing, extra or foreign stock control slot")
    for ident, expected in generated.items():
        row, code = supplied[ident], expected.generated
        need((row.entry_point, row.target, row.family, row.root_signature_id,
              row.thread_group_x, row.thread_group_y, row.thread_group_z)
             == (code.entry_point, code.target, code.family, expected.root_signature_id, *code.thread_group),
             "stock control shader descriptor differs from the selected source")
    results = {}
    for ident, expected in generated.items():
        if slot is not None and ident != slot:
            continue
        code = expected.generated
        role_contract(code.entry_point, code.target, code.thread_group, code.family)
        results[ident] = replay.verify(hlsl=code.hlsl, slot=ident, actual_dxil=supplied[ident].blob,
                                       entry_point=code.entry_point, target=code.target,
                                       thread_group=code.thread_group, family=code.family)
    return results
