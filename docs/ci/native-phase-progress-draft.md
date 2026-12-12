# NW-55 parent phase observations (diagnostic Draft)

The first sections below preserve the historical serial/opt-in experiment;
they are superseded for the current candidate by **Parallel candidate** and
**CI #1494 repair and Windows Python concurrency candidate** below. For current
job ownership and the proposed contract, use the
[routing table](../ci-routing.md#nw-55-parallel-native-and-windows-harness-candidate),
[CI contract](design-contract.md#nw-55-parallel-native-candidate), and
[preflight](preflight.md#nw-55-candidate-specific-preflight). None self-adopts.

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


## Focused phase-budget measurement route (NW-55 candidate)

### Historical stock-budget baseline

[Diagnostic run 48958831344, attempt 1](https://github.com/Bateriusz/nodewerk/actions/runs/48958831344)
on f9bab2b completed in 23m33s and was red. Actual Windows guard smoke
passed (including termination of a leaked descendant and a running
three-member tree); Bunt passed 30/30 in 568.25 s. Both witness sidecars
reported drained. start004 stopped on direct frame acceptance after 5
submissions / 4 accepted frames: 301.829 s package subprocess time,
303.969 s whole package-build time (includes 2.140 s reconstruction),
40.078 s shader inspection, first capture-role admission at 352.265 s
with 7.735 s of global work remaining. The failing fifth frame's ACK had
already returned; its acceptance ended at 360.687 s. The guard observed
child exit 1 and zero active members, with no cleanup error (361.016 s).
channels15 completed 16/16 in 337.203 s guard wall time: 331.422 s
package commands, 4.235 s capture roles, work 336.969 s with 3.031 s
remaining. A successful channels15 sample does not establish a stable
340-second margin. No completed start004 capture duration or production
performance claim can be inferred. Retain all four artifacts and the
original red run; the old summary is not qualified R2 timing.

### Authorization and separation

Use the registered Diagnostic Artifacts workflow, exact branch
nw-55/native-deadline-progress, its full current source SHA, and PR 221.
Only this combination selects nw55-native-measurement. The previous
stacked-Draft authorization exception is removed: the effective main
CI design contract/preflight requires a same-repository open PR targeting
main. The next measurement must reject the still-stacked #221 before
checkout/cache access. Require #214 actually merged into main, exact
current main base, same-repository open Draft head matching the dispatch
source/ref, API tree, and full clean checkout. Independently verify the
parent merge is an ancestor of the base and the base an ancestor of the
candidate. Do not silently retarget, rebase or merge either PR to enable
this route. Reconcile #221 after #214 integration and review the resulting
exact head. The observed historical dispatch is not retroactive authority
or integration qualification. All other ordinary diagnostic jobs and
canonical ci.yml behavior are unchanged.

Single windows-2025 runner, pinned toolchain and digest helper, fresh
NW-04 build prerequisites and full Bunt 30-frame witness establish the
reader on the same runner. The two measured witnesses run serially.
Failed Bunt blocks both; stopped start004 permits channels15 only after
the guard proves retirement for the same attempt. No unrelated tests,
shipping builds, other demo witnesses or integration verdict are run.

### Experimental phase separation (start004 only)

The stock 360 s shared deadline censored all four historical failures
despite completed package builds on the latest run. Instead of replaying
that baseline, the explicit diagnostic flag --measurement-phase-budgets
uses three ordered, non-resettable windows. Preparation includes reader
eligibility, source staging and all nine package builds; verification
includes shader inspection, DXC replay and negative/source checks;
capture includes all existing 23 frames and session retirement.
Each phase is admitted with the existing 360 s work window capped by
one absolute 1080 s global work ceiling. Expiry is exclusive, terminal
and blocks later phase admission. The current stock command caps,
5000 ms native fence, reader path, semantic/negative predicates and
frame inventory are retained. The measurement flag is restricted to the
explicit manual diagnostic context and opt-in observation. The distinct
start004 measurement receipt names its mode, 1080 s ceiling, per-phase
window, run and attempt, and integration_qualification=false. Without
the flag, the original receipt format and single 360 s work deadline
remain. These intentionally generous but bounded experimental windows
reuse the stock work limit per phase to obtain uncensored phase data;
they are not proposed production budgets or duration targets.
channels15 remains a stock-budget comparator (360 total / 340 work /
20 cleanup, 16 frames). Its near-exhausted successful sample does not
resolve the need for future measured cumulative phase budgets.

Containment: require the actual Windows Job Object self-test before
toolchain setup, with isolated gated bootstrap, no breakaway and
kill-on-close. The outer guard rechecks its exclusive work cutoff after
both normal child exit and normal zero-member readback, retaining an
earlier nonzero exit as first fault. Cleanup remains separate and bounded.
Diagnostic guard ceilings are 1560 s Bunt (1500 stock + 60), 1140 s
start004 (1080 work + existing 30 cleanup allowance + 30 wrapper headroom),
and 420 s channels15 (360 total + 60), including a 10 s guard retirement
reserve. Outer step limits are 27/20/8 minutes; the 75-minute emergency
job limit remains. These do not replace the per-phase cutoff or authorize
an unbounded retry. An unreturning OS call still has the outer Actions
cancellation fallback. Historical real Windows self-test success does
not certify a modified guard on a new head.

### Measurement completeness and custody

The summary checks ordered, nested START/END signatures for every named
package build/command/reconstruction, exact start004 material, compact,
tree, spatial and negative replay units, channels15 probe, reader launch,
startup, reload, retire and cleanup; submit/ACK/accept triples, exact
ordered role/tick inventories, repeated seek ticks and the witnesses'
different local/global frame ordinals. All elapsed/work values must be
monotone with consistent work origin/remaining and durations equal to
endpoint differences within 1 ms rounding tolerance. Missing, extra,
reordered, misattributed, faulted or impossible traces cannot qualify.
Each completed trace is compared against actual receipt package hashes,
session event/capture ticks, start004 ordinal and replay inventories,
and bound to the exact source/tree/plan/run-attempt. Both receipts'
run/attempt fields must match the authenticated workflow inputs. Guard
reports hash exact receipt/sidecar bytes after retirement; the summary
independently checks the hashes. Preserve valid censored traces as partial
evidence (do not sum overlapping parent/child spans or treat missing
durations as zero), including the original receipts and guard reports.

Retain measured Windows CIM CPU inventory, Python count, package outer
width one, linked inner shader width two, explicit cache modes; unknown
per-invocation cache hit/miss and OS-cache state remain unknown. Full
uncensored measurements of the new route, guard Windows evidence, CI
preflight, independent exact-head review and numerical production policy
remain outstanding. Do not dispatch while #221 is stacked. Canonical
integration must still verify the original proof contract.

## Parallel candidate (supersedes the serial measurement route above)

Owner requested the complete cross-runner architecture in one change.
Both integration and Diagnostic Artifacts now use the same guarded reusable
witness workflow. A single raster-base producer prepares and attests the
reader, pinned toolchain and digest helper. Integration keeps the existing
NW04, NW09, Bunt, Theta and Debris proofs on that base; the residual native
job remains independent. Diagnostic producer requires passing Bunt first.
The two selected witness jobs depend on the producer, never on each other.
Each receives an immutable, attempt-bound reader bundle and runs on its own
Windows runner. The final verifier independently checks the selected jobs,
artifact identities and complete receipts. Diagnostic summary additionally
requires complete phase traces. Historical delivery retains the old graph
only when its authenticated plan does not contain the new roles.

Both witnesses use 360 s prepare, 360 s verify, 360 s capture and 1080 s
global work limits; channels15 charges cumulative active phase time across
re-entry. Existing frame counts, predicates and per-frame fences are
unchanged. Cleanup allowances remain 30 s start004 and 20 s channels15;
the guard ceiling is 1140 s including 10 s retirement reserve. These are
bounded initial numerical limits for qualification, not measured optimums.
The witness step is bounded to 20 min and its runner job to 40 min.
Native package compilation within a runner remains serial; do not infer
safe inner parallelism from runner-level isolation. The base still includes
its original raster proofs, so children wait for base completion. Actual
critical path and runner capacity must be measured on the hosted platform.
The previous main-based authorization, exact attempt custody and no
integration qualification from diagnostics remain mandatory. No dispatch
or merge while stacked; independent review and hosted qualification of the
new graph remain required.

## CI #1494 repair and Windows Python concurrency candidate

[Run 48965028109](https://github.com/Bateriusz/nodewerk/actions/runs/48965028109)
on 447ddc6 failed the Debris and Stairwell portable shards: a film test
used an obsolete adjacent-job string boundary and the new witness selector
let explicit dispatch profile paths change the job plan. Corrected the
test to scope the actual film job and restored explicit-profile invariance.
The portable aggregate rejected both failed producers as designed.

The owner also requested parallel Python tests. The previous native harness
step ran 45 nodes (44 passed, 1 skipped) in 135.95 s. Two independent Windows
jobs now execute 23 and 12 isolated fixture controls from the same
required inventory; the remaining 10 nodes (including real toolchain/bootstrap,
real DXC/reader and existing skip control) remain with windows-native-proofs.
Every selected current-source job is required by the independently validated
plan and ci-verdict. Both shards have fresh checkout, distinct runner-local
state and no shared WARP or nested build pool. Verify collection and outcomes
against the exact node list, retain JUnit/audit on failures, and keep newly
added unclassified nodes in the original owner. Historical delivery retains
the original full serial invocation and must skip the new jobs.

The two new jobs each use one serial pytest process, but run concurrently
with one another and the native proof job. This avoids repeating the
unresolved Windows nested-Job CPU allocation failure in NW-53 R4. Linux
continues using its existing allocated CPU-sized pytest worker pools.
This is a candidate routing change for review and hosted qualification,
not activation of Windows allocated-N or physical proof concurrency.
No duration or runner-minutes improvement is claimed until measured.

## #1494 containment follow-up and next evidence

The exact run [48965028109/1](https://github.com/Bateriusz/nodewerk/actions/runs/48965028109)
on 447ddc6/tree 42aaa9e3b43bb1766438b80475adc5f25dd083db confirmed both native
lanes start independently after raster-base. [start004](https://github.com/Bateriusz/nodewerk/actions/runs/48965028109/job/150607537583)
reported 23/23, exit 0, guard 387.422 s;
[channels15](https://github.com/Bateriusz/nodewerk/actions/runs/48965028109/job/150607537509)
reported 16/16, exit 0, guard 337.172 s. Both guards recorded
`descendants-after-exit`, one active member before termination, zero after
cleanup, no cleanup fault. Both selected jobs are red. The account count does
not establish which process remained or whether it was still executing.
The run did not exhaust the global work or outer guard deadline. Retain
the raw failed evidence and sealed red receipts; do not promote the child
PASS into qualification. The earlier focused run retired channels15 with
the same one-second normal-exit observation window, so no window extension
is justified by these data.

The owner authorized follow-up; the [coordinator's precision note](https://github.com/Bateriusz/nodewerk/pull/221#issuecomment-7650678425)
proposes a minimal diagnostic snapshot. Add a failure-only, bounded,
non-authoritative observation of bootstrap PID, job member PIDs and zero-wait
process states, with optional safe image basename. Truncation, unavailable or
racy lookup remains unknown. No raw paths or argv. No additional blocking
wait, no extension to the existing one-second observation window, no change
to the proof/guard pass condition or retirement reserve. The normal short
nested process tree joins the existing real Windows guard controls; the
deliberate leak and timed-out tree still must fail and retire. A focused
real Windows fixture after applicable exact-source authorization and review
is needed before proposing a lifecycle fix. The member observation is a
diagnostic spike, not a confirmed root cause or qualified implementation.
A synchronous OS API can still stall; the outer Actions cancellation
fallback remains unchanged.

[Run #1495](https://github.com/Bateriusz/nodewerk/actions/runs/48968616607)
was owner-dispatched on f82df2c before this follow-up. At the observed
checkpoint both new Python fixture shards passed; residual native proofs
and other lanes were outstanding. The two original portable regression
nodes passed on the full detached f82df2c checkout in 4.77 s as
[reported by the author](https://github.com/Bateriusz/nodewerk/pull/221#issuecomment-7650520257).
Do not conflate this evidence with later commits or with final integration.

## CI #1495: current repair candidate and evidence

[Run 48968616607/1](https://github.com/Bateriusz/nodewerk/actions/runs/48968616607)
on f82df2c completed red; all other current-source required producers passed.
start004 again accepted 23/23, child exit 0, 232.968 s work and 234.641 s
guard time; the same one-member accounting failure stopped the lane.
channels15 accepted 13/16 and its final ordinary package command
neutral-two-point-edited expired after 22.156 s of remaining preparation.
Cumulative preparation was 360.141 s including the failed span (censored);
the earlier #1494 complete trace measured 330.360 s prepare, 0.047 s
verify and 5.202 s capture. On #1495, nine complete package-command spans
took about 336 s; the tenth was incomplete. No complete duration can be
inferred for it. Preserve both original red runs.

The guard held its own CPython Windows Popen process handle after observing
exit. Windows Job accounting can retain references to an exited process;
see Microsoft's JOBOBJECT_BASIC_ACCOUNTING_INFORMATION documentation and
CPython 3.12.10 Lib/subprocess.py Handle.Close and _cleanup. The candidate
explicitly retires that owning handle after wait and before zero-member
accounting, including timeout cleanup. The report requires successful
handle closure and zero remaining members. Deliberate leaked descendants
still fail; failures and unavailable observations are not promoted to PASS.
The PID snapshot remains failure-only. This repairs a concrete local
resource-ownership defect, not proof that the old accounting member was
the bootstrap. Real Windows normal/nested/leak/timeout controls are still
required. Do not retry the same unmodified run.

For the current channels15 parallel candidate only, reallocate the existing
1080 s total work budget to preparation 540 s, verification 180 s and
capture 360 s (receipt phase-budgets.v3). This shifts 180 s of the unused
verification allocation, motivated by the censored preparation observation;
it is an initial reviewed-candidate proposal, not measured optimum or proof
of sufficiency. Preserve the 360 s individual command cap, the absolute
global ceiling, 20 s witness cleanup allowance, 1140 s containment ceiling,
frame inventory, order, original per-frame limits and legacy stock path.
start004 remains 360/360/360. Repeated phase admission consumes its
cumulative allocation; no borrowing or reset after exhaustion. The
independent verifier rejects missing/over-budget allocations and requires
the guard's own handle retirement. The trace summary uses role-specific
caps; legacy non-split channel traces are unchanged. Require exact-head
design/implementation review, real Windows and applicable preflight before
activation/qualification or adoption. No physical or performance claim.

## Exact-head review follow-up: P2-08/P2-09

[Astra](https://github.com/Bateriusz/nodewerk/pull/221#pullrequestreview-6312790723)
and [Sol](https://github.com/Bateriusz/nodewerk/pull/221#pullrequestreview-6312789904)
reviewed 6d334f0: three distinct defects. The repair preserves allocations,
stock-off receipts and existing predicates. Typed phase provenance survives
both command admission checks (global wins ties); observed monotonic
expiry is distinct from a subprocess timeout with unknown causal owner.
Both parallel witnesses explicitly latch the final work cutoff and record
actual phase/work/publication timing. The independent proof checker validates
finite durations, exclusive limits and consistency with the outer guard,
even without a complete trace. A late publication fails without reclassifying
a prior fault. In integration, the non-cancelled rollup now runs after
authenticated plan/checkout even if the primary verdict step failed, and
retains separately verified peers, observed stopped receipts and other
required failures. This never changes the red verdict or authorizes a run.
Offline boundary/receipt/mixed-peer tests are required; hosted Windows and
exact-head reviews remain outstanding.

## P2-08b follow-up to 05ca0e4

[Astra approved the scoped repairs](https://github.com/Bateriusz/nodewerk/pull/221#pullrequestreview-6312867106).
[Sol retained P2-08b](https://github.com/Bateriusz/nodewerk/pull/221#pullrequestreview-6312867929):
a hash-bound malformed first peer can raise AttributeError on toolchain
files, or BadZipFile on ZIP decoding, before the intact second peer is
visited. The follow-up validates reader/consumer toolchain object and
digest shapes, normalizes known ZIP decoder errors only at archive decode,
and stages extraction and verification before publishing the local payload.
It rejects malformed JSON/trace/package inventory shapes explicitly. An
invalid peer cannot pass or suppress the independent valid peer; an
unexpected internal defect is not converted into a successful rollup.
Regression fixtures use real ZIP and manifest bytes, receipt and guard
checks, with simulated exact-attempt API/download. No timing, workflow
authorization, proof inventory or merge gate is relaxed.
