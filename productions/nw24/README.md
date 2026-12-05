# Galloping Horse: procedural audio candidate

NW-24 is an audio-only draft for the later Galloping Horse sample. This source
contains note, timing, instrument, stereo and gain data. It does not contain
recorded audio, stems, or samples. The ordinary Nodewerk native renderer
synthesizes every audible candidate sample. No new player or engine operator
is needed for this candidate.

The 48 kHz score ends at sample 11,717,632 (4:04.117333); the inferred tempo
is about 175 BPM in four, with full entries around 43.96 and 131.72 seconds.
The arrangement JSON records the section cues and editable part events.
Synth timbres and envelope settings are in `build_score.py`; mix controls
are in `final-mix.json`.

## Build and audition

Run from the Nodewerk repository root with Python, CMake, a C++20 toolchain and
FFmpeg. Linux command names are shown; on Windows use the configured native
build with `NW_BUILD_AUDIO=ON` and the corresponding `.exe` targets.

```sh
WORK="$PWD/build/nw24-candidate"
cmake -S . -B "$WORK/native" -DCMAKE_BUILD_TYPE=Release \
  -DNW_ENFORCE_PINNED_TOOLCHAIN=OFF -DNW_BUILD_AUDIO=ON
cmake --build "$WORK/native" --target nw_audio_offline nw_audio_contract
"$WORK/native/nw_audio_contract"
python productions/nw24/build_score.py --repo . \
  --arrangement productions/nw24/galloping_horse.arrangement.json \
  --mix productions/nw24/final-mix.json --out "$WORK"
"$WORK/native/nw_audio_offline" "$WORK/galloping_horse.nwas" \
  "$WORK/galloping_horse.wav" "$WORK/frames.csv"
ffmpeg -v error -i "$WORK/galloping_horse.wav" -map_metadata -1 \
  -c:a flac "$WORK/galloping_horse.flac"
```

In Studio, set **Export Settings → Audio Song** to the generated
`galloping_horse.song.json`. Use the same audio song input for ordinary CLI
export and the section sample times in the arrangement for visual cues.

For a private level-matched A/B with the separate reference, attenuate the
reference by 11.2 dB before playback and leave this candidate unmodified.
Useful windows in seconds are 0.03–8, 24.60–33.60, 40.0–52.4,
87.84–101.60, 125.60–141.40, 225.10–237.55 and 236–244.117333.
The recording is not needed to build, test, or render the candidate.

## Local verification and limitations

The native output matched a second render, a render partitioned into irregular
blocks, and the FLAC round trip sample for sample. The candidate contains no
clipped PCM samples. 73 existing audio tests passed; the ordinary Studio
export compiler read the same generated NWAS. See the draft pull request for
current review and CI status. For the stand-alone checks:

```sh
"$WORK/native/nw_audio_offline" "$WORK/galloping_horse.nwas" \
  "$WORK/repeat.wav" "$WORK/repeat.csv"
ffmpeg -v error -i "$WORK/galloping_horse.flac" -f s16le "$WORK/flac.raw"
c++ -O3 -std=c++20 -Wall -Wextra -Werror -Isrc \
  productions/nw24/verify_candidate.cpp "$WORK/native/libnw_procedural_audio.a" \
  -o "$WORK/verify_candidate"
"$WORK/verify_candidate" "$WORK/galloping_horse.nwas" "$WORK/irregular.raw"
python productions/nw24/verify_candidate.py . "$WORK"
```

This revision has measurable timbre, attack, and stereo differences. It has
no intelligible vocal synthesis, and the presence of a significant vocal
layer in the reference has not been established. A technical render pass is
not an audition or acceptance of musical fidelity. No visual graph, release
tag, hardware playback result, or licensed source recording is included.
