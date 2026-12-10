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
    return digest(json.dumps(["nw13-e3.2d-model-v2", value(record)],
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
    scope: Scope
    final_receipt: str
    pe: bytes
    nwp: bytes
    manifest: bytes


@dataclass(frozen=True)
class Trace:
    compiles: tuple[Compile, ...]
    preliminary: Link
    final: Link
    delivery: Delivery


@dataclass(frozen=True)
class Authority:
    """Trusted test driver's prescription and anchors, never enrollment from a submission."""
    pins: pe.Pins
    tool: str
    argv: tuple[str, ...]
    header_digest: str
    final_recipe: str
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
    """Recognize delivery framing independently of PE-declared physical extents.

    Two stock byte anchors suffice even when the version, lengths or checksums
    disagree: a complete known package+manifest at the footer, or an NWP
    signature and a delimited JSON object at the two declared body offsets.
    A mapped NWEMB1 string in a stock reader is not a delivery. Check all
    occurrences; later mapped padding or another literal does not erase one.
    """
    footer = nw05_export.EMBED_MAGIC
    known = (type(package) is bytes and package.startswith(nwp_package.MAGIC)
             and type(manifest) is bytes and manifest.startswith(b"{"))
    def known_pair_at(end):
        return (known and end >= len(package)+len(manifest) and image.endswith(manifest, 0, end)
                and image.endswith(package, 0, end-len(manifest)))

    # At EOF even a lost/truncated footer can leave both exact bodies adjacent.
    # An isolated NWP signature or embedded reader constant is not this pair.
    for prefix in range(len(footer)):
        if image.endswith(footer[:prefix]) and known_pair_at(len(image)-prefix):
            return True

    i = image.find(footer)
    while i != -1:
        if known_pair_at(i):
            return True
        sizes_offset = i+len(footer)+4  # version is not an authenticity signal
        if sizes_offset+16 <= len(image):
            n, m = struct.unpack_from("<QQ", image, sizes_offset)
            if (n >= len(nwp_package.MAGIC) and m >= 2 and n+m <= i
                    and image.startswith(nwp_package.MAGIC, i-n-m)
                    and image[i-m:i-m+1] == b"{" and image[i-1:i] == b"}"):
                return True
        i = image.find(footer, i+len(footer))
    return False


def _raw_boundary(image, package, manifest):
    """Call only after pe._sections validated the headers and sections."""
    try:
        nw05_export.extract_embedded_package(image)
    except nw05_export.ExportError:
        pass
    else:
        raise ValueError("stock delivered envelope in place of a raw linkage")
    _need(not _delivery_framing(image, package, manifest))
    end = _physical_end(image)
    tail = image[end:]
    if not tail:
        return True
    # A bad hash, corrupt length or truncated footer does not erase the
    # framing. A partial package/footer prefix is also not a valid raw image.
    for framing in (nwp_package.MAGIC, nw05_export.EMBED_MAGIC):
        _need(framing not in tail and not framing.startswith(tail))
    return False


def observe(enrollment: Authority, trace: Trace, reference: Reference | None,
            archive: Archive | None) -> Result:
    """Replay all present obligations before returning unavailable for a missing authority."""
    try:
        scope = original(enrollment.pins)
        _need(pe._hex(enrollment.tool, 64) and pe._hex(enrollment.final_recipe, 64)
              and pe._hex(enrollment.reference_origin, 64) and enrollment.reference_origin != scope.origin)
        references = {}
        _need(type(trace.compiles) is tuple and 1 <= len(trace.compiles) <= 2)
        previous = -1
        for c in trace.compiles:
            _need(c.scope == scope and type(c.sequence) is int and c.sequence in (0, 2)
                  and c.sequence > previous and c.tool == enrollment.tool and c.argv == enrollment.argv
                  and c.include == scope.build+"/ray/nw13_inline_ray_payload.h"
                  and type(c.obj) is bytes and c.member and digest(c.header) == enrollment.header_digest)
            out = pre.observe(c.sources, pre.CompilePin(scope.key, scope.origin, enrollment.pins.dxil_sha256),
                              c.dxil, pre.SubmittedHeader(scope.key, scope.origin, c.header))
            _need(out.status is pre.Status.SOURCE_PRELINK_HEADER_MATCH_ONLY)
            previous = c.sequence
            references[stamp(c)] = c

        if reference is not None:
            _need(reference.scope == scope and reference.producer == "independent-reference-link"
                  and (reference.origin, reference.tool, reference.compile_argv, reference.final_recipe)
                  == (enrollment.reference_origin, enrollment.tool, enrollment.argv, enrollment.final_recipe)
                  and stamp(reference) == enrollment.reference_id)
        if archive is not None:
            _need(archive.scope == scope and archive.producer == "independent-retention"
                  and archive.trace_digest == stamp(trace) and stamp(archive) == enrollment.archive_id)

        prior = None
        ordinary_dependencies = []
        raw_proven = True
        used = set()
        for phase, seq, link in (("preliminary", 1, trace.preliminary), ("final", 3, trace.final)):
            _need(link.scope == scope and link.phase == phase and type(link.sequence) is int and link.sequence == seq
                  and link.output_path == scope.build+"/native/nw05-generated/nw05_generated_player.exe"
                  and link.prior_link == prior and type(link.raw) is bytes)
            # Authenticated compile identity, actual final membership and both selected sections.
            c = references[link.compile_receipt]
            _need(c.sequence < seq and len({name for name, _ in link.selected}) == len(link.selected)
                  and (c.member, digest(c.obj)) in link.selected)
            used.add(link.compile_receipt)
            sections = pe._sections(link.raw, len(link.raw))
            # Always classify each return, even after an unknown tail.
            raw_proven = _raw_boundary(link.raw, trace.delivery.nwp, trace.delivery.manifest) and raw_proven
            _need(pe._hex(link.recipe, 64) and (phase != "final" or link.recipe == enrollment.final_recipe))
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
        if reference is None or archive is None or not raw_proven:
            return Result.UNAVAILABLE
        return Result.ABSTRACT_PHASE_MODEL_ONLY
    except (AttributeError, IndexError, KeyError, TypeError, ValueError, nw05_export.ExportError):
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
        verdicts = tuple(observe(*row) for row in (a, b))
        _need(Result.INVALID not in verdicts)
        da, db = a[1].delivery, b[1].delivery
        _need((da.pe, da.nwp, da.manifest) == (db.pe, db.nwp, db.manifest))
        return Result.UNAVAILABLE if Result.UNAVAILABLE in verdicts else Result.ABSTRACT_PHASE_MODEL_ONLY
    except (AttributeError, IndexError, TypeError, ValueError):
        return Result.INVALID
