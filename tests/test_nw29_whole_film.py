"""Portable neutral whole-film contract; synthetic DXIL is not native evidence."""
from hashlib import sha256
import json
from pathlib import Path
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
    assert not log.err
    result = json.loads(log.out)
    receipt = result["report"]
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
