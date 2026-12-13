# NW-28 verification evidence

![Canonical stationary composition at 73.700 s, actual CPU film output](canonical-73.7s.png)

**What this is:** a 768×432 fixed-tick lossless still from the same public CPU film renderer used by Studio. The default 1920×1080 camera and 16:9 aspect were retained; this inspection changed only the sampling raster. The pixel-radius bloom was not rescaled. This is not a GPU readback, a PNG used as graph input, or proof of native throughput. The benchmark asks for a slightly taller 1280×800 frame; preserving the full 16:9 composition means a 1280×720 picture centered between 40-pixel horizontal mattes.

## Source, package, clock

[Portable receipt](portable-receipt.json). The stock Linux SDK with the published NW-29/NW-31 changes exported four actual DXIL entry points for the complete film. A fresh CLI export and an ordinary Studio editor-session export matched byte-for-byte: `e1f5a24f8cddea311eb221da14c2b24a9b74648092d122f1f948cdd4ea59153f` (6,016,910 B). Saving a changed clip label made it appear in the emitted cue schedule; Undo/save/reopen restored the exact original package. The Microsoft Linux DXC v1.8.2407 distribution reports `1.8(dev;4662-416fab6b)`; the Linux diagnostic export used the documented development version-match exception, **without test shader payloads**. It is not a Windows qualification.

The NWP embeds the approved NWAS4, SHA-256 `55eecdf5cfba90c80644f193dfde3a5579e6787ba1c6e93104cb6fc93b5b90b8`. Rebuilding and running the repository's `nw_audio_offline` synthesizer produced 21,702,113 stereo PCM16 frames at 48 kHz, with zero clipped samples; SHA-256 over uncompressed PCM (not the WAV container): `d6cb06478efef3a46322b88c0bcf60c1011bbe71f0b897b4e022e23dacfe8e58`. The one visual clip and score end at the same exclusive sample. A source change may modify the package identity even if the image is unchanged: source hashes are part of the compilation. Physical display cadence, startup, RTX playback and WASAPI underruns have not been measured here.

## Repeat the optical and motion checks

```powershell
python project.py prepare .
python test_gargantua_project.py -v
python project.py check .\black-hole-gargantua.nwgraph
python project.py capture .\black-hole-gargantua.nwgraph .\build\canonical --canonical --width 1280 --height 720
python project.py capture .\black-hole-gargantua.nwgraph .\build\stills --width 768 --height 432 --tick 0 1680000 3537600 3657600 3767600 5395200 10377600 11284800 15134400 19209600 20481600 21702112
```

The capture reads the graph, admits its selected typed clip and sends each exact local sample to the ordinary Studio CPU oracle. It does not import images or implement a second renderer. All frame names are zero-padded sample ticks; the script prints each PPM's SHA-256. Timestamp for frame `n` is exactly `3537600 + 2000*n`. To review at normal speed, encode the sorted canonical frames at 24 fps without flow interpolation. The validator reads the admitted shadow primitive's radius and static world transform, checks the common plane of the actual foreground rings and uses the complete admitted camera. The camera check covers all presented frame ticks, the last included integer tick, authored track breaks and segment interiors. It does not sample the next shot at the exclusive end; a hidden in-window pose excursion still fails. Analytic comparison is only supported for a centered, unclipped spherical shadow and common static disk plane; unsupported geometry or projection fails instead of producing nominal numbers. The motion check transforms a point of `plasma-00` through its complete object tree, measures its angle in the actual disk plane, unwraps the change across 121 sample boundaries and reports +160.0°. It does not try to derive orbital speed from bright-pixel flicker. The cinematic landmarks start on exact audio ticks; conversion to a 24-fps frame grid introduces less than one displayed frame of rounding.

In the 768×432 canonical still the upper bright far-side arc is visible above the dark shadow, the direct disk crosses its front, and the fainter secondary arc is below it. On the central column, RGB samples at rows 146, 182, 230 and 284 were respectively (244,192,99), (6,6,6), (206,94,29) and (125,34,12). These are actual image samples, not material hex values or a physical radiance claim. The material-driven palette is intentionally subject to lighting, bloom and tone mapping.

## Authoring roundtrip and image provenance

The parent directly names the ordinary `horizon.nwgraph` visual child. Using the stock Studio editor session, changing `rim.major_radius` from 1.013 to 1.095, moving one camera key and raising the selected light's intensity, then saving the child and reopening the **parent**, changed the real NWP to `477c72c6e3be1a3528e9a09c10672a99050ef42d540fb48dfcba36193e86ff65`. The embedded score was unchanged. Restoring the original source restored the original package bytes. A further focused roundtrip changes the coloured emission, tilt of an apparent far-side image, and angular motion across the canonical interval, as well as geometry, lighting and camera. It rereads the exact typed values in both child and parent before restoring the original source. This uses the editor API, not a screen recording of someone manipulating the GUI.

Source comparison against the visual graph used for the CPU evidence verified every typed node/parameter, input and compiler setting after mapping two nonvisual output-node names to their final labels. The composition now has one editable visual dependency instead of an import of three JSON documents. There are no duplicate geometry definitions or shadow source-of-truth files.

## Motion evidence

- [Stationary canonical take, 5.000 s, 120 frames, 24 fps](canonical-motion.mp4), 384×216 display proxy. The camera does **not** make this movement: the bright arcs travel in the thin disk and the hot lensed material changes, while stars and shadow remain fixed.
- [Camera crossing, 234.1–236.1 s, 24 frames, 12 fps](crossing-motion.mp4), 256×144 display proxy. This continuous excerpt straddles the 235.1-second music anchor and uses normal elapsed time, not time-lapse. The much slower full-production camera travel should not be mistaken for lack of orbital motion.
- [Motion receipt](motion-receipt.json) binds the actual ordered, pre-encode CPU frames to a SHA-256 digest and records the real tick span, cadence and encoded-file digest. Compressed video is for viewing; compare uncompressed frame hashes for deterministic verification.

Both clips are **silent visual evidence** to avoid carrying a second audio track in Git. Neither can be opened as an input by the sample graph. For a listening check use the native player or mux the verified offline PCM with a matching sample window, e.g. FFmpeg `atrim=start_sample=3537600:end_sample=3777600,asetpts=PTS-STARTPTS` for the canonical take. Retain the full sample count in shipping output.

The canonical first, middle and last PPMs were rendered independently and matched their original bytes; see `independently_rerendered_identical_ppm`. At the halfway point 1,070 of 82,944 pixels changed by more than 20 RGB codes in at least one channel relative to the first frame; on the last frame the count was 1,381. Those numbers corroborate visible movement but are not the angular measurement.

![Nine fixed-tick CPU frames across the entire NW-25 timeline, from opening to final drawable sample](sequence.png)

This sheet selects nine of the twelve independently sampled, 768×432 CPU-oracle stills and reduces them to 320×180 per panel. Labels are inspection annotations, not overlays in the production.

Two further continuous passages outside the fixed comparison are [the approach](approach-motion.mp4) and [the final crest](crest-motion.mp4). Both are 24 consecutive actual CPU-rendered frames, two seconds at 12 FPS. They supplement the [crossing](crossing-motion.mp4), contact sheet and five-second [canonical motion](canonical-motion.mp4); none is a rendered media input to the player. Their tick intervals, encoded hashes, raw RGB stream hashes and differences between adjacent frames are in the motion receipt.

## Full benchmark comparison

[Five seconds at 1280×800 / 24 FPS](canonical-1280x800.mp4) · [Lossless first frame](canonical-1280x800-first.png) · [120 original frame hashes](canonical-1280x800.json). This is the shipping camera rendered by the native CPU oracle into a 1280×720 interior, centered without resampling in a 1280×800 frame. All 120 consecutive source images are distinct. Its 28% shadow-height measurement applies to the **active 16:9 picture**, not the black mattes. The H.264 is a display copy; the exact hashes are for the uncompressed original renders.
