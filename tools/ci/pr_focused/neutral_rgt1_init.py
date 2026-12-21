"""Portable source admission for the disposable renderer16 INIT witness."""

from dataclasses import dataclass, replace
from hashlib import sha256
from pathlib import Path
import struct

import nw03_compiler as compiler
import nw06_retained
import nw06_retained_v12_program
import nwp_package as wire
import nwp_retained
import nwp_retained_v12


ROOT = Path(__file__).resolve().parents[3]
SOURCE = ROOT / "tests/pr_focused/neutral_rgt1_init.nwgraph"
MAX_PACKAGE = 2 * 1024**2
MAX_RESOURCES = 32 * 1024**2
GEOMETRY_OUTPUTS = (12, 13)
GEOMETRY_WRITERS = frozenset((601, 604, 1108, 1109, 1112, 1116, 1117, 1120))
VERTEX_BYTES, INDEX_BYTES = 60 * 32, 60 * 4
ENTRY = "RetainedV12ProceduralGeometryTableCS"
ATLAS_BIT = r'\"flags\":9'
ALLOWED_INIT = frozenset((
    "init.create_resource", "init.create_root_signature", "init.create_pipeline",
    "init.create_graphics_pipeline_state", "init.upload_resource",
    "init.set_root_signature", "init.set_descriptor_table", "init.dispatch",
))
# Each tuple gives side index and the four ordered half-unit corners of that
# chart. These authored oracle rows are not read from NWP or geometry tables.
BOX = (
    (5, ((1,-1,1), (1,1,1), (-1,1,1), (-1,-1,1))),
    (4, ((1,1,-1), (1,-1,-1), (-1,-1,-1), (-1,1,-1))),
    (1, ((1,-1,1), (1,-1,-1), (1,1,-1), (1,1,1))),
    (3, ((1,1,1), (1,1,-1), (-1,1,-1), (-1,1,1))),
    (0, ((-1,1,1), (-1,1,-1), (-1,-1,-1), (-1,-1,1))),
    (2, ((-1,-1,1), (-1,-1,-1), (1,-1,-1), (1,-1,1))),
)


def need(ok, message):
    if not ok:
        raise ValueError("neutral RGT1 INIT: " + message)


def digest(raw):
    return sha256(raw).hexdigest()


def source_leaf(flags, *, typed=True, wrong_peer=False):
    need(flags in (9, 11), "unknown authored neutral arm")
    text = SOURCE.read_text(encoding="utf-8")
    need(text.count(ATLAS_BIT) == 1, "wrong neutral source")
    if flags == 11:
        text = text.replace(ATLAS_BIT, r'\"flags\":11')
    if wrong_peer:
        # Keep the ABI, entry point and group. Only the unrelated sphere's
        # placement constant varies, yielding two real distinct peer programs.
        original = "[1,1,1,0,0,0.25,0,0,0]"
        need(text.count(original) == 1, "wrong sphere placement fixture")
        text = text.replace(original, original.replace("0.25", "0.125" if flags == 9 else "0.5"))
    document, errors = compiler.parse_graph_text(text)
    need(document is not None and not errors, "neutral source does not parse")
    scene = nw06_retained.read(document)
    need(scene.aperture.present == (64, 64), "unexpected neutral extent")
    lower = (nw06_retained_v12_program._lower_typed_for_neutral if typed
             else nw06_retained_v12_program.lower)
    return lower(document, scene)


def roster(rows, key):
    indexed = {getattr(row, key): row for row in rows}
    need(len(indexed) == len(rows), "repeated " + key)
    return indexed


def frame_of(leaf):
    return (*leaf.frame_body, wire.Instruction(
        "frame.present", (wire.InstructionOperand("resource_ref", leaf.output_id),)))


def model_of(leaf, compile_shader, *, release):
    """Package real selected shaders, or structural test containers in tests only."""
    shaders = []
    for role in leaf.shaders:
        program = role.generated
        shaders.append(wire.ShaderRecord(
            role.shader_id, program.entry_point, program.target,
            compile_shader(role), role.root_signature_id, program.family,
            *program.thread_group))
    frame = frame_of(leaf)
    init, roots = leaf.initialization, leaf.roots
    identity = ("1.8.2407.7", "dxc:1.8.2407.7") if release else ("test", "test")
    fingerprint = wire.canonical_json_bytes({
        "roles": [(r.shader_id, r.generated.hlsl_sha256) for r in leaf.shaders],
        "retained": nw06_retained_v12_program.fingerprint_entries(leaf.parameters),
    })
    capability = wire.CapabilityRecord(
        **wire.derive_capability_requirements(leaf.resources, init, frame, shaders, roots),
        required_init_instructions=tuple(sorted({r.opcode for r in init})),
        required_frame_instructions=tuple(sorted({r.opcode for r in frame})),
        emitted_shader_targets=tuple(sorted({r.target for r in shaders})),
        toolchain_dxc_version=identity[0], toolchain_identity=identity[1],
        compiler_fingerprint="sha256:v1:" + digest(fingerprint),
    )
    return wire.NwpPackage(
        capability=replace(capability, profile_fingerprint=capability.computed_profile_fingerprint()),
        resources=leaf.resources, parameters=leaf.parameters, initialization=init,
        frame=frame, shaders=tuple(shaders), root_signatures=roots, flags=int(release),
    )


def actual_writers(model):
    """Inspect actual root and UAV bindings, conservatively including scratch roles."""
    roots = roster(model.root_signatures, "root_signature_id")
    resources = roster(model.resources, "resource_id")
    shaders = roster(model.shaders, "shader_id")
    root, tables, seen = None, {}, {}
    for op in model.initialization:
        need(op.opcode in ALLOWED_INIT, "unreviewed INIT operation " + op.opcode)
        operands = tuple(o.value for o in op.operands)
        if op.opcode == "init.set_root_signature":
            root = roots[operands[0]]
            tables = {}
        elif op.opcode == "init.upload_resource":
            need(operands[0] not in GEOMETRY_OUTPUTS, "upload writes a capture buffer")
        elif op.opcode == "init.set_descriptor_table":
            need(root is not None, "descriptor before root")
            parameter, _, resource_id = operands
            need(parameter not in tables and resource_id in resources, "invalid descriptor ownership")
            binding, = (b for b in root.bindings if b.root_parameter == parameter)
            tables[parameter] = binding, resource_id
        elif op.opcode == "init.dispatch":
            x, y, z, slot = operands
            shader = shaders[slot]
            need(root is not None and shader.root_signature_id == root.root_signature_id
                 and set(tables) == {b.root_parameter for b in root.bindings},
                 "dispatch does not own the complete root")
            targets = {rid for binding, rid in tables.values() if binding.usage == "uav"}
            if targets.intersection(GEOMETRY_OUTPUTS):
                need(slot not in seen and set(GEOMETRY_OUTPUTS) <= targets, "wrong writer occurrence")
                seen[slot] = (root.root_signature_id, (x, y, z),
                              tuple((i, b.name, b.usage, b.slot, b.space, rid)
                                    for i, (b, rid) in sorted(tables.items())))
    need(set(seen) == GEOMETRY_WRITERS, "wrong writer roster")
    root_id, groups, binds = seen[601]
    need(root_id == 53 and groups == (1, 1, 1) and shader_identity(shaders[601])
         == (ENTRY, "cs_6_0", "compute.nw06.retained_init.v12", 64, 1, 1, 53)
         and binds == (
             (0, "vertices", "uav", 0, 0, 12), (1, "indices", "uav", 1, 0, 13),
             (2, "attributes", "uav", 2, 0, 14), (3, "draw_table", "srv", 8, 0, 10),
             (4, "procedural_geometry_recipe", "srv", 0, 0, 150),
             (5, "procedural_geometry_tables", "srv", 1, 0, 180)),
         "nominated producer or t1 binding differs")
    need(resources[180].binding_slot == 23, "wrong typed table descriptor")
    return seen


def shader_identity(shader):
    return (shader.entry_point, shader.target, shader.family, shader.thread_group_x,
            shader.thread_group_y, shader.thread_group_z, shader.root_signature_id)


@dataclass(frozen=True)
class Admission:
    flags: int
    package_sha256: str
    package_bytes: bytes
    writer_sha256: tuple


def admit(flags, raw, expected_shader, *, release=True):
    """Fail closed before any preview dispatch, carrying the immutable input bytes."""
    need(type(raw) is bytes and 0 < len(raw) <= MAX_PACKAGE, "package buffer bound")
    model = wire.decode_package(raw, allow_dev=not release, max_total_bytes=MAX_PACKAGE,
                                max_section_bytes=MAX_PACKAGE)
    need(model.flags == int(release) and model.audio_song is None, "wrong package kind")
    need(sum(r.size_bytes for r in model.resources) <= MAX_RESOURCES, "nominal resource budget")
    leaf = source_leaf(flags)
    need(roster(model.resources, "resource_id") == roster(leaf.resources, "resource_id")
         and roster(model.parameters, "parameter_id") == roster(leaf.parameters, "parameter_id")
         and roster(model.root_signatures, "root_signature_id") == roster(leaf.roots, "root_signature_id")
         and tuple(model.initialization) == tuple(leaf.initialization)
         and tuple(model.frame) == frame_of(leaf), "package differs from closed source")
    banks = nwp_retained.parse_ownership(model).banks
    need(len(banks) == 1 and banks[0].version == 12 and banks[0].table == 10,
         "wrong renderer16 bank")
    draw = next(p for p in model.parameters if p.parameter_id == banks[0].table)
    geom = nwp_retained_v12.read_header(draw.value).geometries
    need(geom[0][:7] == (0, 150, 6, 0, 60, 0, 60) and geom[0][11] == 180
         and all(row[3] >= 60 and row[5] >= 60 for row in geom[1:]),
         "unexpected span or competing owner overlaps capture")
    actual = roster(model.shaders, "shader_id")
    source = roster(leaf.shaders, "shader_id")
    need(actual.keys() == source.keys(), "wrong complete shader roster")
    for slot, shader in actual.items():
        expected = source[slot]
        p = expected.generated
        need(shader_identity(shader) == (p.entry_point, p.target, p.family, *p.thread_group,
                                         expected.root_signature_id), "wrong shader metadata")
    writers = actual_writers(model)
    receipts = []
    for slot in sorted(writers):
        shader = actual[slot]
        need(shader.blob == expected_shader(source[slot]), f"actual writer {slot} differs")
        receipts.append((slot, digest(shader.blob)))
    return Admission(flags, digest(raw), raw, tuple(receipts))


def admit_pair(raw_a, raw_b, expected_shader, *, release=True):
    a = admit(9, raw_a, expected_shader, release=release)
    b = admit(11, raw_b, expected_shader, release=release)
    need(a.package_sha256 != b.package_sha256 and a.writer_sha256 == b.writer_sha256,
         "A/B did not preserve actual writer bytes")
    return a, b


def box_rows(flags):
    need(flags in (9, 11), "unknown oracle arm")
    for side, points in BOX:
        axis, sign = side // 2, 1 if side % 2 else -1
        normal = tuple(sign if i == axis else 0 for i in range(3))
        add_u = {4: 1, 1: 2, 5: 3}.get(side, 0) if flags & 2 else 0
        for corner in (0, 1, 2, 0, 2, 3):
            x, y, z = (value / 2 for value in points[corner])
            u, v = ((0.5 + sign*z, 0.5-y), (0.5+x, 0.5-sign*z), (0.5-sign*x, 0.5-y))[axis]
            yield (x, y, z, *normal, u + add_u, v)


def compare_captures(a_vertices, a_indices, b_vertices, b_indices):
    need(all(type(v) is bytes and len(v) == n for v, n in
             ((a_vertices, VERTEX_BYTES), (b_vertices, VERTEX_BYTES),
              (a_indices, INDEX_BYTES), (b_indices, INDEX_BYTES))), "capture byte extent differs")
    need(a_indices == b_indices == struct.pack("<60I", *range(60)), "wrong identity indices")
    start = 24 * 32
    need(a_vertices[:start] == b_vertices[:start], "unrelated cylinder bytes differ")
    for flags, actual in ((9, a_vertices), (11, b_vertices)):
        # Float equality is exact for this dyadic fixture, accepts signed zero,
        # and rejects nonfinite values without a tolerance.
        need(tuple(struct.iter_unpack("<8f", actual[start:])) == tuple(box_rows(flags)),
             f"wrong independent box oracle for flags {flags}")
    need(a_vertices[start:] != b_vertices[start:], "typed data discriminator did not change")
