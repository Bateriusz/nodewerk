"""Independent, read-only authored-source and runtime evidence checks for NW12A."""
from __future__ import annotations

import ast
import json
from pathlib import Path
import re

import audio_song
import dependency_check
import nwp_package as nwp

from nw12a_side_archive import _MAX_PE, _MAX_PNG, _MAX_TEXT, open_overlay, preview_decodes, sha

_HEX = re.compile(r"[a-f0-9]{64}")
_LUID = re.compile(r"[0-9A-F]{8}:[0-9A-F]{8}")
_ROLE = "nw12a_side_proof.v1"
_PE_EXPECTED = {
    # Locked authored graph blobs and independently collected stock IR digests
    # (no HLSL build or producer import in this Linux receipt verifier).
    "neon-breach": ("neon_breach.nwgraph", "34de427a01f66cfa169c0e6af6956840da8caf77",
                   "cb1b2efdc51db005237ad762b7dd63a299cb2a47f4768b5fb2f5c8c22a67e95f", (1920, 1080), False),
    "orbit-atlas": ("orbit_atlas.nwgraph", "1bddc0e850a64949647e9f1d19e776045ee38f3d",
                    "25c3478f4638cff9be877f8ffd6556c4482f4618ecf3f1fc58ca9d2731a1b01f", (1920, 1080), False),
    "portal-particles": ("portal_particles.nwgraph", "80ffd870bab9285e59923999b56c59562fd772b5",
                         "f9a70a9b5abdc88eddf5377495ecb3d89f306ad20040f66f2b0a4fb3941d4e9b", (320, 180), True),
    "hotel-echo": ("hotel_echo.nwgraph", "ce99785a923d3d018ed163dac438f8b9d594107c",
                   "b3c242a5515fb9b01ab829345cd4284963eb0a100d7b032fecea7f23553b1ebf", (320, 180), True),
}
_EXES = {role: ("neon-breach.exe" if role == "neon-breach" else f"chapters/{role}.exe")
         for role in _PE_EXPECTED}
RELEASE = {**{name: _MAX_PE for name in _EXES.values()},
           **{name: _MAX_TEXT for name in ("PLAY-NEON-BREACH.cmd", "README.txt", "SHA256SUMS.txt", "CUE-TABLE.json")}}
DIAGNOSTIC = {"neon-breach-capture.exe": _MAX_PE, "capture-build.json": _MAX_TEXT}
_TICKS = (192000, 480000, 768000, 960000, 1224000, 1344000,
          1584000, 1824000, 1932000, 1968000, 2112000)
PREVIEW = {**{f"frame-{tick:07d}.png": _MAX_PNG for tick in _TICKS},
           "contact-sheet.png": _MAX_PNG, "capture.log": _MAX_TEXT * 2, "capture-report.json": _MAX_TEXT}
PRODUCER = {**{f"nw12a/release/{name}": mp for name, mp in RELEASE.items()},
            **{f"nw12a/diagnostic/{name}": mp for name, mp in DIAGNOSTIC.items()},
            "nw12a/nw12a-warp-probe.exe": 4 * 1024 * 1024, "nw12a/producer.json": _MAX_TEXT,
            "ci-payload.json": _MAX_TEXT}


def canonical(value) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False).encode()


def typed_json(blob: bytes) -> dict:
    def object_pairs(rows):
        value = {}
        for key, item in rows:
            if key in value:
                raise ValueError("duplicate authority evidence key")
            value[key] = item
        return value

    value = json.loads(blob, object_pairs_hook=object_pairs,
                       parse_constant=lambda value: (_ for _ in ()).throw(ValueError("nonfinite JSON value")))
    if type(value) is not dict:
        raise ValueError("authority evidence must be a strict JSON object")
    return value


def _literal(source: Path, name: str):
    tree = ast.parse(source.read_bytes(), filename=str(source))
    values = [node.value for node in tree.body if isinstance(node, ast.Assign)
              and any(isinstance(t, ast.Name) and t.id == name for t in node.targets)]
    if len(values) != 1:
        raise ValueError("missing exact tracked role declaration")
    # Read candidate source data, never import an authoring/compiler module in the verifier.
    return ast.literal_eval(values[0])


def expected_source(snapshot: Path):
    assets = snapshot / "fixtures/nw12a"
    effects = _literal(snapshot / "tools/audio_demo.py", "EFFECTS")
    chapters = _literal(snapshot / "tools/audio_demo.py", "CHAPTERS")
    if _literal(snapshot / "tools/audio_demo_capture.py", "CAPTURE_TICKS") != _TICKS:
        raise ValueError("tracked count/time for NW12A preview is no longer the reviewed eleven-shot plan")
    story = typed_json((assets / "story.json").read_bytes())
    score = typed_json((assets / "development-score.json").read_bytes())
    ordered = [cue["id"] for cue in story["cues"]]
    if ordered != list(effects) or score["duration_ticks"] != story["duration_ticks"] or score["kind"] != "original_development":
        raise ValueError("NW12A authored source does not match the reviewed interim score/cue scope")
    rows = list(score["notes"])
    for cue in story["cues"]:
        rows.extend([cue["tick"], length, pitch, gain]
                    for length, pitch, gain in effects[cue["id"]])
    events = [{"tick": t, "duration": d, "frequency_millihz": f, "gain": g}
              for t, d, f, g in sorted(rows, key=lambda row: row[0])]
    song = audio_song.compile_song({"version": 1, "duration_ticks": story["duration_ticks"], "events": events})
    roles = {}
    cue_rows = []
    for cue in story["cues"]:
        tick = cue["tick"]
        if type(tick) is not int or tick % 800 or tick < 800:
            raise ValueError("NW12A exact cue tick invalid")
        cue_rows.append({"id": cue["id"], "tick": tick, "sample": tick, "output_frame": tick // 800})
        for phase, dt, rgba in (("before", -800, "00000000"), ("at", 0, "3f800000")):
            roles[f"release:{cue['id']}:{phase}"] = (
                _EXES["neon-breach"], {"tick": tick+dt, "first_pixel": f"{rgba},00000000,00000000,3f800000"})
    for role, (graph, tick) in chapters.items():
        if role not in _PE_EXPECTED or graph != _PE_EXPECTED[role][0]:
            raise ValueError("NW12A chapter graph declaration differs from locked authored role")
        roles[f"chapter:{role}"] = (
            _EXES[role], {"tick": tick, **({"history_tick": tick//400} if role != "orbit-atlas" else {})})
    roles["diagnostic"] = ("neon-breach-capture.exe", {"capture_ticks": list(_TICKS)})
    for graph, expected, *_ in _PE_EXPECTED.values():
        raw = (assets / graph).read_bytes()
        import hashlib
        if hashlib.sha1(f"blob {len(raw)}\0".encode()+raw).hexdigest() != expected:
            raise ValueError("NW12A tracked authored graph changed and requires renewed expectation review")
    return assets, song, roles, cue_rows


def _pe_package(raw: bytes, role: str, expected_nwas: bytes, *, diagnostic: bool = False):
    pe, package_raw, manifest_raw = open_overlay(raw)
    sections = dependency_check.parse_pe64_sections_and_imports(pe)
    imports = sorted({name.lower().removesuffix(".dll") for name in sections.get("imports", [])})
    delayed = sections.get("delay_imports", [])
    if not imports or (not diagnostic and (
        any(re.search(r"(?:ucrtbased|msvcp[0-9]+d|vcruntime[0-9]+_?d|winpix|d3d12sdklayers)", name)
            for name in list(imports) + list(delayed))
    )):
        raise ValueError("NW12A runnable PE has no imports or leaks diagnostic dependencies")
    manifest = typed_json(manifest_raw)
    if json.dumps(manifest, indent=2, sort_keys=True).encode() != manifest_raw:
        raise ValueError("unexpected NW12A canonical manifest bytes")
    claimed = manifest.get("manifest_sha256")
    want = "sha256:v1:" + sha(nwp.canonical_json_bytes({k: v for k, v in manifest.items() if k != "manifest_sha256"}))
    if (claimed != want or (not diagnostic and manifest.get("dependencies_source") != "specialized-pe-imports")
            or (not diagnostic and manifest.get("retained", {}).get("dependencies") != imports)):
        raise ValueError("NW12A embedded manifest/import custody mismatch")
    _, _, ir, dimensions, history = _PE_EXPECTED[role]
    package = nwp.decode_package(package_raw, allow_dev=False)
    if (manifest.get("ir_sha256") != "sha256:v1:" + ir
            or manifest.get("artifact_profile_id") != nwp.COMMON_PROFILE_ID
            or bool(manifest.get("stateful_extension")) != history
            or (bytes(package.audio_song or b"") != (expected_nwas if role == "neon-breach" else b""))):
        raise ValueError("NW12A actual package differs from frozen graph, history or track")
    if history:
        geometry = manifest.get("present_geometry", {})
        if (geometry.get("width"), geometry.get("height")) != dimensions:
            raise ValueError("NW12A History chapter geometry differs from audited source")
    else:
        import struct
        params = {p.name: struct.unpack("<I", p.value)[0] for p in package.parameters
                  if p.name in {"nw05.present.width", "nw05.present.height"} and len(p.value) == 4}
        if (params.get("nw05.present.width"), params.get("nw05.present.height")) != dimensions:
            raise ValueError("NW12A original raster presentation extent changed")
    identity = {"package_sha256": sha(package_raw), "manifest_sha256": sha(manifest_raw),
                "nwas_sha256": sha(expected_nwas if role == "neon-breach" else b""),
                "shader_sha256": {str(s.shader_id): sha(s.blob) for s in package.shaders},
                "width": dimensions[0], "height": dimensions[1]}
    return package_raw, manifest_raw, identity


def verify_cases(inputs: dict, runtime: dict, context: dict, generated: dict, *, snapshot: Path,
                 release_side: dict | None = None, preview_side: dict | None = None) -> None:
    assets, song, roles, cues = expected_source(snapshot)
    receipt = typed_json(inputs["nw12a/producer.json"])
    release = {name: inputs[f"nw12a/release/{name}"] for name in RELEASE}
    diagnostic = {name: inputs[f"nw12a/diagnostic/{name}"] for name in DIAGNOSTIC}
    members = {"release": {name: sha(raw) for name, raw in release.items()},
               "diagnostic": {name: sha(raw) for name, raw in diagnostic.items()}}
    if (canonical(receipt.get("context")) != canonical(context) or receipt.get("role") != _ROLE or receipt.get("runtime_executed") is not False
            or receipt.get("members") != members or typed_json(release["CUE-TABLE.json"]).get("cues") != cues):
        raise ValueError("sealed producer does not match independently enrolled members and authored cues")
    for label in ("README.txt", "PLAY-NEON-BREACH.cmd"):
        if release[label] != (assets / label).read_bytes():
            raise ValueError("runnable packaging instructions differ from tracked source")
    sums = "".join(f"{sha(release[name])}  {name}\n" for name in sorted(set(release)-{"SHA256SUMS.txt"})).encode("ascii")
    if release["SHA256SUMS.txt"] != sums:
        raise ValueError("original NW12A closed release checksum sheet mismatches actual members")
    products = {role: _pe_package(release[path], role, song) for role, path in _EXES.items()}
    release_package = products["neon-breach"]
    diagnostic_pe = diagnostic["neon-breach-capture.exe"]
    if _pe_package(diagnostic_pe, "neon-breach", song, diagnostic=True) != release_package:
        raise ValueError("actual diagnostic PE does not contain exact release package and manifest")
    diagnostic_report = typed_json(diagnostic["capture-build.json"])
    if (diagnostic_report.get("exact_release_payload") != release_package[2]
            or diagnostic_report.get("release_executable_sha256") != sha(release["neon-breach.exe"])
            or diagnostic_report.get("diagnostic_executable_sha256") != sha(diagnostic_pe)
            or diagnostic_report.get("ticks") != list(_TICKS)
            or receipt.get("release_identity") != release_package[2]):
        raise ValueError("original diagnostic qualification predicates are not independently bound")
    program = inputs["nw12a/nw12a-warp-probe.exe"]
    source = (snapshot / "tools/ci/nw12a_warp_probe.cpp").read_bytes()
    if receipt.get("warp_probe") != {"source_sha256": sha(source), "executable_sha256": sha(program)}:
        raise ValueError("wrong independent WARP identity probe source or PE")
    if (canonical(runtime.get("context")) != canonical(context) or canonical(runtime.get("generated")) != canonical(generated)
            or runtime.get("role") != _ROLE
            or runtime.get("physical_execution") is not False or runtime.get("release_identity") != release_package[2]):
        raise ValueError("runtime does not attest those exact transferred original inputs")
    warp = runtime.get("warp", {})
    lid = warp.get("adapter_luid")
    if (warp.get("v") != 1 or warp.get("software") is not True or warp.get("method") != "EnumWarpAdapter"
            or warp.get("feature_level") != "12_0" or warp.get("executable_sha256") != sha(program)
            or type(lid) is not str or not _LUID.fullmatch(lid) or lid == "00000000:00000000"
            or not _HEX.fullmatch(warp.get("stdout_sha256", ""))):
        raise ValueError("runtime WARP identity evidence is incomplete")
    approval = typed_json((snapshot / "ci/nw12a-hosted-admission.v1.json").read_bytes())
    if (set(approval) != {"role", "producer_seconds", "runtime_seconds", "calibration_receipt_sha256"}
            or approval["role"] != _ROLE or not _HEX.fullmatch(approval["calibration_receipt_sha256"])):
        raise ValueError("missing independently reviewed tracked NW12A calibration")
    approved_time = runtime.get("runtime_budget_seconds")
    ran_time = runtime.get("runtime_elapsed_ms")
    if (type(approved_time) is not int or type(ran_time) is not int
            or canonical(approved_time) != canonical(approval["runtime_seconds"])
            or not 1 <= approved_time <= 900 or not 1 <= ran_time <= approved_time * 1000):
        raise ValueError("runtime evidence falls outside admitted bounded execution")
    observed = runtime.get("observations")
    if not isinstance(observed, dict) or set(observed) != set(roles):
        raise ValueError("missing or invented same-runner role attestations")
    for role, (path, fields) in roles.items():
        row = observed[role]
        wanted_pe = diagnostic_pe if role == "diagnostic" else release[path]
        if (type(row) is not dict or type(row.get("exit")) is not int or row["exit"] != 0
                or row.get("manifest") != "1" or row.get("pe_sha256") != sha(wanted_pe)
                or row.get("requested_luid") != lid or row.get("selected_luid") != lid
                or any(canonical(row.get(key)) != canonical(value) for key, value in fields.items())
                or not all(type(row.get(key)) is str and _HEX.fullmatch(row[key])
                           for key in ("stdout_sha256", "stderr_sha256"))):
            raise ValueError(f"unqualified same-process role receipt: {role}")
        if role != "diagnostic" and not re.fullmatch(r"[a-f0-9]{16}", row.get("image_fnv64", "")):
            raise ValueError(f"missing exact fixed-tick probe image: {role}")
    frames = runtime.get("preview_frames")
    hashes = runtime.get("preview_members")
    if (type(frames) is not list or any(type(f) is not dict for f in frames)
            or tuple(f.get("tick") for f in frames) != _TICKS or not isinstance(hashes, dict)
            or set(hashes) != set(PREVIEW)
            or any(type(value) is not str or not _HEX.fullmatch(value) for value in hashes.values())
            or any(hashes.get(f.get("png")) != f.get("png_sha256") or f.get("finite_rgba32f") is not True
                   for f in frames)):
        raise ValueError("runtime did not retain all exact preview metrics")
    if release_side is not None or preview_side is not None:
        if release_side != release or preview_side is None or {k: sha(v) for k,v in preview_side.items()} != hashes:
            raise ValueError("exact standalone release or preview archive differs from original runtime receipts")
        report = typed_json(preview_side["capture-report.json"])
        if report.get("frames") != frames or report.get("status") != "passed" or report.get("binding") != diagnostic_report:
            raise ValueError("standalone preview report does not bind the exact checked release")
        preview_decodes(preview_side, frames, _TICKS, (assets / "glyphs.txt").read_bytes())
