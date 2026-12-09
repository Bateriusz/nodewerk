"""Fixture-only join of three Hotel Corridor static observations.

The test driver owns the immutable enrollments/resolver. Neither a candidate
nor a prior Observation is an authority, and there is no IO, producer, or
release/launch admission on this path. Receipt bytes are checked against the
closed typed fixture encoding, not accepted as a general evidence format.
"""
from __future__ import annotations

from dataclasses import astuple, dataclass
from enum import Enum
from hashlib import sha256
import json

import nw05_export

from . import hotel_corridor_arm_verify as static
from . import hotel_corridor_direct_imports as imports
from . import hotel_corridor_prelink_header as prelink


class Status(Enum):
    INVALID = "invalid"
    UNSUPPORTED = "unsupported"
    UNAVAILABLE = "unavailable"
    SYNTHETIC_BUILD_JOIN_ONLY = "synthetic_build_join_only"


@dataclass(frozen=True)
class SyntheticJoin:
    status: Status
    components: tuple[str, ...] = ()

    def __bool__(self):
        raise TypeError("synthetic build evidence is not execution or handoff admission")


@dataclass(frozen=True)
class Anchor:
    """An expected receipt handle, producer and digest enrolled out of band."""

    handle: str
    producer: str
    sha256: str


@dataclass(frozen=True)
class Enrollment:
    pins: static.Pins
    toolchain: str
    final_recipe: str
    header_sha256: str
    reference_origin: str
    reference: Anchor
    compile: Anchor
    final_link: Anchor
    delivery: Anchor


@dataclass(frozen=True)
class Reference:
    key: static.Key
    origin: str
    toolchain: str
    final_recipe: str
    intended: imports.Inventory


@dataclass(frozen=True)
class Compile:
    key: static.Key
    origin: str
    toolchain: str
    final_recipe: str
    sources: tuple[bytes, ...]
    header_read: bytes
    offline_dxil: bytes
    object_bytes: bytes


@dataclass(frozen=True)
class Extent:
    """Final byte extent and supplying object selected by the fixture linker."""

    offset: int
    rva: int
    size: int
    sha256: str
    member_sha256: str


@dataclass(frozen=True)
class FinalLink:
    key: static.Key
    origin: str
    toolchain: str
    final_recipe: str
    compile_receipt_sha256: str
    input_object_sha256: str
    selected_objects: tuple[str, ...]
    pe_sha256: str
    bounds: Extent
    dxil: Extent


@dataclass(frozen=True)
class Delivery:
    key: static.Key
    origin: str
    final_link_receipt_sha256: str
    pe: bytes
    nwp: bytes
    manifest: bytes


@dataclass(frozen=True)
class Receipt:
    handle: str
    producer: str
    record: Reference | Compile | FinalLink | Delivery
    canonical: bytes


def _need(value):
    if not value:
        raise ValueError("invalid synthetic build join input")


def _digest(data):
    return sha256(data).hexdigest()


def _is_digest(value):
    return static._hex(value, 64)


def _token(value):
    return (type(value) is str and 0 < len(value) <= 128
            and all(c.isascii() and (c.isalnum() or c in "-_.:/") for c in value))


def _blob(value):
    # A finite fixture input cap only; this verifier has no release caller.
    _need(type(value) is bytes and 0 < len(value) <= 64 * 1024**2)
    return _digest(value)


def _inventory(i):
    _need(type(i) is imports.Inventory)
    out = []
    text_bytes = symbols = 0
    for table in (i.normal, i.delay):
        if table is None:
            out.append(None)
            continue
        _need(type(table) is tuple and len(table) <= 256)
        rows = []
        for d in table:
            _need(type(d) is imports.Descriptor and type(d.symbols) is tuple and len(d.symbols) <= 4096
                  and type(d.dll) is str and 0 < len(d.dll) <= 1024)
            symbols += len(d.symbols)
            _need(symbols <= 8192)
            text_bytes += len(d.dll)
            for s in d.symbols:
                _need((type(s) is str and 0 < len(s) <= 1024) or (type(s) is int and 0 <= s <= 0xffff))
                text_bytes += len(s) if type(s) is str else 5
                _need(text_bytes <= 131072)
            rows.append((d.dll, d.symbols))
        out.append(rows)
    imports._inventory(i)
    return out


def _extent(x):
    _need(type(x) is Extent and _is_digest(x.sha256) and _is_digest(x.member_sha256)
          and all(type(n) is int and 0 < n < 2**32 for n in (x.offset, x.rva, x.size))
          and x.offset + x.size <= 2**32 and x.rva + x.size <= 2**32)
    return astuple(x)


def canonical_receipt(handle: str, producer: str, record: Reference | Compile | FinalLink | Delivery) -> bytes:
    """Canonical fixture receipt bytes; the verifier still needs an external anchor."""
    _need(_token(handle) and _token(producer) and type(record) in (Reference, Compile, FinalLink, Delivery)
          and static._key(record.key) and _is_digest(record.origin))
    if type(record) in (Reference, Compile, FinalLink):
        _need(_is_digest(record.toolchain) and _is_digest(record.final_recipe))
    if type(record) is Reference:
        kind, payload = "reference", (record.toolchain, record.final_recipe, _inventory(record.intended))
    elif type(record) is Compile:
        _need(type(record.sources) is tuple and len(record.sources) == len(static.SOURCE_BLOBS))
        kind, payload = "compile", (record.toolchain, record.final_recipe, tuple(map(_blob, record.sources)),
                                    _blob(record.header_read), _blob(record.offline_dxil), _blob(record.object_bytes))
    elif type(record) is FinalLink:
        _need(type(record.selected_objects) is tuple and 0 < len(record.selected_objects) <= 1024
              and all(map(_is_digest, (record.pe_sha256, record.compile_receipt_sha256,
                                       record.input_object_sha256, *record.selected_objects))))
        kind, payload = "final-link", (record.toolchain, record.final_recipe,
                                      record.compile_receipt_sha256, record.input_object_sha256,
                                      record.selected_objects, record.pe_sha256,
                                      _extent(record.bounds), _extent(record.dxil))
    else:
        _need(_is_digest(record.final_link_receipt_sha256))
        kind, payload = "delivery", (record.final_link_receipt_sha256,
                                     _blob(record.pe), _blob(record.nwp), _blob(record.manifest))
    return json.dumps(("nw13-e3.2c-fixture-v1", kind, handle, producer, astuple(record.key),
                       record.origin, payload), ensure_ascii=True, separators=(",", ":")).encode("ascii")


def _resolve(anchor, depot, kind, key):
    _need(type(anchor) is Anchor and _token(anchor.handle) and _token(anchor.producer) and _is_digest(anchor.sha256)
          and type(depot) is tuple and len(depot) <= 64)
    # Each depot belongs to the verifier, not the submission. Do not iterate
    # candidate-controlled maps or resolve a handle supplied by the operand.
    _need(all(type(row) is Receipt and _token(row.handle) for row in depot))
    found = [row for row in depot if row.handle == anchor.handle]
    if not found:
        return None
    _need(len(found) == 1)
    row = found[0]
    _need(_token(row.producer) and row.producer == anchor.producer and type(row.record) is kind
          and static._key(row.record.key) and row.record.key == key
          and type(row.canonical) is bytes and len(row.canonical) <= 1024**2
          and _digest(row.canonical) == anchor.sha256
          and canonical_receipt(row.handle, row.producer, row.record) == row.canonical)
    return row.record


@dataclass(frozen=True)
class FixtureVerifier:
    """Trusted fixture registry, not a candidate intake or extensible resolver."""

    enrollments: tuple[Enrollment, ...]
    references: tuple[Receipt, ...]
    compiles: tuple[Receipt, ...]
    final_links: tuple[Receipt, ...]
    deliveries: tuple[Receipt, ...]

    def observe(self, key: static.Key) -> SyntheticJoin:
        try:
            return self._observe(key)
        except (ValueError, KeyError, nw05_export.ExportError):
            return SyntheticJoin(Status.INVALID)

    def _observe(self, key):
        _need(static._key(key) and type(self.enrollments) is tuple and len(self.enrollments) <= 16
              and all(type(x) is Enrollment and type(x.pins) is static.Pins and static._key(x.pins.key)
                      for x in self.enrollments))
        # Equal candidate bytes do not merge two original build origins.
        keys = [x.pins.key for x in self.enrollments]
        _need(len(set(keys)) == len(keys))
        found = [x for x in self.enrollments if x.pins.key == key]
        if not found:
            return SyntheticJoin(Status.UNAVAILABLE)
        e = found[0]
        p = e.pins
        _need(all(map(_is_digest, (e.toolchain, e.final_recipe, e.header_sha256, e.reference_origin,
                                   p.build_origin_sha256, p.pe_sha256, p.nwp_sha256, p.manifest_sha256,
                                   p.nwas_sha256, p.dxil_sha256, p.lowering_sha256))))
        _need(e.reference_origin != p.build_origin_sha256
              and all(peer.pins.build_origin_sha256 != p.build_origin_sha256
                      for peer in self.enrollments if peer.pins.key.slot != key.slot))
        specs = ((e.reference, self.references, Reference), (e.compile, self.compiles, Compile),
                 (e.final_link, self.final_links, FinalLink), (e.delivery, self.deliveries, Delivery))
        ref, comp, link, delivery = (_resolve(a, d, k, key) for a, d, k in specs)
        _need(e.reference.producer not in (e.compile.producer, e.final_link.producer, e.delivery.producer))
        for record in (ref, comp, link):
            if record is not None:
                _need((record.toolchain, record.final_recipe) == (e.toolchain, e.final_recipe))
        if ref is not None:
            _need(ref.origin == e.reference_origin)
        for record in (comp, link, delivery):
            if record is not None:
                _need(record.origin == p.build_origin_sha256)
        if comp is not None:
            _need(_digest(comp.header_read) == e.header_sha256)
        if link is not None:
            _need(link.compile_receipt_sha256 == e.compile.sha256
                  and link.pe_sha256 == p.pe_sha256
                  and link.selected_objects.count(link.input_object_sha256) == 1
                  and link.bounds.member_sha256 == link.dxil.member_sha256 == link.input_object_sha256
                  and link.bounds.size == 408 and link.bounds.sha256 == prelink._BOUNDS
                  and link.dxil.sha256 == p.dxil_sha256)
            static._disjoint([(x.offset, x.offset+x.size) for x in (link.bounds, link.dxil)])
            if comp is not None:
                _need(link.input_object_sha256 == _digest(comp.object_bytes)
                      and link.dxil.size == len(comp.offline_dxil))
        if delivery is not None:
            _need(delivery.final_link_receipt_sha256 == e.final_link.sha256
                  and tuple(map(_digest, (delivery.pe, delivery.nwp, delivery.manifest)))
                  == (p.pe_sha256, p.nwp_sha256, p.manifest_sha256))
        # Replay all available evidence. In particular imports can report
        # UNSUPPORTED when the reference is absent; still check other operands.
        shader = comp.offline_dxil if comp is not None else None
        arm = (static.Arm(key, delivery.origin, delivery.pe, delivery.nwp, delivery.manifest)
               if delivery is not None else None)
        first = static.observe(p, arm, shader)
        header = prelink.observe(
            comp.sources if comp is not None else None,
            prelink.CompilePin(key, p.build_origin_sha256, p.dxil_sha256),
            shader,
            prelink.SubmittedHeader(key, comp.origin, comp.header_read) if comp is not None else None,
        )
        imp = imports.observe(
            imports.LinkPin(key, p.build_origin_sha256, e.toolchain, p.pe_sha256, e.reference.sha256,
                            ref.intended) if ref is not None else None,
            imports.Candidate(key, delivery.origin, e.toolchain, delivery.pe) if delivery is not None else None,
        )
        components = first.status.value, header.status.value, imp.status.value
        if "invalid" in components:
            return SyntheticJoin(Status.INVALID, components)
        if delivery is not None:
            manifest = json.loads(delivery.manifest, object_pairs_hook=static._unique_pairs)
            _need(manifest["film_lowering"]["payload_sha256"] == "sha256:" + e.header_sha256
                  and manifest["film_lowering"]["bounds_count"] == 17)
        if delivery is not None and link is not None:
            # E3.1 validates the manifest's extent shape even without the offline
            # compilation. The selected linked extent is independent evidence
            # of its length and must agree before absence or unsupported wins.
            _need(manifest["film_lowering"]["inline_shader_bytes"] == link.dxil.size)
            # This verifies the actual mapped ranges selected by the independently
            # enrolled fixture receipt, not occurrence of byte fragments by scan.
            end = len(delivery.pe) - nw05_export.EMBED_FOOTER_SIZE - len(delivery.nwp) - len(delivery.manifest)
            sections = static._sections(delivery.pe, end)
            for x in (link.bounds, link.dxil):
                _need(sum(lo <= x.offset and x.offset+x.size <= hi and rva + x.offset-lo == x.rva
                          for lo, hi, rva in sections) == 1
                      and _digest(delivery.pe[x.offset:x.offset+x.size]) == x.sha256)
            if first.rva is not None:
                _need(first.rva == link.dxil.rva)
        if imp.status is imports.Status.UNSUPPORTED:
            return SyntheticJoin(Status.UNSUPPORTED, components)
        if any(record is None for record in (ref, comp, link, delivery)) or "unavailable" in components:
            return SyntheticJoin(Status.UNAVAILABLE, components)
        _need((first.status, header.status, imp.status) == (
            static.Status.PINNED_DXIL_PRESENT_ONLY, prelink.Status.SOURCE_PRELINK_HEADER_MATCH_ONLY,
            imports.Status.DIRECT_IMPORT_DECLARATIONS_MATCH_ONLY))
        return SyntheticJoin(Status.SYNTHETIC_BUILD_JOIN_ONLY, components)
