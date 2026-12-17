"""Versioned NW-06 same-frame resolve ownership and integer RGBA8 semantics.

This is the portable owner used by future package admission, not a package
entry point. The enclosing raster/film owner must independently prove the
producer, the two material draw rows and each cue body before projecting
their boundaries here. BankScope is a projection of that proof, not an
authority for it. Future admission must derive producer writes, immutable
indirect arguments, UV0 material reads and disjoint cue boundaries from
actual packaged records before invoking this owner.

The selector is metadata only. The future native and portable readers must
exclude it from scalar/timeline parameter selection, all bounded constant
packing (including the unprefixed fallback), and resource uploads. Any use
as frame.set_timeline's parameter ID is rejected here. The ordinary package
reader must still check actual DXIL payloads and capability flags.
"""
from __future__ import annotations

from dataclasses import astuple, dataclass
import struct
from fractions import Fraction
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from nwp_package import NwpPackage, ParameterRecord

FAMILY = "graphics.nw06.frame_color_resolve"
CONVENTION = FAMILY + ".v1"
SELECTOR = "frame_color_resolve_v1"
MAGIC = int.from_bytes(b"FCR1", "little")
HEADER = struct.Struct("<4I")
ROW = struct.Struct("<14I")
SELECTOR_BYTES = HEADER.size + 2 * ROW.size
STATE = 0x20
RGBA8 = "DXGI_FORMAT_R8G8B8A8_UNORM"
D32 = "DXGI_FORMAT_D32_FLOAT"
UINT = "DXGI_FORMAT_R32_UINT"
FLOAT4 = "DXGI_FORMAT_R32G32B32A32_FLOAT"
HEAP = "cbv_srv_uav"


class ResolveError(ValueError):
    """Malformed source-free resolve record or a broken ownership join."""


def _check(ok, reason):
    if not ok:
        raise ResolveError(reason)


def _uint(value, minimum=0):
    return type(value) is int and minimum <= value <= 0xffffffff


def _pow2_extent(w, h):
    # Existing source-aperture domain; no new application-specific cap.
    return (all(type(v) is int and 2 <= v <= 1024 and v & (v - 1) == 0
                for v in (w, h)) and w * h <= 524288)


@dataclass(frozen=True)
class ResolveRow:
    ordinal: int
    producer: int
    src_w: int
    src_h: int
    color: int
    depth: int
    dst_w: int
    dst_h: int
    vs: int
    ps: int
    root: int
    args: int
    vertices: int
    indices: int


def _rows(rows):
    _check(len(rows) == 2 and all(isinstance(row, ResolveRow) for row in rows),
           "selector must contain exactly two resolve rows")
    a, b = rows
    for ordinal, row in enumerate(rows):
        _check(all(_uint(x) for x in astuple(row)) and row.ordinal == ordinal,
               "resolve row has non-u32 words or wrong ordinal")
        _check(_pow2_extent(row.src_w, row.src_h)
               and _pow2_extent(row.dst_w, row.dst_h)
               and row.dst_w <= row.src_w and row.dst_h <= row.src_h,
               "invalid resolve dimensions")
        _check(all(_uint(x, 1) for x in (row.producer, row.color, row.depth,
                                       row.vs, row.ps, row.root, row.args,
                                       row.vertices, row.indices)), "zero resolve identity")
    _check((a.producer, a.src_w, a.src_h, a.root, a.vertices, a.indices) ==
           (b.producer, b.src_w, b.src_h, b.root, b.vertices, b.indices),
           "resolves must share exactly one producer, root and immutable mesh")
    _check(len({a.vs, a.ps, b.vs, b.ps}) == 4, "duplicate resolve shader identity")
    _check(len({a.producer, a.color, a.depth, b.color, b.depth, a.vertices,
                a.indices, a.args, b.args}) == 9, "aliased resolve resource identity")
    return a, b


def encode_selector(rows: tuple[ResolveRow, ResolveRow]) -> bytes:
    a, b = _rows(rows)
    return (HEADER.pack(MAGIC, 1, 2, ROW.size) + ROW.pack(*astuple(a))
            + ROW.pack(*astuple(b)))


def decode_selector(data: bytes) -> tuple[ResolveRow, ResolveRow]:
    _check(isinstance(data, bytes) and len(data) == SELECTOR_BYTES,
           "resolve selector is not exactly 128 bytes")
    _check(HEADER.unpack_from(data) == (MAGIC, 1, 2, ROW.size),
           "unknown resolve selector magic, version, row count or stride")
    return _rows(tuple(ResolveRow(*ROW.unpack_from(data, HEADER.size + i * ROW.size))
                       for i in range(2)))


def selector_parameter(identity: int, rows: tuple[ResolveRow, ResolveRow]) -> ParameterRecord:
    """Build the metadata-only parameter; its ID is allocated by the owner."""
    from nwp_package import ParameterRecord

    _check(_uint(identity, 1), "invalid resolve selector parameter identity")
    return ParameterRecord(identity, SELECTOR, SELECTOR, "initialization",
                           SELECTOR_BYTES // 4, encode_selector(rows))


def _decode_parameter(record):
    _check(record == selector_parameter(record.parameter_id, decode_selector(record.value)),
           "resolve parameter flags or encoding are not canonical")
    return decode_selector(record.value)


@dataclass(frozen=True)
class FrameRoute:
    """Absolute indices established by the enclosing cue ownership proof.

    resolve_start addresses the producer RTV -> PIXEL_SHADER_RESOURCE barrier.
    material0/material1 address actual view-SRV bind instructions on the two
    ordered material draw rows, not draw/present or arbitrary use indices.
    """
    resolve_start: int
    material0: int
    material1: int
    parameter0: int
    parameter1: int


@dataclass(frozen=True)
class BankScope:
    """Exact external joins supplied by a *proved* enclosing raster/film bank.

    argument_bind0/1 identify the ordinary immutable INIT generator's two
    argument table binds; the owner must establish their root and dispatch.
    """
    selector_id: int
    producer_color: int
    producer_depth: int
    consumer_color: int
    consumer_depth: int
    routes: tuple[FrameRoute, ...]
    argument_bind0: int
    argument_bind1: int


@dataclass(frozen=True)
class Ownership:
    resources: frozenset[int]
    roots: frozenset[int]
    shaders: frozenset[int]
    init_indices: frozenset[int]
    frame_indices: frozenset[int]


def _unique(records, field):
    result = {}
    for record in records:
        key = getattr(record, field)
        _check(_uint(key, 1) and key not in result, "invalid or duplicate " + field)
        result[key] = record
    return result


def _get(records, key, role):
    record = records.get(key)
    _check(record is not None, "missing " + role)
    return record


def _texture(record, extents, usage, fmt, family=None, slot=None):
    w, h = extents
    _check((record.kind, record.format, record.usage, record.width, record.height,
            record.depth, record.array_size, record.mip_levels, record.size_bytes, record.flags) ==
           ("texture2d", fmt, usage, w, h, 0, 1, 1, w * h * 4, 0),
           "bad resolve texture format, extent or attachment usage")
    if family is not None:
        _check((record.pass_family, record.binding_slot, record.binding_space)
               == (family, slot, 0), "wrong resolve attachment family or slot")


def _role_root(record):
    from nwp_package import RootBinding, make_root_signature_blob

    bindings = (RootBinding("source_color", "srv", 0, 0, 0),)
    _check((record.family, record.convention, record.dword_cost, record.bindings)
           == (FAMILY, CONVENTION, 1, bindings)
           and record.blob == make_root_signature_blob(FAMILY, bindings, flags=1),
           "resolve root requires one canonical IA-enabled ALL t0 SRV table")


def _role_shader(record, row, entry, stage):
    _check((record.family, record.root_signature_id, record.entry_point, record.target,
            record.thread_group_x, record.thread_group_y, record.thread_group_z,
            record.flags) == (FAMILY, row.root, entry, stage, 1, 1, 1, 0)
           and isinstance(record.blob, bytes) and bool(record.blob),
           "wrong resolve shader family, stage or root")


def _op(opcode, *args):
    from nwp_package import Instruction, InstructionOperand

    return Instruction(opcode, tuple(InstructionOperand(typ, n) for typ, n in args))


def _refs(typ, *ids):
    return tuple((typ, n) for n in ids)


def _pipeline(row):
    return _op("init.create_graphics_pipeline_state",
               *_refs("shader_ref", row.vs, row.ps), ("root_signature_ref", row.root),
               *_refs("resource_ref", row.color, row.depth), ("u32", STATE))


def _table(parameter, resource):
    return _op("frame.set_graphics_descriptor_table", ("u32", parameter),
               ("string", HEAP), ("resource_ref", resource))


def _frame_resolves(a, b):
    yield _op("frame.barrier", ("u32", 8), ("resource_ref", a.producer))
    for row in (a, b):
        yield _op("frame.set_render_targets", *_refs("resource_ref", row.color, row.depth))
        yield _op("frame.set_viewport_scissor", *_refs("u32", 0, 0, row.dst_w, row.dst_h))
        yield _op("frame.set_indexed_mesh", *_refs("resource_ref", row.vertices, row.indices))
        yield _op("frame.set_graphics_root_signature", ("root_signature_ref", row.root))
        yield _table(0, row.producer)
        yield _op("frame.set_graphics_pipeline", ("shader_ref", row.vs))
        yield _op("frame.execute_indirect", ("resource_ref", row.args), ("u32", 1))
        yield _op("frame.barrier", ("u32", 8), ("resource_ref", row.color))


def _touches(instruction, resources, roots, shaders):
    return any((operand.type == "resource_ref" and operand.value in resources)
               or (operand.type == "root_signature_ref" and operand.value in roots)
               or (operand.type == "shader_ref" and operand.value in shaders)
               for operand in instruction.operands)


def _timeline_parameter(instruction):
    # NWP encodes the parameter reference as the first u32 of this opcode,
    # not as a resource_ref (nor as the second, u64 tick value).
    operands = instruction.operands
    if (instruction.opcode == "frame.set_timeline" and len(operands) == 2
            and operands[0].type == "u32" and operands[1].type == "u64"):
        return operands[0].value
    return None


def verify_ownership(package: NwpPackage, scopes: tuple[BankScope, ...]) -> Ownership:
    """Verify all resolve-family objects, or return an empty proof for legacy.

    Scope indices and external producer/consumer IDs must come from the
    independently verified outer owner, never a package parameter or caller
    assertion. This function can then detect typed foreign uses even in a
    mixed linked package. It does not validate unrelated bank operations.
    """
    parameters = _unique(package.parameters, "parameter_id")
    resources = _unique(package.resources, "resource_id")
    roots = _unique(package.root_signatures, "root_signature_id")
    shaders = _unique(package.shaders, "shader_id")
    tagged_params = {i for i, p in parameters.items()
                     if SELECTOR in (p.type, p.name)}
    tagged_resources = {i for i, r in resources.items() if r.pass_family == FAMILY}
    tagged_roots = {i for i, r in roots.items()
                    if r.family == FAMILY or r.convention == CONVENTION}
    tagged_shaders = {i for i, s in shaders.items()
                      if s.family == FAMILY or s.entry_point in {"ResolveVS", "ResolvePS"}}
    scope_by_id = _unique(scopes, "selector_id")
    _check(tagged_params == set(scope_by_id), "unowned resolve selector or missing scope")
    claimed_r, claimed_t, claimed_s, claimed_args, external_r = set(), set(), set(), set(), set()
    claimed_init, claimed_frame = set(), set()
    init, frame = package.initialization, package.frame
    if scopes:
        _check(not package.history and not package.release_checkpoints,
               "resolve requires a stateless package")
    # Already-decoded package operands are scalar records, not arbitrary objects.
    _check(not scopes or all((o.type == "string" and isinstance(o.value, str))
               or (o.type == "u64" and type(o.value) is int and 0 <= o.value < 2 ** 64)
               or (o.type in ("u32", "resource_ref", "root_signature_ref", "shader_ref", "parameter_ref")
                   and _uint(o.value))
               for stream in (init, frame) for op in stream for o in op.operands),
           "noncanonical scalar instruction operand")
    _check(not tagged_params or not any(_timeline_parameter(op) in tagged_params for op in frame),
           "frame.set_timeline selects metadata-only resolve parameter")
    # Index exact creation rows once: a linked package can contain many cues.
    creatable = {}
    for index, instruction in enumerate(init):
        key = (instruction.opcode, tuple((o.type, o.value) for o in instruction.operands))
        creatable.setdefault(key, []).append(index)

    def creation(command):
        key = (command.opcode, tuple((o.type, o.value) for o in command.operands))
        matches = creatable.get(key, ())
        _check(len(matches) == 1, "missing or duplicate exact resolve INIT role")
        return matches[0]

    for sid, scope in scope_by_id.items():
        a, b = _decode_parameter(parameters[sid])
        _check(scope.routes and a.producer == scope.producer_color,
               "resolve does not read its enclosing producer")
        extern = (scope.producer_color, scope.producer_depth, scope.consumer_color,
                  scope.consumer_depth)
        _check(all(_uint(i, 1) for i in extern) and len(set(extern)) == 4,
               "producer and receiver attachments are not distinct")
        for identity in extern:
            _check(identity not in tagged_resources, "resolve attachment used as producer/receiver")
        p = _get(resources, a.producer, "producer color")
        _texture(p, (a.src_w, a.src_h), "rtv_srv", RGBA8)
        _texture(_get(resources, scope.producer_depth, "producer depth"),
                 (a.src_w, a.src_h), "dsv", D32)
        receiver = _get(resources, scope.consumer_color, "receiver color")
        _texture(receiver, (receiver.width, receiver.height), "rtv_srv", RGBA8)
        _texture(_get(resources, scope.consumer_depth, "receiver depth"),
                 (receiver.width, receiver.height), "dsv", D32)
        _check(receiver.width > 0 and receiver.height > 0, "empty receiver attachment")
        local_r = {a.color, a.depth, b.color, b.depth}
        args = {a.args, b.args}
        external = set(extern) | {a.vertices, a.indices}
        local_s = {a.vs, a.ps, b.vs, b.ps}
        _check(not ((local_r | args) & (claimed_r | claimed_args | external_r)
                    or external & (claimed_r | claimed_args | external_r)
                    or local_s & claimed_s or a.root in claimed_t)
               and not (local_r | args) & external
               and not {a.vertices, a.indices}.intersection(extern),
               "resolve role borrowed across banks")
        claimed_r.update(local_r)
        claimed_args.update(args)
        external_r.update(external)
        claimed_t.add(a.root)
        claimed_s.update(local_s)
        _role_root(_get(roots, a.root, "resolve root"))
        root_init = creation(_op("init.create_root_signature", ("root_signature_ref", a.root)))
        claimed_init.add(root_init)
        vertices = _get(resources, a.vertices, "resolve vertices")
        indices = _get(resources, a.indices, "resolve indices")
        _check((vertices.kind, vertices.format, vertices.usage, vertices.size_bytes,
                indices.kind, indices.format, indices.usage, indices.size_bytes)
               == ("buffer", FLOAT4, "uav", 96, "buffer", UINT, "uav", 12),
               "resolve requires one immutable indexed triangle")
        for row in (a, b):
            _texture(_get(resources, row.color, "resolve color"), (row.dst_w, row.dst_h),
                     "rtv_srv", RGBA8, FAMILY, row.ordinal)
            _texture(_get(resources, row.depth, "resolve depth"), (row.dst_w, row.dst_h),
                     "dsv", D32, FAMILY, row.ordinal)
            arguments = _get(resources, row.args, "resolve argument")
            _check((arguments.kind, arguments.format, arguments.usage, arguments.size_bytes,
                    arguments.binding_space) == ("buffer", UINT, "uav", 20, 0)
                   and arguments.pass_family != FAMILY,
                   "execute_indirect requires its own one-draw resolve arguments")
            _role_shader(_get(shaders, row.vs, "resolve VS"), row, "ResolveVS", "vs_6_0")
            _role_shader(_get(shaders, row.ps, "resolve PS"), row, "ResolvePS", "ps_6_0")
            setup = [creation(_op("init.create_resource", ("resource_ref", rid)))
                     for rid in (row.color, row.depth, row.args)]
            draw = creation(_pipeline(row))
            _check(max(root_init, *setup) < draw, "resolve PSO precedes its INIT resources")
            claimed_init.update((*setup, draw))
            # The enclosing bank proves stock INIT generation of the two
            # one-triangle DRAW_INDEXED_INSTANCED records. This is only its
            # exact buffer join; it grants no generic INIT uploads.
            bind = (scope.argument_bind0, scope.argument_bind1)[row.ordinal]
            _check(_uint(bind) and setup[2] < bind < len(init)
                   and bind not in claimed_init, "invalid resolve argument INIT join")
            op = init[bind]
            _check(len(op.operands) == 3 and _uint(op.operands[0].value)
                   and op == _op("init.set_descriptor_table", ("u32", op.operands[0].value),
                                 ("string", HEAP), ("resource_ref", row.args)),
                   "resolve argument INIT does not bind its own buffer")
            claimed_init.add(bind)
        expected = tuple(_frame_resolves(a, b))
        for route in scope.routes:
            start, first, second = route.resolve_start, route.material0, route.material1
            _check(all(_uint(x) for x in (start, first, second,
                                         route.parameter0, route.parameter1))
                   and start > 0 and start + len(expected) < first < second < len(frame),
                   "invalid absolute resolve/material boundary")
            end = start + len(expected)
            segment = set(range(start, end)) | {first, second}
            _check(not segment.intersection(claimed_frame), "overlapping resolve frame roles")
            _check(tuple(frame[start:end]) == expected, "noncanonical resolve frame schedule")
            _check(frame[end] == _op("frame.set_render_targets", *_refs(
                       "resource_ref", scope.consumer_color, scope.consumer_depth)),
                   "resolve output is not followed by its receiver bind")
            _check(frame[first] == _table(route.parameter0, a.color)
                   and frame[second] == _table(route.parameter1, b.color),
                   "material does not read its own ordered view")
            _check(not any(op.opcode == "frame.set_render_targets"
                           for op in frame[end + 1:second + 1]),
                   "receiver attachments rebound between the material reads")
            claimed_frame.update(segment)
    _check((claimed_r, claimed_t, claimed_s) ==
           (tagged_resources, tagged_roots, tagged_shaders), "orphan or foreign resolve role")
    for consumed, operations in ((claimed_init, init), (claimed_frame, frame)):
        _check(not any(index not in consumed and _touches(op, claimed_r | claimed_args, claimed_t, claimed_s)
                       for index, op in enumerate(operations)),
               "unproved operation references resolve family object")
    return Ownership(*(frozenset(x) for x in
                       (claimed_r | claimed_args, claimed_t, claimed_s, claimed_init, claimed_frame)))


def _round_even(total, count):
    q, r = divmod(total, count)
    return q + (2 * r > count or (2 * r == count and bool(q & 1)))


def _axis(length, out_length):
    step = length // out_length
    if step == 1:
        return tuple((i,) for i in range(out_length))
    # Power-of-two downscale: every center falls between two texel centers.
    return tuple(((2 * i + 1) * step // 2 - 1, (2 * i + 1) * step // 2)
                 for i in range(out_length))


def resolve_rgba8(source: bytes, src_w: int, src_h: int,
                  dst_w: int, dst_h: int) -> bytes:
    """Canonical code-space reference, packed RGBA8 rows, not GPU pixels."""
    _check(_pow2_extent(src_w, src_h) and _pow2_extent(dst_w, dst_h)
           and dst_w <= src_w and dst_h <= src_h, "invalid resolve dimensions")
    _check(isinstance(source, bytes) and len(source) == src_w * src_h * 4,
           "source is not the exact packed RGBA8 image")
    if (src_w, src_h) == (dst_w, dst_h):
        return source
    xs, ys = _axis(src_w, dst_w), _axis(src_h, dst_h)
    output = bytearray(dst_w * dst_h * 4)
    at = 0
    for row in ys:
        for column in xs:
            offsets = tuple((y * src_w + x) * 4 for y in row for x in column)
            for channel in range(4):
                output[at] = _round_even(sum(source[off + channel] for off in offsets),
                                         len(offsets))
                at += 1
    return bytes(output)


def beat_boundary_tick(beat: int, ticks_numerator: int, ticks_denominator: int) -> int:
    """Absolute sample authority: use the same integer ceil at adjacent cuts."""
    _check(_uint(beat) and _uint(ticks_numerator, 1) and _uint(ticks_denominator, 1),
           "invalid exact beat clock")
    return (beat * ticks_numerator + ticks_denominator - 1) // ticks_denominator


def phase_pair(tick: int, begin: int, end: int) -> tuple[Fraction, Fraction]:
    """Reference rational phases, no saturation or unsigned negative offset."""
    _check(all(type(x) is int for x in (tick, begin, end))
           and 0 <= begin <= tick < end < 2 ** 64,
           "tick is outside its half-open frame owner")
    local, duration = tick - begin, end - begin
    return Fraction(local, duration), Fraction(duration - local, 2 * duration)


@dataclass(frozen=True)
class TrialBudget:
    raw_attachments: int
    aligned_attachments: int
    standalone: int
    linked: int


def neutral_trial_budget() -> TrialBudget:
    """Frozen neutral-trial reserve; never a substitute for adapter queries."""
    # Account for both RGBA8 and D32 at each extent, plus the RGBA32F buffer.
    placements = tuple(4 * w * h for w, h in (
        (512, 256), (256, 256), (128, 128), (160, 90))) * 2
    output = 160 * 90 * 16
    align = 65536

    def aligned(size):
        return ((size + align - 1) // align) * align

    raw = sum(placements) + output
    attachments = sum(aligned(n + align) for n in placements) + aligned(output)
    bank = attachments + 16 * align
    shared = (3 * aligned(160 * 90 * 4 + align) + 10 * align + aligned(output))
    return TrialBudget(raw, attachments, bank + shared,
                       2 * bank + shared + aligned(output) + 4 * align)
