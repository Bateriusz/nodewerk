# What the horse sample verifies

## The film you can edit

The parent binds four ordinary Studio visual graphs, without stitching movies or launching a second player. The sixteen camera shots live inside those children: **5 dawn, 4 high sun, 3 storm and 4 moonlit**. Their native timeline is continuous through the exclusive end at tick **11,717,632**. The first canter-to-gallop and rain cut land at ticks 2,110,080 and 6,322,560. That is authored alignment to the score, not a measurement of audio/display latency.

The four graphs contain 1,391 / 855 / 2,562 / 561 scene objects, including the authored tuft, stone and horizon placements along a 1.376 km world-space route. This is not a triangle count or an artistic quality score. Stock Common computes real visibility/shadow rays in all four acts. In the storm there is one bounded reflection bounce on the wet surfaces. Its 48 m visibility range also bounds traversal during rain; the brighter acts use 68 m. Three world-fixed repeated rain bands advance diagonally through the scene and wrap by exact lattice offsets. The stock renderer does not require separate animation curves for every drop or camera-facing rain. No sample-specific shader or player implementation is required.

## Locomotion and audio

The [reproducible locomotion receipt](evidence/locomotion.json) measures actual editable world transforms and ray-projected ground flow, not playback or camera retiming.

| Stable action | World travel | Left-hind repeat stride |
|---|---:|---:|
| Walk | ~1.45 m/s | ~1.36 m |
| Trot | ~3.40 m/s | ~2.09 m |
| Canter | ~5.00 m/s | ~2.78 m |
| Extended gallop | 8.79–9.45 m/s | 4.46–4.80 m |

The stock pose at fixed 48 kHz score ticks shows four separate gallop footfalls and two consecutive gathered flights. Its 95th-percentile fore/hind spread over the three faster shots rises to 2.42–2.53 m versus 2.06–2.08 m in the canter shots. A stationary point on the earth projected at 1080p moves 2,728–3,734 px/s in the gallop camera holds, corroborating the physical difference without serving as the stride measurement. During gait transitions, fixed ground targets constrain the torso height and the hind/fore joint solution; the model does not shorten or shift a planted foot to accommodate the next pose.

Nine time samples across each of **1,614 stances** give **14,526 horizontal observations**. The centre of a planted hoof moves by at most **2.15 mm** (p95 **1.38 mm**) in those samples. A separate stock scalar-field check finds the lowest sampled sole crossing against the actual terrain over 150 ticks around shot/gait switches. Worst sampled planted clearance or penetration is **0.974 mm**. At the previously contested tick **1,071,422**, LH, RH and LF support the horse with signed clearance +0.244/+0.321/+0.058 mm; the now airborne RF sole is +75.026 mm clear and no longer appears in the support ledger. The measurements sample time and space, not a continuous bound on every possible frame and contact patch.

At side trot the forelimb sockets translate and rotate independently. The 25–27 s body-local witness at 48 Hz finds ~69.5 mm of fore/aft shoulder travel on each side. The phase changes were authored, not fitted to one individual horse. See [the motion and landscape reference studies](PROMPT.md#study-references-not-source-assets).

The master binds the same **4,003,627-byte NWAS4** as the accepted NW-24 audio:
`e47a38f46f6c90cc404092eb0e7cea21aa4efa0a17c6d9a2cd156d5f9facbc99`.
The corresponding approved 48 kHz stereo PCM16 hash is
`0babe373cf8f987f49ac069b5f4f907b9db5d4513dc5e980dedccabe0c5729d5`.
There is no silent coda, external recording or replacement score.

## Reproduce the proofs

From the repository, in new output directories:

```sh
python samples/galloping-horse/sample.py stage build/horse-edit
python samples/galloping-horse/sample.py inspect build/horse-edit
python samples/galloping-horse/verify_edit.py --dxc /path/to/pinned/dxc
python samples/galloping-horse/evidence.py --graph build/horse-edit/galloping-horse.nwgraph --output build/horse-captures --jobs 4
python samples/galloping-horse/evidence.py --graph build/horse-edit/galloping-horse.nwgraph --output build/horse-transitions --jobs 4 --transitions
```

The [Studio edit receipt](evidence/studio-edit.json) changes the actual first child's ribcage geometry, cheek material, tail animation and first-shot camera (43° to 39°). Both complete native NWP packages are independently exported, decoded and compared: the first scene must change, all three untouched scenes and the complete audio must not. The four encoded cue windows must match the editable timeline. The recorded development run uses [the stock engine after NW-37 merged](https://github.com/Bateriusz/nodewerk/commit/26003bc848f46cb3fab506fd76ae6b8c88db32e7) and a stock Linux Microsoft DXC 1.8.2407 in explicit diagnostic mode because the Linux and Windows version strings differ. It is evidence for native compilation and linkage, **not** release qualification on Windows.

[The 16-shot sheet](evidence/views.png), [five moving gaits](evidence/five-gaits.gif) and [two uninterrupted cut/gait transitions](evidence/transitions.gif) are actual draws from the linked children using the unmodified stock CPU reference renderer with authored camera, lights, shadows, rain, reflections and tone mapping. Only the diagnostic raster changes. The sheet has 192×108 frames; sequences have 112×63 source frames, enlarged 2× and labelled outside the frame. Ticks are 4,000 apart (12 frames per second). [Still/gait](evidence/capture-receipt.json) and [transition](evidence/transition-receipt.json) receipts identify the child, local/global ticks, actual raster and SHA-256 of every raw RGB8 image. None of the stills or GIFs are used at playback.

Run `powershell -NoProfile -File samples/galloping-horse/verify-build-root.ps1` on Windows to check SDK path selection in the real build helper. This covers explicit, environment-only and checkout-relative roots, including inference in folders with spaces and the separate DXR opt-in, through a controlled compiler test double; it does not exercise native executable linking.

A distributable Windows EXE requires the strict hosted release path. A software image, successful NWP export or local activation is not evidence of physical DXR dispatch, GPU utilisation, FPS, audio underruns or frame pacing. For optional Common/DXR comparison use global tick 2,304,000 (48 seconds), the same editable source, lens and unaltered score, and the exact released package on RTX. Do not compare screenshots from different shots or substitute the older single-act benchmark.

## Previous Windows control

The [unchanged single-act technical baseline](https://github.com/Bateriusz/nodewerk/commit/35bc0583467557aaec1f2884ff370ee43a78e242) qualified on [Windows and independent Linux validation](https://github.com/Bateriusz/nodewerk/actions/runs/47647503798) after NW-35 fixed two world-static inverse coefficients which had differed between hosts. Its [four-edit receipt](https://github.com/Bateriusz/nodewerk/blob/35bc0583467557aaec1f2884ff370ee43a78e242/samples/galloping-horse/evidence/studio-edit.json) remains available for comparison. That run does not qualify the new four-act exhibition, which must pass on its own published revision.

## Optional ray-query binding

The stock [generic inline-DXR exporter](https://github.com/Bateriusz/nodewerk/pull/103) builds a separate comparison product from this exact authored master. The standard FHD release remains Common; the hardware path is not a condition for ordinary playback.

Local native export and independent Studio edit agreed on an ordinary 17,736,452-byte package, SHA-256 `c8141441deb5e884167363367b66cfa5e2784384cb24792560417eef1c0ab08a`. The actual comparison created four stock SM6.5 slots (1/4/7/10); decoded NWD2 SHA-256 `db0e42eac384d40c7fa28df4cb5ce166cfc0ba4c2bf80dafaa34353d1c02ee76`. The compiler/decoder test did not execute a Windows EXE.

Use the paired global ticks and the [Common/DXR hardware procedure](README.md#optional-ray-tracing-comparison) on the same package and camera at each tick. Until measured on RTX, neither host compilation nor the CPU reference establishes frame parity, audio-device behaviour or a performance advantage.

## Coat study

The closest views still have a smooth, somewhat sculpted-looking short coat. A stock-operator trial used two stretched procedural displacement bands (amplitudes 1.25 mm and 0.52 mm) on the torso, neck and head. At global tick 4,404,000, in the same 144×108 native raster crop (x=672, y=450) under the same high sun, the added relief read as pebbled skin instead of hair. Over the same 12×12 interior patch (x=750, y=505), the stock CPU renderer made 24,544 field-distance calls instead of 16,810, 46% more. This is a fixed-patch evaluator count, not GPU frame time or a whole-film benchmark. The production version retains smooth short coat with geometric mane, tail, eyes, ears and nostrils, rather than adding that expensive false detail.

## Exact editable serialization

The stock scene reader already defaults an omitted key interpolation to linear,
and integral JSON number spellings represent the same authored transform after
decoding. This preserves the complete authored controls, including every knot,
all nondefault interpolations, and a negative zero when present. It does not
introduce a packed or opaque asset. An independent native export of both source
representations yielded byte-identical complete Common packages after replacing
only the exact-source compiler fingerprint with the earlier value for that
local comparison. The actual compact export embeds its own fingerprint and
remains subject to strict release validation against its own source hashes.
The render receipts retain the original hashes and the five independently
re-rendered compact-source RGB8 witnesses. Every scene table, shader, cue and
audio byte matched; images are only evidence, never runtime inputs.
