#!/usr/bin/env python3
"""Build and verify NW-13 artifacts from a clean measured revision."""
from __future__ import annotations

import argparse
import base64
from contextlib import ExitStack
from copy import deepcopy
import hashlib
from functools import partial
import json
import math
import os
import subprocess
import struct
import sys
import tempfile
from pathlib import Path
from typing import Any, Sequence

from ci.profiling import call as profile_call, stage

import dependency_check
import nw03_compiler
import nw05_export
import nw08_editor
import nw13_evidence as evidence
import nw13_film
import nw13_history
import nw13_render
import nw13_scene
import nw13_production as production
import nwp_package as nwp
from ci import native_budget, native_build


def _sha256(value: bytes) -> str:
    return "sha256:" + hashlib.sha256(value).hexdigest()


def verify_native_benchmark_controls(executable):
    # Linkage sanity for the actual immutable PE, not a claim that CI ran
    # its desktop benchmark. The physical packet later requires real counters.
    for marker in (b"--audio-evidence", b"NW14_RENDER_SAMPLE=", b"NW14_COMPLETE_SONG=", b"NW14_FOREGROUND=",
                   b"NW14_ETW_GUARD_PRESENTS=", b"NW14_PRESENT_QPC=", b"NW14_QPC_FREQUENCY=",
                   b"NW14_EXTENT_STABLE=", b"NW14_SOURCE_WIDTH=", b"AUDIO_PLAYBACK_EVIDENCE_V1="):
        if marker not in executable:
            raise evidence.EvidenceError(f"native standalone missing linked benchmark control: {marker.decode('ascii')}")


def _description(result: nw05_export.ExportResult) -> dict[str, Any]:
    artifact = result.artifacts[nwp.COMMON_PROFILE_ID]
    if artifact.executable_bytes is None:
        raise evidence.EvidenceError("export did not produce a standalone executable")
    executable = artifact.executable_bytes
    if artifact.manifest.get("film_workload", {}).get("profile") == "production-v1" and artifact.package.audio_song:
        verify_native_benchmark_controls(executable)
    pe = dependency_check.parse_pe64_sections_and_imports(executable)
    imports = [
        f"{library.lower()}!{symbol}"
        for key in ("imports_by_dll", "delay_imports_by_dll")
        for library, symbols in pe[key].items() for symbol in symbols
    ]
    accounting = nw05_export.size_observation(
        artifact.size_report, executable, profile=artifact.profile_id,
        accounting_phase="stateful-informational-finalized" if artifact.package.history else "stateless-finalized",
    )
    distribution = accounting["distribution"]
    directory = Path(result.output_directory)
    package_file = "common.nwp" if artifact.package.history else f"{Path(artifact.executable_name).stem}.nwp"
    manifest_file = accounting["distribution_accounting"]["counted_manifest_path"]
    files = {package_file: distribution["package_bytes"], manifest_file: distribution["manifest_bytes"],
             artifact.executable_name: distribution["executable_bytes"], **distribution["artifact_files"]}
    for name, expected in files.items():
        if not (directory / name).is_file() or (directory / name).stat().st_size != expected:
            raise evidence.EvidenceError(f"exported file byte count does not match the size record: {name}")
    actual_payloads = {package_file: artifact.package_bytes, artifact.executable_name: executable,
                       manifest_file: nw05_export.optimizer.manifest_bytes(artifact.manifest)}
    if any((directory / name).read_bytes() != contents for name, contents in actual_payloads.items()):
        raise evidence.EvidenceError("exported executable, package or manifest differs from measured build bytes")
    total = sum(files.values())
    if total != distribution["total_distributed_bytes"]:
        raise evidence.EvidenceError("exported file byte counts do not sum to the reported distribution")
    lowering = artifact.manifest.get("film_lowering", {})
    return {
        "distribution_bytes": total,
        "size_accounting": {
            "status": "informational",
            "export_files": dict(sorted(files.items())),
            "package_bytes": distribution["package_bytes"],
            "executable": accounting["executable"],
        },
        "release_code_bytes": sum(section["virtual_size_bytes"] for section in pe["sections"]
                                  if section["characteristics_flags"] & 0x20000000),
        "shader_bytes": int(artifact.size_report["content"]["unique_shader_blob_bytes"]) + int(lowering.get("inline_shader_bytes", 0)),
        "sections": {
            section: (value["size_bytes"], value["records"])
            for section, value in nw05_export.section_sizes(artifact.package_bytes).items()
        },
        "imports": sorted(imports),
        "executable_sha256": _sha256(executable),
        "package_sha256": _sha256(artifact.package_bytes),
        "audio_song_sha256": _sha256(artifact.package.audio_song) if artifact.package.audio_song else None,
        "manifest_sha256": artifact.manifest["manifest_sha256"],
        "film_lowering": lowering or None,
        "manifest_file_sha256": _sha256(nw05_export.optimizer.manifest_bytes(artifact.manifest)),
        "dependency_identities": sorted(
            (item["name"], item["kind"], item["distributed_bytes"])
            for item in artifact.size_report["dependencies"] if item["included"]
        ),
    }


def _read_capture(path, dimensions):
    first = path.read_bytes()
    expected = dimensions[0] * dimensions[1] * 16
    if len(first) != expected:
        raise evidence.EvidenceError(f"capture does not contain {dimensions[0]}x{dimensions[1]} RGBA32F pixels")
    pixels = struct.unpack(f"<{expected // 4}f", first)
    if any(not math.isfinite(channel) for channel in pixels):
        raise evidence.EvidenceError("capture contains a nonfinite pixel channel")
    if any(alpha != 1.0 for alpha in pixels[3::4]):
        raise evidence.EvidenceError("film capture has invalid opaque presentation alpha")
    return first, pixels


def _capture(executable, directory, dimensions, *, tick, adapter=None, timeout=180.0):
    directory.mkdir(parents=True, exist_ok=True)
    frame = directory / f"tick-{tick:06d}.rgba32f"
    frame.unlink(missing_ok=True)
    environment = {**os.environ, "NODEWERK_ADAPTER_LUID": adapter} if adapter else None
    observation = evidence.smoke_observation(
        str(executable.resolve()),
        ["--tick", str(tick), "--headless", "--allow-software-adapter", "--film-capture", str(frame.resolve())],
        environment=environment, timeout=timeout,
    )
    if observation["status"] == "pass":
        try:
            raw, _ = _read_capture(frame, dimensions)
        except (OSError, evidence.EvidenceError) as exc:
            observation.update(status="error", error=f"incomplete film readback: {exc.__class__.__name__}")
        else:
            observation["capture"] = frame.name
            observation["capture_sha256"] = _sha256(raw)
    return observation


def _smoke(result, directory, dimensions, *, tick=148800, adapter=None):
    artifact = result.artifacts[nwp.COMMON_PROFILE_ID]
    return _capture(directory / artifact.executable_name, directory, dimensions, tick=tick, adapter=adapter)


def film_memory_budget(graph):
    # Four distinct full-raster buffers + retired frame slots + player overhead.
    # A bounded execution resource budget; this is NOT an artifact byte ceiling.
    document = nw03_compiler.load_graph(graph)
    return nw05_export.profile_memory_budget(document, default=64 * 1024**2)


def _export(graph, directory, build, template, dxc, audio_payload=None, *, selection=None, revision=None):
    extra = {}
    if selection:
        payload = build / "ray"
        try:
            shader = nw13_film.compile_inline_ray_payload(nw03_compiler.load_graph(graph), payload, dxc)
        except (ValueError, OSError) as error:
            raise evidence.EvidenceError(str(error)) from error
        extra = {"film_optional_provenance": {
            **selection, **shader, "revision": revision,
            "command_abi_profile": nwp.COMMON_PROFILE_ID, "runtime_dependencies": ["d3d12", "dxgi"],
        }}
    return nw05_export.export_graph(
        graph, directory,
        settings=nw05_export.ExportSettings(
            byte_ceiling=None,
            memory_budget=film_memory_budget(graph), player_template=str(template),
            specialized_build_root=str(build / "native"),
            film_inline_ray_payload_dir=str(payload) if selection else "",
        ),
        dxc_executable=str(dxc), cache_dir=str(build / "dxc-cache"),
        audio_song_payload=audio_payload, **extra,
    )


def _capture_difference(first, second, dimensions):
    """Explain a strict byte mismatch without relaxing the acceptance gate."""
    a, _ = _read_capture(first, dimensions)
    b, _ = _read_capture(second, dimensions)
    width, height = dimensions
    changed = channels = 0
    maximum = squares = 0.0
    box = [width,height,-1,-1]
    examples = []
    import heapq
    for i, (va,vb) in enumerate(zip(struct.iter_unpack("<4f",a),struct.iter_unpack("<4f",b),strict=True)):
        start = i*16
        aa,bb = a[start:start+16],b[start:start+16]
        if aa==bb:
            continue
        x,y=i%width,i//width
        changed+=1
        box=[min(box[0],x),min(box[1],y),max(box[2],x),max(box[3],y)]
        channels+=sum(aa[j:j+4]!=bb[j:j+4] for j in range(0,16,4))
        delta=[abs(p-q) for p,q in zip(va,vb,strict=True)]
        err=max(delta)
        maximum=max(maximum,err)
        squares+=sum(d*d for d in delta)
        item=(err,i,va,vb)
        if len(examples)<16:
            heapq.heappush(examples,item)
        elif item>examples[0]:
            heapq.heapreplace(examples,item)
    return {"first_sha256":_sha256(a),"second_sha256":_sha256(b),
            "different_pixels":changed,"different_float_words":channels,
            "pixel_bounds_inclusive":box if changed else None,"max_abs":maximum,
            "rmse":math.sqrt(squares/(width*height*4)),
            "largest":[{"pixel":[i%width,i//width],"first":va,"second":vb,"max_abs":err}
                       for err,i,va,vb in sorted(examples,reverse=True)]}


# Diagnostics only. The ordinary 48 x 27 witness costs 41,472 decoded bytes.
# Never upload a pair of arbitrary full-resolution renders on failure.
_ORIGINAL_CAPTURE_PAIR_MAX_BYTES = 256 * 1024
_ORIGINAL_CAPTURE_PAIR_REPORT = "determinism-original-captures.json"


def _retain_original_capture_pair(output, originals, dimensions, tick, difference):
    """Keep the first pair byte-exact and atomic, separately from mutable replays."""
    width, height = dimensions
    if width <= 0 or height <= 0:
        raise evidence.EvidenceError("invalid original diagnostic capture dimensions")
    size = width * height * 16
    if 2 * size > _ORIGINAL_CAPTURE_PAIR_MAX_BYTES:
        return "over_diagnostic_budget"
    root = output.resolve(strict=True)
    report = {"diagnostic_only": True, "encoding": "base64",
              "format": "rgba32f-le", "tick": tick, "dimensions": list(dimensions), "captures": {}}
    for arm, sha_key in (("a", "first_sha256"), ("b", "second_sha256")):
        path = originals[arm].resolve(strict=True)
        expected = root / f"independent-{arm}" / f"tick-{tick:06d}.rgba32f"
        if path != expected or not path.is_file():
            raise evidence.EvidenceError("invalid original diagnostic capture path")
        with path.open("rb") as stream:
            raw = stream.read(size + 1)
        digest = _sha256(raw)
        if len(raw) != size or digest != difference[sha_key]:
            raise evidence.EvidenceError("original diagnostic capture size or hash changed")
        report["captures"][arm] = {"size_bytes": size, "sha256": digest,
                                   "data": base64.b64encode(raw).decode("ascii")}
    temp = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", newline="\n", dir=root,
                                         prefix=".original-captures-", suffix=".tmp", delete=False) as handle:
            temp = Path(handle.name)
            json.dump(report, handle, sort_keys=True, separators=(",", ":"), allow_nan=False)
            handle.write("\n")
        temp.replace(root / _ORIGINAL_CAPTURE_PAIR_REPORT)
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)
    return "retained"


def _repeat_capture_diagnostics(output, dimensions, descriptions, *, adapter, tick=148800):
    """Re-run the exact same standalone binaries. Always retain original failure."""
    import time
    (output / _ORIGINAL_CAPTURE_PAIR_REPORT).unlink(missing_ok=True)

    def retained_capture(directory, smoke):
        expected = f"tick-{tick:06d}.rgba32f"
        if smoke.get("capture") != expected:
            raise evidence.EvidenceError("missing or invalid diagnostic capture filename")
        return directory / expected

    original={arm:retained_capture(output/f"independent-{arm}",d["smoke"])
              for arm,d in zip(("a","b"),descriptions,strict=True)}
    difference=_capture_difference(original["a"],original["b"],dimensions)
    if (difference["first_sha256"]!=descriptions[0]["smoke"]["capture_sha256"]
            or difference["second_sha256"]!=descriptions[1]["smoke"]["capture_sha256"]):
        raise evidence.EvidenceError("retained diagnostic capture hash mismatch")
    report={"tick":tick,"dimensions":dimensions,"diagnostic_only":True,
            "original_difference":difference,"repeats":[]}
    try:
        pair_status = _retain_original_capture_pair(output, original, dimensions, tick, difference)
    except (OSError, evidence.EvidenceError):
        pair_status = "unavailable"
    report["original_capture_retention"] = pair_status
    root=output/"determinism-repro"
    root.mkdir(exist_ok=True)
    path=output/"determinism-repro.json"
    def save():
        path.write_text(json.dumps(report,indent=2,sort_keys=True,allow_nan=False)+"\n",
                        encoding="utf-8",newline="\n")
    save()
    # Bounded investigation only on a strict mismatch; a timeout or a later
    # matching capture can never convert the original failure into a pass.
    end=time.monotonic()+180
    for i in range(10):
        for arm in ("a","b"):
            remaining=end-time.monotonic()
            if remaining<=1:
                report["repeat_budget_exhausted"]=True
                save()
                return
            directory=root/f"{i:02d}-{arm}"
            obs=_capture(_standalone(output/f"independent-{arm}"),directory,dimensions,
                         tick=tick,adapter=adapter,timeout=min(30.,remaining))
            row={"arm":arm,"repeat":i,"status":obs["status"],
                 "capture_sha256":obs.get("capture_sha256"),"image_hash":obs.get("image_hash")}
            if obs["status"]=="pass":
                capture=retained_capture(directory,obs)
                row["against_a"]=_capture_difference(original["a"],capture,dimensions)
                row["against_b"]=_capture_difference(original["b"],capture,dimensions)
                if (row["against_a"]["first_sha256"]!=difference["first_sha256"]
                        or row["against_b"]["first_sha256"]!=difference["second_sha256"]
                        or any(row[key]["second_sha256"]!=obs.get("capture_sha256")
                               for key in ("against_a","against_b"))):
                    raise evidence.EvidenceError("diagnostic capture hash mismatch during repeat")
                capture.unlink()
            report["repeats"].append(row)
            save()


def _independent_observations(graph, output, build, template, dxc, audio_payload, dimensions, *,
                              selection=None, adapter=None, revision=None, build_workers=None):
    def export_arm(arm):
        return _export(graph, output / f"independent-{arm}", build / arm, template, dxc, audio_payload,
                       selection=selection, revision=revision)

    arms = ("a", "b")
    prepared = {}
    if build_workers is not None:
        with stage("film.prepare-independent-builds"):
            tasks = (partial(export_arm, arm) for arm in arms)
            prepared = dict(zip(arms, native_build.bounded_exports(tasks, workers=build_workers), strict=True))
    descriptions = []
    for arm in arms:
        directory = output / f"independent-{arm}"
        result = prepared[arm] if build_workers is not None else export_arm(arm)
        description = _description(result)
        description["smoke"] = _smoke(result, directory, dimensions, adapter=adapter)
        for metric in ("startup_ms", "committed_memory_bytes"):
            description[metric] = description["smoke"].get(metric)
        if description["audio_song_sha256"] != _sha256(audio_payload):
            raise evidence.EvidenceError("standalone package song differs from the compiled film song")
        descriptions.append(description)
    first, second = descriptions
    # Keep comparable, path-free proof even when a later invariant rejects a
    # rebuild. Exact readbacks are already retained under each separate arm.
    fields = ("status", "returncode", "stdout_sha256", "stderr_sha256", "capture_sha256",
              "image_hash", "acceleration_structure_bytes")
    (output / "independent-smoke-diagnostics.json").write_text(json.dumps({
        arm: {**{key: value.get(key) for key in ("executable_sha256", "package_sha256", "manifest_file_sha256")},
              "smoke": {key: value["smoke"].get(key) for key in fields}}
        for arm, value in zip(("a","b"), descriptions, strict=True)
    }, indent=2, sort_keys=True)+"\n", encoding="utf-8")
    identities = ("executable_sha256", "package_sha256", "manifest_file_sha256", "dependency_identities")
    different = [key for key in identities if first[key] != second[key]]
    if different:
        raise evidence.EvidenceError("independent clean builds differ in " + ", ".join(different))
    for item in descriptions:
        if item["smoke"]["status"] != "pass":
            raise evidence.EvidenceError(f"independently rebuilt standalone failed smoke: {item['smoke']}")
    if first["smoke"]["capture_sha256"] != second["smoke"]["capture_sha256"]:
        # Preserve the original mismatch even if the bounded investigation fails.
        try:
            _repeat_capture_diagnostics(output,dimensions,descriptions,adapter=adapter)
        except Exception as error:
            # This investigation is best-effort *only after* the strict
            # mismatch is established. Missing metadata, a malformed capture,
            # or even a diagnostic implementation error must not replace it.
            try:
                (output/"determinism-diagnostic-error.json").write_text(json.dumps({
                    "error_type":type(error).__name__})+"\n",encoding="utf-8",newline="\n")
            except OSError:
                # A failed report write cannot replace the original failure.
                pass
        raise evidence.EvidenceError("independently rebuilt standalones disagree at the same tick")
    return first, {"a": first, "b": second}


def _compare_pixels(first, second, tolerance):
    if not first or len(first) != len(second):
        raise evidence.EvidenceError("matched images must have identical nonzero dimensions")
    if any(not math.isfinite(channel) for image in (first, second) for channel in image):
        raise evidence.EvidenceError("matched images contain nonfinite channels")
    differences = [abs(a - b) for a, b in zip(first, second, strict=True)]
    maximum = max(differences)
    rmse = math.sqrt(sum(value * value for value in differences) / len(differences))
    return {
        "image_max_abs_error": maximum, "image_rmse": rmse,
        "image_within_tolerance": maximum <= tolerance["max_abs_channel_error"] and rmse <= tolerance["rmse"],
    }


def _summary(comparisons):
    if not comparisons:
        raise evidence.EvidenceError("film comparison needs at least one retained frame")
    return {
        "image_max_abs_error": max(row["image_max_abs_error"] for row in comparisons),
        "image_rmse": max(row["image_rmse"] for row in comparisons),
        "image_within_tolerance": all(row["image_within_tolerance"] for row in comparisons),
    }


def _standalone(directory):
    return directory / (nw05_export._profile_file_stem(nwp.COMMON_PROFILE_ID) + ".exe")


def _native_frame_set(document, parsed_graph, source, directory, adapter, *, common_frames=None, reference_cache=None):
    """Retain real readbacks of all declared key frames, including the exact cut."""
    root = next(node for node in nw03_compiler._reachable_shader_roots(parsed_graph)
                if node.operator_id == nw13_film.OPERATOR)
    _, _, _, scene, settings, _ = nw13_film.read_film(parsed_graph, root)
    width, height = dimensions = tuple(document["rendering"][axis] for axis in ("width", "height"))
    tolerance = document["rendering"]["tolerances"]
    timeline, onsets = nw13_film.film_timing(scene, settings)
    try:
        ticks=nw13_film.native_proof_ticks(document["fixed_ticks"],timeline,onsets)
    except ValueError as exc:
        raise evidence.EvidenceError(str(exc)) from exc
    rows, pixels = [], {}
    for tick in ticks:
        observation = _capture(_standalone(source), directory, dimensions, tick=tick, adapter=adapter)
        if observation["status"] != "pass":
            raise evidence.EvidenceError(f"native film capture failed at tick {tick}")
        capture = directory / observation["capture"]
        _, image = _read_capture(capture, dimensions)
        if common_frames is None:
            expected = _reference_pixels(parsed_graph, tick, dimensions, reference_cache)
            reference_kind = "graph_cpu_oracle"
        else:
            _, expected = _read_capture(common_frames / capture.name, dimensions)
            reference_kind = "matched_common_gpu"
        numbers = _compare_pixels(image, expected, tolerance)
        rows.append({"tick": tick, **timeline.at(tick), "reference": reference_kind,
                     "file": capture.name, "sha256": observation["capture_sha256"],
                     "shot": nw13_scene.camera_state(scene, tick).shot_id, **numbers})
        pixels[tick] = image
    nw13_render.contact_sheet(list(pixels.values()), width, height, columns=min(4, len(pixels)),
                             path=directory / "contact-sheet.ppm")
    result = {"status": "measured_native", "width": width, "height": height, "frames": rows,
              "contact_sheet": {"file": "contact-sheet.ppm", "sha256": _sha256((directory / "contact-sheet.ppm").read_bytes())},
              **_summary(rows)}
    (directory / "native-frames.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    if not result["image_within_tolerance"]:
        divergent = [row["tick"] for row in rows if not row["image_within_tolerance"]]
        raise evidence.EvidenceError(f"{reference_kind} tolerance failed for native film ticks {divergent}")
    return result


def _unreachable_observations(repo_root, film_graph, output, build, template, dxc):
    unrelated = repo_root / "fixtures" / "nw05" / "procedural_image.nwgraph"
    original = nw03_compiler.load_graph(unrelated)
    film = nw03_compiler.load_graph(film_graph)
    for identifier, node in film.nodes.items():
        if node.operator_id in {"nw.render.present", "nw.render.film"}:
            continue
        node.node_id = "dead_film_" + identifier
        node.inputs = {port: ("dead_film_" + source, output) for port, (source, output) in node.inputs.items()}
        original.nodes[node.node_id] = node
    edited = build / "source" / unrelated.name
    edited.parent.mkdir(parents=True)
    edited.write_text(nw08_editor.emit_graph_text(original), encoding="utf-8")
    first = _description(_export(unrelated, output / "unrelated-a", build / "a", template, dxc))
    second = _description(_export(edited, output / "unrelated-b", build / "b", template, dxc))
    compared = ("release_code_bytes", "shader_bytes", "imports", "sections", "dependency_identities")
    different = [key for key in compared if first[key] != second[key]]
    if different:
        raise evidence.EvidenceError("unreachable film adds release weight in " + ", ".join(different))
    return {
        **evidence.unreachable_incremental(False, observations={
            "additional_release_code_bytes": second["release_code_bytes"] - first["release_code_bytes"],
            "additional_shader_bytes": second["shader_bytes"] - first["shader_bytes"],
            "additional_imports": sorted(set(second["imports"]) - set(first["imports"])),
            "additional_package_sections": sorted(second["sections"].keys() - first["sections"].keys()),
            "additional_dependencies": sorted(set(second["dependency_identities"]) - set(first["dependency_identities"])),
        }),
        "arms": {"baseline": first, "with_unreachable_film": second},
    }


def _native_edit_proof(document, graph, output, build, template, dxc, audio, adapter):
    """Exercise the same inspector edit against the shared reference preview and two standalones."""
    import nw08_preview

    source = nw03_compiler.load_graph(graph)
    author = nw08_editor.GraphEditorSession(source)
    change = author.set_parameter("mirror_panel", "half_extents", [0.15, 0.15, 0.04])
    if not change.valid:
        raise evidence.EvidenceError("film edit validation failed", change.diagnostics)
    authored = build / "source" / graph.name
    authored.parent.mkdir(parents=True)
    authored.write_text(nw08_editor.emit_graph_text(author.document), encoding="utf-8")

    width, height = document["rendering"]["width"], document["rendering"]["height"]
    preview = nw08_preview.ReferencePreviewBackend()
    reference = [preview.render(doc, 0, width=width, height=height) for doc in (source, author.document)]
    if reference[0].image_sha256 == reference[1].image_sha256:
        raise evidence.EvidenceError("the production geometry edit had no visible effect in Studio preview")

    before_dir = output / "independent-a"
    before_pixels = before_dir / "tick-000000.rgba32f"
    baseline = _capture(_standalone(before_dir), before_dir, (width, height), tick=0, adapter=adapter)
    after_dir = output / "edited"
    result = _export(authored, after_dir, build / "edited", template, dxc, audio)
    after = _smoke(result, after_dir, (width, height), tick=0, adapter=adapter)
    if baseline["status"] != "pass" or not before_pixels.is_file() or after["status"] != "pass":
        raise evidence.EvidenceError("geometry edit standalone smoke failed")
    before = before_pixels.read_bytes()
    edited = (after_dir / after["capture"]).read_bytes()
    if len(before) != width * height * 16 or len(edited) != len(before) or before == edited:
        raise evidence.EvidenceError("standalone capture does not show the geometry edit")
    before_values, edited_values = (struct.unpack(f"<{width*height*4}f", value) for value in (before, edited))
    regions = [nw13_render.luma(image, width, height, width//3, height//3, width, height)
               for image in (before_values, edited_values)]
    return {
        "tick": 0,
        "node": "mirror_panel",
        "preview_images": [frame.image_sha256 for frame in reference],
        "standalone_images": [_sha256(before), _sha256(edited)],
        "reflection_region_luma": regions,
        "standalone_difference": nw13_render.image_difference(before_values, edited_values),
        "invalidated_nodes": list(change.recomputed_nodes),
    }


def _edit_scene_node(graph, operation):
    editor = nw08_editor.GraphEditorSession(deepcopy(graph))
    source = json.loads(editor.document.nodes["film"].params["scene"][0])
    operation(source)
    change = editor.set_parameter("film", "scene", [evidence.canonical_bytes(source).decode("ascii")])
    if not change.valid:
        raise evidence.EvidenceError("film scene Inspector edit failed", change.diagnostics)
    return editor.document


def _move_occluder(scene):
    obj = next(item for item in scene["objects"] if item["id"] == "occluder")
    obj["transform"]["position"][0] -= 1.0
    for track in obj["tracks"]:
        if track["channel"] == "transform.position":
            for key in track["keys"]:
                key["value"][0] -= 1.0


def _recolor_reflected_object(scene):
    material = next(item for item in scene["materials"] if item["id"] == "reflected")
    material["base_color"], material["emission"] = [0.03, 1.0, 0.1, 1.0], [0.01, 0.2, 0.03]


def _unshadowed(graph):
    graph = deepcopy(graph)
    root = graph.nodes["film"]
    settings = json.loads(root.params["production"][0])
    settings["rendering"]["shadows"] = False
    root.params["production"] = [evidence.canonical_bytes(settings).decode("ascii")]
    return graph


_STEADY_PROBE_RASTER = (48, 27)
_STEADY_RECEIVER = (19, 18, 25, 21)
_STEADY_CONTROLS = ("steady_lamp_off", "steady_lamp_blocked")


def _probe_specs(graph, dimensions):
    probes = (
        # The doorway practical and initial camera expose a nonflash receiver
        # whose response to the move disappears with shadow queries disabled.
        ("moving_occluder_shadow", 0, _edit_scene_node(graph, _move_occluder)),
        ("off_camera_material_reflection", 148800, _edit_scene_node(graph, _recolor_reflected_object)),
    )
    if dimensions != _STEADY_PROBE_RASTER:
        return probes

    def adjust_lamp(scene, **change):
        next(light for light in scene["lights"] if light["id"] == "lamp_light").update(change)

    # Use the same authored globe from the graph rather than a baked alternate
    # fixture. Both variants keep geometry, flash, materials and camera fixed.
    _, recipes, _, scene, _, _ = nw13_film.read_film(graph, graph.nodes["film"])
    globe = recipes[scene.objects["lamp"].geometry]
    center = list(nw13_scene.transform_point(nw13_scene.world_matrix(scene, "lamp", 0),
                                             tuple(globe["parameters"]["offset"])))
    return (
        *probes,
        (_STEADY_CONTROLS[0], 0, _edit_scene_node(graph, lambda scene: adjust_lamp(scene, intensity=0.0))),
        (_STEADY_CONTROLS[1], 0, _edit_scene_node(graph, lambda scene: adjust_lamp(scene, position=center))),
    )


def _steady_receiver(image, width):
    x0, y0, x1, y1 = _STEADY_RECEIVER
    return [channel for y in range(y0, y1) for channel in image[(y * width + x0) * 4:(y * width + x1) * 4]]


def _steady_receiver_gain(lit, dark, dimensions):
    return (nw13_render.luma(lit, *dimensions, *_STEADY_RECEIVER)
            - nw13_render.luma(dark, *dimensions, *_STEADY_RECEIVER))


def _reference_pixels(graph, tick, dimensions, cache=None):
    # The cache lives for one invocation, hence one implementation/source revision.
    # Full authoring bytes include explicit temporal/history/scene/lamp controls.
    from ci.cpu_reference import key as semantic_key
    key = semantic_key(graph,tick,dimensions)
    if cache is None or key not in cache:
        image = nw13_film.reference_image(graph, graph.nodes["film"], tick, width=dimensions[0], height=dimensions[1])
        if cache is None:
            return image
        cache[key] = image
    return cache[key]


def _response_channels(name, graph, variant, tick, dimensions, cache=None):
    original = _reference_pixels(graph, tick, dimensions, cache)
    altered = _reference_pixels(variant, tick, dimensions, cache)
    expected = [b-a for a, b in zip(original, altered, strict=True)]
    # Isolate shadow-only pixels: the authored edit leaves these channels
    # invariant with shadow queries disabled. Material edits cannot change
    # occlusion and this object is behind the camera at the selected tick.
    control = None
    if name == "moving_occluder_shadow":
        control = [b-a for a, b in zip(_reference_pixels(_unshadowed(graph), tick, dimensions, cache),
                                      _reference_pixels(_unshadowed(variant), tick, dimensions, cache), strict=True)]
    if name in _STEADY_CONTROLS:
        x0, y0, x1, y1 = _STEADY_RECEIVER
        width, _ = dimensions
        indices = ((y * width + x) * 4 + i for y in range(y0, y1) for x in range(x0, x1) for i in range(3))
        channels = [i for i in indices if expected[i] < -0.025]
        if _steady_receiver_gain(original, altered, dimensions) < 0.1:
            raise evidence.EvidenceError(f"CPU oracle shows no steady lamp response on the receiver for {name}")
    else:
        channels = [i for i, difference in enumerate(expected)
                    if i % 4 != 3 and abs(difference) > 0.025 and (control is None or abs(control[i]) < 0.001)]
    if len(channels) < 3:
        raise evidence.EvidenceError(f"CPU oracle does not show enough of the isolated {name} effect")
    return altered, expected, channels


def _native_controlled_proofs(document, graph, source, output, build, template, dxc, audio, adapter,
                              *, selection=None, revision=None, reference_cache=None, common_proofs=None,
                              build_workers=None):
    dimensions = tuple(document["rendering"][axis] for axis in ("width", "height"))
    tolerance = document["rendering"]["tolerances"]
    old_frames = [
        (row["tick"], row["action_tick"], row["frozen"])
        for row in json.loads((source / "native-frames.json").read_text(encoding="utf-8"))["frames"]
    ]
    frozen_frames = [row for row in old_frames if row[2]]
    if len(frozen_frames) < 2 or frozen_frames[0][1] != frozen_frames[1][1]:
        raise evidence.EvidenceError("native sequence did not cover two frames with the same frozen action")
    first, second = (row[0] for row in frozen_frames[:2])
    _, old_camera = _read_capture(source / f"tick-{first:06d}.rgba32f", dimensions)
    _, moved_camera = _read_capture(source / f"tick-{second:06d}.rgba32f", dimensions)
    camera_response = nw13_render.image_difference(old_camera, moved_camera)
    if camera_response["max_abs_channel_error"] < 0.025:
        raise evidence.EvidenceError("native camera move was not visible while action was frozen")

    results = {"moving_camera_frozen_action": {"ticks": [first, second], "action_tick": frozen_frames[0][1],
                                               "image_delta": camera_response}}
    steady_receivers = {}

    def export_probe(name, variant):
        authored = build / name / "source" / "probe.nwgraph"
        authored.parent.mkdir(parents=True, exist_ok=True)
        authored.write_text(nw08_editor.emit_graph_text(variant), encoding="utf-8")
        return _export(authored, output / name, build / name, template, dxc, audio,
                       selection=selection, revision=revision)

    probes = _probe_specs(graph, dimensions)
    prepared = {}
    if build_workers is not None:
        with stage("film.prepare-scene-control-builds"):
            tasks = (partial(export_probe, name, variant) for name, _, variant in probes)
            build_outputs = native_build.bounded_exports(tasks, workers=build_workers)
            prepared = dict(zip((name for name, _, _ in probes), build_outputs, strict=True))
    for name, tick, variant in probes:
        reference, expected, channels = _response_channels(name, graph, variant, tick, dimensions, reference_cache)
        artifact_dir = output / name
        result = prepared[name] if build_workers is not None else export_probe(name, variant)
        sm = _smoke(result, artifact_dir, dimensions, tick=tick, adapter=adapter)
        if sm["status"] != "pass":
            raise evidence.EvidenceError(f"native {name} scene-response probe failed execution")
        _, before = _read_capture(source / f"tick-{tick:06d}.rgba32f", dimensions)
        _, after = _read_capture(artifact_dir / sm["capture"], dimensions)
        oracle = _compare_pixels(reference, after, tolerance)
        if not oracle["image_within_tolerance"]:
            raise evidence.EvidenceError(f"native {name} probe differs from its CPU oracle")
        observed = [after[i] - before[i] for i in channels]
        same_sign = sum(d * expected[i] > 0 for i, d in zip(channels, observed, strict=True))
        if same_sign < math.ceil(0.8 * len(channels)) or max(map(abs, observed)) < 0.02:
            raise evidence.EvidenceError(f"native {name} did not reproduce the analytic region response")
        matched = None
        if common_proofs is not None:
            _, common = _read_capture(common_proofs / name / sm["capture"], dimensions)
            matched = _compare_pixels(common, after, tolerance)
            if not matched["image_within_tolerance"]:
                raise evidence.EvidenceError(f"optional {name} probe differs from its matched common output")
        results[name] = {
            "tick": tick, "capture": f"{name}/{sm['capture']}", "capture_sha256": sm["capture_sha256"],
            "oracle": oracle, "matched_common": matched, "isolated_channels": len(channels),
            "matching_response_channels": same_sign, "observed_max_delta": max(map(abs, observed)),
        }
        if name in _STEADY_CONTROLS:
            gain = _steady_receiver_gain(before, after, dimensions)
            if gain < 0.1:
                raise evidence.EvidenceError(f"native {name} did not darken the nonflash receiver")
            results[name]["receiver_luma_gain"] = gain
            steady_receivers[name] = _steady_receiver(after, dimensions[0])
    if steady_receivers:
        off, blocked = (steady_receivers[name] for name in _STEADY_CONTROLS)
        agreement = _compare_pixels(off, blocked, tolerance)
        if not agreement["image_within_tolerance"]:
            raise evidence.EvidenceError("blocked and disabled native steady lamps differ on the receiver")
        results["steady_lamp_controls"] = {"tick": 0, "receiver": list(_STEADY_RECEIVER), "off_vs_blocked": agreement}
    return results


def _native_history_proof(document, graph, frames, output, build, template, dxc, audio, adapter,
                          *, selection=None, revision=None):
    spec = nw13_history.read_feedback(graph)
    if spec is None:
        return None
    width, height = dimensions = tuple(document["rendering"][axis] for axis in ("width", "height"))
    editor = nw08_editor.GraphEditorSession(deepcopy(graph))
    result = editor.set_parameter(spec.node_id, "weight", [0])
    if not result.valid:
        raise evidence.EvidenceError("selecting zero feedback weight failed", result.diagnostics)
    modified = build / "source" / "no-feedback.nwgraph"
    modified.parent.mkdir(parents=True, exist_ok=True)
    modified.write_text(nw08_editor.emit_graph_text(editor.document), encoding="utf-8")
    artifact = _export(modified, output, build, template, dxc, audio,
                       selection=selection, revision=revision)
    oracle = nw13_film.FrameOracle(graph, graph.nodes[spec.film_id], width=width, height=height)
    if not oracle.onsets or not oracle.scene.cuts:
        raise evidence.EvidenceError("the History validation fixture must contain a flash and a shot cut")
    flash_end = oracle.onsets[0] + oracle.settings["flash"]["duration_ticks"]
    cut = oracle.scene.cuts[0]
    verdicts = {}
    for role, tick in (("visible_previous_flash", flash_end), ("clean_shot_cut", cut)):
        observation = _smoke(artifact, output, dimensions, tick=tick, adapter=adapter)
        if observation["status"] != "pass":
            raise evidence.EvidenceError(f"zero-weight History control failed at tick {tick}")
        enabled_path = frames / f"tick-{tick:06d}.rgba32f"
        enabled_raw, enabled = _read_capture(enabled_path, dimensions)
        disabled_raw, disabled = _read_capture(output / observation["capture"], dimensions)
        delta = nw13_render.image_difference(enabled, disabled)
        if ((role == "visible_previous_flash" and delta["max_abs_channel_error"] <= 0.02)
                or (role == "clean_shot_cut" and enabled_raw != disabled_raw)):
            raise evidence.EvidenceError(f"native scene History did not satisfy {role} at tick {tick}")
        verdicts[role] = {"tick": tick, "with_feedback_sha256": _sha256(enabled_raw),
                          "zero_weight_sha256": _sha256(disabled_raw), **delta}
    return verdicts


def _query_capabilities(probe, output) -> dict:
    if probe is None:
        return {"query_status": "unavailable"}, None
    record = output / "device-query.json"
    try:
        completed = subprocess.run([str(probe), "--json", str(record)], capture_output=True, check=False, timeout=45)
    except (OSError, subprocess.TimeoutExpired):
        record.unlink(missing_ok=True)
        return {"query_status": "unavailable"}, None
    if completed.returncode:
        record.unlink(missing_ok=True)
        return {"query_status": "unavailable", "query_returncode": completed.returncode}, None
    # Keep adapter identifiers and host-specific display data out of the evidence.
    raw = json.loads(record.read_text(encoding="utf-8"))
    record.unlink()
    return {"query_status": "queried", **evidence.normalize_probe_features(raw["features"])}, raw["adapter"]["adapter_luid"]


def _tracked_source(repo_root, selected, revision):
    root = repo_root.resolve()
    path = (root / selected).resolve()
    try:
        relative = path.relative_to(root).as_posix()
        committed = subprocess.run(["git", "show", f"{revision}:{relative}"], cwd=root,
                                   check=True, capture_output=True).stdout
        if path.read_bytes() != committed:
            raise evidence.EvidenceError(f"native source differs from the measured revision: {relative}")
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        if isinstance(exc, evidence.EvidenceError):
            raise
        raise evidence.EvidenceError("native evidence inputs must be tracked files in the measured repository") from exc
    return relative, committed


def _derived_graph_source(repo_root, document, revision):
    """Generate an ordinary editable graph from exact tracked JSON inputs.

    The logical graph path belongs to the delivered bundle, not the checkout.
    No generated worktree file can override the pinned source.
    """
    repo_root = repo_root.resolve()
    name = document["graph"]
    lexical = repo_root / name
    path = lexical.resolve()
    if (not path.is_relative_to(repo_root)
            or path.relative_to(repo_root).as_posix() != name
            or lexical.is_symlink() or path.exists()
            or not name.endswith(".nwgraph")):
        raise evidence.EvidenceError("invalid or shadowed derived graph path")
    sources = {}
    decoded = {}
    for kind in ("geometry", "scene"):
        relative, raw = _tracked_source(repo_root, document[kind], revision)
        sources[kind] = {"path": relative, "sha256": _sha256(raw)}
        decoded[kind] = json.loads(raw)
    if len({name, document["geometry"], document["scene"], document["song"]}) != 4:
        raise evidence.EvidenceError("derived graph source identities collide")
    graph = nw13_film.import_graph(decoded["geometry"], decoded["scene"], document,
                                   source_name=name).encode("utf-8")
    return name, graph, sources


def write_evidence(
    *, repo_root: Path, production_path: Path, output_dir: Path,
    template: Path | None = None, dxc: Path | None = None,
    probe: Path | None = None, expected_revision: str | None = None,
    build_workers: int | None = None, build_jobs: int | None = None,
) -> dict[str, Any]:
    document = production.load_production(repo_root, production_path)
    native = template is not None or dxc is not None
    if native and (os.name != "nt" or template is None or dxc is None):
        raise evidence.EvidenceError("native artifact measurement requires Windows, a player template and offline DXC")
    if (build_workers is None and build_jobs is not None) or (build_workers is not None and not native):
        raise evidence.EvidenceError("hosted film build policy requires a controlled native run")
    try:
        policy = (native_budget.select(build_workers, build_jobs, independent_tasks=2)
                  if build_workers is not None else None)
    except ValueError as exc:
        raise evidence.EvidenceError(str(exc)) from exc
    revision = production.measured_revision(repo_root, expected_revision, require_clean=native)
    document["revision"] = revision
    reference_cache = {}
    output_dir.mkdir(parents=True, exist_ok=True)
    common = fallback = rebuilds = edit_proof = common_frames = common_proofs = source_identity = None
    common_history = None
    optional_frames, optional_proofs, optional_history = {}, {}, {}
    unreachable = evidence.unreachable_incremental(False)
    capabilities, adapter = _query_capabilities(probe, output_dir) if native else ({}, None)
    requests = document.get("optional_requests", [])
    optional_failures = []
    optional_observations = {}
    optional_rebuilds = {}
    if native:
        with ExitStack() as stack:
            build = Path(stack.enter_context(tempfile.TemporaryDirectory(prefix="nw13-clean-build-")))
            production_name, production_bytes = _tracked_source(repo_root, production_path, revision)
            pinned = json.loads(production_bytes)
            for key in ("graph", "song"):
                if pinned[key] != document[key]:
                    raise evidence.EvidenceError("production source changed during measurement preparation")
            graph_name, graph_bytes = _tracked_source(repo_root, pinned["graph"], revision)
            song_name, song_bytes = _tracked_source(repo_root, pinned["song"], revision)
            # Later compilation and verification read these exact immutable
            # inputs even if a working file is edited while a native run lives.
            graph, song = build / Path(graph_name).name, build / Path(song_name).name
            graph.write_bytes(graph_bytes)
            song.write_bytes(song_bytes)
            document = {**pinned, "revision": revision}
            parsed_graph, _ = production.film_graph(build, {**document, "graph": graph.name})
            audio = production.playback_song(build, {**document, "song": song.name}, graph=parsed_graph)
            source_identity = {
                "production": {"path": production_name, "sha256": _sha256(production_bytes)},
                "graph": {"path": graph_name, "sha256": _sha256(graph_bytes)},
                "song": {"path": song_name, "sha256": _sha256(song_bytes), "nwas_sha256": _sha256(audio)},
            }
            dimensions = tuple(document["rendering"][axis] for axis in ("width", "height"))
            if policy:
                build_workers = policy.workers
                print(f"[NW18] hosted film: {build_workers} build worker(s), CMake --parallel {policy.jobs}, "
                      f"serial WARP; {policy.summary()}", flush=True, file=sys.stderr)
                stack.enter_context(native_budget.observe(policy, name="film.build-policy"))
                stack.enter_context(native_build.controlled_exports(
                    repo_root, template, dxc, "film.verify-shared-digest-helper", build_jobs=policy.jobs,
                ))
            common, rebuilds = profile_call(
                "film.common.independent-observations", _independent_observations,
                graph, output_dir, build / "independent", template, dxc, audio, dimensions,
                adapter=adapter, build_workers=build_workers,
            )
            if os.environ.get("NW_CI_CPU_REFERENCE"):
                from ci.cpu_reference import load
                reference_cache.update(load(Path(os.environ["NW_CI_CPU_REFERENCE"]), parsed_graph,
                                            document["fixed_ticks"], dimensions, revision))
            common_dir = output_dir / "common-fixed-ticks"
            common_frames = profile_call(
                "film.common.fixed-ticks", _native_frame_set, document, parsed_graph,
                output_dir / "independent-a", common_dir, adapter, reference_cache=reference_cache,
            )
            proof_dir = output_dir / "common-scene-probes"
            common_proofs = profile_call(
                "film.common.scene-controls", _native_controlled_proofs,
                document, parsed_graph, common_dir, proof_dir, build / "common-scene-probes",
                template, dxc, audio, adapter, reference_cache=reference_cache,
                build_workers=build_workers,
            )
            common_history = profile_call(
                "film.common.history", _native_history_proof,
                document, parsed_graph, common_dir, output_dir / "common-history-control",
                build / "common-history-control", template, dxc, audio, adapter,
            )
            unreachable = profile_call(
                "film.unreachable", _unreachable_observations, repo_root, graph, output_dir, build / "unreachable", template, dxc,
            )
            edit_proof = profile_call(
                "film.studio-edit", _native_edit_proof, document, graph, output_dir, build / "edit-proof",
                template, dxc, audio, adapter,
            )

            for feature in requests:
                try:
                    selection = evidence.select_lowering(feature, capabilities)
                    if selection["profile_id"] == nwp.COMMON_PROFILE_ID:
                        continue
                    if feature != "dxr_inline_ray_query":
                        raise evidence.EvidenceError(f"no admitted film executable for {feature}")
                    optional_dir = output_dir / "inline-ray"
                    observation, builds = profile_call(
                        "film.dxr.independent-observations", _independent_observations,
                        graph, optional_dir, build / "inline-ray", template, dxc, audio, dimensions,
                        selection=selection, adapter=adapter, revision=revision, build_workers=build_workers,
                    )
                    optional_frames[feature] = profile_call(
                        "film.dxr.fixed-ticks", _native_frame_set, document, parsed_graph, optional_dir / "independent-a",
                        optional_dir / "fixed-ticks", adapter, common_frames=common_dir,
                    )
                    observation.update(_summary(optional_frames[feature]["frames"]))
                    optional_proofs[feature] = profile_call(
                        "film.dxr.scene-controls", _native_controlled_proofs, document, parsed_graph,
                        optional_dir / "fixed-ticks", optional_dir / "scene-probes",
                        build / "optional-scene-probes", template, dxc, audio, adapter,
                        selection=selection, revision=revision, common_proofs=proof_dir, reference_cache=reference_cache,
                        build_workers=build_workers,
                    )
                    optional_history[feature] = profile_call(
                        "film.dxr.history", _native_history_proof, document, parsed_graph, optional_dir / "fixed-ticks",
                        optional_dir / "history-control", build / "optional-history-control",
                        template, dxc, audio, adapter, selection=selection, revision=revision,
                    )
                    optional_observations[feature] = observation
                    optional_rebuilds[feature] = builds
                except (evidence.EvidenceError, nw05_export.ExportError, nw03_compiler.CompilerError) as error:
                    if getattr(error, "diagnostics", None):
                        optional_failures.extend(error.diagnostics)
                    else:
                        optional_failures.append({
                            "code": "nw13_optional_build_or_execution_failed", "feature": feature,
                            "severity": "error", "message": str(error),
                        })
            # The fallback is its own clean build and command execution.
            fallback_dir = output_dir / "fallback"
            fallback_result = profile_call(
                "film.fallback.export", _export, graph, fallback_dir, build / "fallback", template, dxc, audio,
            )
            fallback = _description(fallback_result)
            fallback["smoke"] = profile_call(
                "film.fallback.smoke", _smoke, fallback_result, fallback_dir, dimensions, adapter=adapter,
            )
            for metric in ("startup_ms", "committed_memory_bytes"):
                fallback[metric] = fallback["smoke"].get(metric)
    bundle = evidence.export_artifacts(
        document, capabilities=capabilities,
        common_observation=common, fallback_observation=fallback, independent_builds=rebuilds is not None,
        requested_features=list(optional_observations), optional_observations=optional_observations,
    )
    bundle = evidence.seal_bundle({
        **bundle, "independent_observations": rebuilds, "unreachable_weight": unreachable, "native_edit_proof": edit_proof,
        "diagnostics": optional_failures, "optional_requests": requests, "optional_rebuilds": optional_rebuilds,
        "measured_sources": source_identity,
        "native_fixed_ticks": {"common": common_frames, "optional": optional_frames},
        "native_scene_probes": {"common": common_proofs, "optional": optional_proofs},
        "native_history": {"common": common_history, "optional": optional_history},
    })
    diagnostics = evidence.validate_bundle(bundle)
    errors = [item for item in optional_failures
              if item.get("severity") == "error" and item.get("code") != "nw13_optional_unsupported"]
    ledger = evidence.matched_arms(
        revision=revision, common=bundle["common"], optional=bundle["optional"][0] if bundle["optional"] else None,
    )
    for name, data in (("artifact-bundle.v1.json", bundle), ("matched-arms.v1.json", ledger)):
        (output_dir / name).write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    if diagnostics or errors:
        raise evidence.EvidenceError("artifact evidence validation failed", diagnostics + errors)
    return {"bundle": bundle, "ledger": ledger}


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo-root", type=Path, default=Path("."))
    parser.add_argument("--production", type=Path, default=Path("fixtures/nw13/hotel_corridor.production.json"))
    parser.add_argument("--output-dir", type=Path, default=Path("build/nw13-evidence"))
    parser.add_argument("--template", type=Path)
    parser.add_argument("--dxc", type=Path)
    parser.add_argument("--probe", type=Path)
    parser.add_argument("--revision", default=os.environ.get("GITHUB_SHA"))
    args = parser.parse_args(argv)
    root = args.repo_root.resolve()
    policy = os.environ.get("NW18_FILM_BUILD_WORKERS", "legacy")
    if policy not in ("legacy", "1", "2"):
        parser.error("NW18_FILM_BUILD_WORKERS must be legacy, 1, or 2")
    jobs = os.environ.get("NW18_FILM_BUILD_JOBS")
    if jobs not in (None, "legacy", "1", "2", "4"):
        parser.error("NW18_FILM_BUILD_JOBS must be legacy, 1, 2, or 4")
    if ((policy == "legacy" and jobs not in (None, "legacy"))
            or (policy != "legacy" and jobs == "legacy")):
        parser.error("ambiguous hosted film build policy")
    try:
        result = write_evidence(
            repo_root=root, production_path=root / args.production, output_dir=root / args.output_dir,
            template=root / args.template if args.template else None,
            dxc=root / args.dxc if args.dxc else None, probe=root / args.probe if args.probe else None,
            expected_revision=args.revision, build_workers=None if policy == "legacy" else int(policy),
            build_jobs=None if jobs in (None, "legacy") else int(jobs),
        )
    except (evidence.EvidenceError, nw05_export.ExportError) as error:
        parser.exit(1, f"{error}: {error.diagnostics}\n")
    print(json.dumps({key: result["bundle"][key] for key in ("revision", "independent_builds", "diagnostics")}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
