"""Inactive NW-51 installed-member snapshot custody.

There is deliberately no built-in WinAPI provider, Windows import, or pathname
fallback. A future, separately reviewed native provider must supply the
handle-level primitives below. Portable tests inject only synthetic providers.
Returned bytes describe an observation, not trust, qualification, or tool use.
"""
from __future__ import annotations

from contextlib import ExitStack
from dataclasses import dataclass
from enum import Enum
import hashlib
import re
from typing import Protocol


MAX_MEMBER_BYTES = 256 * 1024 * 1024
_MAX_COMPONENTS = 64
_MAX_PATH_CHARS = 2048
_DIRECTORY = 0x10
_REPARSE = 0x400
# Device, offline, virtual and recall attributes are outside this passive scope.
_FORBIDDEN_ATTRIBUTES = _REPARSE | 0x40 | 0x1000 | 0x10000 | 0x40000 | 0x400000
_COMPONENT = re.compile(r"[A-Za-z0-9._ +()#-]{1,255}")
_RESERVED = re.compile(r"CON|PRN|AUX|NUL|COM[0-9]|LPT[0-9]", re.I | re.ASCII)


class SnapshotUnsupported(NotImplementedError):
    """No reviewed provider can enforce the required Windows primitives."""


class SnapshotUnavailable(OSError):
    """The intended member is missing, unreadable, empty or beyond the cap."""


class SnapshotRefused(ValueError):
    """The declared path or the observed custody failed a strict check."""


class Capability(Enum):
    LOCAL_VOLUME_GUID = "local-volume-guid"
    STABLE_FILE_ID_128 = "stable-file-id-128"
    NORMALIZED_FINAL_PATH = "normalized-final-path"
    ATOMIC_RELATIVE_NO_REPARSE = "atomic-relative-no-reparse"
    LOCAL_OPEN_NO_RECALL = "local-open-no-recall"
    DENY_WRITE_DELETE_SHARING = "deny-write-delete-sharing"
    SAME_HANDLE_BOUNDED_READ = "same-handle-bounded-read"


@dataclass(frozen=True, slots=True)
class OpenRequest:
    directory: bool
    read_data: bool
    existing_only: bool = True
    share_read: bool = True
    share_write: bool = False
    share_delete: bool = False
    no_follow: bool = True
    dont_reparse: bool = True
    local_only: bool = True
    no_recall: bool = True


_OPEN_DIRECTORY = OpenRequest(directory=True, read_data=False)
_OPEN_MEMBER = OpenRequest(directory=False, read_data=True)


@dataclass(frozen=True, slots=True)
class HandleFacts:
    """Required facts from exactly one retained, local disk handle.

    The provider must obtain a normalized DOS final name (not OPENED_NAME), a
    local volume-GUID final name and FILE_ID_INFO, and the live basic/standard
    file facts. Convert GUID and file-ID bytes to lower hexadecimal and split
    the normalized volume-GUID final name into that GUID and its rooted
    `volume_path` suffix. Preserve actual final name spelling and map only a
    genuine extended DOS prefix to a plain drive spelling. A network volume,
    unsupported information class, or ambiguous mapping is not valid facts.
    """

    final_path: str
    volume_guid: str
    volume_path: str
    volume_id: str
    file_id: str
    local_disk: bool
    attributes: int
    links: int
    size: int
    creation_time: int
    write_time: int
    change_time: int
    delete_pending: bool


class WinSnapshotAPI(Protocol):
    """Trusted, separately reviewed code boundary, never supplied by a wire record.

    Only the drive root may be opened by absolute path. Relative opens must
    address exactly one child atomically relative to the live parent HANDLE
    (e.g. RootDirectory + OBJ_DONT_REPARSE and FILE_OPEN_REPARSE_POINT, not
    joining paths then opening them). All handles deny write/delete sharing
    from open through close, including directories. Require proved local
    mapped volume and non-recalling opens before accessing any object, then
    inspect it without following reparse points. Unsupported primitives
    must raise NotImplementedError instead of degrading. Read from offset
    zero on the same live member handle in one bounded snapshot operation.
    """

    capabilities: frozenset[Capability]

    def open_volume_root(self, drive_root: str, request: OpenRequest) -> int: ...

    def open_relative(self, parent_handle: int, name: str, request: OpenRequest) -> int: ...

    def facts(self, handle: int) -> HandleFacts: ...

    def read(self, handle: int, count: int) -> bytes: ...

    def close(self, handle: int) -> None: ...


@dataclass(frozen=True, slots=True)
class MemberSnapshot:
    final_path: str
    volume_id: str
    file_id: str
    data: bytes
    root_file_id: str
    volume_guid: str
    size: int
    attributes: int
    sha256: str


def _hex(value: object, size: int) -> bool:
    return (type(value) is str and len(value) == size and value != "0" * size
            and all(c in "0123456789abcdef" for c in value))


def _safe_component(value: object) -> bool:
    return (
        type(value) is str and _COMPONENT.fullmatch(value) is not None
        and not value.startswith(" ") and not value.endswith((" ", "."))
        and _RESERVED.fullmatch(value.split(".", 1)[0].rstrip(" ")) is None
    )


def _paths(root: str, relative: tuple[str, ...]) -> tuple[str, tuple[str, ...]]:
    if (type(root) is not str or len(root) > _MAX_PATH_CHARS or len(root) < 3
            or re.fullmatch(r"[A-Z]:\\", root[:3]) is None
            or type(relative) is not tuple or not 1 <= len(relative) <= _MAX_COMPONENTS):
        raise SnapshotRefused("invalid declared Windows member path")
    owner = tuple(root[3:].split("\\")) if len(root) > 3 else ()
    components = owner + relative
    if (len(components) > _MAX_COMPONENTS or any(not _safe_component(part) for part in components)
            or 3 + sum(len(part) + 1 for part in components) - 1 > _MAX_PATH_CHARS):
        raise SnapshotRefused("invalid or aliased Windows member component")
    return root[:3], owner


def _inspect(api: WinSnapshotAPI, handle: int, path: str, *, directory: bool) -> HandleFacts:
    facts = api.facts(handle)
    if (
        type(facts) is not HandleFacts or type(facts.final_path) is not str or facts.final_path != path
        or type(facts.volume_path) is not str or facts.volume_path != path[2:]
        or facts.local_disk is not True or facts.delete_pending is not False
        or not _hex(facts.volume_guid, 32) or not _hex(facts.volume_id, 16) or not _hex(facts.file_id, 32)
        or type(facts.attributes) is not int or not 0 <= facts.attributes < 1 << 32
        or bool(facts.attributes & _DIRECTORY) != directory or facts.attributes & _FORBIDDEN_ATTRIBUTES
        or type(facts.links) is not int or facts.links != 1
        or any(type(n) is not int or not 0 <= n < 1 << 63 for n in (
            facts.size, facts.creation_time, facts.write_time, facts.change_time,
        ))
    ):
        raise SnapshotRefused("non-ordinary, ambiguous or non-canonical Windows handle")
    return facts


def _recheck(api: WinSnapshotAPI, handle: int, initial: HandleFacts) -> None:
    current = _inspect(api, handle, initial.final_path, directory=bool(initial.attributes & _DIRECTORY))
    if current != initial:
        raise SnapshotRefused("Windows handle facts changed while pinned")


class WindowsPassiveSnapshot:
    """Observe through injected handle primitives only; none are installed here."""

    def __init__(self, api: WinSnapshotAPI | None = None) -> None:
        self._api = api

    def snapshot(
        self, root: str, relative: tuple[str, ...], max_bytes: int, *,
        expected_volume_id: str | None = None, expected_root_file_id: str | None = None,
        expected_volume_guid: str | None = None,
    ) -> MemberSnapshot:
        """Check the complete independent owner identity before member descent, if supplied."""
        api = self._api
        if api is None:
            raise SnapshotUnsupported("no reviewed Windows snapshot primitive is installed")
        try:
            capabilities = api.capabilities
            methods_available = all(callable(getattr(api, name, None)) for name in (
                "open_volume_root", "open_relative", "facts", "read", "close",
            ))
        except (AttributeError, NotImplementedError):
            raise SnapshotUnsupported("Windows snapshot provider does not declare capabilities") from None
        if (type(capabilities) is not frozenset
                or any(type(item) is not Capability for item in capabilities)
                or capabilities != frozenset(Capability) or not methods_available):
            raise SnapshotUnsupported("required Windows handle guarantees are unavailable")
        if type(max_bytes) is not int or not 1 <= max_bytes <= MAX_MEMBER_BYTES:
            raise SnapshotRefused("invalid Windows snapshot byte bound")
        expected = (expected_volume_id, expected_volume_guid, expected_root_file_id)
        if any(value is not None for value in expected) and (
            not _hex(expected_volume_id, 16) or not _hex(expected_volume_guid, 32)
            or not _hex(expected_root_file_id, 32)
        ):
            raise SnapshotRefused("invalid independent Windows owner identity")
        drive, owner = _paths(root, relative)
        try:
            return self._snapshot(api, drive, owner, relative, max_bytes,
                                  expected_volume_id, expected_root_file_id, expected_volume_guid)
        except (SnapshotRefused, SnapshotUnavailable, SnapshotUnsupported):
            raise
        except NotImplementedError:
            raise SnapshotUnsupported("required Windows handle primitive is unavailable") from None
        except OSError:
            raise SnapshotUnavailable("Windows member snapshot could not be completed") from None

    @staticmethod
    def _snapshot(
        api: WinSnapshotAPI, drive: str, owner: tuple[str, ...], relative: tuple[str, ...],
        max_bytes: int, expected_volume_id: str | None, expected_root_file_id: str | None,
        expected_volume_guid: str | None,
    ) -> MemberSnapshot:
        chain: list[tuple[int, HandleFacts]] = []
        handles: set[int] = set()
        file_ids: set[str] = set()

        with ExitStack() as closer:
            def pin(handle: int, path: str, *, directory: bool) -> HandleFacts:
                if type(handle) is not int or not 0 < handle < (1 << 64) - 1 or handle in handles:
                    raise SnapshotRefused("invalid or duplicated live Windows handle")
                handles.add(handle)
                closer.callback(api.close, handle)
                facts = _inspect(api, handle, path, directory=directory)
                if chain and (facts.volume_guid, facts.volume_id) != (
                    chain[0][1].volume_guid, chain[0][1].volume_id,
                ):
                    raise SnapshotRefused("Windows volume changed within the pinned path")
                if facts.file_id in file_ids:
                    raise SnapshotRefused("duplicate Windows identity within the pinned path")
                file_ids.add(facts.file_id)
                chain.append((handle, facts))
                return facts

            def descend(name: str, *, directory: bool) -> HandleFacts:
                parent, initial = chain[-1]
                _recheck(api, parent, initial)
                path = initial.final_path.removesuffix("\\") + "\\" + name
                handle = api.open_relative(parent, name, _OPEN_DIRECTORY if directory else _OPEN_MEMBER)
                facts = pin(handle, path, directory=directory)
                _recheck(api, parent, initial)
                return facts

            root = pin(api.open_volume_root(drive, _OPEN_DIRECTORY), drive, directory=True)
            for name in owner:
                root = descend(name, directory=True)
            if expected_volume_id is not None and (root.volume_id, root.file_id, root.volume_guid) != (
                expected_volume_id, expected_root_file_id, expected_volume_guid,
            ):
                raise SnapshotRefused("observed Windows owner does not match the independent identity")

            for name in relative[:-1]:
                descend(name, directory=True)
            member = descend(relative[-1], directory=False)
            if not 0 < member.size <= max_bytes:
                raise SnapshotUnavailable("Windows member size is empty or beyond the snapshot bound")

            for handle, facts in chain:
                _recheck(api, handle, facts)
            data = api.read(chain[-1][0], member.size)
            if type(data) is not bytes or len(data) != member.size:
                raise SnapshotUnavailable("Windows snapshot is partial, oversized or mutable")
            for handle, facts in reversed(chain):
                _recheck(api, handle, facts)

            return MemberSnapshot(
                member.final_path, member.volume_id, member.file_id, data, root.file_id,
                member.volume_guid, member.size, member.attributes, hashlib.sha256(data).hexdigest(),
            )
