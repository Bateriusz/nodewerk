"""Versioned NW-06 same-frame resolve ownership and integer RGBA8 semantics.

The stock Python package codec admits a closed, direct development package.
The enclosing owner must independently prove the producer and the two
material draw rows from serialized records before projecting their boundaries
here. BankScope is a projection of that proof, not an authority for it.
Linked cue, shipping and native admission are not provided here.

The selector is metadata only. Any future native path must exclude it from
scalar/timeline parameter selection, all bounded constant packing (including
the unprefixed fallback), and resource uploads. Any use as frame.set_timeline's
parameter ID is rejected here. The ordinary Python package codec checks
the actual DXIL container structure/stage and canonical capability record.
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


def neutral_shader_chunk_ranges(blob):
    """Return bounded, non-overlapping half-open ranges in part-table order."""
    _check(isinstance(blob, bytes) and len(blob) >= 32 and blob[:4] == b"DXBC",
           "malformed neutral DXIL container")
    count, = struct.unpack_from("<I", blob, 28)
    table_end = 32 + 4 * count
    _check(2 <= count <= 64 and table_end <= len(blob), "malformed neutral DXIL chunk table")
    ranges = []
    for i in range(count):
        offset, = struct.unpack_from("<I", blob, 32 + 4 * i)
        _check(table_end <= offset and offset + 8 <= len(blob), "neutral DXIL chunk offset out of bounds")
        size, = struct.unpack_from("<I", blob, offset + 4)
        _check(size <= len(blob) - offset - 8, "neutral DXIL chunk size out of bounds")
        ranges.append((offset, offset + 8 + size))
    end = table_end
    for start, next_end in sorted(ranges):
        _check(start >= end, "repeated or overlapping neutral DXIL chunk ranges")
        end = next_end
    return ranges


def _check_neutral_shader_chunks(blob):
    """Do not copy payloads; the ordinary shader validator checks their contents."""
    dxil, psv = 0, False
    for offset, end in neutral_shader_chunk_ranges(blob):
        kind = blob[offset:offset+4]
        size = end - offset - 8
        if kind == b"DXIL":
            dxil += 1
        elif kind == b"PSV0":
            _check(size >= 28, "neutral PSV0 has no minimum runtime info")
            declared, = struct.unpack_from("<I", blob, offset + 8)
            _check(24 <= declared <= size - 4, "neutral PSV0 runtime info size invalid")
            psv = True
    _check(dxil == 1, "neutral container must have exactly one DXIL chunk")
    _check(psv, "neutral container lacks PSV0")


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
    tagged_params = {i for i, p in parameters.items() if p.type == SELECTOR}
    tagged_resources = {i for i, r in resources.items() if r.pass_family == FAMILY}
    tagged_roots = {i for i, r in roots.items()
                    if r.family == FAMILY or r.convention == CONVENTION}
    tagged_shaders = {i for i, s in shaders.items() if s.family == FAMILY}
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

def present(package: NwpPackage) -> bool:
    """Only ABI evidence can select resolve admission, not user labels."""
    return (any(p.type == SELECTOR for p in package.parameters)
            or any(r.pass_family == FAMILY for r in package.resources)
            or any(r.family == FAMILY or r.convention == CONVENTION
                   for r in package.root_signatures)
            or any(s.family == FAMILY for s in package.shaders))


def descriptor_shape(r):
    """Early bounded shape only; it confers no ownership on any descriptor."""
    return (r.pass_family == FAMILY and r.kind == "texture2d"
            and r.binding_slot in (0, 1) and not (r.binding_space or r.depth or r.flags)
            and r.array_size == r.mip_levels == 1
            and (r.usage, r.format) in {("rtv_srv", RGBA8), ("dsv", D32)}
            and _pow2_extent(r.width, r.height)
            and r.size_bytes == 4 * r.width * r.height)


def _values(op, code, kinds):
    _check(op.opcode == code and tuple(a.type for a in op.operands) == kinds,
           "expected " + code + " with exact operand roles")
    values = tuple(a.value for a in op.operands)
    _check(all((kind == "string" and isinstance(value, str))
               or (kind == "u64" and type(value) is int and 0 <= value < 2 ** 64)
               or (kind not in ("string", "u64") and _uint(value))
               for kind, value in zip(kinds, values)), "invalid scalar command operand")
    return values


def parse_neutral_package(package: NwpPackage):
    """Derive a single direct, development-only neutral body from actual NWP.

    The INIT/binding proof is structural; this never interprets shader
    instructions or qualifies rendered output. No audio, cue film, releases,
    foreign banks, optional capabilities or legacy fallback are admitted here.
    """
    import nwp_package as nwp
    import nwp_raster as raster

    _check(package.flags == 0 and not package.audio_song and not package.history
           and not package.release_checkpoints and package.dev_metadata is None
           and all(op.opcode not in {"frame.select_cue", "frame.global_clock"}
                   for op in package.frame),
           "resolve portable admission is direct, development-only and stateless")
    cap = package.capability
    _check((cap.profile_id, cap.requirements_digest, cap.optional_profile_id,
            cap.optional_requirements_digest) ==
           (nwp.COMMON_PROFILE_ID, nwp.COMMON_REQUIREMENTS_DIGEST, "", ""),
           "neutral resolve requires the exact Common capability profile without a secondary profile")
    resources = _unique(package.resources, "resource_id")
    roots = _unique(package.root_signatures, "root_signature_id")
    shaders = _unique(package.shaders, "shader_id")
    params = _unique(package.parameters, "parameter_id")
    selectors = [p for p in params.values() if p.type == SELECTOR]
    _check(len(selectors) == 1 and len(params) == 2, "exact neutral clock and one resolve selector required")
    selector = selectors[0]
    a, b = _decode_parameter(selector)
    _check((a.src_w, a.src_h, a.dst_w, a.dst_h, b.dst_w, b.dst_h) ==
           (512, 256, 256, 256, 128, 128), "wrong neutral source or view extents")
    clock = _get(params, 1, "neutral clock")
    _check(clock == nwp.ParameterRecord(1, "time", "uint", "frame", 1, bytes(4)),
           "neutral clock is not the ordinary local tick authority")

    frame, init = package.frame, package.initialization
    used_roots, used_shaders, views = set(), set(), set()
    generate = "compute.nw06.generate"

    def root(rid, family, spec):
        r = _get(roots, rid, "neutral root")
        bindings = tuple(nwp.RootBinding(name, access, slot, 0, i)
                         for i, (name, access, slot) in enumerate(spec))
        dwords = {"time": 1}
        _check(r == nwp.RootSignatureRecord(rid, family, family + ".v1", len(bindings),
               nwp.make_root_signature_blob(family, bindings, dwords,
                   flags=int(family.startswith("graphics."))), bindings),
               "noncanonical neutral root")
        used_roots.add(rid)

    def shader(sid, rid, family, entry, stage, threads=(1, 1, 1)):
        s = _get(shaders, sid, "neutral shader")
        _check(sid not in used_shaders
               and (s.root_signature_id, s.family, s.entry_point, s.target, s.flags,
                    s.thread_group_x, s.thread_group_y, s.thread_group_z)
               == (rid, family, entry, stage, 0, *threads),
               "wrong or repeated neutral shader role")
        _check_neutral_shader_chunks(s.blob)
        used_shaders.add(sid)

    def attachment_pair(color, depth, width, height):
        for rid, usage, fmt, name in ((color, "rtv_srv", RGBA8, "color"), (depth, "dsv", D32, "depth")):
            r = _get(resources, rid, "neutral outer attachment")
            _texture(r, (width, height), usage, fmt, raster.SURFACE, 0)
            _check(r.name == name, "wrong neutral outer attachment role")

    at = 0

    def frame_command(code, *kinds):
        nonlocal at
        _check(at < len(frame), "truncated neutral FRAME")
        result = _values(frame[at], code, kinds)
        at += 1
        return result

    def exact(command):
        nonlocal at
        _check(at < len(frame) and frame[at] == command,
               "noncanonical neutral FRAME: " + command.opcode)
        at += 1

    def targets(width, height):
        c, d = frame_command("frame.set_render_targets", "resource_ref", "resource_ref")
        attachment_pair(c, d, width, height)
        exact(_op("frame.set_viewport_scissor", *_refs("u32", 0, 0, width, height)))
        exact(_op("frame.set_indexed_mesh", *_refs("resource_ref", a.vertices, a.indices)))
        return c, d

    def draw():
        vs, = frame_command("frame.set_graphics_pipeline", "shader_ref")
        args, count = frame_command("frame.execute_indirect", "resource_ref", "u32")
        _check(count == 1, "neutral draw requires exactly one indexed record")
        return vs, args

    pipelines = {}

    def add_draw(vs, gr, c, d, name):
        matches = [op for op in init if op.opcode == _pipeline(a).opcode
                   and op.operands and op.operands[0].value == vs]
        _check(len(matches) == 1, "missing or repeated neutral PSO create")
        vs1, ps, rid, color, depth, state = _values(matches[0], matches[0].opcode,
            ("shader_ref", "shader_ref", "root_signature_ref", "resource_ref", "resource_ref", "u32"))
        _check((vs1, rid, color, depth, state) == (vs, gr, c, d, 0x2c),
               "wrong neutral outer PSO attachment/depth state")
        shader(vs, gr, raster.SURFACE, name + "VS", "vs_6_0")
        shader(ps, gr, raster.SURFACE, name + "PS", "ps_6_0")
        pipelines[vs] = matches[0]

    exact(_op("frame.set_timeline", ("u32", 1), ("u64", 0)))
    pc, pd = targets(512, 256)
    _check(pc == a.producer, "actual producer does not match the selector")
    pr, = frame_command("frame.set_graphics_root_signature", "root_signature_ref")
    root(pr, raster.SURFACE, (("time", "cbv", 0),))
    exact(_op("frame.set_graphics_root_constants", ("u32", 0), ("resource_ref", 1), ("u32", 1)))
    views.add((pr, 0, 1))
    producer_vs, producer_args = draw()
    add_draw(producer_vs, pr, pc, pd, "FrameColorProducer")
    begin = at
    for cmd in _frame_resolves(a, b):
        exact(cmd)
    root_record = _get(roots, a.root, "resolve root")
    _role_root(root_record)
    used_roots.add(a.root)
    for row in (a, b):
        views.add((row.root, 0, pc))
        shader(row.vs, row.root, FAMILY, "ResolveVS", "vs_6_0")
        shader(row.ps, row.root, FAMILY, "ResolvePS", "ps_6_0")
        pipelines[row.vs] = _pipeline(row)

    cc, cd = targets(160, 90)
    material_root, = frame_command("frame.set_graphics_root_signature", "root_signature_ref")
    root(material_root, raster.SURFACE, (("image0", "srv", 0),))
    reads, material_args = [], []
    for row in (a, b):
        reads.append(at)
        exact(_table(0, row.color))
        views.add((material_root, 0, row.color))
        vs, args = draw()
        add_draw(vs, material_root, cc, cd, "FrameColorMaterial")
        material_args.append(args)
    exact(_op("frame.barrier", ("u32", 7), ("resource_ref", cc)))
    out_root, = frame_command("frame.set_root_signature", "root_signature_ref")
    root(out_root, raster.OUTPUT, (("time", "cbv", 0), ("color", "srv", 0), ("output", "uav", 0)))
    exact(_op("frame.set_root_constants", ("u32", 0), ("resource_ref", 1), ("u32", 1)))
    for i, rid in ((1, cc), (2, 2)):
        exact(_op("frame.set_descriptor_table", ("u32", i), ("string", HEAP), ("resource_ref", rid)))
    views.update(((out_root, 0, 1), (out_root, 1, cc), (out_root, 2, 2)))
    exact(_op("frame.barrier", ("u32", 4), ("resource_ref", 2)))
    x, y, z, output = frame_command("frame.dispatch", "u32", "u32", "u32", "shader_ref")
    _check((x, y, z) == (20, 12, 1), "wrong neutral terminal extent")
    shader(output, out_root, raster.OUTPUT, "RasterOutputCS", "cs_6_0", (8, 8, 1))
    exact(_op("frame.present", ("resource_ref", 2)))
    _check(at == len(frame), "unclaimed commands after neutral Present")

    args = (producer_args, a.args, b.args, *material_args)
    materialized = (1, 2, a.vertices, a.indices, pc, pd, cc, cd,
                    a.color, a.depth, b.color, b.depth, *args)
    _check(len(set(materialized)) == len(materialized) and set(resources) == set(materialized),
           "alias or foreign resource in neutral package inventory")
    for rid, name, fmt, usage, family, slot, size in (
        (1, "params", FLOAT4, "cbv", "compute.math_noise", 0, 64),
        (2, "output", UINT, "uav", "compute.math_noise", 0, 160 * 90 * 16),
        (a.vertices, "vertices", FLOAT4, "uav", generate, 1, 96),
        (a.indices, "indices", UINT, "uav", generate, 2, 12),
        *((rid, "args", UINT, "uav", generate, 4, 20) for rid in args),
    ):
        _check(resources[rid] == nwp.ResourceDescriptor(rid, name, "buffer", fmt, usage,
                   family, slot, size_bytes=size), "noncanonical neutral buffer role")

    # The geometry and all five once-written argument buffers are explicitly
    # joined to their actual stock INIT command blocks. No caller assertion
    # supplies a boundary, and FRAME cannot write those buffers.
    def init_stage(entry, spec):
        matches = [item for item in shaders.values() if item.entry_point == entry]
        _check(len(matches) == 1, "missing/repeated neutral INIT stage")
        item = matches[0]
        root(item.root_signature_id, generate, spec)
        shader(item.shader_id, item.root_signature_id, generate, entry, "cs_6_0")
        return item.root_signature_id, item.shader_id
    geom_root, geom = init_stage("FrameColorMeshCS", (("vertices", "uav", 1), ("indices", "uav", 2)))
    args_root, args_shader = init_stage("FrameColorArgsCS", (("args", "uav", 4),))
    _check(set(roots) == used_roots and set(shaders) == used_shaders
           and len(used_roots) == 6 and len(used_shaders) == 13,
           "aliased or orphan neutral root/shader")
    expected = [_op("init.create_resource", ("resource_ref", rid)) for rid in sorted(resources)]
    expected += [_op("init.create_root_signature", ("root_signature_ref", rid)) for rid in sorted(roots)]
    expected += [_op("init.create_pipeline", ("shader_ref", sid), ("root_signature_ref", rid))
                 for rid, sid in ((geom_root, geom), (args_root, args_shader), (out_root, output))]
    expected += [pipelines[vs] for vs in (producer_vs, a.vs, b.vs,
                  frame[reads[0] + 1].operands[0].value, frame[reads[1] + 1].operands[0].value)]
    expected += [_op("init.set_root_signature", ("root_signature_ref", geom_root))]
    for i, rid in enumerate((a.vertices, a.indices)):
        expected.append(_op("init.set_descriptor_table", ("u32", i),
                            ("string", HEAP), ("resource_ref", rid)))
        views.add((geom_root, i, rid))
    expected.append(_op("init.dispatch", *_refs("u32", 1, 1, 1), ("shader_ref", geom)))
    arg_binds = {}
    for rid in args:
        expected.append(_op("init.set_root_signature", ("root_signature_ref", args_root)))
        arg_binds[rid] = len(expected)
        expected += [_op("init.set_descriptor_table", ("u32", 0), ("string", HEAP), ("resource_ref", rid)),
                     _op("init.dispatch", *_refs("u32", 1, 1, 1), ("shader_ref", args_shader))]
        views.add((args_root, 0, rid))
    _check(list(init) == expected, "noncanonical or foreign neutral INIT command")
    route = FrameRoute(begin, *reads, 0, 0)
    scope = BankScope(selector.parameter_id, pc, pd, cc, cd, (route,),
                      arg_binds[a.args], arg_binds[b.args])
    verify_ownership(package, (scope,))
    return raster.RasterOwnership((), frozenset(resources), frozenset(roots),
                                 frozenset(shaders), frozenset(range(len(init))),
                                 ((0, len(frame)),), tuple(sorted(views)))
