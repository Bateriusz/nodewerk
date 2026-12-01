# After Hours: native rendering (NW-14)

## Measurement contract set before optimization

The target is a sustained **1920×1080 internally rendered and presented at 60 Hz on a physical RTX 4060 Ti**. A 1920×1080 client upscaling an intermediate raster is not success. Before/after comparisons use the same graph content, song, camera, deterministic ticks, display, adapter/driver, visible foreground presentation, power plan and PresentMon configuration, with one unmeasured warm-up for each arm. Preserve the NW-13 48×27 oracle and 320×180 inspection controls. Keep the raw data and immutable commit, graph, executable and package identities; measure the entire sequence, not a still or selected fastest run. Report each arm and resolution separately; no mixing WARP, headless readbacks and physical frame timings. Record p50 and p95 frame intervals, slow frames, displayed/dropped frames and audio continuity. A failed or missing measurement is not a PASS.

## Profile before changing the lowering

At base `a3c20e3949fa349f75a959ef1966dc26bf6ec95f`, run
`python tools/nw13_production.py --production fixtures/nw13/hotel_corridor.inspection.production.json`.
The 320×180 workload was 6,309,401,344 weighted upper-bound units. Its 1080p projection was 228,760,936,128. These are static bounds, **not** GPU timings. At FullHD: 3,232,504 primary scene samples per pass including duplicate bloom halo; up to two scene passes for typed History, 620,640,768 per-sample dust projections, 659,430,816 ray/object candidates and 33,177,600 bytes per RGBA32F surface. There is substantial avoidable work before changing any authored feature: the visible dust falls in only a subset of tiles, and occlusion rays never need closest-hit gradients.

A pre-change CPU reference profile of four 8×8 central crops at ticks 0, 120000, 192000 and 240000 executed 456 traces and 3,993 calls to the object marcher. Recursive SDF evaluation accounted for 1.536 s cumulative of 1.768 s on this Linux host (Python cProfile, not an Ada performance measurement). The portable implementation now uses a conservative graph-derived hierarchy of swept boxes, tests candidates in original order, computes gradients only for the final surface and exits shadow traversal after the first true blocker. Both lowerings project particles once per group and compact discs against the bloom-expanded tile; pixel coverage, z-bias and max composition are unchanged. The tile method reduces the bound on projection/reconstruction to 6,220,800 at 1080p, not the worst-case number of cheap coverage tests. Groups share object transforms. DXR still uses the existing offline-built procedural AABB specialization. No claim of superior DXR throughput. On those same four CPU-reference central crops, intersecting the generated swept hierarchy against the 456 recorded ray segments retained 3,371 candidate objects out of 7,752 naive ray/object pairs, at a cost of 13,366 cheap world-box tests. This local sample is a culling diagnostic, not a GPU speedup.

## Authoring and build

Open `fixtures/nw14/hotel_corridor.nwgraph` in the existing Studio. For normal playback/export select the original `fixtures/nw13/hotel_corridor.song.json` as the audio source. The production declaration binds both sources. CLI and Studio resolve default execution memory from the *reachable* film; an explicit smaller budget is still enforced. At FullHD the sampled History has 2,073,600 elements, each 16 bytes, and every producer and composite dispatch is 240×135 groups of 8×8. See the manifest for physical peak/lifetime costs; the 512 MiB budget is an execution ceiling, not an artifact size limit. No runtime shader compiler, dependency, upscaler or new artist-side operator is required.

Use the same editable graph to produce intermediate native resolutions without replacing materials, lighting, effects, geometry or the timeline:

```sh
python tools/nw13_production.py --production fixtures/nw14/hotel_corridor.production.json
python tools/nw13_production.py --production fixtures/nw14/hotel_corridor.production.json --native-preset 640x360 --write-graph build/hotel-360.nwgraph
python tools/nw13_production.py --production fixtures/nw14/hotel_corridor.production.json --native-preset 1280x720 --write-graph build/hotel-720.nwgraph
```

The compiler rejects over-budget combinations even within the raster envelope. NW-15 can author a different scene using the same film/feedback graph, with `rendering.work_profile=production-v1` and matching graph output dimensions; no Hotel-specific shader is linked.

## Exact physical handoff

In the Windows film job, download **nw14-film-native-physical-<revision>**, extract the outer artifact and compare the SHA-256 of the **inner** `native-physical.zip` against the job summary before extracting it. Copy the revision, tree and inventory hash from that same trusted job, not from an unrelated main/PR revision. On the RTX 4060 Ti with a native Full HD desktop, use a foreground 1920×1080 borderless window, same refresh/power/driver; close overlays/OBS. From the extracted directory in elevated PowerShell (PresentMon ETW access):

```powershell
Get-FileHash ..\native-physical.zip -Algorithm SHA256
.\bin\nw11_capability_probe.exe --json "$env:TEMP\nw14-adapters.json"
# Use the RTX 4060 Ti's adapter_luid printed in the probe JSON:
.\run-film.ps1 -Revision <commit> -Tree <tree> -ExpectedInventorySha256 <inventory-sha256> -AdapterLuid <luid> -CollectTiming -Out C:\nw14\evidence-01
```

Allow several GB for private full-frame captures. The launcher writes `summary.json` outside the immutable bundle; share only the sanitized summary. Native RGBA32F images and a PPM contact sheet for each arm remain in `private/runs/<arm>`. All authored fixed/transition/cue ticks are compared with independent graph-evaluated 4×4 reference crops at five native positions, including exact predecessor reprojection and bloom halos. Other arms additionally compare the *entire* readback to the physical Common arm. The existing small WARP suite separately exercises controlled scene, lamp, shadow, reflection, camera, History and audio mutations. GPU readbacks are not monitor captures or microphone A/V measurements.

Per arm: a complete, unmeasured song warm-up, then three complete audio-clocked song runs, then correctness readbacks. The native renderer records completed unique ticks and submission-call intervals without GPU flushes or per-frame I/O. PresentMon 2.6.0 supplies process/QPC/swapchain-bound GPU and displayed intervals. Changing foreground, mismatched extents, incomplete song, missing adapter binding, absent ETW/display coverage or invalid audio evidence cannot establish success. Report startup separately, p50/p95 and over-budget samples, every full-second count, actual display rate, CPU render call including waits, observed audio counters and full-frame identity. No individual GPU-pass timestamp or process-scoped VRAM value is inferred where none was collected.

For a target decision all three runs on qualified Ada must sustain at least 60 actual renders/s (overall and in each complete one-second interval) and at least 60 observed displayed frames/s across the complete song. GPU, native render interval and displayed p95 must stay within 1000/60 ms, with zero reported audio underruns/discontinuities/starvation. Record power/display mismatches before comparing. Do not automatically select an optional path on a fast single run. Missing physical numbers, or a target miss, leave NW-14 open; only the owner can accept a revised target. Blackwell and Work Graphs are not prerequisites.

### Interpreting the baseline and limits of the packet

NW-13's archived single 320×180 runs (Common 13.344, Fallback 15.815, DXR 15.780 ms GPU medians) are **not** the pre-half of a paired NW-14 performance experiment. They use a different raster, shorter collector window, maximized presentation and no native rendered-frame trace. Do not report a percentage speedup against those numbers. Matching old/new 320×180 speed requires an additional pair of same-raster builds with identical instrumentation on both source revisions, the same native client/scene/ticks, warm-up and repeated full-song protocol on the same adapter and display. The package here measures the native target directly; those archived comparisons remain unavailable.

Timing samples must match their warm-up and the Common display baseline on the bundle-scoped audio/monitor fingerprint, exact refresh-rate fraction and sync interval. For new native runs only, the pinned collector enables v2 metrics and frame types. The app enforces at least 60 physical scanouts in every complete display second, aligned to the first display, independently of submission windows. Each distinct displayed app row is counted from CPUStart QPC + DisplayLatency, even if it has no preceding interval. The CPU render-call trace includes submission/wait; Present API time is explicitly unavailable in the v2 schema. Missing or generated rows do not supply rendered FPS. P95 duration comparisons allow at most one microsecond above the mathematical frame budget for timer quantization, not an extra millisecond. A failing optional experiment is reported separately; independently qualifying Common can satisfy the target.

For measured runs the player submits three real lead-in and three real tail frames **outside the audio-clocked song**. The pinned collector seeds on a previous Present and needs the following scanout to finalize displayed duration; none of the six guards contributes to the result. Each measured render records a native QPC bracket immediately around the real DXGI Present. Only a unique process/swapchain-bound PresentMon application row whose reconstructed Present start (`CPUStartQPCTime + CPUBusy`) falls inside that bracket can contribute. Repeated/ambiguous rows do not count, including those the release collector labels “Application”. Missing boundary frames are never inferred.

The hash-verified song source defines the nominal measurement interval (288,000 audio ticks at 48 kHz for this film). A terminal WASAPI poll beyond the end is reported separately rather than extending the song; a genuinely late completed render **does** extend measured elapsed time. An ETW disposition is required for **each** measured native Present, with physically observed guard scanouts before and after the measured sequence. A matched `NA/NA` display row is an observed application Present with no reported scanout. A missing source row, uncertain guard readiness, ambiguous disposition or duplicate mapping yields **unavailable**, not a performance failure and not a pass.

The new acceleration is chosen by the authored `production-v1` profile, including its intermediate presets. The 48×27 WARP verification and 320×180 inspection controls still use the same bounded reference shaders as the merged NW-13 baseline and retain their independent tests. This avoids making the CPU WARP driver exercise production-only workgroup compaction and traversal in the longstanding reference gate; it does not replace native physical checks on the optimized shaders.

DXR is an optional broad phase: it collects only swept AABB candidate IDs without committing procedural hits during traversal, then evaluates the same authored order and solid fields as the portable variant. The native bundle build can finish even when an unrelated hosted reference smoke fails; the workflow remains red in that case, and the artifact is still only an input for independent physical validation.


A supporting `vram_bytes` observation is a **single** current-process [DXGI LOCAL node-0 usage snapshot](https://learn.microsoft.com/en-us/windows/win32/api/dxgi1_4/nf-dxgi1_4-idxgiadapter3-queryvideomemoryinfo) of the selected adapter after the complete
unmeasured visible playback and before player teardown. The verifier reports
it only if that playback, its bound adapter and audio/foreground checks
qualify. It does not ask for any snapshot from timed repeats or fixed-tick
captures, issue a GPU wait, or add a run. A query returning zero is reported
as zero, older artifacts without a marker and DXGI query failures remain
unavailable. This is neither a peak VRAM measurement nor the separate
managed committed allocation budget.
