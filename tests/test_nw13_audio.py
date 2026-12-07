from __future__ import annotations

import json
import math
import os
import shutil
import struct
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "tools"))

import audio_song  # noqa: E402
import nw13_audio as audio  # noqa: E402
from schema_validator import validate_instance  # noqa: E402


SONG_PATH = REPO_ROOT / "fixtures" / "nw13" / "hotel_corridor.song.json"
SCHEMA_PATH = REPO_ROOT / "schemas" / "nw13-instrument-sequence.v2.json"


def _instrument(identifier: str, waveform: str, *, pan: float = 0.0, seed: int = 1) -> dict:
    return {
        "id": identifier,
        "waveform": waveform,
        "seed": seed,
        "gain": 0.5,
        "pan": pan,
        "envelope": {"attack_ticks": 240, "decay_ticks": 960, "sustain": 0.7, "release_ticks": 2400},
        "filter": {"type": "one_pole_lowpass", "cutoff_hz": 12000.0},
    }


def _note(identifier: str, instrument: str, *, tick: int = 0, duration: int = 4800, frequency: int = 440000, velocity: float = 1.0) -> dict:
    return {
        "id": identifier,
        "tick": tick,
        "duration": duration,
        "frequency_millihz": frequency,
        "velocity": velocity,
        "instrument": instrument,
    }


def _sequence(instruments: list[dict], notes: list[dict], *, duration: int = 48000, automation: list[dict] | None = None) -> dict:
    return {
        "format": "nw13.instrument-sequence",
        "version": 2,
        "tick_rate_hz": 48000,
        "duration_ticks": duration,
        "instruments": instruments,
        "tracks": [{"id": "music.test", "bus": "music", "notes": notes}],
        "automation": automation or [],
    }


def test_schema_and_public_payload_validate() -> None:
    document = json.loads(SONG_PATH.read_text(encoding="utf-8"))
    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    validate_instance(document, schema, schema)
    compiled = audio.compile_sequence(document)
    assert len(compiled.notes) == 30
    assert set(compiled.instruments) == {"lead", "bass", "percussion", "event"}


def test_nwas_v1_decoding_is_preserved_and_canonical() -> None:
    v1_events = [
        {"tick": 0, "duration": 4800, "frequency_millihz": 440000, "gain": 12000},
        {"tick": 9600, "duration": 4800, "frequency_millihz": 660000, "gain": 9000},
    ]
    v1 = audio_song.compile_song({"version": 1, "duration_ticks": 48000, "events": v1_events})
    decoded_v1 = audio.decode_nwas(v1)
    assert decoded_v1["version"] == 1
    assert decoded_v1["events"] == v1_events
    assert audio_song.compile_song(decoded_v1) == v1


def test_shared_v2_container_carries_instrument_filter_pan_bus_and_automation() -> None:
    document = json.loads(SONG_PATH.read_text(encoding="utf-8"))
    sequence = audio.compile_sequence(document)
    payload = audio.compile_to_nwas(sequence)
    assert payload[:4] == b"NWAS"
    assert int.from_bytes(payload[4:8], "little") == 2
    decoded = audio.decode_nwas(payload)
    assert decoded["version"] == 2
    assert decoded["duration_ticks"] == 288000
    assert len(decoded["notes"]) == 30
    assert len(decoded["instruments"]) == 4
    assert len(decoded["automation"]) == 2
    lead = decoded["instruments"][0]
    assert lead["waveform"] == "saw"
    assert lead["seed"] == 11
    assert lead["pan_milli"] == -250
    assert lead["cutoff_hz"] == 4200
    buses = {entry["bus"] for entry in decoded["automation"]}
    assert buses == {"music", "effect"}
    assert {note["bus"] for note in decoded["notes"]} == {"music", "effect"}
    assert audio.decode_nwas(payload) == decoded
    # The preserved NWAS v1 reader remains byte-canonical for v1 payloads.
    v1_single = audio_song.compile_song({"version": 1, "duration_ticks": 48000,
                                         "events": [{"tick": 0, "duration": 4800,
                                                     "frequency_millihz": 440000, "gain": 12000}]})
    assert audio_song.compile_song(audio_song.decode_song(v1_single)) == v1_single


@pytest.mark.parametrize("waveform", ["sine", "square", "saw", "triangle", "noise"])
def test_waveforms_render_bounded_deterministic_pcm(waveform: str) -> None:
    sequence = _sequence([_instrument("i", waveform, seed=7)], [_note("n", "i", duration=9600)])
    first = audio.render_pcm(sequence, sample_count=9600)
    second = audio.render_pcm(sequence, sample_count=9600)
    assert first == second
    assert len(first) == 19200
    assert all(-32768 <= sample <= 32767 for sample in first)
    assert any(sample != 0 for sample in first)


def test_distinct_instruments_have_distinct_render_signatures() -> None:
    signatures = {}
    for waveform, frequency in (("saw", 523251), ("square", 110000), ("noise", 90000), ("sine", 1760000)):
        sequence = _sequence([_instrument(waveform, waveform)], [_note(waveform, waveform, duration=4800, frequency=frequency)])
        samples = audio.render_pcm(sequence, sample_count=4800, channels=1)
        crossings = sum(1 for a, b in zip(samples, samples[1:]) if (a < 0) != (b < 0))
        signatures[waveform] = (round(sum(abs(sample) for sample in samples) / len(samples)), crossings)
    assert len(set(signatures.values())) == len(signatures)
    assert signatures["sine"][1] > signatures["square"][1] * 0.2


def test_envelope_filter_gain_and_pan() -> None:
    instrument = _instrument("i", "sine")
    instrument["envelope"] = {"attack_ticks": 2400, "decay_ticks": 2400, "sustain": 0.4, "release_ticks": 2400}
    sequence = _sequence([instrument], [_note("n", "i", duration=24000)])
    mono = audio.render_pcm(sequence, sample_count=24000, channels=1)
    start = sum(abs(value) for value in mono[:1200]) / 1200
    middle = sum(abs(value) for value in mono[7000:9000]) / 2000
    end = sum(abs(value) for value in mono[-1200:]) / 1200
    assert start < middle
    assert end < middle

    left = _sequence([_instrument("l", "sine", pan=-1.0)], [_note("n", "l", duration=9600)])
    right = _sequence([_instrument("r", "sine", pan=1.0)], [_note("n", "r", duration=9600)])
    left_pcm = audio.render_pcm(left, sample_count=9600, channels=2)
    right_pcm = audio.render_pcm(right, sample_count=9600, channels=2)
    assert sum(abs(left_pcm[index]) for index in range(0, len(left_pcm), 2)) > 0
    assert sum(abs(left_pcm[index]) for index in range(1, len(left_pcm), 2)) == 0
    assert sum(abs(right_pcm[index]) for index in range(0, len(right_pcm), 2)) == 0
    assert sum(abs(right_pcm[index]) for index in range(1, len(right_pcm), 2)) > 0


def test_music_and_effect_buses_automation_are_separate() -> None:
    base = json.loads(SONG_PATH.read_text(encoding="utf-8"))
    loud = json.loads(json.dumps(base))
    quiet = json.loads(json.dumps(base))
    for document, value in ((loud, 1.0), (quiet, 0.25)):
        document["automation"] = [
            {"bus": "music", "keys": [{"tick": 0, "value": value}, {"tick": 288000, "value": value}]},
            {"bus": "effect", "keys": [{"tick": 0, "value": 1.0}, {"tick": 288000, "value": 1.0}]},
        ]
    loud_pcm = audio.render_pcm(loud, sample_count=4800, channels=1)
    quiet_pcm = audio.render_pcm(quiet, sample_count=4800, channels=1)
    loud_rms = math.sqrt(sum(value * value for value in loud_pcm) / len(loud_pcm))
    quiet_rms = math.sqrt(sum(value * value for value in quiet_pcm) / len(quiet_pcm))
    assert loud_rms > quiet_rms


def test_chunk_partitions_are_sample_identical() -> None:
    sequence = audio.compile_sequence(json.loads(SONG_PATH.read_text(encoding="utf-8")))
    whole = audio.render_pcm(sequence, first_sample=0, sample_count=48000, channels=2)
    chunks = audio.render_in_chunks(sequence, [1, 17, 333, 2048, 4096, 8192, 48000 - 1 - 17 - 333 - 2048 - 4096 - 8192], channels=2)
    assert chunks == whole


def test_event_voice_filter_and_memory_overflow_diagnostics() -> None:
    instruments = [_instrument("i", "sine")]
    many = _sequence(instruments, [_note(f"n{index}", "i", tick=index * 100, duration=100) for index in range(65)], duration=10000)
    compiled = audio.compile_sequence(many)
    extended = audio_song.decode_song(audio.compile_to_nwas(compiled))
    assert extended["version"] == 3
    assert len(extended["notes"]) == 65

    voiced = _sequence(
        [_instrument("i", "sine"), _instrument("j", "saw")],
        [_note("n", "i", duration=4800), _note("m", "j", duration=4800)],
    )
    voiced["budget"] = {"max_voices": 1}
    with pytest.raises(audio.AudioError) as exc:
        audio.compile_sequence(voiced)
    assert any(item["code"] == "audio_voice_overflow" for item in exc.value.diagnostics)

    tight = _sequence(instruments, [_note("n", "i", duration=4800)])
    tight["budget"] = {"max_memory_bytes": 1024}
    with pytest.raises(audio.AudioError) as exc:
        audio.compile_sequence(tight)
    assert any(item["code"] == "audio_memory_overflow" for item in exc.value.diagnostics)


def test_filter_state_overflow_is_diagnosed(monkeypatch: pytest.MonkeyPatch) -> None:
    sequence = _sequence([_instrument("i", "noise")], [_note("n", "i", duration=4800)])
    monkeypatch.setattr(audio, "_waveform", lambda instrument, phase, sample_index: math.inf)
    with pytest.raises(audio.AudioError) as exc:
        audio.render_pcm(sequence, sample_count=4800)
    assert any(item["code"] == "audio_filter_state_overflow" for item in exc.value.diagnostics)


def test_audiovisual_cues_align_within_one_frame_without_duplicate_transport_cues() -> None:
    sequence = audio.compile_sequence(json.loads(SONG_PATH.read_text(encoding="utf-8")))
    alignment = audio.audiovisual_alignment(sequence, frame_rate=60)
    assert alignment["within_one_frame"] is True
    cues = audio.cue_samples(sequence)
    assert len(cues) == len(sequence.notes)
    transport = audio.TransportCues()
    assert transport.cue("flash") is True
    assert transport.cue("flash") is False
    transport.reset()
    assert transport.cue("flash") is True
    assert audio.semantic_hash(json.loads(SONG_PATH.read_text(encoding="utf-8"))) == audio.semantic_hash(json.loads(SONG_PATH.read_text(encoding="utf-8")))


def _compile_native(tmp_path: Path, source: str, name: str) -> Path:
    configured=os.environ.get("CXX")
    compiler=shutil.which(configured) if configured else (shutil.which("c++") or shutil.which("g++") or shutil.which("clang++") or shutil.which("cl"))
    if compiler is None:
        pytest.skip("shared procedural-audio contract requires a C++20 compiler")
    output = tmp_path / (name + ".exe" if os.name == "nt" else name)
    inputs = [
        str(REPO_ROOT / "src/audio/procedural_audio.cpp"),
        str(REPO_ROOT / source),
    ]
    if Path(compiler).stem.lower() == "cl":
        command = [compiler, "/nologo", "/std:c++20", "/O2", f"/I{REPO_ROOT / 'src'}",
                   *inputs, f"/Fe:{output}"]
    else:
        command = [compiler, "-std=c++20", "-Wall", "-Wextra", "-Werror", "-fno-exceptions",
                   "-fno-rtti", "-O2", "-I", str(REPO_ROOT / "src"), *inputs, "-o", str(output)]
    subprocess.run(command, cwd=tmp_path, check=True, capture_output=True, text=True)
    return output


def test_shared_cpp_decoder_reaches_v2_instruments_filter_pan_bus_and_automation(
    tmp_path: Path,
) -> None:
    executable = _compile_native(tmp_path, "tests/nw13_audio_payload.cpp", "nw13_audio_payload")
    sequence = audio.compile_sequence(json.loads(SONG_PATH.read_text(encoding="utf-8")))
    payload = tmp_path / "hotel.nwas"
    payload.write_bytes(audio.compile_to_nwas(sequence))
    completed = subprocess.run([str(executable), str(payload)], capture_output=True, text=True, check=False)
    assert completed.returncode == 0, completed.stderr
    assert "version=2 instruments=4 notes=30 automation=2" in completed.stdout
    assert "chunked_equal=1" in completed.stdout
    assert "pcm_nonzero=" in completed.stdout
    hash_line = next(line for line in completed.stdout.splitlines() if line.startswith("pcm_fnv64="))
    assert hash_line != "pcm_fnv64=0000000000000000"


def test_shared_cpp_contract_selects_waveforms_pan_envelope_filter_and_automation(
    tmp_path: Path,
) -> None:
    executable = _compile_native(tmp_path, "tests/nw13_audio_contract.cpp", "nw13_audio_contract")
    completed = subprocess.run([str(executable)], capture_output=True, text=True, check=False)
    assert completed.returncode == 0, completed.stderr


def test_nwas_v2_travels_through_the_shared_package_and_export_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import nw05_export as export
    import nwp_package as nwp
    from test_nw05_export import _make_dxc

    monkeypatch.setenv("NODEWERK_NW03_TEST_DIGEST", "1")
    song_document = json.loads(SONG_PATH.read_text(encoding="utf-8"))
    payload = audio.compile_to_nwas(song_document)
    assert audio_song.decode_song(payload)["version"] == 2
    assert export.read_audio_song(str(SONG_PATH)) == payload
    dxc = _make_dxc(tmp_path / "toolchain")
    result = export.export_graph(
        REPO_ROOT / "fixtures" / "nw13" / "hotel_corridor.nwgraph",
        tmp_path / "export",
        allow_test_payloads=True,
        dxc_executable=dxc,
        audio_song_payload=payload,
        settings=export.ExportSettings(byte_ceiling=64 * 1024 * 1024),
    )
    artifact = result.artifacts[nwp.COMMON_PROFILE_ID]
    decoded = nwp.decode_package(artifact.package_bytes)
    assert decoded.audio_song == payload
    assert artifact.manifest["audio"]["channels"] == 2
    assert audio_song.decode_song(decoded.audio_song)["version"] == 2
    assert nwp.encode_package(decoded) == artifact.package_bytes


def test_cpp_package_reader_accepts_nwas_v2_when_compiler_available(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _package_round_trip(tmp_path, monkeypatch, extended=False)


def test_cpp_package_reader_accepts_nwas_v3_when_compiler_available(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _package_round_trip(tmp_path, monkeypatch, extended=True)


def _package_round_trip(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *, extended: bool) -> None:
    compiler = shutil.which("c++") or shutil.which("g++") or shutil.which("clang++")
    if compiler is None:
        pytest.skip("cross-language NWAS v2 package parity requires a C++ compiler")
    import nw05_export as export
    import nwp_package as nwp
    from test_nw05_export import _make_dxc

    monkeypatch.setenv("NODEWERK_NW03_TEST_DIGEST", "1")
    song = json.loads(SONG_PATH.read_text(encoding="utf-8"))
    if extended:
        song["tracks"][0]["bus"] = "pitched-foley"
    payload = audio.compile_to_nwas(song)
    assert audio_song.decode_song(payload)["version"] == (3 if extended else 2)
    result = export.export_graph(
        REPO_ROOT / "fixtures" / "nw13" / "hotel_corridor.nwgraph",
        tmp_path / "export",
        allow_test_payloads=True,
        dxc_executable=_make_dxc(tmp_path / "toolchain"),
        audio_song_payload=payload,
        settings=export.ExportSettings(byte_ceiling=64 * 1024 * 1024),
    )
    package_bytes = result.artifacts[nwp.COMMON_PROFILE_ID].package_bytes
    package_path = tmp_path / "video.nwp"
    import nw10_compact
    compact = nw10_compact.encode_compact(package_bytes).bytes
    restored = nw10_compact.decode_compact(compact)
    assert restored == package_bytes and nwp.decode_package(restored).audio_song == payload
    package_path.write_bytes(restored)
    harness = tmp_path / "harness.cpp"
    harness.write_text(
        '#include "nwp_format.h"\n'
        "#include <cstdio>\n"
        "#include <fstream>\n"
        "#include <iterator>\n"
        "#include <vector>\n"
        "int main(int argc, char** argv) {\n"
        "  if (argc < 3) return 2;\n"
        "  std::ifstream in(argv[1], std::ios::binary);\n"
        "  std::vector<std::uint8_t> data((std::istreambuf_iterator<char>(in)),\n"
        "                                 std::istreambuf_iterator<char>());\n"
        "  nw::package::Package package;\n"
        "  std::vector<nw::package::Diagnostic> diagnostics;\n"
        "  if (!nw::package::DecodePackage(data.data(), data.size(), package, diagnostics)) {\n"
        "    for (const auto& d : diagnostics) std::fprintf(stderr, \"%s: %s\\n\", d.code.c_str(), d.message.c_str());\n"
        "    return 3;\n"
        "  }\n"
        "  diagnostics.clear();\n"
        "  auto encoded = nw::package::EncodePackage(package, diagnostics);\n"
        "  if (encoded.empty()) return 4;\n"
        "  std::ofstream out(argv[2], std::ios::binary);\n"
        "  out.write(reinterpret_cast<const char*>(encoded.data()), static_cast<std::streamsize>(encoded.size()));\n"
        "  return out.good() ? 0 : 5;\n"
        "}\n",
        encoding="utf-8",
    )
    executable = tmp_path / ("nwp_harness.exe" if os.name == "nt" else "nwp_harness")
    subprocess.run(
        [
            compiler,
            "-std=c++20",
            "-O1",
            "-I",
            str(REPO_ROOT / "src" / "package"),
            str(harness),
            str(REPO_ROOT / "src" / "package" / "nwp_format.cpp"),
            "-o",
            str(executable),
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    output_path = tmp_path / "cpp.nwp"
    completed = subprocess.run(
        [str(executable), str(package_path), str(output_path)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr
    assert output_path.read_bytes() == package_bytes



def test_offline_writer_preserves_v2_stereo_pan(tmp_path: Path) -> None:
    import wave

    instrument = _instrument("lead", "sine", pan=-1.0)
    sequence = _sequence([instrument], [_note("first", "lead", duration=4800)], duration=4800)
    payload = tmp_path / "song.nwas"
    payload.write_bytes(audio.compile_to_nwas(sequence))
    executable = _compile_native(tmp_path, "fixtures/audio/offline.cpp", "nw13_offline")
    wav_path = tmp_path / "song.wav"
    subprocess.run([str(executable), str(payload), str(wav_path), str(tmp_path / "frame-plan.csv")],
                   check=True, timeout=20)
    with wave.open(str(wav_path), "rb") as output:
        assert (output.getnchannels(), output.getframerate(), output.getnframes()) == (2, 48000, 4800)
        pcm = output.readframes(4800)
    samples = struct.unpack("<9600h", pcm)
    assert any(samples[::2])
    assert not any(samples[1::2])


def test_sparse_10000_note_preflight_and_half_open_polyphony():
    document = _sequence([_instrument("i", "sine")], [
        _note(str(i), "i", tick=3*i, duration=3) for i in range(10000)
    ], duration=30000)
    document["budget"] = {"max_voices": 1}
    assert len(audio.compile_sequence(document).notes) == 10000
    document["tracks"][0]["notes"][9998]["duration"] = 4
    with pytest.raises(audio.AudioError) as exc:
        audio.compile_sequence(document)
    assert exc.value.diagnostics[0]["voices"] == 2


def test_extended_nwas_clips_curves_and_native_playback(tmp_path):
    import wave
    instruments = [_instrument(f"inst{i}", "triangle", pan=(-1 if i==79 else 1)) for i in range(80)]
    # A repeated audible left-channel impulse. Nine other buses have real
    # overlapping, hard-right notes but zero gain automation. No silent drops.
    d = _sequence(instruments, [], duration=160000)
    d["tracks"][0].update(bus="solo", clips=[{"pattern":"call","start_tick":0,"repeat":10000}])
    d["patterns"] = [{"id":"call","length_ticks":16,
        "notes":[_note("hit","inst79",duration=8)]}]
    for i in range(9):
        d["tracks"].append({"id":f"t{i}","bus":f"muted{i}",
                            "notes":[_note("n",f"inst{i}",duration=12000)]})
        d["automation"].append({"bus":f"muted{i}", "keys":[{"tick":0,"value":0},{"tick":16,"value":0}]})
    d["automation"].append({"bus":"solo","keys":[{"tick":i*10,"value":1} for i in range(100)]})
    schema=json.loads(SCHEMA_PATH.read_text())
    validate_instance(d,schema,schema)
    raw = audio.compile_to_nwas(d)
    decoded = audio_song.decode_song(raw)
    assert (decoded["version"],len(decoded["notes"]),len(decoded["instruments"]),len(decoded["automation"])) == (3,10009,80,10)
    assert len(decoded["automation"][-1]["keys"]) == 100
    assert decoded["notes"][-1]["tick"] == 9999*16
    payload, wav = tmp_path/"score.nwas",tmp_path/"render.wav"
    payload.write_bytes(raw)
    exe=_compile_native(tmp_path, "fixtures/audio/offline.cpp","offline_scalable")
    subprocess.run([str(exe),str(payload),str(wav),str(tmp_path/"plan.csv")],check=True,timeout=20)
    with wave.open(str(wav),"rb") as w:
        assert w.getnchannels() == 2
        samples=struct.unpack("<320000h",w.readframes(w.getnframes()))
    assert not any(samples[1::2])
    left=samples[::2]
    assert all(any(left[16*i:16*i+8]) and not any(left[16*i+8:16*i+16]) for i in range(10000))
    bad=bytearray(raw)
    struct.pack_into("<I",bad,16,0xffffffff)
    with pytest.raises(ValueError):
        audio_song.decode_song(bytes(bad))
    payload.write_bytes(bad)
    assert subprocess.run([str(exe),str(payload),str(wav),str(tmp_path/"bad.csv")],timeout=5).returncode != 0
    # Real authored score and production manifest builder -> Studio authorization.
    # The artifact wrapper is synthetic; this is not physical WASAPI coverage.
    from types import SimpleNamespace
    import nw05_export
    import nw08_preview
    import hashlib
    dense=_sequence([_instrument("voice","triangle")],[
        _note(f"voice{i}","voice",duration=1000,velocity=.01) for i in range(65)])
    dense["budget"]={"max_voices":64}
    with pytest.raises(audio.AudioError,match="voice overflow"):
        audio.compile_to_nwas(dense)
    dense["budget"]["max_voices"]=65
    dense_payload=audio.compile_to_nwas(dense)
    manifest={"timeline":{},"retained":{}}
    nw05_export._attach_audio_manifest(manifest,dense_payload)
    artifact=SimpleNamespace(package=SimpleNamespace(audio_song=dense_payload),manifest=manifest)
    assert nw08_preview._preview_voice_budget(artifact)==65
    manifest["audio"]["active_voice_budget"]=64
    with pytest.raises(nw08_preview.PreviewError,match="voice authorization"):
        nw08_preview._preview_voice_budget(artifact)
    manifest["audio"]["active_voice_budget"]=65
    manifest["audio"]["song_sha256"]=hashlib.sha256(raw).hexdigest()
    with pytest.raises(nw08_preview.PreviewError,match="voice authorization"):
        nw08_preview._preview_voice_budget(artifact)
    d["tracks"][0]["clips"][0]["repeat"]=1000000000
    d["duration_ticks"]=16000000000
    with pytest.raises(audio.AudioError,match="memory overflow"):
        audio.compile_to_nwas(d)


def test_nw20_opt_in_trajectory_synthesis(tmp_path):
    """Audio controls, native CLI, and malformed envelopes; no original recording."""
    import wave
    duration=12000
    tones=(duration+959)//960+1
    noise=(duration+239)//240+1
    raw=bytearray(struct.pack("<4s9I",b"NWAB",1,48000,duration,960,240,48,1,tones,noise))
    raw.extend(struct.pack("<HH",3300,6500))
    for i in range(tones):
        raw.extend(struct.pack("<BBIHHh",1,0,440000,12000+i*180,5000,3072))
    for i in range(noise):
        raw.extend(struct.pack("<HHh",0,1000 if 14<=i<=18 else 20,30000))
    raw=bytes(raw)
    bank=tmp_path/"B.nwab"
    bank.write_bytes(raw)
    exe=_compile_native(tmp_path,"fixtures/audio/offline.cpp","offline_AB")
    wav=tmp_path/"render.wav"
    plan=tmp_path/"plan.csv"
    proc=subprocess.run([exe,"--trajectory",bank,wav,plan],check=True,capture_output=True,text=True)
    assert "CLIPPED_SAMPLES=0" in proc.stdout
    with wave.open(str(wav)) as reader:
        assert (reader.getframerate(),reader.getnchannels(),reader.getnframes())==(48000,2,duration)
        pcm=struct.unpack("<"+"h"*(duration*2),reader.readframes(duration))
    assert max(map(abs,pcm[::2]))>1500 and pcm[::2]!=pcm[1::2]
    first=wav.read_bytes()
    subprocess.run([exe,"--trajectory",bank,wav,plan],check=True)
    assert wav.read_bytes()==first
    # NWAB never masquerades as production NWAS and rejects invalid wire clocks,
    # truncation, noncanonical extra data, and a damaged marker.
    assert subprocess.run([exe,bank,wav,plan]).returncode==70
    for damaged in (raw[:-1],raw+b"x",b"XXXX"+raw[4:],raw[:8]+struct.pack("<I",44100)+raw[12:]):
        bank.write_bytes(damaged)
        assert subprocess.run([exe,"--trajectory",bank,wav,plan]).returncode==70
    # Production prefix wraps precisely the same procedural input, not a PCM capture.
    production=struct.pack("<4sIQ",b"NWAS",4,duration)+raw
    bank.write_bytes(production)
    result=subprocess.run([exe,bank,wav,plan],check=True,capture_output=True,text=True)
    assert "NWAS_V4_CLIPPED_SAMPLES=0" in result.stdout and wav.read_bytes()==first
    assert audio_song.decode_song(production)=={"version":4,"duration_ticks":duration,
          "oscillator_peak":1,"noise_bands":1,"peak_voices":3}
    for damaged in (production[:-1],production+b"x",
                    production[:8]+struct.pack("<Q",duration+1)+production[16:],
                    production[:18]+b"AS"+production[20:]):
        with pytest.raises(ValueError):
            audio_song.decode_song(damaged)
        bank.write_bytes(damaged)
        assert subprocess.run([exe,bank,wav,plan]).returncode==70


def test_package_bound_rejects_repeated_score_before_materialization(monkeypatch):
    from nwp_package import MAX_SECTION_BYTES
    def repeated(count):
        document = _sequence([_instrument("lead", "sine")], [], duration=count)
        document["patterns"] = [{"id": "p", "length_ticks": 1,
                                 "notes": [_note("n", "lead", duration=1)]}]
        document["tracks"][0]["clips"] = [{"pattern": "p", "start_tick": 0, "repeat": count}]
        document["budget"] = {"max_memory_bytes": 256 * 1024 * 1024}
        return document

    def forbidden(*args, **kwargs):
        pytest.fail("unrepresentable repeated notes were materialized")

    # The real 16 MiB boundary, including the scalable header and instrument.
    fixed = audio_song.NWAS_V3_HEADER.size + audio_song.NWAS_V2_INSTRUMENT.size
    row = audio_song.NWAS_V3_NOTE.size
    fitting = (MAX_SECTION_BYTES - fixed) // row
    assert fitting == 599183
    with monkeypatch.context() as patch:
        patch.setattr(audio, "_materialize_tracks", forbidden)
        for count in (1_000_000, fitting + 1, 599185):
            with pytest.raises(audio.AudioError, match="audio package section overflow") as error:
                audio.compile_to_nwas(repeated(count), max_encoded_bytes=MAX_SECTION_BYTES)
            assert error.value.diagnostics[0]["bytes"] == fixed + count * row
        document = repeated(fitting)
        document["automation"] = [{"bus": "music", "keys": [
            {"tick": 0, "value": 1.0}, {"tick": fitting, "value": 0.5}]}]
        with pytest.raises(audio.AudioError, match="audio package section overflow") as error:
            audio.compile_to_nwas(document, max_encoded_bytes=MAX_SECTION_BYTES)
        assert error.value.diagnostics[0]["bytes"] == (fixed + fitting * row
            + audio_song.NWAS_V3_CURVE.size + 2 * audio_song.NWAS_V3_KEY.size)
        with pytest.raises(audio.AudioError, match="audio package section overflow"):
            audio.expanded_tracks(repeated(599185), max_encoded_bytes=MAX_SECTION_BYTES)
        with pytest.raises(audio.AudioError, match="uint32"):
            audio.compile_to_nwas(repeated(2**32), max_encoded_bytes=MAX_SECTION_BYTES)
        document = repeated(1000)
        document["budget"]["max_memory_bytes"] = 4096
        with pytest.raises(audio.AudioError, match="audio memory overflow"):
            audio.compile_to_nwas(document, max_encoded_bytes=MAX_SECTION_BYTES)

        # A fitting boundary must not be spuriously rejected. Stop at the
        # materialization boundary instead of allocating 599183 dictionaries.
        class ExpansionReached(Exception):
            pass
        def reached(plans):
            raise ExpansionReached
        patch.setattr(audio, "_materialize_tracks", reached)
        with pytest.raises(ExpansionReached):
            audio.compile_to_nwas(repeated(fitting), max_encoded_bytes=MAX_SECTION_BYTES)
    # A smaller fitting repeated score actually traverses the encoder/decoder.
    document = repeated(65)
    document["automation"] = [{"bus": "music", "keys": [
        {"tick": 0, "value": 1.0}, {"tick": 65, "value": 0.5}]}]
    original = audio.compile_to_nwas(document)
    assert audio.decode_nwas(original)["duration_ticks"] == 65
    assert audio.compile_to_nwas(document, max_encoded_bytes=len(original)) == original
    with pytest.raises(audio.AudioError, match="audio package section overflow"):
        audio.compile_to_nwas(document, max_encoded_bytes=len(original)-1)


@pytest.mark.parametrize("scalable", ["notes", "bus", "automation", "duration", "instruments", "envelope", "legacy"])
def test_package_bound_exact_layout_and_standalone_bytes(scalable):
    from nwp_package import MAX_SECTION_BYTES
    count = 65 if scalable == "notes" else 1
    duration = audio_song.MAX_SONG_TICKS + 1 if scalable == "duration" else 1000
    document = _sequence([_instrument("lead", "sine")],
                         [_note(str(i), "lead", tick=i, duration=1) for i in range(count)],
                         duration=duration)
    if scalable == "bus":
        document["tracks"][0]["bus"] = "additional"
    if scalable == "automation":
        document["automation"] = [{"bus": "music", "keys": [
            {"tick": i, "value": 0.5} for i in range(65)]}]
    if scalable == "instruments":
        document["instruments"].extend(_instrument(f"i{i}", "sine") for i in range(64))
    if scalable == "envelope":
        document["instruments"][0]["envelope"]["attack_ticks"] = audio_song.MAX_SONG_TICKS + 1
    original = audio.compile_to_nwas(document)
    assert audio.decode_nwas(original)["duration_ticks"] == duration
    assert int.from_bytes(original[4:8], "little") == (2 if scalable == "legacy" else 3)
    assert audio.compile_to_nwas(document, max_encoded_bytes=MAX_SECTION_BYTES) == original
    assert audio.compile_to_nwas(document, max_encoded_bytes=len(original)) == original
    for value in (document, audio.compile_sequence(document)):
        with pytest.raises(audio.AudioError, match="audio package section overflow"):
            audio.compile_to_nwas(value, max_encoded_bytes=len(original)-1)
