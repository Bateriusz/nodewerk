#!/usr/bin/env python3
"""Stage, verify and run an immutable NW-13 physical film handoff."""
from __future__ import annotations

import argparse
import array
import hashlib
import json
import math
import os
from pathlib import Path, PurePosixPath, PureWindowsPath
import re
import statistics
import subprocess
import sys
import tempfile
import time
from typing import Any
import zipfile

# The verified portable-runtime invocation uses Python's isolated mode.
sys.path.insert(0, str(Path(__file__).resolve().parent))
import audio_song
import hardware_evidence_devices as devices
import hardware_evidence_host as host
import nw11_pe_dependencies as pe
from nw11_production_binding import embedded_payloads
import nw13_evidence as film
import nwp_package as nwp
import presentation_metrics as timing
import validation_gpu_telemetry as gpu

FORMAT = "nw13.physical-film-bundle"
INDEX = "film-physical.json"
INSPECTION_INPUT = "inspection-build.v1.json"
INSPECTION_PROFILE = "inspection-v1"
NATIVE_PROFILE = "production-v1"
CROPS = "native_grouped_graph_cpu_crops_and_physical_full_frames"
BUILD_ONLY = "native_independent_builds_no_cpu_reference"
ORACLE = "hosted_cpu_oracle_checked_readback"
PEER = "matched_physical_common_only"
PROBE = "bin/nw11_capability_probe.exe"
PRESENTMON = "bin/PresentMon.exe"
PRESENTMON_HASH = timing.PRESENTMON_260_SHA256
PLAYER = "nw_common_d3d12_fl12_0_sm6_0_v1.exe"
ARMS = {"common": "independent-a", "fallback": "fallback", "dxr": "inline-ray/independent-a"}
HELPERS = (
    "audio_capture_media.py", "audio_physical_validation.py", "audio_presentation_cues.py", "audio_song.py", "film_scene_table.py", "film_quad_wire.py",
    "film_quad_radial.py", "film_quad_radial_math.py", "film_ribbon_wire.py", "film_wire_numeric.py", "film_affine_wire.py", "film_media_wire.py",
    "film_glare_wire.py",
    "film_surface_screen.py",
    "hardware_evidence_devices.py", "hardware_evidence_host.py", "nw11_contract.py",
    "nw11_pe_dependencies.py", "nw11_production_binding.py", "nw13_evidence.py",
    "nw13_physical_film.py", "nw13_work_graph_protocol.py", "nwp_package.py", "nwp_frame_color_resolve.py", "nwp_raster.py",
    "nw06_raster_spatial.py",
    "nw06_multipart_layout.py", "nwp_raster_multipart.py", "nwp_raster_grouped.py", "nwp_raster_mesh_topology.py",
    "nwp_raster_cage.py", "nwp_raster_source.py", "nw06_indexed_cage.py",
    "nw06_exact_float.py", "nw06_source_tcb.py",
    "nw06_raster_motion.py", "nw06_raster_affine.py", "nw06_raster_projection.py",
    "nwp_raster_hierarchy.py", "nwp_raster_skin.py",
    "nw06_retained_layout.py", "nwp_retained.py", "nwp_retained_v3.py", "nwp_retained_v4.py",
    "nw06_retained_geometry_wire.py", "nw06_retained_geometry_recipe.py", "nwp_retained_geometry_recipe.py",
    "nw06_retained_shell_wire.py", "nw06_retained_dots.py",
    "nw06_retained_surface_layout.py", "nw06_retained_prototype.py", "nwp_retained_v7.py",
    "nw06_retained_composition_layout.py", "nw06_retained_aperture.py", "nwp_retained_v8.py", "nwp_retained_spatial.py",
    "nw06_retained_composition_v12_layout.py", "nwp_retained_v12.py", "nwp_retained_v12_schedule.py",
    "nwp_retained_procedural.py", "nwp_retained_outward.py", "nw06_retained_procedural.py",
    "nw06_retained_procedural_numeric.py", "nw06_retained_scalar_curve.py", "nw06_retained_pose_bank.py",
    "nw06_retained_image_program.py", "nw06_retained_shell.py", "nw06_multipart.py",
    "nw06_raster.py", "nw06_raster_contract.py", "nw06_frame_color_source.py",
    "nw06_retained_mesh.py", "film_screen_layers.py",
    "nw06_raster_mesh.py",
    "offline_shader_pack.py", "presentation_metrics.py", "validation_gpu_telemetry.py",
)
HEX40 = re.compile(r"[0-9a-f]{40}")
HEX64 = re.compile(r"[0-9a-f]{64}")
LUID = re.compile(r"[0-9a-fA-F]{8}:[0-9a-fA-F]{8}")
PRESENTMON_WARMUP_MS = 1000
MAX_NATIVE_SONG_SECONDS = 180
# Native steady_clock endpoints are truncated to microseconds. Two endpoint
# subtractions introduce <1 microsecond interval error (not 1 millisecond).
NATIVE_MS_LIMIT = 1000 / 60 + .001


class HandoffError(ValueError):
    pass


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _json_value(payload: bytes, *, parse_float=float):
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise HandoffError(f"duplicate JSON key: {key}")
            result[key] = value
        return result
    def reject(constant):
        raise HandoffError(f"nonfinite JSON number: {constant}")
    return json.loads(payload, object_pairs_hook=unique, parse_constant=reject, parse_float=parse_float)


def json_object(payload: bytes) -> dict:
    value = _json_value(payload)
    if not isinstance(value, dict):
        raise HandoffError("expected a JSON object")
    return value


def json_record_array(payload: bytes) -> list[dict]:
    def finite(token):
        value = float(token)
        if not math.isfinite(value):
            raise HandoffError(f"nonfinite JSON number: {token}")
        return value

    value = _json_value(payload, parse_float=finite)
    if not isinstance(value, list) or not all(isinstance(row, dict) for row in value):
        raise HandoffError("expected a JSON array of records")
    return value


def write_json(path: Path, value: Any) -> None:
    path.write_text(json.dumps(value, indent=2, sort_keys=True, allow_nan=False) + "\n", encoding="utf-8")


def hash_value(value: Any) -> str:
    text = value.removeprefix("sha256:v1:").removeprefix("sha256:") if isinstance(value, str) else ""
    if not HEX64.fullmatch(text):
        raise HandoffError("invalid SHA-256")
    return text


def relative_name(name: str) -> str:
    if not isinstance(name, str) or "\\" in name or ":" in name or not name:
        raise HandoffError("unsafe archive name")
    parts = name.split("/")
    if any(not item or item in {".", ".."} or item.rstrip(" .") != item
           or not re.fullmatch(r"[a-zA-Z0-9_.+-]+", item)
           or item.split(".", 1)[0].casefold() in {"con", "prn", "nul", "aux", *[f"com{i}" for i in range(1, 10)],
                                                    *[f"lpt{i}" for i in range(1, 10)]}
           for item in parts):
        raise HandoffError(f"unsafe archive name: {name}")
    return str(PurePosixPath(name))


def member(root: Path, name: str) -> Path:
    path = root.joinpath(*relative_name(name).split("/"))
    if (path.resolve() != path or not path.is_file()
            or any(node.is_symlink() or getattr(node, "is_junction", lambda: False)()
                   for node in (path, *path.parents) if node != root and node.is_relative_to(root))):
        raise HandoffError(f"not an ordinary immutable bundle member: {name}")
    return path


def inventory(root: Path) -> dict[str, str]:
    files = {}
    folded = set()
    for path in sorted(root.rglob("*")):
        name = relative_name(path.relative_to(root).as_posix())
        if path.is_symlink() or getattr(path, "is_junction", lambda: False)():
            raise HandoffError(f"archive link is not allowed: {name}")
        if path.is_dir():
            continue
        if name == INDEX:
            continue
        if name.casefold() in folded:
            raise HandoffError("case-aliased bundle paths")
        folded.add(name.casefold())
        files[name] = sha(member(root, name))
    return files


def source_bytes(root: Path, revision: str, relative: str) -> bytes:
    relative = relative_name(relative)
    data = subprocess.run(["git", "show", f"{revision}:{relative}"], cwd=root,
                          check=True, capture_output=True).stdout
    return data


def copy_member(root: Path, name: str, data: bytes) -> None:
    path = root / relative_name(name)
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        raise HandoffError(f"duplicate staged file: {name}")
    path.write_bytes(data)


def sampled_history_declared(definition: dict) -> bool:
    effects = definition.get("effects", {})
    if not isinstance(effects, dict):
        raise HandoffError("invalid source effects document")
    if "temporal_feedback" not in effects:
        return False
    feedback = effects["temporal_feedback"]
    if not isinstance(feedback, dict) or set(feedback) != {"weight", "depth_tolerance"}:
        raise HandoffError("invalid source sampled History declaration")
    return True


def validate_native_history(package, size: list[int], *, expected: bool) -> None:
    if expected:
        if (len(package.history) != 1 or package.history[0].state_type != nwp.SAMPLED_SCENE_HISTORY_TYPE
                or package.history[0].state_bytes != size[0] * size[1] * 16):
            raise HandoffError("package sampled History disagrees with the exact native source and raster")
    elif package.history:
        raise HandoffError("unexpected sampled History in a source without temporal feedback")


def arm_bytes(root: Path, name: str, record: dict, song_sha: str, size: list[int], revision: str,
              *, sampled_history: bool) -> None:
    names = {role: f"arms/{name}/{file}" for role, file in (
        ("executable", PLAYER), ("package", "common.nwp"), ("manifest", "link-manifest.json"))}
    for role, path in names.items():
        if record.get(role) != path or sha(member(root, path)) != hash_value(record.get(role + "_sha256")):
            raise HandoffError(f"{name}: {role} identity differs")
    executable, package, manifest = (member(root, names[role]).read_bytes() for role in names)
    _, enclosed_package, enclosed_manifest = embedded_payloads(executable)
    if (package, manifest) != (enclosed_package, enclosed_manifest):
        raise HandoffError(f"{name}: PE does not embed the delivered package and manifest")
    link = json_object(manifest)
    if link.get("package_sha256") != digest(package) or link.get("present_geometry") != dict(zip(("width", "height"), size)):
        raise HandoffError(f"{name}: manifest package/extent identity differs")
    manifest_digest = hash_value(link.get("manifest_sha256"))
    unsigned = dict(link)
    unsigned.pop("manifest_sha256")
    canonical = nwp.canonical_json_bytes(unsigned)
    if manifest_digest != digest(canonical) or manifest_digest != hash_value(record.get("link_manifest_sha256")):
        raise HandoffError(f"{name}: semantic link manifest hash differs")
    history = nwp.decode_package(package)
    if history.capability.profile_id != nwp.COMMON_PROFILE_ID or not history.audio_song:
        raise HandoffError(f"{name}: expected the portable film package with embedded song")
    if digest(history.audio_song) != song_sha or hash_value(record.get("song_sha256")) != song_sha:
        raise HandoffError(f"{name}: embedded NWAS song differs")
    if size == [1920,1080]:
        validate_native_history(history, size, expected=sampled_history)
        params = {p.name:int.from_bytes(p.value,"little") for p in history.parameters if p.type=="uint"}
        if [params.get(k) for k in ("nw05.present.width","nw05.present.height")] != size:
            raise HandoffError(f"{name}: package dimensions disagree with native raster")
    optional = link.get("film_lowering")
    if name == "dxr":
        if (not isinstance(optional, dict) or optional.get("profile_id") != film.RAY_PROFILE_ID
                or optional.get("requirements_digest") != film.RAY_REQUIREMENTS_DIGEST
                or optional.get("revision") != revision):
            raise HandoffError("DXR executable lacks admitted inline-ray specialization identity")
    elif optional:
        raise HandoffError(f"{name}: portable arm unexpectedly has optional lowering")


def verify(root: Path, *, index_sha: str, revision: str, tree: str) -> dict:
    root = root.resolve(strict=True)
    index = member(root, INDEX).read_bytes()
    if digest(index) != hash_value(index_sha):
        raise HandoffError("bundle inventory does not match the trusted CI hash")
    values = json_object(index)
    if (values.get("format") != FORMAT or values.get("version") != 1
            or not HEX40.fullmatch(revision) or not HEX40.fullmatch(tree)
            or values.get("revision") != revision or values.get("tree") != tree):
        raise HandoffError("unexpected measured source commit/tree or inventory format")
    if values.get("files") != inventory(root):
        raise HandoffError("missing, additional, or modified bundle files")
    sources = values["sources"]
    if set(sources) != {"production", "graph", "song"}:
        raise HandoffError("source identity set is incomplete")
    for source in sources.values():
        if sha(member(root, "source/" + source["path"])) != hash_value(source["sha256"]):
            raise HandoffError("stale measured source snapshot")
    if hash_value(values["graph_sha256"]) != hash_value(sources["graph"]["sha256"]):
        raise HandoffError("compiled graph identity differs")
    definition = json_object(member(root, "source/" + sources["production"]["path"]).read_bytes())
    rendering = definition["rendering"]
    size = [rendering["width"], rendering["height"]]
    for key in ("graph", "song"):
        if definition[key] != sources[key]["path"]:
            raise HandoffError("production references a different graph or song")
    if (values["render_size"] != size or any(type(n) is not int or not 0 < n <= 4096 for n in size)
            or values["tolerances"] != rendering["tolerances"]):
        raise HandoffError("inconsistent native dimensions or image tolerances")
    for threshold in values["tolerances"].values():
        if type(threshold) not in (int, float) or not math.isfinite(threshold) or threshold < 0:
            raise HandoffError("invalid image tolerance")
    ticks = values["ticks"]
    if (not isinstance(ticks, list) or not 1 <= len(ticks) <= 32
            or any(type(tick) is not int or not 0 <= tick <= 0xffffffff for tick in ticks)
            or sorted(set(ticks)) != ticks or not set(definition["fixed_ticks"]) <= set(ticks)):
        raise HandoffError("invalid matched authored ticks")
    reference = values.get("image_reference")
    if reference == ORACLE:
        for tick in ticks:
            read_frame(member(root, reference_name(tick)), size)
    elif reference == CROPS:
        if rendering.get("work_profile") != NATIVE_PROFILE or size != [1920, 1080]:
            raise HandoffError("native crops require the full production raster")
        for tick in ticks:
            for i,(x0,y0,x1,y1) in enumerate(crop_layout(size)):
                read_frame(member(root, crop_name(tick,i)), [x1-x0,y1-y0])
    elif (reference != PEER or rendering.get("work_profile") != INSPECTION_PROFILE
          or any(name.startswith("reference/") for name in values["files"])):
        raise HandoffError("incorrectly labeled inspection reference or source profile")
    if set(values["arms"]) not in ({"common", "fallback"}, set(ARMS)):
        raise HandoffError("film bundle lacks both portable arms")
    for name, record in values["arms"].items():
        arm_bytes(root, name, record, hash_value(values["song_sha256"]), size, revision,
                  sampled_history=sampled_history_declared(definition))
    probe = member(root, PROBE)
    if not probe.read_bytes().startswith(b"MZ"):
        raise HandoffError("capability probe is not a Windows executable")
    for relative in [PROBE, *(row["executable"] for row in values["arms"].values())]:
        actual_imports = pe.imports(member(root, relative))
        if pe.forbidden(actual_imports) or values["native_dependency_closure"].get(relative) != actual_imports:
            raise HandoffError("delivered native dependency closure differs")
    if PRESENTMON in values["files"] and sha(member(root, PRESENTMON)) != PRESENTMON_HASH:
        raise HandoffError("unexpected PresentMon identity")
    return values


def crop_layout(size):
    # Full-raster 4x4 samples across the main composition, light and corridor,
    # including an edge to catch halo clipping. All coordinates are native.
    w,h = size
    return [(x,y,x+4,y+4) for x,y in ((0,0), (w//4,h//3), (w//2,h//2),
                                       (3*w//4,h//2), (w//2,2*h//3))]


def crop_name(tick, i):
    return f"reference/tick-{tick:010d}-crop-{i}.rgba32f"


def crop_pixels(values, size, rect):
    x0,y0,x1,y1 = rect
    return [v for y in range(y0,y1) for v in values[(y*size[0]+x0)*4:(y*size[0]+x1)*4]]


def append_thumbnail(sheet, values, size):
    # Already tonemapped RGB from the actual native readback: do not apply
    # another transfer function or call the thumbnail an independent reference.
    w,h = size
    for y in range(90):
        for x in range(160):
            base = 4*((y*h//90)*w+x*w//160)
            sheet.extend(max(0,min(255,round(v*255))) for v in values[base:base+3])


def reference_name(tick: int) -> str:
    return f"reference/tick-{tick:010d}.rgba32f"


def read_frame(path: Path, size: list[int]) -> array.array:
    data = path.read_bytes()
    if len(data) != size[0] * size[1] * 16:
        raise HandoffError("incorrect image dimensions")
    values = array.array("f")
    values.frombytes(data)
    if sys.byteorder != "little":
        values.byteswap()
    if not all(math.isfinite(value) for value in values) or any(alpha != 1.0 for alpha in values[3::4]):
        raise HandoffError("nonfinite or non-opaque RGBA32F image")
    return values


def comparison(actual: tuple[float, ...], expected: tuple[float, ...], thresholds: dict) -> dict:
    if not actual or len(actual) != len(expected):
        raise HandoffError("different capture extents")
    maximum = max(abs(a - b) for a, b in zip(actual, expected, strict=True))
    rmse = math.sqrt(math.fsum((a - b) ** 2 for a, b in zip(actual, expected, strict=True)) / len(actual))
    return {"max_abs_channel_error": maximum, "rmse": rmse,
            "within_tolerance": maximum <= thresholds["max_abs_channel_error"] and rmse <= thresholds["rmse"]}


def stage(*, repo: Path, emitted: Path, probe: Path, python_root: Path, output: Path,
          revision: str, presentmon: Path | None = None, presentmon_license: Path | None = None,
          inspection: bool = False) -> dict:
    from nw11_pack_python_runtime import _files as runtime_files

    repo = repo.resolve()
    emitted, output = emitted.resolve(), output.resolve()
    if output.exists() or output.is_relative_to(emitted):
        raise HandoffError("handoff output must be new and outside hosted evidence")
    def git(*args):
        return subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True, text=True).stdout.strip()
    if revision != git("rev-parse", "HEAD") or git("status", "--porcelain", "--untracked-files=normal"):
        raise HandoffError("physical package requires the exact clean CI checkout")
    tree = git("rev-parse", "HEAD^{tree}")
    hosted_data = member(emitted, INSPECTION_INPUT if inspection else "artifact-bundle.v1.json").read_bytes()
    hosted = json_object(hosted_data)
    if hosted.get("revision") != revision or film.seal_bundle(hosted) != hosted:
        raise HandoffError("CI export record is stale or unverified")
    sources = hosted["measured_sources"]
    song_sha = hash_value(sources["song"]["nwas_sha256"])
    if inspection:
        if hosted.get("image_reference") == BUILD_ONLY:
            raise HandoffError("build-only production lacks manual native CPU reference crops")
        if (hosted.get("format") != "nw13.inspection-build" or hosted.get("tree") != tree
                or hosted.get("hosted_execution") != "not_run" or hosted.get("image_reference") not in (PEER, CROPS)):
            raise HandoffError("inspection must be an exact build-only CI input")
        records = hosted["arms"]
        frames, rebuilt = None, {}
        size, ticks = hosted["render_size"], hosted["ticks"]
    else:
        if (hosted.get("source_state") != "clean_revision" or film.validate_bundle(hosted)
                or not hosted.get("independent_builds")):
            raise HandoffError("CI export record is incomplete")
        frames = hosted["native_fixed_ticks"]["common"]
        if frames["status"] != "measured_native" or frames["image_within_tolerance"] is not True:
            raise HandoffError("CI fixed tick captures did not pass their CPU oracle check")
        size = [frames["width"], frames["height"]]
        records = {"common": hosted["common"], "fallback": hosted["fallback"]}
        rebuilt = {"common": hosted["independent_observations"]["a"]}
        for optional in hosted["optional"]:
            if optional.get("profile_id") != film.RAY_PROFILE_ID or "dxr" in records:
                raise HandoffError("unexpected or duplicate optional film lowering")
            pair = hosted["optional_rebuilds"]["dxr_inline_ray_query"]
            identity = ("executable_sha256", "package_sha256", "manifest_file_sha256", "dependency_identities")
            if any(pair["a"][key] != pair["b"][key] for key in identity):
                raise HandoffError("independent DXR builds disagree")
            rebuilt["dxr"] = pair["a"]
            records["dxr"] = optional
        ticks = [frame["tick"] for frame in frames["frames"]]
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="nw13-film-stage-", dir=output.parent) as temp:
        root = Path(temp).resolve()
        for name in HELPERS:
            copy_member(root, f"tools/{name}", source_bytes(repo, revision, f"tools/{name}"))
        copy_member(root, "run-film.ps1", source_bytes(repo, revision, "tools/nw13/run-film.ps1"))
        for file in runtime_files(python_root):
            copy_member(root, f"python/{file.relative_to(python_root).as_posix()}", file.read_bytes())
        copy_member(root, PROBE, probe.read_bytes())
        if (presentmon is None) != (presentmon_license is None):
            raise HandoffError("PresentMon and its license must be staged together")
        if presentmon is not None:
            copy_member(root, PRESENTMON, presentmon.read_bytes())
            copy_member(root, "licenses/PresentMon.txt", presentmon_license.read_bytes())
        derivation = hosted.get("graph_derivation")
        generated_graph = None
        if derivation is not None:
            if not inspection or hosted["image_reference"] != CROPS:
                raise HandoffError("derived graph requires native crop build provenance")
            from nw13_artifact_measure import _derived_graph_source
            definition = json_object(source_bytes(repo, revision, sources["production"]["path"]))
            name, generated_graph, inputs = _derived_graph_source(repo, definition, revision)
            if name != sources["graph"]["path"] or inputs != derivation:
                raise HandoffError("derived graph provenance differs from exact source")
            for item in inputs.values():
                raw = source_bytes(repo, revision, item["path"])
                if digest(raw) != hash_value(item["sha256"]):
                    raise HandoffError("derived graph input hash differs")
                copy_member(root, "source/" + item["path"], raw)
        for kind, source in sources.items():
            raw = generated_graph if kind == "graph" and derivation is not None else source_bytes(repo, revision, source["path"])
            if digest(raw) != hash_value(source["sha256"]):
                raise HandoffError("hosted source hash differs")
            copy_member(root, "source/" + source["path"], raw)
        copy_member(root, "provenance/hosted-artifact-bundle.json", hosted_data)
        arms = {}
        for name, observed in records.items():
            if (observed.get("revision") != revision
                    or observed.get("measurement_status") != ("built_only" if inspection else "measured")):
                raise HandoffError(f"{name}: unexpected CI evidence class or revision")
            arm = {"link_manifest_sha256": hash_value(observed["manifest_sha256"]), "song_sha256": song_sha,
                   "budgets": observed["budgets"]}
            for role, file, key in (("executable", PLAYER, "executable_sha256"),
                                    ("package", "common.nwp", "package_sha256"),
                                    ("manifest", "link-manifest.json", "manifest_file_sha256")):
                identity = hash_value(observed.get(key) or (rebuilt[name].get(key) if name in rebuilt else None) or
                                      ("sha256:" + digest(member(emitted, f"{ARMS[name]}/{file}").read_bytes())
                                       if role == "manifest" else None))
                data = member(emitted, f"{ARMS[name]}/{file}").read_bytes()
                if (digest(data) != identity or
                        (name in rebuilt and hash_value(rebuilt[name][key]) != identity)):
                    raise HandoffError(f"{name}: exported {role} differs from the measured record")
                arm[role] = f"arms/{name}/{file}"
                arm[role + "_sha256"] = identity
                copy_member(root, arm[role], data)
            if hash_value(observed["audio_song_sha256"]) != song_sha:
                raise HandoffError(f"{name}: CI song differs")
            if hosted.get("image_reference") == CROPS:
                arm["build_bytes"] = {key:observed.get(key) for key in ("distribution_bytes","shader_bytes","release_code_bytes")}
            arms[name] = arm
        for frame in frames["frames"] if frames else ():
            if frame.get("reference") != "graph_cpu_oracle" or frame.get("image_within_tolerance") is not True:
                raise HandoffError("CI frame is not an accepted CPU-oracle reference")
            tick = frame["tick"]
            data = member(emitted, "common-fixed-ticks/" + frame["file"]).read_bytes()
            if digest(data) != hash_value(frame["sha256"]):
                raise HandoffError("CI readback hash differs")
            copy_member(root, reference_name(tick), data)
        if inspection and hosted["image_reference"] == CROPS:
            for tick in ticks:
                for i,_ in enumerate(crop_layout(size)):
                    path = crop_name(tick,i)
                    copy_member(root, path, member(emitted, path).read_bytes())
        compiled = json_object(member(root, "source/" + sources["production"]["path"]).read_bytes())
        closure = {path: pe.imports(root / path) for path in [PROBE, *(row["executable"] for row in arms.values())]}
        for path, imports in closure.items():
            if pe.forbidden(imports):
                raise HandoffError(f"{path}: non-inbox player/probe dependency")
        values = {"format": FORMAT, "version": 1, "revision": revision, "tree": tree, "sources": sources,
                  "graph_sha256": hash_value(sources["graph"]["sha256"]), "song_sha256": song_sha,
                  "render_size": size, "tolerances": compiled["rendering"]["tolerances"],
                  "image_reference": hosted["image_reference"] if inspection else ORACLE,
                  "ticks": ticks, "arms": arms, "native_dependency_closure": closure, "files": inventory(root)}
        write_json(root / INDEX, values)
        index_sha = sha(root / INDEX)
        # Prove the shipped entry points can import from the actual staging
        # tree, not from this process's populated sys.modules or checkout.
        env = {key: value for key, value in os.environ.items() if key.upper() != "PYTHONPATH"}
        for tool, argv in (
            ("nw13_physical_film.py", ["verify", "--root", str(root), "--index-sha", index_sha,
                                      "--revision", revision, "--tree", tree]),
            ("audio_physical_validation.py", ["--help"]),
        ):
            checked = subprocess.run([sys.executable, "-I", "-B", str(root / "tools" / tool), *argv],
                                     cwd=root, env=env, stdin=subprocess.DEVNULL, capture_output=True,
                                     timeout=60, check=False)
            if checked.returncode:
                expected = checked.stderr.decode("utf-8", errors="replace").strip()
                raise HandoffError(f"isolated staged {tool} failed: {expected}")
        temporary = output.with_name(output.name + ".part")
        if temporary.exists():
            raise HandoffError("temporary output already exists")
        try:
            with zipfile.ZipFile(temporary, "x", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
                for name in sorted([INDEX, *values["files"]]):
                    archive.writestr(zipfile.ZipInfo(name, (1980, 1, 1, 0, 0, 0)), (root / name).read_bytes(),
                                     compress_type=zipfile.ZIP_DEFLATED)
            temporary.replace(output)
        finally:
            temporary.unlink(missing_ok=True)
    return {"revision": revision, "tree": tree, "archive_sha256": sha(output), "index_sha256": index_sha,
            "arms": sorted(arms), "render_size": size, "image_reference": values["image_reference"]}


def capture_process(command, output: Path, *, cwd: Path, env=None, timeout=60, presentmon=None, collector_seconds=5, track_frame_type=False):
    output.mkdir()
    timed_out = False
    with (output / "stdout.bin").open("wb") as stdout, (output / "stderr.bin").open("wb") as stderr:
        start = time.perf_counter()
        with subprocess.Popen([str(arg) for arg in command], cwd=cwd, env=env, stdout=stdout, stderr=stderr) as proc:
            capture = None
            capture_failure = None
            try:
                if presentmon:
                    try:
                        capture = timing.run_presentmon(presentmon, process_id=proc.pid, run_seconds=collector_seconds,
                                                        run_dir=output, run_index=output.parent.name,
                                                        **({"track_frame_type":True} if track_frame_type else {}))
                    except timing.PresentMonError as exc:
                        capture_failure = timing.presentmon_unavailable(exc.code, exc.exit_code)
                    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError, UnicodeError) as exc:
                        (output / "presentmon-launch-error.txt").write_text(str(exc) + "\n", encoding="utf-8")
                        capture_failure = timing.presentmon_unavailable("collector_failed")
                code = proc.wait(timeout=max(0.1, start + timeout - time.perf_counter()))
            except subprocess.TimeoutExpired:
                timed_out = True
                proc.kill()
                code = proc.wait(timeout=10)
            finally:
                if proc.poll() is None:
                    proc.kill()
                    proc.wait(timeout=10)
            launch = {"argv": [str(arg) for arg in command], "pid": proc.pid, "elapsed_ms": (time.perf_counter() - start) * 1000,
                      "start_qpc_ms": start * 1000, "returncode": code, "timed_out": timed_out,
                      "presentmon": capture.name if capture else None, "presentmon_error": capture_failure}
            if presentmon:
                launch["presentmon_sha256"] = sha(presentmon)
                launch["executable_sha256"] = sha(Path(command[0]))
    launch["end_qpc_ms"] = time.perf_counter() * 1000
    launch["stdout_sha256"] = sha(output / "stdout.bin")
    launch["stderr_sha256"] = sha(output / "stderr.bin")
    write_json(output / "launch.json", launch)
    return launch


def counter(source: str, key: str) -> int | None:
    values = re.findall(rf"^{re.escape(key)}=([0-9]+)\r?$", source, flags=re.MULTILINE)
    return int(values[0]) if len(values) == 1 else None


def device_report(output: Path, launch: dict, adapter: dict, driver: str, *, logs=None) -> dict:
    stdout_bytes, stderr_bytes = logs if logs is not None else (
        (output / "stdout.bin").read_bytes(), (output / "stderr.bin").read_bytes())
    stdout, stderr = map(host.decode_windows_output, (stdout_bytes, stderr_bytes))
    matches = re.findall(r"^NODEWERK_SELECTED_ADAPTER_LUID=([a-fA-F0-9:]+)\r?$", stderr, flags=re.MULTILINE)
    # The explicitly selected DXGI LUID is emitted by the actual child, not inferred.
    driver_rows = re.findall(r"^NW05_DRIVER=([^\r\n]*)", stdout, flags=re.MULTILINE)
    observed_driver = driver_rows[0] if len(driver_rows) == 1 else None
    return {
        "same_adapter": len(matches) == 1 and matches[0].upper() == adapter["adapter_luid"].upper()
                        and counter(stdout, "NW05_VENDOR_ID") == adapter["vendor_id"]
                        and counter(stdout, "NW05_DEVICE_ID") == adapter["device_id"],
        # The probe and the player can use different driver string conventions.
        # The LUID and numeric PCI values bind the selected process.
        "driver_observed": observed_driver,
        "probe_driver": driver,
        "native_startup_us": counter(stdout, "NW13_STARTUP_US"),
        "managed_committed_bytes": counter(stdout, "NW13_MANAGED_COMMITTED_BYTES"),
        "acceleration_structure_bytes": counter(stdout, "NW13_AS_COMMITTED_BYTES"),
        "successful_present_calls": counter(stdout, "NW05_PRESENTS"),
        "frames_rendered": counter(stdout, "NW05_FRAMES"),
        "present_sync_interval": counter(stdout, "NW05_PRESENT_SYNC_INTERVAL"),
        "source_extent": [counter(stdout,k) for k in ("NW14_SOURCE_WIDTH","NW14_SOURCE_HEIGHT")],
        "present_extent": [counter(stdout,k) for k in ("NW14_PRESENT_WIDTH","NW14_PRESENT_HEIGHT")],
        "tick": counter(stdout, "NW05_EXPLICIT_TICK"),
        "image_bytes": counter(stdout, "NW05_IMAGE_BYTES"),
        "returncode": launch["returncode"], "timed_out": launch["timed_out"],
    }


def performance(output: Path, launch: dict, sync_interval: int | None, *,
                historical_csv_sha: str | None = None, metadata: dict | None = None, warmup_ms=PRESENTMON_WARMUP_MS, delivery_seconds=None, present_windows_ms=None) -> dict:
    failure = launch.get("presentmon_error")
    if isinstance(failure, dict):
        # Only the current collector produces structured diagnostic values.
        return timing.presentmon_unavailable(failure["reason"], failure.get("collector_exit_code"))
    if launch.get("presentmon") != timing.PRESENTMON_CSV:
        return timing.presentmon_unavailable("collector_failed" if failure else "no_process_bound_etw")
    if sync_interval is None:
        return timing.presentmon_unavailable("native_sync_interval_unavailable")
    try:
        start, end = launch["start_qpc_ms"], launch["end_qpc_ms"]
        if type(start) not in (int, float) or not 0 < start < math.inf:
            raise timing.PresentMonError("etw_process_window_unavailable")
        if metadata is None:
            metadata = json_object(member(output, timing.PRESENTMON_METADATA).read_bytes())
        samples = timing.bound_presentmon_samples(
            member(output, timing.PRESENTMON_CSV).read_bytes(), metadata,
            process_id=launch["pid"], expected_tool_sha256=PRESENTMON_HASH, expected_csv_sha256=historical_csv_sha,
            start_qpc_ms=start + warmup_ms, end_qpc_ms=end, sync_interval=sync_interval,
            application=PLAYER, present_windows_ms=present_windows_ms,
        )
    except timing.PresentMonError as exc:
        return timing.presentmon_unavailable(exc.code, exc.exit_code)
    except (OSError, ValueError, KeyError, TypeError):
        return timing.presentmon_unavailable("invalid_etw_samples")

    def metric(values):
        if len(values) >= 5 and all(value > 0 for value in values):
            center = statistics.median(values)
            if math.isfinite(center):
                return {"status": "observed", "count": len(values), "median_ms": center,
                        "p95_ms": sorted(values)[math.ceil(.95*len(values))-1],
                        "over_60hz_budget": sum(v > NATIVE_MS_LIMIT for v in values)}
        return unavailable("insufficient_process_bound_samples")
    observations = {key: metric(samples[key]) for key in ("gpu_time", "cpu_submit", "display_intervals")}
    if not samples["cpu_submit_reported"]:
        observations["cpu_submit"] = unavailable("present_api_time_not_reported_by_schema")
    displays = samples.get("display_qpc_ms")
    delivery = {}
    if delivery_seconds is not None and displays == [] and samples.get("native_join") is not None:
        delivery = {"observed_displayed_app_frames":0,"full_second_display_counts":[0]*int(delivery_seconds)}
    if delivery_seconds is not None and displays:
        # Align complete seconds to first scanout, not process launch. A fixed
        # display pipeline latency is not a throughput drop. Count distinct
        # scanouts only. Also retain the startup latency separately.
        offsets_us = [round((q-displays[0])*1000) for q in displays]
        from bisect import bisect_left
        counts = [bisect_left(offsets_us,(i+1)*1_000_000)-bisect_left(offsets_us,i*1_000_000)
                  for i in range(int(delivery_seconds))]
        delivery = {"observed_displayed_app_frames":len(displays), "full_second_display_counts":counts,
                    "first_display_after_launch_ms":displays[0]-start}
    return {"status": "observed" if all(observations[key]["status"] == "observed" for key in ("gpu_time", "cpu_submit"))
            else "partial" if any(obs["status"] == "observed" for obs in observations.values())
            else "unavailable",
            **observations, **delivery, "native_join":samples.get("native_join"),
            "raw_csv_sha256": samples["csv_sha256"], "bound_rows": samples["bound_rows"],
            "clock": "absolute_qpc_ms", "clock_schema": samples["clock_schema"]}


def native_sample(directory, launch, native, size, *, bundle_identity, song_ticks):
    """Use actual completed renderAtTick calls, not Present count as FPS."""
    out = host.decode_windows_output((directory / "stdout.bin").read_bytes())
    samples = [(int(t),int(a),int(b)) for t,a,b in re.findall(
        r"^NW14_RENDER_SAMPLE=([0-9]+),([0-9]+),([0-9]+)\r?$",out,re.M)]
    present_qpc = [(int(t),int(a),int(b)) for t,a,b in re.findall(
        r"^NW14_PRESENT_QPC=([0-9]+),([0-9]+),([0-9]+)\r?$",out,re.M)]
    frequency = counter(out,"NW14_QPC_FREQUENCY")
    guards = counter(out,"NW14_ETW_GUARD_PRESENTS")
    refresh = re.findall(r"^AUDIO_PLAYBACK_EVIDENCE_V1=([a-fA-F0-9]{64}),([a-fA-F0-9]{64}),"
                         r"([0-9]+),([0-9]+),([0-9]+),([0-9]+)\r?$",out,re.M)
    if (launch["returncode"] != 0 or launch["timed_out"] or not native["same_adapter"] or
            native["source_extent"] != size or native["present_extent"] != size or
            guards != 6 or not frequency or
            [t for t,_,_ in present_qpc] != [t for t,_,_ in samples] or
            not all(0<a<b for _,a,b in present_qpc) or
            not all(b<na for (_,_,b),(_,na,_) in zip(present_qpc,present_qpc[1:])) or
            len(samples)+guards != native["frames_rendered"] or len(samples)+guards != native["successful_present_calls"] or
            len(samples)<5 or not all(a<=b for _,a,b in samples) or
            not all(t<nt and b<=na and b<nb for (t,_,b),(nt,na,nb) in zip(samples,samples[1:])) or
            counter(out,"NW14_COMPLETE_SONG")!=1 or counter(out,"NW14_FOREGROUND")!=1 or
            counter(out,"NW14_EXTENT_STABLE")!=1 or counter(out,"NW14_TRACE_OVERFLOW")!=0 or len(refresh)!=1):
        return unavailable("incomplete_or_unmatched_native_trace")
    endpoint, display, *numbers = refresh[0]
    num,den,presents,clock = map(int,numbers)
    if not num or not den or presents != len(samples)+guards or not samples[-1][0] < song_ticks <= clock:
        return unavailable("missing_stable_display_or_audio_clock")
    divisor = math.gcd(num,den)
    # Only a bundle-scoped fingerprint is shareable; persistent endpoint and
    # monitor digests remain in the private native logs. Compare exact refresh
    # rationals (60000/1001 is not 60/1) and swap-chain sync mode.
    setup = {"endpoint_display_binding":digest(f"{bundle_identity}:{endpoint.lower()}:{display.lower()}".encode("ascii")),
             "refresh_numerator":num//divisor,"refresh_denominator":den//divisor,
             "present_sync_interval":native["present_sync_interval"]}
    # Device-clock polling can observe a whole engine period after song end.
    # It proves completion but does not extend the authored duration. A render
    # actually finishing late does extend elapsed, independently of that poll.
    nominal = song_ticks/48000
    elapsed = max(nominal, samples[-1][2]/1e6)
    def dist(values):
        return {"p50_ms":statistics.median(values),"p95_ms":sorted(values)[math.ceil(.95*len(values))-1],
                "over_60hz_budget":sum(v>NATIVE_MS_LIMIT for v in values)}
    metrics = performance(directory,launch,native["present_sync_interval"],warmup_ms=0,delivery_seconds=elapsed,
                          present_windows_ms=[(a*1000/frequency,b*1000/frequency) for _,a,b in present_qpc])
    # Include startup-to-first-render and final render-to-end of song: neither
    # truncation nor an unusually late last frame may produce a false pass.
    times = [0,*[s[2]/1000 for s in samples], elapsed*1000]
    intervals = [b-a for a,b in zip(times,times[1:])]
    completed = [t[2] for t in samples]
    from bisect import bisect_right
    full_seconds = int(elapsed)
    one_second_counts = [bisect_right(completed,(s+1)*1_000_000)-bisect_right(completed,s*1_000_000)
                         for s in range(full_seconds)]
    audio_keys = ("AUDIO_STARVATION_OBSERVATIONS","AUDIO_CLOCK_DISCONTINUITIES","AUDIO_OBSERVED_UNDERRUNS")
    displayed = metrics.get("observed_displayed_app_frames")
    return {"status":"observed","setup":setup,"excluded_etw_guard_presents":guards,"rendered_frames":len(samples),"rendered_fps":len(samples)/elapsed,
            "elapsed_s":elapsed,"authored_song_ticks":song_ticks,"terminal_clock_overshoot_ticks":clock-song_ticks,
            "render_overhang_ms":max(0,elapsed-nominal)*1000,"render_intervals":dist(intervals),"refresh_hz":num/den,
            "full_second_render_counts":one_second_counts,"raw_collector_rows":metrics.get("bound_rows"),
            "displayed_app_frames":displayed,"full_second_display_counts":metrics.get("full_second_display_counts"),
            "presented_fps_lower_bound":displayed/elapsed if isinstance(displayed,int) and 0<=displayed<=len(samples) else None,
            "cpu_render_call_including_submit_and_wait":dist([(b-a)/1000 for _,a,b in samples]),
            "raw_stdout_sha256":sha(directory/"stdout.bin"),"presentmon":metrics,
            "startup_us":native["native_startup_us"],"audio_counters":{k:counter(out,k) for k in audio_keys}}


def native_objective(samples, *, device, qualified, correct, warmup_setup):
    if device != "pci:10de:2803" or not qualified or not correct or len(samples)!=3:
        return "not_qualified"
    if not warmup_setup or warmup_setup.get("present_sync_interval") is None:
        return "unavailable"
    if any(row.get("setup") != warmup_setup for row in samples):
        return "unavailable"
    def measure(row):
        if row.get("status")!="observed":
            return "unavailable"
        counters = row["audio_counters"].values()
        etw = row["presentmon"]
        gpu = etw.get("gpu_time",{})
        display = etw.get("display_intervals",{})
        join = etw.get("native_join") or {}
        displayed = row.get("displayed_app_frames")
        if (type(displayed) is not int or type(join.get("not_displayed_presents")) is not int or
                not 0 <= displayed <= row["rendered_frames"] or displayed+join["not_displayed_presents"] != row["rendered_frames"] or
                join.get("joined_presents") != row["rendered_frames"] or join.get("observed_lead_and_tail") is not True or
                row["presented_fps_lower_bound"] is None or not row["full_second_display_counts"] or
                len(row["full_second_display_counts"]) != len(row["full_second_render_counts"]) or any(v is None for v in counters)):
            return "unavailable"
        if (not row["full_second_render_counts"] or row["rendered_fps"] < 60 or
                min(row["full_second_render_counts"]) < 60 or min(row["full_second_display_counts"]) < 60 or row["presented_fps_lower_bound"] < 60 or any(counters)):
            return "below_target"
        # GPU samples characterize renders. A display interval exists only
        # for a real scanout. Explicitly non-displayed Presents have no
        # display intervals and the target is a frequency, not a delivery ratio.
        if any(v.get("status") != "observed" or v["count"] < .95*population
               for v,population in ((gpu,row["rendered_frames"]),(display,displayed))):
            return "unavailable"
        if (max(row["render_intervals"]["p95_ms"],gpu["p95_ms"],display["p95_ms"]) > NATIVE_MS_LIMIT):
            return "below_target"
        return "met"
    results = {measure(row) for row in samples}
    # Within a matched setup one complete, measured failure defeats the
    # all-three target even when another repeat has missing evidence.
    return "below_target" if "below_target" in results else "unavailable" if "unavailable" in results else "met"


def evidence_exit_code(result, *, collect_timing):
    arms = result["arms"]
    observed = [row for row in arms.values() if "functional" in row]
    if result["image_reference"] == CROPS:
        def complete(row):
            return (row.get("functional",{}).get("status")=="pass" and
                    row.get("correctness",{}).get("status")=="pass" and bool(row.get("budgets")) and
                    all(v=="pass" for v in row["budgets"].values()))
        if not all(complete(arms.get(name,{})) for name in ("common","fallback")):
            return 1
        # Optional failure is retained, but never downgrades an independently
        # qualifying portable implementation. Fallback is a separate copy.
        return int(collect_timing and not any(complete(row) and row.get("performance",{}).get("native_1080p60")=="met"
                                              for row in observed))
    return int(any(row["functional"]["status"]!="pass" or row["correctness"]["status"]=="fail"
                   or "exceeded" in row["budgets"].values() for row in observed))


def unavailable(code: str) -> dict:
    return {"status": "unavailable", "reason": code}


def native_playback_limits(source: dict, exact_nwas: bytes) -> tuple[int, int, int]:
    """Bound separate player and collector windows to the verified 48 kHz song."""
    ticks = source.get("duration_ticks")
    if (source.get("tick_rate_hz") != 48000 or type(ticks) is not int
            or not 0 < ticks <= MAX_NATIVE_SONG_SECONDS * 48000):
        raise HandoffError("invalid or oversized native song timing source")
    if audio_song.decode_song(exact_nwas)["duration_ticks"] != ticks:
        raise HandoffError("authored duration differs from the embedded NWAS clock")
    seconds = (ticks + 47999) // 48000
    # Six seconds for lead-in/tail and ordinary setup, and enough player
    # deadline for PresentMon's own bounded 20-second completion allowance.
    # Keep the historical 6s qualification's original 12/60s minimums.
    collector = max(12, seconds + 6)
    return ticks, max(60, collector + 22), collector


def run(*, root: Path, output: Path, index_sha: str, revision: str, tree: str, adapter_luid: str,
        collect_timing: bool = False, windows=os.name == "nt", execute=capture_process) -> dict:
    root = root.resolve(strict=True)
    output = output.resolve()
    if output == root or output.is_relative_to(root) or output.exists():
        raise HandoffError("evidence output must be new and outside the immutable bundle")
    values = verify(root, index_sha=index_sha, revision=revision, tree=tree)
    if not windows or not LUID.fullmatch(adapter_luid):
        raise HandoffError("physical execution requires Windows and a selected DXGI LUID")
    native_run = values["image_reference"] == CROPS
    song_ticks = None
    if native_run:
        # verify() already checked every executable, attached NWP and exact
        # embedded song; derive the timeouts from the paired source and wire.
        song = json_object(member(root, "source/" + values["sources"]["song"]["path"]).read_bytes())
        package = member(root, values["arms"]["common"]["package"])
        exact_nwas = nwp.decode_package(package.read_bytes()).audio_song
        if not exact_nwas or digest(exact_nwas) != hash_value(values["song_sha256"]):
            raise HandoffError("bound native audio changed before timing")
        song_ticks, playback_timeout, collector_seconds = native_playback_limits(song, exact_nwas)
    output.mkdir(parents=True)
    raw = output / "private"
    raw.mkdir()
    report = {
        "format": "nw13.physical-film-evidence", "version": 1, "revision": revision, "tree": tree,
        "bundle_index_sha256": hash_value(index_sha), "source_graph_sha256": values["graph_sha256"],
        "song_sha256": values["song_sha256"], "render_size": values["render_size"],
        "image_reference": values["image_reference"],
        "window_mode": "borderless" if native_run else "maximized", "window_extent": unavailable("not_emitted_by_native_player"),
        "host": unavailable("physical_preflight_pending"), "arms": {},
        "adoption": {"status": "not_decided", "reason": "functional_image_performance_are_independent"},
    }
    def checked(name):
        path = member(root, name)
        if sha(path) != values["files"][name]:
            raise HandoffError(f"bundle member changed before use: {name}")
        return path
    def record():
        write_json(output / "summary.json", report)
    record()
    try:
        probe = checked(PROBE)
        probe_out = raw / "capability.json"
        observation = execute([probe, "--adapter-luid", adapter_luid, "--json", probe_out],
                              raw / "probe", cwd=raw, timeout=45)
        if observation["returncode"] != 0 or observation["timed_out"]:
            raise HandoffError("explicit physical capability query failed")
        snapshot = json_object(probe_out.read_bytes())
        adapter = snapshot["adapter"]
        if (snapshot.get("status") != "ok" or adapter["adapter_luid"].upper() != adapter_luid.upper()
                or not any(item.get("software") is False and all(item.get(key) == adapter.get(key)
                    for key in ("vendor_id", "device_id", "adapter_name")) for item in snapshot["adapters"])):
            raise HandoffError("queried adapter is not the selected physical hardware")
        # Study the same binary basename used in every arm; the individual
        # launch profiles are best-effort and are not a performance match proof.
        try:
            raw_host = gpu.observe(root / "arms/common", applications=(PLAYER,))
            exact_telemetry = True
        except TypeError:
            # Base revisions without shared application selection still provide
            # the physical observation, not film-specific power qualification.
            raw_host = gpu.observe(root / "arms/common")
            exact_telemetry = False
        write_json(raw / "host.json", raw_host)
        physical = host.evaluate_physical_virtualization_probe(raw_host.get("virtualization_probe"))
        if physical["valid"] is not True:
            raise HandoffError("shared physical/virtualization preflight rejected the host")
        qualified, reasons = (gpu.qualify_with_diagnostics(raw_host, adapter, applications=(PLAYER,))
                              if exact_telemetry else (None, ["film_application_selection_unavailable"]))
        write_json(raw / "host-qualification.json", {"qualification": qualified, "reasons": reasons})
        # Only explicit allowlisted observations enter the shareable summary.
        report["host"] = {"status": "physical", "device": devices.device_key(adapter["vendor_id"], adapter["device_id"]),
                          "representative_tier": devices.physical_device_tier(adapter["vendor_id"], adapter["device_id"]),
                          "gpu_power_telemetry": "observed" if qualified else "unavailable"}
        if qualified:
            env = qualified["environment"]
            report["host"]["wddm"] = env["wddm_driver_version"]
            report["host"]["clocks"] = env["gpu_clocks"]
            report["host"]["temperature_c"] = env["temperature_c"]
            report["host"]["enforced_limit_w"] = env["gpu_power_state"]["enforced_limit_w"]
        features = snapshot["features"]
        tier = film.native_raytracing_tier(features.get("raytracing_tier"))
        selection = film.normalize_probe_features(features)
        report["host"]["dxr_tier"] = int(tier) if tier is not None else None
        report["host"]["dxr_tier_status"] = ("unknown" if tier is None else
            "unsupported" if tier is film.NativeRaytracingTier.NOT_SUPPORTED else "reported")
        shader_model = selection["highest_shader_model"]
        report["host"]["shader_model"] = f"D3D12_SHADER_MODEL_{shader_model}" if shader_model else None
        env = {**os.environ, "NODEWERK_ADAPTER_LUID": adapter["adapter_luid"]}
        size, ticks, thresholds = values["render_size"], values["ticks"], values["tolerances"]
        run_root = raw / "runs"
        run_root.mkdir()
        experiment_setup = None
        for name in ARMS:
            if name not in values["arms"]:
                report["arms"][name] = unavailable("not_built_by_hosted_capability")
                continue
            if name == "dxr":
                if tier is None or selection["highest_shader_model"] is None:
                    report["arms"][name] = unavailable("physical_d3d12_feature_query_unknown")
                    continue
                try:
                    film.select_lowering("dxr_inline_ray_query", selection)
                except film.EvidenceError:
                    report["arms"][name] = {"status": "unsupported", "reason": "physical_d3d12_feature_query"}
                    continue
            arm = values["arms"][name]
            lane = run_root / name
            lane.mkdir()
            def check_arm():
                exe = checked(arm["executable"])
                checked(arm["package"])
                checked(arm["manifest"])
                return exe
            use_etw = collect_timing and PRESENTMON in values["files"]
            presentmon = checked(PRESENTMON) if use_etw else None
            # A single visible run per arm, with equal frame counts in timing mode.
            window = "--borderless" if native_run else "--maximized"
            args = [window,"--audio-evidence"] if native_run else [window,"--frames","420" if collect_timing else "120"]
            if native_run:
                pilot = execute([check_arm(), *args], lane/"visible", cwd=lane,env=env,timeout=playback_timeout)
            else:
                pilot = execute([check_arm(), *args], lane/"visible", cwd=lane,env=env,timeout=45,presentmon=presentmon)
            native = device_report(lane / "visible", pilot, adapter, snapshot["driver_version"])
            shown = (pilot["returncode"] == 0 and not pilot["timed_out"] and native["same_adapter"]
                     and (native["successful_present_calls"] or 0) > 0)
            if native_run:
                shown = shown and native["source_extent"] == size and native["present_extent"] == size
            metrics = {key: native[key] if native[key] is not None else unavailable("not_emitted_by_native_player")
                       for key in ("native_startup_us", "managed_committed_bytes", "acceleration_structure_bytes",
                                   "successful_present_calls", "frames_rendered", "present_sync_interval")}
            metrics["source_extent"] = native["source_extent"]
            metrics["present_extent"] = native["present_extent"]
            samples = []
            warmup_setup = None
            if native_run and shown:
                warm = native_sample(lane/"visible",pilot,native,size,bundle_identity=index_sha,song_ticks=song_ticks)
                warmup_setup = warm.get("setup")
                # A native playback pilot must reach the end of the actual
                # song on the bound display with stable audio, even without ETW.
                shown = warm.get("status")=="observed" and all(v==0 for v in warm["audio_counters"].values())
                metrics["warmup_audio"] = warm.get("audio_counters", unavailable("incomplete_song"))
                if name == "common":
                    experiment_setup = warmup_setup
            if native_run and shown and use_etw:
                for rep in range(1,4):
                    folder = lane / f"timing-{rep:02d}"
                    launch = execute([check_arm(), *args],folder,cwd=lane,env=env,timeout=playback_timeout,
                                     presentmon=presentmon,collector_seconds=collector_seconds,track_frame_type=True)
                    sample = native_sample(folder,launch,device_report(folder,launch,adapter,snapshot["driver_version"]),size,
                                           bundle_identity=index_sha,song_ticks=song_ticks)
                    samples.append(sample)
            metrics["vram_bytes"] = unavailable("no_process_scoped_video_memory_observation")
            budget = {}
            for slot, key in (("managed_committed_bytes", "max_memory_bytes"),
                              ("acceleration_structure_bytes", "max_as_bytes")):
                if key in arm["budgets"]:
                    observed, limit = native[slot], arm["budgets"][key]
                    budget[slot] = "unavailable" if observed is None else "pass" if observed <= limit else "exceeded"
            lane_reports = []
            thumbnails = bytearray()
            for tick in ticks if shown else ():
                target = lane / f"tick-{tick}.rgba32f"
                run_folder = lane / f"tick-{tick}"
                single = execute([check_arm(), window, "--tick", str(tick), "--film-capture", target],
                                 run_folder, cwd=lane, env=env, timeout=45)
                telemetry = device_report(run_folder, single, adapter, snapshot["driver_version"])
                try:
                    if (single["returncode"] != 0 or single["timed_out"] or not telemetry["same_adapter"]
                            or (native_run and (telemetry["source_extent"] != size or telemetry["present_extent"] != size))
                            or telemetry["tick"] != tick or not telemetry["successful_present_calls"]
                            or not target.is_file() or telemetry["image_bytes"] != target.stat().st_size):
                        raise HandoffError("native capture did not prove the bound tick/adapter/Present")
                    actual = read_frame(target, size)
                    row = {"tick": tick, "status": "observed",
                           "successful_present_calls": telemetry["successful_present_calls"],
                           "capture_sha256": sha(target)}
                    if values["image_reference"] == ORACLE:
                        expected = read_frame(checked(reference_name(tick)), size)
                        compared = comparison(actual, expected, thresholds)
                        row["oracle_checked_hosted_reference"] = compared
                        row["status"] = "pass" if compared["within_tolerance"] else "fail"
                    if native_run:
                        scores = [comparison(crop_pixels(actual, size, rect), read_frame(checked(crop_name(tick,i)),
                                  [rect[2]-rect[0],rect[3]-rect[1]]), thresholds)
                                  for i,rect in enumerate(crop_layout(size))]
                        row["graph_cpu_crops"] = scores
                        row["status"] = "pass" if all(s["within_tolerance"] for s in scores) else "fail"
                        append_thumbnail(thumbnails, actual, size)
                    if name != "common":
                        baseline = next((item for item in report["arms"]["common"]["correctness"]["ticks"]
                                         if item["tick"] == tick and item["status"] in {"pass", "observed"}), None)
                        if baseline:
                            common_capture = run_root / "common" / f"tick-{tick}.rgba32f"
                            if sha(common_capture) != baseline["capture_sha256"]:
                                raise HandoffError("physical common capture identity changed")
                            matched = comparison(actual, read_frame(common_capture, size), thresholds)
                            row["matched_physical_common"] = matched
                            if not matched["within_tolerance"]:
                                row["status"] = "fail"
                            elif values["image_reference"] == PEER:
                                row["status"] = "matched"
                        elif native_run:
                            row["status"] = "fail"
                            row["reason"] = "missing_accepted_common_readback"
                except (OSError, HandoffError):
                    row = {"tick": tick, "status": "fail", "reason": "invalid_native_capture"}
                lane_reports.append(row)
            if thumbnails:
                (lane / "contact-sheet.ppm").write_bytes(
                    f"P6\n160 {len(thumbnails)//480}\n255\n".encode("ascii")+thumbnails)
            states = {row["status"] for row in lane_reports}
            correctness = ("fail" if "fail" in states else next(iter(states)) if len(states) == 1
                           else "partial" if states else "unavailable")
            arm_report = {
                "functional": {"status": "pass" if shown else "fail", "returncode": pilot["returncode"],
                               "queried_adapter_bound": native["same_adapter"]},
                "correctness": {"status": correctness, "ticks": lane_reports,
                                "absolute_oracle_image_comparison": values["image_reference"] == ORACLE,
                                "matched_physical_common": name != "common" and bool(lane_reports) and
                                    all("matched_physical_common" in row for row in lane_reports),
                                "display_pixels": unavailable("GPU_readback_is_not_a_display_capture")},
                "metrics": metrics, "budgets": budget,
                "performance": (unavailable("functional_run_failed") if not shown
                                else unavailable("timing_not_requested") if not collect_timing
                                else unavailable("collector_not_bundled") if not use_etw
                                else performance(lane / "visible", pilot, native["present_sync_interval"])),
                "identity": {key: arm[key] for key in ("executable_sha256", "package_sha256", "manifest_sha256", "song_sha256")},
            }
            if native_run:
                arm_report["correctness"]["absolute_graph_cpu_crops"] = bool(lane_reports) and all("graph_cpu_crops" in row for row in lane_reports)
                arm_report["build_bytes_informational"] = arm.get("build_bytes")
                arm_report["performance"] = {"warmup":"excluded","warmup_setup":warmup_setup,"matched_samples":samples,
                    "native_1080p60":native_objective(samples,device=report["host"]["device"],qualified=qualified and experiment_setup == warmup_setup,
                                                      warmup_setup=warmup_setup, correct=correctness=="pass" and all(v=="pass" for v in budget.values()))}
            report["arms"][name] = arm_report
            record()
        report["performance_comparison"] = {"status": "observations_only" if collect_timing else "unavailable",
                                              "reason": "no_declared_timing_adoption_criterion"}
        if native_run:
            extents = [item["metrics"]["present_extent"] for item in report["arms"].values() if "metrics" in item]
            report["window_extent"] = size if extents and all(extent==size for extent in extents) else unavailable("incomplete_extent_agreement")
            report["performance_comparison"] = {"status":"per_arm_repeated_native_1080p60",
                                                "target_ms":1000/60,"required_samples":3}
        verify(root, index_sha=index_sha, revision=revision, tree=tree)
        report["bundle_unchanged"] = True
        report["status"] = "completed"
    except (HandoffError, OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as exc:
        (raw / "failure.txt").write_text(str(exc) + "\n", encoding="utf-8")
        report["status"] = "failed"
        report["failure"] = type(exc).__name__
        raise
    finally:
        # Never publish raw host IDs, Windows paths, LUIDs, text logs or commands here.
        record()
    return report


def reanalyze(*, root: Path, index_sha: str, revision: str, tree: str, evidence: Path, arm: str,
              summary_sha: str, capability_sha: str, launch_sha: str, collector_sha: str,
              csv_sha: str) -> dict:
    """Analyze one retained successful Windows capture without writing to either input."""
    root, evidence = root.resolve(strict=True), evidence.resolve(strict=True)
    values = verify(root, index_sha=index_sha, revision=revision, tree=tree)
    if root == evidence or evidence.is_relative_to(root) or root.is_relative_to(evidence):
        raise HandoffError("historical evidence and verified bundle must be separate")
    if arm not in values["arms"] or values["files"].get(PRESENTMON) != PRESENTMON_HASH:
        raise HandoffError("historical arm or pinned collector is not in this verified bundle")
    original = values["arms"][arm]
    def read(relative, expected):
        data = member(evidence, relative).read_bytes()
        if digest(data) != hash_value(expected):
            raise HandoffError(f"historical {Path(relative).name} hash differs from its retained copy")
        return data

    summary = json_object(read("summary.json", summary_sha))
    prefix = f"private/runs/{arm}/visible/"
    capability = json_object(read("private/capability.json", capability_sha))
    launch = json_object(read(prefix + "launch.json", launch_sha))
    metadata = json_object(read(prefix + timing.PRESENTMON_METADATA, collector_sha))
    csv_sha = hash_value(csv_sha)
    read(prefix + timing.PRESENTMON_CSV, csv_sha)
    identity = {key: original[key] for key in ("executable_sha256", "package_sha256", "manifest_sha256", "song_sha256")}
    arm_report = summary["arms"][arm]
    if (summary.get("format") != "nw13.physical-film-evidence" or summary.get("version") != 1
            or summary.get("status") != "completed" or summary.get("bundle_unchanged") is not True
            or summary.get("bundle_index_sha256") != hash_value(index_sha)
            or summary.get("revision") != revision or summary.get("tree") != tree
            or summary.get("render_size") != values["render_size"]
            or summary.get("window_mode") != "maximized" or summary["host"].get("status") != "physical"
            or arm_report.get("identity") != identity
            or arm_report["functional"].get("status") != "pass"
            or arm_report["functional"].get("queried_adapter_bound") is not True):
        raise HandoffError("historical summary is not a completed physical run of the selected arm")
    args = launch["argv"]
    if (not isinstance(args, list) or len(args) != 4 or args[1:] != ["--maximized", "--frames", "420"]
            or type(launch.get("returncode")) is not int or launch["returncode"] != 0
            or launch.get("timed_out") is not False
            or launch.get("presentmon") != timing.PRESENTMON_CSV or launch.get("presentmon_error") is not None
            or launch.get("executable_sha256", identity["executable_sha256"]) != identity["executable_sha256"]
            or launch.get("presentmon_sha256", PRESENTMON_HASH) != PRESENTMON_HASH):
        raise HandoffError("historical launch is not the successful bound timing run")
    launched = PureWindowsPath(args[0])
    arm_parts = PureWindowsPath(original["executable"]).parts
    if (not launched.is_absolute() or ".." in launched.parts
            or tuple(part.casefold() for part in launched.parts[-len(arm_parts):]) !=
                tuple(part.casefold() for part in arm_parts)):
        raise HandoffError("historical launch does not name the selected verified arm")
    try:
        timing.presentmon_binding(metadata, process_id=launch["pid"], expected_tool_sha256=PRESENTMON_HASH)
    except timing.PresentMonError as exc:
        raise HandoffError(exc.code) from exc
    old_bundle = launched.parents[len(arm_parts) - 1]
    old_collector = PureWindowsPath(metadata["presentmon_path"])
    old_csv = PureWindowsPath(metadata["command"][metadata["command"].index("--output_file") + 1])
    csv_parts = PureWindowsPath(prefix + timing.PRESENTMON_CSV).parts
    if (old_collector != old_bundle / PureWindowsPath(PRESENTMON)
            or not old_csv.is_absolute() or ".." in old_csv.parts
            or tuple(part.casefold() for part in old_csv.parts[-len(csv_parts):]) !=
                tuple(part.casefold() for part in csv_parts)
            or metadata.get("csv_sha256", csv_sha) not in (None, csv_sha)):
        raise HandoffError("historical collector or CSV belongs to a different bundle or arm")
    adapter = capability["adapter"]
    if (capability.get("status") != "ok" or not LUID.fullmatch(adapter.get("adapter_luid", ""))
            or summary["host"].get("device") != devices.device_key(adapter["vendor_id"], adapter["device_id"])
            or not any(item.get("software") is False and all(item.get(key) == adapter.get(key)
               for key in ("vendor_id", "device_id", "adapter_name")) for item in capability["adapters"])):
        raise HandoffError("historical physical adapter identity differs")
    logs = [read(prefix + f"{name}.bin", launch[f"{name}_sha256"]) for name in ("stdout", "stderr")]
    native = device_report(evidence / prefix, launch, adapter, capability["driver_version"], logs=logs)
    if (not native["same_adapter"] or not native["successful_present_calls"]
            or native["successful_present_calls"] != arm_report["metrics"].get("successful_present_calls")
            or native["present_sync_interval"] != arm_report["metrics"].get("present_sync_interval")):
        raise HandoffError("historical process logs do not bind the physical adapter and Present observations")
    measured = performance(evidence / prefix, launch, native["present_sync_interval"],
                           historical_csv_sha=csv_sha, metadata=metadata)
    return {"format": "nw13.physical-film-timing-reanalysis", "version": 1, "scope": "historical_only",
            "revision": revision, "tree": tree, "bundle_index_sha256": hash_value(index_sha),
            "arm": arm, "identity": identity, "device": summary["host"]["device"],
            "input_sha256": {key: hash_value(value) for key, value in (
                ("summary", summary_sha), ("capability", capability_sha), ("launch", launch_sha),
                ("collector", collector_sha), ("csv", csv_sha))}, "performance": measured}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    make = actions.add_parser("stage")
    for name in ("repo", "emitted", "probe", "python-root", "output"):
        make.add_argument("--" + name, required=True, type=Path)
    make.add_argument("--revision", required=True)
    make.add_argument("--presentmon", type=Path)
    make.add_argument("--presentmon-license", type=Path)
    make.add_argument("--receipt", type=Path)
    make.add_argument("--inspection-production", type=Path)
    make.add_argument("--prepared-inspection", action="store_true", help="seal an independently built, exact-tree inspection record")
    make.add_argument("--template", type=Path)
    make.add_argument("--dxc", type=Path)
    for mode in ("verify", "run", "reanalyze"):
        command = actions.add_parser(mode)
        command.add_argument("--root", type=Path, required=True)
        for name in ("index-sha", "revision", "tree"):
            command.add_argument("--" + name, required=True)
        if mode == "run":
            command.add_argument("--output", type=Path, required=True)
            command.add_argument("--adapter-luid", required=True)
            command.add_argument("--collect-timing", action="store_true")
        elif mode == "reanalyze":
            command.add_argument("--evidence", required=True, type=Path)
            command.add_argument("--arm", required=True, choices=tuple(ARMS))
            for name in ("summary-sha", "capability-sha", "launch-sha", "collector-sha", "csv-sha"):
                command.add_argument("--" + name, required=True)
    args = vars(parser.parse_args(argv))
    action = args.pop("action")
    try:
        if action == "stage":
            receipt = args.pop("receipt")
            production_path, template, dxc = (args.pop(name) for name in ("inspection_production", "template", "dxc"))
            prepared = args.pop("prepared_inspection")
            if prepared and production_path:
                raise HandoffError("choose existing or new inspection build, not both")
            if production_path:
                if not template or not dxc:
                    raise HandoffError("inspection staging requires a Windows template and the pinned offline DXC")
                from nw13_physical_inspection import build
                build(args["repo"], production_path, args["emitted"], template, dxc, args["revision"])
            elif template or dxc:
                raise HandoffError("template and DXC inputs are only for the build-only inspection profile")
            result = stage(**args, inspection=prepared or production_path is not None)
            if receipt is not None:
                write_json(receipt, result)
            print(json.dumps(result, sort_keys=True))
        elif action == "verify":
            result = verify(**args)
            print(json.dumps({key: result[key] for key in ("revision", "tree", "render_size", "ticks")}))
        elif action == "reanalyze":
            print(json.dumps(reanalyze(**args), sort_keys=True))
        else:
            result = run(**args)
            return evidence_exit_code(result,collect_timing=args["collect_timing"])
        return 0
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as exc:
        print(f"NW-13 physical handoff: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
