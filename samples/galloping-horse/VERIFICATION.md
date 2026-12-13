# What the horse sample verifies

## The film you can edit

The parent binds four ordinary Studio visual graphs, without stitching movies or launching a second player. The sixteen camera shots live inside those children: **5 dawn, 4 high sun, 3 storm and 4 moonlit**. Their native timeline is continuous through the exclusive end at tick **11,717,632**. The first canter-to-gallop and rain cut land at ticks 2,110,080 and 6,322,560. That is authored alignment to the score, not a measurement of audio/display latency.

The four graphs contain 771 / 648 / 1,226 / 453 scene objects. This includes articulated sockets, individual hair locks, wind and field repetitions and light/weather controls. It is not a triangle count or an artistic quality score. Stock Common computes real visibility/shadow rays in all four acts. In the storm there is one bounded reflection bounce on the wet surfaces. Its 48 m visibility range also bounds traversal during rain; the brighter acts use 68 m. No sample-specific shader or player implementation is required.

## Locomotion and audio

[The locomotion receipt](evidence/locomotion.json) comes from actual hierarchical transforms in all four authored scenes. On the common 48 kHz clock, nine measurements in every one of 1,297 accepted contacts gave **11,673 observations**. Maximum world-space horizontal hoof-centre travel within a stance was **0.033670 m**, p95 **0.027724 m**. The tracked point is the centre of the authored hoof, not the sole. The test samples; it is not a bound for untested instants. It restores the common world-space origin for contacts crossing a child boundary, verifies four distinct footfalls and checks actual all-four-hooves clearance in two successive gallop strides.

A separate side-trot witness uses the upper forelimb's body-local transform at 48 Hz from 25 through 27 seconds. The recorded fore-aft travel relative to the body is 37.2 mm (left) and 32.4 mm (right). Both shoulder sockets translate during weight transfer, in addition to upper and lower bone rotation, with the pastern corrected against its target. This checks visible articulation, not veterinary validation.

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

The [Studio edit receipt](evidence/studio-edit.json) changes the actual first child's ribcage geometry, cheek material, tail animation and first-shot camera (43° to 39°). Both complete native NWP packages are independently exported, decoded and compared: the first scene must change, all three untouched scenes and the complete audio must not. The four encoded cue windows must match the editable timeline. The recorded development run uses the [merged NW-35 engine](https://github.com/Bateriusz/nodewerk/commit/c3555618f4ceec5bbefaea2c68ebc5fab5bd1002) and a stock Linux Microsoft DXC 1.8.2407 in explicit diagnostic mode because the Linux and Windows version strings differ. It is evidence for native compilation and linkage, **not** release qualification on Windows.

[The 16-shot sheet](evidence/views.png), [five moving gaits](evidence/five-gaits.gif) and [two uninterrupted cut/gait transitions](evidence/transitions.gif) are actual draws from the linked children using the unmodified stock CPU reference renderer with authored camera, lights, shadows, rain, reflections and tone mapping. Only the diagnostic raster changes. The sheet has 256×144 frames; sequences have 128×72 source frames, enlarged 2× and labelled outside the frame. Ticks are 4,000 apart (12 frames per second). [Still/gait](evidence/capture-receipt.json) and [transition](evidence/transition-receipt.json) receipts identify the child, local/global ticks, actual raster and SHA-256 of every raw RGB8 image. None of the stills or GIFs are used at playback.

Run `powershell -NoProfile -File samples/galloping-horse/verify-build-root.ps1` on Windows to check SDK path selection in the real build helper. This covers explicit, environment-only and checkout-relative roots (including names containing spaces) through a controlled compiler test double; it does not exercise native executable linking.

A distributable Windows EXE requires the strict hosted release path. A software image, successful NWP export or local activation is not evidence of physical DXR dispatch, GPU utilisation, FPS, audio underruns or frame pacing. For optional Common/DXR comparison use global tick 2,304,000 (48 seconds), the same editable source, lens and unaltered score, and the exact released package on RTX. Do not compare screenshots from different shots or substitute the older single-act benchmark.

## Previous Windows control

The [unchanged single-act technical baseline](https://github.com/Bateriusz/nodewerk/commit/35bc0583467557aaec1f2884ff370ee43a78e242) qualified on [Windows and independent Linux validation](https://github.com/Bateriusz/nodewerk/actions/runs/47647503798) after NW-35 fixed two world-static inverse coefficients which had differed between hosts. Its [four-edit receipt](https://github.com/Bateriusz/nodewerk/blob/35bc0583467557aaec1f2884ff370ee43a78e242/samples/galloping-horse/evidence/studio-edit.json) remains available for comparison. That run does not qualify the new four-act exhibition, which must pass on its own published revision.

## Optional ray-query binding: compiler evidence only

The [exact generic inline-DXR development revision](https://github.com/Bateriusz/nodewerk/commit/4a2b30fa765ad041b8d3fe9f52d6929187141703) accepted all four actual horse clips using the unchanged Common package named in the Studio receipt. Its Linux DXC path generated and decoded four genuine SM6.5 world-space ray-query slots (1, 4, 7 and 10), one per act, with the original first and last ticks intact. The optional NWD2 resource SHA-256 was `1dacb2de876989ff73a60c2ae1581a41689b256f82b73c013532179988cdf7cf`, bound to the ordinary package `a37712d8361d481b68f3e3f6fd2684e3d9bc687fe63bf359c742264e898628b2`. This was a local compiler/decoder check; it did not link or execute the optional Windows comparison EXE, establish Common/DXR frame parity, or time a physical RTX. The default release does not rely on that separate SDK feature.

## Coat study

The closest views still have a smooth, somewhat sculpted-looking short coat. A stock-operator trial used two stretched procedural displacement bands (amplitudes 1.25 mm and 0.52 mm) on the torso, neck and head. At global tick 4,404,000, in the same 144×108 native raster crop (x=672, y=450) under the same high sun, the added relief read as pebbled skin instead of hair. Over the same 12×12 interior patch (x=750, y=505), the stock CPU renderer made 24,544 field-distance calls instead of 16,810, 46% more. This is a fixed-patch evaluator count, not GPU frame time or a whole-film benchmark. The production version retains smooth short coat with geometric mane, tail, eyes, ears and nostrils, rather than adding that expensive false detail.
