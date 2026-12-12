from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "tools"))

import nw05_export  # noqa: E402
import nw03_compiler  # noqa: E402
import nw05_optimizer  # noqa: E402
import nwp_package as nwp  # noqa: E402


PROCEDURAL = REPO_ROOT / "fixtures" / "nw05" / "procedural_export.nwgraph"


def _hashes(directory: Path) -> dict[str, str]:
    return {
        path.name: hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(directory.iterdir())
        if path.is_file()
    }


def _run_real_pe_runtime_checks(
    baseline: Path,
    changed: Path,
    *,
    graph_width: int,
    graph_height: int,
) -> None:
    completed = subprocess.run(
        [
            str(baseline),
            "--frames",
            "1",
            "--allow-software-adapter",
            "--emit-image-hash",
        ],
        capture_output=True,
        text=True,
        timeout=180,
        check=False,
    )
    assert completed.returncode == 0, completed.stdout + "\n" + completed.stderr
    assert "NW05_FRAMES=1" in completed.stdout
    assert "NW05_PRESENTS=1" in completed.stdout
    image_bytes = re.search(r"NW05_IMAGE_BYTES=(\d+)", completed.stdout)
    nonzero = re.search(r"NW05_IMAGE_NONZERO_BYTES=(\d+)", completed.stdout)
    image_hash = re.search(r"NW05_IMAGE_FNV64=([0-9a-f]{16})", completed.stdout)
    assert image_bytes is not None
    assert nonzero is not None
    assert image_hash is not None
    assert int(image_bytes.group(1)) == graph_width * graph_height * 16
    assert int(nonzero.group(1)) > 0

    non_aliased = subprocess.run(
        [
            str(baseline),
            "--frames",
            "1",
            "--allow-software-adapter",
            "--force-non-aliased-plan",
            "--emit-image-hash",
        ],
        capture_output=True,
        text=True,
        timeout=180,
        check=False,
    )
    assert non_aliased.returncode == 0, non_aliased.stdout + "\n" + non_aliased.stderr
    non_aliased_hash = re.search(
        r"NW05_IMAGE_FNV64=([0-9a-f]{16})", non_aliased.stdout
    )
    assert non_aliased_hash is not None
    assert non_aliased_hash.group(1) == image_hash.group(1)

    changed_run = subprocess.run(
        [
            str(changed),
            "--frames",
            "1",
            "--allow-software-adapter",
            "--emit-image-hash",
        ],
        capture_output=True,
        text=True,
        timeout=180,
        check=False,
    )
    assert changed_run.returncode == 0, changed_run.stdout + "\n" + changed_run.stderr
    changed_hash = re.search(
        r"NW05_IMAGE_FNV64=([0-9a-f]{16})", changed_run.stdout
    )
    assert changed_hash is not None
    assert changed_hash.group(1) != image_hash.group(1)


def _write_real_pe_runtime_bundle(
    root: Path,
    baseline: Path,
    changed: Path,
    *,
    graph_width: int,
    graph_height: int,
) -> None:
    root.mkdir(parents=True, exist_ok=True)
    baseline_out = root / "baseline.exe"
    changed_out = root / "changed.exe"
    shutil.copy2(baseline, baseline_out)
    shutil.copy2(changed, changed_out)
    metadata = {
        "schema_version": 1,
        "graph_width": graph_width,
        "graph_height": graph_height,
        "baseline_sha256": hashlib.sha256(baseline_out.read_bytes()).hexdigest(),
        "changed_sha256": hashlib.sha256(changed_out.read_bytes()).hexdigest(),
    }
    (root / "runtime.json").write_text(
        json.dumps(metadata, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


def _run_real_pe_runtime_bundle(root: Path) -> None:
    metadata = json.loads((root / "runtime.json").read_text(encoding="utf-8"))
    baseline = root / "baseline.exe"
    changed = root / "changed.exe"
    assert hashlib.sha256(baseline.read_bytes()).hexdigest() == metadata["baseline_sha256"]
    assert hashlib.sha256(changed.read_bytes()).hexdigest() == metadata["changed_sha256"]
    _run_real_pe_runtime_checks(
        baseline,
        changed,
        graph_width=int(metadata["graph_width"]),
        graph_height=int(metadata["graph_height"]),
    )


def test_real_pe_export_is_byte_identical_in_clean_directories(
    tmp_path: Path,
) -> None:
    runtime_input = os.environ.get("NW05_RUNTIME_BUNDLE_INPUT", "")
    if runtime_input:
        assert os.name == "nt"
        _run_real_pe_runtime_bundle(Path(runtime_input))
        from audio_export_validation import validate_runtime
        validate_runtime(Path(runtime_input) / "audio-headless-runtime")
        return

    template_value = os.environ.get("NW05_REAL_PLAYER_TEMPLATE", "")
    if os.name != "nt" or not template_value:
        pytest.skip("real PE export reproducibility runs in Windows CI")
    template = Path(template_value)
    assert template.is_file()
    dxc = shutil.which("dxc") or shutil.which("dxc.exe")
    assert dxc, "pinned DXC must be on PATH for real-PE reproducibility"
    settings = nw05_export.ExportSettings(
        byte_ceiling=64 * 1024 * 1024,
        memory_budget=512 * 1024 * 1024,
        player_template=str(template),
        specialized_build_root=str(tmp_path / "cold-link"),
    )
    first = nw05_export.export_graph(
        PROCEDURAL,
        tmp_path / "clean-a",
        settings=settings,
        dxc_executable=dxc,
    )
    # The second proof must actually compile/link from an empty tree. Keep
    # the path stable so the source/report identity does not depend on scratch.
    shutil.rmtree(Path(settings.specialized_build_root))
    assert not Path(settings.specialized_build_root).exists()
    second = nw05_export.export_graph(
        PROCEDURAL,
        tmp_path / "clean-b",
        settings=settings,
        dxc_executable=dxc,
    )
    assert _hashes(tmp_path / "clean-a") == _hashes(tmp_path / "clean-b")
    common = first.artifacts[nwp.COMMON_PROFILE_ID]
    assert common.executable_bytes is not None
    executable = tmp_path / "clean-a" / common.executable_name
    payload = executable.read_bytes()
    assert payload[:2] == b"MZ"
    pe_offset = int.from_bytes(payload[0x3C:0x40], "little")
    assert payload[pe_offset : pe_offset + 4] == b"PE\x00\x00"
    assert common.executable_bytes == second.artifacts[nwp.COMMON_PROFILE_ID].executable_bytes
    assert first.report["provenance"]["player_template_sha256"] == hashlib.sha256(template.read_bytes()).hexdigest()
    template_bytes = template.read_bytes()
    assert common.executable_bytes[: len(template_bytes)] != template_bytes
    assert common.manifest["dependencies_source"] == "specialized-pe-imports"
    package, manifest_bytes = nw05_export.extract_embedded_package(payload)
    assert package == common.package_bytes
    sealed = nw05_export.MANIFEST_BINDING_RECORD.pack(
        nw05_export.MANIFEST_BINDING_HEAD, nw05_export._manifest_fnv64(manifest_bytes),
        nw05_export.MANIFEST_BINDING_TAIL)
    assert payload.count(sealed) == 1 and nw05_export.MANIFEST_BINDING_PLACEHOLDER not in payload

    optimized = nw05_optimizer.optimize_graph(nw03_compiler.load_graph(PROCEDURAL))
    materialized = optimized.materialize_document()
    graph_width, graph_height = nw05_export._graph_render_dimensions(materialized, optimized)
    thread_group = (max(1, min(1024, graph_width)), 1, 1)
    dispatch_groups = (
        (graph_width + thread_group[0] - 1) // thread_group[0],
        max(1, graph_height),
        1,
    )
    generated, diagnostics = nw03_compiler.lower_to_selective_hlsl(
        materialized,
        fused_roots={record.root_node for record in optimized.fusions if record.accepted},
        thread_group=thread_group,
        dispatch_groups=dispatch_groups,
        image_width=graph_width,
        image_height=graph_height,
    )
    assert not diagnostics
    assert len(generated) == 6
    assert all(shader.unfused for shader in generated)
    expected_hlsl = {shader.hlsl_sha256 for shader in generated}
    manifest_hlsl = {item["hlsl_sha256"] for item in common.manifest.get("shaders", [])}
    assert manifest_hlsl == expected_hlsl
    assert common.manifest["image_oracle_sha256"] == nw05_export._graph_image_oracle_sha256(
        nw03_compiler.load_graph(PROCEDURAL)
    )
    decoded = nwp.decode_package(common.package_bytes)
    manifest_blobs = {item["blob_sha256"] for item in common.manifest.get("shaders", [])}
    assert {hashlib.sha256(shader.blob).hexdigest() for shader in decoded.shaders} == manifest_blobs
    present = [instruction for instruction in decoded.frame if instruction.opcode == "frame.present"]
    assert present
    present_id = present[-1].operands[0].value
    assert any(resource.resource_id == present_id and resource.usage == "uav" for resource in decoded.resources)

    changed_source = PROCEDURAL.read_text(encoding="utf-8").replace(
        "sin(uv.x * 31.0 + time)", "sin(uv.x * 37.0 + time)"
    )
    changed_graph = tmp_path / "changed.nwgraph"
    changed_graph.write_text(changed_source, encoding="utf-8")
    changed_result = nw05_export.export_graph(
        changed_graph,
        tmp_path / "changed",
        settings=settings,
        dxc_executable=dxc,
    )
    changed_common = changed_result.artifacts[nwp.COMMON_PROFILE_ID]
    changed_executable = tmp_path / "changed" / changed_common.executable_name

    runtime_output = os.environ.get("NW05_RUNTIME_BUNDLE_OUTPUT", "")
    if runtime_output:
        _write_real_pe_runtime_bundle(
            Path(runtime_output),
            executable,
            changed_executable,
            graph_width=graph_width,
            graph_height=graph_height,
        )
        return

    _run_real_pe_runtime_checks(
        executable,
        changed_executable,
        graph_width=graph_width,
        graph_height=graph_height,
    )


def test_unused_nw06_runtime_is_absent_from_legacy_real_pe(
    tmp_path: Path,
) -> None:
    template_value = os.environ.get("NW05_REAL_PLAYER_TEMPLATE", "")
    if os.name != "nt" or not template_value:
        pytest.skip("real PE closure validation runs in Windows CI")
    template = Path(template_value)
    assert template.is_file()
    dxc = shutil.which("dxc") or shutil.which("dxc.exe")
    assert dxc, "pinned DXC must be on PATH for real-PE closure validation"
    settings = nw05_export.ExportSettings(
        byte_ceiling=64 * 1024 * 1024,
        memory_budget=512 * 1024 * 1024,
        player_template=str(template),
        specialized_build_root=str(tmp_path / "legacy-link"),
    )
    result = nw05_export.export_graph(
        PROCEDURAL,
        tmp_path / "legacy",
        settings=settings,
        dxc_executable=dxc,
    )
    common = result.artifacts[nwp.COMMON_PROFILE_ID]
    assert common.executable_bytes is not None
    package_bytes, manifest_bytes = nw05_export.extract_embedded_package(
        common.executable_bytes
    )
    raw_size = (
        len(common.executable_bytes)
        - len(package_bytes)
        - len(manifest_bytes)
        - nw05_export.EMBED_FOOTER_SIZE
    )
    legacy_pe = common.executable_bytes[:raw_size]
    # These strings belong to optional NW-06 runtime implementations and must
    # disappear completely from an unchanged NW-05 specialization.
    runtime_markers = (
        b"CreateGraphicsPipelineState failed for offline DXIL",
        b"CreateCommandSignature(DRAW_INDEXED) failed",
        b"initialization root signature was not created",
        b"initialization descriptor target has no descriptor",
        b"nw06.params.",
    )
    for marker in runtime_markers:
        assert marker not in legacy_pe

    # Pass-family names are part of the immutable .nwp v1 parser/validator,
    # which is deliberately linked into every generated player. Their presence
    # is package-contract metadata, not evidence that the NW-06 runtime path
    # survived specialization.
    parser_contract_markers = (
        b"compute.nw06.",
        b"graphics.nw06.",
    )
    for marker in parser_contract_markers:
        assert marker in legacy_pe

    enabled_manifest = json.loads(json.dumps(common.manifest))
    retained = dict(enabled_manifest.get("retained", {}))
    runtime = set(retained.get("runtime_implementations", []))
    runtime.update(
        {
            "player.nw06.gpu-initialization",
            "player.nw06.indexed-instanced-indirect",
        }
    )
    retained["runtime_implementations"] = sorted(runtime)
    enabled_manifest["retained"] = retained
    nw05_export._refresh_manifest_sha256(enabled_manifest)
    enabled_source = nw05_export.generate_player_source(
        package_sha256=hashlib.sha256(common.package_bytes).hexdigest(),
        manifest_sha256=enabled_manifest["manifest_sha256"],
        manifest=enabled_manifest,
        memory_budget_bytes=settings.memory_budget,
    )
    enabled_pe = nw05_export._build_specialized_player(
        template,
        enabled_source,
        enabled_manifest,
        nwp.COMMON_PROFILE_ID,
        build_root_override=Path(settings.specialized_build_root),
    )
    for marker in runtime_markers:
        assert marker in enabled_pe
    for marker in parser_contract_markers:
        assert marker in enabled_pe
    assert len(legacy_pe) < len(enabled_pe)
    assert nw05_export._pe_runtime_dependencies(legacy_pe) == (
        nw05_export._pe_runtime_dependencies(enabled_pe)
    )

def test_nw12_real_audio_and_silent_export_closure(tmp_path):
    # This file is explicitly executed by the mandatory Windows build-only
    # CI step with NW05_REAL_PLAYER_TEMPLATE and the pinned DXC on PATH.
    template_value = os.environ.get("NW05_REAL_PLAYER_TEMPLATE", "")
    if os.name != "nt" or not template_value:
        pytest.skip("real audio PE validation runs in Windows build gate")
    from audio_export_validation import validate
    dxc = shutil.which("dxc") or shutil.which("dxc.exe")
    assert dxc
    report = validate(Path(template_value), dxc, tmp_path / "audio-link")
    output = os.environ.get("NW05_RUNTIME_BUNDLE_OUTPUT")
    if output:
        destination = Path(output) / "audio-closure.json"
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n",
                               encoding="utf-8")
        shutil.copytree(tmp_path / "audio-link/headless-runtime", Path(output) / "audio-headless-runtime")
        physical_inputs = Path(output) / "audio-physical-inputs"
        shutil.copytree(tmp_path / "audio-link/physical-inputs", physical_inputs)
        shutil.copy2(destination, physical_inputs / "audio-closure.json")
    assert report["independent_rebuilds"] == {"silent": True, "audio": True}
