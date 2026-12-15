"""Portable contract controls only; no native handles or qualified NTFS evidence."""
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

from nw08_source_capture import CaptureError
import nw08_windows_fixture_probe as probe


_DRIVE = "C:\\"
_GUID = r"\\?\Volume{01234567-0123-4567-899a-0123456789ab}" + "\\"
_PARTS = ("Fixture Export", "test.nwgraph")
_DATA = b"nwgraph test witness"


def _metadata(n, directory=False):
    return probe._Info(15, n.to_bytes(16, "little"), directory, True, 16 if directory else 128,
                       0, False, False, 1, 0 if directory else len(_DATA), 500, 699)


class _Fake:
    def __init__(self):
        self.open = set()
        self.closed = []
        self.paths = []
        self.metadata = {1: _metadata(1, True), 3: _metadata(3, True), 4: _metadata(4)}
        self.spelling = {1: {_PARTS[0]: 3}, 3: {_PARTS[1]: 4}}
        self.mount = probe._Volume(_GUID, r"\Device\HarddiskVolume7")
        self.before_read = lambda: None
        self.after_read = lambda: None
        self.content = _DATA
        self.offset = 0
        self.read_calls = 0

    def volume(self, drive):
        assert drive == _DRIVE
        return self.mount

    def root(self, path):
        assert path == self.mount.guid_path
        self.open.add(1)
        return 1

    def root_name(self, handle, nt_device):
        assert handle in self.open
        return (r"\Device\HarddiskVolume7" + "\\") if nt_device else self.mount.guid_path

    def fs(self, handle):
        assert handle in self.open
        return "NTFS"

    def child(self, parent, name, directory):
        assert parent in self.open
        self.paths.append((parent, name, directory))
        handle = 3 if directory else 4  # Mock case-insensitive/alias resolution.
        self.open.add(handle)
        return handle

    def exact_entry(self, parent, name, max_entries):
        assert parent in self.open and max_entries == 100
        return self.metadata[self.spelling[parent][name]].file_id if name in self.spelling[parent] else b""

    def info(self, handle, directory):
        assert handle in self.open
        return self.metadata[handle]

    def read(self, handle, size):
        assert self.open == {1, 3, 4} and handle == 4
        self.before_read()
        self.read_calls += 1
        data = self.content[self.offset:self.offset + size]
        self.offset += len(data)
        self.after_read()
        return data

    def close(self, handle):
        self.open.remove(handle)
        self.closed.append(handle)


_FIXTURE = probe.FixtureRoot(_DRIVE, (_PARTS[0],), 15, (3).to_bytes(16, "little"))


def _run(k, parts=_PARTS, max_bytes=100, fixture=_FIXTURE):
    # Keep expected identity fixed when a test changes the visible root spelling.
    selected = replace(fixture, components=(parts[0],)) if parts[0] != _PARTS[0] else fixture
    return probe._probe(k, selected, parts[1:], max_bytes=max_bytes, max_entries=100)


class TestDormantFixtureProbe(unittest.TestCase):
    def test_exact_bytes_remain_after_all_handles_retire(self):
        fake = _Fake()
        with _run(fake) as sealed:
            self.assertEqual(fake.paths, [(1, _PARTS[0], True), (3, _PARTS[1], False)])
            self.assertEqual(fake.closed, [4, 3, 1])
            self.assertFalse(fake.open)
            key, = sealed.receipts
            receipt = sealed.receipts[key]
            self.assertEqual((key.owner, key.name, key.role), ("", _PARTS[1], "windows-fixture"))
            self.assertEqual(receipt.stamp.identity, (15).to_bytes(8, "little") + fake.metadata[4].file_id)
            self.assertEqual(receipt.sha256, sha256(_DATA).hexdigest())
            self.assertEqual(sealed.read(key, 0, len(_DATA)), _DATA)

    def test_invalid_component_does_not_open_anything(self):
        for bad in ("..", "aux.nwp", "bad:stream", "PARENT~1", "tail ", "x/y", "x\\y", "\ud800"):
            fake = _Fake()
            with self.subTest(bad=bad), self.assertRaises(probe.ProbeError):
                _run(fake, (bad, "t"))
            self.assertEqual(fake.paths, [])
            self.assertEqual(fake.closed, [])
            self.assertFalse(fake.open)

    def test_reparse_tag_or_case_sensitive_directory_stops_before_leaf(self):
        for changes in ({"attributes": 0x410}, {"reparse_tag": 0xA0000003}, {"case_sensitive": True}):
            fake = _Fake()
            fake.metadata[3] = replace(fake.metadata[3], **changes)
            with self.subTest(changes=changes), self.assertRaisesRegex(probe.ProbeError, "did not qualify"):
                _run(fake)
            self.assertEqual(fake.paths, [(1, _PARTS[0], True)])
            self.assertEqual(fake.closed, [3, 1])
            self.assertEqual(fake.read_calls, 0)

    def test_alias_or_wrong_exact_entry_identity_cannot_bind(self):
        for name in ("fixture export", "FIXTURE"):
            fake = _Fake()
            with self.subTest(name=name), self.assertRaisesRegex(probe.ProbeError, "Long directory entry"):
                _run(fake, (name, _PARTS[1]))
            self.assertEqual(fake.closed, [3, 1])
            self.assertEqual(fake.read_calls, 0)
        fake = _Fake()
        fake.spelling[3][_PARTS[1]] = 3
        with self.assertRaisesRegex(probe.ProbeError, "Long directory entry"):
            _run(fake)
        self.assertEqual(fake.closed, [4, 3, 1])
        self.assertEqual(fake.read_calls, 0)

    def test_root_alias_and_leaf_hard_links_rejected(self):
        fake = _Fake()
        fake.mount = replace(fake.mount, device=r"\??\C:\Fixture Export")
        with self.assertRaisesRegex(probe.ProbeError, "volume root"):
            _run(fake)
        self.assertEqual(fake.closed, [])
        fake = _Fake()
        fake.mount = replace(fake.mount, device=r"\Device\HarddiskVolume8")
        with self.assertRaisesRegex(probe.ProbeError, "did not agree"):
            _run(fake)
        self.assertEqual(fake.closed, [1])
        fake = _Fake()
        fake.metadata[4] = replace(fake.metadata[4], links=2)
        with self.assertRaisesRegex(probe.ProbeError, "did not qualify"):
            _run(fake)
        self.assertEqual(fake.closed, [4, 3, 1])
        self.assertEqual(fake.read_calls, 0)

    def test_raced_metadata_and_mount_retire_all_handles(self):
        for fields, pattern in (({"changed": 700}, "stamp changed"), ({"links": 2}, "did not qualify")):
            fake = _Fake()
            fake.after_read = lambda: fake.metadata.update({4: replace(fake.metadata[4], **fields)})
            with self.subTest(fields=fields), self.assertRaisesRegex((CaptureError, probe.ProbeError), pattern):
                _run(fake)
            self.assertEqual(fake.closed, [4, 3, 1])
        fake = _Fake()
        fake.after_read = lambda: setattr(fake, "mount", replace(fake.mount, device=r"\Device\HarddiskVolume9"))
        with self.assertRaisesRegex(probe.ProbeError, "mapping changed"):
            _run(fake)
        self.assertEqual(fake.closed, [4, 3, 1])
        fake = _Fake()
        fake.after_read = lambda: fake.spelling[1].clear()
        with self.assertRaisesRegex(probe.ProbeError, "chain or long entry changed"):
            _run(fake)
        self.assertEqual(fake.closed, [4, 3, 1])

    def test_failed_open_or_short_read_does_not_leave_live_handles(self):
        class Broken(_Fake):
            def child(self, parent, name, directory):
                if not directory:
                    raise probe.ProbeError("existing open failed")
                return super().child(parent, name, directory)

        broken = Broken()
        with self.assertRaisesRegex(probe.ProbeError, "existing open failed"):
            _run(broken)
        self.assertEqual(broken.closed, [3, 1])

        fake = _Fake()
        fake.content = _DATA[:2]
        with self.assertRaisesRegex(CaptureError, "before its admitted extent"):
            _run(fake)
        self.assertEqual(fake.closed, [4, 3, 1])

        fake = _Fake()
        with self.assertRaisesRegex(CaptureError, "byte budget"):
            _run(fake, max_bytes=len(_DATA) - 1)
        self.assertEqual(fake.closed, [4, 3, 1])
        self.assertEqual(fake.read_calls, 0)

    def test_unqualified_platform_and_failed_retirement_return_no_capture(self):
        with patch.object(probe.sys, "platform", "linux"), self.assertRaisesRegex(probe.ProbeError, "Windows x64"):
            probe.probe_ntfs_fixture(_FIXTURE, (_PARTS[1],), max_bytes=100, max_entries=100)

        class CloseFailed(_Fake):
            def close(self, handle):
                if handle == 4:
                    self.closed.append(handle)  # Attempted, not actually closed.
                    raise probe.ProbeError("fixture CloseHandle failed")
                super().close(handle)

        fake = CloseFailed()
        retained = []
        capture = probe.capture_sources

        def record_capture(*args, **kwargs):
            result = capture(*args, **kwargs)
            retained.append(result)
            return result

        with patch.object(probe, "capture_sources", record_capture):
            with self.assertRaisesRegex(probe.ProbeError, "retirement is unconfirmed") as error:
                _run(fake)
        self.assertIn("Unconfirmed fixture handle retirements: 1.", error.exception.__notes__)
        self.assertEqual(fake.closed, [4, 3, 1])
        self.assertEqual(fake.open, {4})
        sealed, = retained
        key, = sealed.receipts
        with self.assertRaisesRegex(CaptureError, "closed"):
            sealed.read(key, 0, 1)

    def test_same_volume_plain_subtree_cannot_impersonate_fixture_root(self):
        fake = _Fake()
        # Directory is present under the exact normal name, untagged and on
        # the same volume; its independent file ID alone must reject it.
        fake.metadata[3] = _metadata(999, True)
        with self.assertRaisesRegex(probe.ProbeError, "not the independently authorized fixture root"):
            _run(fake)
        self.assertEqual(fake.paths, [(1, _PARTS[0], True)])
        self.assertEqual(fake.read_calls, 0)
        self.assertEqual(fake.closed, [3, 1])

    def test_first_binding_or_read_fault_is_not_replaced_by_retirement(self):
        class CloseFailed(_Fake):
            def close(self, handle):
                if handle != 1:
                    self.closed.append(handle)  # Attempted, not actually closed.
                    raise probe.ProbeError("secondary diagnostic with private identifiers")
                super().close(handle)

        fake = CloseFailed()
        fake.content = b"short"
        with self.assertRaisesRegex(CaptureError, "before its admitted extent") as error:
            _run(fake)
        self.assertEqual(fake.closed, [4, 3, 1])
        self.assertEqual(error.exception.__notes__, ["Unconfirmed fixture handle retirements: 2."])
        self.assertEqual(fake.open, {3, 4})

        fake = CloseFailed()
        fake.spelling[1].clear()
        with self.assertRaisesRegex(probe.ProbeError, "Long directory entry") as error:
            _run(fake)
        self.assertEqual(fake.closed, [3, 1])
        self.assertEqual(error.exception.__notes__, ["Unconfirmed fixture handle retirements: 1."])
        self.assertEqual(fake.open, {3})
        self.assertEqual(fake.read_calls, 0)

    def test_directory_record_count_and_utf16_bounds(self):
        encoded = "Edit.nwgraph".encode("utf-16-le")
        attrs, ident = 128, bytes(range(16))
        head = (0, 0, 0, 0, 0, 0, 0, 0, attrs, len(encoded), 0, 0, ident)
        blob = probe._DIRENT.pack(*head) + encoded
        self.assertEqual(list(probe._entries(blob)), [("Edit.nwgraph", attrs, ident)])
        for candidate in (blob[:-1], probe._DIRENT.pack(8, *head[1:]) + encoded,
                          probe._DIRENT.pack(*head[:9], 1, *head[10:]) + encoded):
            with self.assertRaisesRegex(probe.ProbeError, "record bounds"):
                list(probe._entries(candidate))
