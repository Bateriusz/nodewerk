"""Portable NW-58 byte-sealing tests; no native path admission is simulated."""
from dataclasses import replace
from hashlib import sha256
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

from nw08_source_capture import AdmittedRead, CaptureError, SourceKey, Stamp, capture_sources


def admitted(name="entry.nwgraph", data=b"graph", *, owner="", role="graph",
             identity=b"file-1", generation=b"gen-1"):
    stamp = Stamp(identity, generation, len(data))
    return AdmittedRead(SourceKey(owner, name, role), stamp, io.BytesIO(data), lambda: stamp)


def capture(*items, max_bytes=200_000, max_reads=12, memory_bytes=8192,
            max_metadata_bytes=8192, max_path_parts=32):
    return capture_sources(items, max_bytes=max_bytes, max_reads=max_reads,
                           memory_bytes=memory_bytes, max_metadata_bytes=max_metadata_bytes,
                           max_path_parts=max_path_parts)


class TestSourceCapture(unittest.TestCase):
    def test_linked_sources_remain_exact_after_streams_change(self):
        fixture = ROOT / "fixtures/nw08/linked-film"
        payload = {name: (fixture / name).read_bytes() for name in
                   ("sequence.nwgraph", "lens.nwgraph", "tone.song.json")}
        master = admitted("sequence.nwgraph", payload["sequence.nwgraph"], owner="edit",
                          role="master", identity=b"master")
        child = admitted("lens.nwgraph", payload["lens.nwgraph"], owner="edit",
                         role="child", identity=b"child")
        score = admitted("tone.song.json", payload["tone.song.json"], owner="edit",
                         role="score", identity=b"score")
        score = replace(score, expected_sha256=sha256(payload["tone.song.json"]).hexdigest())
        repeated = replace(child, stream=io.BytesIO(payload["lens.nwgraph"]))
        second_role = replace(child, key=replace(child.key, role="child-reference"),
                              stream=io.BytesIO(payload["lens.nwgraph"]))
        other = admitted("lens.nwgraph", b"distinct owner", owner="other", identity=b"other")
        with capture(master, child, score, repeated, second_role, other) as sealed:
            self.assertEqual(len(sealed.receipts), 5)
            self.assertEqual(sealed.receipts[child.key], sealed.receipts[second_role.key])
            self.assertNotEqual(sealed.receipts[child.key], sealed.receipts[other.key])
            for item in (master, child, score):
                self.assertFalse(item.stream.closed)
                item.stream.seek(0)
                item.stream.write(b"\xff" * item.expected.extent)
                data = sealed.read(item.key, 0, item.expected.extent)
                self.assertEqual(data, payload[item.key.name])
                self.assertEqual(sha256(data).hexdigest(), sealed.receipts[item.key].sha256)
                if item.key.role == "score":
                    self.assertIsInstance(json.loads(data), dict)
            with self.assertRaisesRegex(CaptureError, "extent or chunk"):
                sealed.read(master.key, 0, master.expected.extent + 1)
        with self.assertRaisesRegex(CaptureError, "closed"):
            sealed.read(master.key, 0, 1)

    def test_changed_bytes_with_same_stamp_fail_expected_digest(self):
        incoming = admitted(data=b"change")
        expected_hash = sha256(b"before").hexdigest()
        with self.assertRaisesRegex(CaptureError, "expected SHA-256"):
            capture(replace(incoming, expected_sha256=expected_hash))

    def test_conflicting_duplicates_are_not_rebound(self):
        for other, message in (
            (admitted(data=b"other"), "Conflicting bytes"),
            (admitted(identity=b"file-2"), "Conflicting logical"),
            (admitted("ENTRY.nwgraph"), "Conflicting logical path"),
            (admitted("different.nwgraph", b"other"), "Conflicting observations"),
        ):
            with self.subTest(message=message):
                with self.assertRaisesRegex(CaptureError, message):
                    capture(admitted(), other)
        with self.assertRaisesRegex(CaptureError, "Conflicting logical"):
            capture(admitted("sub/file.nwgraph"), admitted("file.nwgraph", owner="sub"))

    def test_unsafe_names_and_file_directory_conflicts(self):
        for name in ("", ".", "../file", "/file", "C:file", r"folder\file", "a//b",
                     "b.", "a /b", "AUX.txt", "ABCD~1.txt", "foo:stream"):
            with self.subTest(name=name), self.assertRaisesRegex(CaptureError, "logical names"):
                capture(admitted(name))
        with self.assertRaisesRegex(CaptureError, "logical names"):
            capture(admitted(owner="../outside"))
        for left, right in (("x", "x/y"), ("x/y", "x"), ("dir/a", "DIR/b")):
            with self.subTest(left=left, right=right), self.assertRaisesRegex(CaptureError, "directory|path spelling"):
                capture(admitted(left), admitted(right, identity=b"other"))

    def test_stamp_position_and_extent_changes(self):
        for mode in ("short", "long", "generation", "identity", "position"):
            src = admitted(data=b"source")
            if mode == "short":
                src = replace(src, stream=io.BytesIO(b"s"))
            elif mode == "long":
                src = replace(src, stream=io.BytesIO(b"sourceplus"))
            elif mode in ("generation", "identity"):
                after = replace(src.expected, **{mode: b"changed"})
                observations = iter((src.expected, after))
                src = replace(src, observe=lambda: next(observations))
            else:
                src.stream.seek(1)
            with self.subTest(mode=mode), self.assertRaisesRegex(CaptureError, "extent|stamp|position"):
                capture(src)

    def test_no_disk_fallback_at_memory_boundary(self):
        first = admitted(data=b"a" * 75_000)
        second = admitted("other.nwgraph", b"x", identity=b"file-2")
        too_large = admitted(data=b"x" * 75_001)
        duplicate = replace(first, stream=io.BytesIO(b"a" * 75_000))
        guard = tempfile.TemporaryDirectory()
        self.addCleanup(guard.cleanup)
        dest = Path(guard.name)
        sentinel = dest / "foreign"
        sentinel.write_bytes(b"untouched")
        before = sentinel.stat()

        with patch.dict(os.environ, {"TMPDIR": str(dest), "TMP": str(dest), "TEMP": str(dest)}), \
                patch.object(tempfile, "tempdir", str(dest)), \
                patch.object(tempfile, "TemporaryFile", side_effect=AssertionError), \
                patch.object(tempfile, "SpooledTemporaryFile", side_effect=AssertionError):
            with self.assertRaisesRegex(CaptureError, "operation-owned storage"):
                capture(too_large, memory_bytes=75_000)
            self.assertEqual(too_large.stream.tell(), 0)
            with capture(first, duplicate, memory_bytes=75_000) as sealed:
                self.assertEqual(sealed.read(first.key, 65_000, 10_000), b"a" * 10_000)
                with self.assertRaisesRegex(CaptureError, "chunk bound"):
                    sealed.read(first.key, 0, 75_000)
            first.stream.seek(0)
            backing = io.BytesIO()
            with patch("nw08_source_capture.io.BytesIO", return_value=backing):
                with self.assertRaisesRegex(CaptureError, "operation-owned storage"):
                    capture(first, second, memory_bytes=75_000)
                self.assertTrue(backing.closed)
                self.assertEqual(second.stream.tell(), 0)

        self.assertEqual(list(dest.iterdir()), [sentinel])
        self.assertEqual(sentinel.read_bytes(), b"untouched")
        self.assertEqual((sentinel.stat().st_dev, sentinel.stat().st_ino), (before.st_dev, before.st_ino))

    def test_interrupted_source_retires_partial_memory(self):
        class Interrupted(io.BytesIO):
            def read(self, size=-1):
                if self.tell() == 0:
                    return super().read(1)
                raise OSError("second read interrupted")

        interrupted = Interrupted(b"123")
        src = admitted(data=b"x" * 4000)
        second = replace(admitted("next.nwp", b"123", identity=b"second"), stream=interrupted)
        memory = io.BytesIO()
        with patch("nw08_source_capture.io.BytesIO", return_value=memory):
            with self.assertRaisesRegex(CaptureError, "Cannot read"):
                capture(src, second)
            self.assertTrue(memory.closed)
            self.assertFalse(src.stream.closed)
            self.assertFalse(interrupted.closed)

    def test_budgets_include_repeat_reads(self):
        with self.assertRaisesRegex(CaptureError, "byte budget"):
            capture(admitted(), admitted(), max_bytes=9)
        with self.assertRaisesRegex(CaptureError, "read budget"):
            capture(admitted(), admitted(), max_reads=1)
        with self.assertRaisesRegex(CaptureError, "empty"):
            capture()

    def test_metadata_budgets_are_checked_before_read_or_storage(self):
        for source, expected, limit in (
            (admitted("x" * 9000, b"x"), "metadata byte", {}),
            (admitted("x/" * 125 + "leaf", b"x"), "depth budget", {}),
            (admitted("é" * 20, b"x"), "metadata byte", {"max_metadata_bytes": 55}),
            (admitted(data=b"x", identity=b"x" * 9000), "metadata byte", {}),
        ):
            with self.subTest(expected=expected), patch(
                "nw08_source_capture.io.BytesIO", side_effect=AssertionError
            ):
                with self.assertRaisesRegex(CaptureError, expected):
                    capture(source, **limit)
                self.assertEqual(source.stream.tell(), 0)
        source = admitted("b/c/child", b"x", owner="a")
        with capture(source, max_path_parts=4) as sealed:
            self.assertEqual(sealed.read(source.key, 0, 1), b"x")
        first, second = admitted(), admitted()
        with self.assertRaisesRegex(CaptureError, "metadata byte"):
            capture(first, second, max_metadata_bytes=50)
        self.assertEqual(second.stream.tell(), 0)

    def test_corrupted_private_memory_cannot_be_sealed(self):
        class CorruptWrite(io.BytesIO):
            def write(self, data):
                return super().write(b"\0" * len(data))

        source = admitted()
        memory = CorruptWrite()
        with patch("nw08_source_capture.io.BytesIO", return_value=memory):
            with self.assertRaisesRegex(CaptureError, "Private capture bytes did not match"):
                capture(source)
        self.assertTrue(memory.closed)
