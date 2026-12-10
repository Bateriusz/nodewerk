"""E3.2d: an abstract two-link, one-path retention model; never a producer.

Inputs are frozen, typed test-fixture records from separate authorities, not a
public evidence/wire format. No build, process, file, archive or hardware I/O.
The mock compiler and linker can attest *what the fixture said* was selected,
not what a Windows compiler read. Raw output is captured at each return; the
later overlaid delivery is never used as either link's source of observations.
"""
from __future__ import annotations

from dataclasses import dataclass, fields, is_dataclass
from enum import Enum
from hashlib import sha256
import json
import struct

import nw05_export
import nw13_evidence
import nwp_package
from . import hotel_corridor_arm_verify as pe
from . import hotel_corridor_direct_imports as imp
from . import hotel_corridor_prelink_header as pre


def digest(b):
    return sha256(b).hexdigest()


def stamp(record):
    """Domain-separated fixture receipt; no provenance is inferred from a hash."""
    def value(x):
        if type(x) is bytes:
            return ["bytes", len(x), digest(x)]
        if type(x) is tuple:
            return ["tuple", *(value(v) for v in x)]
        if is_dataclass(x):
            return [type(x).__name__, *(value(getattr(x, f.name)) for f in fields(x))]
        if type(x) in (str, int) or x is None:
            return x
        raise ValueError("not a frozen fixture receipt")
    return digest(json.dumps(["nw13-e3.2d-model-v4", value(record)],
                             ensure_ascii=True, separators=(",", ":")).encode("ascii"))


@dataclass(frozen=True)
class Scope:
    key: pe.Key  # independently prescribed run / attempt / artifact / revision / original five blobs
    origin: str
    variant: str
    profile: str
    build: str
    output: str


def original(pins):
    if not pe._key(pins.key):
        raise ValueError("not original DXR A or B")
    arm = pins.key.slot[-1]
    return Scope(pins.key, pins.build_origin_sha256, "dxr_inline_ray_query", nw13_evidence.RAY_PROFILE_ID,
                 f"inline-ray/{arm}", f"inline-ray/independent-{arm}")


@dataclass(frozen=True)
class Compile:
    scope: Scope
    sequence: int
    tool: str
    argv: tuple[str, ...]
    sources: tuple[bytes, ...]
    include: str  # resolved when the compiler read, not a later filesystem lookup
    header: bytes
    dxil: bytes
    member: str
    obj: bytes


@dataclass(frozen=True)
class Span:
    member: str
    object_offset: int
    file_offset: int
    rva: int
    size: int


@dataclass(frozen=True)
class Link:
    scope: Scope
    sequence: int
    phase: str
    output_path: str
    prior_link: str | None
    compile_receipt: str
    selected: tuple[tuple[str, str], ...]  # selected member and exact object digest
    bounds: Span
    shader: Span
    raw: bytes
    recipe: str  # digest of the independently prescribed effective link recipe


@dataclass(frozen=True)
class Delivery:
    packager_id: str  # principal responsible for this frozen packaging receipt
    scope: Scope
    final_receipt: str
    pe: bytes
    nwp: bytes
    manifest: bytes


@dataclass(frozen=True)
class Trace:
    submitter_id: str  # principal responsible for the frozen submitted trace
    compiles: tuple[Compile, ...]
    preliminary: Link
    final: Link
    delivery: Delivery


@dataclass(frozen=True)
class RawReturn:
    """Immutable fixture-recorder observation, not issued by a submitted Link or Archive."""
    scope: Scope
    phase: str
    sequence: int
    recorder: str
    event: str
    tool: str
    argv: tuple[str, ...]
    recipe: str
    path: str
    length: int
    sha256: str


@dataclass(frozen=True)
class Authority:
    """Trusted test driver's prescription and anchors, never enrollment from a submission."""
    pins: pe.Pins
    tool: str
    argv: tuple[str, ...]
    header_digest: str
    final_recipe: str
    preliminary_recipe: str
    # All three are independently prescribed IDs in one principal namespace.
    # A build origin is not either the submitter identity or the packager identity.
    recorder_origin: str
    submitter_id: str
    packager_id: str
    # Pins come from the trusted driver before submission; rows are separately
    # available (or missing) immutable return-recorder evidence. Neither is
    # produced by rehashing a submitted trace, its delivery, or its Archive.
    return_ids: tuple[str | None, str | None]
    returns: tuple[RawReturn | None, RawReturn | None]
    reference_origin: str  # independently enrolled, not the candidate build origin
    reference_id: str  # commitment to independent reference producer + scoped inventory
    archive_id: str  # commitment to independently retained run, attempt, producer and trace


@dataclass(frozen=True)
class Reference:
    scope: Scope
    producer: str
    inventory: imp.Inventory
    origin: str
    tool: str
    compile_argv: tuple[str, ...]
    final_recipe: str


@dataclass(frozen=True)
class Archive:
    scope: Scope
    producer: str
    trace_digest: str


class Result(Enum):
    INVALID = "invalid"
    UNAVAILABLE = "unavailable"
    ABSTRACT_PHASE_MODEL_ONLY = "abstract_phase_model_only"

    def __bool__(self):
        raise TypeError("not an execution, release or handoff receipt")


def _need(condition):
    if not condition:
        raise ValueError("inconsistent abstract phase evidence")


def _read_span(x, compiled, raw, sections, expect):
    _need(x.member == compiled.member and x.size == len(expect)
          and all(type(v) is int and v >= 0 for v in (x.size, x.object_offset, x.file_offset, x.rva)))
    _need(sum(lo <= x.file_offset and x.file_offset+x.size <= hi and rva+x.file_offset-lo == x.rva
              for lo, hi, rva in sections) == 1)
    _need(compiled.obj[x.object_offset:x.object_offset+x.size] == expect
          and raw[x.file_offset:x.file_offset+x.size] == expect)


def _physical_end(image):
    """Last physical byte (including section padding); headers and intervals already checked."""
    nt, = struct.unpack_from("<I", image, 0x3c)
    count, = struct.unpack_from("<H", image, nt+6)
    optional_size, = struct.unpack_from("<H", image, nt+20)
    end, = struct.unpack_from("<I", image, nt+24+60)  # SizeOfHeaders
    table = nt+24+optional_size
    for i in range(count):
        size, start = struct.unpack_from("<II", image, table+40*i+16)
        if size:
            end = max(end, start+size)
    return end


def _delivery_framing(image, package, manifest):
    """Negative evidence only: an anchored package + semantic manifest + footer relation.

    Inspect disjoint regions following each *whole* known package, independent
    of section extents and marker positions. Decode exactly one JSON object;
    do not discard whitespace belonging to the actual linked manifest length.
    True: corroborated delivery; None: an ambiguous known package/body; False:
    no such evidence. None is never treated as proof of raw provenance.
    """
    if not package.startswith(nwp_package.MAGIC):
        return None
    begin = image.find(package)
    if begin < 0:
        return False
    expected_obj = json.loads(manifest, object_pairs_hook=pe._unique_pairs)
    expected = nwp_package.canonical_json_bytes(expected_obj)
    package_hash = sha256(package).digest()
    decoder = json.JSONDecoder(object_pairs_hook=pe._unique_pairs)
    whitespace = " \t\n\r"
    while begin >= 0:
        start = begin+len(package)
        following = image.find(package, start)
        stop = following if following >= 0 else len(image)
        # surrogateescape preserves binary bytes *after* JSON. Only valid UTF-8
        # inside the manifest is eligible for semantic comparison.
        segment = image[start:stop].decode("utf-8", "surrogateescape")
        first = len(segment)-len(segment.lstrip(whitespace))
        try:
            obj, end = decoder.raw_decode(segment, first)
            count = len(segment[:end].encode("utf-8"))
            same = type(obj) is dict and nwp_package.canonical_json_bytes(obj) == expected
            related = (type(obj) is dict and type(expected_obj) is dict
                       and obj.get("format") == expected_obj.get("format") == "nw09-stateful-link-manifest"
                       and obj.get("package_sha256") == package_hash.hex())
        except (ValueError, RecursionError):
            same = related = False
        if same or related:
            pos = start+count
            while True:
                left = stop-pos
                if same and stop == len(image) and left < len(nw05_export.EMBED_MAGIC):
                    if nw05_export.EMBED_MAGIC.startswith(image[pos:stop]):
                        return True
                # A known body pair and framing marker corroborate a truncated
                # or length-damaged footer. Correct *independent* lengths also
                # identify a footer with a damaged marker, even with padding.
                if same and image.startswith(nw05_export.EMBED_MAGIC, pos, stop):
                    return True
                if left >= nw05_export.EMBED_FOOTER_SIZE:
                    _, _, n, m, ps, ms = nw05_export.EMBED_FOOTER.unpack_from(image,pos)
                    if ((n,m) == (len(package),pos-start)
                        or (ps == package_hash
                            and ms == sha256(image[start:pos]).digest())):
                        return True
                if left == 0 or image[pos] not in b" \t\n\r":
                    break
                pos += 1
        begin = following
    return None


def _distinct_return_slots(*enrollments):
    """Check all *available* commitments across the fixed two/four role slots.

    A digest identifies a complete typed return, including its scope and phase,
    not just its raw bytes. A trusted pin shared by incompatible slots is a
    contradiction even if neither body is available. If just one side has a
    body, its canonical commitment can still expose a misplaced trusted pin.
    An otherwise unidentifiable, missing row remains unavailable.
    """
    # These are already enrolled non-return commitments in the same stamp
    # domain. They cannot be raw-return receipts, even if bodies are missing.
    other_kinds = {pin for e in enrollments for pin in (e.reference_id,e.archive_id) if pin is not None}
    seen = {}
    for arm, e in enumerate(enrollments):
        _need(type(e.return_ids) is tuple and len(e.return_ids) == 2
              and type(e.returns) is tuple and len(e.returns) == 2)
        for phase, (anchor, record) in enumerate(zip(e.return_ids, e.returns)):
            _need(anchor is None or pe._hex(anchor,64))
            _need(record is None or type(record) is RawReturn)
            slot = (arm, phase)
            for identity in (anchor, None if record is None else stamp(record)):
                if identity is not None:
                    _need(identity not in other_kinds and seen.setdefault(identity,slot) == slot)


def _veto_foreign_return_pins(*rows):
    """Negative evidence only. Call after validating each supplied arm trace.

    The raw bytes alone attest nothing. But if their typed projection under a
    prescribed role hashes to an enrolled pin for a *different* role, that pin
    describes the wrong slot. A mismatch or a match in its own slot establishes
    no capture; only _match_return can admit the actual independent body.
    """
    absent = {(arm, phase): pin for arm, (e, _) in enumerate(rows)
              for phase, (pin, body) in enumerate(zip(e.return_ids, e.returns))
              if pin is not None and body is None}
    if not absent:
        return
    for arm, (e, trace) in enumerate(rows):
        scope = original(e.pins)
        path = scope.build+"/native/nw05-generated/nw05_generated_player.exe"
        for phase, (role, seq, recipe, raw) in enumerate((
            ("preliminary", 1, e.preliminary_recipe, trace.preliminary.raw),
            ("final", 3, e.final_recipe, trace.final.raw),
        )):
            foreign = [pin for slot, pin in absent.items() if slot != (arm, phase)]
            if foreign:
                projected = stamp(RawReturn(scope, role, seq, e.recorder_origin,
                    "successful-link-return-before-packaging", e.tool, e.argv, recipe,
                    path, len(raw), digest(raw)))
                _need(projected not in foreign)


def _check_principals(e, t):
    """The authority enrolls principals. The two frozen records identify their actors."""
    _need(type(t) is Trace and type(t.delivery) is Delivery)
    _need(all(pe._hex(actor,64) for actor in
              (e.recorder_origin,e.submitter_id,e.packager_id,t.submitter_id,t.delivery.packager_id)))
    _need(t.submitter_id == e.submitter_id and t.delivery.packager_id == e.packager_id
          and e.recorder_origin not in (e.submitter_id,e.packager_id))


def _match_return(e, scope, link, index):
    """Only the independently enrolled before-packaging observation can prove raw."""
    record, anchor = e.returns[index], e.return_ids[index]
    _need(anchor is None or pe._hex(anchor,64))
    if record is None:
        return False
    _need(type(record) is RawReturn and record.scope == scope and record.phase == link.phase
          and type(record.sequence) is int and record.sequence == link.sequence
          and record.recorder == e.recorder_origin and record.event == "successful-link-return-before-packaging"
          and (record.tool,record.argv,record.recipe,record.path) == (e.tool,e.argv,link.recipe,link.output_path)
          and type(record.length) is int and record.length == len(link.raw)
          and record.sha256 == digest(link.raw))
    if anchor is None:
        return False
    _need(stamp(record) == anchor)
    return True


def _raw_boundary(image, package, manifest):
    """Call only after pe._sections validated the headers and sections."""
    try:
        nw05_export.extract_embedded_package(image)
    except nw05_export.ExportError:
        pass
    else:
        raise ValueError("stock delivered envelope in place of a raw linkage")
    framing = _delivery_framing(image, package, manifest)
    _need(framing is not True)
    end = _physical_end(image)
    tail = image[end:]
    if not tail:
        return framing is False
    # Even an independently observed opaque linker tail remains outside this
    # closed model. Uncorroborated magic/substrings cannot prove delivery.
    return False


def observe(enrollment: Authority, trace: Trace, reference: Reference | None,
            archive: Archive | None) -> Result:
    """Replay all present obligations before returning unavailable for a missing authority."""
    try:
        _need(type(enrollment) is Authority and type(enrollment.pins) is pe.Pins)
        scope = original(enrollment.pins)
        _need(pe._hex(scope.origin,64) and type(enrollment.argv) is tuple
              and all(type(arg) is str for arg in enrollment.argv))
        _need(pe._hex(enrollment.tool, 64) and pe._hex(enrollment.final_recipe, 64)
              and pe._hex(enrollment.reference_origin, 64) and enrollment.reference_origin != scope.origin)
        _need(pe._hex(enrollment.preliminary_recipe,64) and pe._hex(enrollment.recorder_origin,64)
              and enrollment.recorder_origin not in (scope.origin,enrollment.reference_origin))
        _check_principals(enrollment, trace)
        _distinct_return_slots(enrollment)
        _need(type(trace.delivery.nwp) is bytes and type(trace.delivery.manifest) is bytes
              and digest(trace.delivery.nwp) == enrollment.pins.nwp_sha256
              and digest(trace.delivery.manifest) == enrollment.pins.manifest_sha256)
        references = {}
        _need(type(trace.compiles) is tuple and 1 <= len(trace.compiles) <= 2)
        previous = -1
        for c in trace.compiles:
            _need(type(c) is Compile and c.scope == scope and type(c.sequence) is int and c.sequence in (0, 2)
                  and c.sequence > previous and c.tool == enrollment.tool and c.argv == enrollment.argv
                  and c.include == scope.build+"/ray/nw13_inline_ray_payload.h"
                  and type(c.obj) is bytes and c.member and digest(c.header) == enrollment.header_digest)
            out = pre.observe(c.sources, pre.CompilePin(scope.key, scope.origin, enrollment.pins.dxil_sha256),
                              c.dxil, pre.SubmittedHeader(scope.key, scope.origin, c.header))
            _need(out.status is pre.Status.SOURCE_PRELINK_HEADER_MATCH_ONLY)
            previous = c.sequence
            references[stamp(c)] = c

        if reference is not None:
            _need(type(reference) is Reference and reference.scope == scope and reference.producer == "independent-reference-link"
                  and (reference.origin, reference.tool, reference.compile_argv, reference.final_recipe)
                  == (enrollment.reference_origin, enrollment.tool, enrollment.argv, enrollment.final_recipe)
                  and stamp(reference) == enrollment.reference_id)
        if archive is not None:
            _need(type(archive) is Archive and archive.scope == scope and archive.producer == "independent-retention"
                  and archive.trace_digest == stamp(trace) and stamp(archive) == enrollment.archive_id)

        prior = None
        ordinary_dependencies = []
        raw_proven = True
        used = set()
        for phase, seq, link in (("preliminary", 1, trace.preliminary), ("final", 3, trace.final)):
            _need(type(link) is Link and link.scope == scope and link.phase == phase and type(link.sequence) is int and link.sequence == seq
                  and link.output_path == scope.build+"/native/nw05-generated/nw05_generated_player.exe"
                  and link.prior_link == prior and type(link.raw) is bytes)
            # Authenticated compile identity, actual final membership and both selected sections.
            c = references[link.compile_receipt]
            _need(c.sequence < seq and len({name for name, _ in link.selected}) == len(link.selected)
                  and (c.member, digest(c.obj)) in link.selected)
            used.add(link.compile_receipt)
            sections = pe._sections(link.raw, len(link.raw))
            # Always classify each return, even after an unknown tail.
            ordinary = _raw_boundary(link.raw, trace.delivery.nwp, trace.delivery.manifest)
            index = 0 if phase == "preliminary" else 1
            _need(link.recipe == (enrollment.preliminary_recipe,enrollment.final_recipe)[index])
            captured = _match_return(enrollment,scope,link,index)
            raw_proven = raw_proven and ordinary and captured
            off = link.bounds.object_offset
            bounds = c.obj[off:off+408]
            _need(len(bounds) == 408 and digest(bounds) == pre._BOUNDS)
            _read_span(link.bounds, c, link.raw, sections, bounds)
            _read_span(link.shader, c, link.raw, sections, c.dxil)
            for attr in ("object_offset", "file_offset"):
                pe._disjoint([(getattr(s, attr), getattr(s, attr)+s.size) for s in (link.bounds, link.shader)])
            ordinary_dependencies.append(nw05_export._pe_runtime_dependencies(link.raw))
            prior = stamp(link)
        # Match the stock exporter's normalized ordinary DLL names across returns;
        # only the final return is compared to the full independent symbol/ordinal inventory.
        _need(used == set(references) and ordinary_dependencies[0] == ordinary_dependencies[1])
        final_inventory = imp.decode(trace.final.raw)
        if reference is not None:
            _need(final_inventory == reference.inventory)

        d = trace.delivery
        final = trace.final
        _need(d.scope == scope and d.final_receipt == stamp(final))
        # Verifies actual NWEMB1 footer, lengths and digests, outside NWP and complete manifest.
        _need(nw05_export.extract_embedded_package(d.pe) == (d.nwp, d.manifest))
        prefix = len(d.pe) - nw05_export.EMBED_FOOTER_SIZE - len(d.nwp) - len(d.manifest)
        _need(prefix == len(final.raw) and d.pe[:prefix] == final.raw)
        shader = references[final.compile_receipt].dxil
        seen = pe.observe(enrollment.pins, pe.Arm(scope.key, scope.origin, d.pe, d.nwp, d.manifest), shader)
        _need(seen.status is pe.Status.PINNED_DXIL_PRESENT_ONLY and seen.rva == final.shader.rva)
        metadata = json.loads(d.manifest)
        # Stock specializes the delivered manifest from the preliminary ordinary
        # library list; final ordinary names have already matched it. Neither
        # these names nor their provenance label is the full reference inventory.
        _need(metadata["dependencies_source"] == "specialized-pe-imports"
              and metadata["retained"]["dependencies"] == ordinary_dependencies[0])
        lower = metadata["film_lowering"]
        _need(lower["payload_sha256"] == "sha256:"+enrollment.header_digest
              and lower["inline_shader_bytes"] == len(shader) and lower["bounds_count"] == 17)
        _veto_foreign_return_pins((enrollment, trace))
        if reference is None or archive is None or not raw_proven:
            return Result.UNAVAILABLE
        return Result.ABSTRACT_PHASE_MODEL_ONLY
    except (AttributeError, IndexError, KeyError, TypeError, ValueError, RecursionError, nw05_export.ExportError):
        return Result.INVALID


def observe_pair(a, b) -> Result:
    """Compare two independently enrolled arm observations, not two copies of a digest."""
    try:
        scopes = tuple(original(row[0].pins) for row in (a, b))
        first, second = scopes
        _need((first.key.slot, second.key.slot) == ("original/dxr-a", "original/dxr-b")
              and first.origin != second.origin)
        _need((first.key.revision, first.key.run, first.key.attempt)
              == (second.key.revision, second.key.run, second.key.attempt))
        _need(all(row[0].reference_origin not in (first.origin, second.origin) for row in (a, b)))
        # Before any missing-body result, check the shared A/B namespace.
        _distinct_return_slots(a[0], b[0])
        non_recorders = (first.origin,second.origin,a[0].reference_origin,b[0].reference_origin,
                         a[0].submitter_id,b[0].submitter_id,a[0].packager_id,b[0].packager_id)
        _need(all(row[0].recorder_origin not in non_recorders for row in (a,b)))
        verdicts = tuple(observe(*row) for row in (a, b))
        _need(Result.INVALID not in verdicts)
        da, db = a[1].delivery, b[1].delivery
        _need((da.pe, da.nwp, da.manifest) == (db.pe, db.nwp, db.manifest))
        _veto_foreign_return_pins((a[0], a[1]), (b[0], b[1]))
        return Result.UNAVAILABLE if Result.UNAVAILABLE in verdicts else Result.ABSTRACT_PHASE_MODEL_ONLY
    except (AttributeError, IndexError, TypeError, ValueError):
        return Result.INVALID
