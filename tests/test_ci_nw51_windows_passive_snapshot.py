"""Mechanical custody checks using a synthetic WinAPI handle provider."""

from dataclasses import FrozenInstanceError, replace
import hashlib
from pathlib import Path
import sys

import pytest


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from ci.nw51_windows_passive_snapshot import (  # noqa: E402
    Capability,
    HandleFacts,
    MAX_MEMBER_BYTES,
    OpenRequest,
    SnapshotRefused,
    SnapshotUnavailable,
    SnapshotUnsupported,
    WindowsPassiveSnapshot,
)


DRIVE = "C:\\"
PARENT = "C:\\Program Files"
OWNER = PARENT + "\\LLVM"
BIN = OWNER + "\\bin"
MEMBER = BIN + "\\clang-cl.exe"
ROUTE = (DRIVE, PARENT, OWNER, BIN, MEMBER)
RELATIVE = ("bin", "clang-cl.exe")
VOLUME = "7" * 16
GUID = "6" * 32
OWNER_ID = f"{3:032x}"
PAYLOAD = b"synthetic immutable file bytes; no Windows access"


class FixtureAPI:
    capabilities = frozenset(Capability)

    def __init__(self):
        self.nodes = {
            path: HandleFacts(path, GUID, path[2:], VOLUME, f"{i:032x}", True, 0x10 if directory else 0x20,
                              1, 0 if directory else len(PAYLOAD), 20, 21, 22, False)
            for i, path in enumerate(ROUTE, 1)
            for directory in (path != MEMBER,)
        }
        self.live = {}
        self.events = []
        self.on_open = None
        self.on_read = None
        self.payload = PAYLOAD
        self.next = 100

    def _open(self, path, request):
        assert request == OpenRequest(directory=path != MEMBER, read_data=path == MEMBER)
        handle = self.next
        self.next += 1
        self.live[handle] = path
        self.events.append(("open", path))
        if self.on_open is not None:
            self.on_open(path)
        return handle

    def open_volume_root(self, drive_root, request):
        assert drive_root == DRIVE and not self.live
        return self._open(drive_root, request)

    def open_relative(self, parent_handle, name, request):
        assert "\\" not in name and "/" not in name
        return self._open(self.live[parent_handle].removesuffix("\\") + "\\" + name, request)

    def facts(self, handle):
        path = self.live[handle]
        self.events.append(("facts", path))
        return self.nodes[path]

    def read(self, handle, count):
        assert self.live[handle] == MEMBER and tuple(self.live.values()) == ROUTE
        assert count == len(PAYLOAD)
        self.events.append(("read", count))
        if self.on_read is not None:
            self.on_read()
        return self.payload

    def close(self, handle):
        self.events.append(("close", self.live.pop(handle)))


def snapshot(api, limit=4096, **kwargs):
    return WindowsPassiveSnapshot(api).snapshot(OWNER, RELATIVE, limit, **kwargs)


def test_snapshot_pins_each_exact_name_with_no_follow_and_reads_same_member_once():
    api = FixtureAPI()
    result = snapshot(api, expected_volume_id=VOLUME, expected_root_file_id=OWNER_ID,
                      expected_volume_guid=GUID)
    assert result.data is PAYLOAD
    assert result.final_path == MEMBER and result.volume_id == VOLUME and result.volume_guid == GUID
    assert result.root_file_id == OWNER_ID and result.file_id == f"{5:032x}"
    assert result.size == len(PAYLOAD) and result.attributes == 0x20
    assert result.sha256 == hashlib.sha256(PAYLOAD).hexdigest()
    assert [item for name, item in api.events if name == "open"] == list(ROUTE)
    assert [item for name, item in api.events if name == "read"] == [len(PAYLOAD)]
    assert [item for name, item in api.events if name == "close"] == list(reversed(ROUTE))
    read_at = api.events.index(("read", len(PAYLOAD)))
    assert [item for name, item in api.events[read_at - len(ROUTE):read_at] if name == "facts"] == list(ROUTE)
    assert [item for name, item in api.events[read_at + 1:read_at + 1 + len(ROUTE)] if name == "facts"] == list(reversed(ROUTE))
    assert not api.live
    with pytest.raises(FrozenInstanceError):
        result.data = b"new"


def test_no_default_even_with_well_formed_paths_and_no_partial_provider_fallback():
    with pytest.raises(SnapshotUnsupported):
        snapshot(None)
    api = FixtureAPI()
    api.capabilities -= {Capability.DENY_WRITE_DELETE_SHARING}
    with pytest.raises(SnapshotUnsupported):
        snapshot(api)
    assert not api.events
    api = FixtureAPI()
    api.open_relative = None
    with pytest.raises(SnapshotUnsupported):
        snapshot(api)
    assert not api.events


@pytest.mark.parametrize("root,relative", [
    ("\\\\server\\share", RELATIVE),
    ("\\\\?\\C:\\LLVM", RELATIVE),
    ("\\??\\C:\\LLVM", RELATIVE),
    ("C:LLVM", RELATIVE),
    ("C:/LLVM", RELATIVE),
    ("C:\\LLVM\\", RELATIVE),
    ("C:\\PROGRA~1\\LLVM", RELATIVE),
    (OWNER, ("..", "other.exe")),
    (OWNER, ("bin\\clang-cl.exe",)),
    (OWNER, ("bin/clang-cl.exe",)),
    (OWNER, ("clang.exe:stream",)),
    (OWNER, ("LPT1.exe",)),
    (OWNER, ("NUL .exe",)),
    (OWNER, ("trailing.",)),
    (OWNER, ("trailing ",)),
    (OWNER, ("sub\x00dir",)),
])
def test_alternate_namespaces_never_reach_provider(root, relative):
    api = FixtureAPI()
    with pytest.raises(SnapshotRefused):
        WindowsPassiveSnapshot(api).snapshot(root, relative, 4096)
    assert not api.events


@pytest.mark.parametrize("changes", [
    {"volume_guid": "4" * 32},
    {"volume_id": "4" * 16},
    {"volume_path": "\\elsewhere\\bin"},
    {"final_path": "D:\\Elsewhere\\bin"},
    {"final_path": "\\\\?\\GLOBALROOT\\Device\\HarddiskVolume2\\bin"},
    {"final_path": BIN.lower()},
    {"file_id": OWNER_ID},
    {"local_disk": False},
    {"delete_pending": True},
    {"attributes": 0x410},
    {"attributes": 0x1010},
    {"links": 2},
])
def test_interior_reparse_remote_volume_alias_and_duplicate_identity_refused_before_read(changes):
    api = FixtureAPI()
    api.nodes[BIN] = replace(api.nodes[BIN], **changes)
    with pytest.raises(SnapshotRefused):
        snapshot(api)
    assert ("open", MEMBER) not in api.events
    assert not any(name == "read" for name, _ in api.events)
    assert not api.live


@pytest.mark.parametrize("changes", [
    {"links": 2}, {"attributes": 0x420}, {"final_path": BIN + "\\another.exe"},
])
def test_direct_member_alias_unavailable_as_passive_bytes(changes):
    api = FixtureAPI()
    api.nodes[MEMBER] = replace(api.nodes[MEMBER], **changes)
    with pytest.raises(SnapshotRefused):
        snapshot(api)
    assert not api.live and not any(name == "read" for name, _ in api.events)


def test_drive_alias_into_the_same_volume_is_not_a_volume_root():
    api = FixtureAPI()
    api.nodes[DRIVE] = replace(api.nodes[DRIVE], volume_path="\\redirected")
    with pytest.raises(SnapshotRefused):
        snapshot(api)
    assert [item for name, item in api.events if name == "open"] == [DRIVE]
    assert not api.live


@pytest.mark.parametrize("identity", [
    {"expected_volume_id": "e" * 16, "expected_root_file_id": OWNER_ID, "expected_volume_guid": GUID},
    {"expected_volume_id": VOLUME, "expected_root_file_id": "e" * 32, "expected_volume_guid": GUID},
    {"expected_volume_id": VOLUME, "expected_root_file_id": OWNER_ID, "expected_volume_guid": "e" * 32},
])
def test_wrong_independently_declared_owner_refused_before_opening_member_tree(identity):
    api = FixtureAPI()
    with pytest.raises(SnapshotRefused, match="independent identity"):
        snapshot(api, **identity)
    assert [item for name, item in api.events if name == "open"] == [DRIVE, PARENT, OWNER]
    assert not api.live


def test_coherent_clone_with_same_serial_and_root_id_is_refused_before_member_descent():
    api = FixtureAPI()
    # Every handle, including the drive root, truthfully agrees on the wrong
    # volume's GUID. Neither within-snapshot consistency nor IDs detect this.
    for path, facts in api.nodes.items():
        api.nodes[path] = replace(facts, volume_guid="d" * 32)
    assert api.nodes[OWNER].volume_id == VOLUME and api.nodes[OWNER].file_id == OWNER_ID
    with pytest.raises(SnapshotRefused, match="independent identity"):
        snapshot(api, expected_volume_id=VOLUME, expected_root_file_id=OWNER_ID, expected_volume_guid=GUID)
    assert [item for name, item in api.events if name == "open"] == [DRIVE, PARENT, OWNER]
    assert not api.live and not any(name == "read" for name, _ in api.events)


@pytest.mark.parametrize("guid", [None, "0" * 32, "F" * 32, "6" * 31, "{66666666-6666-6666-6666-666666666666}"])
def test_incomplete_or_noncanonical_guid_expectation_never_opens_handles(guid):
    api = FixtureAPI()
    with pytest.raises(SnapshotRefused, match="invalid independent"):
        snapshot(api, expected_volume_id=VOLUME, expected_root_file_id=OWNER_ID, expected_volume_guid=guid)
    assert not api.events


def test_parent_replacement_during_child_open_never_reaches_read():
    api = FixtureAPI()

    def replace_parent(path):
        if path == BIN:
            api.nodes[OWNER] = replace(api.nodes[OWNER], file_id="d" * 32)

    api.on_open = replace_parent
    with pytest.raises(SnapshotRefused, match="changed while pinned"):
        snapshot(api)
    assert ("open", MEMBER) not in api.events
    assert not api.live


@pytest.mark.parametrize("path,changes", [
    (PARENT, {"attributes": 0x410}),
    (OWNER, {"file_id": "d" * 32}),
    (BIN, {"volume_guid": "d" * 32}),
    (MEMBER, {"size": len(PAYLOAD) + 1}),
    (MEMBER, {"write_time": 23}),
    (MEMBER, {"change_time": 23}),
    (MEMBER, {"attributes": 0x21}),
])
def test_after_read_member_or_ancestor_change_discards_the_single_buffer(path, changes):
    api = FixtureAPI()
    api.on_read = lambda: api.nodes.update({path: replace(api.nodes[path], **changes)})
    with pytest.raises(SnapshotRefused):
        snapshot(api)
    assert sum(name == "read" for name, _ in api.events) == 1
    assert not api.live


@pytest.mark.parametrize("payload", [bytearray(PAYLOAD), PAYLOAD[:-1], PAYLOAD + b"x"])
def test_read_must_return_only_exact_immutable_complete_bytes(payload):
    api = FixtureAPI()
    api.payload = payload
    with pytest.raises(SnapshotUnavailable):
        snapshot(api)
    assert sum(name == "read" for name, _ in api.events) == 1
    assert not api.live


def test_size_cap_checked_before_read_and_primitive_errors_remain_typed():
    api = FixtureAPI()
    with pytest.raises(SnapshotRefused):
        snapshot(api, MAX_MEMBER_BYTES + 1)
    assert not api.events
    with pytest.raises(SnapshotUnavailable):
        snapshot(api, len(PAYLOAD) - 1)
    assert not any(name == "read" for name, _ in api.events)
    assert not api.live

    def forbidden(*args):
        raise NotImplementedError("native primitive missing")

    api.read = forbidden
    with pytest.raises(SnapshotUnsupported):
        snapshot(api)
    assert not api.live
    api = FixtureAPI()
    del api.nodes[MEMBER]
    original_facts = api.facts

    def absent(handle):
        if api.live[handle] == MEMBER:
            raise FileNotFoundError("unavailable")
        return original_facts(handle)

    api.facts = absent
    with pytest.raises(SnapshotUnavailable):
        snapshot(api)
    assert not api.live
