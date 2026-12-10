"""Real source identity and bounded raster consumers; no native/GPU claim."""
from __future__ import annotations

import copy
import json
import os
from pathlib import Path
import struct
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import nw03_compiler as compiler
import nw05_export as export
import nw05_optimizer as optimizer
import nw06_export as raster
import nw08_editor as editor
import nwp_package as nwp
import schema_validator

SOURCE = ROOT / "fixtures/nw06/procedural_scene.nwgraph"


@pytest.fixture(autouse=True)
def no_test_identity(monkeypatch):
    monkeypatch.delenv("NODEWERK_NW03_TEST_DIGEST", raising=False)


@pytest.fixture
def native_helper():
    executable = compiler._ensure_nw02_digest_binary()
    if executable is None:
        if compiler._nw02_digest_compiler() is None:
            pytest.skip("real canonical source tests require a C++20 compiler")
        pytest.fail("the real NW-02 helper did not build")
    with compiler._verified_nw02_executable(executable.resolve(), executable.parent.resolve()):
        yield executable


def document(text=None):
    result, diagnostics = compiler.parse_graph_text(text or SOURCE.read_text())
    assert result is not None and not diagnostics, diagnostics
    return result


def changed(**settings):
    lines = SOURCE.read_text().splitlines()
    for name, value in settings.items():
        lines = [line for line in lines if not line.startswith(f"setting {name} ")]
        if value is not None:
            lines.insert(2, f"setting {name} {value}")
    return "\n".join(lines) + "\n"


def native(executable, command, path):
    return subprocess.run([str(executable), command, str(path)], capture_output=True,
                          text=True, check=False, timeout=30)


def test_real_helper_roundtrip_json_and_old_absent_goldens(native_helper, tmp_path):
    original = document()
    # Baseline native canonical/migrate emission re-normalizes arbitrary unit
    # directions by ULPs. Isolate the six integer fields with an exact unit-axis
    # diagnostic, not a production replacement. The unmodified stock graph's
    # actual Studio save/reopen is checked separately below.
    unit_source = tmp_path / "unit-direction.nwgraph"
    unit_source.write_text(SOURCE.read_text().replace("param direction -0.4 -1 -0.3", "param direction 0 -1 0"))
    digest = compiler.load_graph(unit_source).semantic_digest()
    for command in ("canonical", "migrate"):
        canonical = native(native_helper, command, unit_source)
        assert canonical.returncode == 0, canonical.stdout
        saved = tmp_path / f"{command}.nwgraph"
        saved.write_text(canonical.stdout)
        assert native(native_helper, "digest", saved).stdout.strip() == digest
    exported = native(native_helper, "export-json", SOURCE)
    assert exported.returncode == 0
    payload = json.loads(exported.stdout)
    assert {name: payload["compiler_settings"][name] for name in compiler.NW06_SETTING_BOUNDS} == {
        name: int(original.settings[name]) for name in compiler.NW06_SETTING_BOUNDS}
    schema = json.loads((ROOT / "schemas/nwgraph-v1.schema.json").read_text())
    schema_validator.validate_instance(payload, schema)
    for missing_axis in ("nw06_output_width", "nw06_output_height"):
        incomplete = copy.deepcopy(payload)
        del incomplete["compiler_settings"][missing_axis]
        with pytest.raises(schema_validator.SchemaValidationError, match=missing_axis):
            schema_validator.validate_instance(incomplete, schema)
    legacy = document(changed(**{name: None for name in compiler.NW06_SETTING_BOUNDS}))
    assert legacy.semantic_digest() == "sha256:v1:c19a2092d5b9aa39ca5c2804f3953d1e0131160c3a9a89757f3972ba427d3bf8"
    golden = subprocess.check_output([str(native_helper), "field-digest"], text=True)
    assert json.loads(golden) == json.loads((ROOT / "fixtures/graphs/golden-field-digests.json").read_text())


@pytest.mark.parametrize("name,value", [
    ("nw06_ticks_per_second", "48000.5"), ("nw06_ticks_per_second", "48001"),
    ("nw06_output_width", "1"), ("nw06_output_height", "8193"),
    ("nw06_frames_in_flight", "1"), ("nw06_frames_in_flight", "3"),
    ("nw06_frame_step_numerator", "800.5"), ("nw06_frame_step_numerator", "+800"),
    ("nw06_frame_step_numerator", "-800"), ("nw06_frame_step_numerator", "٨٠٠"),
    ("nw06_frame_step_numerator", "4294967296"), ("nw06_frame_step_numerator", "0"),
    ("nw06_frame_step_denominator", "0"), ("nw06_frame_step_denominator", "4294967296"),
])
def test_each_bad_occurrence_survives_a_valid_duplicate(native_helper, tmp_path, name, value):
    valid = document().settings[name]
    raw = SOURCE.read_text().replace(f"setting {name} {valid}",
                                     f"setting {name} {value}\nsetting {name} {valid}")
    expected_line = next(i for i, line in enumerate(raw.splitlines(), 1) if line == f"setting {name} {value}")
    parsed, diagnostics = compiler.parse_graph_text(raw)
    assert parsed is None
    assert any(row["code"] == "invalid_compiler_setting" and row["source"]["line"] == expected_line
               for row in diagnostics)
    path = tmp_path / "bad.nwgraph"
    path.write_text(raw)
    result = native(native_helper, "validate", path)
    assert result.returncode == 1
    assert any(row["code"] == "invalid_compiler_setting" and row["line"] == expected_line
               for row in json.loads(result.stdout)["diagnostics"])


def test_pair_and_unknown_namespace_remain_closed(native_helper, tmp_path):
    parsed, diagnostics = compiler.parse_graph_text(changed(nw06_output_height=None))
    assert parsed is None and "together" in diagnostics[0]["message"]
    path = tmp_path / "unknown.nwgraph"
    path.write_text(SOURCE.read_text() + "setting nw06_future_option 1\n")
    result = native(native_helper, "validate", path)
    assert result.returncode == 1
    assert "unknown compiler setting 'nw06_future_option'" in result.stdout


def test_leading_zeros_and_valid_last_duplicate_match_each_identity(native_helper):
    plain = document(changed(nw06_frame_step_numerator="800"))
    zeros = document(changed(nw06_frame_step_numerator="000800"))
    duplicate = document(changed(nw06_frame_step_numerator="801") + "setting nw06_frame_step_numerator 0800\n")
    for candidate in (zeros, duplicate):
        assert candidate.settings["nw06_frame_step_numerator"] == "800"
        assert candidate.semantic_digest() == plain.semantic_digest()
        assert optimizer.optimize_graph(candidate).ir_sha256() == optimizer.optimize_graph(plain).ir_sha256()
        assert optimizer.optimize_graph(candidate).materialized_semantic_digest() == optimizer.optimize_graph(plain).materialized_semantic_digest()
    assert plain.source_text != zeros.source_text
    programmatic = copy.deepcopy(plain)
    programmatic.settings["nw06_frame_step_numerator"] = "000800"
    assert optimizer.optimize_graph(programmatic).ir_sha256() == optimizer.optimize_graph(plain).ir_sha256()


@pytest.mark.parametrize("key,value", [
    ("nw06_frame_step_numerator", '8"00"'),
    ("nw06_frame_step_numerator", r'"\x38\x30\x30"'),
    (r'"nw06_frame_step_\x6eumerator"', '"0800"'),
    ('nw06_frame_step_"numerator"', '800'),
])
def test_native_decoded_setting_tokens_have_equal_source_and_ir_identity(native_helper, key, value):
    plain = document()
    raw = SOURCE.read_text().replace("setting nw06_frame_step_numerator 800", f"setting {key} {value}")
    candidate = document(raw)
    assert candidate.settings["nw06_frame_step_numerator"] == "800"
    assert candidate.semantic_digest() == plain.semantic_digest()
    assert optimizer.optimize_graph(candidate).ir_sha256() == optimizer.optimize_graph(plain).ir_sha256()


@pytest.mark.parametrize("bad_directive", [
    'setting nw06_frame_step_numerator "800',
    'setting "nw06_frame_step_numerator 800',
    'setting nw06_frame_step_"numerator 800',
])
def test_unterminated_nw06_quote_fails_even_before_a_valid_duplicate(native_helper, tmp_path, bad_directive):
    raw = SOURCE.read_text().replace("setting nw06_frame_step_numerator 800",
        bad_directive + '\nsetting nw06_frame_step_numerator 800')
    candidate, diagnostics = compiler.parse_graph_text(raw)
    assert candidate is None
    assert diagnostics[0]["code"] == "parse_error" and diagnostics[0]["source"]["line"] == 17
    path = tmp_path / "unterminated.nwgraph"
    path.write_text(raw)
    assert native(native_helper, "validate", path).returncode == 1


@pytest.mark.parametrize("bad_directive", [
    "setting\u00a0nw06_frame_step_numerator 800",
    "setting nw06_frame_step_numerator\u00a0800",
    "setting nw06_frame_step_numerator\u00a0 800",
    "setting nw06_frame_step_numerator 800\u00a0",
])
def test_non_ascii_separator_is_not_a_native_nw06_directive(native_helper, tmp_path, bad_directive):
    raw = SOURCE.read_text().replace("setting nw06_frame_step_numerator 800",
        bad_directive + "\nsetting nw06_frame_step_numerator 800")
    parsed, diagnostics = compiler.parse_graph_text(raw)
    assert parsed is None and diagnostics[0]["source"]["line"] == 17
    path = tmp_path / "non-ascii-separator.nwgraph"
    path.write_text(raw)
    assert native(native_helper, "validate", path).returncode == 1


@pytest.mark.parametrize("separator", ["\v", "\f", "\r"], ids=["vertical-tab", "form-feed", "carriage-return"])
def test_native_inline_ascii_whitespace_is_not_a_new_physical_line(native_helper, tmp_path, separator):
    raw = SOURCE.read_text().replace("nw06_frame_step_numerator 800", "nw06_frame_step_numerator" + separator + "800")
    source = document(raw)
    assert source.semantic_digest() == document().semantic_digest()
    assert optimizer.optimize_graph(source).ir_sha256() == optimizer.optimize_graph(document()).ir_sha256()
    path = tmp_path / "inline-whitespace.nwgraph"
    path.write_bytes(raw.encode("utf-8"))
    assert native(native_helper, "digest", path).stdout.strip() == source.semantic_digest()


@pytest.mark.parametrize("boundary", ["\x1c", "\x1d", "\x1e", "\x85", "\u2028", "\u2029"],
                         ids=["file-separator", "group-separator", "record-separator", "next-line", "line-separator", "paragraph-separator"])
def test_splitlines_only_boundaries_cannot_truncate_a_setting_value(native_helper, tmp_path, boundary):
    raw = SOURCE.read_text().replace("nw06_frame_step_numerator 800", "nw06_frame_step_numerator 800" + boundary + "#ignored")
    parsed, diagnostics = compiler.parse_graph_text(raw)
    assert parsed is None and diagnostics[0]["source"]["line"] == 17
    path = tmp_path / "invalid-boundary.nwgraph"
    path.write_bytes(raw.encode("utf-8"))
    result = native(native_helper, "validate", path)
    assert result.returncode == 1
    assert any(row["line"] == 17 for row in json.loads(result.stdout)["diagnostics"])


def test_physical_comment_cannot_introduce_a_new_setting(native_helper, tmp_path):
    raw = SOURCE.read_text() + "# comment\u2028setting nw06_frame_step_numerator 900\n"
    source = document(raw)
    assert source.settings["nw06_frame_step_numerator"] == "800"
    assert source.semantic_digest() == document().semantic_digest()
    path = tmp_path / "comment.nwgraph"
    path.write_bytes(raw.encode("utf-8"))
    result = subprocess.run([sys.executable, str(ROOT / "tools/nodewerkc.py"), "validate", str(path), "--json"],
                            capture_output=True, text=True, check=False, timeout=60)
    assert result.returncode == 0, result.stdout
    assert json.loads(result.stdout)["semantic_digest"] == native(native_helper, "digest", path).stdout.strip()


def test_source_writer_cannot_infer_a_recipe_declaration_inside_a_physical_comment(native_helper):
    raw = SOURCE.read_text().replace(
        "node texture nw.texture.noise2d@1.0.0 frequency=initialization",
        "node texture nw.texture.noise2d@1.0.0 frequency=initialization residency=cpu")
    raw += "# comment\u2028node texture nw.texture.noise2d@1.0.0 frequency=initialization\n"
    source = document(raw)
    source.settings["nw06_frame_step_numerator"] = "900"
    emitted = compiler.emit_semantic_graph_text(source)
    declaration = next(line for line in emitted.split("\n") if line.startswith("node texture "))
    assert "residency=cpu" in declaration
    assert editor.semantic_digest_status(source).provenance == "nw02-rejected"


def test_setting_diagnostics_count_only_physical_lf_lines(native_helper, tmp_path):
    raw = SOURCE.read_text().replace("nw06_frames_in_flight 2", "nw06_frames_in_flight\v2")
    raw = raw.replace("nw06_frame_step_numerator 800", "nw06_frame_step_numerator 0")
    parsed, diagnostics = compiler.parse_graph_text(raw)
    assert parsed is None and diagnostics[0]["source"]["line"] == 17
    path = tmp_path / "physical-lines.nwgraph"
    path.write_bytes(raw.encode("utf-8"))
    result = native(native_helper, "validate", path)
    assert result.returncode == 1
    assert any(row["line"] == 17 for row in json.loads(result.stdout)["diagnostics"])


@pytest.mark.parametrize("framing", ["lf", "crlf", "lone-cr", "unicode-join"])
def test_public_validate_and_native_read_the_same_physical_source_bytes(native_helper, tmp_path, framing):
    raw = SOURCE.read_text()
    if framing == "crlf":
        raw = raw.replace("\n", "\r\n")
    elif framing == "lone-cr":
        raw = raw.replace("\nsetting nw06_frame_step_denominator 1", "\rsetting nw06_frame_step_denominator 1")
    elif framing == "unicode-join":
        raw = raw.replace("\nsetting nw06_frame_step_denominator 1", "\u2028setting nw06_frame_step_denominator 1")
    path = tmp_path / "framing.nwgraph"
    path.write_bytes(raw.encode("utf-8"))
    native_result = native(native_helper, "digest", path)
    result = subprocess.run([sys.executable, str(ROOT / "tools/nodewerkc.py"), "validate", str(path), "--json"],
                            capture_output=True, text=True, check=False, timeout=60)
    payload = json.loads(result.stdout)
    if framing in {"lone-cr", "unicode-join"}:
        assert native_result.returncode == result.returncode == 1
        assert payload["valid"] is False and not payload["semantic_digest"]
    else:
        assert native_result.returncode == result.returncode == 0, result.stdout
        assert payload["valid"] is True
        assert payload["semantic_digest"] == native_result.stdout.strip()


@pytest.mark.parametrize("numerator,denominator", [(1, 4294967295), (4294967295, 1), (8008, 10), (800, 2), (400, 1)])
def test_exact_rational_reaches_decoded_package(native_helper, tmp_path, numerator, denominator):
    source = document(changed(nw06_frame_step_numerator=numerator, nw06_frame_step_denominator=denominator))
    assert source.semantic_digest()
    # Explicit dev containers exercise serialization only. The affirmative
    # release pair is a different, genuine Windows integration operation.
    data, _, _ = raster.compile_profile_package(optimizer.optimize_graph(source), source, tmp_path / "structural.nwp",
        dxc_executable=None, optimization="O2", allow_unpinned_dxc=False, allow_test_payloads=True, width=2, height=2)
    package = nwp.decode_package(data, allow_dev=True)
    values = {row.name: struct.unpack("<I", row.value)[0] for row in package.parameters
              if row.name.startswith("nw06.timeline.")}
    assert values["nw06.timeline.frame_step_numerator"] == numerator
    assert values["nw06.timeline.frame_step_denominator"] == denominator
    assert values["nw06.timeline.ticks_per_second"] == 48000


def test_reduced_rationals_remain_distinct_authored_values(native_helper):
    a = document(changed(nw06_frame_step_numerator=800, nw06_frame_step_denominator=2))
    b = document(changed(nw06_frame_step_numerator=400, nw06_frame_step_denominator=1))
    assert a.semantic_digest() != b.semantic_digest()
    assert optimizer.optimize_graph(a).ir_sha256() != optimizer.optimize_graph(b).ir_sha256()


def test_actual_raster_resolution_precedence_and_unrelated_path():
    authored = document(changed(nw06_output_width=320, nw06_output_height=180))
    assert export._graph_render_dimensions(authored, optimizer.optimize_graph(authored)) == (320, 180)
    assert authored.nodes["texture"].params["width"] == ["256"]
    authored.settings.update(nw07_output_width="1920", nw07_output_height="1080")
    assert export._graph_render_dimensions(authored, optimizer.optimize_graph(authored)) == (1920, 1080)
    del authored.settings["nw07_output_height"]
    assert export._graph_render_dimensions(authored, optimizer.optimize_graph(authored)) == (1920, 1080)
    del authored.settings["nw07_output_width"]
    assert export._graph_render_dimensions(authored, optimizer.optimize_graph(authored)) == (320, 180)
    fallback = document(changed(nw06_output_width=None, nw06_output_height=None))
    assert export._graph_render_dimensions(fallback, optimizer.optimize_graph(fallback)) == (256, 256)
    other = compiler.load_graph(ROOT / "fixtures/nw08/shader_edit_probe.nwgraph")
    before = export._graph_render_dimensions(other, optimizer.optimize_graph(other))
    other.settings.update(nw06_output_width="320", nw06_output_height="180")
    assert export._graph_render_dimensions(other, optimizer.optimize_graph(other)) == before


def test_native_nw07_width_override_preserves_absent_axis_and_roundtrips(native_helper,tmp_path):
    raw=changed(nw07_output_width=384).replace("param direction -0.4 -1 -0.3", "param direction 0 -1 0")
    source=tmp_path/"presentation.nwgraph";source.write_text(raw,encoding="utf-8")
    authored=compiler.load_graph(source);identity=authored.semantic_identity()
    assert not identity.is_test
    assert export._graph_render_dimensions(authored,optimizer.optimize_graph(authored))==(384,1080)
    payload=json.loads(native(native_helper,"export-json",source).stdout)
    assert payload["compiler_settings"]["nw07_output_width"]==384
    assert "nw07_output_height" not in payload["compiler_settings"]
    schema_validator.validate_instance(payload,json.loads((ROOT/"schemas/nwgraph-v1.schema.json").read_text()))
    for command in ("canonical","migrate"):
        result=native(native_helper,command,source)
        assert result.returncode==0,result.stdout
        saved=tmp_path/(command+".nwgraph");saved.write_text(result.stdout,encoding="utf-8")
        reopened=json.loads(native(native_helper,"export-json",saved).stdout)["compiler_settings"]
        assert reopened["nw07_output_width"]==384 and "nw07_output_height" not in reopened
        assert native(native_helper,"digest",saved).stdout.strip()==identity.digest


@pytest.mark.parametrize("axis", [1, 8193, 320.0, True])
def test_direct_raster_bound_precedes_compiler_and_output(tmp_path, axis):
    source = document()
    destination = tmp_path / "unpublished" / "bad.nwp"
    with pytest.raises(compiler.CompilerError, match="effective raster width"):
        raster.compile_profile_package(optimizer.optimize_graph(source), source, destination,
            dxc_executable=None, optimization="O2", allow_unpinned_dxc=False, allow_test_payloads=False,
            width=axis, height=180)
    assert not destination.parent.exists()


@pytest.mark.parametrize("key,value", [("nw06_frame_step_numerator", "4294967296"),
                                       ("nw06_ticks_per_second", "48000.5"),
                                       ("nw06_frames_in_flight", "3")])
def test_programmatic_settings_fail_before_optimizer_or_direct_compile(tmp_path, key, value):
    source = document()
    valid_ir = optimizer.optimize_graph(source)
    source.settings[key] = value
    with pytest.raises(compiler.CompilerError, match=key):
        optimizer.optimize_graph(source)
    destination = tmp_path / "unpublished" / "bad.nwp"
    with pytest.raises(compiler.CompilerError, match=key):
        raster.compile_profile_package(valid_ir, source, destination, dxc_executable=None, optimization="O2",
            allow_unpinned_dxc=False, allow_test_payloads=False, width=320, height=180)
    assert not destination.parent.exists()


@pytest.mark.parametrize("frames", [1, 3])
def test_contradictory_outer_frame_count_fails_before_output(tmp_path, frames):
    destination = tmp_path / "unpublished"
    with pytest.raises(export.ExportError, match="two frames"):
        export.export_graph(SOURCE, destination, settings=export.ExportSettings(frames_in_flight=frames))
    assert not destination.exists()


def test_studio_roundtrip_exact_time_and_generic_default(native_helper, tmp_path):
    raw = changed(nw06_output_width=320, nw06_output_height=180,
                  nw06_frame_step_numerator=8008, nw06_frame_step_denominator=10)
    session = editor.GraphEditorSession.from_text(raw)
    source = session.save(tmp_path / "saved.nwgraph")
    reopened = editor.GraphEditorSession.open(source)
    assert reopened.semantic_digest == session.semantic_digest
    assert reopened.semantic_digest_canonical
    reopened.set_timeline_tick(48000)
    assert reopened.timeline_state().frame_index == (48000 * 10) // 8008
    omitted = editor.GraphEditorSession.from_text(changed(nw06_frame_step_numerator=None, nw06_frame_step_denominator=None))
    omitted.set_timeline_tick(1234)
    assert omitted.timeline_state().frame_index == 1234
    generic = editor.GraphEditorSession.open(ROOT / "fixtures/nw08/shader_edit_probe.nwgraph")
    generic.set_timeline_tick(1600)
    assert generic.timeline_state().frame_index == 2
    gbuffer = editor.GraphEditorSession.open(ROOT / "fixtures/graphs/valid_typed_pipeline.nwgraph")
    assert not raster.uses_nw06(optimizer.optimize_graph(gbuffer.document))
    gbuffer.set_timeline_tick(800)
    assert gbuffer.timeline_state().frame_index == 1


def test_stock_save_keeps_canonical_identity_and_legacy_ir(native_helper, tmp_path):
    session = editor.GraphEditorSession.open(SOURCE)
    original_digest = session.semantic_digest
    original_ir = optimizer.optimize_graph(session.document).ir_sha256()
    saved = session.save(tmp_path / "stock.nwgraph")
    reopened = editor.GraphEditorSession.open(saved)
    assert session.semantic_digest == reopened.semantic_digest == original_digest
    assert reopened.semantic_digest_canonical
    assert optimizer.optimize_graph(reopened.document).ir_sha256() == original_ir
    assert reopened.document.nodes["texture"].residency == "cpu"
    assert "residency=" not in next(line for line in saved.read_text().splitlines() if line.startswith("node texture "))
    explicit = copy.deepcopy(session.document)
    explicit.nodes["texture"].residency = "logical"
    assert "residency=logical" in next(line for line in editor.emit_graph_text(explicit).splitlines() if line.startswith("node texture "))
    nw07 = compiler.load_graph(ROOT / "fixtures/nw07/production_loop.nwgraph")
    assert optimizer.optimize_graph(nw07).ir_sha256() == "sha256:v1:7730a136626803644ddb25d9c0bfad67ac6cad8f2911abbbb5929e69dcab5e2f"
    assert optimizer.optimize_graph(nw07).materialized_semantic_digest() == "sha256:v1:8f8178ced08cc04a6138d55ae4c87d42d0a6dda77588c0ff8111a0676ac6834d"
    absent = document(changed(**{name: None for name in compiler.NW06_SETTING_BOUNDS}))
    assert optimizer.optimize_graph(absent).ir_sha256() == "sha256:v1:b5733f068a2a9540821c9d0507f33e772ca9bef2e66c8c5bc5e184707c4e8767"
    assert optimizer.optimize_graph(absent).materialized_semantic_digest() == "sha256:v1:c27d32a8fcd991ec3a5aa95116f8ec2f09df94c96b3d10013dc869b2884bbd90"


def test_programmatic_model_binds_canonical_input_instead_of_stale_source(native_helper, tmp_path):
    source = document()
    original = source.semantic_digest()
    source.settings["nw06_frame_step_numerator"] = "900"
    assert "nw06_frame_step_numerator 800" in source.source_text
    session = editor.GraphEditorSession(source)
    assert session.semantic_digest_canonical and session.semantic_digest != original
    session.set_timeline_tick(1800)
    assert session.timeline_state().frame_index == 2
    saved = session.save(tmp_path / "changed-model.nwgraph")
    assert editor.GraphEditorSession.open(saved).semantic_digest == session.semantic_digest
    source.nodes["camera"].params["fov_degrees"] = ["55"]
    assert source.semantic_digest() != session.semantic_digest


def test_nw07_rejection_has_diagnostics_and_keeps_ordinary_ir_route(native_helper, tmp_path):
    session = editor.GraphEditorSession.create_nw07_proof()
    assert session.semantic_digest_provenance == "nw02-rejected"
    assert not session.semantic_digest_canonical
    assert {row["message"] for row in session.semantic_digest_status.diagnostics} == {
        "unknown compiler setting 'nw07_loop_ticks'", "unknown compiler setting 'nw07_loop_seconds'"}
    assert all(row["source"]["line"] for row in session.semantic_digest_status.diagnostics)
    assert session.to_report()["semantic_digest_diagnostics"]
    optimized = optimizer.optimize_graph(session.document)
    assert raster.uses_nw06(optimized)
    assert export._graph_render_dimensions(session.document, optimized) == (1920, 1080)
    assert optimized.materialize_document().settings["nw07_loop_ticks"] == "960000"
    saved = session.save(tmp_path / "saved-nw07.nwgraph")
    lines = saved.read_text().splitlines()
    for row in session.semantic_digest_status.diagnostics:
        assert lines[row["source"]["line"] - 1].startswith("setting nw07_")
    assert optimizer.optimize_graph(session.document).ir_sha256() == optimized.ir_sha256()


def test_actual_nw07_studio_report_schema_accepts_only_defined_rejection_state(native_helper):
    import nw08_studio as studio
    application = studio.StudioApplication.create()
    try:
        report = application.report()
    finally:
        application.close()
    schema = json.loads((ROOT / "schemas/nw08-studio-report.schema.json").read_text())
    schema_validator.validate_instance(report, schema)
    assert report["session"]["semantic_digest_provenance"] == "nw02-rejected"
    report["session"]["semantic_digest_diagnostics"] = []
    with pytest.raises(schema_validator.SchemaValidationError):
        schema_validator.validate_instance(report, schema)
    report["session"]["semantic_digest_provenance"] = "unknown-origin"
    with pytest.raises(schema_validator.SchemaValidationError):
        schema_validator.validate_instance(report, schema)


@pytest.mark.parametrize("returncode,stdout", [(0, "not-a-digest"), (1, "not-json"), (1, '{"valid":false,"diagnostics":[]}')])
def test_malformed_helper_protocol_never_becomes_preview_fallback(monkeypatch, tmp_path, returncode, stdout):
    source = document()
    monkeypatch.setattr(compiler, "_ensure_nw02_digest_binary", lambda: tmp_path / "helper")
    monkeypatch.setattr(compiler, "_NW02_DIGEST_CACHE", {})
    monkeypatch.setattr(compiler.subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a, returncode, stdout, ""))
    with pytest.raises(compiler.CompilerError, match="malformed"):
        editor.semantic_digest_status(source)


def test_unavailable_helper_retains_labelled_authoring_fallback(monkeypatch):
    monkeypatch.setattr(compiler, "_ensure_nw02_digest_binary", lambda: None)
    status = editor.semantic_digest_status(document())
    assert status.provenance == "python-fallback" and not status.canonical
    assert not status.diagnostics and "unavailable" in status.reason
