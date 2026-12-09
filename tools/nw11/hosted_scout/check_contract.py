"""Verify the C++ shared producer against the independent published E0 decoder."""
import hashlib
from pathlib import Path
import subprocess
import sys
import unittest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
from nw11_warp_scout_receipt import ABSENT, CAPABLE, INDETERMINATE, ExpectedScout, inspect_receipt


class ProducerTests(unittest.TestCase):
    def run_case(self, mode, *args):
        return subprocess.run([DRIVER, mode, *(args or ARGS)], capture_output=True, timeout=5)

    def test_observed_role_combinations(self):
        for mode, mesh, ray in (("capable", CAPABLE, CAPABLE), ("mixed", CAPABLE, ABSENT),
                                ("low_sm", ABSENT, ABSENT), ("query_failed", INDETERMINATE, CAPABLE),
                                ("create_failed", INDETERMINATE, INDETERMINATE)):
            with self.subTest(mode=mode):
                output = self.run_case(mode)
                self.assertEqual(output.returncode, 0, output.stderr)
                self.assertEqual(inspect_receipt(output.stdout, expected=EXPECTED),
                                 {"mesh": mesh, "ray": ray})

    def test_identity_failures_publish_no_partial_record(self):
        for mode in ("enum_failure", "over_limit", "missing", "hardware_substitution",
                     "duplicate", "wrong_device", "bad_tier"):
            with self.subTest(mode=mode):
                output = self.run_case(mode)
                self.assertNotEqual(output.returncode, 0)
                self.assertEqual(output.stdout, b"")

    def test_first_inadmissible_query_has_distinct_bounded_diagnostic(self):
        for mode, expected in (
                ("bad_sm", "query.shader_model HRESULT=0x00000000 unknown_enum=0x00000066"),
                ("mesh_s_false", "query.options7.mesh_tier HRESULT=0x00000001 unexpected_status"),
                ("bad_tier", "query.options5.ray_tier HRESULT=0x00000000 unknown_enum=0x0000000d"),
                ("multiple", "query.shader_model HRESULT=0x00000000 unknown_enum=0x00000066")):
            with self.subTest(mode=mode):
                output = self.run_case(mode)
                self.assertEqual(output.returncode, 1)
                self.assertEqual(output.stdout, b"")
                self.assertEqual(output.stderr.decode("ascii").splitlines(), [expected])

    def test_strict_origin_input_and_independent_expected_identity(self):
        for i, bad in ((0, '"'*40), (3, "-1"), (3, "0"), (3, "01"),
                       (4, str(1 << 64)), (5, "12x"), (6, "a"*63)):
            with self.subTest(i=i, bad=bad):
                args = ARGS[:]
                args[i] = bad
                result = self.run_case("capable", *args)
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(result.stdout, b"")
        args = ARGS[:]
        args[0] = "f"*40
        result = self.run_case("capable", *args)
        self.assertEqual(result.returncode, 0)
        with self.assertRaises(ValueError):
            inspect_receipt(result.stdout, expected=EXPECTED)


if __name__ == "__main__":
    DRIVER = str(Path(sys.argv.pop(1)).resolve())
    ARGS = ["a"*40, "b"*40, "c"*64, "17", "21", "1",
            hashlib.sha256(Path(DRIVER).read_bytes()).hexdigest()]
    EXPECTED = ExpectedScout("Bateriusz/nodewerk", *ARGS[:3], 17, 21, 1, ARGS[6])
    unittest.main()
