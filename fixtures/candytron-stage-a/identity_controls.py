"""Synthetic Stage A adapter reconciliation, no local device discovery."""
from dataclasses import replace
from pathlib import Path
import sys
import unittest

TOOLS = Path(__file__).resolve().parents[2] / "tools"
sys.path[:0] = [str(TOOLS / "ci"), str(TOOLS)]
from candytron_stage_a_identity import Dxgi, Nvidia, Stamp, TIER, Windows, reconcile
from hardware_evidence_devices import PHYSICAL_DEVICE_TIERS

SESSION = "1" * 32
NOW = 1_000
TARGET = PHYSICAL_DEVICE_TIERS[TIER]
PCI = (TARGET["vendor_id"], TARGET["device_id"], 0x12345678)
STAMP = Stamp(SESSION, 900)
NV = Nvidia(STAMP, PCI, "00000000:01:00.0", "GPU-12345678-9abc-4def-8123-456789abcdef", "610.88", True)
WIN = Windows(STAMP, PCI, "32.0.16.1088", "10.0.26300.9974", "0000:01:00.0", "a" * 64)
DX = Dxgi(STAMP, PCI, (0, 5), (32, 0, 16, 1088), False, WIN.bus, WIN.instance_sha256)


class IdentityTests(unittest.TestCase):
    def accept(self, nv=NV, win=WIN, dx=DX, session=SESSION, now=NOW):
        return reconcile(session, now, (nv,), (win,), (dx,))

    def test_explicit_worker_identity_and_sanitized_runtime(self):
        got = self.accept()
        self.assertEqual(got["worker_pins"], ("0", "5", f"{PCI[0]:x}", f"{PCI[1]:x}", "12345678", "20000000100440"))
        self.assertEqual(got["public"], dict(tier=TIER, os_build=WIN.os_build,
                                            nvidia_driver=NV.driver, historical_runtime_match="unknown"))
        self.assertNotIn(NV.gpu_uuid, str(got))
        self.assertNotIn(NV.bus, str(got))
        self.assertNotIn(WIN.instance_sha256, str(got))

    def test_wrong_tier_or_subsystem(self):
        with self.assertRaisesRegex(ValueError, "registry tier"):
            self.accept(dx=replace(DX, pci=(PCI[0], PCI[1], 1)))
        ada = PHYSICAL_DEVICE_TIERS["desktop_ada_representative"]
        pci = (ada["vendor_id"], ada["device_id"], PCI[2])
        with self.assertRaisesRegex(ValueError, "registry tier"):
            self.accept(nv=replace(NV, pci=pci), win=replace(WIN, pci=pci), dx=replace(DX, pci=pci))

    def test_no_software_ambiguous_stale_or_future_selection(self):
        cases = (replace(DX, software=True), replace(DX, luid=(0, 0)),
                 replace(DX, stamp=Stamp("2" * 32, 900)),
                 replace(DX, stamp=Stamp(SESSION, NOW + 1)))
        for dx in cases:
            with self.subTest(dx=dx), self.assertRaises(ValueError):
                self.accept(dx=dx)
        with self.assertRaisesRegex(ValueError, "ambiguous"):
            reconcile(SESSION, NOW, (NV,), (WIN,), (DX, DX))

    def test_driver_sources_must_all_agree(self):
        with self.assertRaisesRegex(ValueError, "driver sources"):
            self.accept(nv=replace(NV, driver="610.87"))
        with self.assertRaisesRegex(ValueError, "driver sources"):
            self.accept(dx=replace(DX, driver_words=(32, 0, 16, 1087)))

    def test_session_digest_rebinds_even_if_luid_words_repeat(self):
        stamp = Stamp("2" * 32, 900)
        next_run = self.accept(nv=replace(NV, stamp=stamp), win=replace(WIN, stamp=stamp),
                               dx=replace(DX, stamp=stamp), session=stamp.session)
        self.assertEqual(next_run["worker_pins"], self.accept()["worker_pins"])
        self.assertNotEqual(next_run["identity_sha256"], self.accept()["identity_sha256"])

    def test_identical_board_and_driver_on_different_device_instances(self):
        for other in (replace(DX, bus="0000:02:00.0"), replace(DX, bus="0001:01:00.0"),
                      replace(DX, instance_sha256="b" * 64)):
            with self.subTest(other=other), self.assertRaisesRegex(ValueError, "instance binding"):
                self.accept(dx=other)
        with self.assertRaisesRegex(ValueError, "PCI location"):
            self.accept(win=replace(WIN, bus="01:00.0"))
