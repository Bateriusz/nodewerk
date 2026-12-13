"""Portable neutral whole-film contract; synthetic DXIL is not native evidence."""
from hashlib import sha256
import json
from pathlib import Path
import re
import shutil
import struct
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

import audio_song
import nodewerkc
import nw03_compiler as compiler
import nw13_film
import nw20_composition as composition
import nw20_whole_film as whole
import nwp_package as nwp

from test_nw03_compiler_fixture import make_dxil_container

SOURCE = ROOT / "fixtures" / "whole_film"
SCORE_SHA = "d9ad0c033a09fb8bf5facd05f63f448eda0aea7928c2ebfeef42f5f172a2376b"


@pytest.fixture
def project(tmp_path):
    source = tmp_path / "source"
    shutil.copytree(SOURCE, source)
    return source / "signal.nwgraph"


@pytest.fixture
def portable_dxc(monkeypatch):
    def forbid_standalone_compile(*args, **kwargs):
        pytest.fail("composition cannot compile a separate NWP for a clip")

    monkeypatch.setattr(compiler, "compile_package", forbid_standalone_compile)
    monkeypatch.setattr(compiler, "resolve_dxc", lambda _: Path(__file__))
    monkeypatch.setattr(compiler, "query_dxc_version", lambda _: "portable fixture only")
    monkeypatch.setattr(
        compiler, "compile_generated_shader", lambda *args, **kwargs: {"blob": make_dxil_container()}
    )


def _export(project, capsys, tmp_path, cues):
    requested = tmp_path / "out" / "film.nwp"
    assert nodewerkc.main(["export", str(project), str(requested), "--allow-unpinned-dxc"]) == 0
    log = capsys.readouterr()
    # Allocation telemetry belongs on stderr, not in the structured CLI
    # result. Require precisely the expected diagnostic and no other text.
    allocation = re.fullmatch(r"Whole-film DXC allocation: workers=([1-9][0-9]*) unique=([1-9][0-9]*)\n", log.err)
    assert allocation is not None, log.err
    result = json.loads(log.out)
    receipt = result["report"]
    workers, unique = map(int, allocation.groups())
    assert 1 <= workers <= unique == receipt["unique_shader_sources"]
    assert result["ok"] and result["valid"]
    assert Path(result["artifact"]) == requested
    assert receipt["format"] == "nwgraph.film-composition-export"
    assert (receipt["source"], receipt["target"], receipt["package_file"]) == ("signal.nwgraph", "signal", "film.nwp")
    assert receipt["clip_count"] == len(cues)
    assert [(c["label"], c["begin"], c["end"], c["local_begin"]) for c in receipt["clips"]] == cues
    assert (receipt["render_extent"], receipt["title_count"], receipt["coda_title"]) == ([1920, 1080], 0, None)
    assert (receipt["score_end"], receipt["presentation_end"], receipt["silent_frames"]) == (9600, 9600, 0)
    assert (receipt["native_packages"], receipt["standalone_cue_builds"], receipt["executable_bytes"]) == (1, 0, 0)

    exported = Path(result["output_directory"])
    assert [p.name for p in exported.glob("*.nwp")] == ["film.nwp"]
    assert [p.name for p in exported.glob("*.h")] == ["film_assets.h"]
    assert [p.name for p in exported.glob("*.rc")] == ["film_assets.rc"]
    data = requested.read_bytes()
    assert data == (exported / "film.nwp").read_bytes()
    assert sha256(data).hexdigest() == receipt["package_sha256"]
    header = (exported / "film_assets.h").read_text(encoding="ascii")
    assert r'constexpr wchar_t filmWindowTitle[]=L"\x0073\x0069\x0067\x006e\x0061\x006c";' in header
    assert receipt["package_sha256"] in header
    assert SCORE_SHA in header
    assert "NW20_END_CAPTION_ROW" not in header
    for label, begin, end, local in cues:
        assert f'{{100,{begin},{end},{local},"{label}"}}' in header

    package = nwp.decode_package(data, allow_dev=True)
    assert nwp.encode_package(package) == data
    assert package.audio_song is not None
    assert sha256(package.audio_song).hexdigest() == receipt["score_sha256"] == SCORE_SHA
    assert audio_song.decode_song(package.audio_song) == {
        "version": 4,
        "duration_ticks": 9600,
        "oscillator_peak": 1,
        "noise_bands": 1,
        "peak_voices": 3,
    }
    names = [s.entry_point for s in package.shaders]
    assert names == ["CSMain", "FilmPrepare", "FilmRefit"] * len(cues) + ["FilmCompose"]
    spans = [
        tuple(v.value for v in op.operands)
        for op in package.frame if op.opcode == "frame.select_cue"
    ]
    assert spans == [(begin, end, local) for _, begin, end, local in cues]
    assert sum(op.opcode == "frame.present" for op in package.frame) == len(cues)
    atlas = next(p.value for p in package.parameters if p.name == f"nw.buffer.init.{whole.ATLAS}")
    assert atlas == struct.pack("<7I", whole.ATLAS_MAGIC, 0, 9600, 9600, 0, 1920, 1080)


def test_two_cue_signal_lowers_to_single_film(project, portable_dxc, capsys, tmp_path):
    sources = []
    film = composition.read(compiler.load_graph(project), observe_source=sources.append)
    assert {s.name for s in sources} == {
        "lantern.production.json", "lantern.geometry.json", "lantern.scene.json",
        "signal.song.json", "sopho-b-control-00.json",
    }
    assert [c.target for c in film.clips] == ["whole_film.lantern"] * 2
    # Distinct authored views, not two labels for the same static picture.
    # This one-pixel CPU reference proves source semantics, not GPU parity.
    scene_text = film.clips[0].graph
    assert film.clips[1].graph == scene_text
    scene, diagnostics = compiler.parse_graph_text(scene_text, source_name=film.clips[0].target)
    assert scene is not None and not diagnostics
    oracle = nw13_film.FrameOracle(scene, compiler._reachable_shader_roots(scene)[0])
    center = (960, 540, 961, 541)
    r, g, b, a = oracle.render_crop(film.clips[0].local_start, center)
    assert r > g > b and r - b > 0.6 and a == 1.0
    r, g, b, a = oracle.render_crop(film.clips[1].local_start, center)
    assert b > g > r and b - r > 0.6 and a == 1.0
    _export(
        project, capsys, tmp_path,
        [("Amber pulse", 0, 4800, 0), ("Cyan echo", 4800, 9600, 4800)],
    )


def test_single_cue_signal_lowers_to_single_film(project, portable_dxc, capsys, tmp_path):
    # Drop the second cut node, letting the complete authored scene play
    # inside one composition clip like downstream single-scene projects.
    text = project.read_text(encoding="utf-8")
    start = text.index("node clip_cyan ")
    end = text.index("node title_start ", start)
    text = (text[:start] + text[end:]).replace(
        "param duration 4800", "param duration 9600"
    ).replace("input clips clip_cyan.out", "input clips clip_amber.out").replace(
        "layout clip_cyan 440 110\n", ""
    )
    project.write_text(text, encoding="utf-8", newline="\n")
    _export(project, capsys, tmp_path, [("Amber pulse", 0, 9600, 0)])


def _assert_source_rejected(project, capsys, tmp_path, message):
    requested = tmp_path / "bad.nwp"
    assert nodewerkc.main(["export", str(project), str(requested)]) == 1
    assert message in capsys.readouterr().err
    assert not requested.exists()
    assert not requested.with_suffix(".export").exists()


def test_invalid_cut_is_rejected(project, capsys, tmp_path):
    text = project.read_text(encoding="utf-8").replace("param local_start 4800", "param local_start 4801")
    project.write_text(text, encoding="utf-8", newline="\n")
    _assert_source_rejected(project, capsys, tmp_path, "clip window exceeds its subgraph")


def test_invalid_score_duration_is_rejected(project, capsys, tmp_path):
    song = project.with_name("signal.song.json")
    value = json.loads(song.read_bytes())
    value["duration_ticks"] = 9601
    song.write_text(json.dumps(value), encoding="utf-8", newline="\n")
    _assert_source_rejected(project, capsys, tmp_path, "score duration must match the final visual cut exactly")


def test_invalid_score_hash_is_rejected(project, capsys, tmp_path):
    text = project.read_text(encoding="utf-8").replace(SCORE_SHA, "0" * 64)
    project.write_text(text, encoding="utf-8", newline="\n")
    _assert_source_rejected(project, capsys, tmp_path, "procedural score fails the authored content identity")


@pytest.fixture
def windows_link_seam(monkeypatch, portable_dxc, tmp_path):
    """Run the actual public command and PE/package checks without simulating a GPU."""
    import film_executable
    from test_nw20_cube_delivery import pe

    cache = {key: str(tmp_path / "removed-legacy-stage") for key in
             ("NW_CUBE_ASSETS", "NW_CUBE_ASSETS_1440P", "NW_CUBE_ASSETS_2160P", "NW23_CUBE_DXR_ASSETS")}
    calls = []

    def external_command(args, *, cwd):
        calls.append(args)
        if args[:2] == ["cmake", "--preset"]:
            for arg in args:
                if arg.startswith("-D"):
                    name, value = arg[2:].split("=", 1)
                    cache[name.split(":")[0]] = value
            assert not any(cache[key] for key in film_executable._LEGACY_SELECTORS)
            return []
        assets = Path(cache["NW_FILM_ASSETS"])
        receipt = json.loads((assets / "composition.json").read_bytes())
        assert receipt["package_file"] == "film.nwp"
        assert not (assets / "cube_assets.h").exists()
        if args[:2] == ["cmake", "--build"]:
            assert args[3:5] == ["--target", "nw_film_player"]
            build = Path(args[2])
            build.mkdir(parents=True, exist_ok=True)
            (build / "nw_film_player.exe").write_bytes(pe((assets / "film.nwp").read_bytes()))
            return []
        assert Path(args[0]).name == "nw_film_player.exe" and args[1:] == ["--verify-assets"]
        return [
            f"NW_FILM_ASSETS=verified cues:{receipt['clip_count']} titles:{receipt['title_count']} "
            f"score_end:{receipt['score_end']} presentation_end:{receipt['presentation_end']}",
            f"NW_FILM_PACKAGE_SHA256={receipt['package_sha256']} NW_FILM_SCORE_SHA256={receipt['score_sha256']}",
        ]

    monkeypatch.setattr(compiler, "query_dxc_version", lambda _: compiler.load_pinned_dxc_version(ROOT))
    monkeypatch.setattr(film_executable, "_check_windows", lambda: None)
    monkeypatch.setattr(film_executable, "_run", external_command)
    return cache, calls


def test_standard_exe_reuses_cache_and_accepts_an_edited_reference_graph(
    project, windows_link_seam, tmp_path, monkeypatch, capsys,
):
    # This is the actual stock graph with its final mirrored title removed,
    # not a new unrelated graph borrowing The Cube's filename.
    from nw08_editor import emit_graph_text

    doc = compiler.load_graph(ROOT / composition.GRAPH)
    root = doc.nodes["compose"]
    final_title = root.inputs["titles"][0]
    root.inputs["titles"] = doc.nodes[final_title].inputs["previous"]
    del doc.nodes[final_title]
    doc.layout.pop(final_title, None)
    edited = tmp_path / "edited-stock" / "the_cube.nwgraph"
    edited.parent.mkdir()
    edited.write_text(emit_graph_text(doc), encoding="utf-8", newline="\n")
    # Emulate an in-tree saved edit and resolve the ordinary exact authored peers.
    monkeypatch.setattr(whole, "reference_delivery", lambda d: Path(d.source_name) == edited)
    monkeypatch.setattr(composition, "_source_folder",
                        lambda d: project.parent if Path(d.source_name) == project
                        else (ROOT / composition.GRAPH).parent)
    cache, calls = windows_link_seam
    build = tmp_path / "reusable-build"
    output = tmp_path / "out" / "demo.exe"
    reports = []
    for path in (project, edited, project):
        assert nodewerkc.main(["export", str(path), str(output), "--film-build-dir", str(build)]) == 0
        report = json.loads(capsys.readouterr().out)["report"]
        assert report["package_file"] == "film.nwp" and report["native_assets_verified"]
        reports.append(report)
        assert not Path(cache["NW_FILM_ASSETS"]).exists()  # next configure must replace it.
    assert [(r["window_title"],r["clip_count"],r["title_count"]) for r in reports] == [
        ("signal",2,0), ("the_cube",15,8), ("signal",2,0),
    ]
    assert reports[0]["package_sha256"] == reports[2]["package_sha256"]
    assert sum(c[:2] == ["cmake", "--preset"] for c in calls) == 3


def test_exe_bad_report_directory_keeps_previous_outputs(
    project, windows_link_seam, tmp_path, capsys,
):
    output = tmp_path / "demo.exe"
    output.write_bytes(b"previous EXE")
    assets = output.with_suffix(".export")
    assets.mkdir()
    (assets / "previous").write_bytes(b"previous assets")
    report = tmp_path / "existing-report-directory"
    report.mkdir()
    assert nodewerkc.main(["export", str(project), str(output), "--report", str(report)]) == 1
    assert "invalid whole-film destination type" in capsys.readouterr().err
    assert output.read_bytes() == b"previous EXE"
    assert (assets / "previous").read_bytes() == b"previous assets"
    for unsafe in (output / "nested.json", assets / "nested.json", output.parent):
        assert nodewerkc.main(["export", str(project), str(output), "--report", str(unsafe)]) == 1
        assert "report must be separate" in capsys.readouterr().err
        assert output.read_bytes() == b"previous EXE"
        assert (assets / "previous").read_bytes() == b"previous assets"
    assert not windows_link_seam[1]


@pytest.mark.parametrize("old_outputs", [False, True])
def test_exe_report_replace_failure_rolls_back_complete_output(
    project, windows_link_seam, tmp_path, capsys, monkeypatch, old_outputs,
):
    import film_executable

    output = tmp_path / "product" / "demo.exe"
    assets = output.with_suffix(".export")
    report = tmp_path / "separate-report-directory" / "report.json"
    if old_outputs:
        assets.mkdir(parents=True)
        (assets / "previous").write_bytes(b"previous assets")
        output.write_bytes(b"previous EXE")
        report.parent.mkdir()
        report.write_bytes(b"previous report")
    replace = film_executable.os.replace

    def reject_report(source, destination):
        if Path(destination) == report and Path(source).parent.name.startswith(".film-report-"):
            raise PermissionError("test-only final report replacement refusal")
        return replace(source,destination)

    monkeypatch.setattr(film_executable.os, "replace", reject_report)
    assert nodewerkc.main(["export", str(project), str(output), "--report", str(report)]) == 1
    assert "final report replacement refusal" in capsys.readouterr().err
    if old_outputs:
        assert output.read_bytes() == b"previous EXE"
        assert (assets / "previous").read_bytes() == b"previous assets"
        assert report.read_bytes() == b"previous report"
    else:
        assert not output.exists() and not assets.exists() and not report.exists()
    assert not list(tmp_path.rglob(".film-rollback-*"))
