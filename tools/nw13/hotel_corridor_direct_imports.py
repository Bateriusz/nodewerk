"""Portable static direct imports of an independently identified NW-13 DXR arm.

No file or process I/O. Never returns an E1/E2, loader, dependency-closure or
runtime receipt. The caller authenticates the link and intended inventory
independently of the submitted image; digesting the candidate is not an oracle.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from hashlib import sha256
import struct

import nw05_export
from . import hotel_corridor_arm_verify as arm_verify


class Status(Enum):
    INVALID = "invalid"
    UNSUPPORTED = "unsupported"
    UNAVAILABLE = "unavailable"
    DIRECT_IMPORT_DECLARATIONS_MATCH_ONLY = "direct_import_declarations_match_only"


@dataclass(frozen=True)
class Descriptor:
    dll: str
    symbols: tuple[str | int, ...]  # exact name spelling OR ordinal, in on-disk order


@dataclass(frozen=True)
class Inventory:
    # None = directory absent. An empty tuple = a present, terminated directory.
    normal: tuple[Descriptor, ...] | None
    delay: tuple[Descriptor, ...] | None


@dataclass(frozen=True)
class Candidate:
    key: arm_verify.Key
    build_origin_sha256: str
    toolchain_sha256: str
    pe: bytes  # complete Nodewerk image, including authenticated package footer


@dataclass(frozen=True)
class LinkPin:
    key: arm_verify.Key
    build_origin_sha256: str
    toolchain_sha256: str
    pe_sha256: str
    reference_link_receipt_sha256: str
    intended: Inventory  # separately attested reference-link declarations, not self-derived


@dataclass(frozen=True)
class Observation:
    status: Status
    inventory: Inventory | None = None

    def __bool__(self):
        raise TypeError("direct import declarations are not executable admission")


class _Unsupported(ValueError):
    """Structurally inspected but not completely decoded under the closed dialect."""


def _need(condition):
    if not condition:
        raise ValueError("invalid static direct-import input")


def _word(s):
    return type(s) is str and bool(s) and all(32 <= ord(ch) <= 126 for ch in s)


def _inventory(i):
    _need(type(i) is Inventory)
    for tables in (i.normal, i.delay):
        if tables is None:
            continue
        _need(type(tables) is tuple)
        for t in tables:
            _need(type(t) is Descriptor and _word(t.dll) and type(t.symbols) is tuple)
            _need(all(_word(s) or (type(s) is int and 0 <= s <= 0xffff) for s in t.symbols))


class _Image:
    def __init__(self, linked):
        self.b = linked
        # Same sealed section admission as E3.1: unique raw and VA ownership,
        # explicit header/image bounds, correct alignment, no trailer/pad mapping.
        arm_verify._sections(linked, len(linked))
        nt = self.u32(0x3c)
        opt = nt + 24
        opt_size = self.u16(nt + 20)
        self.directory_count = self.u32(opt + 108)
        self.directory_offset = opt + 112
        _need(8 * self.directory_count <= opt_size - 112)
        self.base = self.u64(opt + 24)
        _need(self.base + self.u32(opt + 56) <= 1 << 64)
        self.sections = []
        for i in range(self.u16(nt + 6)):
            off = opt + opt_size + 40*i
            vs, va, rs, rp = struct.unpack_from("<4I", linked, off+8)
            self.sections.append((va, vs, min(vs, rs), rp, self.u32(off+36)))
        self.ranges = []
        self.names = {}  # valid shared strings, never overlapping a table/handle
        self.unsupported = False

    def u16(self, pos):
        return struct.unpack_from("<H", self.b, pos)[0]

    def u32(self, pos):
        return struct.unpack_from("<I", self.b, pos)[0]

    def u64(self, pos):
        return struct.unpack_from("<Q", self.b, pos)[0]

    def span(self, rva, size, *, virtual=False):
        _need(rva > 0 and size > 0)
        for va, vs, backed, rp, flags in self.sections:
            offset = rva - va
            if 0 <= offset <= (vs if virtual else backed) - size:
                return rp+offset, backed-offset, flags
        raise ValueError("unmapped direct-import span")

    def directory(self, i):
        if i >= self.directory_count:
            return 0, 0
        rva, size = struct.unpack_from("<2I", self.b, self.directory_offset + 8*i)
        _need(bool(rva) == bool(size))
        if rva:
            self.span(rva, size)
        return rva, size

    def claim(self, rva, size):
        self.ranges.append((rva, rva+size))

    def string(self, rva, hint=False):
        key = (rva, hint)
        if key in self.names:
            return self.names[key]
        skip = 2 if hint else 0
        _need(not hint or rva % 2 == 0)
        pos, available, _ = self.span(rva, skip+1)
        end = self.b.find(b"\x00", pos+skip, pos+available)
        _need(end > pos+skip)
        word = self.b[pos+skip:end].decode("ascii")
        _need(_word(word))
        self.claim(rva, end-pos+1)
        self.names[key] = word
        return word

    def table(self, rva):
        _need(rva % 8 == 0)
        pos, available, _ = self.span(rva, 8)
        words = []
        for ofs in range(0, available-7, 8):
            v = self.u64(pos+ofs)
            if not v:
                self.claim(rva, ofs+8)
                return tuple(words)
            words.append(v)
        raise ValueError("missing thunk terminator")

    def symbols(self, words):
        def symbol(x):
            if x >> 63:
                _need(x & 0x7fffffffffff0000 == 0)
                return x & 0xffff
            # PE32+ named lookups have a 31-bit RVA; validate before mapping.
            _need(x < 1 << 31)
            return self.string(x, hint=True)
        return tuple(symbol(x) for x in words)

    def normal(self, fields):
        ilt, stamp, chain, name, iat = fields
        dll = self.string(name)
        self.span(iat, 8)
        _need(iat % 8 == 0)
        if ilt and (ilt != iat or not stamp):
            decl = self.table(ilt)
            syms = self.symbols(decl)
        if not ilt or ilt == iat or stamp or chain not in (0, 0xffffffff):
            # Even when slot interpretation is unknown, the mandatory first
            # address cell has real storage. Do not mask an overlap with a
            # supported sibling's storage. A legal single-table alias is one cell.
            if not ilt or ilt != iat or stamp:
                self.claim(iat, 8)
            self.unsupported = True
            return None
        _need(decl == self.table(iat))
        return Descriptor(dll, syms)

    def delay(self, fields):
        flags, name, handle, iat, intl, bound, unload, stamp = fields
        _need(all((name, handle, iat, intl)))
        _need(flags in (0, 1))
        if flags == 0:
            # Legacy VAs cannot be consumed as modern descriptor RVAs.
            self.unsupported = True
            return None
        dll = self.string(name)
        _need(handle % 8 == 0)
        pos, backed, section_flags = self.span(handle, 8, virtual=True)
        _need(section_flags & 0x80000000 and not any(self.b[pos:pos+max(0,min(backed,8))]))
        self.claim(handle, 8)
        decl = self.table(intl)
        syms = self.symbols(decl)
        self.span(iat, 8)
        _need(iat % 8 == 0)
        if bound:
            self.span(bound, 8)
            _need(bound % 8 == 0)
        if unload:
            _, _, section_flags = self.span(unload, 8)
            _need(unload % 8 == 0 and section_flags & 0x40000000 and not section_flags & 0x80000000)
        if stamp or bound:
            self.claim(iat, 8)
            if bound:
                self.claim(bound, 8)
            if unload:
                self.claim(unload, 8)
            self.unsupported = True
            return None
        addresses = self.table(iat)
        _need(len(addresses) == len(decl))
        for address in addresses:
            _, _, section_flags = self.span(address-self.base, 1)
            _need(section_flags & 0x20000000)
        if unload:
            _need(addresses == self.table(unload))
        return Descriptor(dll, syms)

    def descriptors(self, index, width, visit):
        rva, size = self.directory(index)
        if not rva:
            return None
        pos, _, _ = self.span(rva, size)
        _need(rva % 4 == 0)
        result = []
        for off in range(0, size-width+1, width):
            row = struct.unpack_from("<" + str(width//4) + "I", self.b, pos+off)
            if not any(row):
                self.claim(rva, off+width)
                # Larger-than-descriptor directory spans exist. An opaque tail is
                # outside this verifier's dialect, not a secretly empty table.
                if any(self.b[pos+off+width:pos+size]):
                    self.unsupported = True
                return tuple(result)
            value = visit(row)
            if value is not None:
                result.append(value)
        raise ValueError("missing descriptor terminator")

    def read(self):
        rva, size = self.directory(11)
        if rva:
            self.unsupported = True
            self.claim(rva, size)
        result = Inventory(self.descriptors(1, 20, self.normal), self.descriptors(13, 32, self.delay))
        previous = 0
        for start,end in sorted(self.ranges):
            _need(start >= previous)
            previous = end
        if self.unsupported:
            raise _Unsupported()
        return result


def decode(linked: bytes) -> Inventory:
    """Measurement of sealed, trailer-excluded image bytes; not an authenticated match."""
    _need(type(linked) is bytes)
    return _Image(linked).read()


def observe(pin: LinkPin | None, arm: Candidate | None) -> Observation:
    """The trusted caller, not this decoder, verifies custody of the external pin."""
    try:
        if pin is not None:
            _need(type(pin) is LinkPin and arm_verify._key(pin.key))
            _need(all(arm_verify._hex(x, 64) for x in (pin.build_origin_sha256, pin.toolchain_sha256,
                      pin.pe_sha256, pin.reference_link_receipt_sha256)))
            _inventory(pin.intended)
        if arm is None:
            return Observation(Status.UNAVAILABLE)
        _need(type(arm) is Candidate and arm_verify._key(arm.key) and type(arm.pe) is bytes)
        _need(all(arm_verify._hex(x, 64) for x in (arm.build_origin_sha256, arm.toolchain_sha256)))
        if pin is not None:
            _need((pin.key, pin.build_origin_sha256, pin.toolchain_sha256, pin.pe_sha256)
                  == (arm.key, arm.build_origin_sha256, arm.toolchain_sha256, sha256(arm.pe).hexdigest()))
        package, manifest = nw05_export.extract_embedded_package(arm.pe)
        # Reuse E3.1's intrinsic original-48x27 source/section/manifest checks;
        # its missing independent shader is NOT needed and is never admitted here.
        intrinsic = arm_verify.observe(None, arm_verify.Arm(arm.key, arm.build_origin_sha256,
                                      arm.pe, package, manifest), None)
        _need(intrinsic.status is arm_verify.Status.UNAVAILABLE)
        end = len(arm.pe) - nw05_export.EMBED_FOOTER_SIZE - len(package) - len(manifest)
        actual = decode(arm.pe[:end])
        if pin is None:
            return Observation(Status.UNAVAILABLE)
        _need(actual == pin.intended)
        return Observation(Status.DIRECT_IMPORT_DECLARATIONS_MATCH_ONLY, actual)
    except _Unsupported:
        return Observation(Status.UNSUPPORTED)
    except (ValueError, nw05_export.ExportError, struct.error, RecursionError):
        return Observation(Status.INVALID)
