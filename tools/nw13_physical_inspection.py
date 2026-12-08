"""Build the native NW-13 inspection profile without hosted render or oracle claims."""
from __future__ import annotations

import os
from pathlib import Path
import subprocess
import struct
import tempfile
import time

import nw03_compiler
from ci.profiling import stage
import nw13_artifact_measure as measurement
import nw13_evidence as film
import nw13_film
import nw13_physical_film as handoff
import nw13_production as production
from nw11_production_binding import embedded_payloads


def retain_arm_members(directory: Path, measured: dict) -> None:
    """Retain one verified delivery layout for both documented export layouts."""
    executable = handoff.member(directory, handoff.PLAYER).read_bytes()
    if handoff.digest(executable) != handoff.hash_value(measured["executable_sha256"]):
        raise handoff.HandoffError("inspection arm executable differs from measured bytes")
    _, package, manifest = embedded_payloads(executable)
    stem = Path(handoff.PLAYER).stem
    for stable, alternate, embedded, measurement in (
        ("common.nwp", f"{stem}.nwp", package, "package_sha256"),
        ("link-manifest.json", f"{stem}.manifest.json", manifest, "manifest_file_sha256"),
    ):
        if handoff.digest(embedded) != handoff.hash_value(measured[measurement]):
            raise handoff.HandoffError(f"inspection arm embedded {stable} differs from measured bytes")
        exported = [name for name in (stable, alternate)
                    if (directory / name).exists() or (directory / name).is_symlink()]
        if not exported:
            raise handoff.HandoffError(f"inspection export omitted measured {stable}")
        for name in exported:
            if handoff.member(directory, name).read_bytes() != embedded:
                raise handoff.HandoffError(f"inspection arm {name} differs from its embedded {stable}")
        if stable not in exported:
            # Copy only bytes verified in both the original export and its PE.
            # The measured export's informational accounting is unchanged.
            handoff.copy_member(directory, stable, embedded)


def build(repo: Path, production_path: Path, output: Path, template: Path, dxc: Path, revision: str, *,
          windows: bool = os.name == "nt", export=measurement._export, describe=measurement._description,
          derived_graph: bool = False, build_only: bool = False) -> None:
    if not windows:
        raise handoff.HandoffError("the inspection build requires the exact native Windows toolchain")
    repo, output, template, dxc = (path.resolve() for path in (repo, output, template, dxc))
    if not template.is_file() or not dxc.is_file():
        raise handoff.HandoffError("the inspection build lacks its configured Windows template or DXC")
    production.measured_revision(repo, revision, require_clean=True)
    tree = subprocess.run(["git", "rev-parse", "HEAD^{tree}"], cwd=repo, check=True,
                          capture_output=True, text=True).stdout.strip()
    source_name, source_bytes = measurement._tracked_source(repo, production_path, revision)
    document = handoff.json_object(source_bytes)
    rendering = document["rendering"]
    native = rendering.get("work_profile") == handoff.NATIVE_PROFILE
    if not native and rendering.get("work_profile") != handoff.INSPECTION_PROFILE:
        raise handoff.HandoffError("inspection must name the distinct admitted graph profile")
    derivation = None
    if derived_graph:
        if not native:
            raise handoff.HandoffError("derived graph delivery requires the ordinary native production profile")
        graph_name, graph_bytes, derivation = measurement._derived_graph_source(repo, document, revision)
    else:
        graph_name, graph_bytes = measurement._tracked_source(repo, document["graph"], revision)
    song_name, song_bytes = measurement._tracked_source(repo, document["song"], revision)
    output.mkdir(parents=True)
    with tempfile.TemporaryDirectory(prefix="nw13-inspect-build-") as directory:
        root = Path(directory)
        graph, song = root / "inspection.nwgraph", root / "song.json"
        graph.write_bytes(graph_bytes)
        song.write_bytes(song_bytes)
        graph_document, _ = production.film_graph(root, {**document, "graph": graph.name})
        audio = production.playback_song(root, {**document, "song": song.name}, graph=graph_document)
        shader = next(node for node in nw03_compiler._reachable_shader_roots(graph_document)
                      if node.operator_id == nw13_film.OPERATOR)
        _, _, _, scene, settings, _ = nw13_film.read_film(graph_document, shader)
        timeline, onsets = nw13_film.film_timing(scene, settings)
        ticks = sorted({*document["fixed_ticks"], *(event["presentation_tick"] for event in timeline.events
                       if event["kind"] in {"cut", "freeze", "reverse", "resume"}), *onsets})
        # These are compiler/runtime target requirements, not a hosted adapter
        # observation. The offline build does not open D3D12. The physical
        # launcher independently probes the selected device before dispatch.
        required_dxr = film.select_lowering("dxr_inline_ray_query",
                    {"d3d_feature_level": "12_0", "highest_shader_model": "6_5", "raytracing_tier": 1.1})
        dxr = {**required_dxr, "capability_provenance": "compile_target_only_not_observed"}
        reference = (handoff.BUILD_ONLY if build_only else handoff.CROPS) if native else handoff.PEER
        if native and not build_only:
            oracle = nw13_film.FrameOracle(graph_document, shader)
            # Never render a tiny frame and call it a native reference. Each
            # crop uses the original full raster, bloom halo, and History.
            with stage("inspection.native-cpu-crops"):
                for tick in ticks:
                    for i, rect in enumerate(handoff.crop_layout((oracle.width, oracle.height))):
                        pixels = oracle.render_crop(tick, rect)
                        handoff.copy_member(output, handoff.crop_name(tick, i), struct.pack(f"<{len(pixels)}f", *pixels))
                    print(f"[native-reference] {document['id']}: finished tick {tick}", flush=True)
        arms = {}
        export_seconds = {}
        for name, path in handoff.ARMS.items():
            selection = dxr if name == "dxr" else None
            if native and selection:
                import film_resources
                r=settings["rendering"]
                selection = {**selection, "budgets": {**selection["budgets"],"max_ray_length":r["max_distance"],
                             "max_samples":r["samples"],"max_bounces":r["reflection_bounces"],"max_as_boxes":len(scene.objects),
                             "max_as_bytes":film_resources.policy(r)["max_acceleration_bytes"],
                             "max_memory_bytes":measurement.film_memory_budget(graph)}}
            started = time.perf_counter()
            with stage(f"inspection.export.{name}"):
                result = export(graph, output / path, root / name, template, dxc, audio, selection=selection, revision=revision)
            export_seconds[name] = time.perf_counter() - started
            observed = describe(result)
            retain_arm_members(output / path, observed)
            if native:
                # Common and fallback use separate build roots and must be
                # byte-identical, while optional DXR gets its own duplicate.
                keys = ("executable_sha256", "package_sha256", "manifest_file_sha256", "dependency_identities")
                if name == "fallback":
                    other = arms["common"]
                elif name == "dxr":
                    started = time.perf_counter()
                    with stage("inspection.export.dxr-copy"):
                        other = describe(export(graph, root / "dxr-copy", root / "dxr-copy-build", template, dxc, audio,
                                                selection=selection, revision=revision))
                    export_seconds["dxr-copy"] = time.perf_counter() - started
                else:
                    other = None
                if other is not None and any(other[k] != observed[k] for k in keys):
                    raise handoff.HandoffError(f"independent {name} rebuild differs")
            arms[name] = {**observed, "measurement_status": "built_only", "revision": revision,
                          "budgets": {"max_memory_bytes": measurement.film_memory_budget(graph), **(selection or {}).get("budgets", {})}}
    sources = {name: {"path": path, "sha256": handoff.digest(data)}
               for name, path, data in (("production", source_name, source_bytes),
                        ("graph", graph_name, graph_bytes), ("song", song_name, song_bytes))}
    sources["song"]["nwas_sha256"] = handoff.digest(audio)
    handoff.write_json(output / handoff.INSPECTION_INPUT, film.seal_bundle({
        "format": "nw13.inspection-build", "revision": revision, "tree": tree,
        "hosted_execution": "not_run", "image_reference": reference, "measured_sources": sources,
        **({"graph_derivation": derivation, "hosted_export_seconds": export_seconds} if derived_graph else {}),
        "render_size": [rendering["width"], rendering["height"]], "ticks": ticks, "arms": arms,
    }))
