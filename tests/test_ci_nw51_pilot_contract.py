"""Synthetic NW-51 one-verifier status controls, not process/IPC tests."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, replace
import json
from pathlib import Path
import sys
from threading import Barrier
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools" / "ci"))

from nw51_pilot_contract import MAX_BYTES, ExpectedPilot, PilotVerifier, Status


class PilotContractTests(unittest.TestCase):
    def setUp(self):
        self.expected = ExpectedPilot(
            "a" * 40, "b" * 40, "c" * 64, "d" * 64, "e" * 64, "f" * 64,
            "1" * 64, "2" * 64, "3" * 64, "4" * 64, "5" * 64,
        )
        self.verifier = PilotVerifier(self.expected)

    def wire(self, record=None):
        return json.dumps(self.expected.record() if record is None else record).encode()

    def test_exact_record_redeems_once(self):
        raw = self.wire()
        self.assertIs(self.verifier.redeem(raw), Status.ADMITTED)
        self.assertIs(self.verifier.redeem(raw), Status.CONSUMED)

    def test_foreign_origin_fields_do_not_burn_grant(self):
        for name, value in asdict(self.expected).items():
            with self.subTest(name=name):
                record = self.expected.record()
                record["origin"][name] = "0" * len(value)
                self.assertIs(self.verifier.redeem(self.wire(record)), Status.REFUSED)
        self.assertIs(self.verifier.redeem(self.wire()), Status.ADMITTED)

    def test_foreign_scope_profile_operation_and_extra_command_refuse(self):
        for name, value in (("scope", "studio-trial"), ("scope", "editable-release-samples.v1"),
                            ("scope", "history"), ("scope", "chromium-studio"),
                            ("profile", "1440p"), ("operation", "exec-helper"),
                            ("sample", "chromatic-transit"), ("argv", [])):
            with self.subTest(name=name, value=value):
                record = self.expected.record()
                record[name] = value
                self.assertIs(self.verifier.redeem(self.wire(record)), Status.REFUSED)
        self.assertIs(self.verifier.redeem(self.wire()), Status.ADMITTED)

    def test_exact_role_flags_and_distinct_configurations(self):
        for role, name, wrong in (
            ("helper", "NW_BUILD_AUDIO", "ON"), ("film", "NW_BUILD_AUDIO", "OFF"),
            ("film", "NW_BUILD_AUDIO", True), ("helper", "NW_ENFORCE_PINNED_TOOLCHAIN", "OFF"),
            ("film", "NW_ENFORCE_PINNED_TOOLCHAIN", "OFF"),
        ):
            with self.subTest(role=role, flag=name, wrong=wrong):
                record = self.expected.record()
                record["roles"][role]["flags"][name] = wrong
                self.assertIs(self.verifier.redeem(self.wire(record)), Status.REFUSED)
        record = self.expected.record()
        roles = record["roles"]
        roles["helper"], roles["film"] = roles["film"], roles["helper"]
        self.assertIs(self.verifier.redeem(self.wire(record)), Status.REFUSED)
        self.assertIs(self.verifier.redeem(self.wire()), Status.ADMITTED)
        with self.assertRaisesRegex(ValueError, "distinct"):
            PilotVerifier(replace(self.expected, film_config_sha256=self.expected.helper_config_sha256))

    def test_malformed_nested_duplicate_and_bounded_receipts(self):
        valid = self.wire()
        duplicate = valid.replace(b'"NW_BUILD_AUDIO": "OFF"', b'"NW_BUILD_AUDIO": "ON", "NW_BUILD_AUDIO": "OFF"')
        for raw in (b"", b"\xff", b" " * (MAX_BYTES + 1), b"[" * 1500 + b"]" * 1500,
                    duplicate, bytearray(valid), b"[]"):
            with self.subTest(raw=raw[:12]):
                self.assertIs(self.verifier.redeem(raw), Status.REFUSED)
        self.assertIs(self.verifier.redeem(valid), Status.ADMITTED)

    def test_valid_duplicates_race_to_one_admission(self):
        n = 8
        gate = Barrier(n, timeout=5)
        raw = self.wire()

        def attempt(_):
            gate.wait()
            return self.verifier.redeem(raw)

        with ThreadPoolExecutor(max_workers=n) as pool:
            outcomes = list(pool.map(attempt, range(n)))
        self.assertEqual(outcomes.count(Status.ADMITTED), 1)
        self.assertEqual(outcomes.count(Status.CONSUMED), n - 1)

    def test_modeled_operation_failure_cannot_restore_admission(self):
        raw = self.wire()
        with self.assertRaisesRegex(RuntimeError, "modeled operation failed"):
            self.assertIs(self.verifier.redeem(raw), Status.ADMITTED)
            raise RuntimeError("modeled operation failed")
        self.assertIs(self.verifier.redeem(raw), Status.CONSUMED)

    def test_invalid_expected_record_is_not_an_authority(self):
        with self.assertRaisesRegex(ValueError, "independent"):
            PilotVerifier(self.expected.record())
        with self.assertRaisesRegex(ValueError, "source"):
            PilotVerifier(replace(self.expected, source="latest"))

    def test_seed_fields_reject_objects_without_copy_or_equality_hooks(self):
        for name in ("source", "helper_config_sha256", "film_config_sha256"):
            with self.subTest(name=name):
                callbacks = []
                valid = getattr(self.expected, name)

                class Trap:
                    def __deepcopy__(self, _memo):
                        callbacks.append("deepcopy")
                        return valid

                    def __eq__(self, _other):
                        callbacks.append("equality")
                        return True

                with self.assertRaisesRegex(ValueError, f"invalid expected identity: {name}"):
                    PilotVerifier(replace(self.expected, **{name: Trap()}))
                self.assertEqual(callbacks, [])
