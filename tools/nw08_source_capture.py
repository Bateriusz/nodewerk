"""Dormant NW-58 source-byte capture, downstream of native handle admission.

Supply a seek-position-zero binary reader and a stamp observer bound to its
same, already-open handle. This module never opens an origin path, closes
the caller's handle, authenticates the adapter or confers confinement. The
native adapter must establish confinement and stable bytes, and later recheck
the live origin. Matching stamps alone cannot rule out every concurrent
change. Do not wire this into Studio before that boundary is reviewed.

The single-owner snapshot exposes receipts and bounded read-only byte slices
from private memory, never the original stream, mutable storage or a
publication path. Future parsers/staging must consume these bytes only.
"""
from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
import hashlib
import io
from types import MappingProxyType
from typing import BinaryIO

from nw08_export_target import is_unambiguous_component


_CHUNK = 64 * 1024


class CaptureError(ValueError):
    """No complete sealed snapshot was created or a sealed read failed."""


@dataclass(frozen=True)
class SourceKey:
    """Owner relative to the project root (empty for root), then name and role."""

    owner: str
    name: str
    role: str


@dataclass(frozen=True)
class Stamp:
    """Opaque handle identity, change observation, and exact extent in bytes."""

    identity: bytes
    generation: bytes
    extent: int


@dataclass(frozen=True)
class AdmittedRead:
    key: SourceKey
    expected: Stamp
    stream: BinaryIO
    observe: Callable[[], Stamp]
    expected_sha256: str | None = None  # If independently supplied by the owning source.


@dataclass(frozen=True)
class Receipt:
    stamp: Stamp
    sha256: str


@dataclass(frozen=True)
class _Range:
    offset: int
    receipt: Receipt


@dataclass
class _LogicalNode:
    spelling: str
    children: dict[str, _LogicalNode] = field(default_factory=dict)
    binding: tuple[str, str, _Range] | None = None


def _integer(value: int, lower: int, field: str) -> None:
    if type(value) is not int or value < lower:
        raise CaptureError(f"Invalid {field}.")


def _metadata_size(source: AdmittedRead, remaining: int) -> int:
    text = (source.key.owner, source.key.name, source.key.role)
    if not all(type(value) is str for value in text):
        raise CaptureError("Require text owner, name and role.")
    fixed = len(source.expected.identity) + len(source.expected.generation)
    if source.expected_sha256 is not None:
        fixed += len(source.expected_sha256)
    # Check before encode or split: UTF-8 needs at least one byte per codepoint.
    if fixed + sum(map(len, text)) > remaining:
        raise CaptureError("Capture metadata byte budget exceeded.")
    try:
        size = fixed + sum(len(value.encode("utf-8")) for value in text)
    except UnicodeEncodeError as exc:
        raise CaptureError("Require UTF-8 logical source metadata.") from exc
    if size > remaining:
        raise CaptureError("Capture metadata byte budget exceeded.")
    return size


def _logical(key: SourceKey, max_path_parts: int) -> tuple[str, ...]:
    depth = key.name.count("/") + 1
    if key.owner:
        depth += key.owner.count("/") + 1
    if depth > max_path_parts:
        raise CaptureError("Logical source depth budget exceeded.")
    if not key.role or key.role != key.role.strip() or not key.role.isprintable():
        raise CaptureError("Require an explicit printable role.")
    parts = (*(key.owner.split("/") if key.owner else ()), *key.name.split("/"))
    if not all(is_unambiguous_component(part) for part in parts):
        raise CaptureError("Require unambiguous owner-relative logical names.")
    return parts


def _binding(root: _LogicalNode, spelling: tuple[str, ...]) -> _LogicalNode:
    # Each component needs one lookup, including long, deeply nested paths.
    node = root
    for part in spelling:
        if node.binding is not None:
            raise CaptureError("Logical source file conflicts with a directory.")
        folded = part.casefold()
        child = node.children.get(folded)
        if child is None:
            child = _LogicalNode(part)
            node.children[folded] = child
        elif child.spelling != part:
            raise CaptureError("Conflicting logical path spelling.")
        node = child
    if node.children:
        raise CaptureError("Logical source file conflicts with a directory.")
    return node


def _bytes(stream: BinaryIO, size: int) -> bytes:
    data = stream.read(size)
    if type(data) is not bytes or len(data) > size:
        raise CaptureError("Source reader did not return bounded binary bytes.")
    return data


def _read_memory(memory: BinaryIO, offset: int, size: int) -> bytes:
    memory.seek(offset)
    data = memory.read(size)
    if type(data) is not bytes or len(data) != size:
        raise CaptureError("Private capture storage returned a short or invalid read.")
    return data


class SealedCapture:
    """Context-managed, single-owner snapshot; close retires private storage."""

    def __init__(self, memory: BinaryIO, ranges: dict[SourceKey, _Range]) -> None:
        self._memory = memory
        self._ranges = MappingProxyType(ranges)

    @property
    def receipts(self) -> Mapping[SourceKey, Receipt]:
        return MappingProxyType({key: value.receipt for key, value in self._ranges.items()})

    def read(self, key: SourceKey, offset: int, size: int) -> bytes:
        """Read a bounded slice of the exact captured bytes, not of a live origin."""
        _integer(offset, 0, "capture offset")
        _integer(size, 0, "capture read size")
        if self._memory.closed:
            raise CaptureError("Capture is closed.")
        entry = self._ranges[key]
        if size > _CHUNK or offset + size > entry.receipt.stamp.extent:
            raise CaptureError("Read outside capture extent or chunk bound.")
        try:
            return _read_memory(self._memory, entry.offset + offset, size)
        except OSError as exc:
            raise CaptureError("Cannot read private capture storage.") from exc

    def close(self) -> None:
        self._memory.close()

    def __enter__(self) -> SealedCapture:
        if self._memory.closed:
            raise CaptureError("Capture is closed.")
        return self

    def __exit__(self, *_: object) -> None:
        self.close()


def capture_sources(sources: Iterable[AdmittedRead], *, max_bytes: int,
                    max_reads: int, memory_bytes: int, max_metadata_bytes: int,
                    max_path_parts: int) -> SealedCapture:
    """Capture a whole closure or return nothing and retire private memory.

    Budgets count all reads and input extents/metadata, including repeat
    reads. The memory ceiling counts unique retained payload bytes, not
    interpreter memory. There is deliberately no filesystem fallback.
    This is not a permanent export size limit: larger captures must wait
    for a reviewed operation-owned storage capability. Caller handles stay open.
    Durability and native admission are not supplied by this contract.
    A missing expected SHA-256 means the receipt only identifies observed
    bytes; it does not independently authenticate the provider or content.
    """
    _integer(max_bytes, 0, "byte budget")
    _integer(max_reads, 1, "read budget")
    _integer(memory_bytes, 1, "memory payload budget")
    _integer(max_metadata_bytes, 1, "metadata byte budget")
    _integer(max_path_parts, 1, "logical source depth budget")
    ranges: dict[SourceKey, _Range] = {}
    logical = _LogicalNode("")
    unique: list[_Range] = []
    identities: dict[bytes, Receipt] = {}
    used = metadata = stored = 0
    memory: BinaryIO | None = None
    try:
        for index, source in enumerate(sources):
            if index >= max_reads:
                raise CaptureError("Capture read budget exceeded.")
            key, stamp = source.key, source.expected
            _integer(stamp.extent, 0, "source extent")
            if (type(stamp.identity) is not bytes or not stamp.identity
                    or type(stamp.generation) is not bytes or not stamp.generation):
                raise CaptureError("Source identity and change observation are required.")
            expected_hash = source.expected_sha256
            if expected_hash is not None and (
                type(expected_hash) is not str or len(expected_hash) != 64
                or any(char not in "0123456789abcdef" for char in expected_hash)
            ):
                raise CaptureError("Require a canonical SHA-256 expectation.")
            metadata += _metadata_size(source, max_metadata_bytes - metadata)
            used += stamp.extent
            if used > max_bytes:
                raise CaptureError("Capture byte budget exceeded.")
            node = _binding(logical, _logical(key, max_path_parts))
            prior = node.binding
            if prior is not None:
                owner, name, entry = prior
                if (owner, name) != (key.owner, key.name) or entry.receipt.stamp != stamp:
                    raise CaptureError("Conflicting logical source binding.")
                start = entry.offset
            else:
                if stored + stamp.extent > memory_bytes:
                    raise CaptureError("Capture needs operation-owned storage; memory payload budget exceeded.")
                start = stored
            if memory is None:
                memory = io.BytesIO()
            if prior is None:
                memory.seek(start)

            if source.stream.tell() != 0 or source.observe() != stamp:
                raise CaptureError("Source did not match its admitted position or stamp.")
            dig = hashlib.sha256()
            count = 0
            while count < stamp.extent:
                chunk = _bytes(source.stream, min(_CHUNK, stamp.extent - count))
                if not chunk:
                    raise CaptureError("Source ended before its admitted extent.")
                if prior is None:
                    if memory.write(chunk) != len(chunk):
                        raise CaptureError("Private capture storage returned a short write.")
                elif _read_memory(memory, start + count, len(chunk)) != chunk:
                    raise CaptureError("Conflicting bytes for a repeated logical source.")
                dig.update(chunk)
                count += len(chunk)
            if _bytes(source.stream, 1) or source.observe() != stamp:
                raise CaptureError("Source extent or stamp changed during capture.")
            receipt = Receipt(stamp, dig.hexdigest())
            if expected_hash is not None and receipt.sha256 != expected_hash:
                raise CaptureError("Captured bytes did not match the expected SHA-256.")
            previous = identities.get(stamp.identity)
            if previous is not None and previous != receipt:
                raise CaptureError("Conflicting observations for one source identity.")
            if prior is None:
                entry = _Range(start, receipt)
                node.binding = key.owner, key.name, entry
                unique.append(entry)
                stored += count
            else:
                entry = prior[2]
            identities[stamp.identity] = receipt
            ranges[key] = entry
        if memory is None:
            raise CaptureError("Cannot seal an empty source closure.")
        # Re-read each unique range after the complete staging write. The
        # receipt binds the private storage the parser will actually consume.
        if memory.seek(0, 2) != stored:
            raise CaptureError("Private capture extent did not match the staged extent.")
        for entry in unique:
            dig = hashlib.sha256()
            extent = entry.receipt.stamp.extent
            for offset in range(0, extent, _CHUNK):
                dig.update(_read_memory(memory, entry.offset + offset, min(_CHUNK, extent - offset)))
            if dig.hexdigest() != entry.receipt.sha256:
                raise CaptureError("Private capture bytes did not match the source.")
        return SealedCapture(memory, ranges)
    except BaseException as exc:
        try:
            if memory is not None:
                memory.close()
        except OSError:
            # Preserve the first failure if retirement also fails.
            exc.add_note("Private capture storage did not close cleanly.")
        if isinstance(exc, OSError):
            raise CaptureError("Cannot read the source or private capture storage.") from exc
        raise
