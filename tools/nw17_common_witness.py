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

import nw03_compiler as compiler
import nw08_editor as editor
import nw13_film as film
import nwp_package as nwp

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


def _file(path: Path, maximum: int, reason: str, *, exact: int | None = None) -> bytes:
    try:
        mode = path.lstat().st_mode
        require(stat.S_ISREG(mode), reason)
        with path.open("rb") as handle:
            raw = handle.read(maximum + 1)
    except OSError:
        raise WitnessError(reason) from None
    require(0 < len(raw) <= maximum and (exact is None or len(raw) == exact), reason)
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


def _expected_frame():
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
        schedule.extend((
            ("frame.barrier", (("u32", 4), ("resource_ref", 7))),
            ("frame.dispatch", tuple(("u32", n) for n in GRIDS[shader - 1]) + (("shader_ref", shader),)),
        ))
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
    parser.add_argument("--preview", type=Path, required=True)
    parser.add_argument("--dxc", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        receipt = run(args.preview, args.dxc)
    except WitnessError as error:
        print("NW17_COMMON_WITNESS_FAILURE=" + json.dumps({"reason": str(error), "preview_exit": error.exit_code}, separators=(",", ":")), file=sys.stderr)
        return 1
    except (OSError, ValueError, TypeError, KeyError, RuntimeError):
        print('NW17_COMMON_WITNESS_FAILURE={"reason":"source-compile-or-receipt-invalid","preview_exit":null}', file=sys.stderr)
        return 1
    print("NW17_COMMON_WITNESS=" + json.dumps(receipt, sort_keys=True, separators=(",", ":"), allow_nan=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
