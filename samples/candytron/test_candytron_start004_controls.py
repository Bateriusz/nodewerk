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
            ("candytron.nwgraph", "param local_start 349083\n  input previous clip_07.out",
             "param local_start 0\n  input previous clip_07.out", "child origins"),
            ("candytron.nwgraph", 'param production "bunt.nwgraph"',
             'param production "start003.nwgraph"', "connected Bunt"),
            ("bunt.nwgraph", "param coordinates camera_position", "param coordinates camera_normal",
             "Bunt donor: canonical source mismatch"),
            # Same valid pass and recipe shapes as the accepted donor.
            ("bunt.nwgraph", "param uv_scale 0.500274658203125 ", "param uv_scale 0.5 ",
             "Bunt donor: canonical source mismatch"),
            ("bunt.nwgraph", "[6,5,8,0]", "[7,5,8,0]", "Bunt donor: canonical source mismatch"),
            # One valid interior Spline 11 RGB key: entry/last and the three
            # old midpoint observations alone cannot distinguish this edit.
            ("start004.nwgraph", r'5961,\"value_q16\":[-65024,-65024,-65280]',
             r'5961,\"value_q16\":[-64768,-65024,-65280]', "start004 live child: canonical source mismatch"),
        ]
        for file, old, new, message in cases:
            with self.subTest(file=file, control=new), tempfile.TemporaryDirectory() as tmp:
                for name in ("candytron.nwgraph", "bunt.nwgraph", "start004.nwgraph"):
                    text = (HERE / name).read_text(encoding="utf-8")
                    if file == name:
                        self.assertEqual(text.count(old), 1)
                        text = text.replace(old, new)
                    (Path(tmp) / name).write_text(text, encoding="utf-8")
                if file == "bunt.nwgraph":
                    import nw03_compiler as compiler
                    import nw06_raster as raster
                    # These are genuine admissible donors, not malformed files.
                    scene = raster.read(compiler.load_graph(Path(tmp) / file))
                    self.assertEqual(len(scene.passes), 2)
                with self.assertRaisesRegex(ValueError, message):
                    ref.connected_source(Path(tmp) / "candytron.nwgraph")

    def test_line_ending_contract_for_both_pinned_inputs(self):
        for name, digest in (("bunt.nwgraph", ref.BUNT_SOURCE_SHA256),
                             ("start004.nwgraph", ref.START004_SOURCE_SHA256)):
            # Fixtures may themselves be a uniform CRLF Windows checkout.
            canonical = (HERE / name).read_bytes().replace(b"\r\n", b"\n")
            with self.subTest(name=name), tempfile.TemporaryDirectory() as tmp:
                target = Path(tmp) / name
                for accepted in (canonical, canonical.replace(b"\n", b"\r\n")):
                    target.write_bytes(accepted)
                    self.assertIsNotNone(ref.pinned_graph(target, digest, name))
                for wrong, error in ((canonical.replace(b"\n", b"\r\n", 1), "line endings"),
                                     (canonical.replace(b"\n", b"\r", 1), "line endings"),
                                     (b"\xef\xbb\xbf" + canonical, "canonical source mismatch"),
                                     (canonical + b" ", "canonical source mismatch")):
                    target.write_bytes(wrong)
                    with self.assertRaisesRegex(ValueError, error):
                        ref.pinned_graph(target, digest, name)

    def test_foreign_source_not_treated_as_original(self):
        with self.assertRaisesRegex(ValueError, "pinned original Git blob"):
            ref.authenticate_project(HERE / "candytron.nwgraph")


if __name__ == "__main__":
    unittest.main()
