# Bunt: ordinary direct and linked rendering

The existing `windows-release-samples` producer owns this scoped comparison
when its selected targets contain `candytron-bunt-mixed`. It first builds all
ordinary editable release ZIPs. The separate `candytron-bunt-native.zip` then
binds the unchanged mixed ZIP, the literal embedded packages of three ordinary
standalone exports, one stock PackagePlayer preview reader and one observed
Windows adapter/driver. The independent verdict verifies ordinary ZIPs first,
then the separate proof and its source-selected shader programs with pinned
DXC. A missing, malformed, failed or wrong-attempt proof remains a failure;
its result does not replace the ordinary archives or their verification.

This is the finite exception adopted in [Bunt High design R3, section 7](https://github.com/Bateriusz/nodewerk/issues/113#issuecomment-7579051658)
and the [implementation readiness decision](https://github.com/Bateriusz/nodewerk/issues/113#issuecomment-7579100769).
The mixed CFA1 contract requires 1920×1080; a smaller standalone image cannot
prove the source-selected mixed schedule. The separate sixteen 64×48 semantic
frames retain their existing `windows-native-proofs` owner. This comparison
adds no job, runner, manual-dispatch requirement or physical-performance claim.

The scoped [offline-wait amendment R2](https://github.com/Bateriusz/nodewerk/issues/113#issuecomment-7586756430)
and [readiness decision](https://github.com/Bateriusz/nodewerk/issues/113#issuecomment-7586781715)
replace only R3's inner frame-wait restriction for the two Bunt offline semantic
helpers. The current first FHD frame actually completed its original fence after
the five-second cutoff during cleanup; that failed run supplied no capture.
The separate small-source timeout remains unexplained. Neither historical result
qualifies a new source revision or substitutes for the required current pixels.

## Fixed observations

| Session | Exact ticks, in submission order | Frames |
|---|---|---:|
| Actual standalone A | 30000, 40000, 60000, 100000, 140000, 174541 | 6 |
| Edited standalone B | 40000 | 1 |
| Unchanged standalone SDF | 0, 1 | 2 |
| Mixed A/SDF/B/A | 30000, 40000, 100000, 140000, 174541, 174542, 174543, 175542, 206542, 60000 | 10 |

The first A/30000 capture is the included FHD eligibility operation. Its
acknowledgement, complete finite opaque readback, nonblack result and retired
fence statistics are checked before submitting the second frame. An unsupported
operation, bad acknowledgement, timeout or comparison failure stops collection.
The orchestrator never queues the remaining renders after a failure.

A is the exact saved opening. B changes only the box X pre-scale to -.875 and
the first GlowRect X center to .625. The SDF source is the unchanged established
neighbor. The frozen source checker requires cue intervals, local offsets,
empty titles, the marker-score endpoint and reuse of the original A source.
Mixed 175542 must equal direct B/40000. Mixed 206542 and the final backward
seek to 60000 must both equal direct A/60000. B/40000 must differ from A/40000.
All ten mixed comparisons inspect every presented-buffer byte.

Each frame is 33,177,600 bytes of RGBA32F. Nineteen observations total
630,374,400 bytes. Nine direct baselines plus at most one mixed capture bound
raw scratch at 331,776,000 bytes. Comparison and hashing stream in 1 MiB
chunks; each mixed capture is deleted before the next request. Five lossless
PNGs are derived from A's interior captures by clamping RGB to [0,1] and rounding
to RGB8. These are derived stills, not additional GPU readbacks or an original
Farbrausch capture. The opening's documented glyph and framing approximation
still requires visual disposition.

## Limits and failure custody

Each stock session keeps the existing 360-second process budget and at most
30 seconds for termination/stream cleanup. The reader builds with the existing
bounded shared-toolchain commands; each of the three ordinary direct exports
has a 360-second process bound. The existing 90-minute release-sample job
remains the overall bound, including the other selected ordinary exports.
The receipt records actual reader-build and session times and first-frame
eligibility time. These limits are failure bounds, not measured performance.
Each Bunt caller explicitly passes `--offline-frame-wait-ms 360000` to the
headless Studio session. Only the generated authoring overlay's final synchronous
frame wait uses that finite override. Shipping sources, the ordinary/default
5000 ms policy, and initialization/readback/shutdown waits retain their original
behavior. The shared helper's omitted-option path used by Theta keeps its
original arguments and statistics. Authored production quality is unchanged.

The outer monotonic session deadline never restarts per frame. Check remaining
time before launch, every render and each acknowledgement. An inner wait may
outlast the remaining outer budget; the existing watchdog/cleanup then stops
the process without accepting its late pixels. A stuck frame may consume the
remaining existing session budget. This is a declared failure-latency cost,
not a performance target or an extension of the aggregate collection deadline.

The proof's fixed `capture_policy` binds the selected wait and existing session
and cleanup limits. Each opted-in capture's statistics must report the actual
`offline_frame_wait_ms`; the independent verifier checks this separately before
passing the original statistics fields to the shared lifecycle validator.

On failure, retain only the first bounded actual/direct pair, if available,
the failed stage/type and observed submission/capture counts. Do not retry in
the collector. Preserve ordinary ZIPs even if the native envelope reports
failure. The verifier rejects a failed envelope after independently checking
ordinary peers; it does not convert an unsupported result into a pass.

The existing opt-in fence observer flushes one bounded `NW_NATIVE_FENCE_BEGIN`
line before the original wait and a separate actual return record afterward.
Each explicit Bunt session writes a capture-time `commands.jsonl`: launch role
and package identity, consecutive submit ordinals/ticks/stderr offsets, checked
acknowledgements and existing quit requests. It is at most 4 KiB, 256 bytes per
line and `2 * expected_tick_count + 3` records (23 for the largest session).
The failed envelope retains it as `failure/commands.jsonl`. Default Theta
sessions do not create or require it.

The verifier derives the active command from this raw journal, checks its role's
fixed tick sequence, package identity and actual retained stdout acknowledgements,
and rejects overlapping commands, invalid offsets or invented acknowledgements.
It then recomputes the observation from the complete original stderr suffix
after that command's independently derived offset. Receipt cursor/tick fields
never authorize the scan. Earlier frames cannot supply a missing wait record;
launch, acknowledged capture and shutdown expiry have no active render.

The journal proves collector submission/acknowledgement custody. Native BEGIN
and RETURN lines separately establish actual wait entry and return. Internal
file hashes bind consistency; existing archive/run/source custody authenticates
the evidence. Missing or partial journal/stdout cannot authorize an active wait.
Truncated, reconstructed or incomplete stderr always yields unavailable wait
evidence. Bounded begin/return lines may remain as context in the 16 KiB log,
but reinjected context cannot satisfy independent verification.
On outer expiry, `diagnostics.outer_deadline` states the actual scope and whether
the wait return was observed. With no matching return it says `outer deadline
expired; wait result unavailable`; it infers no GPU timeout or removal. A
shutdown return for the same target cannot replace the frame-wait result. A
late return during bounded cleanup is retained without changing the failure.

Successful verification authenticates the exact source/tree/plan/run/attempt,
ordinary ZIP/PE/package hashes, source-selected CS/VS/PS roles and bindings,
stock reader/build headers/toolchain, adapter/driver, acknowledgement and fence
lifecycle, all clock mappings, full-frame hashes, comparisons and five PNGs.
It proves this finite same-adapter direct/linked result. Physical presentation,
motion quality, audible playback, cross-adapter equality and RTX performance
remain separate claims.
