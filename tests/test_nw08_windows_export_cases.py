"""Coverage and independent decoded predicates for the ordinary Windows pair.

Portable dev containers below test rejection logic, never Windows qualification.
"""
from __future__ import annotations

from dataclasses import replace
from pathlib import Path
import struct
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import nw03_compiler as compiler
import nw05_optimizer as optimizer
import nw06_export as raster
import nw08_windows_integration as integration
import nwp_package as nwp


def test_bounded_preview_projects_only_raster_settings(tmp_path):
    from nw06_raster import effective_render_extent
    source = integration.editor.NW07_PROOF_GRAPH
    original = source.read_bytes()
    projected = integration._stage_hosted_preview(tmp_path)
    before = compiler.load_graph(source)
    after = compiler.load_graph(projected)
    assert source.read_bytes() == original
    assert effective_render_extent(before) == (1920, 1080)
    assert effective_render_extent(after) == integration.HOSTED_PREVIEW_EXTENT == (320, 180)
    expected = dict(before.settings)
    restored = projected.read_text(encoding="utf-8")
    for prefix in ("nw06", "nw07"):
        for axis, old, value in zip(("width", "height"), (1920, 1080), (320, 180), strict=True):
            expected[f"{prefix}_output_{axis}"] = str(value)
            restored = restored.replace(f"setting {prefix}_output_{axis} {value}\n", f"setting {prefix}_output_{axis} {old}\n")
    assert after.settings == expected
    assert restored == source.read_text(encoding="utf-8")
    assert integration.HOSTED_PREVIEW_TICKS == (0, 959_999)
    from types import SimpleNamespace
    integration._require_preview_extent(SimpleNamespace(width=320, height=180), True)
    with pytest.raises(ValueError, match="selected raster"):
        integration._require_preview_extent(SimpleNamespace(width=1920, height=1080), True)


def passed(name):
    return {"name": name, "status": "passed", "detail": {}}


@pytest.mark.parametrize("cases", [
    {}, {"nw07": passed("nw07")},
    {"nw07": passed("nw07"), "nw06": {"name": "nw06", "status": "failed"}},
    {"nw07": passed("nw07"), "nw06": {"name": "nw06", "status": "pending_unverified"}},
    {"nw07": passed("nw07"), "other": passed("other")},
])
def test_ordinary_export_check_rejects_missing_or_unsuccessful_nw06(cases):
    result = integration._export_equivalence_result(cases)
    assert result["name"] == "gui_cli_export_equivalence"
    assert result["status"] == "failed"
    assert result["detail"]["required_cases"] == ["nw06", "nw07"]


def test_ordinary_export_requires_both_cases_and_records_added_work():
    result = integration._export_equivalence_result({"nw07": passed("nw07"), "nw06": passed("nw06")})
    assert result["status"] == "passed"
    assert result["detail"]["scope"] == "ordinary-nw07-and-nw06"
    assert result["detail"]["ordinary_export_count"] == 4


def test_private_trial_keeps_its_single_child_and_explicit_legacy_scope(monkeypatch, tmp_path):
    callback = object()
    observed = []
    def legacy(work, template, dxc, **kwargs):
        observed.append((work, template, dxc, kwargs))
        return passed("nw07")
    monkeypatch.setattr(integration, "_export_pair", legacy)
    monkeypatch.setattr(integration, "_nw06_export_case", lambda *a, **k: pytest.fail("private lease expanded"))
    result = integration._export_equivalence(tmp_path, "template", "dxc", launch_cli=callback)
    assert result["status"] == "passed"
    assert len(observed) == 1 and observed[0][3]["launch_cli"] is callback
    assert result["detail"]["scope"] == "legacy-private-helper-trial"
    assert result["detail"]["nw06_qualification"] == "outside-private-trial-lease"
    assert result["detail"]["required_cases"] == ["nw07"]
    assert result["detail"]["ordinary_export_count"] == 2


def test_ordinary_runner_executes_new_case_and_propagates_its_failure(monkeypatch, tmp_path):
    observed = []
    monkeypatch.setattr(integration, "_export_pair", lambda *a, **k: passed("nw07"))
    def fail(work, template, dxc, **kwargs):
        observed.append(work)
        raise ValueError("decoded output still 256x256")
    monkeypatch.setattr(integration, "_nw06_export_case", fail)
    result = integration._export_equivalence(tmp_path, "template", "dxc")
    assert observed == [tmp_path / "nw06"]
    assert result["status"] == "failed"
    assert "256x256" in result["detail"]["cases"]["nw06"]["detail"]["reason"]
    assert result["detail"]["cases"]["nw07"]["status"] == "passed"


def test_new_affirmative_case_refuses_test_artifacts(tmp_path):
    result = integration._nw06_export_case(tmp_path, "unused", "unused", allow_test_payloads=True)
    assert result["status"] == "failed"
    assert "genuine pinned Windows" in result["detail"]["reason"]


@pytest.fixture(scope="module")
def structural_package(tmp_path_factory):
    source = (ROOT / "fixtures/nw06/procedural_scene.nwgraph").read_text()
    source = source.replace("nw06_output_width 256", "nw06_output_width 320")
    source = source.replace("nw06_output_height 256", "nw06_output_height 180")
    source = source.replace("nw06_frame_step_numerator 800", "nw06_frame_step_numerator 8008")
    source = source.replace("nw06_frame_step_denominator 1", "nw06_frame_step_denominator 10")
    document, diagnostics = compiler.parse_graph_text(source)
    assert document and not diagnostics
    data, _, _ = raster.compile_profile_package(optimizer.optimize_graph(document), document,
        tmp_path_factory.mktemp("nw06-decoder") / "dev.nwp", dxc_executable=None, optimization="O2",
        allow_unpinned_dxc=False, allow_test_payloads=True, width=320, height=180)
    return nwp.decode_package(data, allow_dev=True)


def test_decoded_contract_distinguishes_material_output_and_cadence(structural_package):
    result = integration._nw06_decoded_contract(structural_package, {"frames_in_flight": 2})
    assert result["output_extent"] == [320, 180]
    assert result["material_extent"] == [256, 256]
    assert result["parameters"]["nw06.timeline.frame_step_numerator"] == 8008
    assert result["parameters"]["nw06.timeline.frame_step_denominator"] == 10
    assert len(result["shaders"]) == 9


@pytest.mark.parametrize("defect", ["output", "texture", "bloom", "format", "cadence", "shader", "draw", "draw_binding", "present", "frames"])
def test_decoded_contract_rejects_independent_artifact_defects(structural_package, defect):
    package = structural_package
    schedule = {"frames_in_flight": 2}
    if defect in {"output", "texture", "bloom"}:
        package = replace(package, resources=[replace(row, size_bytes=row.size_bytes + 4)
                           if row.name == defect else row for row in package.resources])
    elif defect == "format":
        package = replace(package, resources=[replace(row, format="DXGI_FORMAT_R32_UINT")
                           if row.name == "texture" else row for row in package.resources])
    elif defect == "cadence":
        package = replace(package, parameters=[replace(row, value=struct.pack("<I", 800))
                           if row.name == "nw06.timeline.frame_step_numerator" else row for row in package.parameters])
    elif defect == "shader":
        package = replace(package, shaders=package.shaders[:-1])
    elif defect in {"draw", "present"}:
        removed = "frame.execute_indirect" if defect == "draw" else "frame.present"
        package = replace(package, frame=[row for row in package.frame if row.opcode != removed])
    elif defect == "draw_binding":
        package = replace(package, frame=[replace(row, operands=(nwp.InstructionOperand("resource_ref", 19), row.operands[1]))
                           if row.opcode == "frame.execute_indirect" else row for row in package.frame])
    else:
        schedule["frames_in_flight"] = 3
    with pytest.raises(ValueError, match="NW06 saved-source export"):
        integration._nw06_decoded_contract(package, schedule)


def test_reencoded_swapped_post_shader_identifiers_are_rejected(structural_package):
    package = replace(structural_package, shaders=[
        replace(row, shader_id={8: 9, 9: 8}.get(row.shader_id, row.shader_id))
        for row in structural_package.shaders])
    # This is a valid, freshly encoded container. Its unchanged dispatch IDs
    # now select the wrong actual decoded entry points.
    decoded = nwp.decode_package(nwp.encode_package(package), allow_dev=True)
    with pytest.raises(ValueError, match="dispatch work or shader binding"):
        integration._nw06_decoded_contract(decoded, {"frames_in_flight": 2})


@pytest.mark.parametrize("phase,index", [("initialization", index) for index in range(5)] + [("frame", 0), ("frame", 1)])
def test_reencoded_incomplete_or_excess_dispatch_work_is_rejected(structural_package, phase, index):
    rows = list(getattr(structural_package, phase))
    opcode = "init.dispatch" if phase == "initialization" else "frame.dispatch"
    position = [number for number, row in enumerate(rows) if row.opcode == opcode][index]
    operands = list(rows[position].operands)
    operands[0] = replace(operands[0], value=1 if operands[0].value != 1 else 2)
    rows[position] = replace(rows[position], operands=tuple(operands))
    package = replace(structural_package, **{phase: rows})
    decoded = nwp.decode_package(nwp.encode_package(package), allow_dev=True)
    with pytest.raises(ValueError, match="dispatch work or shader binding"):
        integration._nw06_decoded_contract(decoded, {"frames_in_flight": 2})


def test_reencoded_consistent_shader_renumbering_keeps_actual_entry_bindings(structural_package):
    def instructions(rows):
        return [replace(row, operands=tuple(replace(operand, value=operand.value + 100)
                    if operand.type == "shader_ref" else operand for operand in row.operands)) for row in rows]
    package = replace(structural_package,
        shaders=[replace(row, shader_id=row.shader_id + 100) for row in structural_package.shaders],
        initialization=instructions(structural_package.initialization), frame=instructions(structural_package.frame))
    decoded = nwp.decode_package(nwp.encode_package(package), allow_dev=True)
    result = integration._nw06_decoded_contract(decoded, {"frames_in_flight": 2})
    assert [(row["entry_point"], row["shader_id"], row["groups"]) for row in result["frame_dispatches"]] == [
        ("BloomCS", 108, (20, 12, 1)), ("TonemapCS", 109, (40, 23, 1))]
    assert result["initialization_dispatch_bindings"][0]["groups"] == (1024, 1, 1)
    assert result["graphics_pipeline"]["vertex"]["shader_id"] == 106
    assert result["graphics_pipeline"]["pixel"]["shader_id"] == 107
