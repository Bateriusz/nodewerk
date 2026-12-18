# Nodewerk engineering playbook

[AGENTS.md](../AGENTS.md) points coordinators, authors and reviewers to the
applicable [engineering requirements](engineering-process.md) and
[authoritative technical contracts](engineering-process.md#precedence-and-boundaries).
The process takes effect upon explicit owner acceptance of the final adoption
revision and merge to `main`, without a separate activation. These templates
and examples help apply the process; they do not add gates.

Use the issue and the existing PR conversation. Don't duplicate the same
receipt in several documents. A light change can fit its intake and proof in
one paragraph. Use the longer shapes only where they resolve real uncertainty.

## Copyable records

**Intake / design**

```text
Goal / excluded work / acceptance claims:
Risk route and why:
Pinned base, dependencies/order and what must remain unchanged:
Observed gap or desired discretionary change; evidence and smallest repro:
Existing route / smaller alternative / proposed contract and trade-off:
Source authority, consumers (incl. optional/fallback), compatibility:
Verification plan by claim; negative and legacy witnesses:
CI-facing (including Standard): shared mechanism/reference inspected;
dependency graph to test/subprocess/target level, redundant work and minimal
setup; private/shared state, immutable reuse, effective CPU/RAM and nested
worker/link allocation; retained serial operations and why; scoped deadlines,
cleanup and exact selected evidence; comparable hosted measurement plan.
Focused lifecycle: durable tests vs temporary helpers; clean-template/cleanup
plan and current-head evidence; shared infrastructure single writer/authority.
Authority/merge/closure intent; stop or escalate if:
Relevant prior/concurrent manifestations and the shared invariant, if any:
High only: independent design verdicts and material objection dispositions:
High only (coordinator, before handoff): proceed / narrow / escalate;
why (need/class, consumers, generality/alternatives, compatibility,
authorized scope, cost and validation), and any condition for implementation:
```

**Factual failure / repeat-class sweep**

```text
Exact published head/source, tree, toolchain, run+attempt, artifact/receipt:
First failing operation + expected/actual or minimal sanitized diagnostic:
Reproduced mechanism / remaining hypotheses / how to distinguish:
Linked earlier/current tasks, RCA/design and contracts; shared invariant or
why apparently similar failures differ; name the high-risk route if recurrent:
Affected and analogous producer -> representation -> consumer routes:
Why prior relevant evidence did not exercise it (known vs inferred):
Bounded fix / boundary cases / prior behavior to preserve:
Objective exit; if not possible, what remains blocked and who decides:
```

**Author and independent reviews**

Use the [implementation publication rule](engineering-process.md#publishing-implementation)
for the first draft and subsequent checkpoints.

```text
Author (PR): exact published head/base, elapsed effort, delivered scope,
remaining work, validation status/evidence, untested claims and blockers; no PII.
Reviewer: exact head, independent role/scope, elapsed work, commands /
witnesses, findings; each finding has severity, source or artifact link,
actual/expected consequence, and what would verify a repair.
CI-facing review: actual independent operations, unnecessary serialization
and duplication, setup/build/link/worker allocation, isolation, deadlines and
retirement, exact outcomes, provenance and observed timings; unresolved
material architecture issues block approval.
Verdict: APPROVED or REVISE. An approval of one diagnostic arm is not a
full-head approval. No approval on pending local work or on an old head.
```

Use **P1** for a critical blocking defect or fundamental integrity/safety
regression, **P2** for an actionable material defect in a supported path.
An optional simplification, uncertainty or unmeasured optimization is not a
blocking finding without a concrete violated claim and evidence. If reviewers
disagree, record the disputed invariant and obtain the smallest distinguishing
witness; don't select an answer by model rank. If a reviewer proposes scope
expansion, make it an explicit owner/authorized-engineering decision.

**Validation / closure**

Use the existing PR Conversation for the
[integration decision](engineering-process.md#integration-and-disposition).
Link evidence already recorded; omit irrelevant fields rather than
repeating separate receipts.

```text
Before integration: exact current base/head; applicable tested merge/tree;
independent final Astra and Sol dispositions; required CI jobs/run/attempt;
claimed artifact/acceptance with identity and verifier; outstanding findings;
focused: no disposable paths or unintended common CI changes in the
prospective merge tree, reusable regressions retained, fresh final-head
qualification and retained evidence links;
effective owner decision (scope, action, conditions) and proposed issue state.
Local/reference / hosted / real hardware / owner acceptance (separate):
If owner waived/deferred a task condition: decision link, exact task/head/artifact,
condition and reason, retained observations, residual/forbidden claims, unaffected
gates, and one-disposition scope or deferred owner/deadline/reopening trigger.
After integration: verified resulting main, actual issue state and residual work.
```

**For the NW-40 final exact-head review only:** check that AGENTS directs
all three roles to the applicable requirements, that the linked process,
playbook and index state the same activation condition, and that no separate
activation, approval or CI job was added. This checks this process change; it
is not a new sign-off for ordinary engineering tasks.

## Worked dry runs

These retrace decisions against pinned historical proof. They do not claim
that this process was in place or certainly would have prevented a failure.
The [audit finding matrix](engineering-audit.md#findings-and-controls)
provides the associated risks and evidence.

### A — Correct a wording typo without changing policy (light)

**Goal:** correct a misspelling in a Markdown description; no executable
snippet, source role, normative requirement, or evidence policy changes.
**Proof:** inspect the diff and changed links. The existing CI plan should
classify the edit as documentation; review and merge still use existing
authority, exact-head reviews and applicable CI. No design review, native
build, separate fixture or physical check. If a “documentation” change alters
an authored runtime input, command semantics, or a governing rule, reclassify
it instead of assuming docs-only.

From a clean checkout with the documented tooling:

```bash
BASE=cbc971aa7363426fb5ddfc589a51e4d1601b10f3
git diff --check "$BASE"..HEAD
python -B tools/schema_validator.py
python -m pytest -q -p no:cacheprovider tests/test_ci_product_plan.py
```

This example pins the audited baseline; substitute the actual verified base
for a different PR. Existing CI, not this example, determines the checks
that are required for an actual PR.

### B — A saved non-Cube film must build and play (high)

**History:** NW-29, NW-31, NW-32 and NW-33 separated four different consumers:
ordinary linking, saved child authority, artifact ownership and portable test
collection. **Intervention:** before three full samples, use the same minimal
two-clip film to (1) save and reopen one changed child, (2) export dry/changed
packages to observe a changed scene and unchanged score/timebase, (3) build
one standard EXE in hosted Windows and independently inspect the exact
archive, and (4) verify that a standalone test run and full collection resolve
the same tests. Give the fixture a different cue count/title than the
historical reference; include a wrong child and wrong archive negative. Keep
the old acceptance route untouched. This could have surfaced the hidden
interfaces earlier; the actual repairs and proofs are in the inventory.

The real maintained commands are in [whole-film export](whole-film-export.md)
and [editable sample delivery](ci/editable-release-samples.md); Windows x64
pinned toolchain setup is required to link or play. Offline asset/transport
checks do not validate the appearance or sound on physical hardware.

### C — The CI change itself must be measurable (high)

**History:** NW-10A, NW-14A, NW-18, NW-23, NW-53 and the consolidated PR #222
exposed redundant work, opaque timeouts and serialized independent operations.
Apply the [controlling CI admission rule](ci/design-contract.md#ci-design-and-change-admission)
even to a Standard task adding a proof; changes to shared CI architecture,
policy or ownership are High risk.

**Worked pattern:** inspect the [neutral dispatcher](../.github/workflows/pr-focused-tests.yml)
and [focused reference and qualification status](ci/design-contract.md#focused-test-reference-and-qualification-status).
The [runnable candidate process/scratch smoke](../tests/focused_windows_bounded_build_smoke.py)
and [Windows #18 attempt 1](https://github.com/Bateriusz/nodewerk/actions/runs/49101810141)
illustrate scoped evidence, not final multiworker qualification. Reuse the
linked common scheduling, audited worker and immutable transfer mechanisms;
do not copy the example or fork its scheduler.

For a new multi-arm proof, inventory actual targets, shader/package inputs,
tool requirements, independent reference work and producer/consumer edges.
Combine compatible same-tree targets; independently build private roots and
prepare the next inputs while an unrelated owner is working, using adaptive
CPU/RAM allocations and bounded nested compiler/link workers. Share only
verified immutable same-attempt helpers; retain independent reference
compilation and ordered reload/WARP or shared-tree link phases. Aggregate
exact selected outcomes, not simply worker exit status. Test failed/stalled
and queued-child handling without relaxing proof predicates. Explain each
retained serial dependency. A serial focused fallback does not justify
unnecessarily serial internal preparation.

Trace the actual parameter propagation through each current-source caller of
a reusable workflow, not just ordinary integration. For example, the
[RTX native-export baseline](https://github.com/Bateriusz/nodewerk/actions/runs/49107877474/job/151060783066)
used one legacy worker for seven targets and 28 independent exports despite
adaptive ordinary CI. The candidate uses the existing
[bounded arm scheduler](../tools/ci/runner_budget.py) in its
[native artifact owner](../tools/ci/native_production.py): a shared measured
pool admits separate Common/Fallback/DXR builds and each target's optional
CPU reference. Reuse prepared graph/score data and the authenticated digest
helper, not shader/object caches or player outputs between independent arms.
Keep History-dependent ticks ordered. Verify equivalent coverage and exact
results before comparing timings. Treat the observed baseline as a lesson,
not as a measured result of the replacement.

Keep only the justified permanent regression, use the clean shared workflow
and dispatch selection for the PR, and retire disposable paths under the
[focused lifecycle](ci/design-contract.md#disposable-focused-test-lifecycle-nw-56).
Shared CI changes follow the ordinary High-risk process. Reviewers
check the analysis and actual code, including material avoidable serial
work and duplication, not only whether tests are green.

Compare observed hosted job/phase times, allocation, cache/runner/queue
variation, overlap, runner-minutes and critical path at equivalent coverage.
Record uncertainty and residual bottlenecks without fixed timing targets
or minimum speedups. Preserve first causal failures, deadlines/retirement,
intact peer evidence and claim separation. Follow the
[CI preflight](ci/preflight.md); a dry run is not hosted qualification.

### D — Same source, different Windows/Linux bytes (high)

**History:** [F04](engineering-audit.md#findings-and-controls) links NW-34
partition order, NW-35 live world-static TRS and NW-39 unused inverse on
directly tracked rows. They are distinct mechanisms for the same portable
serialization obligation: the same accepted edit must produce the canonical
scene bytes used by the independent verifier. Do not reset the count because
the next failure is in another component, sample or PR.

**Coordinator’s retrospective decision:** narrow the high-risk design to
ordinary-film writer and consumer boundaries. Link the earlier reproduction
and proposed scope in the current design/RCA receipt before the next symptom
patch. Keep legacy behavior, bounds containment and live inverses intact;
the existing two-producer test and separate compatibility controls are the
least-cost evidence needed. A proposal only to mask the latest mismatched
field would not be ready to hand off.

**Intervention:** first join admitted leaf/row IDs and compare bit-preserved
payloads before looking at whole-file digests. Cross-check both builders,
every versioned reader, and which shader pathways actually consume the field.
Include equal wire bounds with differing host centers, authored fractional
controls versus a structural zero, static and tracked ancestry, and a
deliberately wrong archive. Canonicalizing a non-read cache is not permission
to replace a live runtime inverse, shrink swept bounds, or accept byte
mismatch. Historical archive equivalence and new ordinary-film admission are
separate assertions. This would encourage checking neighboring producer
boundaries together, without pretending that one number policy fixes all math.


A short producer-to-consumer record for the observed cases:

| Path | Authored / canonical representation | Live consumer and compatibility | Witness on the existing lane |
| --- | --- | --- | --- |
| NW-34 BVH | Authored object IDs and swept bounds; quantize the actual outward wire box upstream of axis/split keys; deterministic axis and ID ties. | Common traversal consumes valid bounds/topology; keep the historical reference policy and reader shape. | Perturb host centers that collapse to equal wire bounds; exact scene bytes and conservative traversal. |
| NW-35 world-static TRS | Preserve authoritative local degree/scale/translation inputs; derive the live cached inverse from deterministic arithmetic and build a wire-consistent swept bound. | Unanimated native callers really read the cache; preserve containment, leave tracked/mixed authority and legacy readers explicit. | Structural zero, a small nonzero control, cancellation through static parents and an animated negative. |
| NW-39 directly tracked row | Authoritative track and parent kept; the unused serialized cached inverse alone has an explicit canonical finite value. | Common/DXR derive the real transform from authored tracks; static children cannot read a stale tracked cache. Layout and historical export stay compatible. | Perturb the two original saved inputs in existing Chromatic Transit; verify exact archive bytes, live rows and unchanged dispatch/track content. |

Reuse the existing Windows producer and independent Linux **Chromatic
Transit** qualification; this table does not request another CI lane.

### E — An optional GPU feature must earn its default (high design)

**History:** NW-23/NW-37 qualify separate DXR routes; NW-36/NW-38 add reusable
media/shape capabilities, not a promise of cinematic quality. **Intervention:**
first show that the stock Common path cannot meet the specific claim or that
the optional experiment matters. Test a representative matched scene,
capability rejection/fallback, exact ordinary output, and a real optional
execution. Compare image/depth, startup/cadence or sustained dispatch costs
only when claimed and on matched arms/hardware. A green native software test
or code review does not choose the fastest or preferred picture. Keep the
accepted Common default if the evidence doesn't support a switch.

**Repeated numerical class variant:** after a second visible threshold
failure, map the full term-to-output path (admission, per-cell/ray transport,
multi-ray mean, signed bloom mean, exposure), then add directly observable
adjacent/negative/normal witnesses at the affected shared boundaries before
another qualification run. Separate real CPU output plus emitted code from
inferred FTZ behavior and from actual native or physical captures. NW-36
shows why this plan is more useful than repeatedly chasing a single pixel;
it does not require a general float library or universal bitwise image
equivalence.

### F — Playback, engineering claims and perception are different evidence

**History:** Horse R5’s sampled speed and planted-contact figures answer
mechanical questions. They do not establish that the gait looks convincing
or that its Windows archive qualifies. Likewise, The Cube’s synchronized
cuts do not establish changing in-scene reference geometry, and a
deterministic procedural render does not establish a preferred mix.

**Engineering decision:** attach exact source, playback, artifact identity
and the evidence required for the assigned technical claim separately. For
example, compare a contact window only when the task requires that contact
behavior; do not make a visual checkpoint a routine gate. Demonstrate a
stock-engine limitation before proposing a shared capability. If the owner
reserved a separate product judgment, record it as such; this example neither
requires a creative method nor adds an artistic approval step.

### G — A missing hardware report may be an unverified residual, not a pass

[NW-11 #12](https://github.com/Bateriusz/nodewerk/issues/12) used an
[explicit owner decision](https://github.com/Bateriusz/nodewerk/pull/44#issuecomment-7199368588)
to close the milestone without final offline cross-device evidence
aggregation. Functional native execution had been reported on the original
[`f86ef05` bundles](https://github.com/Bateriusz/nodewerk/blob/8ef1ebeb4faba81442c84dc4659a8bed958ee2c4/benchmarks/nw11/history/physical-f86ef05.md).
The [integrated PR](https://github.com/Bateriusz/nodewerk/pull/44) on final
source `8ef1ebeb` is a different identity. The remaining Blackwell ETW and
formal cross-device evidence did not become verified, wider performance or
default-adoption claims were not made, and NW-12 retained its own physical
A/V condition. The historical decision did not specify a calendar expiry;
its scope was that milestone's closure.

**Under the engineering process:** attach the owner decision and those identities
to the existing closure receipt, record the missing evidence and scope
above, and require a new explicit decision for a later candidate. Reopen
the question only if a later decision needs the aggregate claim or new
evidence changes risk. Required CI, independent exact reviews and identity
are unaffected. This is a worked historical example, not authorization
for any current exception.

### H — Resume coordination and decide what is still qualified

These examples apply the existing gates; they are not extra sign-offs.

| Situation | Evidence to carry forward and next action |
| --- | --- |
| Dot stops without a handoff | The owner-authorized coordinator reads current main, issue scope and latest decision, then the live PR and its exact evidence. Recover blockers and the next permitted action without relying on Dot's session or private working notes. |
| A reviewer, connector or build environment is unavailable | Name the missing role or capability and the affected exit. Continue unrelated work. Do not assign yourself the missing verdict, claim a blocked action succeeded or bypass access. |
| The coordinator changes but the candidate does not | Reuse both applicable final dispositions on that exact head and still-applicable CI and artifact evidence. The coordinator change is not a reason to run them again. |
| Main adds a fixture missing from the PR head | A successful synthetic merge alone cannot qualify delivery from missing head inputs. Check the actual selected source closure and reconcile what changed. If another draft's relevant inputs and proof are unaffected, leave it alone. A new head still needs exact-head reviews to merge. |
| The owner authorizes merge if no findings remain, but only a draft review is visible | Record the grant and its condition. Hold integration for the missing final independent reviews; neither an approval of the design nor silence establishes them. A qualification or status note is not a grant. |
| A Windows producer succeeds; the independent verifier rejects a selected proof | The overall result remains red. Retain the actual failing check and any separately verified, intact peer proof. Report which claim failed without certifying the producer's output or retrying unchanged CI. |
