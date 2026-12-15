"""Reconcile trusted, normalized read-only Stage A adapter observations.

Does not acquire evidence, prove physical hosting, grant launch authorization,
or reuse a historical LUID. The supervisor must authenticate and collect all
three observations inside its admitted preflight and recheck before release.
"""
from dataclasses import dataclass
import hashlib
import json
import re
import uuid

from candytron_stage_a import PREFLIGHT_MS
from hardware_evidence_devices import PHYSICAL_DEVICE_TIERS, physical_device_tier

TIER = "desktop_blackwell_representative"
TOKEN = re.compile(r"[a-f0-9]{32}")
BUS = re.compile(r"[a-f0-9]{4,8}:[a-f0-9]{2}:[a-f0-9]{2}\.[0-7]", re.I)
INSTANCE = re.compile(r"[a-f0-9]{64}")
GPU_UUID = re.compile(r"GPU-[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}", re.I)
WIN_DRIVER = re.compile(r"[0-9]{1,5}\.[0-9]{1,5}\.[0-9]{1,5}\.[0-9]{4}")
NV_DRIVER = re.compile(r"[0-9]{3}\.[0-9]{2}")
OS_BUILD = re.compile(r"10\.0\.[0-9]{5}\.[0-9]{1,6}")
MAX_PCI = (0xFFFF, 0xFFFF, 0xFFFFFFFF)


@dataclass(frozen=True)
class Stamp:
    session: str
    observed_ms: int


@dataclass(frozen=True)
class Nvidia:
    stamp: Stamp
    pci: tuple[int, int, int]  # vendor, device, subsystem in DXGI word order
    bus: str
    gpu_uuid: str
    driver: str
    nonvirtual: bool


@dataclass(frozen=True)
class Windows:
    stamp: Stamp
    pci: tuple[int, int, int]
    driver: str
    os_build: str
    bus: str
    instance_sha256: str


@dataclass(frozen=True)
class Dxgi:
    stamp: Stamp
    pci: tuple[int, int, int]
    luid: tuple[int, int]  # high, low as unsigned words
    driver_words: tuple[int, int, int, int]
    software: bool
    # Authenticated OS location and Windows instance mapped to this exact LUID.
    bus: str
    instance_sha256: str


def need(ok, what):
    if not ok:
        raise ValueError(what)


def match(pattern, value):
    return type(value) is str and pattern.fullmatch(value) is not None


def words(value, maxima, *, nonzero=True):
    return (type(value) is tuple and len(value) == len(maxima)
            and all(type(n) is int and (1 if nonzero else 0) <= n <= m
                    for n, m in zip(value, maxima)))


def location(value):
    need(match(BUS, value), "invalid or absent full PCI location")
    domain, bus, slot_fun = value.split(":")
    slot, function = slot_fun.split(".")
    numbers = tuple(int(part, 16) for part in (domain, bus, slot, function))
    need(numbers[0] <= 0xFFFF and numbers[2] <= 31, "invalid PCI location domain or slot")
    return numbers


def reconcile(session, now_ms, nvidia, windows, dxgi):
    """Produce private pins for the worker and separate non-identifying public facts.

    Inputs are closed tuples so cardinality remains explicit. Missing, ambiguous
    or stale inputs are not authorization to guess an adapter. Reported parity is
    among these observations, never a comparison with an earlier incident.
    The collector must use the Windows instance and full PCI location obtained
    from the OS for this exact LUID, not populate Dxgi fields from NVIDIA or
    copy the Windows record without proving the OS relation.
    """
    need(match(TOKEN, session) and type(now_ms) is int and 0 <= now_ms <= PREFLIGHT_MS,
         "invalid current preflight identity")
    need(all(type(seq) is tuple and len(seq) == 1 and type(seq[0]) is record
             for seq, record in ((nvidia, Nvidia), (windows, Windows), (dxgi, Dxgi))),
         "ambiguous or missing adapter observation")
    rows = (nvidia[0], windows[0], dxgi[0])
    for row in rows:
        stamp = row.stamp
        need(type(stamp) is Stamp and stamp.session == session and type(stamp.observed_ms) is int
             and 0 <= stamp.observed_ms <= now_ms, "foreign or stale adapter observation")
    return _reconcile(*rows)


def _reconcile(nv, win, dx):
    """Identity comparison only; the acquisition parent owns provenance and time."""
    session = nv.stamp.session
    for row in (nv, win, dx):
        need(words(row.pci, MAX_PCI), "invalid adapter PCI identity")
    target = PHYSICAL_DEVICE_TIERS[TIER]
    need(nv.pci == win.pci == dx.pci and physical_device_tier(*dx.pci[:2]) == TIER
         and dx.pci[:2] == (target["vendor_id"], target["device_id"]),
         "adapter sources or registry tier disagree")
    need(nv.nonvirtual is True and dx.software is False
         and words(dx.luid, (0xFFFFFFFF, 0xFFFFFFFF), nonzero=False) and any(dx.luid),
         "adapter is not an explicit hardware device")
    bdf = location(nv.bus)
    need(bdf == location(win.bus) == location(dx.bus)
         and match(INSTANCE, win.instance_sha256) and any(c != "0" for c in win.instance_sha256)
         and win.instance_sha256 == dx.instance_sha256, "adapter instance binding disagrees")
    need(match(GPU_UUID, nv.gpu_uuid)
         and uuid.UUID(nv.gpu_uuid[4:]).int not in (0, (1 << 128) - 1), "missing stable adapter identity")
    need(match(WIN_DRIVER, win.driver) and match(NV_DRIVER, nv.driver)
         and match(OS_BUILD, win.os_build), "invalid current runtime identity")
    wddm = tuple(int(part) for part in win.driver.split("."))
    tail = "".join(win.driver.split(".")[-2:])[-5:]
    need(words(dx.driver_words, (0xFFFF,) * 4, nonzero=False) and dx.driver_words == wddm
         and any(wddm) and nv.driver == tail[:3] + "." + tail[3:], "adapter driver sources disagree")
    # Salted by the fresh invocation ID, the digest is a session pin only; the
    # raw LUID/UUID and PCI bus never belong in the sanitized public receipt.
    private = dict(session=session, luid=dx.luid, pci=dx.pci, uuid=nv.gpu_uuid.lower(),
                   bus=bdf, instance=win.instance_sha256, wddm=wddm, os_build=win.os_build, driver=nv.driver)
    body = json.dumps(private, sort_keys=True, separators=(",", ":")).encode("ascii")
    driver_quad = sum(part << (16 * (3 - i)) for i, part in enumerate(dx.driver_words))
    return dict(identity_sha256=hashlib.sha256(body).hexdigest(),
                worker_pins=tuple(f"{n:x}" for n in (*dx.luid, *dx.pci, driver_quad)),
                public=dict(tier=TIER, os_build=win.os_build, nvidia_driver=nv.driver,
                            historical_runtime_match="unknown"))
