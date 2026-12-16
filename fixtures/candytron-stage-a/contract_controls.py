"""No execution, Windows, fixtures or GPU needed for these receipt controls."""
from dataclasses import replace
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools" / "ci"))
from candytron_stage_a import CASES, E_OUTOFMEMORY, Observation, Session, classify


SESSION = Session("1" * 64, "2" * 64, "3" * 64, "4" * 32,
                  ("5" * 32, "6" * 32, "7" * 32), 90_000)


def observation(index):
    case = CASES[index]
    return Observation(case.role, SESSION.tokens[index], SESSION.launch_sha256,
                       SESSION.probe_sha256, SESSION.identity_sha256, SESSION.session_id,
                       case.shader_sha256, case.root_sha256, 90_000 + 45_000 * index,
                       91_000 + 45_000 * index, True, False, True, 0, True, 0, True, 0)


class ContractTests(unittest.TestCase):
    def setUp(self):
        self.a, self.b, self.c = (observation(i) for i in range(3))

    def test_exact_isolated_signature_does_not_assert_historical_parity(self):
        red = replace(self.c, pso_hr=E_OUTOFMEMORY, pso_object=False)
        self.assertEqual(classify(SESSION, (self.a, self.b, red)),
                         ("control_pass", "control_pass", "isolated_signature_observed"))

    def test_isolated_creation(self):
        self.assertEqual(classify(SESSION, (self.a, self.b, self.c))[-1], "isolated_creation")

    def test_alternate_outcomes_remain_distinct(self):
        for status, changes in (
            ("nonmatching_pso_failure", dict(pso_hr=0x80004005, pso_object=False)),
            ("root_failure", dict(root_hr=E_OUTOFMEMORY, root_object=False,
                                  pso_hr=None, pso_object=False)),
            ("missing_pso_call", dict(pso_hr=None, pso_object=False)),
            ("invalid_call_result", dict(pso_object=False)),
            ("device_status", dict(device_removed=0x887A0006)),
            ("incomplete_telemetry", dict(telemetry_complete=False)),
            ("timeout", dict(timeout=True)),
            ("not_retired", dict(retired=False)),
        ):
            with self.subTest(status=status):
                self.assertEqual(classify(SESSION, (self.a, self.b, replace(self.c, **changes)))[-1],
                                 status)

    def test_control_failure_refuses_later_cases(self):
        red = replace(self.a, pso_hr=E_OUTOFMEMORY, pso_object=False)
        self.assertEqual(classify(SESSION, (red,)), ("nonmatching_pso_failure", "not_run", "not_run"))
        with self.assertRaisesRegex(ValueError, "failed control"):
            classify(SESSION, (red, self.b))

    def test_session_and_original_binding(self):
        for attr, value in (("role", "A2"), ("session_id", "8" * 32), ("token", SESSION.tokens[0]),
                            ("probe_sha256", "9" * 64), ("launch_sha256", "9" * 64),
                            ("identity_sha256", "9" * 64), ("shader_sha256", "9" * 64),
                            ("root_sha256", "9" * 64)):
            with self.subTest(attr=attr), self.assertRaisesRegex(ValueError, "foreign observation"):
                classify(SESSION, (self.a, self.b, replace(self.c, **{attr: value})))

    def test_deadline_and_retirement_order(self):
        for changes in (dict(start_ms=180_001, stop_ms=181_000),
                        dict(start_ms=self.b.stop_ms - 1), dict(stop_ms=self.c.start_ms + 45_001)):
            with self.subTest(changes=changes), self.assertRaisesRegex(ValueError, "lease"):
                classify(SESSION, (self.a, self.b, replace(self.c, **changes)))

    def test_impossible_call_receipt(self):
        for changes in (dict(root_object=False), dict(pso_hr=None), dict(root_hr=False)):
            with self.subTest(changes=changes), self.assertRaisesRegex(ValueError, "malformed"):
                classify(SESSION, (self.a, self.b, replace(self.c, **changes)))

    def test_total_early_stop_is_not_a_pass(self):
        self.assertEqual(classify(SESSION, ()), ("not_run", "not_run", "not_run"))


if __name__ == "__main__":
    unittest.main()
