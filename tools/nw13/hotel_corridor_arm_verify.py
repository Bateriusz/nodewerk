"""Static DXIL presence in one independently identified NW-13 export. No I/O.

The caller supplies externally authenticated source, compile and build pins,
never a receipt obtained from the PE. This is not a PE loader, dependency or
build/launch admission, AABB equivalence, or a physical execution witness.
"""
from __future__ import annotations

import hashlib
import json
import struct
from dataclasses import dataclass
from enum import Enum

import nw05_export
import nw13_evidence
import nwp_package as nwp
import offline_shader_pack
from .hotel_corridor_transfer import SOURCE_BLOBS, FRAME_BYTES


# Derived from the pinned five source blobs; guarded by a source replay test.
_GRAPH_IR = "sha256:v1:90de62f25bd13319bb144d705fa4f80a31840539c0a6f98707c42e2744d9431c"
_WORKLOAD = "bb9bba33b705f80d7d401cab76afac0cc3a36b88d6df5aa4fa5468db793c0a6c"
_SONG = "0adedf184f606f0e17114128f26dbb5deb0a825900659f412bd30be1f6721c7f"


@dataclass(frozen=True)
class Key:
    revision: str
    source_blobs: tuple[str, ...]
    slot: str
    artifact_id: int
    run: int
    attempt: int


@dataclass(frozen=True)
class Pins:
    key: Key
    build_origin_sha256: str
    pe_sha256: str
    nwp_sha256: str
    manifest_sha256: str
    nwas_sha256: str
    dxil_sha256: str
    # Canonical JSON digest of the *entire* independently expected target +
    # generated offline payload metadata; not read from the submitted PE.
    lowering_sha256: str


@dataclass(frozen=True)
class Arm:
    key: Key
    build_origin_sha256: str
    pe: bytes
    nwp: bytes
    manifest: bytes


class Status(Enum):
    INVALID = "invalid"
    UNAVAILABLE = "unavailable"
    PINNED_DXIL_PRESENT_ONLY = "pinned_dxil_present_only"


@dataclass(frozen=True)
class StaticDxilObservation:
    status: Status
    pe_sha256: str | None = None
    dxil_sha256: str | None = None
    rva: int | None = None

    def __bool__(self):
        raise TypeError("static byte presence is not build, launch or release admission")


def _hash(b):
    return hashlib.sha256(b).hexdigest()


def _hex(s, size):
    return type(s) is str and len(s) == size and all(c in "0123456789abcdef" for c in s)


def _key(k):
    return (type(k) is Key and _hex(k.revision, 40)
            and type(k.source_blobs) is tuple and len(k.source_blobs) == len(SOURCE_BLOBS)
            and all(type(x) is str and x == y for x, y in zip(k.source_blobs, SOURCE_BLOBS))
            and type(k.slot) is str and k.slot in ("original/dxr-a", "original/dxr-b")
            and all(type(x) is int and 0 < x < 2**64 for x in (k.artifact_id, k.run, k.attempt)))


def _need(condition):
    if not condition:
        raise ValueError("invalid static observation input")


def _unique_pairs(pairs):
    result = {}
    for key, value in pairs:
        _need(key not in result)
        result[key] = value
    return result


def _disjoint(intervals):
    intervals.sort()
    _need(all(a[1] <= b[0] for a, b in zip(intervals, intervals[1:])))


def _sections(pe, image_end):
    """Validate the linked image independently of the missing or available shader."""
    def take(fmt, off):
        size = struct.calcsize(fmt)
        _need(0 <= off <= image_end - size)
        return struct.unpack_from(fmt, pe, off)

    _need(pe[:2] == b"MZ")
    nt, = take("<I", 0x3c)
    _need(nt >= 64 and pe[nt:nt+4] == b"PE\0\0")
    machine, count, _, _, _, optlen, characteristics = take("<HHIIIHH", nt+4)
    opt = nt + 24
    _need(machine == 0x8664 and 0 < count <= 96 and characteristics & 2)
    _need(optlen >= 112 and take("<H", opt)[0] == 0x20b)
    sa, fa = take("<II", opt+32)
    image_size, headers = take("<II", opt+56)
    _need(sa >= fa > 0 and not (sa & (sa-1) or fa & (fa-1)))
    _need((sa >= 4096 and 512 <= fa <= 65536) or (sa < 4096 and fa == sa))
    table = opt + optlen
    _need(table + 40*count <= headers <= image_end and headers <= image_size)
    _need(headers % fa == 0 and image_size % sa == 0)
    raw_ranges, virtual_ranges, eligible = [], [], []
    for i in range(count):
        off = table + 40*i
        vs, va, rs, rp = take("<IIII", off+8)
        flags, = take("<I", off+36)
        if rs:
            _need(rp >= headers and rp % fa == rs % fa == 0 and rp+rs <= image_end)
            raw_ranges.append((rp, rp+rs))
        mapped_span = max(vs, rs)  # reserve aliases incl. section file padding
        if mapped_span:
            _need(va >= headers and va % sa == 0 and va+mapped_span <= image_size)
            if sa < 4096 and rs:
                _need(rp == va)
            virtual_ranges.append((va, va+mapped_span))
        # Never use the alias-check maximum as the admissible byte range.
        end = rp + min(vs, rs)
        if not (flags & 0x40 and flags & 0x40000000) or flags & (0x80000000 | 0x20000000 | 0x80 | 0x02000000):
            continue
        if end > rp:
            eligible.append((rp, end, va))
    _disjoint(raw_ranges)
    _disjoint(virtual_ranges)
    return eligible


def _find_dxil(pe, sections, dxil):
    """Find one whole match across the already checked mapped intervals."""
    hits = []
    for rp, end, va in sections:
        pos = pe.find(dxil, rp, end)
        if pos != -1:
            _need(not hits and pe.find(dxil, pos+1, end) == -1)
            hits.append(va + pos - rp)
    _need(len(hits) == 1)
    return hits[0]


def _manifest(m, revision, package_sha256):
    """Validate supplied claims first. Return claims, not trusted identities."""
    _need(type(m) is dict and m.get("optional_artifact") is True
          and m.get("artifact_profile_id") == nwp.COMMON_PROFILE_ID
          and m.get("artifact_requirements_digest") == nwp.COMMON_REQUIREMENTS_DIGEST
          and m.get("package_sha256") == package_sha256)
    _need(m.get("ir_sha256") == _GRAPH_IR and m.get("format") == "nw09-stateful-link-manifest"
          and _hash(nwp.canonical_json_bytes(m.get("film_workload"))) == _WORKLOAD)
    extent = m.get("present_geometry")
    _need(type(extent) is dict and all(type(extent.get(k)) is int and extent[k] == v
                                      for k, v in (("width", 48), ("height", 27))))
    _need(type(m.get("audio")) is dict and m["audio"].get("song_sha256") == _SONG)
    lower = m.get("film_lowering")
    _need(type(lower) is dict)
    expected = {"feature": "dxr_inline_ray_query", "profile_id": nw13_evidence.RAY_PROFILE_ID,
                "requirements_digest": nw13_evidence.RAY_REQUIREMENTS_DIGEST,
                "lowering": "dxr.inline_ray_query.cs6_5", "shader_model": "6_5",
                "fallback_artifact_id": nw13_evidence.RAY_FALLBACK_ID,
                "capability_provenance": "compile_target_only_not_observed",
                "command_abi_profile": nwp.COMMON_PROFILE_ID, "revision": revision}
    _need(all(type(lower.get(k)) is type(v) and lower[k] == v for k,v in expected.items()))
    # No legacy observed-capability record. Other permitted metadata is from
    # the pinned offline compiler/recipe and checked in its entirety below.
    _need(set(lower) == set(expected) | {"inline_shader_sha256", "inline_shader_bytes", "target_contract", "minimum_requirements", "budgets",
          "runtime_dependencies", "payload_sha256", "bounds_count", "film_workload", "acceleration_builds"})
    _need(lower.get("target_contract") == "nw13.inline-ray-target.v1")
    _need(lower.get("minimum_requirements") == {"feature_level": "12_0", "shader_model": "6_5",
                                               "raytracing_tier": "1_1"})
    budgets = lower.get("budgets")
    _need(type(budgets) is dict and set(budgets) == {"max_ray_length","max_samples","max_bounces","max_as_bytes","max_as_boxes"})
    _need(all(type(budgets[k]) in (int,float) and budgets[k] == v for k, v in
              (("max_ray_length",64),("max_samples",1),("max_bounces",1),
               ("max_as_bytes",16777216),("max_as_boxes",32))))
    _need(lower["runtime_dependencies"] == ["d3d12", "dxgi"]
          and type(lower["payload_sha256"]) is str and lower["payload_sha256"].startswith("sha256:")
          and _hex(lower["payload_sha256"][7:], 64)
          and type(lower["bounds_count"]) is int and 0 < lower["bounds_count"] <= 32
          and _hash(nwp.canonical_json_bytes(lower["film_workload"])) == _WORKLOAD
          and nwp.canonical_json_bytes(lower["acceleration_builds"])
              == nwp.canonical_json_bytes({"bottom": 1, "top": 1, "per_frame": 0}))
    digest = lower["inline_shader_sha256"]
    length = lower["inline_shader_bytes"]
    _need(type(digest) is str and digest.startswith("sha256:") and _hex(digest[7:], 64))
    _need(type(length) is int and length >= 44)  # minimum stock DXIL header
    return digest[7:], length, _hash(nwp.canonical_json_bytes(lower))


def observe(pins: Pins | None, arm: Arm | None, offline_dxil: bytes | None) -> StaticDxilObservation:
    """The offline shader and pins must originate outside the submitted arm."""
    invalid = StaticDxilObservation(Status.INVALID)
    if pins is not None and (type(pins) is not Pins or not _key(pins.key) or not all(
        _hex(s, 64) for s in (pins.build_origin_sha256, pins.pe_sha256, pins.nwp_sha256,
                              pins.manifest_sha256, pins.nwas_sha256, pins.dxil_sha256, pins.lowering_sha256)
    )):
        return invalid
    if pins is not None and pins.nwas_sha256 != _SONG:
        return invalid
    if arm is not None and (type(arm) is not Arm or not _key(arm.key)
                             or not _hex(arm.build_origin_sha256, 64)
                             or not all(type(b) is bytes and b for b in (arm.pe, arm.nwp, arm.manifest))):
        return invalid
    if offline_dxil is not None and (type(offline_dxil) is not bytes or not offline_dxil):
        return invalid
    if pins is not None and arm is not None and (pins.key != arm.key
        or pins.build_origin_sha256 != arm.build_origin_sha256 or
        tuple(map(_hash, (arm.pe, arm.nwp, arm.manifest))) != (pins.pe_sha256, pins.nwp_sha256, pins.manifest_sha256)):
        return invalid
    if pins is not None and offline_dxil is not None and _hash(offline_dxil) != pins.dxil_sha256:
        return invalid
    try:
        if offline_dxil is not None:
            offline_shader_pack.validate_dxil_container(offline_dxil, allow_test_container=False,
                                                        qualified_shader_model="cs_6_5")
        if arm is None:
            return StaticDxilObservation(Status.UNAVAILABLE)
        package, manifest = nw05_export.extract_embedded_package(arm.pe)
        _need(package == arm.nwp and manifest == arm.manifest)  # full manifest, never digest-only footer
        model = nwp.decode_package(package)
        song = model.audio_song
        _need(model.capability.profile_id == nwp.COMMON_PROFILE_ID
              and model.capability.requirements_digest == nwp.COMMON_REQUIREMENTS_DIGEST
              and type(song) is bytes and _hash(song) == _SONG)
        _need(len(model.history) == 1 and model.history[0].element_count == 48 * 27)
        size = {p.name: p.value for p in model.parameters if p.type == "uint" and p.phase == "initialization"}
        _need(size.get("nw05.present.width") == struct.pack("<I", 48)
              and size.get("nw05.present.height") == struct.pack("<I", 27))
        presented = [op.operands[0].value for op in model.frame if op.opcode == "frame.present"]
        _need(len(presented) == 1 and any(r.resource_id == presented[0] and r.kind == "buffer"
              and r.size_bytes == FRAME_BYTES for r in model.resources))
        metadata = json.loads(manifest, object_pairs_hook=_unique_pairs)
        shader_sha, length, lowering_sha = _manifest(metadata, arm.key.revision, _hash(package))
        end = len(arm.pe) - nw05_export.EMBED_FOOTER_SIZE - len(package) - len(manifest)
        sections = _sections(arm.pe, end)
        _need(any(hi - lo >= length for lo, hi, _ in sections))
        # Bind every available pair before reporting a missing independent input.
        if pins is not None:
            _need(shader_sha == pins.dxil_sha256 and lowering_sha == pins.lowering_sha256)
        if offline_dxil is not None:
            _need(shader_sha == _hash(offline_dxil) and length == len(offline_dxil))
            rva = _find_dxil(arm.pe, sections, offline_dxil)
        if pins is None or offline_dxil is None:
            return StaticDxilObservation(Status.UNAVAILABLE)
    except (ValueError, nw05_export.ExportError, struct.error, RecursionError):
        return invalid
    return StaticDxilObservation(Status.PINNED_DXIL_PRESENT_ONLY, pins.pe_sha256, pins.dxil_sha256, rva)
