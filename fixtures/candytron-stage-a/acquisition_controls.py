"""Explicit local R1 doubles; this file is not selected by default pytest discovery."""
from dataclasses import replace
from pathlib import Path
import sys
import unittest

sys.path[:0] = [str(Path(__file__).resolve().parents[2] / "tools" / p) for p in ("ci", ".")]
from candytron_stage_a_acquisition import Parent, Refusal, Reply, TIER
from hardware_evidence_devices import PHYSICAL_DEVICE_TIERS

SESSION = "1" * 32
A1, A2, A3 = ("2" * 32, "3" * 32, "4" * 32)
TARGET = PHYSICAL_DEVICE_TIERS[TIER]
PCI = (TARGET["vendor_id"], TARGET["device_id"], 0x12345678)
LUID = (0xFEDCBA98, 0x76543210)
INSTANCE = r"PCI\PRIVATE-LEAF\CURRENT-SYNTHETIC"
PATH = r"\\?\private-interface-candidate"
UUID = "GPU-12345678-9abc-4def-8123-456789abcdef"


class Calls:
    def __init__(self):
        self.now = 0
        self.segment = 0
        self.slot = 0
        self.driver = (32, 0, 16, 1088)
        self.nv_domain_width = 8
        self.history = []
        self.change = lambda q, r: r

    def send(self, q):
        self.now += 1
        self.history.append(q)
        status, value = "OK", None
        kind, a = q.kind, q.args
        if kind == "dxgi_enum":
            if a == (0,):
                value = (LUID, PCI, self.driver, False)
            else:
                status = "DXGI_ERROR_NOT_FOUND"
        elif kind == "setup_open_present_display":
            if a != ("GUID_DISPLAY_DEVICE_ARRIVAL", "DIGCF_PRESENT|DIGCF_DEVICEINTERFACE"):
                raise AssertionError("incorrect interface request")
            value = 17
        elif kind == "setup_enum":
            if a in ((17, 0), (17, 1)):
                value = a[1]
            else:
                status = "ERROR_NO_MORE_ITEMS"
        elif kind == "setup_detail_size":
            status, value = "ERROR_INSUFFICIENT_BUFFER", 128
        elif kind == "setup_detail":
            if a[2:] != (128, 8, 4, 32):
                raise AssertionError("incorrect detail ABI")
            value = (8, 4, 32, 128, PATH, 7) if a[1] == 1 else (8, 4, 32, 128, PATH + "-other", 8)
        elif kind == "D3DKMTOpenAdapterFromDeviceName":
            status = "STATUS_SUCCESS"
            value = (102, LUID) if a == (PATH,) else (101, (1, 2))
        elif kind == "D3DKMTQueryAdapterInfo":
            status = "STATUS_SUCCESS"
            if a == (102, "KMTQAITYPE_PHYSICALADAPTERCOUNT", "D3DKMT_PHYSICAL_ADAPTER_COUNT", 4):
                value = 1
            elif a == (102, "KMTQAITYPE_ADAPTERADDRESS", "D3DKMT_ADAPTERADDRESS", 12):
                value = (1, self.slot, 0)
            else:
                raise AssertionError("incorrect KMT handle or query ABI")
        elif kind == "D3DKMTCloseAdapter":
            status = "STATUS_SUCCESS"
        elif kind == "cim_target":
            value = ((INSTANCE.lower(), PCI, "32.0.16.1088", "10.0.26300.9974"),)
        elif kind == "dxgi_factory_current":
            value = True
        elif kind == "independent_nvidia":
            value = ((("pci", PCI),
                      ("bus", f"{self.segment:0{self.nv_domain_width}x}:01:{self.slot:02x}.0"),
                      ("gpu_uuid", UUID), ("driver", "610.88"), ("nonvirtual", True)),)
        elif kind == "setup_destroy":
            pass
        else:
            status = "CR_SUCCESS"
            if kind == "CM_Locate_DevNodeW":
                if a != (INSTANCE.lower(), "CM_LOCATE_DEVNODE_NORMAL"):
                    raise AssertionError("incorrect CIM devnode resolution request")
                value = 7
            elif kind == "CM_Get_Device_IDW":
                value = {7: INSTANCE, 8: INSTANCE + "-different", 9: r"ACPI\ROOT-ID", 10: r"ACPI\TREE-ROOT"}[a[0]]
            elif kind == "pci_bus_type":
                value = True
            elif kind == "CM_Get_Parent":
                if a == (7,):
                    value = 9
                elif a == (9,):
                    value = 10
                else:
                    status = "CR_NO_SUCH_DEVNODE"
            elif kind == "hardware_ids":
                value = (r"ACPI\PNP0A08",) if a[0] == 9 else ()
            elif kind == "at_tree_root":
                value = a == (10,)
            elif kind == "CM_Get_DevNode_PropertyW":
                value = {
                    (7, "DEVPKEY_Device_BusNumber", 4): ("DEVPROP_TYPE_INT32", 4, 1),
                    (7, "DEVPKEY_Device_Address", 4): ("DEVPROP_TYPE_UINT32", 4, self.slot << 16),
                    (9, "DEVPKEY_PciRootBus_Segment", 4): ("DEVPROP_TYPE_UINT32", 4, self.segment),
                }[a]
            else:
                raise AssertionError("unknown fake request")
        return self.change(q, Reply(q, status, value))

    def patch(self, select, data=None, status=None):
        self.change = lambda q, r: replace(r, data=data, status=status or r.status) if select(q) else r

    def count(self, kind, args=None):
        return sum(q.kind == kind and (args is None or q.args == args) for q in self.history)


def prop(name, kind="CM_Get_DevNode_PropertyW"):
    return lambda q: q.kind == kind and name in q.args


class Contract(unittest.TestCase):
    def parent(self, calls=None, session=SESSION, preflight=False):
        f = calls or Calls()
        p = Parent(session, lambda: f.now, f.send)
        if preflight:
            p.preflight()
        return p, f

    def refuses(self, p, code, operation=None, *, cleanup=False):
        with self.assertRaisesRegex(Refusal, f"^{code}$"):
            (operation or p.preflight)()
        expected = {"predicate": code, "historical_runtime_match": "unknown"}
        if cleanup:
            expected["cleanup_predicate"] = "retirement"
        self.assertEqual(p.public_receipt(), expected)

    def test_explicit_zero_and_distinct_nonzero_domains_with_high_luid_words(self):
        for segment in (0, 1, 65535):
            for width in (4, 8):
                with self.subTest(segment=segment, width=width):
                    f = Calls()
                    f.segment, f.nv_domain_width = segment, width
                    p, _ = self.parent(f, preflight=True)
                    r = p.recheck_and_consume("A1", A1, 1000, 1000)
                    self.assertEqual(r.private_pins[:2], ("fedcba98", "76543210"))
                    self.assertEqual(p.public_receipt()["predicate"], "case_released")
                    self.assertEqual(f.count("D3DKMTCloseAdapter", (101,)), 2)
                    self.assertEqual(f.count("D3DKMTCloseAdapter", (102,)), 2)
                    self.assertEqual(f.count("setup_destroy", (17,)), 2)

    def test_segment_never_defaulted_and_requires_exact_reply_type_and_size(self):
        for status, value in (("CR_NO_SUCH_VALUE", None), ("CR_ACCESS_DENIED", None),
                              ("CR_SUCCESS", ("DEVPROP_TYPE_INT32", 4, 0)),
                              ("CR_SUCCESS", ("DEVPROP_TYPE_UINT32", 8, 0)),
                              ("CR_SUCCESS", ("DEVPROP_TYPE_UINT32", 4, 65536)),
                              ("CR_SUCCESS", ("DEVPROP_TYPE_UINT32", 4, False))):
            with self.subTest(status=status, value=value):
                p, f = self.parent()
                f.patch(prop("DEVPKEY_PciRootBus_Segment"), value, status)
                self.refuses(p, "invalid_segment")

    def test_different_segment_same_bdf(self):
        p, f = self.parent()
        f.patch(prop("DEVPKEY_PciRootBus_Segment"), ("DEVPROP_TYPE_UINT32", 4, 2))
        self.refuses(p, "identity_mismatch")

    def test_bus_and_complete_pci_address_are_checked_without_masking(self):
        for key, abi in (("BusNumber", ("DEVPROP_TYPE_UINT32", 4, 256)),
                         ("BusNumber", ("DEVPROP_TYPE_STRING", 4, 1)),
                         ("BusNumber", ("DEVPROP_TYPE_UINT32", 8, 1)),
                         ("Address", ("DEVPROP_TYPE_INT32", 4, -1)),
                         ("Address", ("DEVPROP_TYPE_UINT32", 4, 0xFFFFFFFF)),
                         ("Address", ("DEVPROP_TYPE_UINT32", 4, 32 << 16)),
                         ("Address", ("DEVPROP_TYPE_UINT32", 4, 1 << 8)),
                         ("Address", ("DEVPROP_TYPE_UINT32", 4, 8))):
            with self.subTest(key=key, abi=abi):
                p, f = self.parent()
                f.patch(prop("DEVPKEY_Device_" + key), abi)
                self.refuses(p, "invalid_abi")

    def test_known_bdf_but_wrong_instance_or_wrong_kmt_leaf(self):
        p, f = self.parent()
        f.patch(lambda q: q.kind == "CM_Locate_DevNodeW", 8)
        self.refuses(p, "identity_mismatch")
        p, f = self.parent()
        f.patch(lambda q: q.kind == "D3DKMTQueryAdapterInfo" and q.args[-1] == 12, (2, 0, 0))
        self.refuses(p, "identity_mismatch")

    def test_wrong_ancestor_cycle_absent_and_ambiguous_root(self):
        for selector, value in ((lambda q: q.kind == "hardware_ids" and q.args == (9,), ("NOT-ROOT",)),
                                (lambda q: q.kind == "hardware_ids" and q.args == (10,), ("*PNP0A03",)),
                                (lambda q: q.kind == "CM_Get_Parent" and q.args == (9,), 7),
                                (lambda q: q.kind == "at_tree_root", False)):
            p, f = self.parent()
            f.patch(selector, value)
            self.refuses(p, "invalid_root")

    def test_wrong_bus_type(self):
        p, f = self.parent()
        f.patch(lambda q: q.kind == "pci_bus_type", False)
        self.refuses(p, "invalid_device")

    def test_enumerations_must_finish_after_match(self):
        for kind, args in (("dxgi_enum", (1,)), ("setup_enum", (17, 2))):
            p, f = self.parent()
            f.patch(lambda q: (q.kind, q.args) == (kind, args), status="UNEXPECTED_FAILURE")
            self.refuses(p, "incomplete_enumeration")
            if kind == "setup_enum":
                self.assertEqual(f.count("D3DKMTCloseAdapter"), 2)
                self.assertEqual(f.count("setup_destroy"), 1)

    def test_duplicate_path_and_short_or_wrong_detail_data(self):
        for args, detail in (((17, 0), (8, 4, 32, 128, PATH, 7)),
                             ((17, 1), (8, 4, 32, 128, "\x00", 7)),
                             ((17, 1), (8, 4, 32, 128, PATH * 48, 7))):
            p, f = self.parent()
            f.patch(lambda q: q.kind == "setup_detail" and q.args[:2] == args, detail)
            self.refuses(p, "invalid_abi")
            self.assertEqual(f.count("setup_destroy"), 1)

    def test_duplicate_luid_witness_and_swapped_words(self):
        for luid, code in ((tuple(reversed(LUID)), "ambiguous_adapter"), (LUID, "ambiguous_adapter")):
            p, f = self.parent()
            if luid == LUID:
                def duplicate(q, r):
                    if q.kind == "D3DKMTOpenAdapterFromDeviceName":
                        return replace(r, data=(102, luid))
                    return r
                f.change = duplicate
            else:
                f.patch(lambda q: q.kind == "D3DKMTOpenAdapterFromDeviceName" and q.args == (PATH,), (102, luid))
            self.refuses(p, code)
            self.assertEqual(f.count("D3DKMTCloseAdapter"), 2)

    def test_linked_adapter_and_bad_kmt_query_close_handle_and_set(self):
        for count, status in ((0, "STATUS_SUCCESS"), (2, "STATUS_SUCCESS"),
                              (1, "STATUS_INVALID_PARAMETER"), (True, "STATUS_SUCCESS")):
            p, f = self.parent()
            f.patch(lambda q: q.kind == "D3DKMTQueryAdapterInfo" and q.args[-1] == 4, count, status)
            self.refuses(p, "ambiguous_adapter" if status == "STATUS_SUCCESS" else "call_failed")
            self.assertEqual(f.count("D3DKMTCloseAdapter", (102,)), 1)
            self.assertEqual(f.count("setup_destroy"), 1)

    def test_cleanup_failure_preserves_first_fault(self):
        for body_fails, expected in ((True, "ambiguous_adapter"), (False, "retirement")):
            p, f = self.parent()
            def change(q, r):
                if q.kind == "D3DKMTCloseAdapter" and q.args == (102,):
                    return replace(r, status="STATUS_INVALID_PARAMETER")
                if body_fails and q.kind == "D3DKMTQueryAdapterInfo" and q.args[-1] == 4:
                    return replace(r, data=2)
                return r
            f.change = change
            self.refuses(p, expected, cleanup=True)
            self.assertEqual(f.count("D3DKMTCloseAdapter", (102,)), 1)
            self.assertEqual(f.count("setup_destroy"), 1)

    def test_lost_nvidia_domain_or_duplicate_source_fields(self):
        for duplicate in (True, False):
            p, f = self.parent()
            def change(q, r):
                if q.kind == "independent_nvidia":
                    fields = list(r.data[0])
                    fields[1] = fields[0] if duplicate else ("bus", "01:00.0")
                    return replace(r, data=(tuple(fields),))
                return r
            f.change = change
            self.refuses(p, "invalid_device" if duplicate else "identity_mismatch")

    def test_fresh_releases_after_ninety_seconds_and_remaining_budget(self):
        p, f = self.parent(preflight=True)
        f.now = 84_900
        for role, token in (("A1", A1), ("A2", A2), ("A3", A3)):
            start = f.now
            release = p.recheck_and_consume(role, token, 1000, 30_000)
            self.assertEqual(f.history[-1].kind, "dxgi_factory_current")
            self.assertEqual(f.history[-1].phase.token, token)
            self.assertEqual(f.history[-1].phase.started_ms, start)
            if role != "A1":
                self.assertGreater(start, 90_000)
            f.now = release.work_stop_ms + 1000
            p.complete_case(release, observed_stop_ms=release.work_stop_ms,
                            result_accepted=True, retired=True)
        self.assertLessEqual(f.now + 60_000, 285_000)
        self.assertEqual(f.count("independent_nvidia"), 4)
        self.assertEqual(len({id(q.phase) for q in f.history}), 4)

    def test_same_session_replay_relabel_and_cross_session_receipt_are_not_a_fresh_reply(self):
        for replay_kind in ("same", "copy", "foreign"):
            p, f = self.parent()
            captured = []
            def retain(q, r):
                if q.kind == "cim_target":
                    captured.append(r)
                return r
            f.change = retain
            base = Parent("9" * 32, lambda: f.now, f.send) if replay_kind == "foreign" else p
            base.preflight()
            f.change = lambda q, r: r
            if replay_kind == "foreign":
                p.preflight()
            def spoof(q, r):
                if q.kind != "cim_target":
                    return r
                if replay_kind == "copy":
                    return replace(captured[0], call=replace(captured[0].call, phase=q.phase))
                return captured[0]
            f.change = spoof
            self.refuses(p, "transport", lambda: p.recheck_and_consume("A1", A1, 1000, 1000))

    def test_generation_is_consumed_once_and_completion_must_match_exact_ticket(self):
        p, f = self.parent(preflight=True)
        r = p.recheck_and_consume("A1", A1, 1000, 1000)
        self.refuses(p, "invalid_phase", lambda: p.recheck_and_consume("A1", A1, 1000, 1000))
        p, f = self.parent(preflight=True)
        r = p.recheck_and_consume("A1", A1, 1000, 1000)
        self.refuses(p, "invalid_phase", lambda: p.complete_case(replace(r), observed_stop_ms=f.now,
                                                                retired=True, result_accepted=True))

    def test_matched_adapter_observation_can_drift_or_become_stale_before_release(self):
        p, f = self.parent(preflight=True)
        f.slot = 1
        self.refuses(p, "identity_mismatch", lambda: p.recheck_and_consume("A1", A1, 1000, 1000))
        p, f = self.parent(preflight=True)
        f.patch(lambda q: q.kind == "dxgi_factory_current", False)
        self.refuses(p, "identity_mismatch", lambda: p.recheck_and_consume("A1", A1, 1000, 1000))

    def test_budget_and_case_retirement_cannot_be_bypassed_by_good_data(self):
        for reason in ("bad_case_budget", "outer", "acquisition", "probe", "cleanup", "retired", "control"):
            with self.subTest(reason=reason):
                p, f = self.parent(preflight=True)
                release = lambda: p.recheck_and_consume("A1", A1, 500, 3000)
                if reason == "bad_case_budget":
                    self.refuses(p, "budget", lambda: p.recheck_and_consume("A1", A1, 1000, 40_000))
                elif reason == "outer":
                    f.now = 90_001
                    self.refuses(p, "budget", release)
                elif reason == "acquisition":
                    f.now = 20_000
                    self.refuses(p, "budget", lambda: p.recheck_and_consume("A1", A1, 1, 1000))
                else:
                    r = release()
                    if reason == "probe":
                        f.now = r.work_stop_ms + 1
                    elif reason == "cleanup":
                        f.now = r.cleanup_stop_ms + 1
                    expected = {"probe": "budget", "cleanup": "retirement", "retired": "retirement",
                                "control": "control_failed"}[reason]
                    observed_stop = r.work_stop_ms if reason == "cleanup" else f.now
                    self.refuses(p, expected, lambda: p.complete_case(r, observed_stop_ms=observed_stop,
                                 result_accepted=(reason != "control"), retired=(reason != "retired")),
                                 cleanup=reason in ("cleanup", "retired"))
                with self.assertRaisesRegex(Refusal, "^invalid_phase$"):
                    p.recheck_and_consume("A2", A2, 1000, 1000)

    def test_successful_open_returning_late_still_retires_owned_objects(self):
        for kind, expected in (("setup_open_present_display", 0), ("D3DKMTOpenAdapterFromDeviceName", 1)):
            p, f = self.parent(preflight=True)
            def delay(q, r):
                if q.kind == kind:
                    f.now = q.deadline_ms + 1
                return r
            f.change = delay
            self.refuses(p, "budget", lambda: p.recheck_and_consume("A1", A1, 200, 200))
            self.assertEqual(f.count("D3DKMTCloseAdapter"), 2 + expected)
            self.assertEqual(f.count("setup_destroy"), 2)

    def test_refuses_wrong_phase_and_nonmonotonic_clock(self):
        p, f = self.parent(preflight=True)
        self.refuses(p, "invalid_phase", lambda: p.recheck_and_consume("A2", A2, 1000, 1000))
        p, f = self.parent(preflight=True)
        f.now -= 1
        self.refuses(p, "invalid_clock", lambda: p.recheck_and_consume("A1", A1, 1000, 1000))

    def test_invalid_success_handles_are_neither_used_nor_closed(self):
        for handle in (0, -1, (1 << 64) - 1, True, (17,)):
            with self.subTest(handle=handle):
                p, f = self.parent()
                f.patch(lambda q: q.kind == "setup_open_present_display", handle)
                self.refuses(p, "invalid_abi")
                self.assertEqual(f.count("setup_enum"), 0)
                self.assertEqual(f.count("setup_destroy"), 0)

        for handle in (0, -1, (1 << 32) - 1, True):
            with self.subTest(kmt_handle=handle):
                p, f = self.parent()
                f.patch(lambda q: q.kind == "D3DKMTOpenAdapterFromDeviceName" and
                        q.args == (PATH,), (handle, LUID))
                self.refuses(p, "invalid_abi")
                self.assertEqual(f.count("D3DKMTCloseAdapter"), 1)
                self.assertEqual(f.count("D3DKMTQueryAdapterInfo"), 0)
                self.assertEqual(f.count("setup_destroy"), 1)

    def test_exact_detail_and_independent_devinfo_cbsize_are_required(self):
        for detail in ((32, 4, 8, 128, PATH, 7), (8, 8, 32, 128, PATH, 7),
                       (8, 4, 0, 128, PATH, 7), (8, 4, 32, 130, PATH, 7),
                       (8, 4, 128, PATH, 7), (8, 4, True, 128, PATH, 7)):
            with self.subTest(detail=detail):
                p, f = self.parent()
                f.patch(lambda q: q.kind == "setup_detail" and q.args[:2] == (17, 1), detail)
                self.refuses(p, "invalid_abi")
                self.assertEqual(f.count("D3DKMTOpenAdapterFromDeviceName", (PATH,)), 0)
                self.assertEqual(f.count("setup_destroy"), 1)

    def test_late_acquisition_retirement_preserves_work_fault_and_probe_reserve(self):
        for probe_ms, expected_tail in ((1000, 5200), (39_000, 1000)):
            p, f = self.parent(preflight=True)
            start = f.now
            def delay(q, r):
                if q.kind == "D3DKMTQueryAdapterInfo" and q.args[-1] == 4:
                    return replace(r, data=2)
                if q.kind == "D3DKMTCloseAdapter" and q.args == (102,):
                    self.assertEqual(q.deadline_ms, start + expected_tail)
                    f.now = q.deadline_ms + 1
                return r
            f.change = delay
            self.refuses(p, "ambiguous_adapter",
                         lambda: p.recheck_and_consume("A1", A1, 200, probe_ms), cleanup=True)
            self.assertLess(f.now, start + 45_000)
            with self.assertRaisesRegex(Refusal, "^invalid_phase$"):
                p.recheck_and_consume("A2", A2, 200, 1000)

    def test_acquisition_tail_is_not_more_work_time(self):
        for after_tail in (False, True):
            p, f = self.parent(preflight=True)
            start = f.now
            def delay(q, r):
                if q.kind == "D3DKMTCloseAdapter" and q.args == (102,):
                    f.now = q.deadline_ms + 1 if after_tail else start + 201
                return r
            f.change = delay
            self.refuses(p, "retirement" if after_tail else "budget",
                         lambda: p.recheck_and_consume("A1", A1, 200, 1000),
                         cleanup=after_tail)
            self.assertLess(f.now, start + 45_000)
            self.assertEqual(f.count("independent_nvidia"), 1)

    def test_late_probe_retirement_inside_case_keeps_exact_first_cause(self):
        for accepted, late_work, retired in ((True, False, True), (False, False, True),
                                              (True, True, True), (False, False, False)):
            with self.subTest(accepted=accepted, late_work=late_work, retired=retired):
                p, f = self.parent(preflight=True)
                start = f.now
                release = p.recheck_and_consume("A1", A1, 200, 1000)
                self.assertEqual(release.cleanup_stop_ms, release.work_stop_ms + 5000)
                f.now = release.cleanup_stop_ms + 1 if retired else release.work_stop_ms
                self.assertLess(f.now, start + 45_000)
                expected = "budget" if late_work else ("retirement" if accepted else "control_failed")
                self.refuses(p, expected,
                             lambda: p.complete_case(release,
                                                     observed_stop_ms=release.work_stop_ms + late_work,
                                                     result_accepted=accepted, retired=retired),
                             cleanup=True)
                with self.assertRaisesRegex(Refusal, "^invalid_phase$"):
                    p.recheck_and_consume("A2", A2, 200, 1000)

    def test_public_predicates_dont_expose_raw_request_or_reply_errors(self):
        p, f = self.parent(preflight=True)
        def throw(q, r):
            if q.kind == "independent_nvidia":
                raise ValueError(f"{PATH} {INSTANCE} {UUID}")
            return r
        f.change = throw
        self.refuses(p, "transport", lambda: p.recheck_and_consume("A1", A1, 1000, 1000))
        public = str(p.public_receipt())
        for not_public in (PATH, INSTANCE, UUID, SESSION, A1):
            self.assertNotIn(not_public, public)


if __name__ == "__main__":
    unittest.main()
