# Verification boundaries

## Shape, gait and score

The authored Full HD scene has 444 scene objects and 16 camera shots.
The stock Common native compiler admitted the production and lowered
`CSMain`, `FilmPrepare`, `FilmRefit` and the shared composition pass
`FilmCompose`. No shader or playback implementation is in this sample.

At 9 evenly spaced sample ticks in each of 1,297 accepted stances
(11,673 observations), the maximum horizontal world-space hoof travel was
**0.033670 m**, p95 **0.027724 m**, against the reference's 0.05 m target.
It was measured from the actual parented transforms of all four hooves, not
estimated from the storyboard. At gait transitions some close touchdown
candidates are deliberately suppressed rather than treating one long stance
as two steps. The contacts test separately checks two complete consecutive
gallop cycles for four distinct touches followed by simultaneous suspension.
Run `sample.py inspect <staged-folder>` for their actual ticks and sole-center
height measurements.

Decoded the actual embedded NWP score and rendered it with the unmodified C++
engine. Output was 11,717,632 stereo PCM16 frames at 48 kHz, zero clipped
samples, SHA-256 `0babe373cf8f987f49ac069b5f4f907b9db5d4513dc5e980dedccabe0c5729d5`
over PCM bytes, exactly matching the approved NW-24 receipt. This
sample binds its independently linked NWAS4 bytes directly, with no replaced,
sampled or pre-rendered soundtrack. Score and picture share the exclusive
endpoint 11,717,632, a 48 kHz sample clock and zero silent coda.

The actual encoded score is 4,003,627 bytes. The parent starts at tick zero
and uses the exact cut ticks in the storyboard and camera; there is no
clip-relative resampling. The two principal entrances are 2,110,080 and
6,322,560 ticks on the same timeline, with zero nominal discrepancy at the
authored boundary; that is not a measured physical audio/display latency.

## SDK selection when extracted

Run `powershell -NoProfile -File samples/galloping-horse/verify-build-root.ps1`
in Windows PowerShell 5.1 (or run the same file with PowerShell 7).
The test stages temporary projects with paths containing spaces, then checks
the documented environment-only, explicit-over-environment and checkout-relative
choices in the real build helper. A controlled compiler test double stops
at invocation. This checks argument/environment forwarding, not native linking.

## Earlier-main control and genuine authoring dependency

On `9d7edfca466e71876625b5d4147e2e75a5b57c4b`, a test using the ordinary
legacy production/geometry/scene peer route exported the first art revision
with an actual Microsoft Linux DXC v1.8.2407 release (diagnostic
`--allow-unpinned-dxc`: Linux reports the commit rather than the Windows
version string). That NWP contained four genuine DXIL blobs, was 5,646,359
bytes, and independently repeated at SHA-256
`01067deed02f97b95f656464526df38dcbd3f7dbf6acd4401db9ba10ec7e88d7`.
This is **not the Windows release receipt**, nor a claim of physical playback.
It predates the new explicit child-graph binding.

The baseline is an important negative test. Changing the first shot's FOV
from 47° to 39° in the real Studio editor session and saving/reopening its
child graph changed the child's semantic identity from
`4bbab30094db1edb6eb8c07c0b31649894484378c8e563bbb73536ece29a78db` to
`e8deb5198d6cc75e434b252c94148107bcffff255a7ae908cdc76cc51372cce4`.
But the full exported NWP was still byte-for-byte unchanged, since the old
reader selected only JSON peers. The current sample instead links the actual
`prairie.nwgraph` (NW-31). A changed camera or material must therefore change
the new output; a passing test must assert the package changes and not merely
that an editor save succeeds.

With the direct child binding, both the ordinary compiler and Studio export
produced a byte-identical **5,726,295-byte NWP** in the NW-31 development
qualification at [revision 22ed580](https://github.com/Bateriusz/nodewerk/pull/89/commits/22ed58046da8259a837c55e0a8b727d2f387f603).
The production sample rechecked the edit round trip on the merged engine
baseline `39191a7435b1997cd55c0f133695991cbe0d75c9`. An actual Studio editor
session edited the ribcage geometry, a copper material, the tail animation
and first-shot FOV (47°→39°), then saved and reopened the child. Two fresh
native exports on that baseline yielded
`a2e48c241e02bae43f7b44d1c0441f7689076696cec1c35d50866416384b4284` before and
`4e80d4504738f031d68fc3376262b531c5239a059777cb329f47d6fc0c8f899e` after.
The NWP scene tables differ, and both embed the exact same NW-24 audio.
The validator reads the actual `film_scene_v1` bytes and single full-length
cue from each encoded package when DXC is enabled. On the exact
[NW-34 candidate](https://github.com/Bateriusz/nodewerk/pull/96/commits/bc2472796fbf53eec0fcb9dcea886899afac17da),
the package scene table changed from `934ec10af6980df77b943ef8fbbe1285beeb744d54588f32380dca8dfbf2d37b`
to `c54293553d9245fb7b98db08337089e48ec62fc102fc7f98c297ace6e98b45b4` after
editing. The verified score and end tick were unchanged.
The current [Studio edit receipt](evidence/studio-edit.json) reruns the same
four edits on merged [NW-35](https://github.com/Bateriusz/nodewerk/pull/99),
engine `c3555618f4ceec5bbefaea2c68ebc5fab5bd1002`. The two native
scene tables hash to `256a1e032efeadee33abadad256912202da0c0b30b644d7e5887d4cda46044ec`
before and `809a2bdcb4e1966c6ed5d7f2d6e2e4435531223f4aed35cacf21e8fe1ebf91e7` after.
The full native packages and visual semantics differ; the score and
11,717,632-frame exclusive endpoint do not. Reproduce in a disposable staged
copy with `python samples/galloping-horse/verify_edit.py --dxc <pinned-dxc>`.
The checked receipt is local Linux DXC evidence, not a hosted Windows or physical RTX run.

The [previous Windows archive verdict](https://github.com/Bateriusz/nodewerk/actions/runs/47638816058/job/146050897788)
correctly rejected the earlier sample at its strict scene-table check. The
first Windows and Linux scene tables differed by six bytes across two
zero-roll static inverse coefficients. The original Windows executable
still fails that strict comparison when read as package data. On the merged
engine, both coefficients are exact positive zero; an independent source
re-lowering matches the entire corrected native scene table. The film graph,
animation, captures and soundtrack were not changed for this requalification.
Use only an artifact qualified by the current exact Windows producer and
independent Linux verdict.

## Visual evidence and limits

The reference capture program loads the stored visual graph, admits it with
the stock film compiler, and passes its scene and geometry to Nodewerk's
unmodified CPU reference renderer with original camera, material, authorship,
lighting, shadow, stepping and tone-map settings. It changes **only** the
raster size. Run:

```sh
python samples/galloping-horse/evidence.py --clip samples/galloping-horse/prairie.nwgraph --output build/horse-evidence --jobs 2
```

[views.png](evidence/views.png) is a sheet of seven labelled real 320×180 renders. The animated
[five-gaits.gif](evidence/five-gaits.gif) contains consecutive 128×72 renderer frames, 12 sample-clock
poses per second, at native speed within each labelled excerpt. The contact
sheet is not a GPU framebuffer and the animation is not upscaled native evidence.
[capture-receipt.json](evidence/capture-receipt.json) records fixed ticks and SHA-256 of raw RGB8 pixels.
[Two unbroken transition excerpts](evidence/transitions.gif) cover the entrance
into trot and the first gallop, including the actual authored cuts, on both
sides of their drum cues. Regenerate with the same command plus
`--transitions`; [transition-receipt.json](evidence/transition-receipt.json)
records all 54 real frame ticks. This runs offline; the playable demo does
not use any of these files. A separate process rendered neutral (tick 115,200)
and gallop (2,304,000) again from the staged graph: both raw pixel hashes
matched the supplied capture receipt exactly.

No physical full-screen RTX frame-pacing, startup, GPU occupancy, WASAPI
underrun, QHD or UHD measurement is inferred from portable scene admission or
a CPU reference image. Benchmark triangle count is inapplicable to clipped
constructive fields. Record Windows artifact, startup, execution and optional
performance evidence on the published commit when available.
