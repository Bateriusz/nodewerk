# NW-55 parent phase observations (diagnostic Draft)

This is the additive [NW-55 phase-A observation slice](https://github.com/Bateriusz/nodewerk/issues/220), not a
workflow, new timeout policy, or Windows qualification. Its parent is the
published NW-53 commit agreed in #220. The current stock command stays off;
explicit opt-in is the final extra flag:

    python tools/ci/start004_projection_native.py --reader-receipt READER --revision EXACT_HEAD_SHA --dxc DXC --out NEW_OUTPUT --native-phase-progress

The owner authorized enabling logging for the #221 diagnostic run in the
project conversation; [ba6ff29](https://github.com/Bateriusz/nodewerk/commit/ba6ff29bedffac9677d7490270195db593c4b1ae)
first enabled it, and [manual run #1493](https://github.com/Bateriusz/nodewerk/actions/runs/48904354906)
observed a drained trace on that older head, with the original proof still red.
The candidate workflow supplies the opt-in for start004 and channels15 only for workflow_dispatch on
refs/heads/nw-55/native-deadline-progress. All other events/branches retain
stock-off behavior. This branch-scoped experiment is not final adoption,
not PR integration qualification, and does not change workflow triggers.
The parent reports flushed stderr lines prefixed with NW55 and keeps matching JSONL observations in
NEW_OUTPUT/native-phase-progress.jsonl. Child JSON, command journal, raw
frames, and the original proof receipt remain separate and unchanged. In
particular, START and a successful protocol ACK do not mean a frame passed
image comparison. Existing qualification still depends on the stock proof.

The additive observations identify authenticated input/reader preparation,
source staging, each ordinary package, shader inspection, named DXC role
replays and controls, capture role, reader launch/ready, frame submission,
ACK, readback/comparison acceptance, retirement and cleanup. Fields are
closed identifiers, range-checked ordinals/ticks/slots, UTC projected from
the monotonic observation origin, duration and elapsed milliseconds, and
separate work elapsed time (unset before stock work starts). They also show the original
work/fence configuration and work remainder. Mixed phases (including
synchronous pipe writes or legacy shutdown waits) are not claimed to have
a single enforced cap. The trace describes global work remainder, not a
verified effective deadline for a phase. For start004 package compilation and the observed DXC child calls,
`selected_timeout_cap_owner` identifies the observed stock subprocess timeout
input (global work budget or per-command limit; a tie is unknown). Closed
child phase identifiers distinguish compact/tree compile and dump, material
and spatial compile and dump, and the negative compile controls. A subprocess
timeout's cause remains unknown. If the stock budget check rejects an observed
command before spawning, it identifies global exhaustion only when established
by that check. Other preparation and native expiry ownership remain unknown. Records do not infer ownership from a caller hint
or exception message. No
commands, paths, output streams, environment, exceptions or raw proof bytes
are copied into the new records. Nested phase durations are not additive to
elapsed time. Before cleanup, the parent records the observed initial
failure; the unchanged legacy cleanup path can still raise a different
exception, logged as secondary only after an earlier observed failure. A
cleanup-only failure owns the first observed fault.

The parent enqueues at most 128 pending compact records; each is limited to
640 bytes and the run admits at most 768 attempts. The worker uses a duplicate
raw console descriptor to avoid holding the host Python stream's interpreter
shutdown lock if the sink stalls. No proof step waits on that writer. A
best-effort drain of up to 100 ms happens only after the stock proof receipt
and summary. Queue overrun produces an incomplete trace when the sink can
still publish it; a broken sink or hard cancellation may produce no terminal
TRACE marker at all. Neither can qualify a timing measurement or change
the stock proof. The worker reports immediately by raw writes when healthy;
heartbeat and any change to the actual process watchdog or cleanup reservation
are intentionally excluded from this Draft. The historical #1493 console
visibility observation does not qualify this repaired head.

Local controlled subprocess/clock, saturated sink, source and legacy
capture/coordinator tests are not Windows timings. Before any permanent
activation, complete the [CI preflight](preflight.md), verify exact-source
on an authorized supported runner, record actual toolchain/reader/adapter/cache
context, controlled failures, observed overhead, unchanged proof schema and
the original failure. The later measured deadline hierarchy and any update
to normative CI policy are separately reviewed. The disconnected R2 model
owns a terminal first-failure latch including nested child faults, allows
only bounded one-shot cleanup after failure, and requires a separate success
check after cleanup. It does not enforce Windows process termination or
choose production durations. No broad repeat of the known failure is requested.

## channels15 observation increment (candidate only)

The second opt-in entry uses the same flag with
`tools/ci/channels15_native.py`. The current 360 s command budget still
includes its existing 20 s cleanup reserve; its work deadline is 340 s,
unlike start004's 360 s work window. No fence option is added to the
channels15 reader invocation. The parent records each named ordinary
package (10 packages), separating whole package-build, compile subprocess,
and decode/source verification, plus the single diagnostic DXC probe.
Reader preparation, source authentication and 10 capture sessions (16 frames,
including reload and A/B/A seek) remain in their original interleaved order.
Each frame's ACK is distinct from scan and semantic acceptance; the stock
receipt counters and validators are unchanged. Cleanup-failure records
identify errors in the existing retirement path, including suppressed
secondary errors; END of that path means the routine returned, not that
every cleanup operation succeeded. Trace completeness is not proof success.

The existing channels15 command cap is itself bounded by the work deadline
before the shared command helper checks it again. When both caps derive from
the same absolute deadline, report their selected provenance as global-work
even on a numeric tie; the actual subprocess expiry cause remains unknown.
A pre-launch budget rejection can establish global exhaustion directly.
The observation does not add a positive minimum cap or change either check.

Use separate sidecars for each witness. Compare only complete bounded traces
with the exact revision, tree, plan, reader/toolchain hashes, adapter and
run/attempt receipts. Sum disjoint child spans, not parents plus children;
identify censored stages and report missing timing instead of treating them
as zero. A historical completed whole-step duration is not a matched phase
measurement. Before authorizing a focused hosted measurement route, review
the exact-source reader acquisition, unchanged acceptance inventory,
watchdog/stop condition, failure retention and runner eligibility; the
existing full integration is not a diagnostic retry loop. R2 production
budget values and actual Windows process-tree cancellation remain separate.

## Focused stock-budget measurement route (NW-55 candidate)

Use the already registered Diagnostic Artifacts workflow, selecting branch
nw-55/native-deadline-progress, its full current source SHA, and PR 221.
This exact combination selects the separate nw55-native-measurement job;
all other combinations keep the existing diagnostic-build route and its
ordinary base-main authorization. The exception requires the open Draft
and open parent #214 at the pinned base, exact same-repository head and tree,
read-only permissions, full history, clean checkout and independently checked
canonical manual plan before tool/cache setup. The plan is evidence of
selection, not a request to execute or seal the canonical integration graph.

Single windows-2025 runner, pinned toolchain/download-cache action and
ordinary digest helper, fresh NW-04 build prerequisites and full Bunt 30-frame
witness establish the reader on the same runner. The existing start004 and
channels15 commands run serially, with opt-in sidecars, all 23/16 frames and
the original predicates. A failed Bunt prerequisite blocks both. A stopped
start004 does not block channels15 if its guard established retirement;
missing/failed retirement does. No NW-01 unrelated tests, shipping builds,
other demo witnesses or integration verdict are run by this diagnostic job.
No change to the required job graph, canonical proof predicates or policy.

Containment: before toolchain setup, the real Windows Job Object self-test
checks success, nonzero child exit, leaked descendant and timeout of a
running child/grandchild. The isolated Python bootstrap is assigned before
its gate releases the actual stock command; breakaway is not permitted.
The non-inherited Job Object handle kills remaining members on closure.
Explicit retirement and zero active-process readback are required before
starting another witness. Assignment failure is fail-closed. The parent
reports first failure separately from cleanup failure. Candidate guard
ceilings are 1560 s Bunt (1500 stock + 60), 420 s start004 (360 work + 30
cleanup + 30), and 420 s channels15 (360 total + 60), each including a 10 s
guard retirement reserve. Outer Actions step limits are 27/8/8 minutes,
with a 75-minute job emergency ceiling for provisioning and all steps.
These are bounded diagnostic containment envelopes, not predicted runtimes
or proposed production budgets. A blocking OS call can still require the
outer Actions cancellation fallback; no arithmetic-only Windows claim.

The summary records exact identity, plan, measured Windows CIM logical CPU
inventory, Python-visible count, package outer width one and linked inner
shader width two, cache mode and unknown OS cache state. start004 now also
separates package-build, compile subprocess and decode/reconstruction
(package-verify); compare only matching categories, not the historical
mixed package-compile duration. Per-invocation shader hit/miss counts remain
unknown where the compiler does not retain them. The diagnostic summary
requires all expected named package spans and captures, drained contiguous
trace, exact receipts, reader/toolchain/adapter hashes and guard success.
Stopped/missing/invalid evidence never becomes a complete measurement.
Raw trace and stock receipt are kept separately per witness; artifacts
include source SHA, run ID and attempt. No production budget qualification
or integration success is asserted by a diagnostic result.

This is a stock-budget baseline. It may still censor a stage at the
existing deadline; a focused run reduces unrelated work, not the witness
cost by itself. A further diagnostic-only bounded measurement policy (if
needed to obtain completed durations), any numerical production budget or
R2 runtime wiring still needs separate measured justification and review.
Review the exact candidate route and complete the applicable CI preflight
before dispatch. Do not retry the unchanged comprehensive CI.
