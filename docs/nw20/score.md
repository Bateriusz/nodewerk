# Sopho procedural score

Music: **Sopho**, by **paniq** for Farbrausch's *fr-062: the cube*. The
original and these procedural adaptations use [CC BY-SA 3.0](https://creativecommons.org/licenses/by-sa/3.0/).
[Original files and attribution](https://github.com/farbrausch/fr_public/tree/8c8f82c2ae01133370e649bbc05916e7aceecadd/altona_wz4/demos/the_cube).

## Production: version B

The owner selected **B** after the [Assignment 06 listening delivery](https://github.com/Bateriusz/nodewerk/pull/68#issuecomment-7373454581).
The [single whole-film graph](../../productions/nw20/the_cube.nwgraph) points
to the [B score manifest](../../productions/nw20/the_cube_b.song.json) and its
ten editable UTF-8 control blocks. The data are quantized oscillator keys and
independently shaped stereo noise envelopes, not waveforms. The blocks contain
the approved arrangement exactly; block boundaries are only authoring storage
and do not reset synth state. Tone rows are spaced at 960 source samples,
noise rows at 240, with format, units and production hashes documented below
and in the [comparison method](assignment-06.md). The last short block
covers the exact endpoint and the interpolation guard rows.

The normal `nodewerkc export` validates the editable controls, reconstructs the
approved NWAB1 bank and wraps it as NWAS v4. The compiled score is read by the
native package reader and rendered by the same `PcmStream` used for WASAPI
and offline PCM. Neither production export nor playback needs the original
Ogg, FFmpeg, NumPy or SciPy. Production does not use the listening cuts,
gap, fades, per-excerpt gains, MP3 or FLAC. The B native synth headroom
from the audition is unchanged; no additional gain or limiter is applied.

- Approved B-only body: SHA-256 `270c718729cad9ebb0d2d5a438615f4d6f2f63deef694c41404727b25c756c8a`.
- Embedded NWAS v4: SHA-256 `edd6009fd53fa826f48143808e52626f2d1480f871bd7c46fb34a46a55b4c53d`, **2,791,841 bytes**.
- Native synthesis: **10,368,023 stereo frames at 48 kHz**, 29 peak tonal slots
  plus seven stereo residual bands, 43 total work units including both
  independent filter paths per band, zero clipped PCM samples in the local
  full replay. Production and approved offline B WAVs compare byte-for-byte
  on the same host; SHA-256 `f445f8b533f6e343ca2a144a494b76dda7d8b1f97c6e235e148c0883d9b44c8b`.

To review or edit the score: within each block, row zero starts at
`start_sample`. Tonal keys are `[lane, frequency_millihertz, gain_l_q15,
gain_r_q15, relative_phase_q16_turns]`; residual keys are
`[gain_l_q15, gain_r_q15, correlation_q15]`, in the manifest's band order.
When intentionally changing the controls, recalculate the raw bank digest in
the manifest and the NWAS v4 digest in the graph and production acceptance;
the delivery rejects drift from the selected identity. To reproduce the
original B offline analysis, obtain the exact pinned reference separately
and use the [audition README](assignment-06.md). Then run
`python tools/nw20/author_sopho_production.py /path/to/B.json productions/nw20`
to re-emit the exact accepted input blocks; it rejects a different B body.
Only this optional regeneration reads the original audio.

## Continuity and recovery

The 48 kHz stereo WASAPI clock selects from the original visual intervals.
Cutting scenes does not seek the audio. The shared owner-approved closing
caption stays inside the last source scene; both audio and the picture end at
**10,368,023** (exclusive). The endpoint may request a buffer straddling EOF:
only that buffer's post-score frames are zero-filled, and no coda or hold is
added to the authored program. [Playback and verification](playback.md).

The synthesis state is allocated and initialized before endpoint callbacks.
Rendering changes no containers and only accesses immutable controls and
preallocated mixer state. For endpoint underrun recovery, the stopped
stream may catch up **forward by at most 4,800 samples** (100 ms of source
time), without allocating or starting the song again. Larger gaps fail
explicitly instead of blocking to preroll a long portion of the film.
Local GCC 14 `-O3` synthetic 480-frame callback profiling at 48 kHz measured
B at 0.093 ms median and 0.248 ms p99 (A: 0.213 ms and 0.601 ms).
One 4,800-frame forward catch-up near cut 4 took 1.06 ms and B
preparation took 21.1 ms. These are one Linux host measurements, not
worst-case guarantees or physical endpoint timings.
Nonzero starts and controller seeks, when invoked off the callback, use
exact procedural preroll from the start as needed; there is no promise of
low-latency seeking. The whole-film player itself does not expose a seek or
loop control. Local checks cover irregular callback blocks, reset to zero,
nonzero origin, forward recovery, and continuity at cuts 4 and 5.
This is software evidence; physical WASAPI/RTX playback still requires the
owner's run on the rebuilt Windows executable.

## Preserved comparison: version A

The [editable A score](../../productions/nw20/the_cube.song.json) remains an
input for the archived comparison. Its full NWAS v3 identity is
`ec311c7965a7ca03e35630ca5bcb8c92cb57e653b6155cae05a7151c71bf2d77`
(1,674,228 bytes, 59,787 events, 13 voices), and its native PCM still matches
byte-for-byte. Existing NWAS v1, v2 and v3 playback paths remain supported.
The [historical assembly manifest](../../productions/nw20/the_cube.assembly.json)
and its authoring command bind the old A inputs and 96,000-frame tail for
reference and never build the current player. The [original A authoring revision](https://github.com/Bateriusz/nodewerk/tree/39e534c7fb432e67fae3c01e2f2a6d3d450c22a8)
documents its transcription.
