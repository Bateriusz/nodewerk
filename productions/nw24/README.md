# Galloping Horse: procedural audio (NW-24)

This is the selected full-length audio version for the later Galloping Horse
sample. Nodewerk synthesizes it from editable NWAS4 oscillator and noise
controls. No recording, stems, waveforms, playback binary, or rendered
audio are included, and this change adds no shipping build target.

The controls use the same fitting method as [The Cube version B](../../docs/nw20/score.md).
Tonal frequency, gain and stereo-relative phase keys appear every 960 samples
(20 ms). Independently synthesized stereo residual noise uses seven bands and
keys every 240 samples (5 ms). No absolute source phase is carried into
playback. The 11 control blocks share one clock and never reset synthesis.
Their `sopho-b-control-XX.json` filenames are mandated by the stock manifest
schema; each file in this directory belongs to Galloping Horse.

The exact exclusive end is **11,717,632 stereo frames at 48 kHz**
(4:04.117333), with no separate tail or coda. The accepted native NWAS4
is 4,003,627 bytes and its SHA-256 is
`e47a38f46f6c90cc404092eb0e7cea21aa4efa0a17c6d9a2cd156d5f9facbc99`.
Peak synthesis work is 30 simultaneous oscillator lanes plus two filter
paths per band (44 total). The accepted native local replay had zero
clipped samples. That does not constitute a real-time endpoint test.

## Compile, replay and optionally export FLAC

From the repository root with Python and a C++20 toolchain:

```sh
mkdir -p build/nw24
python productions/nw24/build_score.py compile \
  --manifest productions/nw24/score/galloping_horse.song.json \
  --native build/nw24/galloping_horse.nwas
c++ -std=c++20 -O3 -DNDEBUG -Isrc src/audio/procedural_audio.cpp \
  fixtures/audio/offline.cpp -o build/nw24/nw_audio_offline
c++ -std=c++20 -O3 -DNDEBUG -Isrc src/audio/procedural_audio.cpp \
  productions/nw24/verify_candidate.cpp -o build/nw24/verify_replay
python productions/nw24/verify_candidate.py \
  --offline build/nw24/nw_audio_offline --replay build/nw24/verify_replay
```

Append `--flac build/nw24/galloping_horse.flac` to the last command if
FFmpeg is installed. It creates a new file only after comparing the
lossless decode to the native PCM. The verifier checks the approved
compiled identity, two complete native replays, sample plan, irregular
render blocks, reset, nonzero start, bounded recovery and exact terminal
behavior. Compilation and native rendering need neither the original
source nor FFmpeg. The separate **Sample audio audition** check publishes lossless PCM16 WAV.
Download the artifact named for the exact PR head and attempt. The
`nw24/` folder holds `candidate.wav`, this README and `receipt.json`; its
approved PCM SHA-256 is `0babe373cf8f987f49ac069b5f4f907b9db5d4513dc5e980dedccabe0c5729d5`.
The receipt records the native render time, input identity, output identity and frame plan.

## Edit or bind the score

`build_score.py unpack` reconstructs a single JSON file from the manifest
and control blocks (NumPy is needed for the stock text writer).
Tonal rows contain `[lane, frequency_millihertz, gain_l_q15, gain_r_q15,
relative_phase_q16_turns]`; residual rows contain `[gain_l_q15, gain_r_q15,
correlation_q15]` in the manifest's band order.

```sh
python productions/nw24/build_score.py unpack \
  --manifest productions/nw24/score/galloping_horse.song.json \
  --editable build/nw24/editable.json
# After deliberate edits, stage into a new directory:
python productions/nw24/build_score.py stage \
  --editable build/nw24/editable.json --score-folder build/nw24/edited_score \
  --native build/nw24/edited.nwas
```

The normal editable whole-film composition reader takes the manifest and
its controls as sibling project assets. A future graph's `nw.film.score`
node binds that manifest and the compiled NWAS4 hash, and its visual
timeline must end at exactly the score endpoint. An edited score has
a different identity and will deliberately fail the approved-score
verifier until a new version is accepted. No visual graph is introduced
here, and the standalone legacy score picker is not a v4 authoring path.

## Clock and fidelity notes

The onset grid is approximately 175 BPM (or 87.5 counted half-time); the
strongest repeated grouping was about 1.37 s. The first and second main
entries are near 43.96 s (tick 2,110,080) and 131.72 s (tick 6,322,560).
The 87.84–109.77 s interval is a quieter middle passage and 240.04 s
(tick 11,521,920) is a useful ending check. These are comparison points on
the sample clock, not a hard-coded beat or loop quantization in the score.

With separately supplied listening material, compare those four windows
and the beginning side-by-side at equal loudness. Use a meter and reduce
the louder signal rather than boosting or clipping the quieter one. The
raw native candidate measures −15.2 LUFS at −0.3 dBTP; match on the listening
copies only, not the authored controls.

In a local fixed-window objective comparison, level-normalized six-band
error was 0.61 dB, chroma cosine 0.984 and onset F1 0.833 at ±40 ms.
All three improved from the previous note-based candidate. The opening
and terminal levels still differ from the supplied source and one-second
stereo correlation can be negative near the end. These measurements do
not establish perceptual identity, separation of all audible layers, or
Windows endpoint behavior.

For reproducible source-private, level-matched excerpts, follow the [full fitting and A/B guide](https://github.com/Bateriusz/nodewerk/blob/aeff83c7d7036cc910b2bef870b1ce104542fd95/docs/procedural-audio-cube-b.md#4-compare-at-the-same-loudness) using the sample-clock landmarks above. Never include the reference in a downloadable audition.
