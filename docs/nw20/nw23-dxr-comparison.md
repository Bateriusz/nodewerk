# NW-23: The Cube, native UHD Common / inline DXR comparison

This bundle is an **experiment**, not a new default player. Production remains the accepted NW-21 Common film. One comparison EXE embeds those exact UHD package bytes plus a separately bound sidecar with 19 optional Tier 1.1 inline RayQuery compute programs. Both arms share the same 15 cues, titles, native 3840 × 2160 presentation, release score B and audio clock. No DLSS, frame generation, offline frame exports or additional downloads are used.

## Run once on the target machine

Extract the complete CI ZIP to a writable folder on a local disk. Open Windows PowerShell **5.1** in that folder on the physical RTX 5070 Ti desktop, select a 3840 × 2160 desktop mode and ensure a working default audio output. Close other GPU-heavy programs, keep the player visible and do not change displays, drivers or sound devices between arms. No administrator rights are needed.

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\run-nw23-dxr.ps1
```

Let each window finish. The script starts one player process at a time, including two complete audio-driven playbacks after all cues pass image checks. Return **only** the fresh `nw23-dxr-result-<id>.zip` printed at the end. A failed gate produces an incomplete receipt, not a speed result. A nonzero player exit stops subsequent launches. Do not retry merely to erase an adverse result.

`-SelfTest` checks the parser and decisions with synthetic observations; `-VerifyBundle` checks the collector and executable hashes, then asks the EXE to validate its embedded Common package and DXR payload. Neither is an RTX, playback or image test. The hosted WARP fallback is a native 1920 × 1080 smoke, not physical RayQuery or UHD image qualification. The comparison EXE first verifies its own exact full UHD package, NWD2 and Windows root serializer as a separate seal gate. The smoke then uses that same EXE and the real Auto selector: it forces only capability rejection on the authenticated UHD/DXR attempt, retires that player, and renders tick 0 with a fresh Common player using the existing same-checkout FHD Cube package, independently verified by SHA-256, native PE resource and build receipt. It must return one real native FHD frame, all 33,177,600 RGBA32F bytes and their digest, and successful retirement within the original timeouts. Its identity and observed digest are in the sealed manifest. The FHD input is not shipped with the comparison, and the digest is not a physical parity comparison. The asset check also serializes the optional six-parameter root directly in Windows without opening a device. It preserves the four exact Common parameters and appends the two SRVs; that check is not hardware root-object creation. A nonzero child may return a bounded structured startup phase, operation, status, HRESULT when the API supplied one, and device-removal status. Raw stderr stays local. On a hosted WARP Common frame fence failure, the CI seal retains one closed numerical record: requested fence value, value before waiting and on failure, actual wait result and elapsed time, device-removal HRESULT, and numeric adapter/Windows/driver identifiers when known. A fence observed as complete after a timeout still fails; it does not prove that the event or work completed by the deadline. The 5-second frame wait and native UHD render, readback and retirement gates are unchanged.

The no-argument UHD WARP probe is diagnostic only and never qualifies the release seal. A failure-only observation continues observing the **same submitted fence** for up to 30 additional seconds using its original event registration. It never submits that frame again or changes exit 50. Only if the event is consumed and the actual fence value confirms completion without device removal does it run the original native readback at the selected extent, record the raw RGBA32F digest, and retire the player. The child still has a 90-second total deadline. NW23_WARP_OBSERVATION and NW23_WARP_LATE_IO are failure evidence, not fallback qualification or RTX parity; no bundle is sealed from that failed run. A completion after the deadline can distinguish late progress from a noncompleted observation, but no finite noncompletion by itself proves an indefinite stall.

If the original frame or diagnostic copy cannot be verified as retired, only this dedicated Windows CI child takes the process-terminal path: it flushes a bounded NW23_WARP_TERMINAL receipt and exits with the original 50, leaving the live queue, fence, and event owned until Windows tears down the process. It does not unwind into ordinary shutdown, re-register the pending event, or mark unfinished work retired. The 90-second parent deadline still covers the complete child lifetime. Completed copies retain ordinary retirement.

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
