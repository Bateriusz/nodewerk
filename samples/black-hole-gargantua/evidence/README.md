# NW-28 evidence, original authored checkpoint

![Canonical stationary composition at 73.700 s, actual CPU film output](canonical-73.7s.png)

**What this is:** a 768×432 fixed-tick lossless still from the same public CPU film renderer used by Studio. The default 1920×1080 camera and 16:9 aspect were retained; this inspection changed only the sampling raster. The pixel-radius bloom was not rescaled. This is not a GPU readback, a PNG used as graph input, or proof of native throughput. The benchmark asks for a slightly taller 1280×800 frame; preserving the full 16:9 composition means a 1280×720 picture centered between 40-pixel horizontal mattes.

## Source, package, clock

[Portable receipt](portable-receipt.json), based on `9d7edfca466e71876625b5d4147e2e75a5b57c4b`. The real offline compiler emitted four DXIL entry points for the full single-clip package. An editable Studio session changed the clip label, saved, reopened and exported it; the new label was read from the emitted cue schedule. After undo/save/reopen, the Studio export and a separate CLI export yielded byte-identical native NWP, SHA-256 `f722119551e3f093b66c86de49e43b2e731b9c7717d27ee2380e983722e2fc19` (6,016,902 bytes). No test payloads. Microsoft Linux DXC v1.8.2407 reports `1.8(dev;4662-416fab6b)`; the existing Linux version matcher required `--allow-unpinned-dxc` for this supplemental package test. This is **not** a release-Windows toolchain receipt.

The NWP embeds the approved NWAS4, SHA-256 `55eecdf5cfba90c80644f193dfde3a5579e6787ba1c6e93104cb6fc93b5b90b8`. Rebuilding and running the repository's `nw_audio_offline` synthesizer produced 21,702,113 stereo PCM16 frames at 48 kHz, with zero clipped samples; SHA-256 over uncompressed PCM (not the WAV container): `d6cb06478efef3a46322b88c0bcf60c1011bbe71f0b897b4e022e23dacfe8e58`. The one visual clip and score end at the same exclusive sample. A source change may modify the package identity even if the image is unchanged: source hashes are part of the compilation. Physical display cadence, startup, RTX playback and WASAPI underruns have not been measured here.

## Repeat the optical and motion checks

```powershell
python project.py prepare .
python test_project.py -v
python project.py check .\black-hole-gargantua.nwgraph
python project.py capture .\black-hole-gargantua.nwgraph .\build\canonical --canonical --width 1280 --height 720
python project.py capture .\black-hole-gargantua.nwgraph .\build\stills --width 768 --height 432 --tick 0 1680000 3537600 3657600 3767600 5395200 10377600 11284800 15134400 19209600 20481600 21702112
```

The capture reads the graph, admits its selected typed clip and sends each exact local sample to the ordinary Studio CPU oracle. It does not import images or implement a second renderer. All frame names are zero-padded sample ticks; the script prints each PPM's SHA-256. Timestamp for frame `n` is exactly `3537600 + 2000*n`. To review at normal speed, encode the sorted canonical frames at 24 fps without flow interpolation. The shot's motion check transforms an actual authored point of `plasma-00` through its complete object tree, unwraps the phase difference between 121 sample boundaries, and reports +160.0°. It does not try to derive orbital speed from bright-pixel flicker. The cinematic landmarks start on exact audio ticks; conversion to a 24-fps frame grid introduces less than one displayed frame of rounding.

In the 768×432 canonical still the upper bright far-side arc is visible above the dark shadow, the direct disk crosses its front, and the fainter secondary arc is below it. On the central column, RGB samples at rows 146, 182, 230 and 284 were respectively (244,192,99), (6,6,6), (206,94,29) and (125,34,12). These are actual image samples, not material hex values or a physical radiance claim. The material-driven palette is intentionally subject to lighting, bloom and tone mapping.

## Boundaries reproduced on the initial baseline

- `nodewerkc export ...nwgraph ...exe` rejects compositions before attempting a generic single-scene template. The historical Windows whole-film player also has Cube branding and a **dedicated** asset-check mode that assumes 15 cues, specific title rows and audio cuts 4 and 5. This is not evidence that default playback and the optional asset check fail in identical ways. [NW-29](https://github.com/Bateriusz/nodewerk/issues/84) provides the intended general solution; do not add dummy cues, titles or a sample-specific player.
- Opening the imported visual child in `GraphEditorSession`, editing `rim.major_radius` from 1.013 to 1.095, saving the child as `horizon.nwgraph` and reopening/re-exporting the composition left the above NWP byte-identical. Changing the same property in **horizon.geometry.json**, the actual dependency, produced `d66057a5bb5aede9902fe8e81eeaff92aeaa7acdec708ae48b0b2766516bb15e`; the score stayed byte-identical. The reason is precise: `nw20_composition._source_graph` accepts a `.production.json` reference and reads the scene/geometry peers to rebuild its clip; it does not read the named, independently saved child graph. This does not invalidate working top-level Studio edit/save/export. A reusable authored-child binding, rather than duplicate or ignored source, is needed for nested visual edits through Studio on this baseline.

## Motion evidence

- [Stationary canonical take, 5.000 s, 120 frames, 24 fps](canonical-motion.mp4), 384×216 display proxy. The camera does **not** make this movement: the bright arcs travel in the thin disk and the hot lensed material changes, while stars and shadow remain fixed.
- [Camera crossing, 234.1–236.1 s, 24 frames, 12 fps](crossing-motion.mp4), 256×144 display proxy. This continuous excerpt straddles the 235.1-second music anchor and uses normal elapsed time, not time-lapse. The much slower full-production camera travel should not be mistaken for lack of orbital motion.
- [Motion receipt](motion-receipt.json) binds the actual ordered, pre-encode CPU frames to a SHA-256 digest and records the real tick span, cadence and encoded-file digest. Compressed video is for viewing; compare uncompressed frame hashes for deterministic verification.

Both clips are **silent visual evidence** to avoid carrying a second audio track in Git. Neither can be opened as an input by the sample graph. For a listening check use the native player or mux the verified offline PCM with a matching sample window, e.g. FFmpeg `atrim=start_sample=3537600:end_sample=3777600,asetpts=PTS-STARTPTS` for the canonical take. Retain the full sample count in shipping output.

The canonical first, middle and last PPMs were rendered independently and matched their original bytes; see `independently_rerendered_identical_ppm`. At the halfway point 1,070 of 82,944 pixels changed by more than 20 RGB codes in at least one channel relative to the first frame; on the last frame the count was 1,381. Those numbers corroborate visible movement but are not the angular measurement.

![Nine fixed-tick CPU frames across the entire NW-25 timeline, from opening to final drawable sample](sequence.png)

This sheet selects nine of the twelve independently sampled, 768×432 CPU-oracle stills and reduces them to 320×180 per panel. Labels are inspection annotations, not overlays in the production.
