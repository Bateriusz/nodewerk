#!/usr/bin/env python3
"""Windows integration validation for NW-08 (real runtime, not a substitute).

This script is intended to be executed on a Windows 11 x64 host with the
pinned DXC and a verified specialized/diagnostic player template.  It records:

* GUI-versus-CLI export equivalence;
* broken-shader recovery with source-linked diagnostics;
* explicit device-loss/reinitialization epoch handling;
* fence-safe, budget-bounded GPU realization retention;
* real preview execution through the existing package player, when supplied.

The report distinguishes ``passed`` from ``pending_unverified``.  Contract
simulations never set ``hardware_evidence``; only an executed real preview with
``--execution-kind physical`` (or documented GPU passthrough) can do so.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import struct
import subprocess
import sys
import tempfile
import time
from contextlib import ExitStack, nullcontext
from pathlib import Path
from typing import Any, Sequence

TOOLS_DIR = Path(__file__).resolve().parent
REPO_ROOT = TOOLS_DIR.parent
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

from ci.profiling import call as profile_call  # noqa: E402
import nw08_cache as cache  # noqa: E402
import nw08_editor as editor  # noqa: E402
import nw08_gui as gui  # noqa: E402
import nw08_preview as preview  # noqa: E402
import nw08_studio as studio  # noqa: E402
import nwp_package as nwp  # noqa: E402

REPORT_FORMAT = "nw08-windows-integration"
REPORT_VERSION = 1
HOSTED_PREVIEW_EXTENT = (320, 180)
HOSTED_PREVIEW_TICKS = (0, 959_999)


def _stage_hosted_preview(work: Path) -> Path:
    """Project only the neutral fixture raster; leave production and export contracts untouched."""
    source = editor.NW07_PROOF_GRAPH.read_text(encoding="utf-8")
    for prefix in ("nw06", "nw07"):
        for axis, original, bounded in zip(("width", "height"), (1920, 1080), HOSTED_PREVIEW_EXTENT, strict=True):
            before = f"setting {prefix}_output_{axis} {original}\n"
            if source.count(before) != 1:
                raise ValueError(f"hosted preview requires one exact fixture setting: {before.strip()}")
            source = source.replace(before, f"setting {prefix}_output_{axis} {bounded}\n")
    graph = work / "hosted-preview.nwgraph"
    graph.write_text(source, encoding="utf-8", newline="\n")
    return graph


def _preview_kwargs(bounded: bool) -> dict[str, int]:
    return dict(zip(("width", "height"), HOSTED_PREVIEW_EXTENT, strict=True)) if bounded else {}


def _require_preview_extent(frame, bounded: bool) -> None:
    if bounded and (frame is None or (frame.width, frame.height) != HOSTED_PREVIEW_EXTENT):
        raise ValueError("bounded hosted preview did not produce the selected raster")


def _check(name: str, status: str, detail: Any = None) -> dict[str, Any]:
    entry: dict[str, Any] = {"name": name, "status": status}
    if detail is not None:
        entry["detail"] = detail
    return entry


def _tk_image_names(tkapp: Any, value: Any) -> tuple[str, ...]:
    """Normalize Tk/ttk's image option across Tcl object representations."""
    if not value:
        return ()
    if isinstance(value, (tuple, list)):
        return tuple(str(item) for item in value if str(item))
    try:
        items = tkapp.splitlist(value)
    except Exception:
        return (str(value),)
    return tuple(str(item) for item in items if str(item))


def _export_pair(
    work: Path,
    player_template: str,
    dxc: str,
    *,
    allow_test_payloads: bool = False,
    launch_cli=None,
    source: Path | None = None,
) -> dict[str, Any]:
    work.mkdir(parents=True, exist_ok=True)
    if source is None:
        session = editor.GraphEditorSession.create_nw07_proof()
        session.set_parameter("camera", "fov_degrees", "55")
        source = work / "edited.nwgraph"
        session.save(source)
    else:
        session = editor.GraphEditorSession.open(source)
    source_bytes = source.read_bytes()
    application = studio.StudioApplication.create(source)
    # Exercise the same action layer the Tk window delegates to.
    actions = gui.GuiActions(application)
    try:
        gui_report = actions.export_to(
            work / "gui-export",
            settings={"player_template": player_template},
            dxc_executable=dxc,
            allow_test_payloads=allow_test_payloads,
        )
    finally:
        actions.close()
        application.close()
    cli_command = [
        sys.executable,
        str(TOOLS_DIR / "nodewerkc.py"),
        "export",
        str(source),
        str(work / "cli-export"),
        "--dxc",
        dxc,
        "--player-template",
        player_template,
    ]
    if allow_test_payloads:
        cli_command.append("--allow-test-payloads")
    cli = (launch_cli or subprocess.run)(
        cli_command,
        capture_output=True,
        text=True,
        check=False,
    )
    if cli.returncode != 0:
        return _check(
            "gui_cli_export_equivalence",
            "failed",
            {"returncode": cli.returncode, "stderr": cli.stderr[-8000:]},
        )
    stem = "nw_common_d3d12_fl12_0_sm6_0_v1"
    gui_package = (work / "gui-export" / f"{stem}.nwp").read_bytes()
    cli_package = (work / "cli-export" / f"{stem}.nwp").read_bytes()
    gui_manifest = (work / "gui-export" / f"{stem}.manifest.json").read_bytes()
    cli_manifest = (work / "cli-export" / f"{stem}.manifest.json").read_bytes()
    gui_source = (work / "gui-export" / f"{stem}.player.cpp").read_bytes()
    cli_source = (work / "cli-export" / f"{stem}.player.cpp").read_bytes()
    gui_exe = (work / "gui-export" / f"{stem}.exe").read_bytes()
    cli_exe = (work / "cli-export" / f"{stem}.exe").read_bytes()
    detail = {
        "source_file": source.name,
        "source_sha256": hashlib.sha256(source_bytes).hexdigest(),
        "canonical_source_digest": session.semantic_digest if session.semantic_digest_canonical else None,
        "source_digest_provenance": session.semantic_digest_provenance,
        "canonical_source_diagnostics": list(session.semantic_digest_status.diagnostics),
        "package_match": gui_package == cli_package,
        "manifest_match": gui_manifest == cli_manifest,
        "player_source_match": gui_source == cli_source,
        "executable_match": gui_exe == cli_exe,
        "gui_package_sha256": hashlib.sha256(gui_package).hexdigest(),
        "cli_package_sha256": hashlib.sha256(cli_package).hexdigest(),
        "gui_executable_sha256": hashlib.sha256(gui_exe).hexdigest(),
        "cli_executable_sha256": hashlib.sha256(cli_exe).hexdigest(),
        "gui_manifest_sha256": hashlib.sha256(gui_manifest).hexdigest(),
        "cli_manifest_sha256": hashlib.sha256(cli_manifest).hexdigest(),
        "gui_player_source_sha256": hashlib.sha256(gui_source).hexdigest(),
        "cli_player_source_sha256": hashlib.sha256(cli_source).hexdigest(),
        "gui_package_bytes": len(gui_package), "cli_package_bytes": len(cli_package),
        "gui_executable_bytes": len(gui_exe), "cli_executable_bytes": len(cli_exe),
        "gui_report_package_sha256": gui_report["package_sha256"],
        "gui_report_executable_sha256": gui_report["executable_sha256"],
        "ir_sha256": json.loads(gui_manifest)["ir_sha256"],
        "materialized_semantic_digest": json.loads(gui_manifest)["materialized_semantic_digest"],
    }
    if source.read_bytes() != source_bytes:
        return _check("gui_cli_export_equivalence", "failed", {**detail, "reason": "saved source changed during exports"})
    if gui_package != cli_package or gui_exe != cli_exe:
        return _check(
            "gui_cli_export_equivalence",
            "failed",
            {**detail, "reason": "artifact byte mismatch"},
        )
    return _check(
        "gui_cli_export_equivalence",
        "passed",
        {
            **detail,
            "package_sha256": hashlib.sha256(gui_package).hexdigest(),
            "executable_sha256": hashlib.sha256(gui_exe).hexdigest(),
            "package_bytes": len(gui_package),
            "executable_bytes": len(gui_exe),
        },
    )


def _nw06_decoded_contract(package: nwp.NwpPackage, schedule: dict[str, Any]) -> dict[str, Any]:
    """Check this fixed saved-source witness from decoded bytes, not its exporter report."""
    def require(condition: bool, message: str) -> None:
        if not condition:
            raise ValueError("NW06 saved-source export: " + message)

    def resource(name: str):
        matches = [row for row in package.resources if row.name == name]
        require(len(matches) == 1, f"expected one {name} resource")
        return matches[0]

    def uint(name: str) -> int:
        matches = [row for row in package.parameters if row.name == name]
        require(len(matches) == 1 and matches[0].type == "uint" and len(matches[0].value) == 4,
                f"invalid {name} parameter")
        return struct.unpack("<I", matches[0].value)[0]

    expected_shaders = {
        ("GenerateGeometryCS", "cs_6_0"), ("GenerateInstancesCS", "cs_6_0"),
        ("MaterialCS", "cs_6_0"), ("CameraDataCS", "cs_6_0"), ("LightDataCS", "cs_6_0"),
        ("SceneVS", "vs_6_0"), ("ScenePS", "ps_6_0"),
        ("BloomCS", "cs_6_0"), ("TonemapCS", "cs_6_0"),
    }
    require(len(package.shaders) == 9 and
            {(row.entry_point, row.target) for row in package.shaders} == expected_shaders,
            "the nine selected shader entries differ")
    shader_by_id = {row.shader_id: row for row in package.shaders}
    require(len(shader_by_id) == 9, "shader identifiers are not unique")
    thread_shapes = {
        "GenerateGeometryCS": (64, 1, 1), "GenerateInstancesCS": (64, 1, 1),
        "MaterialCS": (1, 1, 1), "CameraDataCS": (1, 1, 1), "LightDataCS": (1, 1, 1),
        "SceneVS": (1, 1, 1), "ScenePS": (1, 1, 1),
        "BloomCS": (8, 8, 1), "TonemapCS": (8, 8, 1),
    }
    require(all((row.thread_group_x, row.thread_group_y, row.thread_group_z)
                == thread_shapes[row.entry_point] for row in package.shaders),
            "decoded shader thread shape differs from its source entry")

    def shader(identifier: int):
        require(identifier in shader_by_id, "instruction refers to an absent shader")
        return shader_by_id[identifier]

    def dispatches(rows, opcode: str) -> list[dict[str, Any]]:
        result = []
        for row in rows:
            if row.opcode != opcode:
                continue
            require(tuple(operand.type for operand in row.operands) == ("u32", "u32", "u32", "shader_ref"),
                    "dispatch operand contract differs")
            selected = shader(row.operands[3].value)
            require(selected.target == "cs_6_0", "dispatch does not select a compute entry")
            result.append({"entry_point": selected.entry_point, "shader_id": selected.shader_id,
                           "groups": tuple(operand.value for operand in row.operands[:3])})
        return result

    def expected_dispatch(entry: str, work: tuple[int, int, int]):
        threads = thread_shapes[entry]
        return entry, tuple((size + group - 1) // group for size, group in zip(work, threads))
    texture, depth, color, bloom, output = (resource(name) for name in ("texture", "depth", "input", "bloom", "output"))
    require((texture.kind, texture.format) == ("texture2d", "DXGI_FORMAT_R8G8B8A8_UNORM")
            and (depth.kind, depth.format) == ("texture2d", "DXGI_FORMAT_D32_FLOAT")
            and all((row.kind, row.format) == ("texture2d", "DXGI_FORMAT_R32G32B32A32_FLOAT")
                    for row in (color, bloom))
            and (output.kind, output.format) == ("buffer", "DXGI_FORMAT_R32_UINT"),
            "decoded raster resource formats differ")
    require((texture.width, texture.height, texture.size_bytes) == (256, 256, 256 * 256 * 4),
            "material texture no longer has its independent 256x256 extent")
    require((depth.width, depth.height, depth.size_bytes) == (320, 180, 320 * 180 * 4), "depth extent differs")
    require((color.width, color.height, color.size_bytes) == (320, 180, 320 * 180 * 16), "color extent differs")
    require((bloom.width, bloom.height, bloom.size_bytes) == (160, 90, 160 * 90 * 16), "half-resolution bloom extent differs")
    require(output.size_bytes == 320 * 180 * 16, "Present buffer size differs")
    expected_uints = {
        "nw05.present.width": 320, "nw05.present.height": 180,
        "nw06.params.16.width": 320, "nw06.params.16.height": 180,
        "nw06.params.16.half_width": 160, "nw06.params.16.half_height": 90,
        "nw06.timeline.ticks_per_second": 48000,
        "nw06.timeline.frame_step_numerator": 8008,
        "nw06.timeline.frame_step_denominator": 10,
    }
    actual_uints = {name: uint(name) for name in expected_uints}
    require(actual_uints == expected_uints, "raster or exact rational metadata differs")
    major, minor = uint("nw06.params.1.major_segments"), uint("nw06.params.1.minor_segments")
    vertex_count, index_count = major * minor, major * minor * 6
    instance_count = uint("nw06.params.5.count")
    require((major, minor, instance_count) == (64, 32, 256)
            and (uint("nw06.params.1.width"), uint("nw06.params.1.height")) == (texture.width, texture.height)
            and uint("nw06.params.5.index_count") == index_count,
            "decoded generator controls differ from the selected source recipe")
    require(resource("vertices").size_bytes == vertex_count * 32
            and resource("indices").size_bytes == index_count * 4
            and resource("instances").size_bytes == instance_count * 80
            and resource("materials").size_bytes == 32
            and resource("camera").size_bytes == 48 and resource("light").size_bytes == 32,
            "decoded procedural storage differs from its generator counts")
    init_ops, frame_ops = ([row.opcode for row in rows] for rows in (package.initialization, package.frame))
    require(init_ops.count("init.dispatch") == 5 and "init.upload_resource" not in init_ops,
            "procedural initialization schedule differs")
    require(init_ops.count("init.create_graphics_pipeline") == 1 and
            frame_ops.count("frame.execute_indirect") == 1 and "frame.draw" not in frame_ops,
            "indexed instanced graphics schedule differs")
    initialization_dispatches = dispatches(package.initialization, "init.dispatch")
    expected_initialization = [
        expected_dispatch("GenerateGeometryCS", (max(texture.width * texture.height, vertex_count, index_count), 1, 1)),
        expected_dispatch("GenerateInstancesCS", (instance_count, 1, 1)),
        expected_dispatch("MaterialCS", (resource("materials").size_bytes // 32, 1, 1)),
        expected_dispatch("CameraDataCS", (resource("camera").size_bytes // 48, 1, 1)),
        expected_dispatch("LightDataCS", (resource("light").size_bytes // 32, 1, 1)),
    ]
    require([(row["entry_point"], row["groups"]) for row in initialization_dispatches] == expected_initialization,
            "initialization dispatch work or shader binding differs")
    graphics = next(row for row in package.initialization if row.opcode == "init.create_graphics_pipeline")
    vertex, pixel = shader(graphics.operands[0].value), shader(graphics.operands[1].value)
    require((vertex.entry_point, vertex.target, pixel.entry_point, pixel.target)
            == ("SceneVS", "vs_6_0", "ScenePS", "ps_6_0")
            and vertex.root_signature_id == pixel.root_signature_id == graphics.operands[2].value,
            "graphics pipeline does not bind the selected SceneVS/ScenePS pair")
    selected_graphics = [row for row in package.frame if row.opcode == "frame.set_graphics_pipeline"]
    require(len(selected_graphics) == 1 and selected_graphics[0].operands[0].value == vertex.shader_id
            and frame_ops.index("frame.set_graphics_pipeline") < frame_ops.index("frame.execute_indirect"),
            "indexed draw does not select its created SceneVS/ScenePS pipeline")
    draws = [row for row in package.frame if row.opcode == "frame.execute_indirect"]
    require(resource("args").size_bytes == 20
            and tuple(operand.value for operand in draws[0].operands) == (resource("args").resource_id, 1),
            "indexed indirect draw does not consume one generated argument record")
    present = [row for row in package.frame if row.opcode == "frame.present"]
    require(len(present) == 1 and present[0].operands[0].value == output.resource_id and frame_ops[-1] == "frame.present",
            "Present does not consume the decoded output")
    frame_dispatches = dispatches(package.frame, "frame.dispatch")
    require([(row["entry_point"], row["groups"]) for row in frame_dispatches] == [
        expected_dispatch("BloomCS", (bloom.width, bloom.height, 1)),
        expected_dispatch("TonemapCS", (color.width, color.height, 1)),
    ], "bloom/output dispatch work or shader binding differs")
    require(schedule.get("frames_in_flight") == 2, "delivered schedule does not use two frames in flight")
    return {"output_extent": [320, 180], "material_extent": [256, 256], "bloom_extent": [160, 90],
            "resources": [row.to_dict() for row in (texture, depth, color, bloom, output)],
            "parameters": actual_uints, "frames_in_flight": schedule["frames_in_flight"],
            "initialization_dispatches": 5, "indexed_indirect_draws": 1,
            "initialization_dispatch_bindings": initialization_dispatches,
            "graphics_pipeline": {"vertex": vertex.to_dict(), "pixel": pixel.to_dict()},
            "frame_dispatches": frame_dispatches, "shaders": [row.to_dict() for row in package.shaders]}


def _nw06_export_case(work: Path, player_template: str, dxc: str, *, allow_test_payloads: bool) -> dict[str, Any]:
    if allow_test_payloads:
        return _check("nw06", "failed", {"reason": "NW06 affirmative export requires genuine pinned Windows artifacts"})
    session = editor.GraphEditorSession.open(REPO_ROOT / "fixtures/nw06/procedural_scene.nwgraph")
    original = session.source_text
    original_source = session.semantic_digest
    original_ir = editor.nw05_optimizer.optimize_graph(session.document).ir_sha256()
    edited = original.replace("setting nw06_output_width 256", "setting nw06_output_width 320")
    edited = edited.replace("setting nw06_output_height 256", "setting nw06_output_height 180")
    edited = edited.replace("setting nw06_frame_step_numerator 800", "setting nw06_frame_step_numerator 8008")
    edited = edited.replace("setting nw06_frame_step_denominator 1", "setting nw06_frame_step_denominator 10")
    authored = editor.GraphEditorSession.from_text(edited)
    restored = editor.GraphEditorSession.from_text(original)
    edited_ir = editor.nw05_optimizer.optimize_graph(authored.document).ir_sha256()
    if (not session.semantic_digest_canonical or not authored.semantic_digest_canonical
            or authored.semantic_digest == original_source or edited_ir == original_ir
            or restored.semantic_digest != original_source
            or editor.nw05_optimizer.optimize_graph(restored.document).ir_sha256() != original_ir):
        raise ValueError("NW06 source edits/restoration did not affect their canonical and IR identities correctly")
    work.mkdir(parents=True, exist_ok=True)
    source = authored.save(work / "nw06-authored.nwgraph")
    reopened = editor.GraphEditorSession.open(source)
    if reopened.semantic_digest != authored.semantic_digest or not reopened.semantic_digest_canonical:
        raise ValueError("NW06 saved source did not reopen with the same canonical identity")
    reopened.set_timeline_tick(48000)
    if reopened.timeline_state().frame_index != (48000 * 10) // 8008:
        raise ValueError("NW06 saved-source transport does not retain its exact rational cadence")
    result = _export_pair(work, player_template, dxc, source=source)
    result["name"] = "nw06"
    if result["status"] != "passed":
        return result
    stem = "nw_common_d3d12_fl12_0_sm6_0_v1"
    decoded = {}
    for role in ("gui", "cli"):
        directory = work / f"{role}-export"
        package = nwp.decode_package((directory / f"{stem}.nwp").read_bytes())
        schedule = json.loads((directory / f"{stem}.schedule.json").read_bytes())
        manifest = json.loads((directory / f"{stem}.manifest.json").read_bytes())
        if not package.flags & 1 or manifest["ir_sha256"] != edited_ir:
            raise ValueError(f"NW06 {role} output is not the selected release IR")
        decoded[role] = _nw06_decoded_contract(package, schedule)
    version = editor.nw03_compiler.query_dxc_version(dxc)
    if editor.nw03_compiler.PINNED_DXC_VERSION not in version:
        raise ValueError("NW06 affirmative export requires the activated pinned DXC")
    result["detail"].update({
        "source_identity_before_edit": original_source, "ir_identity_before_edit": original_ir,
        "source_identity_restored": restored.semantic_digest, "saved_ir_sha256": edited_ir,
        "decoded": decoded, "transport_frame_at_tick_48000": reopened.timeline_state().frame_index,
        "toolchain": {"dxc_version": version, "dxc_sha256": hashlib.sha256(Path(dxc).read_bytes()).hexdigest(),
                      "player_template_sha256": hashlib.sha256(Path(player_template).read_bytes()).hexdigest()},
    })
    return result


def _export_equivalence_result(cases: dict[str, dict[str, Any]], *, legacy_trial: bool = False) -> dict[str, Any]:
    required = {"nw07"} if legacy_trial else {"nw07", "nw06"}
    passed = set(cases) == required and all(cases[name].get("status") == "passed" for name in required)
    return _check("gui_cli_export_equivalence", "passed" if passed else "failed", {
        "scope": "legacy-private-helper-trial" if legacy_trial else "ordinary-nw07-and-nw06",
        "required_cases": sorted(required), "cases": cases,
        "nw06_qualification": "outside-private-trial-lease" if legacy_trial else "required",
        "ordinary_export_count": 2 if legacy_trial else 4,
    })


def _export_equivalence(work: Path, player_template: str, dxc: str, *, allow_test_payloads: bool = False,
                        launch_cli=None) -> dict[str, Any]:
    cases = {"nw07": _export_pair(work, player_template, dxc,
                                 allow_test_payloads=allow_test_payloads, launch_cli=launch_cli)}
    if launch_cli is not None:
        # The private opt-in lease authorizes exactly the original graph and
        # one CLI child. It never authorizes or qualifies this new NW06 pair.
        return _export_equivalence_result(cases, legacy_trial=True)
    try:
        cases["nw06"] = _nw06_export_case(work / "nw06", player_template, dxc,
                                         allow_test_payloads=allow_test_payloads)
    except Exception as exc:
        cases["nw06"] = _check("nw06", "failed", {"reason": str(exc)})
    return _export_equivalence_result(cases)


def _shader_recovery(work: Path) -> dict[str, Any]:
    session = editor.GraphEditorSession.open(
        REPO_ROOT / "fixtures" / "nw08" / "shader_edit_probe.nwgraph"
    )
    pipeline = preview.PreviewPipeline(session)
    if not pipeline.preview_now(tick=0).accepted:
        return _check("shader_error_recovery", "failed", "initial preview failed")
    previous = pipeline.last_valid_frame
    invalid = session.set_parameter("shader", "expression", "vec4(sin(")
    pipeline.apply_edit(invalid)
    if invalid.valid or pipeline.last_valid_preview is None:
        return _check(
            "shader_error_recovery", "failed", "invalid edit replaced preview"
        )
    source = pipeline.last_diagnostics[0].get("source") or {}
    if source.get("node_id") != "shader" or not source.get("line"):
        return _check(
            "shader_error_recovery", "failed", "diagnostic is not source-linked"
        )
    valid = session.set_parameter(
        "shader",
        "expression",
        "vec4(mix(uv.x, sin(uv.y * 5.0 + time), 0.5), 0.25, 0.5, 1.0)",
    )
    pipeline.apply_edit(valid)
    if not pipeline.preview_now(tick=0).accepted:
        return _check("shader_error_recovery", "failed", "recovery preview failed")
    return _check(
        "shader_error_recovery",
        "passed",
        {
            "previous_image": previous.image_sha256 if previous else "",
            "recovered_image": pipeline.last_valid_frame.image_sha256,
            "diagnostic": pipeline.last_diagnostics,
        },
    )


def _device_recreation() -> dict[str, Any]:
    session = editor.GraphEditorSession.create_nw07_proof()
    pipeline = preview.PreviewPipeline(session, gpu_budget_bytes=256 * 1024 * 1024)
    if not pipeline.preview_now(tick=0).accepted:
        return _check("device_recreation", "failed", "initial preview failed")
    pending = pipeline.submit_preview(tick=100)
    pipeline.handle_device_loss()
    generation = pipeline.reinitialize_device()
    decision = pipeline.execute(pending)
    if decision.accepted or generation.epoch != 1:
        return _check(
            "device_recreation",
            "failed",
            {"decision": decision.to_dict(), "epoch": generation.epoch},
        )
    return _check(
        "device_recreation",
        "passed",
        {
            "epoch": generation.epoch,
            "rejected_reason": decision.reason,
            "gpu_live_bytes": pipeline.cache.live_bytes,
        },
    )


def _fence_safe_cache() -> dict[str, Any]:
    gpu = cache.GpuRealizationCache(1000)
    gpu.acquire("a", 600, epoch=0)
    gpu.submit(["a"], 10)
    gpu.acquire("b", 200, epoch=0)
    gpu.submit(["b"], 20)
    try:
        gpu.acquire("c", 300, epoch=0)
    except cache.GpuBudgetExceeded:
        pass
    else:
        return _check(
            "fence_safe_cache", "failed", "budget exceeded without rejection"
        )
    gpu.release("a")
    if gpu.retiring_bytes != 600:
        return _check(
            "fence_safe_cache", "failed", "submitted resource retired too early"
        )
    gpu.signal_fence(9)
    if gpu.retiring_bytes != 600:
        return _check(
            "fence_safe_cache", "failed", "resource retired before fence"
        )
    gpu.signal_fence(10)
    if gpu.retiring_bytes != 0:
        return _check(
            "fence_safe_cache", "failed", "fence did not retire resource"
        )
    return _check(
        "fence_safe_cache",
        "passed",
        {"stats": gpu.stats, "total_bytes": gpu.total_bytes},
    )


def _real_preview(
    player_executable: str | None,
    *,
    execution_kind: str,
    capture_controls: bool,
    ticks: Sequence[int],
    player_template: str | None,
    dxc: str | None,
    cache_dir: str | None,
    preview_mode: str,
    allow_software_adapter: bool = False,
    bounded_graph: Path | None = None,
) -> dict[str, Any]:
    if not player_executable and preview_mode != "embedded-player":
        return _check(
            "real_preview",
            "pending_unverified",
            {"reason": "no --preview-executable supplied"},
        )
    if execution_kind not in {
        "physical",
        "documented_gpu_passthrough",
        "software_adapter",
    }:
        return _check(
            "real_preview",
            "failed",
            {"reason": f"unsupported execution kind '{execution_kind}'"},
        )
    if not (player_template and dxc):
        return _check(
            "real_preview",
            "pending_unverified",
            {
                "reason": (
                    "real preview requires both --player-template and --dxc "
                    "so the edited graph can be compiled before display"
                )
            },
        )
    if preview_mode != "package-host":
        return _check(
            "real_preview",
            "pending_unverified",
            {
                "reason": (
                    "physical preview evidence requires package-host mode; "
                    "use the embedded_preview_compatibility check for the "
                    "generated-player path"
                )
            },
        )
    session = editor.GraphEditorSession.create_nw07_proof(bounded_graph)
    # Make the preview explicitly consume an edited graph, not merely the
    # frozen proof defaults.
    session.set_parameter("camera", "fov_degrees", "55")
    try:
        backend = preview.WindowsRuntimePreviewBackend(
            player_executable,
            capture_controls=capture_controls,
            mode=preview_mode,
            dxc_executable=dxc,
            player_template=player_template,
            cache_dir=cache_dir,
            execution_kind=execution_kind,
            memory_budget_bytes=512 * 1024 * 1024,
            allow_software_adapter=allow_software_adapter,
        )
    except (preview.PreviewError, OSError) as exc:
        return _check(
            "real_preview",
            "pending_unverified" if not capture_controls else "failed",
            {"reason": str(exc)},
        )
    try:
        pipeline = preview.PreviewPipeline(
            session,
            backend=backend,
            **_preview_kwargs(bounded_graph is not None),
            toolchain=preview.toolchain_identity_for(dxc, optimization="O2"),
        )
        results = []
        for tick in ticks:
            token = pipeline.submit_preview(tick=tick)
            decision = pipeline.execute(token)
            record = pipeline.last_valid_preview
            if (
                not decision.accepted
                or record is None
                or record.token.job_id != token.job_id
                or record.frame.tick != tick
                or not record.frame.image_sha256
                or record.semantic_digest != session.semantic_digest
            ):
                return _check(
                    "real_preview",
                    "failed",
                    {
                        "tick": tick,
                        "decision": decision.to_dict(),
                        "diagnostics": pipeline.last_diagnostics,
                    },
                )
            frame = record.frame
            _require_preview_extent(frame, bounded_graph is not None)
            expected_physical = execution_kind in {
                "physical",
                "documented_gpu_passthrough",
            }
            if bool(frame.hardware_evidence) != expected_physical:
                return _check(
                    "real_preview",
                    "failed",
                    {
                        "tick": tick,
                        "reason": "hardware_evidence does not match execution kind",
                        "hardware_evidence": frame.hardware_evidence,
                        "execution_kind": frame.execution_kind,
                    },
                )
            results.append(frame.to_dict())
        return _check(
            "real_preview",
            "passed",
            {
                "execution_kind": execution_kind,
                "frames": results,
            },
        )
    finally:
        backend.close()


def _embedded_preview_compatibility(
    *,
    player_template: str | None,
    dxc: str | None,
    cache_dir: str | None,
    ticks: Sequence[int],
    allow_test_payloads: bool,
    enabled: bool,
) -> dict[str, Any]:
    """Exercise the generated-player path without claiming hardware evidence."""
    if not enabled:
        return _check(
            "embedded_preview_compatibility",
            "skipped",
            {
                "reason": (
                    "pass --embedded-preview with a diagnostic capture-control "
                    "player template to exercise the generated-player path"
                )
            },
        )
    if not (player_template and dxc):
        return _check(
            "embedded_preview_compatibility",
            "pending_unverified",
            {"reason": "player template and pinned DXC are required"},
        )
    if allow_test_payloads:
        return _check(
            "embedded_preview_compatibility",
            "pending_unverified",
            {
                "reason": (
                    "fixture payloads cannot produce a runnable generated "
                    "player; use real pinned tools"
                )
            },
        )
    session = editor.GraphEditorSession.create_nw07_proof()
    session.set_parameter("camera", "fov_degrees", "55")
    try:
        backend = preview.WindowsRuntimePreviewBackend(
            None,
            mode="embedded-player",
            dxc_executable=dxc,
            player_template=player_template,
            cache_dir=cache_dir,
            execution_kind="simulated",
            memory_budget_bytes=512 * 1024 * 1024,
        )
    except (preview.PreviewError, OSError) as exc:
        return _check(
            "embedded_preview_compatibility",
            "failed",
            {"reason": str(exc)},
        )
    try:
        pipeline = preview.PreviewPipeline(
            session,
            backend=backend,
            toolchain=preview.toolchain_identity_for(dxc, optimization="O2"),
        )
        frames = []
        for tick in ticks:
            token = pipeline.submit_preview(tick=tick)
            decision = pipeline.execute(token)
            record = pipeline.last_valid_preview
            if (
                not decision.accepted
                or record is None
                or record.token.job_id != token.job_id
                or record.frame.tick != tick
                or not record.frame.image_sha256
                or record.frame.hardware_evidence
            ):
                return _check(
                    "embedded_preview_compatibility",
                    "failed",
                    {
                        "tick": tick,
                        "decision": decision.to_dict(),
                        "diagnostics": pipeline.last_diagnostics,
                    },
                )
            frames.append(record.frame.to_dict())
        return _check(
            "embedded_preview_compatibility",
            "passed",
            {"execution_kind": "simulated_runtime", "frames": frames},
        )
    finally:
        backend.close()


def _runtime_pipeline(
    player_executable: str,
    *,
    graph: Path | None,
    player_template: str,
    dxc: str,
    cache_dir: str | None,
    execution_kind: str,
    allow_software_adapter: bool = False,
    gpu_budget_bytes: int = 512 * 1024 * 1024,
    bounded: bool = False,
) -> tuple[preview.WindowsRuntimePreviewBackend, preview.PreviewPipeline]:
    session = (
        editor.GraphEditorSession.open(graph)
        if graph is not None
        else editor.GraphEditorSession.create_nw07_proof()
    )
    backend = preview.WindowsRuntimePreviewBackend(
        player_executable,
        mode="package-host",
        dxc_executable=dxc,
        player_template=player_template,
        cache_dir=cache_dir,
        execution_kind=execution_kind,
        memory_budget_bytes=gpu_budget_bytes,
        allow_software_adapter=allow_software_adapter,
    )
    try:
        pipeline = preview.PreviewPipeline(
            session,
            backend=backend,
            gpu_budget_bytes=gpu_budget_bytes,
            **_preview_kwargs(bounded),
            toolchain=preview.toolchain_identity_for(dxc, optimization="O2"),
        )
    except Exception:
        backend.close()
        raise
    return backend, pipeline


def _runtime_requires_real(
    player_executable: str | None,
    player_template: str | None,
    dxc: str | None,
) -> dict[str, Any] | None:
    if not player_executable:
        return {
            "reason": "no --preview-executable supplied; real runtime session "
            "checks remain pending_unverified"
        }
    if not (player_template and dxc):
        return {
            "reason": "real runtime checks require --player-template and --dxc"
        }
    return None


def _runtime_shader_recovery(
    *,
    player_executable: str | None,
    player_template: str | None,
    dxc: str | None,
    cache_dir: str | None,
    execution_kind: str,
    allow_software_adapter: bool = False,
) -> dict[str, Any]:
    unmet = _runtime_requires_real(player_executable, player_template, dxc)
    if unmet is not None:
        return _check("runtime_shader_error_recovery", "pending_unverified", unmet)
    try:
        backend, pipeline = _runtime_pipeline(
            str(player_executable),
            graph=REPO_ROOT / "fixtures" / "nw08" / "shader_edit_probe.nwgraph",
            player_template=str(player_template),
            dxc=str(dxc),
            cache_dir=cache_dir,
            execution_kind=execution_kind,
            allow_software_adapter=allow_software_adapter,
        )
    except (preview.PreviewError, OSError) as exc:
        return _check(
            "runtime_shader_error_recovery",
            "failed",
            {"reason": str(exc)},
        )
    try:
        if not pipeline.preview_now(tick=0).accepted:
            return _check(
                "runtime_shader_error_recovery",
                "failed",
                {"reason": "initial real preview failed", "diagnostics": pipeline.last_diagnostics},
            )
        previous = pipeline.last_valid_frame
        invalid = pipeline.session.set_parameter("shader", "expression", "vec4(sin(")
        pipeline.apply_edit(invalid)
        if invalid.valid or pipeline.last_valid_preview is None:
            return _check(
                "runtime_shader_error_recovery",
                "failed",
                {"reason": "broken shader edit replaced the valid preview"},
            )
        if previous is not None and previous.image_data is not None:
            if pipeline.last_valid_frame.image_sha256 != previous.image_sha256:
                return _check(
                    "runtime_shader_error_recovery",
                    "failed",
                    {"reason": "last accepted pixels changed after a failed edit"},
                )
        source = (pipeline.last_diagnostics[0].get("source") or {})
        if source.get("node_id") != "shader" or not source.get("line"):
            return _check(
                "runtime_shader_error_recovery",
                "failed",
                {"reason": "diagnostic is not source-linked", "diagnostics": pipeline.last_diagnostics},
            )
        valid = pipeline.session.set_parameter(
            "shader",
            "expression",
            "vec4(mix(uv.x, sin(uv.y * 5.0 + time), 0.5), 0.25, 0.5, 1.0)",
        )
        pipeline.apply_edit(valid)
        if not pipeline.preview_now(tick=0).accepted:
            return _check(
                "runtime_shader_error_recovery",
                "failed",
                {"reason": "valid edit did not recover", "diagnostics": pipeline.last_diagnostics},
            )
        recovered = pipeline.last_valid_frame
        return _check(
            "runtime_shader_error_recovery",
            "passed",
            {
                "previous_image": previous.image_sha256 if previous else "",
                "recovered_image": recovered.image_sha256 if recovered else "",
                "retained_last_valid": True,
                "diagnostic": pipeline.last_diagnostics,
            },
        )
    finally:
        backend.close()


def _runtime_device_recreation(
    *,
    player_executable: str | None,
    player_template: str | None,
    dxc: str | None,
    cache_dir: str | None,
    execution_kind: str,
    allow_software_adapter: bool = False,
    bounded_graph: Path | None = None,
) -> dict[str, Any]:
    unmet = _runtime_requires_real(player_executable, player_template, dxc)
    if unmet is not None:
        return _check("runtime_device_recreation", "pending_unverified", unmet)
    try:
        backend, pipeline = _runtime_pipeline(
            str(player_executable),
            graph=bounded_graph,
            bounded=bounded_graph is not None,
            player_template=str(player_template),
            dxc=str(dxc),
            cache_dir=cache_dir,
            execution_kind=execution_kind,
            allow_software_adapter=allow_software_adapter,
        )
    except (preview.PreviewError, OSError) as exc:
        return _check(
            "runtime_device_recreation",
            "failed",
            {"reason": str(exc)},
        )
    try:
        if not pipeline.preview_now(tick=0).accepted:
            return _check(
                "runtime_device_recreation",
                "failed",
                {"reason": "initial real preview failed", "diagnostics": pipeline.last_diagnostics},
            )
        _require_preview_extent(pipeline.last_valid_frame, bounded_graph is not None)
        initial_epoch = pipeline.device.epoch
        pending = pipeline.submit_preview(tick=100)
        pipeline.handle_device_loss()
        generation = pipeline.reinitialize_device()
        decision = pipeline.execute(pending)
        if decision.accepted:
            return _check(
                "runtime_device_recreation",
                "failed",
                {"reason": "stale job installed after device recreation"},
            )
        if not pipeline.preview_now(tick=0).accepted:
            return _check(
                "runtime_device_recreation",
                "failed",
                {"reason": "preview after reinitialization failed", "diagnostics": pipeline.last_diagnostics},
            )
        record = pipeline.last_valid_preview
        _require_preview_extent(pipeline.last_valid_frame, bounded_graph is not None)
        if (
            record is None
            or record.token.device_epoch != generation.epoch
            or generation.epoch <= initial_epoch
        ):
            return _check(
                "runtime_device_recreation",
                "failed",
                {"reason": "reinitialized preview did not carry the new epoch"},
            )
        session = backend.report()
        if not session.get("persistent"):
            return _check(
                "runtime_device_recreation",
                "failed",
                {"reason": "runtime session did not retain a persistent device"},
            )
        return _check(
            "runtime_device_recreation",
            "passed",
            {
                "initial_epoch": initial_epoch,
                "epoch": generation.epoch,
                "rejected_reason": decision.reason,
                "frame_epoch": record.frame.device_epoch,
                "session": session,
            },
        )
    finally:
        backend.close()


def _runtime_fence_safe_cache(
    *,
    player_executable: str | None,
    player_template: str | None,
    dxc: str | None,
    cache_dir: str | None,
    execution_kind: str,
    allow_software_adapter: bool = False,
    bounded_graph: Path | None = None,
) -> dict[str, Any]:
    unmet = _runtime_requires_real(player_executable, player_template, dxc)
    if unmet is not None:
        return _check("runtime_fence_safe_cache", "pending_unverified", unmet)
    budget = 256 * 1024 * 1024
    try:
        backend, pipeline = _runtime_pipeline(
            str(player_executable),
            graph=bounded_graph,
            bounded=bounded_graph is not None,
            player_template=str(player_template),
            dxc=str(dxc),
            cache_dir=cache_dir,
            execution_kind=execution_kind,
            allow_software_adapter=allow_software_adapter,
            gpu_budget_bytes=budget,
        )
    except (preview.PreviewError, OSError) as exc:
        return _check(
            "runtime_fence_safe_cache",
            "failed",
            {"reason": str(exc)},
        )
    try:
        if not pipeline.preview_now(tick=0).accepted:
            return _check(
                "runtime_fence_safe_cache",
                "failed",
                {"reason": "initial real preview failed", "diagnostics": pipeline.last_diagnostics},
            )
        first = pipeline.last_valid_preview
        _require_preview_extent(pipeline.last_valid_frame, bounded_graph is not None)
        first_epoch = pipeline.device.epoch
        if not pipeline.preview_now(tick=240_000).accepted:
            return _check(
                "runtime_fence_safe_cache",
                "failed",
                {"reason": "timeline scrub preview failed", "diagnostics": pipeline.last_diagnostics},
            )
        scrub = pipeline.last_valid_preview
        _require_preview_extent(pipeline.last_valid_frame, bounded_graph is not None)
        if scrub is None or first is None:
            return _check(
                "runtime_fence_safe_cache", "failed", {"reason": "missing records"}
            )
        if pipeline.device.epoch != first_epoch:
            return _check(
                "runtime_fence_safe_cache",
                "failed",
                {"reason": "timeline scrub recreated the device instead of reusing it"},
            )
        if not scrub.cache_hit:
            return _check(
                "runtime_fence_safe_cache",
                "failed",
                {"reason": "unchanged timeline frame did not reuse realizations"},
            )
        pipeline.apply_parameter_edit("texture", "seed", "1297036694")
        if not pipeline.preview_now(tick=0).accepted:
            return _check(
                "runtime_fence_safe_cache",
                "failed",
                {"reason": "edited-graph preview failed", "diagnostics": pipeline.last_diagnostics},
            )
        edited = pipeline.last_valid_preview
        _require_preview_extent(pipeline.last_valid_frame, bounded_graph is not None)
        if edited is None:
            return _check(
                "runtime_fence_safe_cache", "failed", {"reason": "missing edited record"}
            )
        if pipeline.device.epoch != first_epoch:
            return _check(
                "runtime_fence_safe_cache",
                "failed",
                {
                    "reason": (
                        "compatible graph edit recreated the D3D12 device; "
                        "incremental GPU realizations were not preserved"
                    ),
                    "initial_epoch": first_epoch,
                    "edited_epoch": pipeline.device.epoch,
                },
            )
        runtime_session = backend.report()
        reload = runtime_session.get("last_reload") or {}
        if runtime_session.get("hot_reloads", 0) < 1:
            return _check(
                "runtime_fence_safe_cache",
                "failed",
                {"reason": "edited graph did not use the native package hot-reload path"},
            )
        if int(reload.get("reused_resources", 0)) < 1:
            return _check(
                "runtime_fence_safe_cache",
                "failed",
                {
                    "reason": "native runtime retained no physical GPU resources",
                    "reload": reload,
                },
            )
        if int(reload.get("reused_pipelines", 0)) < 1:
            return _check(
                "runtime_fence_safe_cache",
                "failed",
                {
                    "reason": "native runtime retained no unchanged pipeline state",
                    "reload": reload,
                },
            )
        executed_init = int(reload.get("executed_init_dispatches", -1))
        skipped_init = int(reload.get("skipped_init_dispatches", -1))
        if executed_init != 1 or skipped_init != 4:
            return _check(
                "runtime_fence_safe_cache",
                "failed",
                {
                    "reason": (
                        "native initialization did not honor dependency-based "
                        "invalidation; unchanged instance/camera/lighting "
                        "dispatches must not be re-submitted"
                    ),
                    "executed_init_dispatches": executed_init,
                    "skipped_init_dispatches": skipped_init,
                    "reload": reload,
                },
            )
        if not edited.cached_nodes:
            return _check(
                "runtime_fence_safe_cache",
                "failed",
                {"reason": "edited graph reported no unchanged node cache hits"},
            )
        if not pipeline.cache.within_budget:
            return _check(
                "runtime_fence_safe_cache",
                "failed",
                {"reason": "GPU cache exceeded its configured budget"},
            )
        return _check(
            "runtime_fence_safe_cache",
            "passed",
            {
                "budget_bytes": pipeline.cache.budget_bytes,
                "total_bytes": pipeline.cache.total_bytes,
                "live_bytes": pipeline.cache.live_bytes,
                "retiring_bytes": pipeline.cache.retiring_bytes,
                "scrub_cached_nodes": list(scrub.cached_nodes),
                "edited_cached_nodes": list(edited.cached_nodes),
                "edited_recomputed_nodes": list(edited.recomputed_nodes),
                "executed_init_dispatches": executed_init,
                "skipped_init_dispatches": skipped_init,
                "session": runtime_session,
            },
        )
    finally:
        backend.close()


def _film_retime_window(parent: Any, work: Path) -> dict[str, Any]:
    """Exercise the film retime dialog and real widgets, without a GPU or audio."""
    import tkinter as tk
    import nw13_scene

    source = REPO_ROOT / "productions/nw15/latchkey.nwgraph"
    scratch = work / "latchkey-retime-source.nwgraph"
    scratch.write_bytes(source.read_bytes())
    application = studio.StudioApplication.create(scratch)
    screen = tk.Toplevel(parent)
    window = gui.StudioWindow(screen, application)
    before_text = application.session.source_text
    before_scene = nw13_scene.compile_scene(json.loads(application.session.parameter("film", "scene")[0]))
    names = ("protagonist_left_boot", "protagonist_right_boot")
    try:
        dialog = window.retime_film_keys()
        if dialog is None:
            raise RuntimeError("could not open Latchkey Retime Film Keys")
        rows = [iid for iid in dialog.keys.get_children() if
                tuple(map(str, dialog.keys.item(iid, "values"))) in
                [("986400", name, "transform.rotation") for name in names]]
        if len(rows) != len(names):
            raise RuntimeError("missing exact boot rotation key rows")
        dialog.keys.selection_set(*rows)
        dialog.offset.insert(0, "+2000")
        dialog.apply_button.invoke()
        if dialog.window.winfo_exists():
            raise RuntimeError(f"retime dialog rejected the edit: {dialog.error.cget('text')}")
        after_scene = nw13_scene.compile_scene(json.loads(application.session.parameter("film", "scene")[0]))
        cues = [cue["tick"] for cue in after_scene.cues if cue["id"] == "heel-contact"]
        original = [before_scene.objects[name].tracks["transform.rotation"].value_at(996960) for name in names]
        retimed = [after_scene.objects[name].tracks["transform.rotation"].value_at(996960) for name in names]
        if cues != [996960] or original == retimed or not all(
                any(key.tick == 988400 for key in after_scene.objects[name].tracks["transform.rotation"].keys)
                for name in names):
            raise RuntimeError("retime did not produce the expected independent cue and boot poses")
        window.undo()
        if application.session.source_text != before_text or application.session.can_undo:
            raise RuntimeError("one Undo did not restore both boot rotations")
        stale = window.retime_film_keys()
        if stale is None:
            raise RuntimeError("could not reopen Retime Film Keys")
        stale.keys.selection_set(*rows)
        stale.offset.insert(0, "+2000")
        window.new_proof()
        stale.apply_button.invoke()
        if (not stale.window.winfo_exists() or "stale" not in str(stale.error.cget("text"))
                or application.session.source_text != before_text or window.application.session.can_undo):
            raise RuntimeError("a film key dialog survived New Proof without rejecting its stale edit")
        return {"keys": list(names), "old_tick": 986400, "new_tick": 988400,
                "heel_contact_cue_tick": cues[0], "before_cue_rotations": original,
                "after_cue_rotations": retimed, "one_undo_restored": True,
                "stale_dialog_rejected_after_new_proof": True}
    finally:
        window.dispatcher.cancel()
        window.actions.close()
        window.application.close()
        screen.destroy()


def _gui_window_interaction(
    work: Path,
    *,
    player_executable: str | None,
    player_template: str | None,
    dxc: str | None,
    execution_kind: str,
    allow_test_payloads: bool = False,
    allow_software_adapter: bool = False,
    hosted_workers: bool = False,
    bounded_graph: Path | None = None,
) -> dict[str, Any]:
    """Build the real Tk window and drive export/preview through it."""
    try:
        import tkinter as tk
    except Exception as exc:  # pragma: no cover - headless host
        return _check(
            "gui_window_interaction",
            "skipped",
            {"reason": f"tkinter unavailable: {exc}"},
        )
    application = studio.StudioApplication.create(
        graph=bounded_graph,
        **_preview_kwargs(bounded_graph is not None),
        player_executable=player_executable,
        dxc_executable=dxc,
        player_template=player_template,
        execution_kind=execution_kind,
        gpu_cache_budget_bytes=512 * 1024 * 1024,
        allow_test_payloads=allow_test_payloads,
        allow_software_adapter=allow_software_adapter,
    )
    try:
        root = tk.Tk()
    except Exception as exc:  # pragma: no cover - no interactive desktop
        application.close()
        return _check(
            "gui_window_interaction",
            "skipped",
            {"reason": f"Tk root unavailable: {exc}"},
        )
    window: Any = None
    workers = ExitStack()
    if hosted_workers:
        workers.enter_context(gui._joined_hosted_preview_workers())
    try:
        window = gui.StudioWindow(root, application)
        window.select_node_if_present("texture")
        report = window.actions.export_to(work / "gui-window-export")
        details: dict[str, Any] = {
            "package_bytes": report["package_bytes"],
            "executable_bytes": report["executable_bytes"],
        }
        if player_executable and player_template and dxc:
            window.preview()
            deadline = time.monotonic() + 180.0
            while time.monotonic() < deadline:
                root.update()
                record = application.pipeline.last_valid_preview
                status_text = str(window.status.cget("text") or "")
                photo = getattr(window, "_preview_photo", None)
                installed_sha = getattr(window, "_preview_image_sha", "")
                installed = (
                    record is not None
                    and photo is not None
                    and installed_sha == record.frame.image_sha256
                )
                if not window.dispatcher.busy and (
                    installed or "compiling/rendering" not in status_text
                ):
                    break
                time.sleep(0.05)
            root.update()
            record = application.pipeline.last_valid_preview
            if record is None:
                return _check(
                    "gui_window_interaction",
                    "failed",
                    {
                        "reason": "GUI preview did not install a frame",
                        "status": window.status.cget("text"),
                        "diagnostics": application.pipeline.last_diagnostics,
                    },
                )
            _require_preview_extent(record.frame, bounded_graph is not None)
            details["preview_sha256"] = record.frame.image_sha256
            details["preview_has_image"] = record.frame.has_image
            if not record.frame.has_image:
                return _check(
                    "gui_window_interaction",
                    "failed",
                    {"reason": "GUI retained no captured preview pixels"},
                )
            root.update_idletasks()
            photo = getattr(window, "_preview_photo", None)
            widget_image_value = window.preview_label.cget("image")
            widget_image = str(widget_image_value or "")
            widget_image_names = _tk_image_names(root.tk, widget_image_value)
            photo_name = str(photo) if photo is not None else ""
            details["preview_widget_image"] = widget_image
            details["preview_widget_image_names"] = list(widget_image_names)
            details["preview_widget_sha256"] = getattr(
                window, "_preview_image_sha", ""
            )
            if (
                photo is None
                or not widget_image_names
                or photo_name not in widget_image_names
                or details["preview_widget_sha256"] != record.frame.image_sha256
            ):
                return _check(
                    "gui_window_interaction",
                    "failed",
                    {
                        "reason": (
                            "captured pixels were not decoded and installed "
                            "into the actual Tk preview widget"
                        ),
                        "widget_image": widget_image,
                        "widget_image_names": list(widget_image_names),
                        "photo": photo_name,
                        "widget_sha256": details["preview_widget_sha256"],
                        "frame_sha256": record.frame.image_sha256,
                        "decode_error": getattr(window, "_preview_decode_error", ""),
                    },
                )
        details["film_retime"] = _film_retime_window(root, work)
        return _check("gui_window_interaction", "passed", details)
    except Exception as exc:
        return _check(
            "gui_window_interaction",
            "failed",
            {"error": f"{type(exc).__name__}: {exc}"},
        )
    finally:
        try:
            if window is not None:
                window.dispatcher.cancel()
            root.destroy()
        except Exception:
            pass
        try:
            workers.close()
        finally:
            application.close()


def _nw01_provisioning_contract() -> dict[str, Any]:
    """Consume the established NW-01 provisioning/evidence contracts."""
    sources = REPO_ROOT / "tools" / "nw01" / "toolchain-sources.json"
    identities = REPO_ROOT / "tools" / "nw01" / "tool-version-identities.json"
    harness = REPO_ROOT / "tools" / "nw01" / "Nw01.Windows.psm1"
    missing = [
        str(path)
        for path in (sources, identities, harness)
        if not path.is_file()
    ]
    if missing:
        return _check(
            "nw01_provisioning_contract",
            "failed",
            {"missing": missing},
        )
    source_record = json.loads(sources.read_text(encoding="utf-8"))
    identity_record = json.loads(identities.read_text(encoding="utf-8"))
    return _check(
        "nw01_provisioning_contract",
        "passed",
        {
            "toolchain_sources": sorted(source_record),
            "tool_version_identities": sorted(identity_record)[:8],
        },
    )


def main(argv: Sequence[str] | None = None, *, hosted_scope=None, hosted_work_root=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--player-template")
    parser.add_argument("--dxc")
    parser.add_argument("--preview-executable")
    parser.add_argument(
        "--preview-mode",
        choices=["package-host", "embedded-player"],
        default="package-host",
    )
    parser.add_argument("--cache-dir")
    parser.add_argument("--allow-test-payloads", action="store_true")
    parser.add_argument(
        "--allow-software-adapter",
        action="store_true",
        help="allow WARP/software D3D12 for native CI coverage; never hardware evidence",
    )
    parser.add_argument(
        "--embedded-preview",
        action="store_true",
        help=(
            "exercise the generated-player path; requires a diagnostic player "
            "template built with capture controls"
        ),
    )
    parser.add_argument(
        "--execution-kind",
        choices=["physical", "documented_gpu_passthrough", "software_adapter"],
        default="physical",
    )
    parser.add_argument(
        "--passthrough-documentation", default=""
    )
    parser.add_argument(
        "--capture-controls",
        dest="capture_controls",
        action="store_true",
        default=True,
    )
    parser.add_argument(
        "--no-capture-controls",
        dest="capture_controls",
        action="store_false",
        help="use --tick/--hold-ms on a release player without capture controls",
    )
    parser.add_argument("--capture-tick", action="append", type=int, default=[])
    parser.add_argument("--hosted-bounded-preview", action="store_true",
                        help="neutral 320x180 software-adapter preview, not production qualification")
    parser.add_argument("--report", default="build/nw08-windows-integration.json")
    args = parser.parse_args(argv)
    if args.hosted_bounded_preview and (args.execution_kind != "software_adapter"
            or args.preview_mode != "package-host" or args.embedded_preview or args.capture_tick):
        parser.error("bounded preview is only the fixed hosted software-adapter package-host contract")

    checks: list[dict[str, Any]] = []
    platform_ok = os.name == "nt" and platform.machine().lower() in {
        "amd64",
        "x86_64",
    }
    checks.append(
        _check(
            "windows_x64_host",
            "passed" if platform_ok else "failed",
            {
                "os_name": os.name,
                "platform": platform.system(),
                "machine": platform.machine(),
            },
        )
    )
    if not platform_ok:
        report = {
            "format": REPORT_FORMAT,
            "version": REPORT_VERSION,
            "task": "NW-08",
            "status": "failed",
            "hardware_evidence": False,
            "checks": checks,
        }
        return _write_report(report, Path(args.report), 1)

    checks.append(profile_call("studio.provisioning-contract", _nw01_provisioning_contract))
    with ExitStack() as stack:
        work = Path(stack.enter_context(tempfile.TemporaryDirectory(
            prefix="nw08-integration-", dir=hosted_work_root,
        )))
        launch_cli = stack.enter_context(hosted_scope(args, work) if hosted_scope else nullcontext())
        bounded_graph = _stage_hosted_preview(work) if args.hosted_bounded_preview else None
        if args.player_template and args.dxc:
            checks.append(
                profile_call("studio.gui-cli-export-equivalence", _export_equivalence,
                    work,
                    args.player_template,
                    args.dxc,
                    allow_test_payloads=args.allow_test_payloads, launch_cli=launch_cli,
                )
            )
        else:
            checks.append(
                _check(
                    "gui_cli_export_equivalence",
                    "pending_unverified",
                    {"reason": "player template and pinned DXC are required"},
                )
            )
        checks.append(profile_call("studio.shader-recovery", _shader_recovery, work))
        checks.append(profile_call("studio.device-recreation", _device_recreation))
        checks.append(profile_call("studio.fence-safe-cache", _fence_safe_cache))
        checks.append(
            profile_call("studio.gui-window-interaction", _gui_window_interaction,
                work,
                player_executable=args.preview_executable,
                player_template=args.player_template,
                dxc=args.dxc,
                execution_kind=args.execution_kind,
                allow_test_payloads=args.allow_test_payloads,
                allow_software_adapter=args.allow_software_adapter,
                bounded_graph=bounded_graph,
                hosted_workers=hosted_scope is not None,
            )
        )
        checks.append(
            profile_call("studio.runtime-shader-recovery", _runtime_shader_recovery,
                player_executable=args.preview_executable,
                player_template=args.player_template,
                dxc=args.dxc,
                cache_dir=args.cache_dir,
                execution_kind=args.execution_kind,
                allow_software_adapter=args.allow_software_adapter,
            )
        )
        checks.append(
            profile_call("studio.runtime-device-recreation", _runtime_device_recreation,
                player_executable=args.preview_executable,
                player_template=args.player_template,
                dxc=args.dxc,
                cache_dir=args.cache_dir,
                execution_kind=args.execution_kind,
                allow_software_adapter=args.allow_software_adapter,
                bounded_graph=bounded_graph,
            )
        )
        checks.append(
            profile_call("studio.runtime-fence-safe-cache", _runtime_fence_safe_cache,
                player_executable=args.preview_executable,
                player_template=args.player_template,
                dxc=args.dxc,
                cache_dir=args.cache_dir,
                execution_kind=args.execution_kind,
                allow_software_adapter=args.allow_software_adapter,
                bounded_graph=bounded_graph,
            )
        )
        ticks = HOSTED_PREVIEW_TICKS if args.hosted_bounded_preview else (
            args.capture_tick or [0, 240_000, 480_000, 720_000, 959_999])
        checks.append(
            profile_call("studio.real-preview", _real_preview,
                args.preview_executable,
                execution_kind=args.execution_kind,
                capture_controls=args.capture_controls,
                ticks=ticks,
                player_template=args.player_template,
                dxc=args.dxc,
                cache_dir=args.cache_dir,
                preview_mode=args.preview_mode,
                allow_software_adapter=args.allow_software_adapter,
                bounded_graph=bounded_graph,
            )
        )
        checks.append(
            profile_call("studio.embedded-preview-compatibility", _embedded_preview_compatibility,
                player_template=args.player_template,
                dxc=args.dxc,
                cache_dir=args.cache_dir,
                ticks=ticks,
                allow_test_payloads=args.allow_test_payloads,
                enabled=args.embedded_preview,
            )
        )

    real_preview = next(
        (item for item in checks if item["name"] == "real_preview"), None
    )
    hardware_evidence = bool(
        real_preview
        and real_preview["status"] == "passed"
        and args.execution_kind in {"physical", "documented_gpu_passthrough"}
        and (
            args.execution_kind == "physical"
            or bool(args.passthrough_documentation)
        )
    )
    statuses = [item["status"] for item in checks]
    if "failed" in statuses:
        status = "failed"
    elif "pending_unverified" in statuses:
        status = "pending_unverified"
    elif real_preview and real_preview["status"] == "passed" and not hardware_evidence:
        status = "pending_unverified"
    else:
        status = "passed"
    report = {
        "format": REPORT_FORMAT,
        "version": REPORT_VERSION,
        "task": "NW-08",
        "status": status,
        "hardware_evidence": hardware_evidence,
        "execution_kind": args.execution_kind,
        "passthrough_documentation": args.passthrough_documentation,
        "checks": checks,
    }
    return _write_report(
        report, Path(args.report), 0 if status == "passed" else 2 if status == "pending_unverified" else 1
    )


def _write_report(report: dict[str, Any], path: Path, exit_code: int) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2, sort_keys=True))
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
