"""Validation of editable NW-24 audio, WAV, FLAC, ordinary Studio score hook."""
from pathlib import Path
import argparse
import hashlib
import json
import re
import sys
import wave

pa=argparse.ArgumentParser(description=__doc__)
pa.add_argument("repo",type=Path);pa.add_argument("candidate",type=Path)
o=pa.parse_args()
r=o.repo.resolve();d=o.candidate.resolve()
sys.path.insert(0,str(r/"tools"))
import audio_song
import nw13_audio
import nw05_export
import nw08_studio

score=d/"galloping_horse.song.json"
raw=(d/"galloping_horse.nwas").read_bytes()
doc=json.loads(score.read_bytes())
artifact=nw13_audio.compile_to_nwas(doc)
assert raw==artifact
decoded=audio_song.decode_song(raw)
dur=decoded["duration_ticks"]
assert decoded["version"]==3 and dur==11717632 and doc["tick_rate_hz"]==48000
assert set(doc)=={"format","version","duration_ticks","tick_rate_hz","instruments","tracks","automation","budget"}
assert set().union(*(set(n) for t in doc["tracks"] for n in t["notes"]))=={
    "tick","duration","frequency_millihz","velocity","instrument"
}
assert all(re.fullmatch(r"[A-Za-z0-9_:-]+",n["id"]) for n in doc["instruments"])
assert {i["waveform"] for i in doc["instruments"]}=={"sine","saw","square","triangle","noise"}
inst={i["id"]:i for i in doc["instruments"]}
for track in doc["tracks"]:
    for n in track["notes"]:
        e=inst[n["instrument"]]["envelope"]
        assert sum(max(e[key],1) for key in ("attack_ticks","decay_ticks","release_ticks"))<=n["duration"]
        assert n["tick"]+n["duration"]<=dur
assert audio_song.peak_voices(decoded)<=64
for a in doc["automation"]:
    assert all(l["tick"]<r["tick"] for l,r in zip(a["keys"],a["keys"][1:]))
    assert a["keys"][-1]=={"tick":dur,"value":0.0}

# Test actual Studio score selection/configuration and real normal export
# compiler against an unmodified non-film fixture graph. No GUI/D3D12/WASAPI.
app=nw08_studio.create_application(r/"fixtures/audio/sync_flash.nwgraph",
    export_settings={"audio_song_path":str(score)},width=256,height=144)
assert app.audio_score_budget()==doc["budget"]
copy=d/"studio-score-copy.json"
copy.unlink(missing_ok=True)
app.save_audio_score_budget_as(copy,doc["budget"])
assert Path(app.export_settings["audio_song_path"])==copy
assert nw05_export.read_audio_song(str(copy),film_document=app.session.document)==raw

def read_wav(f):
    with wave.open(str(f),"rb") as w:
        assert (w.getframerate(),w.getnchannels(),w.getsampwidth(),w.getnframes())==(48000,2,2,dur)
        pcm=w.readframes(dur+1)
        assert not w.readframes(1)
    return pcm

wav=d/"galloping_horse.wav"
main=read_wav(wav)
assert main==read_wav(d/"repeat.wav")
assert main==(d/"irregular.raw").read_bytes()
assert main==(d/"flac.raw").read_bytes()
assert len(main)==dur*4
expected=[f"{i},{i*800},{i*800}" for i in range((dur+799)//800)]
assert (d/"frames.csv").read_text().splitlines()==["frame,tick,sample",*expected]
assert (d/"frames.csv").read_bytes()==(d/"repeat.csv").read_bytes()
assert doc["tracks"] and all(n["velocity"]>0 for t in doc["tracks"] for n in t["notes"])
def sha(x):return hashlib.sha256(x).hexdigest()
print(json.dumps({"duration_ticks":dur,"native_stream_pcm_sha256":sha(main),"wav_sha256":sha(wav.read_bytes()),
 "lossless_flac_sha256":sha((d/"galloping_horse.flac").read_bytes()),"nwas_sha256":sha(raw),
 "nwas_bytes":len(raw),"score_sha256":sha(score.read_bytes()),"events":len(decoded["notes"]),
 "peak_voices":audio_song.peak_voices(decoded),"instruments":len(inst),
 "all_note_envelope_fit":True,"studio_authored_song_selection_compilation":True,"replay_exact":True,
 "irregular_native_render_exact":True,"flac_round_trip_exact":True,"frame_plan_exact":True},indent=2))
