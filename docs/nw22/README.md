# NW-22: an editable acid-bass and percussion experiment

**This is an audition, not a new soundtrack selection.** The three NW-21 rasters
and the NW-20 production continue to use accepted B. This experiment runs on
the existing native oscillator/noise stream at 48 kHz, adds synthesized voices
before the one PCM conversion, and never opens a recording during synthesis.
It does not add a package version, change the player, or require new GPU code.

## Compare

Download the `NW22-Sopho-listening-<head SHA>` artifact from the NW-22 audio
workflow. It contains only the five synthesized arms; hosted CI neither downloads
nor publishes the original. For the aligned original, use the local command below
with your own verified source file. Each stereo FLAC contains 0:00–0:16, a 0.6 s gap, then 2:44–3:00.
Compare **reference → B → tune → candidate**; use **bass** and **drums** to
isolate the two interventions in context relative to **tune**. They are not
solos: each includes the corresponding local rebalancing of B. The excerpt
positions, 5 ms fades and target loudness are common. There is one constant
gain per excerpt; no limiting, compressor, alignment shift or time stretch.
Each decoded 24-bit FLAC must equal its exact integer listening master.
Native synth output is PCM16; the higher depth preserves gain adjustments,
not additional source precision. See [listening instructions](listening.txt).

Two questions remain for the owner: **which sounds closer to the original?**
And separately: **which would you choose for the demo?** A preference for B
already exists; it is not an answer to either comparison with this new candidate.

## What to listen for

- **4.3–8.6 s:** repeated roughly 58 Hz bass with stronger harmonics (including
  ~117/176 Hz), alternating accents, brighter upper energy that comes and goes.
  B can represent the individual partials without sharing one note articulation.
- **9.9–16 s:** individual attacks with a pitched low tail and noisy edge;
  inspect the darker body rather than interpreting every bright transient as a kick.
- **164.36–165.43 s:** an overlapping resonant phrase with different pitches,
  shorter gates and widely differing accents. The editable fit includes MIDI
  34 → 46 → 41 → 39 here; these are an interpretation of a stereo mixture.
  Bright sustained tones and percussion mask the bass in places. The two
  connected notes at 171.429 s and 177.107 s are portamento hypotheses.
  The owner hears a TB-303-like quality; neither the hardware nor a particular
  original instrument, stem, note or slide is established by this fit.

The observations above come from time-frequency and envelope inspection of
the source/B renders. They are not the owner's listening verdict, nor an
assertion that a listener identified the original synthesizer.

## Editable synthesis

[`sopho-candidate.json`](../../productions/nw22/sopho-candidate.json) is a
small score of notes, gates, accents, legato decisions, and distinct hit times.
The arrangement is intentionally selective: reusable new voices demonstrate
the two passages, not a new note-for-note transcription of the whole demo.
The residual tuning applies throughout. Editing/rendering the score does not
require NumPy, FFmpeg or access to the source recording.

- Bass: a phase-continuous polyBLEP saw or square into a resonant TPT
  state-variable low-pass; note velocity drives gain and filter sweep, gate
  controls release, legato permits exponential pitch glide. A matching
  envelope reduces only B partials near the note's first six harmonics;
  unmatched partials and surrounding phrases survive.
- Percussion: a fast attack, pitched body with exponential sweep/decay, and
  separately filtered seeded noise. Hit velocity and time belong to the
  sequence, not the patch. A short band-weighted duck reduces residual energy
  around a hit. It does not silence unrelated bands or the whole mix.
- Calibration: B's two highest residual bands were reduced to 0.69/0.68,
  and interchannel correlation controls relaxed per band to address B's bright,
  narrow mix. Six bass settings were compared; the retained patch favors
  pitch movement and gate behavior over forcing a spectral peak to match.
  Six percussion settings were compared on the 49 even-indexed dense hits
  with fixed transcribed onsets. The selected 164→50 Hz body, 15.8 ms pitch
  time constant and 36.5 ms body decay had the lowest combined error among
  the six (mean onset error / 20 ms + mean late:early body error / 6 dB).
  The 49 alternating dense hits and opening hits did not select that patch.
  This is relative stereo-mix evidence, not identification of isolated drums.
- `src/audio/articulated_voice.h` owns the reusable instruments and state;
  `tools/nw22/articulation.py` validates editable controls and compiles the
  sidecar. Non-overlap and continuous-legato checks run in Python and C++.
  The no-op mixer in the normal production path retains B. Tests also play an
  unrelated two-note tied phrase, square variant and two unequal off-grid hits.

## Reproduce

For the optional source-analysis and listening master use Python 3.12,
NumPy 2.3.5, SciPy 1.17.0, a C++20 compiler and FFmpeg with FLAC. Provide a
separate copy of the exact [original music](https://github.com/farbrausch/fr_public/tree/8c8f82c2ae01133370e649bbc05916e7aceecadd/altona_wz4/demos/the_cube):
SHA-256 `cb4e8d108d9c4722140bb9edf5efe7c5d3c6936798c114feb463e348d2aba8d7`.
The analysis reader refuses a different reference. A 140-BPM sixteenth-note
grid and harmonic ladder estimate notes, gates/accents and possible slides;
a short low-band plus noisy onset detector fits repeated hits. These are
coarse editable controls, never samples or invertible spectrogram data.

```sh
mkdir -p build
python tools/nw22/fit_sopho.py --reference "/path/to/sopho (edited).ogg" --out build/regenerated.json
python tools/nw22/audition.py --reference "/path/to/sopho (edited).ogg" \
    --work build/nw22-native --out build/nw22-listening --include-reference
python -m pytest -q tests/test_nw22_articulation.py
```

The audition uses the **committed** editable arrangement by default; pass
`--score path.json` for another. Use a fresh output directory. Omit
`--include-reference` for synthetic-only delivery with compatible levels.
The observer reports counts and JSON null where an edited excerpt lacks paired notes,
valid upper partials, gate tails, or enough hits. An instrument level of zero mutes
both its synthesized voice and the matching subtraction from B.
The hosted command uses `--synth-only` instead: source verification and
source-dependent metrics are not claimed. For the committed score the five file hashes
and levels match the locally referenced master.
Nothing changes the accepted source graph or B controls. To render an edited
arm **without the recording**, run from the project root (Python standard
library only plus C++20). This example writes the native PCM16LE stereo stream:

```sh
mkdir -p build/nw22
python -c "import json,sys,pathlib as p; sys.path.insert(0,'tools/nw22'); import articulation as a; w=p.Path('build/nw22'); b,e=a.compile_arm(a.read_b(),json.loads(p.Path('productions/nw22/sopho-candidate.json').read_text()),'candidate'); (w/'score.nwas').write_bytes(b); (w/'events.nx22').write_bytes(e)"
c++ -std=c++20 -O3 -DNDEBUG -Isrc fixtures/audio/nw22_offline.cpp -o build/nw22/render
build/nw22/render build/nw22/score.nwas build/nw22/events.nx22 build/nw22/audio.s16le 1537
```

Sopho composed by **paniq** for Farbrausch, fr-062: the cube.
The pinned [directory license](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/altona_wz4/demos/the_cube/LICENSE)
expressly includes the music. Original excerpts (resampled, cropped,
gain-matched, faded) and these Nodewerk procedural adaptations are
[CC BY-SA 3.0](https://creativecommons.org/licenses/by-sa/3.0/).
The original is never embedded in the compiled score or shipped in a player.

## Observed local results (preference still open)

Full [machine-readable receipt](measurements.json). Linux x86-64, GCC 14
`-O3 -DNDEBUG`. Two independent block sizes (1,537 and 2,048 frames) gave
identical complete PCM bytes **per arm**, including all 14 internal cue
boundaries and the exclusive 10,368,023-frame endpoint. B's PCM SHA-256
`c25bbadf9c7a0eef1f668c3cdc85cba2687bdad9ea6c7ca6e9e431d249fef9cc`
also matches the retained accepted production render on this host. All five
native renders reported zero clipped samples. Three interleaved full native
runs to the same sink took median **1.868 s for B** and **1.958 s for candidate**;
this is offline wall time including PCM packing, not callback timing. B costs
2,791,841 compiled score bytes; candidate costs 2,796,017 (including its 4,176-byte
sidecar). There are no new audio samples in either bank.

| Metric (opening / dense) | Reference | B | Tune only | Candidate |
|---|---:|---:|---:|---:|
| 6–18 kHz power relative to total, dB | −22.34 / −20.57 | −20.03 / −18.01 | −22.19 / −19.85 | −22.23 / −19.84 |
| Side / overall RMS | .248 / .214 | .187 / .158 | .210 / .183 | .208 / .182 |
| Pitch-interval error, cents | 0 / 0 | 513 / 373 | 516 / 396 | 287 / 342 |
| Gate-tail level error, dB | 0 / 0 | 3.07 / 1.83 | 3.32 / 1.84 | 2.70 / 1.91 |
| Strongest upper-partial movement error, cents | 0 / 0 | 637 / 799 | 647 / 846 | **1,335 / 916** |

The residual tune does most of the work on treble/width. Bass improves the
measured inter-note pitch changes but **does not** reliably reproduce the
moving resonance; the opening gets substantially worse by that proxy.
Pitch is estimated from six harmonics inside ±6 semitones of the authored
note (a reference-informed prior, not independent stem transcription).
“Resonant peak” here tracks the strongest 180–2,400 Hz mix bin above twice
the note frequency. Two complete, nonoverlapping 1,536-sample Hann windows fit
inside the note: the last ends exactly at note-off, and neither can use a
subsequent transient. Short gates without two nonoverlapping windows have no
movement estimate. The 39 opening and 111 dense estimates still observe a
stereo mix, where another simultaneous voice can dominate. Only gate-tail
error intentionally compares the level *after* note-off to its middle. Results are hypotheses to listen to, not an objective winner.

On the 49 dense alternate hits, full-candidate onset/decay errors were
**11.94 ms / 3.67 dB** vs **12.30 ms / 3.73 dB** for B. On 18 opening
alternate hits, onset improved (13.75→12.08 ms) but decay worsened
(2.91→3.36 dB). Onsets are the strongest low-body energy rise in a local
window at 2.5 ms resolution, not ground-truth drum-trigger latency.
Decay compares late vs early 40–220 Hz energy, not an isolated drum envelope.
The receipt includes two different accented examples per window, all five
arms, exact per-file loudness, native/FLAC hashes and true peaks.
