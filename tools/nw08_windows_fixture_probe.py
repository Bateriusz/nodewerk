"""Dormant existing-file fixture probe for NW-58, not production admission.

Only a trusted harness may authorize a disposable fixture root by independently
recorded volume/directory identity. The leaf is selected relative to that root.
The authority is an in-process contract, not authenticated user input. No
filesystem/namespace mutation or privilege changes, no destination, no UI.
Native Win32/NT ABI, ordinary-token and race evidence still require separate
qualification. A matching before/after observation does not freeze metadata,
mount mappings or the picker namespace. The returned bytes are a memory seal,
not authorization to reopen by path or publish.
"""
from __future__ import annotations

from contextlib import ExitStack
import ctypes as C
from dataclasses import dataclass
import platform
import re
import struct
import sys
from typing import Protocol

from nw08_export_target import is_unambiguous_component
from nw08_source_capture import AdmittedRead, SealedCapture, SourceKey, Stamp, capture_sources


class ProbeError(ValueError):
    """The probe cannot establish its narrow observation."""


@dataclass(frozen=True)
class FixtureRoot:
    """Trusted harness root, recorded independently of the untrusted leaf choice."""

    drive: str
    components: tuple[str, ...]
    volume: int
    directory_id: bytes


@dataclass(frozen=True)
class _Info:
    volume: int
    file_id: bytes
    directory: bool
    regular_disk: bool  # Both ordinary file and directory handles on disk.
    attributes: int
    reparse_tag: int
    delete_pending: bool
    case_sensitive: bool
    links: int
    extent: int
    last_write: int
    changed: int


@dataclass(frozen=True)
class _Volume:
    guid_path: str
    device: str


class _Backend(Protocol):
    def volume(self, drive: str) -> _Volume: ...
    def root(self, path: str) -> int: ...
    def root_name(self, handle: int, nt_device: bool) -> str: ...
    def fs(self, handle: int) -> str: ...
    def child(self, parent: int, name: str, directory: bool) -> int: ...
    def info(self, handle: int, directory: bool) -> _Info: ...
    def exact_entry(self, parent: int, name: str, max_entries: int) -> bytes: ...
    def read(self, handle: int, size: int) -> bytes: ...
    def close(self, handle: int) -> None: ...


_UNSAFE_ATTRIBUTES = 0x40 | 0x400 | 0x1000 | 0x40000 | 0x400000  # Device, reparse, offline or recall.
_DIRECTORY = 0x10
_GUID_ROOT = re.compile(r"\\\\\?\\Volume\{[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}\}\\",
                        re.ASCII | re.IGNORECASE)
_DRIVE = re.compile(r"[A-Z]:\\", re.ASCII | re.IGNORECASE)
_DEVICE = re.compile(r"\\Device\\HarddiskVolume[0-9]+", re.ASCII | re.IGNORECASE)


def _require_info(info: _Info, directory: bool, volume: int) -> None:
    if (not info.regular_disk or not info.volume or info.volume != volume
            or len(info.file_id) != 16 or not any(info.file_id)
            or info.directory != directory or bool(info.attributes & _DIRECTORY) != directory
            or info.attributes & _UNSAFE_ATTRIBUTES or info.reparse_tag or info.delete_pending
            or info.case_sensitive or (not directory and (info.links != 1 or info.extent < 0))):
        raise ProbeError("Handle type, tag, volume or identity did not qualify.")


def _stamp(info: _Info) -> Stamp:
    return Stamp(struct.pack("<Q", info.volume) + info.file_id,
                 struct.pack("<qq", info.last_write, info.changed), info.extent)


class _Reader:
    """Sequential view of a single, already-held native handle."""

    def __init__(self, backend: _Backend, handle: int):
        self._backend, self._handle, self._position = backend, handle, 0

    def tell(self) -> int:
        return self._position

    def read(self, size: int) -> bytes:
        data = self._backend.read(self._handle, size)
        self._position += len(data)
        return data


def _validate(fixture: FixtureRoot, leaf: tuple[str, ...], max_bytes: int,
              max_entries: int) -> tuple[str, ...]:
    if (type(fixture) is not FixtureRoot or type(fixture.drive) is not str
            or not _DRIVE.fullmatch(fixture.drive) or type(fixture.volume) is not int
            or not 0 < fixture.volume < 1 << 64 or type(fixture.directory_id) is not bytes
            or len(fixture.directory_id) != 16 or not any(fixture.directory_id)):
        raise ProbeError("Need an independently identified fixture directory on a literal local drive.")
    # Fixture-resource bounds, not path or export format policy.
    if (type(fixture.components) is not tuple or not fixture.components
            or type(leaf) is not tuple or not leaf or len(fixture.components) + len(leaf) > 32
            or type(max_bytes) is not int or not 0 <= max_bytes <= 1 << 20
            or type(max_entries) is not int or not 0 < max_entries <= 8192):
        raise ProbeError("Invalid fixture path or observation budget.")
    parts = fixture.components + leaf
    for name in parts:
        if (type(name) is not str or len(name) > 255 or not is_unambiguous_component(name)
                or len(name.encode("utf-16-le")) > 510):
            raise ProbeError("Need exact, unambiguous single path components.")
    return parts


def _probe(backend: _Backend, fixture: FixtureRoot, leaf: tuple[str, ...], *,
           max_bytes: int, max_entries: int) -> SealedCapture:
    parts = _validate(fixture, leaf, max_bytes, max_entries)
    drive = fixture.drive
    result = None
    retirement_faults = 0

    def retire(handle: int) -> None:
        # Keep the first fault and attempt every retirement even when one fails.
        nonlocal retirement_faults
        try:
            backend.close(handle)
        except BaseException:
            retirement_faults += 1

    try:
        with ExitStack() as stack:
            mount = backend.volume(drive)
            if not _GUID_ROOT.fullmatch(mount.guid_path) or not _DEVICE.fullmatch(mount.device):
                raise ProbeError("Drive is not a qualified local volume root.")
            root = backend.root(mount.guid_path)
            stack.callback(retire, root)
            root_info = backend.info(root, True)
            volume = fixture.volume
            _require_info(root_info, True, volume)
            # Do not reopen by the mutable drive letter. Compare its mapping
            # sample with the same held GUID root's own NT device name.
            expected_device = mount.device.lower()
            if (backend.root_name(root, False).lower() != mount.guid_path.lower()
                    or backend.root_name(root, True).lower() not in (expected_device, expected_device + "\\")
                    or backend.fs(root) != "NTFS"):
                raise ProbeError("DOS mapping and NTFS volume GUID root did not agree.")
            chain = []
            parent = root
            for index, name in enumerate(parts):
                directory = index < len(parts) - 1
                child = backend.child(parent, name, directory)
                stack.callback(retire, child)
                info = backend.info(child, directory)
                _require_info(info, directory, volume)
                if backend.exact_entry(parent, name, max_entries) != info.file_id:
                    raise ProbeError("Long directory entry did not match the opened child.")
                if index + 1 == len(fixture.components) and info.file_id != fixture.directory_id:
                    raise ProbeError("Opened directory is not the independently authorized fixture root.")
                chain.append((parent, name, child, directory, info))
                parent = child

            def check_chain() -> None:
                if backend.volume(drive) != mount:
                    raise ProbeError("Drive mapping changed during the fixture probe.")
                info_now = backend.info(root, True)
                _require_info(info_now, True, volume)
                if info_now.file_id != root_info.file_id:
                    raise ProbeError("Root identity changed during the fixture probe.")
                for previous, name, handle, directory, original in chain:
                    info_now = backend.info(handle, directory)
                    _require_info(info_now, directory, volume)
                    if (info_now != original
                            or backend.exact_entry(previous, name, max_entries) != original.file_id):
                        raise ProbeError("Opened chain or long entry changed during the fixture probe.")

            check_chain()
            handle, info = chain[-1][2], chain[-1][4]
            key = SourceKey("/".join(leaf[:-1]), leaf[-1], "windows-fixture")
            expected = _stamp(info)

            def observe() -> Stamp:
                current = backend.info(handle, False)
                _require_info(current, False, volume)
                return _stamp(current)

            result = capture_sources(
                [AdmittedRead(key, expected, _Reader(backend, handle), observe)],
                max_bytes=max_bytes, max_reads=1, memory_bytes=max(1, max_bytes),
                max_metadata_bytes=40_000, max_path_parts=32,
            )
            check_chain()
        if retirement_faults:
            raise ProbeError("Fixture handle retirement is unconfirmed.")
        return result
    except BaseException as first:
        if retirement_faults:
            first.add_note(f"Unconfirmed fixture handle retirements: {retirement_faults}.")
        if result is not None:
            try:
                result.close()
            except BaseException:
                first.add_note("Private fixture seal retirement is unconfirmed.")
        raise


def probe_ntfs_fixture(fixture: FixtureRoot, leaf: tuple[str, ...], *,
                       max_bytes: int, max_entries: int) -> SealedCapture:
    """Observe one existing leaf inside a separately identified fixture root.

    The authorized harness supplies FixtureRoot before accepting leaf selectors.
    Never derive its expected identity by looking up the selected leaf's parent.
    """
    _validate(fixture, leaf, max_bytes, max_entries)
    return _probe(_Win32(), fixture, leaf, max_bytes=max_bytes, max_entries=max_entries)


# Handle metadata and NtCreateFile public ABI. All integral fields have fixed
# Windows widths even when the structure declarations are imported in Linux.
_U32, _U16, _LONG, _BOOL, _I64, _U64, _HANDLE = (
    C.c_uint32, C.c_uint16, C.c_int32, C.c_int32, C.c_int64, C.c_uint64, C.c_void_p
)


class _Unicode(C.Structure):
    _fields_ = [("length", _U16), ("max_length", _U16), ("buffer", C.c_void_p)]


class _Object(C.Structure):
    _fields_ = [("length", _U32), ("root", _HANDLE), ("name", C.POINTER(_Unicode)),
                ("attributes", _U32), ("sd", C.c_void_p), ("qos", C.c_void_p)]


class _Iosb(C.Structure):
    _fields_ = [("status_pointer_union", C.c_void_p), ("information", C.c_size_t)]


class _Id(C.Structure):
    _fields_ = [("volume", _U64), ("id", C.c_ubyte * 16)]


class _Tag(C.Structure):
    _fields_ = [("attributes", _U32), ("tag", _U32)]


class _Standard(C.Structure):
    _fields_ = [("allocated", _I64), ("extent", _I64), ("links", _U32),
                ("delete_pending", C.c_ubyte), ("directory", C.c_ubyte)]


class _Basic(C.Structure):
    _fields_ = [("created", _I64), ("accessed", _I64), ("written", _I64),
                ("changed", _I64), ("attributes", _U32)]


# FILE_ID_EXTD_DIR_INFO up to (not including) FileName[1], byte-length UTF-16LE.
_DIRENT = struct.Struct("<II6qIIII16s")
_FILE_OPEN = 1
_OPEN_EXISTING = 3
_READ_DATA = 0x0001  # FILE_LIST_DIRECTORY when applied to a directory.
_TRAVERSE = 0x20
_READ_ATTRIBUTES = 0x80
_SYNCHRONIZE = 0x100000
_SHARE_READ = 1
_SHARE_WRITE = 2
_OPEN_REPARSE_POINT = 0x00200000
_FILE_SYNCHRONOUS_IO_NONALERT = 0x20


def _entries(raw: bytes):
    offset = 0
    while offset + _DIRENT.size <= len(raw):
        fields = _DIRENT.unpack_from(raw, offset)
        next_offset, attributes, length, ident = fields[0], fields[8], fields[9], fields[12]
        start = offset + _DIRENT.size
        end = start + length
        if (not length or length % 2 or end > len(raw)
                or next_offset and (next_offset % 8 or offset + next_offset < end
                                    or offset + next_offset + _DIRENT.size > len(raw))):
            raise ProbeError("Invalid extended directory record bounds.")
        try:
            name = raw[start:end].decode("utf-16-le")
        except UnicodeDecodeError as exc:
            raise ProbeError("Invalid UTF-16 directory name.") from exc
        yield name, attributes, ident
        if next_offset == 0:
            return
        offset += next_offset
    raise ProbeError("Incomplete extended directory record.")


class _Win32:
    def __init__(self):
        if sys.platform != "win32" or platform.machine().upper() != "AMD64" or C.sizeof(_HANDLE) != 8:
            raise ProbeError("Native fixture probe requires Windows x64.")
        try:
            k = C.WinDLL("kernel32.dll", use_last_error=True, winmode=0x800)
            nt = C.WinDLL("ntdll.dll", winmode=0x800)
            for dll, name, restype, args in (
                (k, "GetDriveTypeW", _U32, [C.c_wchar_p]),
                (k, "GetVolumeNameForVolumeMountPointW", _BOOL, [C.c_wchar_p, C.c_wchar_p, _U32]),
                (k, "QueryDosDeviceW", _U32, [C.c_wchar_p, C.c_wchar_p, _U32]),
                (k, "CreateFileW", _HANDLE, [C.c_wchar_p, _U32, _U32, C.c_void_p, _U32, _U32, _HANDLE]),
                (k, "GetFileType", _U32, [_HANDLE]),
                (k, "GetFinalPathNameByHandleW", _U32, [_HANDLE, C.c_wchar_p, _U32, _U32]),
                (k, "GetVolumeInformationByHandleW", _BOOL, [_HANDLE, C.c_wchar_p, _U32, C.c_void_p,
                                                            C.c_void_p, C.c_void_p, C.c_wchar_p, _U32]),
                (k, "GetFileInformationByHandleEx", _BOOL, [_HANDLE, C.c_int, C.c_void_p, _U32]),
                (k, "ReadFile", _BOOL, [_HANDLE, C.c_void_p, _U32, C.POINTER(_U32), C.c_void_p]),
                (k, "CloseHandle", _BOOL, [_HANDLE]),
                (nt, "NtCreateFile", _LONG, [C.POINTER(_HANDLE), _U32, C.POINTER(_Object), C.POINTER(_Iosb),
                                             C.c_void_p, _U32, _U32, _U32, _U32, C.c_void_p, _U32]),
            ):
                function = getattr(dll, name)
                function.restype, function.argtypes = restype, args
                setattr(self, name, function)
        except (AttributeError, OSError) as exc:
            raise ProbeError("A required native fixture API is unavailable.") from exc

    def _checked(self, ok, operation: str) -> None:
        if not ok:
            raise ProbeError(f"{operation} failed (Win32 {C.get_last_error()}).")

    def volume(self, drive: str) -> _Volume:
        name, device = C.create_unicode_buffer(128), C.create_unicode_buffer(4096)
        self._checked(self.QueryDosDeviceW(drive[:2], device, len(device)), "active DOS mapping")
        if not _DEVICE.fullmatch(device.value) or self.GetDriveTypeW(drive) != 3:
            raise ProbeError("Require a fixed local drive.")
        self._checked(self.GetVolumeNameForVolumeMountPointW(drive, name, len(name)), "volume GUID")
        return _Volume(name.value, device.value)

    def root(self, path: str) -> int:
        handle = self.CreateFileW(path, _READ_DATA | _TRAVERSE | _READ_ATTRIBUTES | _SYNCHRONIZE,
                                  _SHARE_READ | _SHARE_WRITE, None, _OPEN_EXISTING,
                                  0x02000000 | _OPEN_REPARSE_POINT, None)  # BACKUP_SEMANTICS for directory opens.
        self._checked(handle not in (None, C.c_void_p(-1).value), "open root directory")
        return handle

    def root_name(self, handle: int, nt_device: bool) -> str:
        value = C.create_unicode_buffer(128)
        # Compare normalized names from the existing handle, not another open.
        n = self.GetFinalPathNameByHandleW(handle, value, len(value), 2 if nt_device else 1)
        self._checked(0 < n < len(value), "normalized volume root")
        return value.value

    def fs(self, handle: int) -> str:
        value = C.create_unicode_buffer(32)
        self._checked(self.GetVolumeInformationByHandleW(
            handle, None, 0, None, None, None, value, len(value)), "volume filesystem")
        return value.value

    def child(self, parent: int, name: str, directory: bool) -> int:
        encoded = name.encode("utf-16-le")
        buf = C.create_string_buffer(encoded + b"\x00\x00")
        value = _Unicode(len(encoded), len(encoded) + 2, C.addressof(buf))
        attrs = _Object(C.sizeof(_Object), parent, C.pointer(value), 0x40, None, None)
        out, iosb = _HANDLE(), _Iosb()
        result = self.NtCreateFile(
            C.byref(out), _READ_DATA | _READ_ATTRIBUTES | _SYNCHRONIZE | (_TRAVERSE if directory else 0),
            C.byref(attrs), C.byref(iosb), None, 0, _SHARE_READ | (_SHARE_WRITE if directory else 0),
            _FILE_OPEN, _OPEN_REPARSE_POINT | _FILE_SYNCHRONOUS_IO_NONALERT, None, 0,
        )
        valid = out.value not in (None, C.c_void_p(-1).value)
        if result != 0 or iosb.information != 1 or not valid:  # NT I/O result FILE_OPENED.
            first = ProbeError(f"Existing relative open unconfirmed (NTSTATUS 0x{result & 0xFFFFFFFF:08X}).")
            if valid:
                try:
                    self.close(out.value)
                except BaseException:
                    first.add_note("Unconfirmed fixture handle retirements: 1.")
            raise first
        return out.value

    def _metadata(self, handle: int, info_class: int, value):
        self._checked(self.GetFileInformationByHandleEx(handle, info_class, C.byref(value),
                                                       C.sizeof(value)), "required handle metadata")
        return value

    def info(self, handle: int, directory: bool) -> _Info:
        if self.GetFileType(handle) != 1:  # FILE_TYPE_DISK
            raise ProbeError("Require a filesystem disk handle.")
        tag = self._metadata(handle, 9, _Tag())
        basic = self._metadata(handle, 0, _Basic())
        standard = self._metadata(handle, 1, _Standard())
        identity = self._metadata(handle, 18, _Id())
        if basic.attributes != tag.attributes or bool(standard.directory) != directory:
            raise ProbeError("Observed handle metadata disagreed on type or attributes.")
        case = self._metadata(handle, 23, _U32()).value if directory else 0
        return _Info(identity.volume, bytes(identity.id), bool(standard.directory), True,
                     tag.attributes, tag.tag, bool(standard.delete_pending), bool(case),
                     standard.links, standard.extent, basic.written, basic.changed)

    def exact_entry(self, parent: int, name: str, max_entries: int) -> bytes:
        remaining, info_class = max_entries, 20  # Restart enumeration for each independent observation.
        while remaining:
            buf = C.create_string_buffer(64 * 1024)
            self._checked(self.GetFileInformationByHandleEx(parent, info_class, buf, len(buf)),
                          "long directory entry")
            info_class = 19
            for observed, attributes, identity in _entries(buf.raw):
                if not remaining:
                    raise ProbeError("Directory observation budget exceeded.")
                remaining -= 1
                if observed == name:
                    if attributes & _UNSAFE_ATTRIBUTES:
                        raise ProbeError("Directory entry reported unsafe attributes.")
                    return identity
        raise ProbeError("Directory observation budget exceeded.")

    def read(self, handle: int, size: int) -> bytes:
        if not 0 < size <= 64 * 1024:
            raise ProbeError("Invalid fixture read size.")
        buf, n = C.create_string_buffer(size), _U32()
        self._checked(self.ReadFile(handle, buf, size, C.byref(n), None), "fixture ReadFile")
        if n.value > size:
            raise ProbeError("Native read exceeded the requested extent.")
        return buf.raw[:n.value]

    def close(self, handle: int) -> None:
        self._checked(self.CloseHandle(handle), "fixture CloseHandle")
