# What the horse sample verifies

## The film you can edit

The parent binds five ordinary Studio visual graphs, without stitching movies or launching a second player. The sixteen camera shots live inside those children: **5 dawn, 4 high sun, 3 storm and 4 moonlit**. Their native timeline is continuous through the exclusive end at tick **11,717,632**. The first canter-to-gallop and rain cut land at ticks 2,110,080 and 6,322,560. That is authored alignment to the score, not a measurement of audio/display latency.

The opening now uses a reachable section-loft trunk, separate plant silhouettes and sloping layered Badlands forms. It retains the actual hoof and terrain rig beneath the changed torso and camera. The later acts independently rebuild the weather, terrain staging, camera curves, shape and lighting while retaining the score clock and measured hoof trajectories. The five editable clips still span the same world-space travel and audio clock. The two linked storm graphs cover adjacent windows in the same authored act and share the geometry and original local clock. This is not a triangle count or an artistic quality score. Stock Common computes real visibility/shadow rays in all four acts. In the storm there is one bounded reflection bounce on the wet surfaces. Its 48 m visibility range also bounds traversal during rain; the brighter acts use 68 m. Three 63-cell route tiles carry continuous rain drift; whenever a tile shifts to follow the occupied action region it moves by integer lattice offsets without introducing arbitrary drop-position jumps inside the shared field. The stock renderer does not require separate animation curves for every drop or camera-facing rain. No sample-specific shader or player implementation is required.

## Locomotion and audio

The [reproducible locomotion receipt](evidence/locomotion.json) measures actual editable world transforms and ray-projected ground flow, not playback or camera retiming.

| Stable action | World travel | Left-hind repeat stride |
|---|---:|---:|
| Walk | ~1.45 m/s | ~1.36 m |
| Trot | ~3.40 m/s | ~2.09 m |
| Canter | ~5.00 m/s | ~2.78 m |
| Extended gallop | 8.79–9.45 m/s | 4.46–4.80 m |

The stock pose at fixed 48 kHz score ticks shows four separate gallop footfalls and two consecutive gathered flights. Its 95th-percentile fore/hind spread over the three faster shots rises to 2.30–2.40 m versus 1.99–2.01 m in the canter shots. The receipt separately reports the camera-dependent projected ground flow. It is not the stride measurement. During gait transitions, fixed ground targets constrain the torso height and the hind/fore joint solution; the model does not shorten or shift a planted foot to accommodate the next pose.

Nine time samples across each of **1,614 stances** give **14,526 horizontal observations**. The centre of a planted hoof moves by at most **2.061 mm** (p95 **1.530 mm**) in those samples. A separate stock scalar-field check finds the lowest sampled sole crossing against the actual terrain over 150 ticks around shot/gait switches. Worst sampled planted clearance or penetration is **0.821 mm**. At the previously contested tick **1,071,422**, LH, RH and LF support the horse with signed clearance +0.074/+0.247/+0.148 mm; the now airborne RF sole is +35.390 mm clear and no longer appears in the support ledger. The measurements sample time and space, not a continuous bound on every possible frame and contact patch.

The movement check covers 775 fully sampled moving limb cycles across the piece. Each foreleg has distinct shoulder, humerus/elbow, radius/carpus, cannon/fetlock and hoof transforms. The signed radius-to-cannon angle is measured in world x (forward) and y (up); zero means the segments are aligned, and negative means the distal segment folds posteriorly. The closest two corresponding left/right landmarks remain 0.29 m apart in the world lateral plane. This distinguishes real separation from perspective overlap. For the Dawn gallop checks, typical weight-bearing carpal angle is 11–12° from straight and the sampled posterior recovery reaches 105–115° in magnitude. A branch jump at an authored lift or strike is independently checked. These are measurements of the saved stylized example, not anatomical angle limits.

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

The [Studio edit receipt](evidence/studio-edit.json) changes the actual first child's ribcage geometry, cheek material, tail animation and first-shot camera (43° to 39°). Both complete native NWP packages are independently exported, decoded and compared: the first scene must change, all four untouched scenes and the complete audio must not. The five encoded cue windows must match the editable timeline. The recorded development run uses the stock engine and a stock Linux Microsoft DXC 1.8.2407 in explicit diagnostic mode because the Linux and Windows version strings differ. It is evidence for native compilation and linkage, **not** release qualification on Windows.

[The 16-shot sheet](evidence/views.png), [five moving gaits](evidence/five-gaits.gif) and [three uninterrupted cut/gait transitions](evidence/transitions.gif) are actual draws from the linked children using the unmodified stock CPU reference renderer with authored camera, lights, shadows, rain, reflections and tone mapping. Only the diagnostic raster changes. The sheet has 192×108 frames; sequences have 112×63 source frames, enlarged 2× and labelled outside the frame. Ticks are 4,000 apart (12 frames per second). [Still/gait](evidence/capture-receipt.json) and [transition](evidence/transition-receipt.json) receipts identify the child, local/global ticks, actual raster and SHA-256 of every raw RGB8 image. None of the stills or GIFs are used at playback.

Run `powershell -NoProfile -File samples/galloping-horse/verify-build-root.ps1` on Windows to check SDK path selection in the real build helper. This covers explicit, environment-only and checkout-relative roots, including inference in folders with spaces and the separate DXR opt-in, through a controlled compiler test double; it does not exercise native executable linking.

A distributable Windows EXE requires the strict hosted release path. A software image, successful NWP export or local activation is not evidence of physical DXR dispatch, GPU utilisation, FPS, audio underruns or frame pacing. For optional Common/DXR comparison use global tick 2,304,000 (48 seconds), the same editable source, lens and unaltered score, and the exact released package on RTX. Do not compare screenshots from different shots or substitute the older single-act benchmark.

## Previous Windows control

The [unchanged single-act technical baseline](https://github.com/Bateriusz/nodewerk/commit/35bc0583467557aaec1f2884ff370ee43a78e242) qualified on [Windows and independent Linux validation](https://github.com/Bateriusz/nodewerk/actions/runs/47647503798) after NW-35 fixed two world-static inverse coefficients which had differed between hosts. Its [four-edit receipt](https://github.com/Bateriusz/nodewerk/blob/35bc0583467557aaec1f2884ff370ee43a78e242/samples/galloping-horse/evidence/studio-edit.json) remains available for comparison. That run does not qualify the new four-act exhibition, which must pass on its own published revision.

## Optional ray-query binding

Use the stock [generic inline-DXR exporter](https://github.com/Bateriusz/nodewerk/pull/103) to attempt the independent same-source comparison product. The offline 1080p study compiled five world-route SM 6.5 shader slots and decoded the NWD2 resource against the exact Common package. It does not link a Windows EXE or establish hardware execution, parity, or speed. The standard FHD release remains Common; the hardware path is not a condition for ordinary playback.

Build the comparison anew from the saved master. Reusing an old archive would change the scene tables and opening camera; it would not be a valid same-view comparison. On the **historical** local NW-39 baseline, stock inline-DXR compilation produced five world-route SM 6.5 entries (slots 1, 4, 7, 10, 13) bound to the exact Common package. The inspected NWD2 sidecar SHA-256 is `cd229e85378e49d2750a7f07e97b7d0cdc4938717ae7f0da2e5b7335fa9535af`. This does not claim that Windows or RTX has run the sidecar, or that it is faster. The compiler/decoder check cannot execute the Windows player on the Linux development host.

Use the paired global ticks and the [Common/DXR hardware procedure](README.md#optional-ray-tracing-comparison) on the same package and camera at each tick. Until measured on RTX, neither host compilation nor the CPU reference establishes frame parity, audio-device behaviour or a performance advantage.

## Coat study

The reauthored silhouette and bay material still read as a procedural sculpture in the closest software frames, not a photoreal coat. The coyote trot has keyed two-link limbs: across 162 sampled analytic stance spans the paw center moved at most 0.42 mm horizontally, and inferred center-to-sole height erred by at most 1.45 mm on the flat opening route. These sampled transforms are not a claim about continuous contact, biological gait accuracy or visible likeness.

The previous closest views also had a smooth, somewhat sculpted-looking short coat. A stock-operator trial used two stretched procedural displacement bands (amplitudes 1.25 mm and 0.52 mm) on the torso, neck and head. At global tick 4,404,000, in the same 144×108 native raster crop (x=672, y=450) under the same high sun, the added relief read as pebbled skin instead of hair. Over the same 12×12 interior patch (x=750, y=505), the stock CPU renderer made 24,544 field-distance calls instead of 16,810, 46% more. This is a fixed-patch evaluator count, not GPU frame time or a whole-film benchmark. The production version retains smooth short coat with geometric mane, tail, eyes, ears and nostrils, rather than adding that expensive false detail.

## Exact editable serialization and storm cut

The scene reader already defaults an omitted key interpolation to linear, and integral JSON number spellings represent the same authored transforms after decoding. Complete editable keys and every nondefault interpolation are retained for each linked window, including the neighboring keys needed to evaluate each window end. The outside-window keys omitted from one storm graph remain accessible in the other graph wherever they drive playback.

The Cloudburst split at tick 8,832,000 still uses the original storm clock (source tick 2,509,440). At that boundary the two current graphs evaluate to identical transforms across 864 active objects and the same camera and scene controls; this is a seam-data check, not an image parity result at adjacent ticks. The historical unreauthored graphs separately matched all four reference frames around that split; those renders do not qualify the new camera, geometry or light.

The **historical** exact-source fingerprints and all five native scene tables were independently re-lowered from the then-saved files on the NW-39 baseline and verified byte-for-byte against the local **19,864,071-byte** Common NWP, SHA-256 `391f5448e587bfd58405a1ed77ed21fe67557ea216cfff91c53926a1af580005`. The selection interval for the second linked Storm starts at its original nonzero local tick. An independent native build on the subsequent [NW-38 main baseline](https://github.com/Bateriusz/nodewerk/commit/59ad3ffbc50a7e25477fb4943aa4eea400a672d3) produced the identical entire package; that historical film did not contain a section-loft source. This is historical native source/package evidence; hosted Windows release and physical playback remain separate. Images are evidence, never runtime inputs.
