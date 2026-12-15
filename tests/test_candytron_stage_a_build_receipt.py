"""Synthetic archives only; no service, toolchain, Windows, or GPU."""
from dataclasses import replace
from io import BytesIO
import json
from pathlib import Path
import sys
import tempfile
import unittest
from zipfile import ZipFile, ZipInfo

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools" / "ci"))
from candytron_stage_a_build_receipt import BuildPin, digest, manifest_for, receive_build

MEMBERS = (("probe", "probe.exe"), ("launcher", "launch.py"), ("plan", "plan.json"),
           ("schema", "receipt-schema.json"), ("helper-abc", "helper.py"))
PIN = BuildPin("1" * 40, "2" * 40, "diag/candytron-stage-a-r1", 292, 23, 1, 25,
               1, "3" * 64, "4" * 64, MEMBERS)
BYTES = {name: b"synthetic " + role.encode() for role, name in MEMBERS}
FILES = {role: dict(name=name, bytes=len(BYTES[name]), sha256=digest(BYTES[name]))
         for role, name in MEMBERS}


class BuildReceiptTests(unittest.TestCase):
    def archive(self, record, files=BYTES):
        buf = BytesIO()
        with ZipFile(buf, "w") as z:
            for name, payload in files.items():
                z.writestr(name, payload)
            z.writestr("build-receipt.json", json.dumps(record))
        return buf.getvalue()

    def check_bytes(self, data, pin=PIN, *, reseal=True):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "build.zip"
            p.write_bytes(data)
            if reseal:
                pin = replace(pin, zip_size=len(data), zip_sha256=digest(data))
            return receive_build(p, pin)

    def test_exact_build_and_private_helpers(self):
        record = manifest_for(PIN, FILES)
        result = self.check_bytes(self.archive(record))
        self.assertEqual(result["artifact"], 25)
        self.assertEqual(result["build"], record)

    def test_wrong_service_artifact_bytes(self):
        archive = self.archive(manifest_for(PIN, FILES))
        with self.assertRaisesRegex(ValueError, "ZIP identity"):
            self.check_bytes(archive, replace(PIN, zip_size=len(archive)), reseal=False)

    def test_changed_member_even_with_resealed_zip(self):
        with self.assertRaisesRegex(ValueError, "manifest binding"):
            self.check_bytes(self.archive(manifest_for(PIN, FILES), dict(BYTES, **{"probe.exe": b"other"})))

    def test_wrong_tree_attempt_foreign_or_extra_field(self):
        for mutation in ({"tree": "a" * 40}, {"attempt": 2}, {"attempt": True},
                         {"pr": 292.0}, {"toolchain_sha256": "0" * 64}, {"gpu_result": "pass"}):
            with self.subTest(mutation=mutation), self.assertRaisesRegex(ValueError, "manifest binding"):
                self.check_bytes(self.archive(manifest_for(PIN, FILES) | mutation))

    def test_unknown_payload_and_incomplete_pin(self):
        archive = self.archive(manifest_for(PIN, FILES), dict(BYTES, **{"production.exe": b"unexpected"}))
        with self.assertRaisesRegex(ValueError, "ZIP inventory"):
            self.check_bytes(archive)
        with self.assertRaisesRegex(ValueError, "missing build component"):
            self.check_bytes(archive, replace(PIN, members=MEMBERS[1:]))

    def test_exact_pins_do_not_allow_unmanifested_comments(self):
        for location in ("archive", "member"):
            raw = BytesIO()
            with ZipFile(raw, "w") as z:
                if location == "archive":
                    z.comment = b"unmanifested text"
                for name, payload in BYTES.items():
                    info = ZipInfo(name)
                    if location == "member" and name == "probe.exe":
                        info.comment = b"unmanifested text"
                    z.writestr(info, payload)
                z.writestr("build-receipt.json", json.dumps(manifest_for(PIN, FILES)))
            with self.subTest(location=location), self.assertRaisesRegex(ValueError, "ZIP comments"):
                self.check_bytes(raw.getvalue())
