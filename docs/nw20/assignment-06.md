# Assignment 06: Sopho listening comparison

**A is still the film soundtrack.** B is an offline experiment. It plays the same arrangement and uses the same scene sample clock, but is not wired into the live player, the production package or any other demo. Do not select a winner from a spectral metric; listen to A and B first.

## Listen

Download **NW20-Sopho-AB-`<PR head SHA>`** from the **NW-20 Sopho A/B audition** workflow in PR #68. Compare either the two MP3s (320 kb/s CBR, stereo, LAME) or the two FLACs (lossless, 24-bit). Both formats start from the same listening master for each arm. The FLACs eliminate MP3 as a possible confound; their source synthesizers output PCM16, not native 24-bit detail.

| Position in each file | Source passage | Useful comparison |
|---|---|---|
| 0:00–0:16 | Start of the score | Drum attack, high-end noise, width and bass stability. |
| 0:16–0:16.6 | Silence | Identical separation. |
| 0:16.6–0:32.6 | 2:44–3:00 | Busy repeated attacks over sustained notes and upper-register detail. |

Exact source sample ranges are `[0,768000)` and `[7872000,8640000)`. Each WAV was synthesized **from sample zero through the full score** before cutting. The two cuts use identical 5 ms anti-click fades, one constant gain per excerpt, common –19 LUFS and at least 3 dB true-peak headroom before encoding. There is no limiting, compression, time stretching or player normalization. Gapless MP3 decoding is checked by decoded length and cross-correlation on both channels of each excerpt; FLAC is additionally compared sample-for-sample to the integer master.

## What B changes

A retains the 40 ms key interval, 12 partials and one high-frequency percussion lane. B fits a 64 ms Hann window every **20 ms**; it reserves frequency ranges for bass, mids and up to eight high partials (up to 9.5 kHz). Sustained components keep oscillator phase as frequency, gain and lateral phase change. Unmatched notes fade through an independent lane rather than restarting an oscillator mid-note. Up to 22 tone keys per row can overlap with adjacent fades.

For attacks, B estimates **seven stereo residual bands, 65 Hz–20.5 kHz** with 16 ms windows at **5 ms** intervals. It subtracts modeled tonal power, tracks each band's stereo gain and correlation, and uses independent fast attack/longer release curves. The native synth creates seeded, band-filtered noise, not replayed drums. The editable JSON contains oscillator frequency, left/right gain, relative stereo phase and noise envelopes. It does **not** contain original samples, stems, absolute carrier phase or spectral frames for inverse transformation.

The native instrument bank has a separate `NWAB` tag and is accepted only by `nw_audio_offline --trajectory`. Production NWAS v1/v2/v3 and their device playback stay on the original code path. No new dependency is required to build or play The Cube. The offline B renderer keeps phase,
filter and RNG state across irregular block boundaries; it always renders from sample zero.
B has no random-access seek or real-time WASAPI path. Approving its sound would not qualify
either feature; they require separate implementation and validation. The analysis Ogg decodes to 10,366,484 samples per channel at 48 kHz, so the **offline analysis** appends 1,539 zero frames to match the graph's 10,368,023-sample score. Neither tempo nor scene boundaries move.

## Local measurements

Linux x86-64, GCC 14 `-O3 -DNDEBUG`, FFmpeg 7.1.5, 48 kHz stereo. Three alternating full renders to the same output sink measured **5.46 s median CPU A / 2.45 s B** (ranges 4.71–6.69 / 2.43–3.70); B uses lookup-table sine and a separate native path. These figures are *not* callback latency, WASAPI, physical hardware or whole-film playback results.

| | A (current) | B (candidate) |
|---|---:|---:|
| Native score bytes | 1,674,228 NWAS | 2,791,825 NWAB (+67%) |
| Tonal/noise work | 13 peak production voices, including percussion | 29 peak / 12.04 mean active tonal lanes, **plus** 7 stereo noise bands (14 driven filter paths) |
| MP3 excerpt loudness, opening / dense (LUFS) | –19.00 / –19.01 | –19.01 / –19.00 |
| MP3 true peaks, opening / dense (dBTP) | –5.03 / –5.75 | –4.99 / –5.00 |
| FLAC true peaks, opening / dense (dBTP) | –5.01 / –5.82 | –5.02 / –5.03 |

All four decoded files contain **1,564,800 frames**; measured channel alignment is zero samples in both windows. B had zero clipped samples across the full native 216.00048 s render. Verified full WAV for A is byte-identical between native binaries before and after the experiment. The full pre-gain native A/B frame plans also match byte-for-byte.

What the measurements suggest listening for, not a listening verdict: the association of 6–18 kHz energy with the reference's attack envelope (5 ms hop, log power, Pearson correlation) changes **0.876→0.914** in the opening, **0.687→0.916** in the dense segment. The image is wider but still narrower than the mix (dense side/overall RMS: original 0.214, A 0.134, B 0.158). The treble balance overshoots: A has 3.3–3.5 dB less 6–18 kHz energy *relative to total* than the reference; B has 2.2–2.5 dB more. B can still sound bright or synthetic: noise bands approximate percussion and sparse partials do not recreate every harmonic, original drum patch, room tail or stereo detail. Physical listening remains the decision gate.

## Reproduce / edit

With a C++20 compiler, FFmpeg/ffprobe with libmp3lame and FLAC, Python 3.12, NumPy 2.3.5 and SciPy 1.17.0, use a separate copy of the exact [pinned source](https://github.com/farbrausch/fr_public/tree/8c8f82c2ae01133370e649bbc05916e7aceecadd/altona_wz4/demos/the_cube). Only the authoring step reads that reference. Its SHA-256 is validated before decoding.

```sh
python tools/nw20/verify_sopho_analysis.py
python tools/nw20/build_sopho_audition.py --reference "/path/to/sopho (edited).ogg" \
  --work build/audio-scratch --out build/audio-delivery
# To audition manual changes to the editable synth parameters, no recording needed:
python tools/nw20/reconstruct_score.py --compile-edited build/audio-scratch/B.json --bank build/audio-scratch/edited.nwab
build/audio-scratch/nw_audio_offline --trajectory build/audio-scratch/edited.nwab build/audio-scratch/edited.wav build/audio-scratch/edited.csv
```

The example full export took 51 s locally, including 18 s for B analysis and compilation. Crops, receipts and the compressed editable JSON are the only hosted deliverables. The experiment's dedicated Ubuntu job is bounded to same-repository PR #68 targeting main, with the audio changes present in its PR diff. It does **not** run on pushes to main, unrelated PRs, physical validation, CPU-reference delivery, or on a schedule. It does not rebuild or add a second film artifact. The compact ZIP for local listening is written to the scratch directory. The native scores are independently reconstructible; hashes on the measured host:

- Accepted full NWAS (unchanged): `ec311c7965a7ca03e35630ca5bcb8c92cb57e653b6155cae05a7151c71bf2d77`.
- Editable B JSON: `c37acc5ef27611f0dfec36115aec66e3a7ef096d54b82788dc5677b4a4732437`. NWAB1: `270c718729cad9ebb0d2d5a438615f4d6f2f63deef694c41404727b25c756c8a`.
- Input Ogg: `cb4e8d108d9c4722140bb9edf5efe7c5d3c6936798c114feb463e348d2aba8d7` (never packaged). The per-run provenance receipt records run-specific hashes and source commit; different decoder/encoder builds may round differently.

Music: **Sopho**, by **paniq** for Farbrausch's *fr‑062: the cube*. These procedural adaptations and their audition excerpts are made available under the original [CC BY-SA 3.0](https://creativecommons.org/licenses/by-sa/3.0/) license, not a claim of authorship of the original music.
