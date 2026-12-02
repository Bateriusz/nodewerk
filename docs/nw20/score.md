# Sopho procedural score

Paniq's stereo master for Farbrausch's *fr-062: the cube*, `sopho (edited).ogg`,
is the reference for this transcription. The original music and the derived
score are licensed under [CC BY-SA 3.0](https://creativecommons.org/licenses/by-sa/3.0/).
[Original files and attribution](https://github.com/farbrausch/fr_public/tree/8c8f82c2ae01133370e649bbc05916e7aceecadd/altona_wz4/demos/the_cube).

The seven registered native shots use ordinary editable instrument sequences.
Each takes its original interval from the same transcription on the 48 kHz
film timeline. Notes crossing a cut are clipped to that interval. Starting an
isolated shot retriggers its first active oscillators. A continuous render
preserves the oscillator state across cuts and leaves silence between the end
of the master and the last timeline tick.

Run `python tools/nw20/reconstruct_score.py` from a checkout with the pinned
submodule to regenerate the seven songs. Add `--full /tmp/sopho.json` to
generate the full sequence instead. Only regeneration requires FFmpeg, NumPy
and SciPy. The existing NWAS compiler and native procedural audio stream
consume these sequences directly.

The authoring tool estimates up to twelve simultaneous tonal partials from a
Hann-windowed stereo spectrum every 40 ms, interpolates their frequencies,
and follows stable partials across windows. The high-frequency energy drives
a seeded percussion voice. The arrangement follows the actual mix, including
its rests. The process approximates instrumental attacks, noise color and
stereo placement. It does not recover the original stems or patches.

## Offline comparison

The full sequence compiled to 1,674,228 NWAS bytes (59,787 events). Nodewerk's
C++ `nw_audio_offline` rendered 10,368,023 stereo frames. The Pearson
correlation of the reference and render RMS envelopes in aligned 40 ms windows
was 0.964. Mean cosine similarity between nine bands of spectral magnitude
was 0.948 for windows with reference RMS above 0.005. The opening shot had
the weakest spectral match (0.798), despite envelope correlation of 0.972.
These measurements describe dynamics and spectral distribution. Timbre and
perceived similarity still require listening comparison.
