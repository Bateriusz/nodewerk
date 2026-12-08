"""Synthetic-only tests for the portable NW-11 scout receipt."""

from dataclasses import asdict, replace
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

from nw11_warp_scout_receipt import (
    ABSENT, CAPABLE, FORMAT, INDETERMINATE, MAX_ADAPTERS, MAX_BYTES,
    ExpectedScout, inspect_receipt,
)


class ScoutReceiptTests(unittest.TestCase):
    def setUp(self):
        self.expected = ExpectedScout("Bateriusz/nodewerk", "a" * 40, "b" * 40,
                                      "c" * 64, 101, 202, 1, "d" * 64)
        warp = dict(luid="00000000:00000123", software=True, vendor_id=1, device_id=2)
        self.doc = dict(
            format=FORMAT, origin=asdict(self.expected), warp=warp, adapters=[
                dict(warp, luid="00000000:00000456", software=False), dict(warp)],
            device=dict(fl12_create_hr=0, luid=warp["luid"]),
            queries=dict(shader_model=dict(hr=0, value=0x65), mesh_tier=dict(hr=0, value=10),
                         ray_tier=dict(hr=0, value=10)),
            outcomes=dict(mesh=CAPABLE, ray=ABSENT),
        )

    def read(self, raw=None, expected=None):
        data = json.dumps(self.doc).encode() if raw is None else raw
        return inspect_receipt(data, expected=self.expected if expected is None else expected)

    def test_mixed_successful_queries_in_both_directions(self):
        self.assertEqual(self.read(), dict(mesh=CAPABLE, ray=ABSENT))
        self.doc["queries"].update(mesh_tier=dict(hr=0, value=0), ray_tier=dict(hr=0, value=11))
        with self.assertRaisesRegex(ValueError, "contradicts"):
            self.read()
        self.doc["outcomes"].update(mesh=ABSENT, ray=CAPABLE)
        self.assertEqual(self.read(), dict(mesh=ABSENT, ray=CAPABLE))

    def test_documented_above_floor_ray_tier_is_capable(self):
        self.doc["queries"]["ray_tier"]["value"] = 12
        self.doc["outcomes"]["ray"] = CAPABLE
        self.assertEqual(self.read(), dict(mesh=CAPABLE, ray=CAPABLE))
        self.doc["queries"]["ray_tier"]["value"] = 13
        with self.assertRaisesRegex(ValueError, "known value"):
            self.read()

    def test_successful_below_floor_shader_model(self):
        self.doc["queries"]["shader_model"]["value"] = 0x64
        self.doc["outcomes"].update(mesh=ABSENT, ray=ABSENT)
        self.assertEqual(self.read(), dict(mesh=ABSENT, ray=ABSENT))

    def test_missing_and_failed_queries_never_become_absence(self):
        self.doc["outcomes"]["ray"] = INDETERMINATE
        for query in (None, dict(hr=0x80004005, value=None)):
            with self.subTest(query=query):
                self.doc["queries"]["ray_tier"] = query
                self.assertEqual(self.read(), dict(mesh=CAPABLE, ray=INDETERMINATE))
        self.doc["outcomes"]["ray"] = ABSENT
        with self.assertRaisesRegex(ValueError, "contradicts"):
            self.read()
        self.doc["queries"]["ray_tier"]["value"] = 0
        with self.assertRaisesRegex(ValueError, "fabricated"):
            self.read()
        self.doc["queries"]["ray_tier"] = dict(hr=0, value=None)
        with self.assertRaisesRegex(ValueError, "known value"):
            self.read()

    def test_missing_required_query_field_is_malformed(self):
        del self.doc["queries"]["ray_tier"]
        with self.assertRaisesRegex(ValueError, "fields"):
            self.read()

    def test_missing_or_failed_creation_is_indeterminate(self):
        for hr in (None, 0x887a0004):
            with self.subTest(hr=hr):
                self.doc["device"] = dict(fl12_create_hr=hr, luid=None)
                self.doc["queries"] = dict.fromkeys(self.doc["queries"])
                self.doc["outcomes"].update(mesh=INDETERMINATE, ray=INDETERMINATE)
                self.assertEqual(self.read(), dict(mesh=INDETERMINATE, ray=INDETERMINATE))
        self.doc["queries"]["shader_model"] = dict(hr=0, value=0x65)
        with self.assertRaisesRegex(ValueError, "no created"):
            self.read()

    def test_device_substitution_and_invalid_creation_hresult(self):
        self.doc["device"]["luid"] = self.doc["adapters"][0]["luid"]
        with self.assertRaisesRegex(ValueError, "created device LUID"):
            self.read()
        self.doc["device"].update(luid=self.doc["warp"]["luid"], fl12_create_hr=False)
        with self.assertRaisesRegex(ValueError, "HRESULT"):
            self.read()

    def test_unique_enumeration_and_software_identity(self):
        self.doc["adapters"].append(dict(self.doc["warp"]))
        with self.assertRaisesRegex(ValueError, "duplicate"):
            self.read()
        self.doc["adapters"].pop()
        self.doc["adapters"][1]["software"] = False
        with self.assertRaisesRegex(ValueError, "enumerated software"):
            self.read()
        self.doc["adapters"].pop()
        with self.assertRaisesRegex(ValueError, "enumerated software"):
            self.read()
        self.doc["warp"]["software"] = False
        with self.assertRaisesRegex(ValueError, "not software"):
            self.read()

    def test_each_identity_field_must_match_external_expectation(self):
        changes = dict(repository="elsewhere/nodewerk", source="e" * 40, tree="e" * 40,
                       plan_sha256="e" * 64, job=102, run=203, attempt=2, scout_pe_sha256="e" * 64)
        for key, foreign in changes.items():
            with self.subTest(key=key):
                self.doc["origin"][key] = foreign
                with self.assertRaisesRegex(ValueError, "foreign"):
                    self.read()
                self.doc["origin"][key] = getattr(self.expected, key)
        self.doc["origin"]["attempt"] = True
        with self.assertRaisesRegex(ValueError, "foreign"):
            self.read()
        with self.assertRaisesRegex(ValueError, "expected scout"):
            self.read(expected=replace(self.expected, attempt=True))

    def test_no_child_status_samples_or_timing(self):
        for key in ("child_status", "samples", "timing"):
            with self.subTest(key=key):
                self.doc[key] = None
                with self.assertRaisesRegex(ValueError, "fields"):
                    self.read()
                del self.doc[key]

    def test_decoder_and_adapter_limits(self):
        for raw in (b"", b" " * (MAX_BYTES + 1), b"\xff", b"[" * 1500 + b"]" * 1500,
                    b'{"a":1,"a":2}', b'{"a":NaN}', b'{"a":1e999}'):
            with self.subTest(prefix=raw[:12]):
                with self.assertRaises(ValueError):
                    self.read(raw)
        self.doc["adapters"] = [dict(self.doc["warp"], luid=f"00000000:{i + 1:08x}")
                                for i in range(MAX_ADAPTERS + 1)]
        with self.assertRaisesRegex(ValueError, "adapter count"):
            self.read()
