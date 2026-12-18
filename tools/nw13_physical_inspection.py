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


def prepare(repo: Path, production_path: Path, root: Path, template: Path, dxc: Path,
            revision: str, *, derived_graph: bool = False, build_only: bool = False,
            windows: bool = os.name == "nt"):
    """Read/validate one source closure and prepare immutable inputs once."""
    if not windows:
        raise handoff.HandoffError("the inspection build requires the exact native Windows toolchain")
    repo, root, template, dxc = (path.resolve() for path in (repo, root, template, dxc))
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
    graph, song = root / "inspection.nwgraph", root / "song.json"
    handoff.copy_member(root, graph.name, graph_bytes)
    handoff.copy_member(root, song.name, song_bytes)
    graph_document, (_, _, _, scene, settings, _) = production.film_graph(root, {**document, "graph": graph.name})
    audio = production.playback_song(root, {**document, "song": song.name}, graph=graph_document)
    handoff.copy_member(root, "score.bin", audio)
    shader = next(node for node in nw03_compiler._reachable_shader_roots(graph_document)
                  if node.operator_id == nw13_film.OPERATOR)
    timeline, onsets = nw13_film.film_timing(scene, settings)
    ticks = sorted({*document["fixed_ticks"], *(event["presentation_tick"] for event in timeline.events
                   if event["kind"] in {"cut", "freeze", "reverse", "resume"}), *onsets})
    # Compiler/runtime target requirements, not an observed adapter.
    required_dxr = film.select_lowering("dxr_inline_ray_query",
                {"d3d_feature_level": "12_0", "highest_shader_model": "6_5", "raytracing_tier": 1.1})
    dxr = {**required_dxr, "capability_provenance": "compile_target_only_not_observed"}
    memory = measurement.film_memory_budget(graph)
    if native:
        import film_resources
        r = settings["rendering"]
        dxr = {**dxr, "budgets": {**dxr["budgets"], "max_ray_length": r["max_distance"],
               "max_samples": r["samples"], "max_bounces": r["reflection_bounces"],
               "max_as_boxes": len(scene.objects),
               "max_as_bytes": film_resources.policy(r)["max_acceleration_bytes"],
               "max_memory_bytes": memory}}
    reference = (handoff.BUILD_ONLY if build_only else handoff.CROPS) if native else handoff.PEER
    sources = {name: {"path": path, "sha256": handoff.digest(data)}
               for name, path, data in (("production", source_name, source_bytes),
                        ("graph", graph_name, graph_bytes), ("song", song_name, song_bytes))}
    sources["song"]["nwas_sha256"] = handoff.digest(audio)
    record = {"format": "nw13.inspection-build", "revision": revision, "tree": tree,
              "hosted_execution": "not_run", "image_reference": reference, "measured_sources": sources,
              **({"graph_derivation": derivation} if derived_graph else {}),
              "render_size": [rendering["width"], rendering["height"]], "ticks": ticks}
    return {"target": document["id"], "native": native, "selection": dxr,
            "memory_budget": memory, "record": record}, graph_document, shader


def export_names(prepared):
    return (*handoff.ARMS, "dxr-copy") if prepared["native"] else tuple(handoff.ARMS)


def verify_prepared(root, prepared):
    sources = prepared["record"]["measured_sources"]
    for filename, expected in (("inspection.nwgraph", sources["graph"]["sha256"]),
                               ("song.json", sources["song"]["sha256"]),
                               ("score.bin", sources["song"]["nwas_sha256"])):
        if handoff.sha(handoff.member(root, filename)) != handoff.hash_value(expected):
            raise handoff.HandoffError("changed prepared inspection input: " + filename)


def render_reference(prepared, root, output, *, graph_document=None, shader=None):
    if prepared["record"]["image_reference"] != handoff.CROPS:
        raise handoff.HandoffError("CPU reference outside the selected reference scope")
    verify_prepared(root, prepared)
    if graph_document is None:
        graph_document, _ = production.film_graph(root, {"graph": "inspection.nwgraph"})
        shader = next(node for node in nw03_compiler._reachable_shader_roots(graph_document)
                      if node.operator_id == nw13_film.OPERATOR)
    oracle = nw13_film.FrameOracle(graph_document, shader)
    # Ordered ticks retain the original native raster, halo and History.
    with stage("inspection.native-cpu-crops"):
        for tick in prepared["record"]["ticks"]:
            for i, rect in enumerate(handoff.crop_layout((oracle.width, oracle.height))):
                pixels = oracle.render_crop(tick, rect)
                handoff.copy_member(output, handoff.crop_name(tick, i), struct.pack(f"<{len(pixels)}f", *pixels))
            print(f"[native-reference] {prepared['target']}: finished tick {tick}", flush=True)


def export_one(prepared, root, output, template, dxc, name, *,
               export=measurement._export, describe=measurement._description):
    if name not in export_names(prepared):
        raise handoff.HandoffError("unexpected independent inspection export")
    verify_prepared(root, prepared)
    duplicate = name == "dxr-copy"
    delivered = root / name if duplicate else output / handoff.ARMS[name]
    build = root / "dxr-copy-build" if duplicate else root / name
    selection = prepared["selection"] if name in {"dxr", "dxr-copy"} else None
    started = time.perf_counter()
    with stage(f"inspection.export.{name}"):
        result = export(root / "inspection.nwgraph", delivered, build, template, dxc,
                        (root / "score.bin").read_bytes(), selection=selection,
                        revision=prepared["record"]["revision"])
    seconds = time.perf_counter() - started
    observed = describe(result)
    if not duplicate:
        retain_arm_members(delivered, observed)
    return {"observed": observed, "seconds": seconds}


def compare_rebuild(rows, first, second):
    keys = ("executable_sha256", "package_sha256", "manifest_file_sha256", "dependency_identities")
    if any(rows[first]["observed"][key] != rows[second]["observed"][key] for key in keys):
        name = "dxr" if second == "dxr-copy" else second
        raise handoff.HandoffError(f"independent {name} rebuild differs")


def finish(prepared, output, rows):
    if set(rows) != set(export_names(prepared)):
        raise handoff.HandoffError("missing independent inspection exports")
    if prepared["native"]:
        compare_rebuild(rows, "common", "fallback")
        compare_rebuild(rows, "dxr", "dxr-copy")
    record = dict(prepared["record"])
    if "graph_derivation" in record:
        record["hosted_export_seconds"] = {name: rows[name]["seconds"] for name in export_names(prepared)}
    record["arms"] = {
        name: {**rows[name]["observed"], "measurement_status": "built_only",
               "revision": record["revision"],
               "budgets": {"max_memory_bytes": prepared["memory_budget"],
                           **(prepared["selection"]["budgets"] if name == "dxr" else {})}}
        for name in handoff.ARMS
    }
    handoff.write_json(output / handoff.INSPECTION_INPUT, film.seal_bundle(record))


def build(repo: Path, production_path: Path, output: Path, template: Path, dxc: Path, revision: str, *,
          windows: bool = os.name == "nt", export=measurement._export, describe=measurement._description,
          derived_graph: bool = False, build_only: bool = False) -> None:
    """Stock serial/local protocol; current hosted candidates share its predicates."""
    repo, output, template, dxc = (path.resolve() for path in (repo, output, template, dxc))
    with tempfile.TemporaryDirectory(prefix="nw13-inspect-build-") as directory:
        root = Path(directory).resolve()
        prepared, document, shader = prepare(repo, production_path, root, template, dxc, revision,
                                            derived_graph=derived_graph, build_only=build_only, windows=windows)
        output.mkdir(parents=True)
        if prepared["record"]["image_reference"] == handoff.CROPS:
            render_reference(prepared, root, output, graph_document=document, shader=shader)
        rows = {}
        for name in export_names(prepared):
            rows[name] = export_one(prepared, root, output, template, dxc, name,
                                    export=export, describe=describe)
            if prepared["native"] and name == "fallback":
                compare_rebuild(rows, "common", "fallback")
        finish(prepared, output, rows)
