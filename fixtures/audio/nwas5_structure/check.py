"""Run the detached NWAS5 proposal oracle against neutral wire fixtures.

Run from the repository root with:
    python -B fixtures/audio/nwas5_structure/check.py
These fixtures are not admitted by the ordinary audio reader.
"""

from pathlib import Path
from struct import pack, pack_into
import sys
import unittest

from validator import valid_fixture


def fixture():
    # Two instruments, staggered notes, one old gain curve, and separate
    # cutoff lanes. Tick 12 is deliberately shared by two different lanes.
    return bytes.fromhex(
        "4e574153050000003000000000000000"
        "020000000200000001000000030000000200000003000000"
        "0000000001000000f4010000000000000000000000000000e803000000000000c800000000000000"
        "0100000002000000f4010000f40100000000000000000000e803000000000000a00f000000000000"
        "000000000000000030000000a0860100e80300000000000000000000"
        "0d000000000000000100000080841e00e80300000100000002000000"
        "02000000020000000000000000000000e8030000300000000000000000000000"
        "000000000000000002000000010000000200000001000000"
        "0000000000000000140000000c00000000000000007701000c00000000000000a00f0000"
    )


# Fixed byte offsets in the independent hex fixture, not computed by the oracle.
GAIN = 176
LANES = 208
KEYS = 232


def changed(original, offset, value, kind="I"):
    data = bytearray(original)
    pack_into("<" + kind, data, offset, value)
    return bytes(data)


class StructureTest(unittest.TestCase):
    def setUp(self):
        self.payload = fixture()
        self.assertEqual(len(self.payload), 268)
        self.assertTrue(valid_fixture(self.payload, max_bytes=len(self.payload)))

    def test_explicit_size_limit(self):
        self.assertFalse(valid_fixture(self.payload, max_bytes=len(self.payload) - 1))
        self.assertTrue(valid_fixture(self.payload, max_bytes=len(self.payload) + 1))
        for cap in (0, -1, True, 268.0):
            self.assertFalse(valid_fixture(self.payload, max_bytes=cap))
        self.assertFalse(valid_fixture(bytearray(self.payload), max_bytes=268))

    def test_accept_zero_gain_table_and_inclusive_field_limits(self):
        no_gain = changed(self.payload[:GAIN] + self.payload[LANES:], 24, 0)
        self.assertTrue(valid_fixture(no_gain, max_bytes=len(no_gain)))
        duration = (1 << 53) - 1
        wide = changed(changed(self.payload, 8, duration, "Q"), KEYS + 12, duration - 1, "Q")
        self.assertTrue(valid_fixture(wide, max_bytes=len(wide)))

    def test_header_counts_and_offsets(self):
        for label, offset, value, kind in (
            ("magic", 0, 0, "I"),
            ("version", 4, 3, "I"),
            ("zero duration", 8, 0, "Q"),
            ("duration exceeds exact tick domain", 8, 1 << 53, "Q"),
            ("uint64 maximum duration", 8, (1 << 64) - 1, "Q"),
            ("zero notes", 16, 0, "I"),
            ("zero instruments", 20, 0, "I"),
            ("zero buses", 28, 0, "I"),
            ("gain curve exceeds bus count", 24, 4, "I"),
            ("zero lanes", 32, 0, "I"),
            ("more lanes than instruments", 32, 3, "I"),
            ("fewer keys than lanes", 36, 1, "I"),
            ("uint32 maximum notes", 16, 0xFFFFFFFF, "I"),
            ("uint32 maximum instruments", 20, 0xFFFFFFFF, "I"),
            ("uint32 maximum lanes", 32, 0xFFFFFFFF, "I"),
            ("uint32 maximum keys", 36, 0xFFFFFFFF, "I"),
        ):
            with self.subTest(label=label):
                malformed = changed(self.payload, offset, value, kind)
                self.assertFalse(valid_fixture(malformed, max_bytes=len(malformed)))
        # Bus count is an ID domain, not a collection to allocate.
        sparse = changed(self.payload, 28, 0xFFFFFFFF)
        self.assertTrue(valid_fixture(sparse, max_bytes=len(sparse)))

    def test_legacy_tables(self):
        for label, offset, value, kind in (
            ("bad waveform", 40, 5, "I"),
            ("invalid negative pan", 52, -1001, "i"),
            ("bad filter type", 76, 1, "I"),
            ("note start at duration", 120, 48, "Q"),
            ("zero note length", 128, 0, "I"),
            ("note extends past score", 128, 49, "I"),
            ("invalid note owner", 140, 2, "I"),
            ("invalid note bus", 172, 3, "I"),
            ("bad gain bus", GAIN, 3, "I"),
            ("gain count eats cutoff tail", GAIN + 4, 3, "I"),
            ("uint32 maximum gain count", GAIN + 4, 0xFFFFFFFF, "I"),
            ("gain key past duration", GAIN + 20, 49, "Q"),
        ):
            with self.subTest(label=label):
                malformed = changed(self.payload, offset, value, kind)
                self.assertFalse(valid_fixture(malformed, max_bytes=len(malformed)))

    def test_cutoff_partition_and_keys(self):
        for label, offset, value, kind in (
            ("bad owner", LANES, 2, "I"),
            ("duplicate owner", LANES + 12, 0, "I"),
            ("noncanonical owner order", LANES, 1, "I"),
            ("first span does not begin at zero", LANES + 4, 1, "I"),
            ("overlap", LANES + 16, 1, "I"),
            ("gap", LANES + 16, 3, "I"),
            ("empty span", LANES + 20, 0, "I"),
            ("unowned trailing key", LANES + 8, 1, "I"),
            ("span exceeds key count", LANES + 8, 4, "I"),
            ("uint32 maximum span", LANES + 8, 0xFFFFFFFF, "I"),
            ("duplicate tick in one lane", KEYS + 12, 0, "Q"),
            ("tick at exclusive end", KEYS + 12, 48, "Q"),
            ("uint64 maximum tick", KEYS + 12, (1 << 64) - 1, "Q"),
            ("cutoff below minimum", KEYS + 8, 19, "I"),
            ("cutoff above maximum", KEYS + 20, 96_001, "I"),
        ):
            with self.subTest(label=label):
                malformed = changed(self.payload, offset, value, kind)
                self.assertFalse(valid_fixture(malformed, max_bytes=len(malformed)))
        # Ordinary key order is per lane, not global.
        out_of_order = changed(changed(self.payload, KEYS, 13, "Q"), KEYS + 12, 12, "Q")
        self.assertFalse(valid_fixture(out_of_order, max_bytes=len(out_of_order)))

    def test_all_prefixes_and_trailing_bytes(self):
        for size in range(len(self.payload)):
            with self.subTest(prefix=size):
                self.assertFalse(valid_fixture(self.payload[:size], max_bytes=len(self.payload)))
        with_suffix = self.payload + b"\0"
        self.assertFalse(valid_fixture(with_suffix, max_bytes=len(with_suffix)))

    def test_stock_reader_isolation(self):
        sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "tools"))
        import audio_song

        with self.assertRaisesRegex(ValueError, "^unsupported NWAS version$"):
            audio_song.decode_song(self.payload)

        # Standalone synthetic compatibility controls for all existing wire versions.
        v1 = pack("<4sIQIQIII", b"NWAS", 1, 48, 1, 0, 48, 100_000, 1000)
        v2 = (pack("<4sIQIII", b"NWAS", 2, 48, 1, 1, 0)
              + self.payload[40:80] + pack("<QIIIHBB", 0, 48, 100_000, 1000, 0, 0, 0))
        v3 = pack("<4sIQIIII", b"NWAS", 3, 48, 2, 2, 1, 3) + self.payload[40:LANES]
        v4 = (pack("<4sIQ4s9IHH", b"NWAS", 4, 1, b"NWAB", 1, 48_000, 1, 960, 240, 48, 1, 2, 2, 65, 200)
              + bytes(2 + 2 * 6))
        for version, legacy in enumerate((v1, v2, v3, v4), 1):
            with self.subTest(legacy=version):
                self.assertEqual(audio_song.decode_song(legacy)["version"], version)
                self.assertFalse(valid_fixture(legacy, max_bytes=len(legacy)))


if __name__ == "__main__":
    unittest.main(verbosity=2)
