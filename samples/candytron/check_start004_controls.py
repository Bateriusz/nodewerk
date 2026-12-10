"""Portable regressions for the source witness. Run with the Nodewerk source checkout."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import sys

import verify_start004_clock as ref


HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "tools"))


class ClockControls(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cuts = ref.connected_source(HERE / "candytron.nwgraph")

    def test_seek_order_does_not_change_phase(self):
        for i in (2, 0, 1, 2):
            c = self.cuts[i]
            offset = (c.master_end - c.master_start) // 2
            self.assertEqual(c.phase(c.local_start + offset)[1], (32768, 32768, 32771)[i])
            self.assertEqual(c.phase(c.local_start)[1], (0, 1, 1)[i])

    def test_whole_period_static_and_sign_are_distinguishable_before_wrap(self):
        expected = -1670545408  # neutral projected U = -1/8; normalized phase = 1/2
        frozen = ref.ideal_pre_wrap(0)
        self.assertEqual(ref.ideal_pre_wrap(32768), expected)
        self.assertNotEqual(frozen, expected)
        self.assertNotEqual(2 * frozen - expected, expected)
        self.assertEqual((expected + 2**32) % 2**32, expected % 2**32)
        original = ref.ideal_pre_wrap
        with patch.object(ref, "ideal_pre_wrap", lambda phase: original(phase) + 2**32):
            with self.assertRaisesRegex(ValueError, "signed pre-wrap"):
                ref.verify(self.cuts)

    def test_source_controls_reject_wrong_origin_pass_or_donor(self):
        cases = [
            ("candytron.nwgraph", "param local_start 349083", "param local_start 0", "child origins"),
            ("candytron.nwgraph", 'param production "bunt.nwgraph"',
             'param production "start003.nwgraph"', "connected Bunt"),
            ("bunt.nwgraph", "param coordinates camera_position", "param coordinates camera_normal",
             "two-pass donor"),
        ]
        for file, old, new, message in cases:
            with self.subTest(file=file, control=new), tempfile.TemporaryDirectory() as tmp:
                for name in ("candytron.nwgraph", "bunt.nwgraph", "start004.nwgraph"):
                    text = (HERE / name).read_text(encoding="utf-8")
                    if file == name:
                        self.assertEqual(text.count(old), 1)
                        text = text.replace(old, new)
                    (Path(tmp) / name).write_text(text, encoding="utf-8")
                with self.assertRaisesRegex(ValueError, message):
                    ref.connected_source(Path(tmp) / "candytron.nwgraph")

    def test_foreign_source_not_treated_as_original(self):
        with self.assertRaisesRegex(ValueError, "pinned original Git blob"):
            ref.authenticate_project(HERE / "candytron.nwgraph")


if __name__ == "__main__":
    unittest.main()
