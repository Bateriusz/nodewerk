"""Fixture-only tests of production graph lowering and NWP reconstruction metadata."""
from dataclasses import replace
from pathlib import Path
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import nw05_export
import nw03_compiler
import nw08_preview
import nw08_test_toolchain
import nwp_package


@pytest.mark.parametrize("film,mode,input_extent", [
    ("latchkey", "dlss-quality", [1280, 720]),
    ("latchkey", "dlaa", [1920, 1080]),
    ("umbra", "dlss-quality", [1280, 720]),
    ("umbra", "dlaa", [1920, 1080]),
])
def test_optional_reconstruction_packages_round_trip(tmp_path, film, mode, input_extent):
    toolchain = nw08_test_toolchain.create_toolchain(tmp_path / "fake-dxc")
    result = nw05_export.export_graph(
        ROOT / "productions" / "nw15" / f"{film}.nwgraph", tmp_path / "optional",
        settings=nw05_export.ExportSettings(
            reconstruction_mode=mode, byte_ceiling=None,
            audio_song_path=str(ROOT / "productions" / "nw15" / f"{film}.song.json"),
        ),
        dxc_executable=toolchain["dxc"], allow_test_payloads=True,
    )
    artifact = result.artifacts[nwp_package.COMMON_PROFILE_ID]
    profile = artifact.manifest["reconstruction"]
    assert profile["mode"] == mode
    assert profile["input_extent"] == input_extent
    assert profile["output_extent"] == [1920, 1080]
    assert artifact.manifest["present_geometry"] == {"width": 1920, "height": 1080}
    assert artifact.manifest["audio"]["presentation_cues"]
    assert profile["guides"]["test_payload"] is True
    sources = list((tmp_path / "optional").glob("*.player.cpp"))
    assert len(sources) == 1
    generated = sources[0].read_text(encoding="utf-8")
    assert "config.width = 1920u;" in generated
    assert "config.height = 1080u;" in generated
    parsed = nwp_package.decode_package(artifact.package_bytes)
    assert parsed.audio_song
    guides = [shader for shader in parsed.shaders if shader.entry_point == "FilmGuides"]
    assert len(guides) == 1
    assert guides[0].root_signature_id == 1

    malformed = replace(parsed, parameters=[
        parameter for parameter in parsed.parameters if parameter.name != "nw17.reconstruction.version"
    ])
    findings = nwp_package.validate_package_model(malformed)
    assert any(finding["code"] == "package_reconstruction_guide" for finding in findings)


def test_native_export_does_not_inherit_the_optional_sdk(tmp_path):
    toolchain = nw08_test_toolchain.create_toolchain(tmp_path / "fake-dxc")
    result = nw05_export.export_graph(
        ROOT / "productions" / "nw15" / "latchkey.nwgraph", tmp_path / "native",
        settings=nw05_export.ExportSettings(
            streamline_include_dir=str(tmp_path / "nonexistent-sdk"), byte_ceiling=None,
        ),
        dxc_executable=toolchain["dxc"], allow_test_payloads=True,
    )
    artifact = result.artifacts[nwp_package.COMMON_PROFILE_ID]
    assert "reconstruction" not in artifact.manifest
    parsed = nwp_package.decode_package(artifact.package_bytes)
    assert not any(shader.entry_point == "FilmGuides" for shader in parsed.shaders)
    assert not any(parameter.name.startswith("nw17.reconstruction.") for parameter in parsed.parameters)


@pytest.mark.parametrize("graph,has_history", [
    ("productions/nw15/latchkey.nwgraph", False),
    ("fixtures/nw14/hotel_corridor.nwgraph", True),
])
def test_studio_captures_output_extent_not_dispatch_extent(tmp_path, graph, has_history):
    tools = nw08_test_toolchain.create_toolchain(tmp_path / "fake-dxc")
    document = nw03_compiler.load_graph(ROOT / graph)
    exporter = nw08_preview.RuntimePackageExporter(
        settings={"reconstruction_mode": "dlss-quality", "byte_ceiling": None},
        dxc_executable=tools["dxc"], allow_test_payloads=True,
    )
    bundle = exporter.export(document, tmp_path / "preview", width=320, height=180)
    assert (bundle.capture_width, bundle.capture_height) == (1920, 1080)
    assert bundle.reconstruction_mode == "dlss-quality"
    package = nwp_package.decode_package(bundle.package_path.read_bytes())
    assert bool(package.history) is has_history
    assert nw08_preview._package_capture_dimensions(package, fallback_width=0, fallback_height=0) == (1280, 720)


def test_studio_manual_forward_seek_is_not_an_ordinary_skipped_frame(tmp_path, monkeypatch):
    session = nw08_preview.AuthoringRuntimeSession(None, mode="package-host")
    commands = []
    monkeypatch.setattr(session, "_write", commands.append)
    monkeypatch.setattr(session, "_read_response", lambda **_: {"event": "rendered", "ok": True})
    for tick, seek in [(800, False), (1600, False), (2000, True), (2800, False)]:
        session._render_session(
            tick=tick, capture_dir=tmp_path, stats_path=tmp_path / "stats",
            discontinuity=seek,
        )
    assert commands == ["render 800", "render 1600", "seek 2000", "render 2800"]
