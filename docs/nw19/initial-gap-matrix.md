# NW-19 initial reference and capability record

Status: source/coverage audit, before new engine code. It is not a reproduction,
a Windows build, an approval, or a physical validation result. It covers the
[requested production](https://github.com/Bateriusz/nodewerk/issues/61), not
all of Werkkzeug4.

## Baseline and source identity

Post-NW-18 main: `80db0278eb7389176d3695ad56f654f54fd3206d`, tree
`d85d338032c1ffd7286106551dd9d1802f1ff009`. NW-15A preserved production
Frame Preparation, refitted Common BVH and field-specialized tracing/shading;
the optional inline DXR path is not a replacement for graph semantics. NW-16
adds atomic retiming of existing film **object position and rotation** keys in
Studio; it is not scripting, arbitrary material animation or a new synthesizer.
NW-17 supplies separately selected Native, DLSS SR and DLAA modes, not a
dependency of an ordinary player. Its vendor runtime/model is not bundled.
NW-18 supplies the existing registry, exact-input planning, independent links,
artifacts and final receipts; use those rather than design another pipeline.
See the [roadmap](../operator-roadmap.md), [film contracts](../scalability/film.md),
[audio contracts](../scalability/audio.md), [optional modes](../nw17-reconstruction.md)
and [product CI](../architecture/0011-product-ci.md).

Reference: [Farbrausch fr_public at 8c8f82c](https://github.com/farbrausch/fr_public/tree/8c8f82c2ae01133370e649bbc05916e7aceecadd/altona_wz4/demos/the_cube),
the exact gitlink already in nodewerk. SHA-256 of local bytes:

| Source in production directory | Bytes | SHA-256 |
| --- | ---: | --- |
| `fr-062_party.wz4` | 222280 | `f9fec3ac2cabe5864d2a195e37494a17e8cd9fc0b255d00f85b89a2811e65197` |
| `fr-062_texts_kb.wz4` | 8464 | `3b6667a8aa9b266c8fbc6e8049cb2302e41e08b1218b35b34eb54f3570e2f8fe` |
| `sopho (edited).ogg` | 5476351 | `cb4e8d108d9c4722140bb9edf5efe7c5d3c6936798c114feb463e348d2aba8d7` |
| `LICENSE` | 274 | `2bfdd7535736161409843451769da82af20762a48da5f37f001d67e1ddee78ef` |

Read the actual bounded records with the reference-only reader (POSIX shell
or Git Bash):

```sh
ref=references/farbrausch/fr_public/altona_wz4/demos/the_cube
for name in fr-062_party fr-062_texts_kb; do
  python tools/reference/wz4_inspect.py "$ref/$name.wz4" \
    --catalog references/operator_catalog/werkkzeug4.json --output "/tmp/$name.inventory.v1.json"
  cmp "/tmp/$name.inventory.v1.json" "docs/nw19/$name.inventory.v1.json"
done
ffprobe -v error -show_entries format=duration,size:stream=codec_name,channels,sample_rate \
  -of json "$ref/sopho (edited).ogg"
# Optional reference-only analysis: FFmpeg, NumPy and SciPy.
python tools/reference/sopho_clock_scan.py "$ref/sopho (edited).ogg"
```

In native PowerShell, pass a writable file path to `--output` and compare it
with the committed inventory using `Get-FileHash` (SHA-256). Do not redirect
through PowerShell 5.1's `>`, which transcodes the byte-exact report.

[Party inventory](fr-062_party.inventory.v1.json) and
[text inventory](fr-062_texts_kb.inventory.v1.json) retain byte offsets,
stable page/position IDs, source declaration keys with typed ports/parameters
via the pinned catalog, ordered edges with their slot and source, selected
script fingerprints, clip inputs, and texture producer/consumer IDs. The
[coverage trace](production-coverage.v1.json) groups each active record under
one identified production behavior and binds eight text imports to the pinned
authoring chains by document. Rebuild it with `python tools/nw19/coverage.py`. The
reader does not execute WZ4, scripts, plugins, shaders or import paths. It
decodes both files to EOF and binds stack coordinates, bypasses, stores,
named inputs, embedded defaults and variadic render trees. The reference
format behavior was checked against upstream
[document record/stack connections](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/altona_wz4/altona/main/wz4lib/doc.cpp),
[input binding](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/altona_wz4/altona/main/wz4lib/build.cpp)
and [timeline/render declarations](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/altona_wz4/wz4/wz4frlib/wz4_demo2_ops.ops).
The static reachable set is not proof every material contributes visible
pixels. Behavior inside scripts is not evaluated by the reader. Archived
pages/branches are not scoped-in simply because they were serialized.

The main file stores 883 placed nodes in 16 pages. `p05/s018` is the
actual `root`; there is no `loading` store or external page include. It has
395 statically reachable records and no unresolved explicit dependency.
Among those: 15 each of SphereSlicer and ModSlice, 13 Bloom, 12 SSAO, four
DepthOfField2, five spline/control providers, eight imported text overlays,
and one Beat container. The main root does not load `c_post_f`, `c_post_b`,
unused greeting textures, or the archived particle/Lissajous/Trails studies.
The text project is an authoring tool, not a second playback root: one page,
37 placed records, nine independent texture writer chains. For each of the
eight runtime text import basenames, match the editable writer in the text
or party document; the last event slate is authored in the party document.
Use neither the original DIN 1451 Engschrift font (absent) nor its baked
textures in delivery.

Original contributors Chaos, paniq, fiver2, ryg and kb confirmed by the
[pinned production README](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/altona_wz4/demos/the_cube/readme.txt).
The [production license](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/altona_wz4/demos/the_cube/LICENSE)
makes the music, project and existing data CC BY-SA 3.0; it does not supply
or license the font. License reference-derived production art/score separately
as CC BY-SA 3.0 with credits, source and modification notice; the engine and
reference-only reader remain independently implemented. The original source
assets remain outside distribution. See [reference policy](../../references/README.md).

## Entire decoded timeline

The editor metadata's outdated title and author working directory are not
project authority. The graph's actual root and stored source, plus release
credits, identify the production. The main project has 504 beats from zero,
Q16 beat frequency 152917 (nominal 140 BPM), editor 640×360. Use exact
rational 48 kHz sample-clock conversion for authored cues, not per-frame or
rounded repeated beat intervals. Seconds below are rounded to milliseconds.
The actual Vorbis stereo recording is 44.1 kHz and 215.968413 s; the
reference visual clock ends at about 216.000 s, including the final fade.

| Beats / sec | Reference clip and authored carrier / controls |
| --- | --- |
| 0–32 / 0.000–13.714 | `p08/s052 c_intro`: regular grid + sky, accelerating camera approach and orbit (`p08/s010`), field-phase reveal and bloom. |
| 32–48 / 13.714–20.571 | `p09/s048 c_pre_aa`: regular grid, distance and orbit change, AO/bloom; first full groove. |
| 48–64 / 20.571–27.429 | `p09/s015 c_pre_ab`: second regular grid + sky angle, narrowing distance/retargeting, retained AO/bloom. |
| 64–96 / 27.429–41.143 | `p09/s030 c_pre_b`: regular grid + sky, moving target, distinct field extrema. |
| 96–128 / 41.143–54.857 | `p10/s029 c_pre_c`: deforming grid, near-camera distance grows, repeated orbit. |
| 128–160 / 54.857–68.571 | `p11/s014 c_pre_d`: irregular splitter cube + sky, rolling/tracking camera, animated field bias/center, AO/focus/bloom. |
| 160–192 / 68.571–82.286 | `p11/s015 c_pre_e`: splitter cube + sky, camera spline `cs`, AO/focus/bloom. |
| 192–224 / 82.286–96.000 | `p10/s032 c_pre_f`: smaller deforming-grid variation, orbit approaches. |
| 224–312 / 96.000–133.714 | `p12/s000 c_break`: cave, morph grid, textured cell variation, vertex displacement, camera spline `sc`, shaped texture amplitude `fx`, AO/focus/bloom; restrained break then buildup. |
| 312–344 / 133.714–147.429 | `p13/s021 c_post_aa`: textured splitter/near detail, AO/focus/bloom and the full-groove return. |
| 344–376 / 147.429–161.143 | `p13/s045 c_post_ab`: textured splitter second variation, AO/bloom. |
| 376–408 / 161.143–174.857 | `p14/s002 c_post_c`: textured regular grid, fast camera approach/orbit and AO/bloom. |
| 408–440 / 174.857–188.571 | `p14/s029 c_post_d`: textured half-grid/control with sweeping roll; no AO/bloom node in this branch. |
| 440–472 / 188.571–202.286 | `p08/s081 c_post_e`: back to regular grid and AO/bloom, camera recedes. |
| 472–504 / 202.286–216.000 | `p08/s018` via `c_outro`: regular-grid fade/bloom and closing overlay; music decays. |

Text overlays: organization `p15/s038`, beats 4–16; title `p15/s043`,
8–32; stock credit names/production slate start at 472, 474, 476, 478, 480,
and 484 and all end at beat 500 (see `p15/s058, s047, s049, s051, s053,
s059`). Render pass, center/size, tint/fade and normalized positioning are
part of the required behavior, not only the strings. Keep the 2D layers'
contrast against changing scenes and document the new glyph design.

Cross-check: primary authors [Chaos and kb](https://www.pouet.net/prod.php?which=54209)
describe the regular and randomly sliced carriers, four moving potential
sources, thresholded coverage/edge tint, vertex wobble, texture-driven cells
and AO/DOF/glow. [Creator playback capture](https://www.youtube.com/watch?v=wXE2pn_s818)
and the [original delivered archive](https://files.scene.org/view/parties/2009/tum09/demo/high_end/fr-062.zip)
are the reference for subsequent paired image/motion and full audiovisual
comparison. The initial record used source/cue data and creator explanations. A later
[capture-preview audit](kb-reference-preview.v1.json) recorded 108 creator
frames at 2-second spacing, confirming the full ordered visuals and informing
independent color/depth/geometry edits. Neither record claims isolated
execution of the original D3D9 player, a continuous audiovisual playback,
or same-renderer pixel parity.

Actual pinned mixed Ogg inspection (FFmpeg Vorbis decode; stereo RMS by
source-clock section; 1024-sample Hann STFT on 22.05 kHz diagnostic resample,
111-sample hop and log-band positive spectral flux) found high-band peak
periodicity near 140.22 BPM at finite analysis resolution, with ~20 ms
phase relative to the nominal 140 grid, and stronger off-grid secondary
periodicities in some bands. The main audible-energy changes align with
0–32 (−19.5 dBFS), 32–224 (roughly −8 to −10), 224–312 (−16 to −17,
buildup from 304 about −14), 312–472 (roughly −7.6 to −9.5) and the long
outro tail (−25 then −48..−59). This is mixed-signal and cue evidence,
not a transcription, a recovered meter/stem/MIDI, a listening sign-off,
or an identification of the original synthesis/FX patches.
See the [measured signal report](sopho-clock-scan.v1.json).

## Initial gap/decision matrix

| Reference IDs / grouped use | Required observable behavior and control | Current reusable path | Decision / next evidence |
| --- | --- | --- | --- |
| `p05/s018` root, 15 visual clips, five `Wz4Render.Spline` providers, `p05/s001 Beat` | Continuous 504-beat sequence with cuts, layered overlays, camera and local normalized automation, locked to the score | `nw.shader.film`, typed shot/object/light/effect tracks, scene cues, existing transport/cuts/History resets; Studio retimes object keys | Reuse shared film timeline. Enter editable curves/keys as data, not a WZ4 interpreter or per-shot engine branch. Confirm scene boundaries, cross-curve/cue alignment, reverse/seek, intro/break/outro and graph edits. |
| `p06` regular/morph grids, `splittercube` `p06/s017`, BSP conversion, camera branches `p08–p14` | Thin sheets/cells, distinguishable near/interior silhouettes on regular and irregular static carriers; deformation without destructively rebuilding topology | `nw.geom.box`, repeat, transform, CSG geometry DAG, twist/bend/displace, standard scene instances; indexed geometry exists elsewhere, not automatically a film mesh API | Test independent planar/wedge constructions in shared film first. If analytic solids alter occluding surface/thickness materially, use a small general shared surface representation/bridge rather than pretending all BSP operators are missing or porting their algorithms. Compare camera-edge/slice/full-profile outputs. |
| 15 `ModShader.SphereSlicer`; 15 `Wz4Render.ModSlice` (e.g. `p08/s012, p11/s000, p12/s024`) | Time-varying potential from several centers, phase remap, accepted band, independent border tint on surviving surfaces; influences primary/reflected/shadow rays | Existing field-specialized solids, scene material/lighting and optional DXR candidate acceleration; existing geometry SDF is not per-surface clipping | First proven shared semantic gap: generic editable animated world-space field mask and edge tint, not two legacy-named operators. Use typed bounded finite inputs and common exact semantics; candidate filtering must not skip valid farther surfaces. Add second usage plus boundary, shadow/reflection/fallback and authoring controls. |
| `p07` bitmap Cell/Perlin/Rotate paths and `p12/s032 Displace` | Seeded cell scale/amplitude/phase and spatial modulation, smooth time-varying surface wobble | Shared noise and geometry field/deformation/budget controls exist; arbitrary material sampler/deformation animation is not implied | Reuse measured geometric/noise facilities first. Extend generic sampled cell modulation only when the cave/return shape cannot be expressed; include another non-demo set of inputs. |
| Common film carrier + `ModMaterial`, light/environment, 13 Bloom, 12 SSAO, four DoF branches | Color/alpha and lighting depth, selective glow/focus and composition | Shared material, local lights, shadows/reflections, depth, bloom/tone and temporal History; optional DXR/NW-17 can lower execution only | Reuse lighting/bloom; compare scope-matched depth-aware AO/focus witnesses. Add isolated reusable depth controls if visually blocking; no universal costly post stack or unsupported performance claim. |
| `p15` credit roots and text export inventory | Legible editable normalized overlays, title/credits/fades; no absent DIN font | Authored stencil glyphs exist in NW-15 but are geometry-specific; layer composition is a distinct capability | Generalize a procedural text/normalized-layer path or use a properly licensed bundled replacement with clear credit, no baked reference overlay. Test string/position/color edits with production and independent fixture. |
| Pinned `sopho (edited).ogg` and 0/32/224/304/312/472/500/504 cue grouping | Independently authored layered synth/beat/bass/harmonic score, audible arrangement sections, reusable envelope/patch controls and clean sample clock | NWAS v3 patterns, tracks/buses/gain automation, sine/square/saw/triangle/noise, ADSR, one-pole filter, WASAPI and exact cue/seek tests | First write and listen to existing expressive layering with independent score/patches. Only add bounded reusable DSP at a demonstrated listening gap (e.g. pitch envelope/resonance) and prove partitioned/seek PCM parity. No original audio in package, no claim of sound acceptance from spectral measurements. |
| Full 504-beat playback and final physical handoff | Measure an entire ≈216 s embedded score in the usual foreground protocol, including preroll, tail, endpoint, pacing and cue evidence | The normal native registry/export supports long NWAS. The physical runner's `native_playback_limits` independently rejects a verified song longer than 180 s. Hosted green does not cover this | Extend the shared collector's bounded, identity-bound full-playback admission without an arbitrary short-song cutoff. Preserve verified manifest ↔ embedded NWAS duration/hash, finite process lead/tail/budget and deterministic early failure. Test 216 s and genuinely out-of-policy, unbound, truncated and inconsistent cases before handing over a Windows ZIP. |

### Selected first implementation slice, after publication

Prove one reusable editable **world-space material mask/phase/edge-tint**
through production film schema, compiler/normal export, normal Common player
and actual hosted capture, using an independent control/parameter variation
plus the 0–32 regular-grid opening. Exercise a clipped nearer surface with a
valid farther surface and matching Common/optional semantics before building
the full sequence on it. Keep Fallback/optional reconstruction independent and
validate the supplied depth/motion inputs where eligible; do not make NVIDIA
libraries mandatory. In parallel at the authoring level, map the 504-beat
clock to an editable NWAS score and the scene controls using existing
features first. Integrate later scenes, material/depth effects and title/credit
layers in this same issue against its reference rows. Any remaining visually
blocking gap is a concrete later change in this PR, not blanket operator
parity.

Deliver standalone Common and qualified optional artifacts through the
unchanged product CI on the exact candidate. Required final visual and
listening acceptance and matched Ada playback remain the owner's physical
validation, with NW-19 open and its PR unmerged for that decision. Local
decoder or compiler checks are not hosted Windows/RTX evidence.

## Implementation trace for the full editable candidate

The complete [`nw19.the_cube` source and cue ledger](README.md) implements
15 ordinary film shots and eight title sheets. This update records what was
actually built; it does not change the pinned inventory, the original-source
expectations above, or native/owner acceptance.

| Initial group | Reused or extended path | Concrete local evidence and limit |
| --- | --- | --- |
| Root, action clock and cues | Normal film shot tracks/cuts, exact 48 kHz Q16-derived cue graph, cue-gated lights and static exact seeds | 15 matching reference IDs and an effective 32-time proof inventory (19 authored times plus required unsampled cuts/light onsets, before/after the first cut, all shots, major audio boundaries, title, credits and endpoint). No seek-based mutable special effect state. |
| Regular, split, morph and cave carriers | Ordinary repeat, CSG, transforms, camera tracks, action-tick surface masks, local seeded geometry displacement; no BSP/legacy texture port | `FrameOracle` local Full HD crops include all phases. Actual studio/native contrast, motions, ray boundaries and matched images remain to check. |
| Clipped geometry phase, tint and sampling | Shared editable `surface_mask` for Common/Fallback and DXR; binary32-safe coverage, periodic wrap and bounded ray continuation | Independent ordinary geometry and genuine DXC controls cover rejected/accepted depth, tint, moving masks, negative and large-X periodic cases. No atlas, extra player or package wire format. |
| Depth, glow and framing | Normal point lights/shadows/bloom/tone plus editable low-radiance sky/ambient and expected angle/depth cues | This is not the original SSAO or defocus kernel; treat visible fit, especially cave/return surface and focus profiles, as a specific comparison question, not proven parity. |
| Credits and artist/title | Shared ordered post-tone Q16 glyph composition, absolute presentation fades plus independent final scene fade | Editable text edits/befores/ends and exact crop semantics proven locally. No font or image is read. Unsupported pre-tone vendor or scene History composition is explicitly rejected; normal DXR retains text. |
| Full “sopho” arrangement and cue sync | Shared NWAS v3 with independent pitched bass/theme, percussion, cave and return patches/buses; same sample clock as the visual timebase | Actual full C++ PCM plus edit/chunk/clock tests. The original source Ogg was analyzed, not embedded. Artistic listening comparison and real endpoint health remain separate. |
| Delivery and provenance | Existing exact-source registry, independent links/proofs, optional DXR build, verified Windows physical transfer; no new workflow | Hardware capture window reuses ordinary bounded NWAS policy and keeps the bound embedded song, rejection controls and complete fractional endpoint. Full green CI and actual owner RTX/look/listen remain outstanding. |
