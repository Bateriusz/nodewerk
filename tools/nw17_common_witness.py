"""Bounded NW-17 Common graph-present proof; never a production or physical receipt."""
from __future__ import annotations

import argparse
import copy
from dataclasses import dataclass
import hashlib
import json
import math
from pathlib import Path
import re
import stat
import struct
import subprocess
import sys
import tempfile

import audio_presentation_cues as audio_cues
import dependency_check
import nw03_compiler as compiler
import nw05_export as export
import nw08_editor as editor
import nw13_film as film
import nw17_reconstruction as reconstruction
import nwp_package as nwp
from offline_shader_pack import validate_dxil_container

ROOT = Path(__file__).resolve().parents[1]
RECIPE = "fixtures/nw17/common-headless-witness.v1.json"
SOURCE = "productions/nw15/latchkey.nwgraph"
SOURCE_EXTENT, EXTENT = (1920, 1080), (48, 27)
TICK, FOREIGN_TICK = 800, 96000
FORMAT = "nw17.common-headless-witness.v1"
LAYOUT = "graph-present-rgba32f-le"
CAPTURE_BYTES = math.prod(EXTENT) * 16
ROLES = ("CSMain", "FilmPrepare", "FilmRefit", "FilmParticles")
GRIDS = ((6, 4, 1), (4, 1, 1), (251, 1, 1), (2, 1, 1))
PREPARED_BYTES = 23456
_HASH = re.compile(r"[0-9a-f]{64}\Z")


class WitnessError(ValueError):
    def __init__(self, reason: str, *, exit_code: int | None = None):
        super().__init__(reason)
        self.exit_code = exit_code


def require(condition, reason):
    if not condition:
        raise WitnessError(reason)


def digest(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _json(raw: bytes):
    def pairs(items):
        result = dict(items)
        require(len(result) == len(items), "duplicate-json-field")
        return result

    def nonfinite(_value):
        raise WitnessError("nonfinite-json")

    return json.loads(raw, object_pairs_hook=pairs, parse_constant=nonfinite)


def _keys(value, keys):
    return isinstance(value, dict) and set(value) == set(keys.split())


def _file(path: Path, maximum: int | None, reason: str, *, exact: int | None = None) -> bytes:
    try:
        mode = path.lstat().st_mode
        require(stat.S_ISREG(mode), reason)
        with path.open("rb") as handle:
            raw = handle.read() if maximum is None else handle.read(maximum + 1)
    except OSError:
        raise WitnessError(reason) from None
    require(bool(raw) and (maximum is None or len(raw) <= maximum)
            and (exact is None or len(raw) == exact), reason)
    return raw


@dataclass(frozen=True)
class Inputs:
    source_sha256: str
    graph_sha256: str
    hlsl_sha256: str
    scene: bytes
    graph_text: str
    graph: compiler.GraphDocument
    max_abs: float
    rmse: float
    deadline_s: int


def _root(document):
    roots = [node for node in compiler._reachable_shader_roots(document)
             if node.operator_id == film.OPERATOR]
    require(len(roots) == 1, "film-root")
    return roots[0]


def _parse(text):
    document, diagnostics = compiler.parse_graph_text(text)
    require(document is not None and not diagnostics, "graph-parse")
    return document


def _raster_pair(document, node, extent):
    settings = json.loads(node.params["production"][0])
    require(tuple(settings["rendering"][k] for k in ("width", "height")) == extent
            and tuple(document.settings["nw05_output_" + k] for k in ("width", "height"))
            == tuple(map(str, extent)), "graph-raster")
    return settings


def _with_extent(document, old, extent):
    clone = copy.deepcopy(document)
    node = _root(clone)
    settings = _raster_pair(clone, node, old)
    settings["rendering"].update(width=extent[0], height=extent[1])
    node.params["production"] = [json.dumps(settings, sort_keys=True, separators=(",", ":"), allow_nan=False)]
    clone.settings.update(nw05_output_width=str(extent[0]), nw05_output_height=str(extent[1]))
    return clone


def _film(document, extent, primary_grid):
    root = _root(document)
    (_, recipes, bounds, scene, settings, emitter), dispatch, work = film.admit_film(document, root)
    require(dispatch.profile == "production-v1" and dispatch.extent == extent
            and dispatch.thread_group == (8, 8, 1) and dispatch.groups == primary_grid
            and film.history.read_feedback(document) is None
            and (len(scene.objects), len(scene.lights), emitter.count if emitter else 0) == (126, 10, 88)
            and (work["prepared_scene_bytes"], tuple(work["prepared_dispatch_groups"]),
                 tuple(work["refit_dispatch_groups"]), tuple(work["particle_dispatch_groups"]))
            == (PREPARED_BYTES, *GRIDS[1:]), "film-route")
    return (film.packed_scene(scene, recipes, bounds, settings["rendering"]["epsilon"]),
            film.emit(document, root, entry_point="CSMain"))


def derive(repo: Path = ROOT) -> Inputs:
    recipe = _json(_file(repo / RECIPE, 4096, "recipe-file"))
    require(_keys(recipe, "format source witness rgb_error_ceiling rationale")
            and recipe["format"] == FORMAT and isinstance(recipe["rationale"], str)
            and _keys(recipe["source"], "graph sha256 extent common_hlsl_sha256")
            and _keys(recipe["witness"], "extent graph_sha256 common_hlsl_sha256 scene_sha256 tick foreign_tick history_predecessor layout process_timeout_seconds")
            and _keys(recipe["rgb_error_ceiling"], "max_abs rmse"), "recipe-schema")
    source, witness, limits = (recipe[k] for k in ("source", "witness", "rgb_error_ceiling"))
    require(source["graph"] == SOURCE and source["extent"] == list(SOURCE_EXTENT)
            and witness["extent"] == list(EXTENT) and type(witness["tick"]) is int and witness["tick"] == TICK
            and type(witness["foreign_tick"]) is int and witness["foreign_tick"] == FOREIGN_TICK
            and witness["history_predecessor"] is None and witness["layout"] == LAYOUT
            and type(witness["process_timeout_seconds"]) is int and witness["process_timeout_seconds"] == 30
            and limits == {"max_abs": 1 / 16, "rmse": 1 / 80}
            and all(isinstance(value, str) and _HASH.fullmatch(value)
                    for row in (source, witness) for key, value in row.items() if key.endswith("sha256")),
            "recipe-contract")
    raw_source = _file(repo / SOURCE, 512 * 1024, "production-source-file")
    require(digest(raw_source) == source["sha256"], "production-source-hash")
    original = _parse(raw_source.decode("utf-8"))
    text = editor.emit_graph_text(_with_extent(original, SOURCE_EXTENT, EXTENT))
    require(digest(text.encode("utf-8")) == witness["graph_sha256"], "witness-graph-hash")
    candidate = _parse(text)
    # Reverse exactly the two extent pairs. No semantic change may be hidden in
    # reserialization, a copied scene, an edited operator or a different shader.
    require(editor.emit_graph_text(_with_extent(candidate, EXTENT, SOURCE_EXTENT))
            == editor.emit_graph_text(original), "witness-source-delta")
    original_scene, original_hlsl = _film(original, SOURCE_EXTENT, (240, 135, 1))
    scene, hlsl = _film(candidate, EXTENT, GRIDS[0])
    exact_hlsl = original_hlsl.replace("#define FRAME_WIDTH 1920\n", "#define FRAME_WIDTH 48\n", 1).replace(
        "#define FRAME_HEIGHT 1080\n", "#define FRAME_HEIGHT 27\n", 1)
    require(scene == original_scene and digest(scene) == witness["scene_sha256"]
            and original_hlsl != hlsl and hlsl == exact_hlsl
            and digest(original_hlsl.encode()) == source["common_hlsl_sha256"]
            and digest(hlsl.encode()) == witness["common_hlsl_sha256"], "witness-lowering")
    return Inputs(source["sha256"], witness["graph_sha256"], witness["common_hlsl_sha256"],
                  scene, text, candidate, limits["max_abs"], limits["rmse"], witness["process_timeout_seconds"])


def _expected_frame(primary_grid=GRIDS[0], *, exported=False):
    prefix = (
        ("frame.set_timeline", (("u32", 1), ("u64", 0))),
        ("frame.set_root_signature", (("root_signature_ref", 1),)),
        ("frame.set_root_constants", (("u32", 0), ("resource_ref", 1), ("u32", 4))),
        ("frame.set_descriptor_table", (("u32", 1), ("string", "cbv_srv_uav"), ("resource_ref", 2))),
        ("frame.set_descriptor_table", (("u32", 2), ("string", "cbv_srv_uav"), ("resource_ref", 6))),
        ("frame.set_descriptor_table", (("u32", 3), ("string", "cbv_srv_uav"), ("resource_ref", 7))),
    )
    schedule = []
    for shader in (2, 3, 4, 1):
        schedule.append(("frame.barrier", (("u32", 4), ("resource_ref", 7))))
        # The stock release export performs two additional output UAV
        # barriers; the bounded compiler-only preview does not.
        output_barrier = ("frame.barrier", (("u32", 4), ("resource_ref", 2)))
        if exported and shader == 1:
            schedule.append(output_barrier)
        schedule.append(("frame.dispatch", tuple(("u32", n) for n in (primary_grid, *GRIDS[1:])[shader - 1])
                         + (("shader_ref", shader),)))
        if exported and shader == 1:
            schedule.append(output_barrier)
    return prefix + tuple(schedule) + (("frame.present", (("resource_ref", 2),)),)


@dataclass(frozen=True)
class PackageProof:
    sha256: str
    instructions: tuple[str, ...]


def package_proof(raw: bytes, report: dict, inputs: Inputs, *, portable_dev=False) -> PackageProof:
    # Portable DXC may emit a genuine development package; it is never accepted
    # by the default production/hosted path, even if its structure is correct.
    pkg = nwp.decode_package(raw, allow_dev=portable_dev)
    caps = pkg.capability
    require((pkg.flags & 1 or portable_dev) and not pkg.history and pkg.audio_song is None
            and pkg.dev_metadata is None and caps.profile_id == nwp.COMMON_PROFILE_ID
            and not caps.optional_profile_id and not caps.runtime_dxc_dependency
            and not caps.runtime_slang_dependency, "package-common-profile")
    rows = report["fixture"]["shaders"]
    require(report["source_graph"]["sha256"] == inputs.graph_sha256
            and report["compiler"]["fingerprint"] == caps.compiler_fingerprint
            and report["package"]["sha256"] == digest(raw) and report["package"]["size_bytes"] == len(raw)
            and report["toolchain"]["identity"] == caps.toolchain_identity
            and report["toolchain"]["test_payload"] is False
            and report["toolchain"]["semantic_digest_test_identity"] is False
            and (portable_dev or (report["toolchain"]["pinned"] is True
                                  and report["package"]["release"] is True)), "compile-binding")
    require(len(pkg.shaders) == len(rows) == len(ROLES), "shader-inventory")
    for i, (shader, row, role) in enumerate(zip(pkg.shaders, rows, ROLES, strict=True), 1):
        require((shader.shader_id, shader.entry_point, shader.target, shader.root_signature_id,
                 shader.thread_group_x, shader.thread_group_y, shader.thread_group_z)
                == (i, role, "cs_6_0", 1, 8, 8, 1)
                and (row["shader_id"], row["entry_point"], row["target"], row["hlsl_sha256"], row["blob_sha256"])
                == (i, role, "cs_6_0", inputs.hlsl_sha256, digest(shader.blob)), "shader-binding")
    table = [p for p in pkg.parameters if p.type == "film_scene_v1"]
    require(len(table) == 1 and table[0].parameter_id == 6 and table[0].name == "nw.buffer.init.6"
            and table[0].value == inputs.scene, "scene-binding")
    for key, size in zip(("width", "height"), EXTENT, strict=True):
        values = [p.value for p in pkg.parameters if p.name == f"nw05.present.{key}" and p.type == "uint"]
        require(values == [struct.pack("<I", size)], "package-extent")
    resources = tuple((r.resource_id, r.name, r.format, r.usage, r.kind, r.size_bytes) for r in pkg.resources)
    require(resources == ((1, "params", "DXGI_FORMAT_R32G32B32A32_FLOAT", "cbv", "buffer", 64),
                          (2, "output", "DXGI_FORMAT_R32_UINT", "uav", "buffer", CAPTURE_BYTES),
                          (6, "input", "DXGI_FORMAT_R32_UINT", "srv", "buffer", len(inputs.scene)),
                          (7, "film_prepared", "DXGI_FORMAT_R32_UINT", "uav", "buffer", PREPARED_BYTES)),
            "package-resources")
    frame = tuple((ins.opcode, tuple((op.type, op.value) for op in ins.operands)) for ins in pkg.frame)
    require(frame == _expected_frame(), "package-schedule")
    return PackageProof(digest(raw), tuple(ins[0] for ins in frame))


def _delivery_bytes(out: Path, mode: str):
    directory = out / mode
    require(directory.is_dir() and not directory.is_symlink(), "delivery-directory")
    members = tuple(directory.iterdir())
    files = [p for p in members if p.suffix.lower() == ".nwp"]
    executables = [p for p in members if p.suffix.lower() == ".exe"]
    require(len(files) == len(executables) == 1
            and not any(p.suffix.lower() == ".dll" for p in directory.rglob("*")), "delivery-inventory")
    raw = _file(files[0], nwp.MAX_PACKAGE_BYTES, "delivery-nwp")
    # NWP has a reader limit; do not extend it to the full standalone or
    # impose a size budget on production artifacts or their metadata.
    exe = _file(executables[0], None, "delivery-exe")
    manifest = _file(directory / "link-manifest.json", None, "delivery-manifest")
    report = _file(directory / "size-report.json", None, "delivery-size-report")
    return raw, exe, manifest, report


def _release_delivery(raw: bytes, exe: bytes, manifest_raw: bytes, report_raw: bytes, mode: str,
                      document, scene: bytes, song: bytes, cues: dict) -> dict:
    try:
        # NW-17 never uses the digest-only frozen manifest form. Compare the
        # actual standalone's full extracted payloads, not its sibling's report.
        embedded, embedded_manifest = export.extract_embedded_package(exe)
        image = exe[:len(exe) - len(embedded) - len(embedded_manifest) - export.EMBED_FOOTER_SIZE]
        pe = dependency_check.parse_pe64_sections_and_imports(image)
    except (export.ExportError, ValueError, struct.error):
        raise WitnessError("delivery-pe-format") from None
    require(embedded == raw and embedded_manifest == manifest_raw, "delivery-pe-identity")
    require(pe["machine"] == 0x8664 and bool(pe["imports"])
            and not any(dll.lower().startswith(("sl.", "nvngx", "_nvngx"))
                        for dll in (*pe["imports"], *pe["delay_imports"])), "delivery-pe-imports")

    manifest = _json(manifest_raw)
    require(manifest["retained"]["dependencies"] == sorted({dll.lower().removesuffix(".dll") for dll in pe["imports"]}),
            "delivery-pe-closure")
    binding = {"package_sha256": digest(raw), "manifest_file_sha256": digest(manifest_raw),
               "executable_sha256": digest(exe)}
    require(_json(report_raw)["export_file_binding"] == binding, "delivery-export-file-binding")
    require(manifest["manifest_sha256"] == "sha256:v1:" + digest(nwp.canonical_json_bytes(
        {key: value for key, value in manifest.items() if key != "manifest_sha256"}))
        and manifest["package_sha256"] == digest(raw), "delivery-manifest-hash")
    try:
        pkg = nwp.decode_package(embedded, allow_dev=False)
    except nwp.PackageValidationError:
        raise WitnessError("delivery-release-package") from None
    caps = pkg.capability
    require(pkg.flags == (1 | nwp.AUDIO_EXTENSION_FLAG) and pkg.dev_metadata is None and not pkg.stateful,
            "delivery-release-package")
    require((caps.profile_id, caps.requirements_digest, caps.optional_profile_id,
                 caps.optional_requirements_digest) == (nwp.COMMON_PROFILE_ID, nwp.COMMON_REQUIREMENTS_DIGEST, "", "")
            and (manifest["profile_id"], manifest["requirements_digest"], manifest["optional_profile_id"])
            == (caps.profile_id, caps.requirements_digest, caps.optional_profile_id)
            and not caps.runtime_dxc_dependency and not caps.runtime_slang_dependency,
            "delivery-common-profile")
    require(pkg.audio_song == song and manifest["audio"]["song_sha256"] == digest(song)
            and manifest["audio"]["song_bytes"] == len(song)
            and manifest["audio"]["presentation_cues"] == cues, "delivery-audio-identity")

    selected, spec = reconstruction.prepare(document, mode)
    root = _root(selected)
    extent = SOURCE_EXTENT if spec is None else spec.input_extent
    grid = ((extent[0] + 7) // 8, (extent[1] + 7) // 8, 1)
    actual_frame = tuple((ins.opcode, tuple((op.type, op.value) for op in ins.operands)) for ins in pkg.frame)
    require(actual_frame == _expected_frame(grid, exported=True)
            and manifest["present_geometry"] == dict(zip(("width", "height"), SOURCE_EXTENT, strict=True))
            and [r.size_bytes for r in pkg.resources if (r.resource_id, r.name) == (2, "output")]
            == [math.prod(extent) * 16], "delivery-raster-schedule")
    for key, value in zip(("width", "height"), extent, strict=True):
        require([p.value for p in pkg.parameters if p.name == f"nw05.present.{key}" and p.type == "uint"]
                == [struct.pack("<I", value)], "delivery-raster-parameters")
    require([p.value for p in pkg.parameters if p.type == "film_scene_v1"] == [scene], "delivery-scene-binding")

    mode_prefixes = (reconstruction.PREFIX, "nw17.transport_reset.")
    base_ids = [p.parameter_id for p in pkg.parameters if not p.name.startswith(mode_prefixes)]
    mode_params = [p for p in pkg.parameters if p.name.startswith(mode_prefixes)]
    roles = ROLES if spec is None else (*ROLES, reconstruction.GUIDE)
    require(tuple(s.entry_point for s in pkg.shaders) == roles
            and all((s.shader_id, s.target, s.root_signature_id, s.thread_group_x, s.thread_group_y, s.thread_group_z)
                    == (i, "cs_6_0", 1, 8, 8, 1) for i, s in enumerate(pkg.shaders, 1)),
            "delivery-shader-roles")
    if spec is None:
        require("reconstruction" not in manifest and manifest["optional_artifact"] is False
                and not mode_params, "delivery-native-role")
    else:
        expected = spec.parameters(max(base_ids) + 1)
        _, _, _, source_scene, settings, _ = film.read_film(selected, root)
        timing, _ = film.film_timing(source_scene, settings)
        resets = sorted({row["presentation_tick"] for row in timing.events
                         if row["kind"] in {"freeze", "reverse", "resume"}})
        expected += tuple(nwp.ParameterRecord(max(base_ids) + 1 + len(expected) + i,
                          f"nw17.transport_reset.{i:04x}", "uint", "initialization", 1, struct.pack("<I", tick))
                          for i, tick in enumerate(resets))
        meta = manifest["reconstruction"]
        guide = meta["guides"]
        metadata = {k: v for k, v in meta.items() if k != "guides"}
        require(manifest["optional_artifact"] is True and mode_params == list(expected)
                and metadata == spec.metadata() and guide["entry_point"] == reconstruction.GUIDE
                and guide["shader_model"] == pkg.shaders[-1].target and guide["test_payload"] is False
                and guide["blob_sha256"] == digest(pkg.shaders[-1].blob)
                and guide["hlsl_sha256"] == digest(film.emit_guides(selected, root).encode())
                and guide["transport_resets"] == resets, "delivery-optional-role")
    # Bind scheduled blobs and source-derived HLSL roles. The player-owned
    # optional guide is deliberately not in the authored dispatch sequence.
    emit = film.emit if spec is None else film.emit_reconstruction
    source_hash = digest(emit(selected, root, entry_point="CSMain").encode())
    ordinary = manifest["shaders"]
    require(len(ordinary) == len(ROLES)
            and [(r["specialization_id"], r["target"], r["hlsl_sha256"], r["blob_sha256"])
                 for r in ordinary]
            == [(role, s.target, source_hash, digest(s.blob)) for role, s in
                zip(("film", "film.prepare", "film.refit", "film.sprites"), pkg.shaders[:len(ROLES)], strict=True)],
            "delivery-shader-binding")
    try:
        for shader in pkg.shaders:
            validate_dxil_container(shader.blob, allow_test_container=False, reject_debug_reflection=True)
    except ValueError:
        raise WitnessError("delivery-release-dxil") from None
    return {**binding, "input_extent": list(extent), "output_extent": list(SOURCE_EXTENT)}



def verify_delivery(out: Path) -> dict:
    inputs = derive()
    source_path = ROOT / SOURCE
    source = _file(source_path, 512 * 1024, "production-source-file")
    require(digest(source) == inputs.source_sha256, "production-source-hash")
    document = _parse(source.decode("utf-8"))
    song = export.read_audio_song(str(source_path.with_suffix(".song.json")), film_document=document)
    cues = audio_cues.from_film(document, song)
    require(bool(cues), "delivery-source-cues")
    receipts = {}
    for mode in reconstruction.MODE_NAMES:
        receipts[mode] = _release_delivery(*_delivery_bytes(out, mode), mode, document, inputs.scene, song, cues)
    require(len({receipt["package_sha256"] for receipt in receipts.values()}) == len(receipts),
            "delivery-mode-alias")
    return {"source_graph_sha256": inputs.source_sha256, "song_sha256": digest(song), "modes": receipts}


def reference(inputs: Inputs, tick: int) -> tuple[float, ...]:
    require(type(tick) is int and tick in (TICK, FOREIGN_TICK), "reference-clock")
    oracle = film.FrameOracle(inputs.graph, _root(inputs.graph), width=EXTENT[0], height=EXTENT[1])
    require(oracle.feedback is None, "reference-history")
    image = tuple(oracle.render(tick))
    _pixels(image)
    return image


def _pixels(image):
    require(len(image) == math.prod(EXTENT) * 4 and all(map(math.isfinite, image)), "nonfinite-or-invalid-pixels")
    require(all(v == 1.0 for v in image[3::4]), "nonopaque-alpha")


def _rgb_error(current, expected):
    differences = [abs(a - b) for i, (a, b) in enumerate(zip(current, expected, strict=True)) if i % 4 != 3]
    return max(differences), math.sqrt(math.fsum(d*d for d in differences) / len(differences))


def verify_capture(*, raw: bytes, stats: dict, exit_code: int, tick: int, proof: PackageProof,
                   inputs: Inputs, expected: tuple[float, ...], foreign: tuple[float, ...]) -> dict:
    if type(exit_code) is not int or exit_code != 0:
        raise WitnessError("native-exit", exit_code=exit_code if type(exit_code) is int and 0 <= exit_code <= 65535 else None)
    require(type(tick) is int and tick == TICK, "capture-clock")
    require(isinstance(stats, dict) and stats.get("package_sha256") == proof.sha256,
            "loaded-package")
    for key, value in {"width": EXTENT[0], "height": EXTENT[1], "frames_rendered": 1, "frames_presented": 0}.items():
        require(type(stats.get(key)) is int and stats[key] == value, "native-extent-or-frame-count")
    require(stats.get("fence_retired") is True and stats.get("using_aliased_plan") is False, "native-retirement")
    require(stats.get("frame_instructions") == list(proof.instructions), "native-schedule")
    require(len(raw) == CAPTURE_BYTES, "capture-size")
    image = struct.unpack(f"<{CAPTURE_BYTES // 4}f", raw)
    for values in (image, expected, foreign):
        _pixels(values)
    foreign_max, foreign_rmse = _rgb_error(foreign, expected)
    # Keep a meaningful separation, not merely a negative one ULP outside tolerance.
    require(foreign_max > 2 * inputs.max_abs and foreign_rmse > 2 * inputs.rmse, "foreign-control-not-discriminating")
    maximum, rmse = _rgb_error(image, expected)
    require(maximum <= inputs.max_abs and rmse <= inputs.rmse, "pixel-difference")
    return {
        "format": FORMAT, "source_graph_sha256": inputs.source_sha256, "witness_graph_sha256": inputs.graph_sha256,
        "loaded_package_sha256": proof.sha256, "extent": list(EXTENT), "tick": TICK,
        "history_predecessor": None, "layout": LAYOUT, "capture_sha256": digest(raw),
        "capture_bytes": CAPTURE_BYTES, "frames_rendered": 1, "frames_presented": 0,
        "retired": True, "rgb_max_abs": maximum, "rgb_rmse": rmse,
        "foreign_rgb_max_abs": foreign_max, "foreign_rgb_rmse": foreign_rmse,
        "cpu_reference_sha256": digest(struct.pack(f"<{len(expected)}d", *expected)),
    }


def _fresh_capture(preview: Path, package: Path, work: Path, deadline: int):
    capture_dir = work / "capture"
    stats_file = work / "capture-stats.json"
    require(not capture_dir.exists() and not capture_dir.is_symlink()
            and not stats_file.exists() and not stats_file.is_symlink(), "stale-capture-path")
    command = [str(preview), "--package", str(package), "--tick", str(TICK), "--width", str(EXTENT[0]),
               "--height", str(EXTENT[1]), "--allow-software-adapter", "--capture-dir", str(capture_dir),
               "--stats-json", str(stats_file)]
    try:
        completed = subprocess.run(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                   timeout=deadline, check=False)
    except subprocess.TimeoutExpired:
        raise WitnessError("fixture-process-deadline") from None
    except OSError:
        raise WitnessError("preview-launch") from None
    if completed.returncode != 0:
        raise WitnessError("native-exit", exit_code=completed.returncode if 0 <= completed.returncode <= 65535 else None)
    require(capture_dir.is_dir() and not capture_dir.is_symlink()
            and sorted(p.name for p in capture_dir.iterdir()) == [f"tick_{TICK}.rgba32f"], "capture-inventory")
    return (_file(capture_dir / f"tick_{TICK}.rgba32f", CAPTURE_BYTES, "capture-file", exact=CAPTURE_BYTES),
            _json(_file(stats_file, 64 * 1024, "capture-stats")), completed.returncode)


def run(preview: Path, dxc: Path) -> dict:
    require(sys.platform == "win32", "native-windows-required")
    preview, dxc = preview.resolve(strict=True), dxc.resolve(strict=True)
    require(preview.is_file() and dxc.is_file(), "preview-or-dxc-file")
    with preview.open("rb") as host:
        host_sha = hashlib.file_digest(host, "sha256").hexdigest()
    inputs = derive()
    expected, foreign = reference(inputs, TICK), reference(inputs, FOREIGN_TICK)
    with tempfile.TemporaryDirectory(prefix="nw17-common-witness-") as temp:
        work = Path(temp)
        graph = work / "common-witness.nwgraph"
        nwp_file = work / "common-witness.nwp"
        graph.write_bytes(inputs.graph_text.encode("utf-8"))
        report = compiler.compile_package(graph, nwp_file, dxc_executable=str(dxc), optimization="O2")
        proof = package_proof(_file(nwp_file, nwp.MAX_PACKAGE_BYTES, "package-file"), report, inputs)
        raw, stats, exit_code = _fresh_capture(preview, nwp_file, work, inputs.deadline_s)
        receipt = verify_capture(raw=raw, stats=stats, exit_code=exit_code, tick=TICK, proof=proof,
                                 inputs=inputs, expected=expected, foreign=foreign)
        with preview.open("rb") as host:
            require(hashlib.file_digest(host, "sha256").hexdigest() == host_sha, "preview-changed")
        return {**receipt, "preview_sha256": host_sha}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--preview", type=Path)
    parser.add_argument("--dxc", type=Path)
    parser.add_argument("--verify-delivery", type=Path)
    args = parser.parse_args(argv)
    delivery = args.verify_delivery is not None
    if delivery and (args.preview is not None or args.dxc is not None) or (
            not delivery and (args.preview is None or args.dxc is None)):
        parser.error("specify --verify-delivery alone or both --preview and --dxc")
    kind = "NW17_EXPORT_BINDING" if delivery else "NW17_COMMON_WITNESS"
    try:
        receipt = verify_delivery(args.verify_delivery) if delivery else run(args.preview, args.dxc)
    except WitnessError as error:
        print(kind + "_FAILURE=" + json.dumps({"reason": str(error), "preview_exit": error.exit_code}, separators=(",", ":")), file=sys.stderr)
        return 1
    except (OSError, ValueError, TypeError, KeyError, AttributeError, RuntimeError, struct.error):
        print(kind + '_FAILURE={"reason":"source-compile-or-receipt-invalid","preview_exit":null}', file=sys.stderr)
        return 1
    print(kind + "=" + json.dumps(receipt, sort_keys=True, separators=(",", ":"), allow_nan=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
