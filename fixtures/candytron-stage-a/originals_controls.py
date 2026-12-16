"""Refusal controls for the read-only original-input receiver."""
from io import BytesIO
from pathlib import Path
import struct
import sys
import tempfile
import unittest
from zipfile import ZipFile, ZipInfo

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools" / "ci"))
from candytron_stage_a_originals import decode_table, original, pair, tables, unique_object, zip_inventory


def archive(names):
    raw = BytesIO()
    with ZipFile(raw, "w") as z:
        for name in names:
            z.writestr(name, b"example")
    raw.seek(0)
    return ZipFile(raw)


def field(data, width):
    return len(data).to_bytes(width, "little") + data


def shader_record(ident=2, blob=0, root=3):
    return (struct.pack("<I", ident) + field(b"RasterSubdivideCS", 2) + field(b"cs_6_0", 2)
            + struct.pack("<III", blob, root, 0) + field(b"", 2) + struct.pack("<III", 64, 1, 1))


def shader_table(*records):
    return struct.pack("<HI", 1, 1) + field(b"abc", 4) + struct.pack("<I", len(records)) + b"".join(records)


class OriginalInputTests(unittest.TestCase):
    def test_unsafe_duplicate_and_nonregular_members(self):
        for names in (["../stage.zip"], ["/root"], ["source/A", "source/a"]):
            with self.subTest(names=names), archive(names) as z, self.assertRaises(ValueError):
                zip_inventory(z)
        link = ZipInfo("source/link")
        link.create_system = 3
        link.external_attr = 0o120777 << 16
        with archive([link]) as z, self.assertRaisesRegex(ValueError, "nonregular"):
            zip_inventory(z)

    def test_unknown_archive_is_not_decoded(self):
        with tempfile.TemporaryDirectory() as d:
            wrong = Path(d) / "not-original.zip"
            wrong.write_bytes(b"not an admitted ZIP")
            with self.assertRaisesRegex(ValueError, "^original ZIP identity$"):
                original(wrong, 0)

    def test_duplicate_manifest_key(self):
        with self.assertRaisesRegex(ValueError, "duplicate JSON key"):
            unique_object([("role", "A1"), ("role", "A3")])

    def test_shader_table_and_root_from_wire_not_report(self):
        shaders = decode_table(1, shader_table(shader_record()), root=False)
        self.assertEqual(pair(({3: b"root"}, shaders), 2, 3), (b"abc", b"root"))
        with self.assertRaisesRegex(ValueError, "PSO tuple"):
            pair(({4: b"root"}, shaders), 2, 4)

    def test_corrupt_shader_tables_refused(self):
        for payload, count in ((shader_table(shader_record())[:-1], 1),
                               (shader_table(shader_record()) + b"extra", 1),
                               (shader_table(shader_record(blob=1)), 1),
                               (shader_table(shader_record(), shader_record()), 2),
                               (shader_table(shader_record()), 2)):
            with self.subTest(count=count, length=len(payload)), self.assertRaises(ValueError):
                decode_table(count, payload, root=False)

    def test_wrong_package_magic_refused(self):
        with self.assertRaisesRegex(ValueError, "envelope"):
            tables(b"X" * 100)


if __name__ == "__main__":
    unittest.main()
