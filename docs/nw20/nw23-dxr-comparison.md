# NW-23: The Cube, native UHD Common / inline DXR comparison

This bundle is an **experiment**, not a new default player. Production remains the accepted NW-21 Common film. One comparison EXE embeds those exact UHD package bytes plus a separately bound sidecar with 19 optional Tier 1.1 inline RayQuery compute programs. Both arms share the same 15 cues, titles, native 3840 × 2160 presentation, release score B and audio clock. No DLSS, frame generation, offline frame exports or additional downloads are used.

## Run once on the target machine

Extract the complete CI ZIP to a writable folder on a local disk. Open Windows PowerShell **5.1** in that folder on the physical RTX 5070 Ti desktop, select a 3840 × 2160 desktop mode and ensure a working default audio output. Close other GPU-heavy programs, keep the player visible and do not change displays, drivers or sound devices between arms. No administrator rights are needed.

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\run-nw23-dxr.ps1
```

Let each window finish. The script starts one player process at a time, including two complete audio-driven playbacks after all cues pass image checks. Return **only** the fresh `nw23-dxr-result-<id>.zip` printed at the end. A failed gate produces an incomplete receipt, not a speed result. A nonzero player exit stops subsequent launches. Do not retry merely to erase an adverse result.

`-SelfTest` checks the parser and decisions with synthetic observations; `-VerifyBundle` checks the collector and executable hashes, then asks the EXE to validate its embedded Common package and DXR payload. Neither is RTX, playback or image evidence. The separate hosted WARP fallback gate proves the native Auto selector and a real bounded Common compute frame from the same comparison executable. It forces capability-only rejection on the independently verified exact shipping UHD/NWD2 attempt, discards that player, and initializes a fresh Common player with its embedded 64 × 64 raw-buffer fixture. The fixture adapts the canonical NW-01 compute operation to the same raw UAV convention as the shipping PackagePlayer, with one offline pinned cs_6_0 kernel, 256 groups, one frame and all 65,536 bytes compared to an independent deterministic oracle. It exercises native decode, resource/root/PSO binding, command dispatch, fence, real device copy/map and successful retirement. It is not a Cube image, full-film validation, physical ray query or performance evidence.

The build runs the native package/NWD2/root serializer check separately on the exact UHD comparison executable, requiring all 15 primary and 4 secondary shader slots before the smoke. The asset check serializes the optional six-parameter root directly on Windows without opening a device, preserving the four exact Common parameters and appending the two SRVs; that does not prove a physical root object. The three ordinary native profile products are separately built and verified first. The comparison-only compile and link run in their own lane against already exported and authenticated UHD input and a three-profile producer receipt. See the [CI design contract](../ci/design-contract.md). A failure returns a bounded allowlisted phase/operation/status, actual HRESULT/device-removal status when available and no raw captured output. The original 5-second native frame and copy waits stay unchanged; the required tiny probe does not run the diagnostic observation. Failure prevents the comparison ZIP but not the independently qualified ordinary artifacts.

The no-argument UHD WARP probe is diagnostic only and never qualifies the release seal. A failure-only observation continues observing the **same submitted fence** for up to 30 additional seconds using its original event registration. It never submits that frame again or changes exit 50. Only if the event is consumed and the actual fence value confirms completion without device removal does it run the original native readback at the selected extent, record the raw RGBA32F digest, and retire the player. It is not invoked by the mandatory seal, and its individual native waits remain bounded. NW23_WARP_OBSERVATION and NW23_WARP_LATE_IO are failure evidence, not fallback qualification or RTX parity; no bundle is sealed from that failed run. A completion after the deadline can distinguish late progress from a noncompleted observation, but no finite noncompletion by itself proves an indefinite stall.

If the original frame or diagnostic copy cannot be verified as retired, only the dedicated WARP probe child takes the process-terminal path: it flushes a bounded NW23_WARP_TERMINAL receipt and exits with the original failure code, leaving the live queue, fence, and event owned until Windows tears down the process. It does not unwind into ordinary shutdown, re-register the pending event, or mark unfinished work retired. The required small probe additionally has a 30-second parent watchdog covering its complete lifetime. Completed copies retain ordinary retirement. The same terminal protection covers a normal probe copy after a timely frame if the fence times out, the device is removed, or submission cannot be verified. That path retains the actual copy error (50, 51, or 52), not an invented timeout; a failed copy cannot produce a qualifying receipt or a retire claim.

## What changes in each cue?

The common world bounds and exact existing procedural intersection/ordering code remain authoritative. Optional ray-query candidates prune procedural work; screen-space, composition, title and audio stages are not ray traced. The table shows the UHD shader IDs actually requested by each DXR cue; primaries and the four secondary depth passes are timed separately. The production disposition of **every** row is still Common pending physical evidence and a separate decision.

| # | Cue | Authored ray workload | Optional DXR shader slots |
|---:|---|---|---|
| 0 | c_intro | Shell / stack | 1 primary |
| 1 | c_pre_aa | Shell / stack | 15 primary |
| 2 | c_pre_ab | Shell / stack | 29 primary |
| 3 | c_pre_b | Shell / stack | 43 primary |
| 4 | c_pre_c | Shell / height stack | 57 primary |
| 5 | c_pre_d | Shell / cut partition | 71 primary, 85 DoF depth |
| 6 | c_pre_e | Shell / cut partition | 92 primary, 106 DoF depth |
| 7 | c_pre_f | Shell / height stack | 113 primary |
| 8 | c_break | Shell / height stack | 127 primary, 141 DoF depth |
| 9 | c_post_aa | Shell / cut partition | 148 primary, 153 DoF depth |
| 10 | c_post_ab | Shell / cut partition | 169 primary |
| 11 | c_post_c | Shell / ordered stack layers | 183 primary |
| 12 | c_post_d | Shell / ordered stack layers | 197 primary |
| 13 | c_post_e | Shell / stack | 200 primary |
| 14 | c_outro (authored label `; outro`) | Shell / ordered stack layers | 214 primary |

The sealed manifest enumerates the cue bounds, individual DXIL hashes, exact comparison ticks and unchanged dispatch schedule. The four partition cues share one identical static group. The collector checks actual per-cue geometry and reuse against the manifest; sharing is not a claim that hardware build or traversal is free.

For the partition cues, the compiler encloses each authored cut in its relaxed finite convex cell and emits one local AABB per cut, plus the exact parent/descendant indices derived from the same NFS3 plane table. The comparison player checks those indices again against the decoded Common scene. The shader traces the already prepared, reflected, replica-local ray through the static structure. A candidate marks its authored eight-cut bin; the original closed-interval tree walk can only skip a subtree whose entire authored ID range has no marked bin. It still uses the original plane equations, sidedness, masks, shading and distance/replica/event tie-break. An uncertain numeric domain takes the original full tree path. No hardware hit distance or triangle is an output surface.

For edited films, the same static local AS can be used by more replicas; the admitted Common replica loop still bounds work. A partition above 4,096 cuts, with a tiny nonzero plane normal, or outside the remaining per-film sidecar budget keeps the full Common cut walk behind the world-level DXR query. The compiler and native reader independently reserve all ordinary world bounds before assigning fine data in cue order. The reader also checks the actual DXIL SRV interface: both routes use the TLAS, but only the fine route may require the cut-table binding. This is a per-cue pipeline and data disposition, not a claim that every ray qualifies for local pruning.


On the Linux software comparison, 12 crops of 256 actual UHD primary rays across the four partition cues matched **all** RGBA32F, depth and normal bytes. AABB candidate emulation reduced original visited plane records from 338,642 to 323,474 (4.48%). That is a procedural work count, not a DXR timestamp: hardware traversal, bin checks and occupancy can outweigh this saving. Other geometry uses the scene's world-bound candidate order and original analytic/height kernels or ordered compositing; no claim of benefit is made for those cues without the paired Windows run.


## How to read the result

1. **Identity and admission.** The collector requires exact EXE, script, package, sidecar and score bindings, a visible full-native render/client/DXGI source/backbuffer on the same display and the same hardware adapter/driver throughout. The DXR arm must actually report SM 6.5, DXR Tier 1.1, the native device interface and expected ray dispatches. Fallback is useful functionality, never evidence of DXR speed.
2. **Images before timing.** Both arms hash the final display RGBA8 bytes at each cue's first and last tick, neighbor cut samples and representative interior points; they repeat an interior sample after a seek. Cross-arm differences or unstable repeated ticks disqualify the affected cues. No pixel images are sent. A frame digest tests only those samples, not every possible instant in the film.
3. **Fixed ticks.** Only passing cues enter sequential Common A1, DXR B1, DXR B2, Common A2 visits. At each tick/visit the first two samples warm up and the next seven count. The return has direct GPU timestamps for all scheduled dispatches, final display work and whole GPU frame span, nearest-rank p50/p95 per visit and paired median changes. Do not sum overlapping spans or call an app timestamp a GPU duration.
4. **Cold acceleration work.** Separate retired GPU timestamp pairs report per-unique static BLAS and TLAS build spans, cue sharing, retained and peak AS bytes, and per-frame/per-cut builds. Raw packet ticks and queue frequency allow independent recalculation. Player process wall time also includes startup, readback/playback, and shutdown; it is **not** a GPU build metric.
5. **Full playback.** Only complete all-cue parity unlocks one Common and one strictly selected DXR audio-clock run. Natural termination, all 15 visible in order, the closing caption at the original 10,368,023-sample endpoint, and zero underruns/clock discontinuities are required. The report lists p50, p95, maxima and counts ≥25 ms for the whole film and each cue's *within-cue* intervals, plus the 14 cut intervals separately. These are QPC times at application Present return, **not monitor scanout**.
6. **Decision.** Assess warmed GPU costs and repeated gains in both orderings, startup/memory costs, cut spikes and actual playback separately. A plateau, regression, image failure or missing measurement is useful evidence. No automatic backend promotion or universal FPS target follows from this command.

The return ZIP contains the selected source/package/EXE identities, normalized numerical timing, digest and error receipts, and minimal GPU/driver/display identity. It does not collect usernames, filesystem paths, screenshots, audio, binaries or raw stderr. There is no network upload; share the result ZIP yourself.
