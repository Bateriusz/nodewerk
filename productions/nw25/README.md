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
No workflow changes are required.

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
