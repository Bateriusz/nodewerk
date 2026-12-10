"""Independent, read-only authored-source and runtime evidence checks for NW12A."""
from __future__ import annotations

import ast
import json
import math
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
                    "25c3478f4638cff9be877f8ffd6556c4482f4618ecf3f1fc58ca9d2731a1b01f", (640, 360), False),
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


def _scene_source_hashes(assets: Path, authoring: Path, story: dict, finale_raw: bytes) -> dict:
    """Rebuild authored ASCII inputs, not DXIL; no authoring module is executed."""
    names = {2: "neon_breach_instances.hlsl", 6: "neon_breach_scene_vs.hlsl",
             7: "neon_breach_scene_ps.hlsl", 9: "neon_breach_tonemap.hlsl"}
    if _literal(authoring, "STORY_SHADER_FILES") != names:
        raise ValueError("wrong tracked NW12A authored shader role names")
    glyphs = {" ": (0,) * 7}
    for line in (assets / "glyphs.txt").read_bytes().decode("ascii").splitlines():
        character, encoded = line.split()
        bits = bytes.fromhex(encoded)
        if len(character) != 1 or character in glyphs or len(bits) != 7 or any(x > 31 for x in bits):
            raise ValueError("invalid tracked NW12A authored glyph")
        glyphs[character] = bits
    charset = sorted(glyphs)
    titles = _literal(authoring, "TITLES")
    finale = finale_raw.decode("ascii").splitlines()
    if (type(titles) is not tuple or len(finale) != 4
            or any(type(line) is not str or not 1 <= len(line) <= 46
                   or any(c not in glyphs for c in line) for line in [*titles, *finale])):
        raise ValueError("invalid tracked NW12A authored title/finale")
    all_titles = (*titles, *finale)
    width = max(map(len, all_titles))
    glyph_rows = ",".join(f"{b}u" for c in charset for b in glyphs[c])
    letters = ",".join(f"{charset.index(c)}u" for line in all_titles for c in line.ljust(width))
    segments = story["visual_segments"]
    tail = _literal(authoring, "CUE_TAIL")
    if type(tail) is not int or tail != 3200 or len(segments) != 5:
        raise ValueError("unexpected tracked NW12A story segmentation")
    rows = [f"static const uint CUE_{p['id'].upper()} = {p['tick']}u;" for p in story["cues"]]
    rows += [f"static const uint STORY_{k} = {x['start']}u;"
             for k, x in zip(("SLOW", "FREEZE", "REVERSE", "FORWARD"), segments[1:], strict=True)]
    rows += [f"static const uint STORY_DURATION = {story['duration_ticks']}u;",
             f"static const uint STORY_FINALE_TEXT = {len(titles)}u;",
             "float StorySeconds(uint tick) { return float(tick)/48000.0; }",
             "float CuePulse(uint tick,uint cue) {",
             f"    if (tick<cue || tick-cue>={tail}u) return 0.0;",
             f"    return 1.0-float(tick-cue)/{tail}.0;",
             "}", "uint StoryMotionTick(uint tick) {"]
    position = 0
    prior_end = 0
    for item in segments:
        if type(item) is not dict or set(item) != {"start", "end", "rate_numerator", "rate_denominator"} or any(
            type(value) is not int for value in item.values()
        ):
            raise ValueError("noncanonical tracked NW12A visual segment")
        start, end, n, d = (item[key] for key in ("start", "end", "rate_numerator", "rate_denominator"))
        if prior_end != start or end <= start or d not in (1, 2, 4) or abs(n) > d or (end-start) % d:
            raise ValueError("noncontiguous tracked NW12A visual segment")
        rows.append(f"    if(tick<={end}u) return uint({position} + int((tick-{start}u)/{d}u)*({n}));")
        prior_end = end
        position += (end-start)//d*n
    if prior_end != story["duration_ticks"]:
        raise ValueError("tracked NW12A score and visual spans disagree")
    rows += [f"    return {position}u;", "}",
             f"static const uint StoryGlyphs[{len(charset)*7}] = {{ {glyph_rows} }};",
             f"static const uint StoryLetters[{len(all_titles)*width}] = {{ {letters} }};",
             "float StoryText(float2 uv, float2 origin, uint title) {",
             "    float2 p=(uv-origin)*float2(320.0,195.0);",
             f"    if(p.x<0.0 || p.y<0.0 || p.x>={width*6}.0 || p.y>=7.0) return 0.0;",
             "    uint px=uint(p.x); uint row=uint(p.y);",
             f"    uint glyph=StoryLetters[title*{width}u + px/6u];",
             "    uint col=px%6u; if(col==5u) return 0.0;",
             "    return float((StoryGlyphs[glyph*7u+row]>>(4u-col)) & 1u);", "}"]
    header = "\n".join(rows) + "\n"
    common = (assets / "neon_breach_scene.hlsli").read_text(encoding="ascii")
    claims = {}
    for shader_id, name in names.items():
        text = (assets / name).read_text(encoding="ascii").replace('#include "neon_breach_scene.hlsli"', common)
        if "#include" in text:
            raise ValueError("unexpected tracked NW12A shader includes")
        claims[str(shader_id)] = sha((header + text).encode("ascii"))
    return claims


def _cue_expectation(assets: Path, authoring: Path, story: dict, score: dict, cues: list, nwas: bytes):
    finale_raw = (assets / "finale.txt").read_bytes()
    return {"format": "nodewerk-demo-cue-table", "version": 1,
            "baseline": _literal(authoring, "BASELINE"), "baseline_tree": _literal(authoring, "BASELINE_TREE"),
            "duration_ticks": story["duration_ticks"], "sample_rate": 48000, "frame_ticks": 800,
            "score_kind": score["kind"],
            "presentation": {"width": 1920, "height": 1080, "instances": 1024,
                             "renderer": "existing_indexed_instanced_3d", "rtx": False},
            "scene_source_sha256": _scene_source_hashes(assets, authoring, story, finale_raw),
            "finale_sha256": sha(finale_raw), "nwas_sha256": sha(nwas), "cues": cues}


def _verify_preview_frames(frames, hashes):
    """Validate hosted structured receipts in either mode, not unobserved pixels."""
    fields = {"tick", "seconds", "png", "width", "height", "rgba32f_sha256",
              "png_sha256", "finite_rgba32f", "rgb_min", "rgb_max",
              "interior_distinct_colors", "interior_sha256", "rgb8_sha256"}
    if (type(frames) is not list or len(frames) != len(_TICKS)
            or type(hashes) is not dict or set(hashes) != set(PREVIEW)
            or any(type(h) is not str or not _HEX.fullmatch(h) for h in hashes.values())):
        raise ValueError("runtime did not retain exact NW12A preview member inventory")
    digests = ("png_sha256", "rgb8_sha256", "rgba32f_sha256", "interior_sha256")
    raw_derivatives, png_derivatives, rgb8_derivatives = {}, {}, {}
    interior_colors = {}
    visible = False
    for tick, frame in zip(_TICKS, frames, strict=True):
        name = f"frame-{tick:07d}.png"
        if (type(frame) is not dict or set(frame) != fields
                or type(frame["tick"]) is not int or frame["tick"] != tick
                or type(frame["seconds"]) is not float or frame["seconds"] != tick / 48000
                or frame["png"] != name or hashes[name] != frame["png_sha256"]
                or type(frame["width"]) is not int or frame["width"] != 1920
                or type(frame["height"]) is not int or frame["height"] != 1080
                or frame["finite_rgba32f"] is not True
                or not all(type(frame[x]) is str and _HEX.fullmatch(frame[x])
                           for x in digests)):
            raise ValueError("wrong exact NW12A preview tick, FHD shape, member or frame receipt")
        low, high = frame["rgb_min"], frame["rgb_max"]
        colors = frame["interior_distinct_colors"]
        if (any(type(v) not in (int, float) or abs(v) > 3.4028234663852886e38 or not math.isfinite(v)
                for v in (low, high))
                or low > high or type(colors) is not int):
            raise ValueError("invalid bounded NW12A preview metrics")
        # Match the sanctioned producer's clamp and nearest-even round. An
        # interval mapping to n RGB8 channel values can yield at most n**3 colors.
        qmin, qmax = (round(min(1.0, max(0.0, v)) * 255) for v in (low, high))
        if not 1 <= colors <= min(128 * 72, (qmax - qmin + 1) ** 3):
            raise ValueError("NW12A preview interior colors exceed the quantized RGB8 bound")
        # Two separately authenticated tick/member records can have identical
        # pixels. Repeated interior bytes cannot have different color counts.
        same = interior_colors.setdefault(frame["interior_sha256"], colors)
        if same != colors:
            raise ValueError("NW12A preview interior digest has contradictory color counts")
        # Each edge is forward-only: quantization (including ignored alpha)
        # and interior sampling are lossy, so matching derivatives do not
        # imply matching input digests.
        rgb8 = frame["rgb8_sha256"]
        for known, identity, derivative, description in (
            (raw_derivatives, frame["rgba32f_sha256"], (low, high, rgb8), "RGBA32F extrema/RGB8"),
            (png_derivatives, frame["png_sha256"], rgb8, "PNG/RGB8"),
            (rgb8_derivatives, rgb8, frame["interior_sha256"], "RGB8/interior"),
        ):
            if known.setdefault(identity, derivative) != derivative:
                raise ValueError(f"NW12A preview contradictory {description} derivation")
        visible |= colors > 1
    if not visible or len(interior_colors) < 2:
        raise ValueError("uniform or unchanged NW12A preview interiors")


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
    return assets, song, roles, _cue_expectation(assets, snapshot / "tools/audio_demo.py", story, score, cue_rows, song)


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


def _tracked_calibration(snapshot: Path) -> dict:
    approval = typed_json((snapshot / "ci/nw12a-hosted-admission.v1.json").read_bytes())
    if (set(approval) != {"role", "producer_seconds", "runtime_seconds", "calibration_receipt_sha256"}
            or approval["role"] != _ROLE or not _HEX.fullmatch(approval["calibration_receipt_sha256"])):
        raise ValueError("missing independently reviewed tracked NW12A calibration")
    return approval


def verify_cases(inputs: dict, runtime: dict, context: dict, generated: dict, *, snapshot: Path,
                 release_side: dict | None = None, preview_side: dict | None = None) -> None:
    assets, song, roles, authored = expected_source(snapshot)
    receipt = typed_json(inputs["nw12a/producer.json"])
    release = {name: inputs[f"nw12a/release/{name}"] for name in RELEASE}
    diagnostic = {name: inputs[f"nw12a/diagnostic/{name}"] for name in DIAGNOSTIC}
    members = {"release": {name: sha(raw) for name, raw in release.items()},
               "diagnostic": {name: sha(raw) for name, raw in diagnostic.items()}}
    if (canonical(receipt.get("context")) != canonical(context) or receipt.get("role") != _ROLE or receipt.get("runtime_executed") is not False
            or receipt.get("members") != members):
        raise ValueError("sealed producer does not match independently enrolled members")
    if canonical(typed_json(release["CUE-TABLE.json"])) != canonical(authored):
        raise ValueError("NW12A complete authored cue/score/finale/shader-source commitment disagrees")
    for label in ("README.txt", "PLAY-NEON-BREACH.cmd"):
        if release[label] != (assets / label).read_bytes():
            raise ValueError("runnable packaging instructions differ from tracked source")
    sums = "".join(f"{sha(release[name])}  {name}\n" for name in sorted(set(release)-{"SHA256SUMS.txt"})).encode("ascii")
    if release["SHA256SUMS.txt"] != sums:
        raise ValueError("original NW12A closed release checksum sheet mismatches actual members")
    products = {role: _pe_package(release[path], role, song) for role, path in _EXES.items()}
    release_package = products["neon-breach"]
    if (release_package[2]["nwas_sha256"] != authored["nwas_sha256"]
            or not set(authored["scene_source_sha256"]).issubset(release_package[2]["shader_sha256"])):
        raise ValueError("NW12A authored score or scoped shader roles are absent from actual package")
    # Linux verifies tracked source commitments and actual package shader byte IDs;
    # their relationship still depends on reviewed producer build custody, not Linux recompilation.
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
    approval = _tracked_calibration(snapshot)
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
    _verify_preview_frames(frames, hashes)
    if release_side is not None or preview_side is not None:
        if release_side != release or preview_side is None or {k: sha(v) for k,v in preview_side.items()} != hashes:
            raise ValueError("exact standalone release or preview archive differs from original runtime receipts")
        report = typed_json(preview_side["capture-report.json"])
        if report.get("frames") != frames or report.get("status") != "passed" or report.get("binding") != diagnostic_report:
            raise ValueError("standalone preview report does not bind the exact checked release")
        preview_decodes(preview_side, frames, _TICKS, (assets / "glyphs.txt").read_bytes())
