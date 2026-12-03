"""The production score input is real, tracked and compilable without FFmpeg."""
from hashlib import sha256
import json
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

import audio_song
import nw20_film_assembly as film

EXPECTED_SCORE = "ec311c7965a7ca03e35630ca5bcb8c92cb57e653b6155cae05a7151c71bf2d77"


@pytest.fixture
def isolated(tmp_path):
    """Only copy actual assembly dependencies, omitting all isolated audio."""
    names = [film.INPUT, film.TIMELINE, film.SONG, film.TITLES]
    manifests = json.loads((ROOT / film.INPUT).read_bytes())["clips"]
    for manifest in manifests.values():
        names += [manifest, *(manifest.removesuffix(".production.json") + suffix
                              for suffix in (".geometry.json", ".scene.json"))]
    for name in names:
        destination = tmp_path / name
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / name, destination)
    return tmp_path


def _write(path, doc):
    path.write_bytes((json.dumps(doc) + "\n").encode("utf-8"))


def test_accepted_procedural_score_cli_and_graph_inputs(isolated):
    # This file even has invalid content; the one-score path must not read it.
    (isolated / "productions/nw20/c_pre_d.song.json").write_bytes(b"not an isolated score")
    out = isolated / "out"
    result = subprocess.run([sys.executable, str(ROOT / "tools/nw20_film_assembly.py"),
                             "--root", str(isolated), "--out", str(out)],
                            cwd=isolated, check=True, capture_output=True, text=True)
    assert "not a player" in result.stdout
    assert {file.name for file in out.iterdir()} == {"score.nwas", "assembly-inputs.json"}
    nwas = (out / "score.nwas").read_bytes()
    assert len(nwas) == 1_674_228 and sha256(nwas).hexdigest() == EXPECTED_SCORE
    decoded = audio_song.decode_song(nwas)
    assert decoded["version"] == 3 and decoded["duration_ticks"] == 10_368_023
    assert len(decoded["notes"]) == 59_787 and audio_song.peak_voices(decoded) == 13
    # Representative native C→D cut is inside notes rather than a new song.
    assert any(n["tick"] < 2_633_149 < n["tick"] + n["duration"] for n in decoded["notes"])
    receipt = json.loads((out / "assembly-inputs.json").read_bytes())
    assert receipt["delivery_state"] == "authoring-inputs-only"
    assert receipt["score"]["sha256"] == EXPECTED_SCORE and receipt["score"]["nwas_version"] == 3
    assert receipt["score"]["license"] == "CC-BY-SA-3.0" and "paniq" in receipt["score"]["attribution"]
    assert len(receipt["clips"]) == 15 and len(receipt["overlays"]) == 8
    bound = [c for c in receipt["clips"] if c["manifest"]]
    assert len(bound) == 15 and len({c["graph_sha256"] for c in bound}) == 15
    assert all(c["manifest"] == film.TITLES and c["graph_sha256"] is None for c in receipt["overlays"])
    assert receipt["coda"] == {
        "id": "nodewerk-remake-credit", "frame_begin": 10_368_023, "frame_end": 10_464_023,
        "manifest": film.INPUT, "graph_sha256": None, "title": "Remake made with Nodewerk", "audio": "digital-silence",
    }


def test_one_sample_clock_at_every_source_cut_and_coda():
    assembly = film.load(ROOT)
    independent = json.loads((ROOT / film.TIMELINE).read_bytes())
    for i, current in enumerate(independent["primary"]):
        start, stop = current["startTick"], current["endTick"]
        first, final = assembly.frame(start), assembly.frame(stop - 1)
        assert first.cue == final.cue == current["store"]
        assert first.local_tick == 0 and final.local_tick == stop - 1 - start
        assert first.score_sample == start and final.score_sample == stop - 1
        assert assembly.frame(stop).local_tick == 0
        if i:
            assert assembly.frame(start - 1).cue == independent["primary"][i - 1]["store"]
    # Repeated/out-of-order queries never move or loop the score clock.
    assert assembly.frame(2_633_149).cue == "c_pre_d"
    assert assembly.frame(2_633_148).cue == "c_pre_c"
    assert assembly.frame(2_633_149).score_sample == 2_633_149
    coda = assembly.frame(10_368_023)
    assert coda.cue == "nodewerk-remake-credit" and coda.visual_source_bound
    assert coda.score_sample is None and coda.overlays == ()
    assert assembly.frame(10_464_022).local_tick == 95_999
    assert assembly.frame(10_464_022).score_sample is None
    assert assembly.frame(10_464_023) is None
    assert assembly.frame(3_291_436).visual_source_bound
    for overlay in independent["overlays"]:
        assert overlay["store"] in assembly.frame(overlay["startTick"]).overlays
        assert overlay["store"] not in assembly.frame(overlay["endTick"]).overlays
    with pytest.raises(ValueError, match="integer sample"):
        assembly.frame(-1)


def test_wrong_timeline_or_score_content_is_rejected(isolated):
    timing = isolated / film.TIMELINE
    source = timing.read_bytes()
    timing.write_bytes(source.replace(b"2633149", b"2633150"))
    with pytest.raises(ValueError, match="exact original cue clock"):
        film.load(isolated)
    timing.write_bytes(source)
    score = isolated / film.SONG
    replacement = json.loads(score.read_bytes())
    replacement["tracks"][0]["notes"][0]["frequency_millihz"] += 1
    _write(score, replacement)
    with pytest.raises(ValueError, match="accepted procedural transcription"):
        film.stage(isolated, isolated / "rejected")
    assert not (isolated / "rejected").exists()


def test_manifest_cannot_rebind_shot_or_pretend_coda_is_rendered(isolated):
    path = isolated / film.INPUT
    original = path.read_bytes()
    modified = json.loads(original)
    modified["clips"]["c_pre_c"] = modified["clips"]["c_pre_d"]
    _write(path, modified)
    with pytest.raises(ValueError, match="wrong source binding: c_pre_c"):
        film.load(isolated)
    modified = json.loads(original)
    modified["coda"]["visual_manifest"] = modified["clips"]["c_pre_d"]
    _write(path, modified)
    with pytest.raises(ValueError, match="distinct.*silent credit"):
        film.load(isolated)
    path.write_bytes(original.replace(b'"version": 1,', b'"version": 1, "version": 1,'))
    with pytest.raises(ValueError, match="duplicate JSON key: version"):
        film.load(isolated)
