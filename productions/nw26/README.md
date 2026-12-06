# NW-26 procedural soundtrack

The approved soundtrack for NW-26 (#77) is a continuous fit of the complete reference mix using the same stock oscillator and residual-noise method as The Cube B. No source audio, sample playback, alternate hand-authored tracks, scene effects, or final audiovisual demo are included. The soundtrack's authoritative clock is 48,000 stereo frames per second, with an exclusive end at tick **10,939,392** (227.904 s). No time-stretch, extra coda, or mastering change has been applied.

`nw26.song.json` and ten adjacent control blocks are the editable, complete input to Nodewerk's existing NWAS v4 trajectory compiler. The `sopho-b-control-XX.json` filenames follow that compiler's historical naming contract; each of these files contains NW-26 controls. They partition authoring data, not playback: a single native stream carries oscillator and noise state across all block boundaries. Every 960 ticks, a tonal key records lane, frequency in millihertz, left/right gain, and relative stereo phase. Every 240 ticks, a residual row records left/right level and correlation for each of the seven bands listed in the manifest. The native synthesizer generates its own oscillator phase histories and noise. The fitted controls approximate the mix and do not promise isolated or sample-identical voices or instruments.

## Compile and listen without the reference

Run from the Nodewerk repository root with Python, CMake and a C++20 toolchain. This compiles the standard trajectory authoring schema; no MP3, decoder or analysis dependencies are needed.

```sh
cmake -S . -B build/nw26-audio -DCMAKE_BUILD_TYPE=Release -DNW_ENFORCE_PINNED_TOOLCHAIN=OFF -DNW_BUILD_AUDIO=ON
cmake --build build/nw26-audio --config Release --target nw_audio_offline
python - <<'PY'
import json
import sys
from pathlib import Path

sys.path.insert(0, "tools")
from audio_trajectory import compile_authored

folder = Path("productions/nw26")
manifest = json.loads((folder / "nw26.song.json").read_bytes())

def read_block(name, limit):
    block = folder / name
    if block.stat().st_size > limit:
        raise ValueError(f"Oversize control block: {name}")
    return json.loads(block.read_bytes())

Path("build/nw26-audio/nw26.nwas").write_bytes(compile_authored(manifest, read_block))
PY
build/nw26-audio/nw_audio_offline build/nw26-audio/nw26.nwas build/nw26-audio/nw26.wav build/nw26-audio/frames.csv
```

With a Visual Studio multi-config generator, run `build/nw26-audio/Release/nw_audio_offline.exe`. The unmodified controls compile to a **3,839,628-byte NWAS v4**, SHA-256 `a2d0db4cbc306138b789a4e97fda983aee40ded82552bd124a97fab0d39b4c4a`. Verified Linux native interleaved stereo PCM16 (little-endian), SHA-256 `34ef0d0120b7d4a61a60868195bcbc96646298fba19a9c5acd6320c6e0807f02`: exact duration, bit-identical across repeated renders and arbitrary callback sizes, with zero clamped samples. The native pipeline does not require the reference or any intermediary audio file.

## Synchronization landmarks

These are editorial anchors on the existing music clock, not new events or sound effects. The main pulse is approximately 89 BPM. Picture may slow, stop, or reverse independently while this score plays forward.

| Tick | Seconds | Musical landmark |
| ---: | ---: | --- |
| 7,248 | 0.151 | Opening pickup |
| 399,360 | 8.320 | Full opening riff |
| 1,046,400 | 21.800 | First phrase texture |
| 2,598,720 | 54.140 | Contrasting fuller phrase |
| 3,504,480 | 73.010 | Rhythmic statement resumes |
| 4,667,520 | 97.240 | Recurring high-energy phrase |
| 5,705,280 | 118.860 | Contrasting A-centered middle |
| 6,739,680 | 140.410 | Lower-register groove returns |
| 7,776,000 | 162.000 | Earlier texture returns |
| 8,811,840 | 183.580 | Late fuller phrase |
| 10,362,720 | 215.890 | Closing phrase |
| 10,770,720 | 224.390 | Last group and ringing decay |
| 10,939,392 | 227.904 | End (exclusive) |


## Listen, compare, and bind to the later sample

Download the artifact named for the current PR head and attempt in the
**Sample audio audition** check. The `nw26/` directory contains the complete
lossless `candidate.wav`, these instructions and `receipt.json`. To locally
compare against the separately held reference, use the [sample-accurate
A/B procedure](../../docs/procedural-audio-cube-b.md#4-compare-at-the-same-loudness),
with the same 48 kHz, half-open sample intervals on each arm:

| Passage | Seconds | Start tick | Exclusive end tick |
|---|---:|---:|---:|
| Opening riff | 8–18 | 384,000 | 864,000 |
| Fuller phrase | 54–64 | 2,592,000 | 3,072,000 |
| High-energy return | 97–107 | 4,656,000 | 5,136,000 |
| Lower-register groove | 140–150 | 6,720,000 | 7,200,000 |
| Closing phrase | 216–226 | 10,368,000 | 10,848,000 |

Use measured integrated LUFS to choose one constant gain per excerpt; retain
at least 3 dB true-peak headroom on both arms and remeasure. Do not compare
an independently peak-normalized reference against the unchanged quieter
synthesis, and never put reference clips in Git or CI.

Before matching, the 54–64 s excerpt measures −10.31 dBFS stereo RMS
(reference) versus −19.34 (candidate). Its left/right Pearson correlation
is 0.757 versus 0.783. At 216–226 s the figures are −10.96/−20.01 dBFS
and 0.710/0.738. The fit keeps the clock and broad dynamics, but is somewhat
quieter and more correlated in these passages. No source phase or discrete
vocal/stem recording survives; formants, words, texture and transient decay
must be judged by listening rather than inferred from the hashes. Two
native offline renders on one Linux host took 3.82/3.72 seconds for the
3,839,628-byte score (render process wall time, excluding compile, zero
clips). Hosted receipt reports the actual runner timings; real-time
Windows device/callback behavior is not established by this measurement.

**Proposed picture mapping, not authored actions.** On the forward music
clock, use the full riff at 399,360 for the teleport, the phrase at
1,046,400 for the hotel entrance, and the contrast at 2,598,720 for the
confrontation. The high-energy return at 4,667,520 could carry the slow,
freeze and brief reverse of picture only. Let the independent escape land
near 6,739,680 and the following reversal near 7,776,000. The phrase at
10,362,720 can introduce the closing title, clear at 10,939,392. These
are editorial proposals; they neither alter the score nor add sound effects.

Keep `nw26.song.json` and its ten peer files side by side as composition assets
near the future Studio `.nwgraph`. Set `nw.film.score@1.0.0`'s manifest asset
and compiled NWAS4 digest (above), and wire its score output to the composition
score input. Keep the final visual cut at the exclusive score endpoint. Do
not use the legacy standalone song picker or bind to the raw NWAB bank digest.
