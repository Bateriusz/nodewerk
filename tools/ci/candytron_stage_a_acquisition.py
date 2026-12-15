"""Inert fake-call contract for Candytron Stage A R1. Never acquires a device.

A future, independently reviewed Windows parent must own the authenticated
transport, monotonic clock, process leases and the origin of each call result.
The doubles demonstrate refusal and custody, not native ABI or RTX evidence.
"""
from contextlib import contextmanager
from dataclasses import dataclass
import hashlib

from candytron_stage_a import (
    CASES, CASE_MS, CLEANUP_MS, FINALIZATION_MS, PREFLIGHT_MS, SESSION_MS,
)
from candytron_stage_a_identity import (
    Dxgi, Nvidia, Stamp, TIER, TOKEN, Windows, _reconcile, location, match, words,
)
from hardware_evidence_devices import PHYSICAL_DEVICE_TIERS

BOUND = 64
# Pinned Windows x64 ABI; these are distinct inputs, not one inferred size.
DETAIL_CB_SIZE, DETAIL_PATH_OFFSET, DEVINFO_CB_SIZE = 8, 4, 32
INVALID_HDEVINFO = (1 << 64) - 1
INVALID_KMT_HANDLE = (1 << 32) - 1
ROOT_IDS = frozenset((r"ACPI\PNP0A03", r"ACPI\PNP0A08", "*PNP0A03", "*PNP0A08"))
NV_FIELDS = ("pci", "bus", "gpu_uuid", "driver", "nonvirtual")
CODES = (
    "not_checked", "preflight_complete", "case_released", "case_retired",
    "invalid_phase", "invalid_clock", "budget", "transport", "call_failed",
    "incomplete_enumeration", "ambiguous_adapter", "invalid_abi",
    "invalid_device", "invalid_root", "invalid_segment", "identity_mismatch",
    "retirement", "control_failed",
)


class Refusal(ValueError):
    def __init__(self, code):
        super().__init__(code)
        self.code = code


def check(ok, code):
    if not ok:
        raise Refusal(code)


def uint(n, high, low=0):
    return type(n) is int and low <= n <= high


def text(s, limit):
    return (type(s) is str and 0 < len(s) <= limit and
            all(32 <= ord(ch) < 127 for ch in s))


@dataclass(frozen=True, repr=False)
class _Generation:
    session: str
    case: str
    token: str | None
    started_ms: int


@dataclass(frozen=True, repr=False)
class Call:
    phase: _Generation
    kind: str
    args: tuple
    started_ms: int
    deadline_ms: int


@dataclass(frozen=True, repr=False)
class Reply:
    call: Call
    status: str
    data: object = None


@dataclass(frozen=True, repr=False)
class Release:
    role: str
    token: str
    released_ms: int
    work_stop_ms: int
    cleanup_stop_ms: int
    private_pins: tuple
    private_identity: str


@dataclass(frozen=True, repr=False)
class _PrivateIdentity:
    digest: str
    pins: tuple
    root: tuple


class _Collector:
    def __init__(self, exchange, now, generation, work_stop, cleanup_stop):
        self.exchange, self.now = exchange, now
        self.work_stop, self.cleanup_stop = work_stop, cleanup_stop
        self.phase = generation
        self.cleanup_fault = None

    def call(self, kind, *args, status="OK", cleanup=False, owned=None):
        deadline = self.cleanup_stop if cleanup else self.work_stop
        start = self.now()
        check(start <= deadline, "retirement" if cleanup else "budget")
        request = Call(self.phase, kind, args, start, deadline)
        try:
            reply = self.exchange(request)
        except Exception:
            raise Refusal("retirement" if cleanup else "transport") from None
        check(type(reply) is Reply and reply.call is request,
              "retirement" if cleanup else "transport")
        check(type(reply.status) is str, "invalid_abi")
        # Record an authentic successful owned return before any deadline
        # rejection or parsing of its remaining output fields.
        if owned is not None and reply.status == status:
            data = reply.data
            if kind == "D3DKMTOpenAdapterFromDeviceName":
                data = data[0] if type(data) is tuple and data else None
            check(uint(data, owned[1] - 1, 1), "invalid_abi")
            owned[0].append(data)
        check(self.now() <= deadline, "retirement" if cleanup else "budget")
        if status is not None:
            check(reply.status == status, "retirement" if cleanup else "call_failed")
            return reply.data
        return reply

    @contextmanager
    def held(self, opening, closing, args, status, limit):
        owned = []
        first = None
        try:
            yield self.call(opening, *args, status=status, owned=(owned, limit))
        except BaseException as exc:
            first = exc
            raise
        finally:
            if owned:
                try:
                    check(self.call(closing, owned[0], status=status, cleanup=True) is None,
                          "retirement")
                except Refusal:
                    self.cleanup_fault = "retirement"
                    if first is None:
                        raise Refusal("retirement") from None

    def rows(self, op, end, *args):
        for index in range(BOUND + 1):
            reply = self.call(op, *args, index, status=None)
            if reply.status == end and reply.data is None:
                return
            check(reply.status == "OK" and index < BOUND, "incomplete_enumeration")
            yield reply.data

    def instance(self, devinst):
        check(uint(devinst, 0xFFFFFFFF, 1), "invalid_device")
        value = self.call("CM_Get_Device_IDW", devinst, status="CR_SUCCESS")
        check(text(value, 199), "invalid_device")
        return value

    def prop(self, devinst, key, kinds, limit, code):
        result = self.call("CM_Get_DevNode_PropertyW", devinst, key, 4, status=None)
        check(result.status == "CR_SUCCESS", code)
        value = result.data
        check(type(value) is tuple and len(value) == 3 and
              type(value[0]) is str and value[0] in kinds and uint(value[1], 4, 4) and
              uint(value[2], limit), code)
        return value[2]

    def leaf(self, devinst):
        check(self.call("pci_bus_type", devinst, status="CR_SUCCESS") is True,
              "invalid_device")
        integer = ("DEVPROP_TYPE_UINT32", "DEVPROP_TYPE_INT32")
        bus = self.prop(devinst, "DEVPKEY_Device_BusNumber", integer, 255, "invalid_abi")
        address = self.prop(devinst, "DEVPKEY_Device_Address", integer, 0xFFFFFFFF, "invalid_abi")
        slot, function = divmod(address, 1 << 16)
        check(slot <= 31 and function <= 7, "invalid_abi")
        seen, roots = {devinst}, []
        for _ in range(BOUND):
            reply = self.call("CM_Get_Parent", devinst, status=None)
            if reply.status == "CR_NO_SUCH_DEVNODE" and reply.data is None:
                # The adapter must independently distinguish actual tree root
                # from a disappearing devnode; a generic failure is not EOF.
                check(self.call("at_tree_root", devinst, status="CR_SUCCESS") is True,
                      "invalid_root")
                break
            devinst = reply.data
            check(reply.status == "CR_SUCCESS" and uint(devinst, 0xFFFFFFFF, 1) and
                  devinst not in seen, "invalid_root")
            seen.add(devinst)
            ids = self.call("hardware_ids", devinst, status="CR_SUCCESS")
            check(type(ids) is tuple and len(ids) <= BOUND and
                  all(text(x, 199) for x in ids), "invalid_root")
            if ROOT_IDS.intersection(x.upper() for x in ids):
                roots.append((devinst, self.instance(devinst)))
        else:
            raise Refusal("invalid_root")
        check(len(roots) == 1, "invalid_root")
        segment = self.prop(roots[0][0], "DEVPKEY_PciRootBus_Segment",
                            ("DEVPROP_TYPE_UINT32",), 65535, "invalid_segment")
        return (segment, bus, slot, function), roots[0]

    def collect(self, session):
        registry = PHYSICAL_DEVICE_TIERS[TIER]
        target = (registry["vendor_id"], registry["device_id"])
        found = []
        for descriptor in self.rows("dxgi_enum", "DXGI_ERROR_NOT_FOUND"):
            check(type(descriptor) is tuple and len(descriptor) == 4, "invalid_abi")
            luid, pci, version, software = descriptor
            check(words(pci, (65535, 65535, 0xFFFFFFFF), nonzero=False) and
                  words(luid, (0xFFFFFFFF, 0xFFFFFFFF), nonzero=False) and
                  type(software) is bool, "invalid_abi")
            if not software and pci[:2] == target:
                found.append(descriptor)
        check(len(found) == 1, "ambiguous_adapter")
        luid, pci, version, _ = found[0]
        check(any(luid), "invalid_device")
        witnesses = []
        with self.held("setup_open_present_display", "setup_destroy",
                       ("GUID_DISPLAY_DEVICE_ARRIVAL", "DIGCF_PRESENT|DIGCF_DEVICEINTERFACE"),
                       "OK", INVALID_HDEVINFO) as info_set:
            seen, paths = set(), set()
            for item in self.rows("setup_enum", "ERROR_NO_MORE_ITEMS", info_set):
                check(uint(item, 0xFFFFFFFF) and item not in seen, "invalid_abi")
                seen.add(item)
                size = self.call("setup_detail_size", info_set, item, status="ERROR_INSUFFICIENT_BUFFER")
                check(uint(size, 4096, DETAIL_CB_SIZE), "invalid_abi")
                detail = self.call("setup_detail", info_set, item, size,
                                   DETAIL_CB_SIZE, DETAIL_PATH_OFFSET, DEVINFO_CB_SIZE)
                check(type(detail) is tuple and len(detail) == 6, "invalid_abi")
                header, offset, devinfo, used, path, devinst = detail
                check(all(uint(x, y, y) for x, y in (
                    (header, DETAIL_CB_SIZE), (offset, DETAIL_PATH_OFFSET),
                    (devinfo, DEVINFO_CB_SIZE), (used, size),
                )), "invalid_abi")
                check(text(path, 2045) and offset + 2 * (len(path) + 1) <= used and
                      uint(devinst, 0xFFFFFFFF, 1) and path not in paths, "invalid_abi")
                paths.add(path)
                with self.held("D3DKMTOpenAdapterFromDeviceName", "D3DKMTCloseAdapter",
                               (path,), "STATUS_SUCCESS", INVALID_KMT_HANDLE) as opened:
                    check(type(opened) is tuple and len(opened) == 2 and
                          words(opened[1], (0xFFFFFFFF, 0xFFFFFFFF), nonzero=False) and
                          any(opened[1]), "invalid_abi")
                    if opened[1] != luid:
                        continue
                    handle = opened[0]
                    count = self.call("D3DKMTQueryAdapterInfo", handle,
                                      "KMTQAITYPE_PHYSICALADAPTERCOUNT",
                                      "D3DKMT_PHYSICAL_ADAPTER_COUNT", 4, status="STATUS_SUCCESS")
                    check(uint(count, 1, 1), "ambiguous_adapter")
                    bdf = self.call("D3DKMTQueryAdapterInfo", handle, "KMTQAITYPE_ADAPTERADDRESS",
                                    "D3DKMT_ADAPTERADDRESS", 12, status="STATUS_SUCCESS")
                    check(words(bdf, (255, 31, 7), nonzero=False), "invalid_abi")
                    witnesses.append((devinst, bdf))
        check(len(witnesses) == 1, "ambiguous_adapter")
        devinst, bdf = witnesses[0]
        dx_instance = self.instance(devinst)
        cim = self.call("cim_target")
        check(type(cim) is tuple and len(cim) == 1 and type(cim[0]) is tuple and
              len(cim[0]) == 4 and text(cim[0][0], 199), "invalid_device")
        supplied_instance, win_pci, win_driver, build = cim[0]
        win_devinst = self.call("CM_Locate_DevNodeW", supplied_instance, "CM_LOCATE_DEVNODE_NORMAL",
                                status="CR_SUCCESS")
        win_instance = self.instance(win_devinst)
        check(win_devinst == devinst and win_instance == dx_instance and
              supplied_instance.upper() == win_instance.upper(), "identity_mismatch")
        dx_bus, dx_root = self.leaf(devinst)
        win_bus, win_root = self.leaf(win_devinst)
        check(dx_root == win_root and dx_bus == win_bus and dx_bus[1:] == bdf, "identity_mismatch")
        nv = self.call("independent_nvidia")
        check(type(nv) is tuple and len(nv) == 1 and type(nv[0]) is tuple and
              len(nv[0]) == len(NV_FIELDS), "invalid_device")
        fields = {}
        for pair in nv[0]:
            check(type(pair) is tuple and len(pair) == 2 and type(pair[0]) is str and
                  pair[0] in NV_FIELDS and pair[0] not in fields, "invalid_device")
            fields[pair[0]] = pair[1]
        check(len(fields) == len(NV_FIELDS), "invalid_device")
        try:
            check(location(fields["bus"]) == win_bus, "identity_mismatch")
            # All records exist only inside this completed synchronous, request-
            # bound snapshot. These stamps do not authenticate a raw source.
            stamp = Stamp(session, self.now())
            bus = "{:04x}:{:02x}:{:02x}.{:x}"
            result = _reconcile(Nvidia(stamp, **fields),
                Windows(stamp, win_pci, win_driver, build, bus.format(*win_bus),
                        hashlib.sha256(win_instance.encode("ascii")).hexdigest()),
                Dxgi(stamp, pci, luid, version, False, bus.format(*dx_bus),
                     hashlib.sha256(dx_instance.encode("ascii")).hexdigest()))
        except ValueError:
            raise Refusal("identity_mismatch") from None
        check(self.call("dxgi_factory_current") is True, "identity_mismatch")
        return _PrivateIdentity(result["identity_sha256"], result["worker_pins"], dx_root)


class Parent:
    """Single synchronous parent; one admitted case or terminal fault at a time."""
    def __init__(self, session, clock_ms, exchange):
        check(match(TOKEN, session), "invalid_phase")
        self._session, self._clock, self._exchange = session, clock_ms, exchange
        self._last = 0
        self._baseline = self._pending = None
        self._busy = False
        self._used = {session}
        self._index = 0
        self._fault = self._cleanup_fault = None
        self._state = "not_checked"

    def _now(self):
        try:
            now = self._clock()
        except Exception:
            raise Refusal("invalid_clock") from None
        check(uint(now, SESSION_MS, self._last), "invalid_clock")
        self._last = now
        return now

    @contextmanager
    def _transition(self):
        check(not self._busy and self._fault is None, "invalid_phase")
        self._busy = True
        try:
            yield
        except Refusal as fault:
            self._fault = fault.code
            raise
        finally:
            self._busy = False

    def _collect(self, phase, stop, clean):
        collector = _Collector(self._exchange, self._now, phase, stop, clean)
        try:
            return collector.collect(self._session)
        finally:
            if collector.cleanup_fault is not None:
                self._cleanup_fault = collector.cleanup_fault

    def preflight(self):
        with self._transition():
            check(self._baseline is None, "invalid_phase")
            phase = _Generation(self._session, "preflight", None, self._now())
            self._baseline = self._collect(phase, PREFLIGHT_MS - CLEANUP_MS, PREFLIGHT_MS)
            check(self._now() <= PREFLIGHT_MS, "budget")
            self._state = "preflight_complete"

    def recheck_and_consume(self, role, token, acquisition_ms, probe_ms):
        with self._transition():
            check(self._baseline is not None and self._pending is None and
                  self._index < len(CASES) and role == CASES[self._index].role and
                  match(TOKEN, token) and token not in self._used, "invalid_phase")
            start = self._now()
            work = CASE_MS - CLEANUP_MS
            remaining = len(CASES) - self._index - 1
            outer_case_stop = SESSION_MS - FINALIZATION_MS - remaining * CASE_MS
            case_stop = min(start + CASE_MS, outer_case_stop)
            check(case_stop == start + CASE_MS and
                  uint(acquisition_ms, work, 1) and uint(probe_ms, work, 1) and
                  acquisition_ms + probe_ms <= work, "budget")
            stop = start + acquisition_ms
            acquisition_tail = min(stop + CLEANUP_MS, case_stop - probe_ms - CLEANUP_MS)
            phase = _Generation(self._session, role, token, start)
            current = self._collect(phase, stop, acquisition_tail)
            check(current == self._baseline, "identity_mismatch")
            now = self._now()
            check(now <= stop and now + probe_ms + CLEANUP_MS <= case_stop, "budget")
            work_stop = now + probe_ms
            cleanup_stop = min(work_stop + CLEANUP_MS, case_stop, outer_case_stop)
            self._used.add(token)
            self._pending = Release(role, token, now, work_stop, cleanup_stop,
                                    current.pins, current.digest)
            self._state = "case_released"
            return self._pending

    def complete_case(self, release, *, observed_stop_ms, result_accepted, retired):
        with self._transition():
            check(self._pending is not None and release is self._pending, "invalid_phase")
            if not uint(observed_stop_ms, release.work_stop_ms, release.released_ms):
                work_fault = "budget"
            else:
                work_fault = None if result_accepted is True else "control_failed"
            try:
                now = self._now()
            except Refusal as fault:
                self._cleanup_fault = "retirement"
                raise Refusal(work_fault or fault.code) from None
            if type(observed_stop_ms) is int and observed_stop_ms > now:
                work_fault = "budget"
            if retired is not True or now > release.cleanup_stop_ms:
                self._cleanup_fault = "retirement"
            if work_fault or self._cleanup_fault:
                raise Refusal(work_fault or self._cleanup_fault)
            self._pending = None
            self._index += 1
            self._state = "case_retired"

    def public_receipt(self):
        code = self._fault or self._state
        receipt = {"predicate": code if code in CODES else "transport",
                   "historical_runtime_match": "unknown"}
        if self._cleanup_fault == "retirement":
            receipt["cleanup_predicate"] = "retirement"
        return receipt
