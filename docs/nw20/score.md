# Sopho procedural score

Paniq's stereo master for Farbrausch's *fr-062: the cube*, `sopho (edited).ogg`,
is the reference for this transcription. The original music and the derived
score are licensed under [CC BY-SA 3.0](https://creativecommons.org/licenses/by-sa/3.0/).
[Original files and attribution](https://github.com/farbrausch/fr_public/tree/8c8f82c2ae01133370e649bbc05916e7aceecadd/altona_wz4/demos/the_cube).

This checkout uses the complete arrangement accepted in PR #68, from exact
[revision `39e534c7`](https://github.com/Bateriusz/nodewerk/commit/39e534c7fb432e67fae3c01e2f2a6d3d450c22a8).
The reconstruction is **one** editable
[`nw13.instrument-sequence` JSON](../../productions/nw20/the_cube.song.json).
Its compiled form contains note and instrument data for the existing native
synthesizer. It does not include any original recording, decode the Ogg at
runtime, or stitch isolated shot audio.

The editable [full-film input](../../productions/nw20/the_cube.assembly.json)
binds the score to the same 48 kHz serialized source intervals as
[`timeline.json`](timeline.json), without changing any isolated shot source.
Score sample zero is presentation sample zero. In the assembly plan,
half-open scene cuts select visual graphs without seeking the score. The
source program and music end at sample 10,368,023 (exclusive); the distinct
credit “Remake made with Nodewerk” is scheduled for a 96,000-frame
digital-silence tail ending at sample 10,464,023
(exclusive). The credit is scheduled, not rendered by this input checkpoint.

```sh
python tools/nw20_film_assembly.py --out build/nw20/assembly-inputs
```

The staged files are the compiled `score.nwas` and an authoring receipt with
the source-ordered scene intervals, graph hashes for the seven bound inputs,
eight unbound overlay schedules, and the silent coda. The regular scene targets
and deliverables are unchanged. This command does not make a Windows player,
render the credit, complete missing shots, or establish native A/V pacing or
RTX validation.

To regenerate the source, use a separate checkout of the exact PR #68
[authoring revision](https://github.com/Bateriusz/nodewerk/tree/39e534c7fb432e67fae3c01e2f2a6d3d450c22a8).
With its pinned reference submodule, FFmpeg, NumPy, and SciPy installed, run
`python tools/nw20/reconstruct_score.py --full /tmp/sopho.json` there.
Byte-for-byte NWAS verification on this branch does not require the original
file, a network connection, or those optional authoring tools.

The authoring tool estimates up to twelve simultaneous tonal partials from a
Hann-windowed stereo spectrum every 40 ms, interpolates their frequencies,
and follows stable partials across windows. The high-frequency energy drives
a seeded percussion voice. The arrangement follows the actual mix, including
its rests. The process approximates instrumental attacks, noise color and
stereo placement. It does not recover the original stems or patches.

## Offline comparison

The full sequence compiles to 1,674,228 NWAS v3 bytes (59,787 events,
13 peak voices, SHA-256
`ec311c7965a7ca03e35630ca5bcb8c92cb57e653b6155cae05a7151c71bf2d77`).
During the original rehearsal in PR #68, Nodewerk's C++ `nw_audio_offline` rendered 10,368,023 stereo frames. The Pearson
correlation of the reference and render RMS envelopes in aligned 40 ms windows
was 0.964. Mean cosine similarity between nine bands of spectral magnitude
was 0.948 for windows with reference RMS above 0.005. The opening shot had
the weakest spectral match (0.798), despite envelope correlation of 0.972.
These measurements describe dynamics and spectral distribution. Timbre and
perceived similarity still require listening comparison.
