"""Explicit native UHD admission and ordinary exporter contracts.

Synthetic DXIL and the narrowly replaced Windows link boundary exercise typed
lowering, package bytes and generated constants; hosted Windows proves linking.
"""
from dataclasses import replace

import pytest

from test_ci_production_distribution import (
    ROOT, codec_dxc, compiler, event, exporter, lower_native, nwp, plan, shipping,
)
from test_dependency_closure_and_accounting import build_synthetic_pe64
import nw13_production as production

NATIVES = [target["id"] for target in shipping.catalog(ROOT, "HEAD") if target["kind"] == "native"]


@pytest.mark.parametrize("identifier", NATIVES)
def test_native_uhd_is_explicit_and_full_final_program_only(plan, tmp_path, codec_dxc, identifier):
    target = shipping.selected(plan, identifier)
    definition, raw, _ = shipping.native_source(ROOT, plan, target)
    original = tmp_path / "original.nwgraph"
    original.write_bytes(raw)
    with pytest.raises(ValueError):
        production.write_native_variant(ROOT, {**definition, "graph": str(original)},
                                        nwp.NATIVE_UHD_EXTENT, tmp_path / "not-admitted.nwgraph")
    graph, score, _ = shipping.project_native(ROOT, plan, target, shipping.PROFILES[2], tmp_path)
    model = lower_native(graph, score, tmp_path)
    assert nwp._native_uhd_program(model)
    encoded = nwp.encode_package(model)
    assert nwp.encode_package(nwp.decode_package(encoded, allow_dev=False)) == encoded
    assert model.capability.limit_max_buffer_bytes == 132710400
    assert nwp.MAX_BUFFER_BYTES == 64 * 1024**2


@pytest.mark.parametrize("extent,budget", [
    ((1920,1080), 132710400), ((2560,1440), 132710400), ((3840,2161), 132710400),
    ((3840,2160), 132710401), ((3840,2160), True), ((3840,2160), 132710400.0),
])
def test_projection_cannot_generalize_the_surface_exception(plan, tmp_path, extent, budget):
    target = shipping.selected(plan, "nw15.latchkey")
    definition, raw, _ = shipping.native_source(ROOT, plan, target)
    original = tmp_path / "original.nwgraph"
    original.write_bytes(raw)
    with pytest.raises(ValueError):
        production.write_native_variant(ROOT, {**definition, "graph": str(original)}, extent,
                                        tmp_path / "bad.nwgraph", max_surface_bytes=budget)


def uhd_source(plan, tmp_path):
    graph, _, _ = shipping.project_native(ROOT, plan, shipping.selected(plan, "nw15.latchkey"),
                                         shipping.PROFILES[2], tmp_path)
    return compiler.load_graph(graph)


def test_private_lowering_never_serializes_or_approves_the_intermediate(plan, tmp_path, codec_dxc, monkeypatch):
    document = uhd_source(plan, tmp_path)
    def forbidden(*_, **__):
        raise AssertionError("private intermediate encoded, published, or decoded")
    with monkeypatch.context() as private:
        private.setattr(nwp, "encode_package", forbidden)
        private.setattr(nwp, "decode_package", forbidden)
        private.setattr(compiler, "_atomic_write", forbidden)
        lowered = compiler._compile_native_uhd_model(document,
            semantic_digest=document.semantic_identity().digest,
            dxc_executable="synthetic-codec-test", cache_dir=None)
    assert isinstance(lowered, compiler._NativeUhdCompilation)
    assert set(lowered.assembly_rows()) == {"fixture"}
    assert not list(tmp_path.rglob("*.nwp"))
    assert not nwp._native_uhd_program(lowered.model)
    with pytest.raises(compiler.CompilerError):
        lowered.final_report(lowered.model)
    with pytest.raises((compiler.CompilerError, nwp.PackageValidationError)):
        compiler.compile_package(document.source_name, tmp_path / "public.nwp", document=document,
                                 dxc_executable="synthetic-codec-test")
    assert not (tmp_path / "public.nwp").exists()
    # No public publication switch exposes the private typed assembly path.
    with pytest.raises(TypeError):
        compiler.compile_package(document.source_name, tmp_path / "escape.nwp", _native_model=True)


@pytest.mark.parametrize("override", [
    {"allow_test_payloads": True}, {"allow_unpinned_dxc": True}, {"film_reconstruction": True},
    {"semantic_digest_test_identity": True}, {"report_path": "report.json"},
    {"dev_sidecar_path": "debug.json"}, {"image_width": 3840}, {"image_height": 2160},
    {"shader_thread_group": (8,8,1)}, {"dispatch_groups": (480,270,1)},
])
def test_private_model_rejects_foreign_compiler_modes(plan, tmp_path, override):
    document = uhd_source(plan, tmp_path)
    with pytest.raises(compiler.CompilerError, match="exact admitted release source"):
        compiler._compile_package_work(document.source_name, tmp_path / "forbidden.nwp",
                                       document=document, _native_model=True, **override)
    assert not list(tmp_path.rglob("*.nwp"))


def test_private_model_rejects_foreign_generated_shader_source(plan, tmp_path, codec_dxc):
    document = uhd_source(plan, tmp_path)
    shaders, errors = compiler.lower_to_fused_hlsl(document)
    assert not errors and len(shaders) == 1
    with pytest.raises(compiler.CompilerError, match="admission failed"):
        compiler._compile_native_uhd_model(document,
            semantic_digest=document.semantic_identity().digest,
            generated_shaders_override=[replace(shaders[0], hlsl=shaders[0].hlsl + "\n// foreign")],
            dxc_executable="synthetic-codec-test", cache_dir=None)


@pytest.mark.parametrize("identifier", ["nw14.hotel_corridor.native", "nw15.latchkey"])
@pytest.mark.parametrize("override", [None, 3 * 1024**3])
def test_ordinary_export_uses_uhd_budget_and_preserves_explicit_override(
        plan, tmp_path, codec_dxc, monkeypatch, identifier, override):
    graph, audio, _ = shipping.project_native(ROOT, plan, shipping.selected(plan, identifier),
                                             shipping.PROFILES[2], tmp_path)
    expected = exporter.NATIVE_UHD_MEMORY_BUDGET if override is None else override
    image = build_synthetic_pe64(["kernel32.dll", "d3d12.dll"],
                                 rdata_tail=exporter.MANIFEST_BINDING_PLACEHOLDER)
    template = tmp_path / "synthetic-link-boundary.exe"
    template.write_bytes(image)
    calls = []
    def link(_template, source, manifest, profile, **_):
        calls.append((source, manifest["link_metadata"]["memory_budget_bytes"], profile))
        return image
    monkeypatch.setattr(exporter, "_build_specialized_player", link)
    result = exporter.export_graph(graph, tmp_path / "ordinary-export",
        settings=exporter.ExportSettings(byte_ceiling=None, memory_budget=override,
            player_template=str(template), specialized_build_root=str(tmp_path / "private-link")),
        dxc_executable="synthetic-codec-test", audio_song_payload=audio)
    assert result.settings.memory_budget == expected
    artifact = result.artifacts[nwp.COMMON_PROFILE_ID]
    assert artifact.manifest["link_metadata"]["memory_budget_bytes"] == expected
    assert artifact.manifest["present_geometry"] == {"width": 3840, "height": 2160}
    assert artifact.package.audio_song == audio
    assert len(calls) == 1
    assert "link_manifest_sha256=deferred" in calls[0][0]
    assert exporter.MANIFEST_BINDING_PLACEHOLDER not in artifact.executable_bytes
    assert all(f"config.memory_budget_bytes = {expected}ULL;" in source and
               memory == expected and profile == nwp.COMMON_PROFILE_ID for source, memory, profile in calls)
    from nw11_production_binding import embedded_payloads
    _, package, manifest = embedded_payloads(artifact.executable_bytes)
    assert package == artifact.package_bytes
    assert shipping.object_json(manifest) == artifact.manifest


@pytest.mark.parametrize("profile", shipping.PROFILES[:2], ids=lambda p: p["name"])
def test_existing_native_profiles_keep_memory_default(plan, tmp_path, profile):
    graph, _, _ = shipping.project_native(ROOT, plan, shipping.selected(plan, "nw15.latchkey"), profile, tmp_path)
    document = compiler.load_graph(graph)
    assert not compiler._native_uhd_document(document)
    assert exporter.profile_memory_budget(document) == 512 * 1024**2


def test_ordinary_uhd_link_rejects_compact_reader_before_linking(tmp_path, monkeypatch):
    from types import SimpleNamespace
    monkeypatch.setattr(exporter, "os", SimpleNamespace(name="nt"))
    monkeypatch.setattr(exporter, "_cmake_build_root_from_template", lambda _: tmp_path)
    monkeypatch.setattr(exporter, "_template_build_configuration", lambda _: {"NW10_COMPACT_PACKAGE": "ON", "NW_CI_FAST_BUILD": "OFF"})
    def forbidden(*_, **__):
        raise AssertionError("compact UHD reached a linker")
    monkeypatch.setattr(exporter, "_specialized_tool_hashes", forbidden)
    with pytest.raises(exporter.ExportError, match="non-compact"):
        exporter._build_specialized_player(tmp_path / "template.exe", "unused", {
            "film_workload": {"profile": "production-v1"},
            "present_geometry": {"width": 3840, "height": 2160}}, nwp.COMMON_PROFILE_ID)


@pytest.mark.parametrize("disabled", ["OFF", "0", "FALSE"])
def test_ordinary_uhd_link_rejects_disabled_native_reader_before_linking(tmp_path, monkeypatch, disabled):
    from types import SimpleNamespace
    monkeypatch.setattr(exporter, "os", SimpleNamespace(name="nt"))
    monkeypatch.setattr(exporter, "_cmake_build_root_from_template", lambda _: tmp_path)
    monkeypatch.setattr(exporter, "_template_build_configuration", lambda _: {
        "NW10_COMPACT_PACKAGE": "OFF", "NW13_NATIVE_UHD_READER": disabled,
        "NW_CI_FAST_BUILD": "OFF"})
    def forbidden(*_, **__):
        raise AssertionError("disabled native UHD reader reached a linker")
    monkeypatch.setattr(exporter, "_specialized_tool_hashes", forbidden)
    with pytest.raises(exporter.ExportError, match="NW13_NATIVE_UHD_READER=ON"):
        exporter._build_specialized_player(tmp_path / "template.exe", "unused", {
            "film_workload": {"profile": "production-v1"},
            "present_geometry": {"width": 3840, "height": 2160}}, nwp.COMMON_PROFILE_ID)


@pytest.mark.parametrize("setting,expected", [(None, "1"), ("OFF", "0")], ids=["default-on", "control-off"])
def test_native_reader_option_reaches_actual_cmake_decoder_commands(tmp_path, setting, expected):
    import json
    import re
    import shutil
    import subprocess
    cmake = shutil.which("cmake")
    assert cmake, "the portable toolchain must provide CMake"
    command = [cmake, "-S", str(ROOT), "-B", str(tmp_path / "cmake"), "-G", "Ninja",
               "-DNW_BUILD_PROFILE=dev", "-DNW_ENFORCE_PINNED_TOOLCHAIN=OFF",
               "-DCMAKE_EXPORT_COMPILE_COMMANDS=ON"]
    if setting is not None:
        command.append("-DNW13_NATIVE_UHD_READER=" + setting)
    result = subprocess.run(command, capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stdout + result.stderr
    rows = json.loads((tmp_path / "cmake/compile_commands.json").read_text(encoding="utf-8"))
    decoders = [row for row in rows if row["file"].replace("\\", "/").endswith("/nwp_format.cpp")]
    assert decoders
    assert all(re.search(r"(?:^|\s)[-/]DNW13_NATIVE_UHD_READER=" + expected + r"(?=\s|$)",
                         row["command"]) for row in decoders)
