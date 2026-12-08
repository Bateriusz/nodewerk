# NW-25: Black Hole Gargantua procedural score

This directory contains the selected full soundtrack score for the future
Black Hole Gargantua Nodewerk sample. It uses the same continuous-oscillator
and seven stereo residual-noise-band fitter as The Cube's B score. It does
not use note-event reconstruction, sample playback, or a separately recorded
soundtrack. The source recording and rendered audio are not in the repository.

- 48,000 Hz stereo output; 21,702,113 sample-clock ticks (452.127354 seconds).
- Tone controls every 960 ticks; noise controls every 240 ticks.
- Each tone record is [slot, frequency in millihertz, left amplitude Q15,
  right amplitude Q15, right-minus-left phase in signed Q16 turns].
- Each noise-band record is [left RMS Q15, right RMS Q15, stereo correlation Q15].
- The player maintains oscillator phase and synthesizes deterministic band-limited
  noise. The fitted controls do not store source waveform samples or absolute phase.

## Compile and listen

Use the repository's existing NWAS4 composition reader and native offline
renderer; the original recording is not needed. From the repository root:

```sh
cmake -S . -B build-audio -DNW_ENFORCE_PINNED_TOOLCHAIN=OFF -DNW_BUILD_AUDIO=ON -DCMAKE_BUILD_TYPE=Release
cmake --build build-audio --config Release --target nw_audio_offline
python -c 'import json,sys; from pathlib import Path; sys.path.insert(0,"tools"); import audio_trajectory as a; d=Path("productions/nw25"); Path("build-audio/gargantua.nwas").write_bytes(a.compile_authored(json.loads((d/"gargantua.song.json").read_bytes()), lambda name, limit: json.loads((d/name).read_bytes())))'
build-audio/nw_audio_offline build-audio/gargantua.nwas build-audio/gargantua.wav build-audio/gargantua-frame-plan.csv
```

On Windows, use the Release executable produced by the selected CMake
generator. The expected NWAS4 SHA-256 is
`55eecdf5cfba90c80644f193dfde3a5579e6787ba1c6e93104cb6fc93b5b90b8`.
The dedicated **Sample audio audition** check uploads the exact verified native
PCM16 WAV, this README and a source/run receipt. Download the artifact named
for the PR head and attempt, then open `nw25/candidate.wav`. Only the ordinary
shared audition workflow runs here: no engine or workflow changes are needed.

## Use in a later Studio composition

Keep `gargantua.song.json` and all its peer controls next to the future
`.nwgraph`. Attach an `nw.film.score@1.0.0` node with the manifest path and
the expected score SHA above, and bind `score.out` as the composition score
input. End the last visual cut at tick **21,702,113**; the score already
includes the final decay and needs no added silence. The historical
`sopho-b-control-XX.json` filenames are mandated by the current loader;
all files here belong to Gargantua and are not interchangeable with another
score's controls. The ordered manifest and regenerated digests must match
after editing. This change contains no visual graph, standalone runnable
target, or release packaging.


## Music-clock landmarks and prospective picture anchors

At 48 kHz a tick is one stereo sample frame. The exclusive end is 21,702,113;
neither the small MP3 container padding nor extra tails belong on this timeline.
The following are measured reference accents, **not inferred barlines or
instrument labels**. For reproducibility each marker is the start of the
highest-energy nonoverlapping 100 ms stereo RMS bin in the indicated search
range. The proposed picture column is not part of the score.

| Search (s) | Tick | Seconds | Possible visual anchor |
|---|---:|---:|---|
| 0–45 | 1,680,000 | 35.0 | First approach emphasis |
| 45–105 | 3,537,600 | 73.7 | Reveal the disk |
| 105–165 | 5,395,200 | 112.4 | Move closer |
| 165–230 | 10,377,600 | 216.2 | Stronger lensing |
| 230–295 | 11,284,800 | 235.1 | Begin a contrasting camera passage |
| 295–360 | 15,134,400 | 315.3 | Change viewing angle |
| 360–425 | 19,209,600 | 400.2 | Final high-energy accent |
| 425–452 | 20,481,600 | 426.7 | Falling energy leading to the tail |
| end | 21,702,113 | 452.127354 | Stop; no loop or added silence |

A 20 ms positive log-energy-change autocorrelation of the reference has
recurring lags of about 0.48 and 0.94 seconds in the middle/later passages:
roughly 125 subdivisions/minute or 64 longer pulses/minute. The meter and
exact beat phase are not proven by this observation. Do not quantize the
piece or drive picture from a separate fixed-BPM clock.

## Private, level-matched A/B and remaining differences

Use the [sample-accurate A/B procedure](../../docs/procedural-audio-cube-b.md#4-compare-at-the-same-loudness)
on the separately held reference and the lossless candidate. Compare these
half-open pairs `[start_tick,end_tick)`, exactly 480,000 frames per pair:

- Opening (8–18 s): [384000, 864000).
- Early strong passage (72–82 s): [3456000, 3936000).
- Middle (212–222 s): [10176000, 10656000).
- Quieter contrasting passage (282–292 s): [13536000, 14016000).
- Tail (429–439 s): [20592000, 21072000).

For each pair, decode at 48 kHz; measure each excerpt's integrated LUFS and
true peak, then apply one constant gain per arm to the same target with
at least 3 dB true-peak headroom. Remeasure the clips, do not normalize the
score, and keep the private reference and its excerpts out of CI/Git.

The unnormalized middle 212–222 s measures −8.88 dBFS stereo RMS in the
reference and −17.44 dBFS in the candidate; at 8–18 s the corresponding
levels are −19.61 and −31.66. Matching the loud section alone will thus
not match the opening dynamics. Left/right Pearson correlation is also
slightly higher in the candidate (0.916 vs 0.878 in the middle;
0.541 vs 0.494 at 282–292 s). These signal comparisons are not claims of
perfect instrumental or spatial separation. Compare the decays after
level matching; absolute phase and isolated instrument stems are not stored.

The complete approved score occupies 5,891,618 NWAS bytes. Two full native
offline renders on one Linux host took 4.63 and 4.72 seconds (render process
wall time, not time spent compiling); both produced approved PCM SHA-256
`d6cb06478efef3a46322b88c0bcf60c1011bbe71f0b897b4e022e23dacfe8e58`
with zero clipped samples. The CI receipt reports its actual runner timings.
This is not a Windows low-latency, hardware or real-time scheduling test.
